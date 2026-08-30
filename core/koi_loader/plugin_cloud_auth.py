"""Guest device identity and signed API requests for the plugin cloud."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from .plugin_cloud_catalog import PluginCloudConfig, PluginCloudCatalogError, default_plugin_cloud_cache_dir


SIGNATURE_WINDOW_SECONDS = 300


class PluginCloudAuthError(RuntimeError):
    def __init__(self, code: str, detail: str = "", *, status: int = 0) -> None:
        super().__init__(detail or code)
        self.code = str(code)
        self.detail = str(detail)
        self.status = int(status)


@dataclass
class PluginCloudIdentity:
    installation_id: str
    device_id: str
    public_key_pem: str
    private_key_pem: bytes
    device_hash: str
    auth_mode: str = "guest"


def canonical_request_bytes(
    method: str,
    path: str,
    body_sha256: str,
    timestamp: str,
    nonce: str,
    device_id: str,
) -> bytes:
    normalized_path = "/" + str(path or "").split("?", 1)[0].lstrip("/")
    return "\n".join((
        str(method or "GET").upper(),
        normalized_path,
        str(body_sha256).casefold(),
        str(timestamp),
        str(nonce),
        str(device_id),
    )).encode("utf-8")


def plugin_cloud_identity_path(config: PluginCloudConfig) -> Path:
    root = Path(config.cache_dir).expanduser() if config.cache_dir else default_plugin_cloud_cache_dir()
    return root / "device_identity.json"


def load_or_create_plugin_cloud_identity(config: PluginCloudConfig) -> PluginCloudIdentity:
    path = plugin_cloud_identity_path(config)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            private_key = _unprotect(base64.b64decode(str(data["private_key"])))
            identity = PluginCloudIdentity(
                installation_id=str(data["installation_id"]),
                device_id=str(data.get("device_id") or config.device_id or ""),
                public_key_pem=str(data["public_key_pem"]),
                private_key_pem=private_key,
                device_hash=str(data.get("device_hash") or _stable_device_hash()),
                auth_mode=str(data.get("auth_mode") or "guest"),
            )
            _validate_identity(identity)
            return identity
        except Exception as exc:
            raise PluginCloudAuthError("identity_invalid", str(exc)) from exc
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        private_key = Ed25519PrivateKey.generate()
        private_pem = private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        public_pem = private_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
    except Exception as exc:
        raise PluginCloudAuthError("crypto_unavailable", str(exc)) from exc
    identity = PluginCloudIdentity(
        installation_id=uuid.uuid4().hex,
        device_id=str(config.device_id or ""),
        public_key_pem=public_pem,
        private_key_pem=private_pem,
        device_hash=_stable_device_hash(),
    )
    save_plugin_cloud_identity(config, identity)
    return identity


def save_plugin_cloud_identity(config: PluginCloudConfig, identity: PluginCloudIdentity) -> None:
    _validate_identity(identity)
    path = plugin_cloud_identity_path(config)
    payload = {
        "schema": 1,
        "installation_id": identity.installation_id,
        "device_id": identity.device_id,
        "device_hash": identity.device_hash,
        "auth_mode": identity.auth_mode,
        "public_key_pem": identity.public_key_pem,
        "private_key": base64.b64encode(_protect(identity.private_key_pem)).decode("ascii"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(temp, 0o600)
        except OSError:
            pass
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def signed_headers(
    identity: PluginCloudIdentity,
    method: str,
    path: str,
    body: bytes = b"",
    *,
    timestamp: int | None = None,
    nonce: str | None = None,
    registration: bool = False,
) -> dict[str, str]:
    body_hash = hashlib.sha256(body).hexdigest()
    timestamp_text = str(int(time.time() if timestamp is None else timestamp))
    nonce_text = str(nonce or secrets.token_urlsafe(18))
    device = identity.installation_id if registration else identity.device_id
    if not device:
        raise PluginCloudAuthError("device_not_registered")
    try:
        from cryptography.hazmat.primitives import serialization

        key = serialization.load_pem_private_key(identity.private_key_pem, password=None)
        signature = key.sign(canonical_request_bytes(method, path, body_hash, timestamp_text, nonce_text, device))
    except Exception as exc:
        raise PluginCloudAuthError("request_sign_failed", str(exc)) from exc
    return {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "OnionProtocol PluginCloud/1.0",
        "X-Onion-Device": device,
        "X-Onion-Timestamp": timestamp_text,
        "X-Onion-Nonce": nonce_text,
        "X-Onion-Content-SHA256": body_hash,
        "X-Onion-Signature": base64.b64encode(signature).decode("ascii"),
    }


def register_plugin_cloud_device(
    config: PluginCloudConfig,
    identity: PluginCloudIdentity,
    *,
    app_version: str = "",
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> PluginCloudIdentity:
    if identity.device_id:
        return identity
    path = "/v1/devices/register"
    payload = {
        "installation_id": identity.installation_id,
        "device_hash": identity.device_hash,
        "public_key": identity.public_key_pem,
        "app_version": str(app_version or ""),
        "auth_mode": "guest",
    }
    data = plugin_cloud_api_request(
        config,
        identity,
        "POST",
        path,
        payload,
        registration=True,
        urlopen=urlopen,
    )
    device_id = str(data.get("device_id") or "").strip()
    if not device_id:
        raise PluginCloudAuthError("registration_invalid")
    identity.device_id = device_id
    config.device_id = device_id
    save_plugin_cloud_identity(config, identity)
    return identity


def plugin_cloud_api_request(
    config: PluginCloudConfig,
    identity: PluginCloudIdentity | None,
    method: str,
    path: str,
    payload: Mapping[str, object] | None = None,
    *,
    registration: bool = False,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> dict[str, object]:
    body = b"" if payload is None else json.dumps(dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    route = "/" + str(path or "").lstrip("/")
    base_path = urllib.parse.urlsplit(config.api_endpoint).path.rstrip("/")
    if base_path and route.startswith(base_path + "/"):
        relative = route[len(base_path):]
    elif route.startswith("/v1/") and base_path == "/v1":
        relative = route[3:]
    else:
        relative = route
    url = config.api_endpoint.rstrip("/") + "/" + relative.lstrip("/")
    if config.auth_mode == "none":
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "OnionProtocol PluginCloud/1.0",
        }
    else:
        if identity is None:
            raise PluginCloudAuthError("identity_required")
        headers = signed_headers(identity, method, route, body, registration=registration)
    request = urllib.request.Request(
        url,
        data=body if method.upper() not in {"GET", "HEAD"} else None,
        headers=headers,
        method=method.upper(),
    )
    try:
        response = urlopen(request, timeout=config.timeout)
        with response:
            raw = response.read(1024 * 1024 + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        code = _response_error_code(detail) or "http_error"
        raise PluginCloudAuthError(code, detail, status=int(exc.code)) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise PluginCloudAuthError("network", str(exc)) from exc
    if len(raw) > 1024 * 1024:
        raise PluginCloudAuthError("response_too_large")
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise PluginCloudAuthError("response_invalid", str(exc)) from exc
    if not isinstance(data, dict):
        raise PluginCloudAuthError("response_invalid")
    if data.get("error"):
        raise PluginCloudAuthError(str(data.get("error")), str(data.get("detail") or ""))
    return data


def request_plugin_download_ticket(
    config: PluginCloudConfig,
    identity: PluginCloudIdentity | None,
    *,
    package_id: str,
    release_id: str,
    artifact_id: str,
    catalog_sha256: str,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> dict[str, object]:
    return plugin_cloud_api_request(config, identity, "POST", "/v1/plugins/ticket", {
        "package_id": package_id,
        "release_id": release_id,
        "artifact_id": artifact_id,
        "catalog_sha256": catalog_sha256,
    }, urlopen=urlopen)


def consume_plugin_download_ticket(
    config: PluginCloudConfig,
    identity: PluginCloudIdentity | None,
    ticket: str,
    *,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> dict[str, object]:
    safe_ticket = urllib.parse.quote(str(ticket or ""), safe="")
    return plugin_cloud_api_request(config, identity, "GET", f"/v1/plugins/download/{safe_ticket}", urlopen=urlopen)


def get_plugin_cloud_device_status(
    config: PluginCloudConfig,
    identity: PluginCloudIdentity,
    *,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> dict[str, object]:
    return plugin_cloud_api_request(config, identity, "GET", "/v1/device/status", urlopen=urlopen)


def verify_signed_request(
    public_key_pem: str | bytes,
    method: str,
    path: str,
    body: bytes,
    headers: Mapping[str, str],
    *,
    expected_device: str = "",
    now: int | None = None,
) -> tuple[str, str, int]:
    normalized = {str(key).casefold(): str(value) for key, value in headers.items()}
    device = normalized.get("x-onion-device", "")
    timestamp_text = normalized.get("x-onion-timestamp", "")
    nonce = normalized.get("x-onion-nonce", "")
    body_hash = normalized.get("x-onion-content-sha256", "")
    signature_text = normalized.get("x-onion-signature", "")
    if expected_device and device != expected_device:
        raise PluginCloudAuthError("device_mismatch")
    try:
        timestamp = int(timestamp_text)
    except ValueError as exc:
        raise PluginCloudAuthError("timestamp_invalid") from exc
    current = int(time.time() if now is None else now)
    if abs(current - timestamp) > SIGNATURE_WINDOW_SECONDS:
        raise PluginCloudAuthError("timestamp_expired")
    expected_hash = hashlib.sha256(body).hexdigest()
    if not secrets.compare_digest(body_hash.casefold(), expected_hash):
        raise PluginCloudAuthError("body_hash_mismatch")
    if not device or not nonce or len(nonce) > 200 or not signature_text:
        raise PluginCloudAuthError("signature_headers_missing")
    try:
        from cryptography.hazmat.primitives import serialization

        public_key = serialization.load_pem_public_key(public_key_pem.encode("utf-8") if isinstance(public_key_pem, str) else public_key_pem)
        public_key.verify(
            base64.b64decode(signature_text, validate=True),
            canonical_request_bytes(method, path, expected_hash, timestamp_text, nonce, device),
        )
    except PluginCloudAuthError:
        raise
    except Exception as exc:
        raise PluginCloudAuthError("signature_invalid", str(exc)) from exc
    return device, nonce, timestamp


def _response_error_code(detail: str) -> str:
    try:
        data = json.loads(detail)
        return str(data.get("error") or "") if isinstance(data, dict) else ""
    except Exception:
        return ""


def _validate_identity(identity: PluginCloudIdentity) -> None:
    if not identity.installation_id or not identity.public_key_pem or not identity.private_key_pem or not identity.device_hash:
        raise PluginCloudAuthError("identity_incomplete")
    try:
        from cryptography.hazmat.primitives import serialization

        private = serialization.load_pem_private_key(identity.private_key_pem, password=None)
        public = serialization.load_pem_public_key(identity.public_key_pem.encode("ascii"))
        probe = b"onion-plugin-cloud-identity"
        public.verify(private.sign(probe), probe)
    except Exception as exc:
        raise PluginCloudAuthError("identity_key_mismatch", str(exc)) from exc


def _stable_device_hash() -> str:
    from core.device_identity import stable_device_hash

    return stable_device_hash()


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data)
    return _DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _protect(data: bytes) -> bytes:
    if os.name != "nt":
        return b"plain-v1\0" + data
    source, source_buffer = _blob(data)
    output = _DATA_BLOB()
    description = "OnionProtocol Plugin Cloud Identity"
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(source), description, None, None, None, 0, ctypes.byref(output)
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)
        del source_buffer


def _unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        if not data.startswith(b"plain-v1\0"):
            raise PluginCloudAuthError("identity_protection_mismatch")
        return data[len(b"plain-v1\0"):]
    source, source_buffer = _blob(data)
    output = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(source), None, None, None, None, 0, ctypes.byref(output)
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)
        del source_buffer


__all__ = [
    "PluginCloudAuthError", "PluginCloudIdentity", "canonical_request_bytes", "consume_plugin_download_ticket",
    "get_plugin_cloud_device_status", "load_or_create_plugin_cloud_identity", "plugin_cloud_api_request",
    "register_plugin_cloud_device", "request_plugin_download_ticket", "save_plugin_cloud_identity",
    "signed_headers", "verify_signed_request",
]
