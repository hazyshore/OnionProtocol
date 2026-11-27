from __future__ import annotations


from app.i18n import tr
import hashlib
import io
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from core.device_identity import stable_device_hash

from .zipmod_reader import read_zipmod_manifest

try:
    import urllib3
except Exception:  # pragma: no cover - 精简源码环境允许退回标准库
    urllib3 = None  # type: ignore[assignment]


MAX_RESOLVE_GUIDS = 80
MAX_GUID_LENGTH = 200
DOWNLOAD_TICKET_REFRESH_SKEW_SECONDS = 30
MEMBER_STATUS_CHECK_ATTEMPTS = 3


class CloudMirrorError(RuntimeError):
    pass


class CloudMemberStatusError(CloudMirrorError):
    def __init__(self, category: str, detail: str, *, attempts: int = 1) -> None:
        super().__init__(detail)
        self.category = str(category or "unknown")
        self.detail = str(detail or "")
        self.attempts = max(1, int(attempts or 1))


@dataclass
class CloudMirrorConfig:
    endpoint: str = ""
    token: str = ""
    device_hash: str = ""
    enabled: bool = False
    timeout: float = 30.0
    max_guids_per_request: int = MAX_RESOLVE_GUIDS

    @property
    def is_ready(self) -> bool:
        return bool(self.enabled and self.endpoint.strip())


@dataclass
class CloudMirrorEntry:
    guid: str
    status: str = "not_found"
    kind: str = "guid"
    shader_name: str = ""
    name: str = ""
    version: str = ""
    author: str = ""
    size: int = 0
    sha256: str = ""
    ticket: str = ""
    download_url: str = ""
    primary_guid: str = ""
    migration_guids: list[str] = field(default_factory=list)
    match_confidence: str = ""
    candidates: list[dict[str, object]] = field(default_factory=list)
    expected_guid: str = ""
    expected_shader: str = ""
    expires_at: float = 0.0
    expected_category: str = ""
    expected_slot: str = ""
    expected_property_name: str = ""

    @property
    def available(self) -> bool:
        return self.status == "available" and bool(self.ticket or self.download_url or self.sha256)


@dataclass
class CloudMirrorResolveResult:
    entries: list[CloudMirrorEntry] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def available(self) -> list[CloudMirrorEntry]:
        return [item for item in self.entries if item.available]

    def by_guid(self) -> dict[str, CloudMirrorEntry]:
        return {normalize_guid(item.guid): item for item in self.entries if normalize_guid(item.guid)}

    def by_shader(self) -> dict[str, CloudMirrorEntry]:
        return {normalize_shader_name(item.shader_name): item for item in self.entries if normalize_shader_name(item.shader_name)}


@dataclass
class CloudMirrorDownloadResult:
    entry: CloudMirrorEntry
    path: str = ""
    ok: bool = False
    error: str = ""
    sha256: str = ""


class _PooledDownloadResponse:
    def __init__(self, response) -> None:
        self._response = response
        self.headers = response.headers

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def read(self, size: int = -1) -> bytes:
        amount = None if size is None or size < 0 else int(size)
        return self._response.read(amt=amount, decode_content=True)

    def close(self) -> None:
        response = self._response
        if response is None:
            return
        self._response = None
        try:
            response.close()
        finally:
            response.release_conn()


class CloudMirrorHttpClient:
    """Thread-safe keep-alive pool shared by concurrent cloud downloads."""

    def __init__(self, *, max_connections: int = 3) -> None:
        self.max_connections = max(1, int(max_connections or 1))
        self._manager = self._build_manager()

    @property
    def pooling_enabled(self) -> bool:
        return self._manager is not None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def _build_manager(self):
        if urllib3 is None:
            return None
        proxies = urllib.request.getproxies()
        proxy_url = str(proxies.get("https") or proxies.get("http") or "").strip()
        if proxy_url:
            scheme = urllib.parse.urlparse(proxy_url).scheme.lower()
            if scheme not in {"http", "https"}:
                return None
            return urllib3.ProxyManager(
                proxy_url,
                num_pools=self.max_connections,
                maxsize=self.max_connections,
                block=True,
            )
        return urllib3.PoolManager(
            num_pools=self.max_connections,
            maxsize=self.max_connections,
            block=True,
        )

    @staticmethod
    def _timeout(value: float):
        timeout = max(float(value or 30.0), 0.1)
        return urllib3.Timeout(connect=timeout, read=timeout)

    @staticmethod
    def _http_error(url: str, response) -> urllib.error.HTTPError:
        try:
            detail = response.read(amt=4096, decode_content=True)
        except Exception:
            detail = b""
        headers = response.headers
        status = int(response.status or 500)
        reason = str(response.reason or "HTTP error")
        try:
            response.close()
        finally:
            response.release_conn()
        return urllib.error.HTTPError(url, status, reason, headers, io.BytesIO(detail))

    def post_json(
        self,
        url: str,
        payload: dict,
        *,
        token: str = "",
        device_hash: str = "",
        timeout: float = 30.0,
    ) -> dict:
        if self._manager is None:
            return _post_json(url, payload, token=token, device_hash=device_hash, timeout=timeout)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            response = self._manager.request(
                "POST",
                url,
                body=body,
                headers=_headers(token, device_hash),
                timeout=self._timeout(timeout),
                retries=False,
                preload_content=True,
            )
        except Exception as exc:
            raise CloudMirrorError(tr("report.post_json.text_7b59ccbe5a", value1=exc)) from exc
        raw = bytes(response.data or b"")
        if int(response.status or 0) >= 400:
            detail = raw.decode("utf-8", errors="replace")[:500]
            raise CloudMirrorError(
                tr("report.post_json.text_0b74c5845e", value1=response.status, value2=detail)
            )
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception as exc:
            raise CloudMirrorError(tr("report.post_json.text_97c4b0c4d3")) from exc
        if not isinstance(data, dict):
            raise CloudMirrorError(tr("report.post_json.text_0469293f8d"))
        return data

    def urlopen(self, request, timeout: float = 30.0):
        if self._manager is None:
            return urllib.request.urlopen(request, timeout=timeout)
        url = str(getattr(request, "full_url", "") or request)
        method = request.get_method() if hasattr(request, "get_method") else "GET"
        headers = dict(request.header_items()) if hasattr(request, "header_items") else {}
        try:
            response = self._manager.request(
                method,
                url,
                headers=headers,
                timeout=self._timeout(timeout),
                retries=False,
                preload_content=False,
            )
        except Exception as exc:
            raise urllib.error.URLError(exc) from exc
        if int(response.status or 0) >= 400:
            raise self._http_error(url, response)
        return _PooledDownloadResponse(response)

    def close(self) -> None:
        manager = self._manager
        self._manager = None
        if manager is not None:
            manager.clear()


def normalize_guid(value: object) -> str:
    return str(value or "").strip().lower()


def normalize_shader_name(value: object) -> str:
    return str(value or "").strip().lower()


def valid_guid(value: object) -> bool:
    text = normalize_guid(value)
    if len(text) < 1 or len(text) > MAX_GUID_LENGTH:
        return False
    return not any(ord(ch) < 32 or ord(ch) == 127 or ch in "/\\" for ch in text)


def normalize_cloud_config(raw: dict | None) -> CloudMirrorConfig:
    data = raw if isinstance(raw, dict) else {}
    return CloudMirrorConfig(
        endpoint=str(data.get("endpoint") or "").strip(),
        token=str(data.get("token") or "").strip(),
        device_hash=str(data.get("device_hash") or "").strip() or stable_device_hash(),
        enabled=bool(data.get("enabled", False)),
        timeout=float(data.get("timeout") or 30.0),
        max_guids_per_request=max(1, min(MAX_RESOLVE_GUIDS, int(data.get("max_guids_per_request") or MAX_RESOLVE_GUIDS))),
    )


def cloud_config_to_dict(config: CloudMirrorConfig) -> dict[str, object]:
    return {
        "endpoint": config.endpoint,
        "token": config.token,
        "device_hash": config.device_hash or stable_device_hash(),
        "enabled": bool(config.enabled),
        "timeout": float(config.timeout),
        "max_guids_per_request": int(config.max_guids_per_request),
    }


def _join_endpoint(endpoint: str, route: str) -> str:
    base = str(endpoint or "").strip()
    if not base:
        raise CloudMirrorError(tr("report.join_endpoint.text_7c5a198409"))
    return urllib.parse.urljoin(base.rstrip("/") + "/", route.lstrip("/"))


def _headers(token: str = "", device_hash: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "OnionProtocol CloudMirror/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    device = str(device_hash or "").strip() or stable_device_hash()
    if device:
        headers["X-Onion-Device"] = device
    return headers


def _download_headers(url: str, config: CloudMirrorConfig) -> dict[str, str]:
    headers = {"User-Agent": "OnionProtocol CloudMirror/1.0"}
    device = str(config.device_hash or "").strip() or stable_device_hash()
    if device:
        headers["X-Onion-Device"] = device
    if not config.token:
        return headers
    try:
        download_host = urllib.parse.urlparse(url).netloc.lower()
        endpoint_host = urllib.parse.urlparse(config.endpoint).netloc.lower()
    except Exception:
        return headers
    if download_host and endpoint_host and download_host == endpoint_host:
        headers["Authorization"] = f"Bearer {config.token}"
    return headers


def _post_json(url: str, payload: dict, *, token: str = "", device_hash: str = "", timeout: float = 30.0) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=_headers(token, device_hash), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise CloudMirrorError(tr("report.post_json.text_0b74c5845e", value1=exc.code, value2=detail)) from exc
    except urllib.error.URLError as exc:
        raise CloudMirrorError(tr("report.post_json.text_7b59ccbe5a", value1=exc)) from exc
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception as exc:
        raise CloudMirrorError(tr("report.post_json.text_97c4b0c4d3")) from exc
    if not isinstance(data, dict):
        raise CloudMirrorError(tr("report.post_json.text_0469293f8d"))
    return data


def _exception_chain(exc: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    pending: list[BaseException] = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        chain.append(current)
        for nested in (getattr(current, "__cause__", None), getattr(current, "__context__", None), getattr(current, "reason", None)):
            if isinstance(nested, BaseException):
                pending.append(nested)
    return chain


def _member_status_error_category(exc: BaseException) -> str:
    chain = _exception_chain(exc)
    text = " ".join(str(item) for item in chain).casefold()
    code_match = re.search(
        r"\b(unauthorized|service_not_configured|key_revoked|key_inactive|device_limit_exceeded|missing_device_hash)\b",
        text,
    )
    code = code_match.group(1) if code_match else ""
    if code == "unauthorized":
        return "invalid_key"
    if code in {"key_revoked", "key_inactive"}:
        return "inactive_key"
    if code == "device_limit_exceeded":
        return "device_limit"
    if code == "missing_device_hash":
        return "device_identity"
    if code == "service_not_configured":
        return "server"

    http_error = next((item for item in chain if isinstance(item, urllib.error.HTTPError)), None)
    http_status = int(getattr(http_error, "code", 0) or 0)
    if not http_status:
        match = re.search(r"\bhttp\s+(\d{3})\b", text)
        http_status = int(match.group(1)) if match else 0
    if http_status == 401:
        return "invalid_key"
    if http_status == 403:
        return "access_denied"
    if http_status == 429:
        return "rate_limited"
    if http_status >= 500:
        return "server"

    if any(isinstance(item, socket.gaierror) for item in chain) or any(
        marker in text for marker in ("getaddrinfo failed", "name or service not known", "nodename nor servname")
    ):
        return "dns"
    if any(isinstance(item, ssl.SSLError) for item in chain) or any(
        marker in text for marker in ("certificate verify failed", "ssl:", "tls")
    ):
        return "tls"
    if any(isinstance(item, (TimeoutError, socket.timeout)) for item in chain) or "timed out" in text:
        return "timeout"
    if any(isinstance(item, ConnectionRefusedError) for item in chain) or any(
        marker in text for marker in ("winerror 10061", "connection refused", "actively refused")
    ):
        return "connection_refused"
    if any(isinstance(item, (ConnectionError, urllib.error.URLError)) for item in chain) or any(
        marker in text for marker in ("connection reset", "remote host", "network is unreachable", "network unreachable")
    ):
        return "network"
    return "unknown"


def _member_status_error_detail(exc: BaseException) -> str:
    chain = _exception_chain(exc)
    useful = next((str(item).strip() for item in reversed(chain) if str(item).strip()), str(exc).strip())
    return " ".join(useful.split())[:300]


def _entry_from_dict(data: dict) -> CloudMirrorEntry:
    migrations = data.get("migration_guids") or data.get("aliases") or []
    if not isinstance(migrations, list):
        migrations = []
    candidates = data.get("candidates") or []
    if not isinstance(candidates, list):
        candidates = []
    kind = str(data.get("kind") or ("shader" if data.get("shader_name") else "guid") or "guid").strip().lower()
    shader_name = str(data.get("shader_name") or data.get("shader") or data.get("expected_shader") or "")
    guid = normalize_guid(data.get("guid") or data.get("expected_guid"))
    return CloudMirrorEntry(
        guid=guid,
        status=str(data.get("status") or "not_found").strip().lower(),
        kind=kind,
        shader_name=shader_name,
        name=str(data.get("name") or ""),
        version=str(data.get("version") or ""),
        author=str(data.get("author") or ""),
        size=int(data.get("size") or 0),
        sha256=str(data.get("sha256") or "").strip().lower(),
        ticket=str(data.get("ticket") or ""),
        download_url=str(data.get("download_url") or data.get("url") or ""),
        primary_guid=normalize_guid(data.get("primary_guid") or guid),
        migration_guids=[normalize_guid(item) for item in migrations if normalize_guid(item)],
        match_confidence=str(data.get("match_confidence") or data.get("confidence") or "").strip().lower(),
        candidates=[item for item in candidates if isinstance(item, dict)],
        expected_guid=normalize_guid(data.get("expected_guid") or guid),
        expected_category=str(
            data.get("expected_category") or data.get("category") or ""
        ).strip(),
        expected_slot=str(data.get("expected_slot") or data.get("slot") or "").strip(),
        expected_property_name=str(
            data.get("expected_property_name") or data.get("property_name") or ""
        ).strip(),
        expected_shader=str(data.get("expected_shader") or shader_name),
        expires_at=float(data.get("expires_at") or 0.0),
    )


def _requirement_payload(requirements: Iterable[object]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for raw in requirements:
        if isinstance(raw, dict):
            guid = normalize_guid(raw.get("guid"))
            category = str(raw.get("category") or raw.get("category_no") or "").strip()
            slot = str(raw.get("slot") or raw.get("id") or "").strip()
            property_name = str(raw.get("property_name") or raw.get("property") or "").strip()
        else:
            guid = normalize_guid(getattr(raw, "guid", ""))
            category = str(getattr(raw, "category", "") or "").strip()
            slot = str(getattr(raw, "slot", "") or "").strip()
            property_name = str(getattr(raw, "property_name", "") or "").strip()
        if not guid or not valid_guid(guid):
            continue
        key = (guid, category, slot, property_name)
        if key in seen:
            continue
        seen.add(key)
        item = {"guid": guid}
        if category:
            item["category"] = category
        if slot:
            item["slot"] = slot
        if property_name:
            item["property_name"] = property_name
        out.append(item)
    return out


def _shader_payload(shaders: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in shaders:
        text = str(raw or "").strip()
        key = normalize_shader_name(text)
        if not text or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def resolve_cloud_mirror_guids(
    guids: Iterable[str],
    config: CloudMirrorConfig,
    *,
    post_json: Callable[[str, dict], dict] | None = None,
) -> CloudMirrorResolveResult:
    unique: list[str] = []
    seen: set[str] = set()
    for raw in guids:
        guid = normalize_guid(raw)
        if not guid or guid in seen:
            continue
        if not valid_guid(guid):
            continue
        seen.add(guid)
        unique.append(guid)
    result = CloudMirrorResolveResult()
    if not unique:
        return result
    if not config.is_ready:
        result.errors.append(tr("report.resolve_cloud_mirror_guids.text_17f0fa5e5d"))
        return result

    limit = max(1, min(MAX_RESOLVE_GUIDS, int(config.max_guids_per_request or MAX_RESOLVE_GUIDS)))
    sender = post_json or (lambda url, payload: _post_json(url, payload, token=config.token, device_hash=config.device_hash, timeout=config.timeout))
    url = _join_endpoint(config.endpoint, "/resolve")
    for start in range(0, len(unique), limit):
        chunk = unique[start:start + limit]
        try:
            data = sender(url, {"guids": chunk})
        except Exception as exc:
            result.errors.append(str(exc))
            continue
        raw_entries = data.get("results") or data.get("entries") or []
        if not isinstance(raw_entries, list):
            result.errors.append(tr("report.resolve_cloud_mirror_guids.text_446fd9e245"))
            continue
        result.entries.extend(_entry_from_dict(item) for item in raw_entries if isinstance(item, dict))
    return result


def resolve_cloud_mirror_v2(
    requirements: Iterable[object],
    shaders: Iterable[str],
    config: CloudMirrorConfig,
    *,
    post_json: Callable[[str, dict], dict] | None = None,
) -> CloudMirrorResolveResult:
    reqs = _requirement_payload(requirements)
    shader_names = _shader_payload(shaders)
    result = CloudMirrorResolveResult()
    if not reqs and not shader_names:
        return result
    if not config.is_ready:
        result.errors.append(tr("report.resolve_cloud_mirror_guids.text_17f0fa5e5d"))
        return result

    limit = max(1, min(MAX_RESOLVE_GUIDS, int(config.max_guids_per_request or MAX_RESOLVE_GUIDS)))
    sender = post_json or (lambda url, payload: _post_json(url, payload, token=config.token, device_hash=config.device_hash, timeout=config.timeout))
    url = _join_endpoint(config.endpoint, "/resolve")
    for start in range(0, max(len(reqs), len(shader_names)), limit):
        payload = {
            "api_version": 2,
            "requirements": reqs[start:start + limit],
            "shaders": shader_names[start:start + limit],
        }
        try:
            data = sender(url, payload)
        except Exception as exc:
            result.errors.append(str(exc))
            continue
        raw_entries = data.get("results") or data.get("entries") or []
        if not isinstance(raw_entries, list):
            result.errors.append(tr("report.resolve_cloud_mirror_guids.text_446fd9e245"))
            continue
        result.entries.extend(_entry_from_dict(item) for item in raw_entries if isinstance(item, dict))
    return result


def request_cloud_mirror_download_url(
    entry: CloudMirrorEntry,
    config: CloudMirrorConfig,
    *,
    post_json: Callable[[str, dict], dict] | None = None,
) -> str:
    if _download_ticket_needs_refresh(entry):
        _refresh_cloud_mirror_download_ticket(entry, config, post_json=post_json)
    if entry.download_url:
        return entry.download_url
    if not entry.ticket:
        request_cloud_mirror_candidate_ticket(entry, config, post_json=post_json)
        if entry.download_url:
            return entry.download_url
    if not entry.ticket:
        raise CloudMirrorError(tr("report.request_cloud_mirror_download_url.text_dd832343d6"))
    sender = post_json or (lambda url, payload: _post_json(url, payload, token=config.token, device_hash=config.device_hash, timeout=config.timeout))
    data = sender(
        _join_endpoint(config.endpoint, "/download"),
        {
            "ticket": entry.ticket,
            "guid": entry.guid,
            "sha256": entry.sha256,
            "kind": entry.kind,
            "shader_name": entry.shader_name,
        },
    )
    url = str(data.get("download_url") or data.get("url") or "").strip()
    if not url:
        raise CloudMirrorError(tr("report.request_cloud_mirror_download_url.text_9b4a399539"))
    return url


def _download_ticket_needs_refresh(
    entry: CloudMirrorEntry,
    *,
    now: float | None = None,
) -> bool:
    expires_at = float(entry.expires_at or 0.0)
    if expires_at <= 0 or not entry.sha256:
        return False
    current = time.time() if now is None else float(now)
    return expires_at <= current + DOWNLOAD_TICKET_REFRESH_SKEW_SECONDS


def _refresh_cloud_mirror_download_ticket(
    entry: CloudMirrorEntry,
    config: CloudMirrorConfig,
    *,
    post_json: Callable[[str, dict], dict] | None = None,
) -> CloudMirrorEntry:
    if not entry.sha256:
        raise CloudMirrorError(tr("report.request_cloud_mirror_candidate_ticket.text_db10223356"))
    entry.ticket = ""
    entry.download_url = ""
    entry.expires_at = 0.0
    return request_cloud_mirror_candidate_ticket(entry, config, post_json=post_json)


def _read_download_http_error(exc: urllib.error.HTTPError) -> tuple[str, str]:
    try:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
    except Exception:
        detail = ""
    error_code = ""
    try:
        payload = json.loads(detail)
        if isinstance(payload, dict):
            error_code = str(payload.get("error") or "").strip()
    except Exception:
        pass
    return error_code, detail


def request_cloud_mirror_candidate_ticket(
    entry: CloudMirrorEntry,
    config: CloudMirrorConfig,
    *,
    post_json: Callable[[str, dict], dict] | None = None,
) -> CloudMirrorEntry:
    if not entry.sha256:
        raise CloudMirrorError(tr("report.request_cloud_mirror_candidate_ticket.text_db10223356"))
    sender = post_json or (lambda url, payload: _post_json(url, payload, token=config.token, device_hash=config.device_hash, timeout=config.timeout))
    kind = str(entry.kind or ("shader" if entry.shader_name else "guid") or "guid").strip().lower()
    payload: dict[str, object] = {
        "kind": kind,
        "sha256": entry.sha256,
    }
    if kind == "shader":
        payload["shader_name"] = entry.shader_name or entry.expected_shader
    else:
        payload["guid"] = entry.guid or entry.expected_guid
    data = sender(_join_endpoint(config.endpoint, "/resolve/candidate"), payload)
    updated = _entry_from_dict(data)
    if not (updated.ticket or updated.download_url):
        raise CloudMirrorError(tr("report.request_cloud_mirror_candidate_ticket.text_48d60c2ed1"))
    entry.guid = updated.guid or entry.guid
    entry.status = updated.status or entry.status
    entry.kind = updated.kind or entry.kind
    entry.shader_name = updated.shader_name or entry.shader_name
    entry.name = updated.name or entry.name
    entry.version = updated.version or entry.version
    entry.author = updated.author or entry.author
    entry.size = updated.size or entry.size
    entry.sha256 = updated.sha256 or entry.sha256
    entry.ticket = updated.ticket
    entry.download_url = updated.download_url
    entry.primary_guid = updated.primary_guid or entry.primary_guid
    entry.migration_guids = updated.migration_guids or entry.migration_guids
    entry.match_confidence = updated.match_confidence or entry.match_confidence
    entry.expected_guid = updated.expected_guid or entry.expected_guid
    entry.expected_shader = updated.expected_shader or entry.expected_shader
    entry.expires_at = updated.expires_at or entry.expires_at
    return entry


def get_cloud_member_status(
    config: CloudMirrorConfig,
    *,
    post_json: Callable[[str, dict], dict] | None = None,
) -> dict:
    endpoint = str(config.endpoint or "").strip()
    token = str(config.token or "").strip()
    if not endpoint:
        raise CloudMirrorError(tr("report.join_endpoint.text_7c5a198409"))
    if not token:
        raise CloudMirrorError(tr("report.get_cloud_member_status.text_08e59d4f6b"))
    sender = post_json or (lambda url, payload: _post_json(url, payload, token=token, device_hash=config.device_hash, timeout=config.timeout))
    url = _join_endpoint(endpoint, "/member/status")
    last_error: BaseException | None = None
    attempts = 0
    for attempts in range(1, MEMBER_STATUS_CHECK_ATTEMPTS + 1):
        try:
            return sender(url, {})
        except Exception as exc:
            last_error = exc
            category = _member_status_error_category(exc)
            if category not in {"connection_refused", "network", "timeout", "dns", "tls", "rate_limited", "server"}:
                break
            if attempts < MEMBER_STATUS_CHECK_ATTEMPTS:
                time.sleep(0.35 * attempts)
    assert last_error is not None
    raise CloudMemberStatusError(
        _member_status_error_category(last_error),
        _member_status_error_detail(last_error),
        attempts=attempts,
    ) from last_error


def _safe_filename(name: str, guid: str) -> str:
    filename = Path(str(name or "")).name.strip()
    if not filename:
        filename = f"{guid or 'cloud-mod'}.zipmod"
    invalid = '<>:"/\\|?*'
    filename = "".join("_" if ch in invalid or ord(ch) < 32 else ch for ch in filename).strip(" .")
    if not filename.lower().endswith((".zipmod", ".zip")):
        filename += ".zipmod"
    return filename or f"{guid or 'cloud-mod'}.zipmod"


def _unique_destination(directory: Path, filename: str) -> Path:
    target = directory / filename
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    for index in range(1, 10000):
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    raise FileExistsError(tr("report.unique_destination.text_0f69afd131", value1=target))


def _reserve_download_destination(directory: Path, filename: str) -> tuple[Path, Path]:
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    for index in range(10000):
        candidate_name = filename if index == 0 else f"{stem} ({index}){suffix}"
        target = directory / candidate_name
        temp = target.with_name(target.name + ".download")
        if target.exists():
            continue
        try:
            descriptor = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        os.close(descriptor)
        return target, temp
    raise FileExistsError(tr("report.unique_destination.text_0f69afd131", value1=directory / filename))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _validate_downloaded_zipmod(path: Path, entry: CloudMirrorEntry) -> tuple[bool, str]:
    manifest = read_zipmod_manifest(path)
    if not manifest:
        return False, tr("report.validate_downloaded_zipmod.text_e5235f979d")
    manifest_guid = normalize_guid(manifest.get("guid"))
    accepted = {normalize_guid(entry.guid), normalize_guid(entry.primary_guid)}
    accepted.update(normalize_guid(item) for item in entry.migration_guids)
    accepted.discard("")
    if accepted and manifest_guid not in accepted:
        return False, tr("report.validate_downloaded_zipmod.text_e2c776f537", value1=manifest_guid or '-', value2=', '.join(sorted(accepted)))
    expected_shader = str(entry.expected_shader or entry.shader_name or "").strip()
    if expected_shader:
        shaders = {normalize_shader_name(item) for item in (manifest.get("material_editor_shaders") or [])}
        if normalize_shader_name(expected_shader) not in shaders:
            return False, tr("report.validate_downloaded_zipmod.text_0e2fadcee0", value1=expected_shader)
    return True, ""


def download_cloud_mirror_entry(
    entry: CloudMirrorEntry,
    config: CloudMirrorConfig,
    destination_dir: str | Path,
    *,
    post_json: Callable[[str, dict], dict] | None = None,
    urlopen: Callable | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> CloudMirrorDownloadResult:
    result = CloudMirrorDownloadResult(entry=entry)
    if not entry.available:
        result.error = tr("report.download_cloud_mirror_entry.text_7da1e977c9")
        return result
    target_dir = Path(destination_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = _safe_filename(entry.name, entry.guid)
    try:
        target, temp = _reserve_download_destination(target_dir, filename)
    except Exception as exc:
        result.error = str(exc)
        return result
    opener = urlopen or urllib.request.urlopen
    try:
        for attempt in range(2):
            try:
                url = request_cloud_mirror_download_url(entry, config, post_json=post_json)
                request = urllib.request.Request(url, headers=_download_headers(url, config))
                with opener(request, timeout=config.timeout) as response, temp.open("wb") as output:
                    total_size = int(entry.size or 0)
                    if total_size <= 0:
                        try:
                            header_size = response.headers.get("Content-Length")  # type: ignore[attr-defined]
                            total_size = int(header_size or 0)
                        except Exception:
                            total_size = 0
                    downloaded_size = 0
                    if progress_callback:
                        progress_callback(downloaded_size, total_size)
                    while True:
                        block = response.read(1024 * 1024)
                        if not block:
                            break
                        output.write(block)
                        downloaded_size += len(block)
                        if progress_callback:
                            progress_callback(downloaded_size, total_size)
                break
            except urllib.error.HTTPError as exc:
                error_code, detail = _read_download_http_error(exc)
                if attempt == 0 and error_code == "ticket_expired" and entry.sha256:
                    temp.unlink(missing_ok=True)
                    _refresh_cloud_mirror_download_ticket(entry, config, post_json=post_json)
                    continue
                message = error_code or detail or str(exc.reason or "HTTP error")
                raise CloudMirrorError(f"HTTP Error {exc.code}: {message}") from exc
        digest = _sha256_file(temp)
        result.sha256 = digest
        if entry.sha256 and digest.lower() != entry.sha256.lower():
            temp.unlink(missing_ok=True)
            result.error = tr("report.download_cloud_mirror_entry.text_c084a1aeec")
            return result
        ok, message = _validate_downloaded_zipmod(temp, entry)
        if not ok:
            temp.unlink(missing_ok=True)
            result.error = message
            return result
        temp.replace(target)
        result.path = str(target)
        result.ok = True
        return result
    except Exception as exc:
        temp.unlink(missing_ok=True)
        result.error = str(exc)
        return result
