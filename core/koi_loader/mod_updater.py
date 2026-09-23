"""Safe compatibility layer for KKManager modpack update manifests.

The module deliberately keeps remote discovery, diffing, and applying separate.
Discovery can be tested with cached XML/listing data while applying always stages
and verifies files before touching the game directory.
"""

from __future__ import annotations

import atexit
import base64
import ftplib
import hashlib
import hmac
import json
import os
import posixpath
import shutil
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Mapping

from app.i18n import tr

from .sideloader_cache import clear_sideloader_zipmod_cache, check_running_game_processes
from .zipmod_cache import (
    _connect,
    add_zipmods_to_global_index,
    default_cache_path,
)
from .zipmod_remote import parse_sideloader_autoindex
from .mod_update_sources import MegacmdAdapter, redact_source_url, source_kind, source_ref


KKMANAGER_UPDATE_SOURCES_URL = (
    "https://raw.githubusercontent.com/IllusionMods/KKManager/master/"
    "src/KKManager.Updater/sources.config"
)
UPDATE_MANIFEST_NAMES = ("Updates.xml", "Updates1.xml", "Updates2.xml")
UPDATE_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_update_sources (
    source_url TEXT PRIMARY KEY,
    priority INTEGER NOT NULL DEFAULT 0,
    last_status TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    fetched_at REAL NOT NULL DEFAULT 0,
    payload TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS mod_update_manifests (
    source_url TEXT NOT NULL,
    manifest_name TEXT NOT NULL,
    body_hash TEXT NOT NULL DEFAULT '',
    fetched_at REAL NOT NULL DEFAULT 0,
    body TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(source_url, manifest_name)
);
CREATE TABLE IF NOT EXISTS mod_update_remote_files (
    source_url TEXT NOT NULL,
    manifest_guid TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    remote_url TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    modified_at REAL NOT NULL DEFAULT 0,
    payload TEXT NOT NULL DEFAULT '{}',
    fetched_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY(source_url, manifest_guid, relative_path)
);
CREATE INDEX IF NOT EXISTS idx_mod_update_remote_guid
    ON mod_update_remote_files(manifest_guid);
"""


ProgressCallback = Callable[[str, int, int, str], bool]
# KKManager's public FTP endpoints limit the number of control/data
# connections per client address.  Keep directory walks serialized while
# allowing the surrounding comparison work to remain parallel.
_FTP_LIST_SEMAPHORE = threading.BoundedSemaphore(1)
_FTP_LIST_RETRY_DELAYS = (0.5, 1.0, 2.0)
_MONOTORRENT_SEED_PROCESSES: set[subprocess.Popen] = set()
_MONOTORRENT_SEED_LOCK = threading.Lock()
_ACTIVE_HTTP_RESPONSES: set[object] = set()
_ACTIVE_FTP_CONNECTIONS: set[ftplib.FTP] = set()
_ACTIVE_NETWORK_LOCK = threading.Lock()


def cancel_active_mod_update_transfers() -> None:
    """Interrupt blocking network reads immediately when the user cancels."""
    with _ACTIVE_NETWORK_LOCK:
        responses = list(_ACTIVE_HTTP_RESPONSES)
        ftp_connections = list(_ACTIVE_FTP_CONNECTIONS)
    for response in responses:
        try:
            response.close()
        except Exception:
            pass
    for ftp in ftp_connections:
        try:
            ftp.close()
        except Exception:
            pass


def _stop_monotorrent_seed_processes() -> None:
    with _MONOTORRENT_SEED_LOCK:
        processes = list(_MONOTORRENT_SEED_PROCESSES)
        _MONOTORRENT_SEED_PROCESSES.clear()
    for process in processes:
        try:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
            except OSError:
                pass


atexit.register(_stop_monotorrent_seed_processes)


def _redacted_error(value: object) -> str:
    text = str(value or "")
    parts = []
    for token in text.split(" "):
        if "://" in token:
            token = redact_source_url(token.rstrip(",;")) + token[len(token.rstrip(",;")):]
        parts.append(token)
    return " ".join(parts)


class ModUpdateTransferControl:
    """Thread-safe pause/cancel controller shared by UI and transfer backends.

    Transfer processes are stopped while paused and restarted against their
    backend state on resume. Stream downloads wait between chunks, preserving
    their ``.part`` file for a byte-range resume.
    """

    def __init__(self) -> None:
        self._resume = threading.Event()
        self._resume.set()
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._processes: set[subprocess.Popen] = set()

    @property
    def paused(self) -> bool:
        return not self._resume.is_set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def pause(self) -> None:
        self._resume.clear()
        self._stop_processes()

    def resume(self) -> None:
        self._resume.set()

    def cancel(self) -> None:
        self._cancelled.set()
        self._resume.set()
        self._stop_processes()
        cancel_active_mod_update_transfers()

    def wait(self, external_cancel: Callable[[], bool] | None = None) -> None:
        while not self._resume.wait(0.1):
            if self.cancelled or (external_cancel and external_cancel()):
                raise InterruptedError("cancelled")
        if self.cancelled or (external_cancel and external_cancel()):
            raise InterruptedError("cancelled")

    def register(self, process: subprocess.Popen) -> None:
        with self._lock:
            self._processes.add(process)

    def unregister(self, process: subprocess.Popen) -> None:
        with self._lock:
            self._processes.discard(process)

    def _stop_processes(self) -> None:
        with self._lock:
            processes = list(self._processes)
        for process in processes:
            try:
                if process.poll() is None:
                    process.terminate()
            except OSError:
                continue


@dataclass
class ModUpdateSource:
    url: str
    priority: int = 0
    status: str = "unknown"
    error: str = ""
    fetched_at: float = 0.0


@dataclass
class ModUpdateContentHash:
    relative_path: str
    file_hash: int = 0
    sb3u_hash: int = 0


@dataclass
class ModUpdateCondition:
    kind: str
    operand: str = ""


@dataclass
class ModUpdateManifest:
    source_url: str
    guid: str
    name: str
    client_path: str
    server_path: str = ""
    recursive: bool = False
    remove_extra_client_files: bool = False
    versioning: str = "size"
    content_hashes: list[ModUpdateContentHash] = field(default_factory=list)
    supported_games: list[str] = field(default_factory=list)
    conditions: list[ModUpdateCondition] = field(default_factory=list)
    expands_guid: str = ""
    torrent_file_name: str = ""
    torrent_server_path: str = ""
    install_by_default: str = "never"
    modified_at: float = 0.0
    discovery_priority: int = 0
    source_supported: bool = True
    unsupported_reason: str = ""
    alternative_sources: list["ModUpdateManifest"] = field(default_factory=list, repr=False)
    source_label: str = ""
    manifest_version: int = 5
    torrent_artifact: dict[str, object] = field(default_factory=dict, repr=False)

    @property
    def target_relative_path(self) -> str:
        return _normalize_relative_path(self.client_path, allow_empty=True)


@dataclass
class ModUpdateRemoteFile:
    source_url: str
    manifest_guid: str
    relative_path: str
    remote_url: str
    size: int = 0
    modified_at: float = 0.0
    crc32: int = 0
    sb3u_hash: int = 0
    sha256: str = ""
    torrent_path: str = ""


@dataclass
class ModUpdateItem:
    action: str
    relative_path: str
    target_path: str
    remote_url: str = ""
    local_size: int = 0
    remote_size: int = 0
    local_mtime: float = 0.0
    remote_mtime: float = 0.0
    versioning: str = "size"
    verify_method: str = ""
    reason: str = ""
    safe: bool = True
    selected: bool = False
    expected_crc32: int = 0
    expected_sha256: str = ""
    expected_sb3u_hash: int = 0
    task_guid: str = ""

    @property
    def is_download(self) -> bool:
        return self.action in {"new", "update"}


@dataclass
class ModUpdateTask:
    manifest: ModUpdateManifest
    items: list[ModUpdateItem] = field(default_factory=list)
    selected: bool = False
    status: str = "ready"
    error: str = ""
    alternative_sources: list[ModUpdateManifest] = field(default_factory=list)
    torrent_descriptor: bytes = field(default=b"", repr=False)
    fallback_files: list[ModUpdateRemoteFile] = field(default_factory=list, repr=False)

    @property
    def changed_items(self) -> list[ModUpdateItem]:
        return [item for item in self.items if item.action in {"new", "update", "extra"}]

    @property
    def download_size(self) -> int:
        return sum(item.remote_size for item in self.items if item.selected and item.is_download)

    @property
    def new_count(self) -> int:
        return sum(item.action == "new" for item in self.items)

    @property
    def update_count(self) -> int:
        return sum(item.action == "update" for item in self.items)

    @property
    def extra_count(self) -> int:
        return sum(item.action == "extra" for item in self.items)


@dataclass
class ModUpdatePlan:
    game: str
    game_root: str
    sources: list[ModUpdateSource] = field(default_factory=list)
    tasks: list[ModUpdateTask] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    checked_at: float = field(default_factory=time.time)
    source_mode: str = "official"
    source_error: str = ""

    @property
    def selected_tasks(self) -> list[ModUpdateTask]:
        return [task for task in self.tasks if task.selected]

    @property
    def selected_items(self) -> list[ModUpdateItem]:
        return [
            item
            for task in self.selected_tasks
            for item in task.items
            if item.selected and (item.safe or item.action == "extra")
        ]


@dataclass
class ModUpdateBatchItem:
    relative_path: str
    target_path: str
    backup_path: str = ""
    action: str = ""
    status: str = "pending"
    old_size: int = 0
    new_size: int = 0
    old_sha256: str = ""
    new_sha256: str = ""
    error: str = ""
    task_guid: str = ""
    game_relative_path: str = ""
    backup_kind: str = ""
    journal_state: str = ""
    staged_path: str = ""
    source_ref: str = ""
    verify_method: str = ""
    committed_at: float = 0.0


@dataclass
class ModUpdateBatch:
    batch_id: str
    game: str
    game_root: str
    manifest_guids: list[str] = field(default_factory=list)
    items: list[ModUpdateBatchItem] = field(default_factory=list)
    manifest_path: str = ""
    status: str = "pending"
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    staging_path: str = ""
    started_at: float = field(default_factory=time.time)
    finished_at: float = 0.0
    schema_version: int = 2


def _local_name(tag: str) -> str:
    return str(tag or "").rsplit("}", 1)[-1].casefold()


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    wanted = str(name or "").casefold()
    return [child for child in list(element) if _local_name(child.tag) == wanted]


def _descendants(element: ET.Element, name: str) -> list[ET.Element]:
    wanted = str(name or "").casefold()
    return [child for child in element.iter() if _local_name(child.tag) == wanted]


def _text(element: ET.Element | None, default: str = "") -> str:
    if element is None:
        return default
    return str(element.text or default).strip()


def _parse_hash_int(value: object) -> int:
    """Parse KKManager's decimal/hex (including signed CRC32) hash fields."""
    text = str(value or "").strip()
    if not text:
        return 0
    try:
        parsed = int(text, 0)
    except ValueError:
        try:
            parsed = int(text, 16)
        except ValueError:
            return 0
    return int(parsed) & 0xFFFFFFFF


def _bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in {"true", "1", "yes", "on"}:
        return True
    if text in {"false", "0", "no", "off"}:
        return False
    return default


def _normalize_relative_path(value: object, *, allow_empty: bool = False) -> str:
    text = str(value or "").strip().replace("\\", "/")
    if not text:
        if allow_empty:
            return ""
        raise ValueError(tr("modupgrade.invalid_path", value1=text))
    if text.startswith("/") or (len(text) >= 2 and text[1] == ":"):
        raise ValueError(tr("modupgrade.invalid_path", value1=text))
    parts = [part for part in text.split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise ValueError(tr("modupgrade.invalid_path", value1=text))
    if any(any(char in part for char in '<>:"|?*\x00') for part in parts):
        raise ValueError(tr("modupgrade.invalid_path", value1=text))
    if any(part.endswith((".", " ")) for part in parts):
        raise ValueError(tr("modupgrade.invalid_path", value1=text))
    normalized = "/".join(parts)
    if not normalized and allow_empty:
        return ""
    if not normalized:
        raise ValueError(tr("modupgrade.invalid_path", value1=text))
    return normalized


def _safe_target(root: Path, relative: str) -> Path:
    rel = _normalize_relative_path(relative, allow_empty=True)
    raw_candidate = root / Path(*PurePosixPath(rel).parts)
    candidate = raw_candidate.resolve(strict=False)
    base = root.resolve(strict=False)
    try:
        candidate.relative_to(base)
    except ValueError as exc:
        raise ValueError(tr("modupgrade.path_outside_game", value1=candidate)) from exc
    # Existing reparse points/symlinks are not valid update targets.  Resolving
    # them above protects the containment check, but refusing them avoids
    # replacing a user-controlled link during the later commit phase.
    probe = raw_candidate
    while probe != root and probe != probe.parent:
        if probe.is_symlink():
            raise ValueError(tr("modupgrade.path_outside_game", value1=probe))
        probe = probe.parent
    if raw_candidate.is_symlink():
        raise ValueError(tr("modupgrade.path_outside_game", value1=candidate))
    return candidate


def _rot13_kkmanager_url(value: str) -> str:
    text = str(value or "").strip().strip("\"'")
    marker = text.find("//") + 2
    end = text.rfind(".")
    if marker <= 1 or end <= marker:
        return text
    chars = list(text)
    for index in range(marker, end):
        code = ord(chars[index])
        if 65 <= code <= 90 or 97 <= code <= 122:
            base = 65 if code <= 90 else 97
            chars[index] = chr(base + (code - base + 13) % 26)
    return "".join(chars)


def _http_read(url: str, timeout: float = 30.0) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"Accept": "*/*", "User-Agent": "OnionProtocol ModUpdater/1.0"},
    )
    response = urllib.request.urlopen(request, timeout=min(5.0, max(1.0, float(timeout))))
    with _ACTIVE_NETWORK_LOCK:
        _ACTIVE_HTTP_RESPONSES.add(response)
    try:
        return response.read()
    finally:
        with _ACTIVE_NETWORK_LOCK:
            _ACTIVE_HTTP_RESPONSES.discard(response)
        response.close()


def _s3_parts(url: str) -> tuple[str, str, str, str, str]:
    parsed = urllib.parse.urlsplit(str(url or ""))
    if parsed.scheme.casefold() != "csb" or not parsed.hostname or not parsed.username or parsed.password is None:
        raise ValueError(tr("modupgrade.unsupported_source", value1=url))
    access = urllib.parse.unquote(parsed.username)
    secret = urllib.parse.unquote(parsed.password)
    bucket, _, prefix = parsed.path.strip("/").partition("/")
    if not bucket:
        raise ValueError(tr("modupgrade.unsupported_source", value1=url))
    host = parsed.hostname
    if host and ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return host, access, secret, bucket, prefix


def _s3_signed_request(url: str, *, query: Mapping[str, str], object_key: str = "", timeout: float = 30.0) -> bytes:
    """Minimal SigV4 client for KKManager's ``csb://`` source syntax."""
    host, access, secret, bucket, _prefix = _s3_parts(url)
    region = "us-east-1"
    service = "s3"
    path_parts = [urllib.parse.quote(bucket, safe="-_.~")]
    if object_key:
        path_parts.extend(urllib.parse.quote(part, safe="-_.~") for part in str(object_key).split("/") if part)
    endpoint_scheme = "http" if host.casefold().split(":", 1)[0] in {"localhost", "127.0.0.1", "[::1]"} else "https"
    endpoint = f"{endpoint_scheme}://{host}/" + "/".join(path_parts)
    if query:
        endpoint += "?" + urllib.parse.urlencode(sorted(query.items()))
    parsed = urllib.parse.urlsplit(endpoint)
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    short_date = now.strftime("%Y%m%d")
    canonical_query = "&".join(
        f"{urllib.parse.quote(str(key), safe='-_.~')}={urllib.parse.quote(str(value), safe='-_.~')}"
        for key, value in sorted(query.items())
    )
    canonical_uri = "/" + "/".join(urllib.parse.quote(part, safe="-_.~/") for part in parsed.path.split("/") if part)
    canonical_headers = f"host:{host}\nx-amz-content-sha256:UNSIGNED-PAYLOAD\nx-amz-date:{amz_date}\n"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(("GET", canonical_uri, canonical_query, canonical_headers, signed_headers, "UNSIGNED-PAYLOAD"))
    credential_scope = f"{short_date}/{region}/{service}/aws4_request"
    string_to_sign = "AWS4-HMAC-SHA256\n" + amz_date + "\n" + credential_scope + "\n" + hashlib.sha256(canonical_request.encode()).hexdigest()
    def sign(key: bytes, value: str) -> bytes:
        return hmac.new(key, value.encode(), hashlib.sha256).digest()
    signing_key = sign(sign(sign(sign(("AWS4" + secret).encode(), short_date), region), service), "aws4_request")
    signature = hmac.new(signing_key, string_to_sign.encode(), hashlib.sha256).hexdigest()
    request = urllib.request.Request(endpoint, headers={
        "Host": host,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": "UNSIGNED-PAYLOAD",
        "Authorization": f"AWS4-HMAC-SHA256 Credential={access}/{credential_scope}, SignedHeaders={signed_headers}, Signature={signature}",
    })
    with urllib.request.urlopen(request, timeout=max(1.0, float(timeout))) as response:
        return response.read()


def fetch_update_sources(
    url: str = KKMANAGER_UPDATE_SOURCES_URL,
    *,
    timeout: float = 30.0,
    fetcher: Callable[[str, float], bytes] | None = None,
) -> list[ModUpdateSource]:
    reader = fetcher or _http_read
    raw = reader(url, timeout)
    sources: list[ModUpdateSource] = []
    for priority, line in enumerate(raw.decode("utf-8-sig", errors="replace").splitlines()):
        decoded = _rot13_kkmanager_url(line)
        if not decoded or decoded.startswith("#"):
            continue
        sources.append(ModUpdateSource(url=decoded, priority=-priority))
    return sources


def _parse_versioning(value: str) -> str:
    text = str(value or "size").strip().casefold()
    return text if text in {"size", "date", "contents"} else "size"


def parse_update_manifest(
    body: str | bytes,
    source_url: str,
    *,
    discovery_priority: int = 0,
) -> list[ModUpdateManifest]:
    raw = body.decode("utf-8-sig", errors="replace") if isinstance(body, bytes) else str(body or "")
    root = ET.fromstring(raw)
    if _local_name(root.tag) != "updates":
        raise ValueError(tr("modupgrade.invalid_manifest"))
    version_text = _text(next(iter(_children(root, "version")), None), "5")
    try:
        manifest_version = int(version_text or 5)
    except (TypeError, ValueError) as exc:
        raise ValueError(tr("modupgrade.invalid_manifest")) from exc
    if manifest_version > 5 or manifest_version < 1:
        raise ValueError(tr("modupgrade.invalid_manifest"))
    entries: list[ModUpdateManifest] = []
    for node in _children(root, "updateinfo"):
        attrs = {str(key).casefold(): str(value or "") for key, value in node.attrib.items()}
        name = _text(next(iter(_children(node, "name")), None), attrs.get("name", ""))
        guid = _text(next(iter(_children(node, "guid")), None), attrs.get("guid", ""))
        client_path = _text(next(iter(_children(node, "clientpath")), None), attrs.get("clientpath", ""))
        if not guid or not name or not client_path:
            continue
        try:
            client_path = _normalize_relative_path(client_path, allow_empty=True)
        except ValueError:
            raise ValueError(tr("modupgrade.invalid_manifest_path", value1=client_path))
        conditions: list[ModUpdateCondition] = []
        for condition in _descendants(node, "condition"):
            condition_attrs = {str(k).casefold(): str(v or "") for k, v in condition.attrib.items()}
            kind = condition_attrs.get("type") or _text(next(iter(_children(condition, "type")), None))
            operand = condition_attrs.get("operand") or _text(next(iter(_children(condition, "operand")), None))
            if kind.casefold().endswith("contains") and "|" not in operand:
                condition_path = condition_attrs.get("path") or condition_attrs.get("file") or condition_attrs.get("clientfilepath")
                expected = condition_attrs.get("contents") or condition_attrs.get("value") or condition_attrs.get("text")
                if condition_path and expected:
                    operand = f"{condition_path}|{expected}"
            conditions.append(ModUpdateCondition(kind=kind.casefold(), operand=operand))
        hashes: list[ModUpdateContentHash] = []
        for item in _descendants(node, "contenthash"):
            attrs_hash = {str(k).casefold(): str(v or "") for k, v in item.attrib.items()}
            relative = attrs_hash.get("relativefilename") or attrs_hash.get("relative_file_name") or _text(item)
            if not relative:
                continue
            hashes.append(
                ModUpdateContentHash(
                    relative_path=_normalize_relative_path(relative),
                    file_hash=_parse_hash_int(attrs_hash.get("filehash", "0")),
                    sb3u_hash=_parse_hash_int(attrs_hash.get("sb3uhash", "0")),
                )
            )
        supported = [_text(item).casefold() for item in _descendants(node, "gametype") if _text(item)]
        if not supported:
            supported = [_text(item).casefold() for item in _descendants(node, "supportedgame") if _text(item)]
        server_path = _text(next(iter(_children(node, "serverpath")), None), attrs.get("serverpath", ""))
        torrent = _text(next(iter(_children(node, "torrentfilename")), None), attrs.get("torrentfilename", ""))
        parsed_source = urllib.parse.urlparse(source_url)
        supported_source = parsed_source.scheme.casefold() in {"ftp", "http", "https", "file", "csb", "mega"}
        entries.append(
            ModUpdateManifest(
                source_url=source_url,
                guid=guid.casefold(),
                name=name,
                client_path=client_path,
                server_path=server_path,
                recursive=_bool(attrs.get("recursive"), _bool(_text(next(iter(_children(node, "recursive")), None)))),
                remove_extra_client_files=_bool(attrs.get("removeextraclientfiles"), _bool(_text(next(iter(_children(node, "removeextraclientfiles")), None)))),
                versioning=_parse_versioning(attrs.get("versioning") or _text(next(iter(_children(node, "versioning")), None))),
                content_hashes=hashes,
                supported_games=supported,
                conditions=conditions,
                expands_guid=(attrs.get("expandsguid") or _text(next(iter(_children(node, "expandsguid")), None))).casefold(),
                torrent_file_name=torrent,
                torrent_server_path=_text(next(iter(_children(node, "torrentserverpath")), None), attrs.get("torrentserverpath", "")),
                install_by_default=(attrs.get("installbydefault") or _text(next(iter(_children(node, "installbydefault")), None))).casefold(),
                discovery_priority=discovery_priority,
                source_supported=supported_source,
                unsupported_reason="source_type" if not supported_source else "",
                manifest_version=manifest_version,
            )
        )
    return entries


def _condition_matches(condition: ModUpdateCondition, game_root: Path) -> bool:
    kind = condition.kind.casefold()
    operand = condition.operand.strip()
    if "|" in operand and kind.endswith("contains"):
        path_text, expected = operand.split("|", 1)
        target = _safe_target(game_root, path_text.strip())
        return target.is_file() and expected.strip() in target.read_text(errors="replace")
    target = _safe_target(game_root, operand)
    if kind.endswith("notexists"):
        return not target.exists()
    if kind.endswith("exists"):
        return target.exists()
    return True


def manifest_applies(manifest: ModUpdateManifest, game: str, game_root: str | Path) -> bool:
    if not manifest.source_supported:
        return False
    supported = {item.casefold() for item in manifest.supported_games}
    game_key = game.casefold()
    aliases = {
        "kk": {"kk", "koikatsu", "koikatsusteam", "emotioncreators"},
        "kks": {"kks", "koikatsusunshine"},
    }
    if supported and not (supported & aliases.get(game_key, {game_key, "unknown"})) and "unknown" not in supported:
        return False
    root = Path(game_root)
    return all(_condition_matches(condition, root) for condition in manifest.conditions)


def _file_crc32(path: Path) -> int:
    value = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value = zlib.crc32(block, value)
    return value & 0xFFFFFFFF


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _file_sb3u_hash(path: Path) -> int:
    """Best-effort port of KKManager's SB3U content hash.

    UnityPy is optional.  A missing parser or a non-Unity asset returns zero,
    which intentionally makes the caller fall back to the manifest's CRC/size
    rules instead of claiming a false content match.
    """
    try:
        if path.suffix.casefold() != ".unity3d" and path.stat().st_size < 7:
            return 0
        with path.open("rb") as stream:
            if stream.read(7) != b"UnityFS" and path.suffix.casefold() != ".unity3d":
                return 0
        import UnityPy  # type: ignore
    except Exception:
        return 0
    try:
        environment = UnityPy.load(str(path))
        chunks: list[str] = []
        for obj in getattr(environment, "objects", ()):
            try:
                data = obj.read()
                name = str(getattr(data, "m_Name", "") or getattr(data, "name", ""))
                class_id = int(getattr(getattr(obj, "type", None), "class_id", 0) or 0)
                path_id = int(getattr(obj, "path_id", 0) or 0)
                chunks.append(f"{path_id}\0{class_id}\0{class_id}\0{name}\n")
            except Exception:
                continue
        text = "".join(chunks)
        hash_one = 5381
        hash_two = hash_one
        for index in range(0, len(text), 2):
            first = ord(text[index])
            if first == 0:
                first = index
            hash_one = ((hash_one << 5) + hash_one) ^ first
            if index + 1 >= len(text):
                break
            second = ord(text[index + 1])
            if second == 0:
                second = index
            hash_two = ((hash_two << 5) + hash_two) ^ second
        return (hash_one + hash_two * 1566083941) & 0xFFFFFFFF
    except Exception:
        return 0


def _content_hash_for(manifest: ModUpdateManifest, relative_path: str) -> ModUpdateContentHash | None:
    key = relative_path.casefold().replace("\\", "/")
    return next((item for item in manifest.content_hashes if item.relative_path.casefold() == key), None)


def _load_ignorelist(game_root: Path) -> set[str]:
    entries: set[str] = set()
    for candidate in (game_root / "ignorelist.txt", game_root / "mods" / "ignorelist.txt"):
        try:
            for line in candidate.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                value = line.strip().casefold()
                if value and not value.startswith("#"):
                    entries.add(value.replace("\\", "/"))
        except OSError:
            continue
    return entries


def _local_matches(item: ModUpdateRemoteFile, manifest: ModUpdateManifest, path: Path) -> tuple[bool, str, str]:
    if not path.is_file():
        return False, "", tr("modupgrade.reason_missing")
    stat = path.stat()
    content = _content_hash_for(manifest, item.relative_path)
    versioning = manifest.versioning
    remote_sha = str(getattr(item, "sha256", "") or "").casefold()
    if remote_sha:
        actual_sha = _file_sha256(path).casefold()
        return actual_sha == remote_sha, "SHA-256", tr(
            "modupgrade.reason_same_contents" if actual_sha == remote_sha else "modupgrade.reason_content_changed"
        )
    if getattr(item, "crc32", 0):
        actual_crc = _file_crc32(path)
        expected_crc = int(getattr(item, "crc32", 0)) & 0xFFFFFFFF
        return actual_crc == expected_crc, "CRC32", tr(
            "modupgrade.reason_same_contents" if actual_crc == expected_crc else "modupgrade.reason_content_changed"
        )
    if versioning == "date" and item.modified_at and item.modified_at > stat.st_mtime:
        return False, "date", tr("modupgrade.reason_remote_newer")
    if versioning == "contents" and content and content.file_hash:
        if content.sb3u_hash:
            sb3u_hash = _file_sb3u_hash(path)
            if sb3u_hash and sb3u_hash == content.sb3u_hash:
                return True, "SB3U", tr("modupgrade.reason_same_contents")
        if _file_crc32(path) == content.file_hash:
            return True, "CRC32", tr("modupgrade.reason_same_contents")
        return False, "CRC32", tr("modupgrade.reason_content_changed")
    if versioning == "contents" and content and content.sb3u_hash:
        sb3u_hash = _file_sb3u_hash(path)
        if sb3u_hash:
            return sb3u_hash == content.sb3u_hash, "SB3U", tr(
                "modupgrade.reason_same_contents" if sb3u_hash == content.sb3u_hash else "modupgrade.reason_content_changed"
            )
    if versioning == "contents" and not content:
        return item.size == stat.st_size, "size-fallback", tr("modupgrade.reason_hash_missing")
    if versioning == "date":
        return True, "date", tr("modupgrade.reason_local_newer")
    return item.size == stat.st_size, "size", tr("modupgrade.reason_same_size" if item.size == stat.st_size else "modupgrade.reason_size_changed")


def build_update_task(
    manifest: ModUpdateManifest,
    remote_files: Iterable[ModUpdateRemoteFile],
    game_root: str | Path,
    *,
    include_up_to_date: bool = False,
) -> ModUpdateTask:
    root = Path(game_root)
    target_root = _safe_target(root, manifest.target_relative_path)
    remote_items = list(remote_files)
    items: list[ModUpdateItem] = []
    remote_paths: set[str] = set()
    for remote in remote_items:
        relative = _normalize_relative_path(remote.relative_path)
        remote_paths.add(relative.casefold())
        if relative.casefold().endswith((".zipmod", ".dll", ".exe")):
            remote_paths.add((relative + ".disabled").casefold())
        target = _safe_target(target_root, relative)
        # KKManager treats disabled zipmods/plugins as the same logical file
        # and writes the update back to the disabled path, preserving state.
        if not target.exists() and target.suffix.casefold() in {".zipmod", ".dll", ".exe"}:
            disabled_target = target.with_name(target.name + ".disabled")
            if disabled_target.is_file():
                target = disabled_target
        if not target.exists():
            item = ModUpdateItem(
                action="new", relative_path=relative, target_path=str(target), remote_url=remote.remote_url,
                remote_size=remote.size, remote_mtime=remote.modified_at, versioning=manifest.versioning,
                verify_method="size", reason=tr("modupgrade.reason_missing"), selected=True,
                expected_sha256=str(getattr(remote, "sha256", "") or "").casefold(),
                expected_crc32=int(getattr(remote, "crc32", 0) or 0) & 0xFFFFFFFF,
                expected_sb3u_hash=int(getattr(remote, "sb3u_hash", 0) or 0) & 0xFFFFFFFF,
                task_guid=manifest.guid,
            )
        else:
            same, method, reason = _local_matches(remote, manifest, target)
            item = ModUpdateItem(
                action="same" if same else "update", relative_path=relative, target_path=str(target), remote_url=remote.remote_url,
                local_size=target.stat().st_size, remote_size=remote.size,
                local_mtime=target.stat().st_mtime, remote_mtime=remote.modified_at,
                versioning=manifest.versioning, verify_method=method, reason=reason,
                safe=True, selected=not same, expected_sha256=str(getattr(remote, "sha256", "") or "").casefold(),
                expected_crc32=int(getattr(remote, "crc32", 0) or 0) & 0xFFFFFFFF,
                expected_sb3u_hash=int(getattr(remote, "sb3u_hash", 0) or 0) & 0xFFFFFFFF,
                task_guid=manifest.guid,
            )
            content = _content_hash_for(manifest, relative)
            if content:
                item.expected_crc32 = content.file_hash & 0xFFFFFFFF
                item.expected_sb3u_hash = content.sb3u_hash & 0xFFFFFFFF
        if include_up_to_date or item.action != "same":
            items.append(item)

    if manifest.remove_extra_client_files and target_root.is_dir():
        for path in target_root.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(target_root).as_posix()
            if relative.casefold() in remote_paths:
                continue
            items.append(
                ModUpdateItem(
                    action="extra", relative_path=relative, target_path=str(path),
                    local_size=path.stat().st_size, versioning=manifest.versioning, task_guid=manifest.guid,
                    reason=tr("modupgrade.reason_extra_file"), safe=False, selected=False,
                )
            )
    default_mode = manifest.install_by_default.casefold()
    default_selected = default_mode in {"always", "true", "1"} or (default_mode in {"ifexists", "ifinstalled", "if-installed", "installed"} and target_root.exists())
    for item in items:
        if item.is_download:
            item.selected = bool(item.safe and item.selected and default_selected)
    selected = any(item.selected for item in items)
    return ModUpdateTask(manifest=manifest, items=items, selected=selected)


def _cache_init(cache_path: str | Path | None):
    raw = Path(cache_path).expanduser() if cache_path else default_cache_path()
    if raw.suffix.casefold() not in {".db", ".sqlite", ".sqlite3"}:
        raw = raw / "koi_zipmod_cache.sqlite3"
    conn = _connect(raw)
    conn.executescript(UPDATE_CACHE_SCHEMA)
    # Migrate caches created before credential redaction.  The migration keeps
    # the metadata but replaces URL keys and payloads with source references.
    try:
        rows = conn.execute("SELECT source_url, priority, last_status, last_error, fetched_at, payload FROM mod_update_sources").fetchall()
        for row in rows:
            safe = redact_source_url(str(row[0] or ""))
            if safe != str(row[0] or ""):
                conn.execute("INSERT OR REPLACE INTO mod_update_sources(source_url, priority, last_status, last_error, fetched_at, payload) VALUES(?,?,?,?,?,?)", (safe, row[1], row[2], redact_source_url(row[3]), row[4], json.dumps({**(json.loads(row[5]) if row[5] else {}), "url": safe}, ensure_ascii=False)))
                conn.execute("DELETE FROM mod_update_sources WHERE source_url=?", (row[0],))
        remote_rows = conn.execute("SELECT source_url, manifest_guid, relative_path, remote_url, payload FROM mod_update_remote_files").fetchall()
        for row in remote_rows:
            safe_source = source_ref(str(row[0] or ""))
            safe_remote = redact_source_url(str(row[3] or ""))
            try:
                payload = json.loads(str(row[4] or "{}"))
            except (TypeError, ValueError):
                payload = {}
            payload.update({"source_url": safe_source, "remote_url": safe_remote})
            if safe_source != str(row[0] or "") or safe_remote != str(row[3] or ""):
                conn.execute("INSERT OR REPLACE INTO mod_update_remote_files(source_url, manifest_guid, relative_path, remote_url, size, modified_at, payload, fetched_at) SELECT ?, manifest_guid, relative_path, ?, size, modified_at, ?, fetched_at FROM mod_update_remote_files WHERE source_url=? AND manifest_guid=? AND relative_path=?", (safe_source, safe_remote, json.dumps(payload, ensure_ascii=False), row[0], row[1], row[2]))
                conn.execute("DELETE FROM mod_update_remote_files WHERE source_url=? AND manifest_guid=? AND relative_path=?", (row[0], row[1], row[2]))
        manifest_rows = conn.execute("SELECT source_url, manifest_name, body_hash, fetched_at, body FROM mod_update_manifests").fetchall()
        for row in manifest_rows:
            safe_source = source_ref(str(row[0] or ""))
            if safe_source != str(row[0] or ""):
                conn.execute("INSERT OR REPLACE INTO mod_update_manifests(source_url, manifest_name, body_hash, fetched_at, body) VALUES(?,?,?,?,?)", (safe_source, row[1], row[2], row[3], row[4]))
                conn.execute("DELETE FROM mod_update_manifests WHERE source_url=? AND manifest_name=?", (row[0], row[1]))
        conn.commit()
    except Exception:
        conn.rollback()
    return conn


def _json_dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def save_update_sources(sources: Iterable[ModUpdateSource], cache_path: str | Path | None = None) -> None:
    conn = _cache_init(cache_path)
    try:
        now = time.time()
        for source in sources:
            stored_url = redact_source_url(source.url)
            stored_payload = asdict(source)
            stored_payload["url"] = stored_url
            conn.execute(
                """INSERT OR REPLACE INTO mod_update_sources(source_url, priority, last_status, last_error, fetched_at, payload)
                VALUES(?,?,?,?,?,?)""",
                (stored_url, source.priority, source.status, redact_source_url(source.error), source.fetched_at or now, _json_dump(stored_payload)),
            )
        conn.commit()
    finally:
        conn.close()


def load_cached_update_sources(cache_path: str | Path | None = None) -> list[ModUpdateSource]:
    conn = _cache_init(cache_path)
    try:
        rows = conn.execute("SELECT source_url, priority, last_status, last_error, fetched_at FROM mod_update_sources ORDER BY priority DESC, source_url").fetchall()
        return [ModUpdateSource(str(row[0]), int(row[1] or 0), str(row[2] or ""), str(row[3] or ""), float(row[4] or 0)) for row in rows]
    finally:
        conn.close()


def _cache_manifest(conn, source: ModUpdateSource, name: str, body: bytes) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO mod_update_manifests(source_url, manifest_name, body_hash, fetched_at, body) VALUES(?,?,?,?,?)",
        (source_ref(source.url), name, hashlib.sha256(body).hexdigest(), time.time(), body.decode("utf-8-sig", errors="replace")),
    )


def _load_cached_manifest(conn, source: ModUpdateSource, name: str, max_age: float) -> bytes | None:
    row = conn.execute("SELECT fetched_at, body FROM mod_update_manifests WHERE source_url=? AND manifest_name=?", (source_ref(source.url), name)).fetchone()
    if not row or time.time() - float(row[0] or 0) > max_age:
        return None
    return str(row[1] or "").encode("utf-8")


def _cache_remote_files(files: Iterable[ModUpdateRemoteFile], cache_path: str | Path | None = None) -> None:
    rows = list(files or [])
    if not rows:
        return
    conn = _cache_init(cache_path)
    try:
        conn.executemany(
            """INSERT OR REPLACE INTO mod_update_remote_files
            (source_url, manifest_guid, relative_path, remote_url, size, modified_at, payload, fetched_at)
            VALUES(?,?,?,?,?,?,?,?)""",
            [
                (
                    source_ref(item.source_url), item.manifest_guid, item.relative_path,
                    redact_source_url(item.remote_url), int(item.size or 0), float(item.modified_at or 0),
                    _json_dump({**asdict(item), "source_url": source_ref(item.source_url), "remote_url": redact_source_url(item.remote_url)}),
                    time.time(),
                )
                for item in rows
            ],
        )
        conn.commit()
    finally:
        conn.close()


def _load_cached_remote_files(manifest: ModUpdateManifest, cache_path: str | Path | None = None, max_age: float = 1800) -> list[ModUpdateRemoteFile] | None:
    conn = _cache_init(cache_path)
    try:
        rows = conn.execute(
            """SELECT remote_url, relative_path, size, modified_at, payload, fetched_at
            FROM mod_update_remote_files WHERE source_url=? AND manifest_guid=?""",
            (source_ref(manifest.source_url), manifest.guid),
        ).fetchall()
    finally:
        conn.close()
    if not rows or any(time.time() - float(row[5] or 0) > max_age for row in rows):
        return None
    result: list[ModUpdateRemoteFile] = []
    for row in rows:
        try:
            payload = json.loads(str(row[4] or "{}"))
        except (TypeError, ValueError):
            payload = {}
        remote_url = _normalize_remote_url(str(payload.get("remote_url") or row[0] or ""))
        parsed_remote = urllib.parse.urlsplit(remote_url)
        if parsed_remote.scheme.casefold() == "csb-object":
            query = urllib.parse.parse_qs(parsed_remote.query)
            if query.get("source_ref"):
                query.pop("source_ref", None)
                query["source"] = [manifest.source_url]
                remote_url = urllib.parse.urlunsplit((parsed_remote.scheme, parsed_remote.netloc, parsed_remote.path, urllib.parse.urlencode(query, doseq=True), ""))
        result.append(
            ModUpdateRemoteFile(
                source_url=manifest.source_url,
                manifest_guid=str(payload.get("manifest_guid") or manifest.guid),
                relative_path=str(payload.get("relative_path") or row[1] or ""),
                remote_url=remote_url,
                size=int(payload.get("size") or row[2] or 0),
                modified_at=float(payload.get("modified_at") or row[3] or 0),
                crc32=int(payload.get("crc32") or 0),
                sb3u_hash=int(payload.get("sb3u_hash") or 0),
                sha256=str(payload.get("sha256") or "").casefold(),
                torrent_path=str(payload.get("torrent_path") or ""),
            )
        )
    return result


def _quote_remote_path(path: str) -> str:
    """Quote URL path characters while preserving existing percent escapes."""
    return urllib.parse.quote(str(path or ""), safe="/%:@!$&'()*+,;=-._~")


def _normalize_remote_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(str(url or ""))
    if parsed.scheme.casefold() in {"ftp", "http", "https"}:
        return urllib.parse.urlunsplit((
            parsed.scheme,
            parsed.netloc,
            _quote_remote_path(parsed.path),
            parsed.query,
            "",
        ))
    return str(url or "")


def _join_remote_url(base: str, relative: str) -> str:
    base_text = str(base or "")
    parsed = urllib.parse.urlsplit(base_text)
    if parsed.scheme.casefold() in {"ftp", "http", "https"}:
        path = "/".join((parsed.path.rstrip("/"), str(relative).lstrip("/"))).lstrip("/")
        return urllib.parse.urlunsplit((
            parsed.scheme,
            parsed.netloc,
            "/" + _quote_remote_path(path),
            parsed.query,
            "",
        ))
    return urllib.parse.urljoin(base_text.rstrip("/") + "/", str(relative).lstrip("/"))


def _remote_files_from_http(url: str, root_url: str, guid: str, recursive: bool, timeout: float, cancel: Callable[[], bool]) -> list[ModUpdateRemoteFile]:
    queue = [url]
    seen: set[str] = set()
    output: list[ModUpdateRemoteFile] = []
    while queue:
        if cancel():
            break
        page = queue.pop(0)
        if page in seen:
            continue
        seen.add(page)
        body = _http_read(page, timeout).decode("utf-8", errors="replace")
        for entry in parse_sideloader_autoindex(body, page):
            if entry.is_directory:
                if recursive and entry.url.startswith(url):
                    queue.append(entry.url)
                continue
            relative = urllib.parse.unquote(urllib.parse.urlparse(entry.url).path)
            root_path = urllib.parse.unquote(urllib.parse.urlparse(root_url).path)
            if relative.startswith(root_path):
                relative = relative[len(root_path):]
            modified_at = 0.0
            if entry.upload_time_text:
                try:
                    modified_at = parsedate_to_datetime(entry.upload_time_text).timestamp()
                except (TypeError, ValueError, OverflowError):
                    modified_at = 0.0
            output.append(ModUpdateRemoteFile(source_url=root_url, manifest_guid=guid, relative_path=relative.strip("/"), remote_url=_normalize_remote_url(entry.url), size=entry.size_bytes, modified_at=modified_at))
    return output


def _ftp_url_parts(url: str) -> tuple[str, int, str, str, str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.casefold() != "ftp" or not parsed.hostname:
        raise ValueError(tr("modupgrade.unsupported_source", value1=url))
    username = urllib.parse.unquote(parsed.username or "anonymous")
    password = urllib.parse.unquote(parsed.password or "anonymous@")
    return parsed.hostname, int(parsed.port or 21), urllib.parse.unquote(parsed.path or "/"), username, password


def _remote_files_from_ftp(url: str, guid: str, recursive: bool, timeout: float, cancel: Callable[[], bool]) -> list[ModUpdateRemoteFile]:
    host, port, root_path, username, password = _ftp_url_parts(url)
    ftp = ftplib.FTP()
    ftp.connect(host, port, timeout=min(max(1.0, float(timeout)), 5.0))
    with _ACTIVE_NETWORK_LOCK:
        _ACTIVE_FTP_CONNECTIONS.add(ftp)
    ftp.login(username, password)
    ftp.voidcmd("TYPE I")
    output: list[ModUpdateRemoteFile] = []

    def list_entries(directory: str) -> list[tuple[str, dict[str, object]]]:
        try:
            return list(ftp.mlsd(directory))
        except Exception:
            pass
        lines: list[str] = []
        try:
            ftp.retrlines("LIST " + directory, lines.append)
        except Exception:
            lines = []
        parsed: list[tuple[str, dict[str, object]]] = []
        for line in lines:
            text = str(line or "").strip()
            if not text:
                continue
            # Unix LIST: permissions links owner group size date time/name.
            parts = text.split(None, 8)
            if len(parts) >= 9 and (parts[0].startswith(("d", "-", "l"))):
                name = parts[8]
                kind = "dir" if parts[0].startswith("d") else "file"
                try:
                    size = int(parts[4]) if kind == "file" else 0
                except ValueError:
                    size = 0
                parsed.append((name, {"type": kind, "size": size}))
                continue
            # Windows/IIS LIST: date time <DIR>|size name.
            if len(parts) >= 4:
                name = " ".join(parts[3:])
                if parts[2].casefold() == "<dir>":
                    parsed.append((name, {"type": "dir"}))
                else:
                    try:
                        parsed.append((name, {"type": "file", "size": int(parts[2])}))
                    except ValueError:
                        pass
        if parsed:
            return parsed
        # A few legacy servers expose neither MLSD nor a parseable LIST.
        entries: list[tuple[str, dict[str, object]]] = []
        try:
            names = ftp.nlst(directory)
        except Exception:
            return entries
        for name in names:
            kind = "file"
            try:
                ftp.cwd(name)
                ftp.cwd("..")
                kind = "dir"
            except Exception:
                pass
            entries.append((Path(name).name, {"type": kind}))
        return entries

    def walk(directory: str, relative_prefix: str = "") -> None:
        if cancel():
            return
        entries = list_entries(directory)
        for name, facts in entries:
            if cancel():
                return
            name = str(name or "").strip()
            if not name or name in {".", ".."}:
                continue
            kind = str(facts.get("type") or "file").casefold()
            full = posixpath.join(directory, name)
            relative = "/".join(item for item in (relative_prefix, name) if item)
            if kind == "dir":
                if recursive:
                    walk(full, relative)
                continue
            size = int(facts.get("size") or 0)
            modified = 0.0
            modify = str(facts.get("modify") or "")
            if modify:
                try:
                    modified = datetime.strptime(modify[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp()
                except ValueError:
                    pass
            output.append(ModUpdateRemoteFile(source_url=url, manifest_guid=guid, relative_path=relative, remote_url=_join_remote_url(url, relative), size=size, modified_at=modified))
    try:
        walk(root_path.rstrip("/") or "/")
    finally:
        with _ACTIVE_NETWORK_LOCK:
            _ACTIVE_FTP_CONNECTIONS.discard(ftp)
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return output


def list_remote_files(
    manifest: ModUpdateManifest,
    timeout: float = 30.0,
    cancel: Callable[[], bool] | None = None,
    config: Mapping[str, object] | None = None,
) -> list[ModUpdateRemoteFile]:
    cancel = cancel or (lambda: False)
    if not manifest.server_path and source_kind(manifest.source_url) not in {"mega", "archive"}:
        return []
    root_url = _join_remote_url(manifest.source_url, manifest.server_path)
    scheme = urllib.parse.urlparse(root_url).scheme.casefold()
    if source_kind(manifest.source_url) == "mega":
        adapter = MegacmdAdapter(manifest.source_url, dict(config or {}))
        output: list[ModUpdateRemoteFile] = []
        for raw in adapter.list_files(manifest.server_path, manifest.recursive, timeout, cancel):
            relative = _normalize_relative_path(raw.get("relative_path") if isinstance(raw, dict) else "")
            remote_path = str(raw.get("remote_path") if isinstance(raw, dict) else relative)
            query = urllib.parse.urlencode({"source": manifest.source_url, "path": remote_path})
            output.append(ModUpdateRemoteFile(manifest.source_url, manifest.guid, relative, f"mega-object:///?{query}"))
        return output
    if scheme == "ftp":
        # Waiting for the single FTP slot is not a network timeout.  A large
        # official directory may take longer than the per-connection timeout;
        # keep waiting in small, cancellable intervals instead of misreporting
        # queued tasks as an unsupported source.
        while not _FTP_LIST_SEMAPHORE.acquire(timeout=0.25):
            if cancel():
                return []
        try:
            for attempt, delay in enumerate((0.0, *_FTP_LIST_RETRY_DELAYS)):
                if cancel():
                    return []
                if delay:
                    time.sleep(delay)
                try:
                    return _remote_files_from_ftp(root_url, manifest.guid, manifest.recursive, timeout, cancel)
                except (ftplib.error_perm, ftplib.error_reply) as exc:
                    message = str(exc).casefold()
                    retryable = (
                        message.lstrip().startswith("421")
                        or "too many connections" in message
                        or "maximum number of connections" in message
                    )
                    if not retryable or attempt >= len(_FTP_LIST_RETRY_DELAYS):
                        raise
        finally:
            _FTP_LIST_SEMAPHORE.release()
    if scheme in {"http", "https"}:
        return _remote_files_from_http(root_url, root_url, manifest.guid, manifest.recursive, timeout, cancel)
    if scheme == "file":
        return _remote_files_from_archive(manifest.source_url, manifest.guid, manifest.server_path, manifest.recursive)
    if scheme == "csb":
        return _remote_files_from_s3(manifest.source_url, manifest.guid, manifest.server_path, manifest.recursive, timeout, cancel)
    raise ValueError(tr("modupgrade.unsupported_source", value1=root_url))


def _select_manifest_group(manifests: list[ModUpdateManifest]) -> list[ModUpdateManifest]:
    selected: dict[str, ModUpdateManifest] = {}
    alternatives: dict[str, list[ModUpdateManifest]] = {}
    for manifest in manifests:
        current = selected.get(manifest.guid)
        key = (manifest.modified_at, manifest.discovery_priority)
        current_key = (current.modified_at, current.discovery_priority) if current else (-1, -1)
        if current is None or key > current_key:
            if current:
                alternatives.setdefault(manifest.guid, []).append(current)
            selected[manifest.guid] = manifest
        else:
            alternatives.setdefault(manifest.guid, []).append(manifest)
    output = list(selected.values())
    for manifest in output:
        manifest.alternative_sources = alternatives.get(manifest.guid, [])
    return output


def _apply_manifest_expansions(tasks: list[ModUpdateTask]) -> list[str]:
    """Apply KKManager ``ExpandsGUID`` replacement semantics to update tasks."""
    by_guid = {task.manifest.guid.casefold(): task for task in tasks}
    errors: list[str] = []
    visiting: set[str] = set()

    def check_chain(guid: str) -> None:
        if guid in visiting:
            errors.append(f"ExpandsGUID cycle detected: {guid}")
            return
        task = by_guid.get(guid)
        if task is None:
            errors.append(f"Missing expanded Modpack GUID: {guid}")
            return
        parent = task.manifest.expands_guid.casefold()
        if parent:
            visiting.add(guid)
            check_chain(parent)
            visiting.remove(guid)

    for task in tasks:
        if task.manifest.expands_guid:
            check_chain(task.manifest.guid.casefold())

    # Repeating makes chained extensions independent of discovery order: C
    # replaces B first, then the resulting B task replaces A.
    for _ in range(max(1, len(tasks))):
        changed = False
        for task in tasks:
            target_guid = task.manifest.expands_guid.casefold()
            if not target_guid:
                continue
            base = by_guid.get(target_guid)
            if base is None:
                continue
            overlay_paths = {str(item.target_path).casefold() for item in task.items}
            before = len(base.items)
            base.items = [item for item in base.items if str(item.target_path).casefold() not in overlay_paths]
            base.selected = any(item.selected for item in base.items if item.is_download)
            changed = changed or len(base.items) != before
        if not changed:
            break
    return errors


def discover_mod_updates(
    game: str,
    game_root: str | Path,
    *,
    source_urls: Iterable[str] | None = None,
    cache_path: str | Path | None = None,
    force_refresh: bool = False,
    timeout: float = 30.0,
    workers: int = 4,
    p2p_enabled: bool = False,
    config: Mapping[str, object] | None = None,
    progress_callback: ProgressCallback | None = None,
    cancel_callback: Callable[[], bool] | None = None,
) -> ModUpdatePlan:
    root = Path(game_root).expanduser().resolve(strict=False)
    cancel = cancel_callback or (lambda: False)
    plan = ModUpdatePlan(game=str(game or "").casefold(), game_root=str(root))
    progress = progress_callback or (lambda *_args: True)
    sources = [ModUpdateSource(str(url).strip(), priority=-index) for index, url in enumerate(source_urls or []) if str(url).strip()]
    if not sources:
        sources = load_cached_update_sources(cache_path)
    if sources and any(
        urllib.parse.urlsplit(source.url).scheme.casefold() == "csb"
        and (not urllib.parse.urlsplit(source.url).username or urllib.parse.urlsplit(source.url).password is None)
        for source in sources
    ):
        try:
            refreshed = fetch_update_sources(timeout=timeout)
            if refreshed:
                sources = refreshed
                save_update_sources(sources, cache_path)
        except Exception:
            pass
    if not sources:
        try:
            sources = fetch_update_sources(timeout=timeout)
        except Exception as exc:
            plan.errors.append(_redacted_error(exc))
            return plan
        save_update_sources(sources, cache_path)
    plan.sources = sources
    # The public BetterRepack crawler is only a file mirror.  Keep the
    # official KKManager manifest and comparison logic authoritative, and use
    # the crawler only as an optional download node/fallback.
    mirror_files = None
    mirror_mode = "auto"
    mirror_url = ""
    try:
        mirror_settings = config.get("mod_upgrade") if isinstance(config, Mapping) and isinstance(config.get("mod_upgrade"), Mapping) else {}
        mirror_mode = str(mirror_settings.get("download_source") or "auto").casefold()
        has_ftp_source = any(urllib.parse.urlsplit(item.url).scheme.casefold() == "ftp" for item in sources)
        if (has_ftp_source or mirror_mode == "betterrepack") and mirror_mode in {"auto", "betterrepack", "official"} and mirror_mode != "official":
            from .mod_update_mirror import (
                DEFAULT_BETTERREPACK_MIRROR_INDEX_URL,
                _read_betterrepack_index,
            )
            mirror_url = str(
                mirror_settings.get("betterrepack_mirror_url")
                or (config.get("mod_upgrade_betterrepack_mirror_url") if isinstance(config, Mapping) else "")
                or DEFAULT_BETTERREPACK_MIRROR_INDEX_URL
            ).strip()
            mirror_files = _read_betterrepack_index(
                mirror_url,
                cache_path=cache_path,
                force_refresh=force_refresh,
                timeout=timeout,
                cancel=cancel,
            )
            plan.warnings.append("BetterRepack HTTPS mirror available as a download node")
    except Exception as exc:
        # A mirror outage must never prevent official discovery.
        mirror_files = None
        if mirror_mode not in {"official", ""}:
            plan.warnings.append(f"BetterRepack mirror unavailable: {_redacted_error(exc)}")
    def read_source(source: ModUpdateSource) -> tuple[ModUpdateSource, list[ModUpdateManifest], dict[str, bytes]]:
        parsed: list[ModUpdateManifest] = []
        bodies: dict[str, bytes] = {}
        errors: list[str] = []
        scheme = urllib.parse.urlparse(source.url).scheme.casefold()
        kind = source_kind(source.url)
        if scheme not in {"ftp", "http", "https", "file", "csb", "mega"}:
            source.status = "unsupported"
            source.error = tr("modupgrade.unsupported_source", value1=redact_source_url(source.url))
            source.fetched_at = time.time()
            return source, parsed, bodies
        for name in UPDATE_MANIFEST_NAMES:
            if cancel():
                break
            try:
                body = None
                if not force_refresh:
                    conn = _cache_init(cache_path)
                    try:
                        body = _load_cached_manifest(conn, source, name, 1800)
                    finally:
                        conn.close()
                if body is None:
                    if kind == "mega":
                        body = MegacmdAdapter(source.url, dict(config or {})).read_manifest(name, timeout)
                    elif scheme == "file" and _file_url_path(source.url).is_file():
                        body = _archive_read_member(_file_url_path(source.url), name)
                    elif scheme == "csb":
                        _host, _access, _secret, _bucket, prefix = _s3_parts(source.url)
                        key = "/".join(part for part in (prefix.strip("/"), name) if part)
                        body = _s3_signed_request(source.url, query={}, object_key=key, timeout=timeout)
                    else:
                        body = _http_read(_join_remote_url(source.url, name), timeout)
                bodies[name] = body
                parsed.extend(parse_update_manifest(body, source.url, discovery_priority=source.priority))
            except urllib.error.HTTPError as exc:
                if exc.code not in {404, 550}:
                    errors.append(_redacted_error(exc))
            except (FileNotFoundError, ValueError, ET.ParseError, OSError) as exc:
                errors.append(_redacted_error(exc))
        source.error = _redacted_error("\n".join(errors))
        source.status = "available" if parsed else ("cancelled" if cancel() else "error")
        source.fetched_at = time.time()
        return source, parsed, bodies

    manifests: list[ModUpdateManifest] = []
    source_results: list[tuple[ModUpdateSource, list[ModUpdateManifest], dict[str, bytes]]] = []
    executor = ThreadPoolExecutor(max_workers=max(1, min(8, int(workers or 4))))
    futures = [executor.submit(read_source, source) for source in sources]
    try:
        for index, future in enumerate(as_completed(futures), 1):
            if cancel():
                plan.cancelled = True
                break
            result = future.result()
            source_results.append(result)
            manifests.extend(result[1])
            progress("manifest", index, len(futures), result[0].url)
    finally:
        executor.shutdown(wait=not plan.cancelled, cancel_futures=True)
    conn = _cache_init(cache_path)
    try:
        for source, parsed, bodies in source_results:
            for name, body in bodies.items():
                _cache_manifest(conn, source, name, body)
            stored = asdict(source)
            stored["url"] = redact_source_url(source.url)
            conn.execute(
                "INSERT OR REPLACE INTO mod_update_sources(source_url, priority, last_status, last_error, fetched_at, payload) VALUES(?,?,?,?,?,?)",
                (redact_source_url(source.url), source.priority, source.status, redact_source_url(source.error), source.fetched_at, _json_dump(stored)),
            )
        conn.commit()
    finally:
        conn.close()
    applicable = [item for item in _select_manifest_group(manifests) if manifest_applies(item, plan.game, root)]
    if cancel():
        plan.cancelled = True
        return plan

    def build_one(manifest: ModUpdateManifest) -> ModUpdateTask:
        candidates = [manifest, *manifest.alternative_sources]
        active_manifest: ModUpdateManifest | None = None
        remote_files: list[ModUpdateRemoteFile] | None = None
        last_error: Exception | None = None
        for candidate in candidates:
            try:
                torrent_descriptor = b""
                if p2p_enabled and candidate.torrent_file_name:
                    try:
                        if _monotorrent_path(config) is None:
                            raise FileNotFoundError("MonoTorrent host is not bundled")
                        torrent_descriptor = _read_torrent_descriptor(candidate, timeout, config)
                        remote_files = _torrent_remote_files(torrent_descriptor, candidate)
                    except Exception:
                        torrent_descriptor = b""
                        remote_files = None
                else:
                    remote_files = None
                if remote_files is None:
                    remote_files = None if force_refresh else _load_cached_remote_files(candidate, cache_path)
                    if remote_files is None:
                        try:
                            remote_files = list_remote_files(candidate, timeout=timeout, cancel=cancel, config=config)
                            _cache_remote_files(remote_files, cache_path)
                        except Exception:
                            # FTP credentials/control connection can fail even
                            # though the official manifest was readable.  In
                            # that case use the public mirror's file tree to
                            # build the plan, while retaining the official
                            # manifest for GUID/version/conditions.
                            if mirror_files and mirror_mode in {"auto", "betterrepack"}:
                                from .mod_update_mirror import betterrepack_files_for_manifest
                                remote_files = betterrepack_files_for_manifest(
                                    candidate,
                                    mirror_files,
                                    source_url=mirror_url or "https://mod.xrmpc.com/betterrepack_crawl.ndjson",
                                )
                                if not remote_files:
                                    raise
                            else:
                                raise
                active_manifest = candidate
                break
            except Exception as exc:
                last_error = exc
                continue
        if active_manifest is None:
            detail = _redacted_error(str(last_error or "").strip()) or type(last_error).__name__
            return ModUpdateTask(manifest=manifest, status="error", error=detail)
        try:
            task = build_update_task(active_manifest, remote_files or [], root)
            if mirror_files:
                from .mod_update_mirror import match_betterrepack_files
                matched_mirror = match_betterrepack_files(
                    active_manifest,
                    remote_files or [],
                    mirror_files,
                    source_url=mirror_url or "https://mod.xrmpc.com/betterrepack_crawl.ndjson",
                )
                if matched_mirror:
                    # Preserve official URLs for automatic retry.  In explicit
                    # mirror mode, switch the selected item to HTTPS while the
                    # official file list remains the fallback.
                    if mirror_mode == "betterrepack":
                        official_by_path = {
                            item.relative_path.casefold(): item for item in (remote_files or [])
                        }
                        for item in task.items:
                            mirror = next(
                                (value for value in matched_mirror if value.relative_path.casefold() == item.relative_path.casefold()),
                                None,
                            )
                            if mirror is not None and item.is_download:
                                item.remote_url = mirror.remote_url
                    task.fallback_files = list(matched_mirror) if mirror_mode == "auto" else list(remote_files or [])
            if p2p_enabled and active_manifest.torrent_file_name and remote_files and str(remote_files[0].remote_url).startswith("torrent://"):
                try:
                    task.torrent_descriptor = _read_torrent_descriptor(active_manifest, timeout, config)
                except Exception:
                    task.torrent_descriptor = b""
            task.alternative_sources = [item for item in candidates if item is not active_manifest]
            ignored = _load_ignorelist(root)
            if ignored:
                for item in task.items:
                    candidates = {item.relative_path.casefold(), Path(item.relative_path).name.casefold(), Path(item.relative_path).stem.casefold()}
                    if candidates & ignored:
                        item.selected = False
                        item.safe = False
                        item.reason = "ignorelist.txt"
                task.selected = any(item.selected for item in task.items if item.is_download)
            return task
        except Exception as exc:
            detail = _redacted_error(str(exc).strip()) or type(exc).__name__
            return ModUpdateTask(manifest=active_manifest, status="error", error=detail)
    executor = ThreadPoolExecutor(max_workers=max(1, min(8, int(workers or 4))))
    futures = [executor.submit(build_one, manifest) for manifest in applicable]
    try:
        for index, future in enumerate(as_completed(futures), 1):
            if cancel():
                plan.cancelled = True
                break
            task = future.result()
            if task.items or task.status == "error":
                plan.tasks.append(task)
            progress("compare", index, len(futures), task.manifest.name)
    finally:
        executor.shutdown(wait=not plan.cancelled, cancel_futures=True)
    plan.errors.extend(_apply_manifest_expansions(plan.tasks))
    plan.tasks = [task for task in plan.tasks if task.items or task.status == "error"]
    plan.tasks.sort(key=lambda item: item.manifest.name.casefold())
    return plan


def _atomic_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _download_file(
    url: str,
    target: Path,
    timeout: float,
    progress: Callable[[int, int], None] | None = None,
    *,
    control: ModUpdateTransferControl | None = None,
    cancel: Callable[[], bool] | None = None,
    config: Mapping[str, object] | None = None,
) -> None:
    # Normalize externally supplied/cached URLs at the final boundary too.
    # Older catalogs occasionally stored FTP paths with literal spaces.
    url = _normalize_remote_url(str(url or ""))
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "mega-object":
        query = urllib.parse.parse_qs(parsed.query)
        source = str((query.get("source") or [""])[0])
        remote_path = str((query.get("path") or [""])[0])
        if not source or not remote_path:
            raise ValueError(tr("modupgrade.unsupported_source", value1=url))
        MegacmdAdapter(source, dict(config or {})).download(
            {"remote_path": remote_path}, target, timeout, cancel
        )
        if progress:
            progress(target.stat().st_size, target.stat().st_size)
        return
    if parsed.scheme == "csb-object":
        query = urllib.parse.parse_qs(parsed.query)
        source = str((query.get("source") or [""])[0])
        key = str((query.get("key") or [""])[0])
        body = _s3_signed_request(source, query={}, object_key=key, timeout=timeout)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        if progress:
            progress(len(body), len(body))
        return
    if parsed.scheme == "archive":
        query = urllib.parse.parse_qs(parsed.query)
        archive_text = str((query.get("archive") or [""])[0])
        member = str((query.get("member") or [""])[0])
        if not archive_text or not member:
            raise ValueError(tr("modupgrade.unsupported_source", value1=url))
        archive_path = Path(urllib.parse.unquote(archive_text)).expanduser().resolve(strict=False)
        _archive_extract_member(archive_path, member, target)
        if progress:
            progress(target.stat().st_size, target.stat().st_size)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    current = part.stat().st_size if part.is_file() else 0
    headers = {"User-Agent": "OnionProtocol ModUpdater/1.0"}
    if current:
        headers["Range"] = f"bytes={current}-"
    request = urllib.request.Request(url, headers=headers)
    response = urllib.request.urlopen(request, timeout=min(5.0, max(1.0, float(timeout))))
    with _ACTIVE_NETWORK_LOCK:
        _ACTIVE_HTTP_RESPONSES.add(response)
    try:
        status = int(getattr(response, "status", 200) or 200)
        if current and status != 206:
            current = 0
        mode = "ab" if current and status == 206 else "wb"
        response_length = int(response.headers.get("Content-Length") or 0)
        total = current + response_length if response_length else 0
        with part.open(mode) as output:
            if progress:
                progress(current, total)
            while True:
                if control:
                    control.wait(cancel)
                elif cancel and cancel():
                    raise InterruptedError("cancelled")
                block = response.read(1024 * 1024)
                if not block:
                    break
                output.write(block)
                current += len(block)
                if progress:
                    progress(current, total)
        os.replace(part, target)
    finally:
        with _ACTIVE_NETWORK_LOCK:
            _ACTIVE_HTTP_RESPONSES.discard(response)
        response.close()


def _archive_members(archive_path: Path) -> list[tuple[str, int, float]]:
    """Return archive files as normalized path, size and mtime."""
    try:
        with zipfile.ZipFile(archive_path) as archive:
            result = []
            for info in archive.infolist():
                name = _normalize_relative_path(info.filename, allow_empty=True)
                if not name or info.is_dir():
                    continue
                timestamp = 0.0
                try:
                    timestamp = datetime(*info.date_time).timestamp()
                except (OverflowError, OSError, ValueError):
                    pass
                result.append((name, int(info.file_size or 0), timestamp))
            return result
    except (OSError, zipfile.BadZipFile):
        pass
    seven_zip = Path(__file__).resolve().parents[2] / "third_party" / "7zip" / "7z.exe"
    if not seven_zip.is_file():
        raise ValueError(tr("modupgrade.unsupported_source", value1=archive_path))
    result: list[tuple[str, int, float]] = []
    completed = subprocess.run([str(seven_zip), "l", "-slt", str(archive_path)], capture_output=True, text=True, timeout=60, check=False)
    if completed.returncode != 0:
        raise ValueError(tr("modupgrade.unsupported_source", value1=archive_path))
    fields: dict[str, str] = {}
    for line in completed.stdout.splitlines() + [""]:
        if line.strip() and " = " in line:
            key, value = line.split(" = ", 1)
            fields[key.strip().casefold()] = value.strip()
            continue
        name = fields.get("path", "")
        if name and fields.get("folder", "").casefold() not in {"+", "1", "true"}:
            normalized = _normalize_relative_path(name, allow_empty=True)
            if normalized:
                try:
                    size = int(fields.get("size", "0") or 0)
                except ValueError:
                    size = 0
                modified = 0.0
                try:
                    modified = datetime.fromisoformat(fields.get("modified", "").replace("Z", "+00:00")).timestamp()
                except (TypeError, ValueError, OverflowError):
                    pass
                result.append((normalized, size, modified))
        fields = {}
    return result


def _archive_extract_member(archive_path: Path, member: str, target: Path) -> None:
    member = _normalize_relative_path(member)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive_path) as archive, archive.open(member, "r") as source, target.open("wb") as output:
            shutil.copyfileobj(source, output)
        return
    except (OSError, KeyError, zipfile.BadZipFile):
        pass
    seven_zip = Path(__file__).resolve().parents[2] / "third_party" / "7zip" / "7z.exe"
    with target.open("wb") as output:
        completed = subprocess.run([str(seven_zip), "e", "-so", str(archive_path), member], stdout=output, stderr=subprocess.PIPE, timeout=120, check=False)
    if completed.returncode != 0:
        target.unlink(missing_ok=True)
        raise IOError(completed.stderr.decode(errors="replace").strip() or f"archive member missing: {member}")


def _archive_read_member(archive_path: Path, member: str) -> bytes:
    fd, raw_path = tempfile.mkstemp(prefix="onion_manifest_", suffix=".xml")
    os.close(fd)
    temp = Path(raw_path)
    try:
        _archive_extract_member(archive_path, member, temp)
        return temp.read_bytes()
    finally:
        temp.unlink(missing_ok=True)


def _bdecode(data: bytes, index: int = 0) -> tuple[object, int]:
    if index >= len(data):
        raise ValueError("truncated torrent metadata")
    token = data[index:index + 1]
    if token == b"i":
        end = data.index(b"e", index + 1)
        return int(data[index + 1:end]), end + 1
    if token == b"l":
        index += 1
        values: list[object] = []
        while data[index:index + 1] != b"e":
            value, index = _bdecode(data, index)
            values.append(value)
        return values, index + 1
    if token == b"d":
        index += 1
        values: dict[bytes, object] = {}
        while data[index:index + 1] != b"e":
            key, index = _bdecode(data, index)
            value, index = _bdecode(data, index)
            if not isinstance(key, bytes):
                raise ValueError("invalid torrent dictionary key")
            values[key] = value
        return values, index + 1
    colon = data.index(b":", index)
    size = int(data[index:colon])
    start = colon + 1
    end = start + size
    if end > len(data):
        raise ValueError("truncated torrent string")
    return data[start:end], end


def _torrent_remote_files(descriptor: bytes, manifest: ModUpdateManifest) -> list[ModUpdateRemoteFile]:
    root, end = _bdecode(descriptor)
    if end != len(descriptor) or not isinstance(root, dict):
        raise ValueError("invalid torrent metadata")
    info = root.get(b"info")
    if not isinstance(info, dict):
        raise ValueError("torrent has no info dictionary")
    name = str(info.get(b"name", b"").decode("utf-8", errors="replace"))
    files = info.get(b"files")
    entries: list[tuple[str, int]] = []
    if isinstance(files, list):
        for item in files:
            if not isinstance(item, dict):
                continue
            parts = item.get(b"path")
            if not isinstance(parts, list):
                continue
            relative = "/".join(str(part.decode("utf-8", errors="replace")) for part in parts if isinstance(part, bytes))
            entries.append((relative, int(item.get(b"length") or 0)))
    else:
        length = int(info.get(b"length") or 0)
        if name:
            entries.append((name, length))
    if not entries:
        raise ValueError("torrent contains no files")
    descriptor_text = base64.urlsafe_b64encode(descriptor).decode("ascii").rstrip("=")
    output: list[ModUpdateRemoteFile] = []
    multi_file = isinstance(files, list)
    mapping_prefix = _normalize_relative_path(manifest.torrent_server_path, allow_empty=True).strip("/")
    for relative, size in entries:
        raw_clean = _normalize_relative_path(relative)
        physical = raw_clean
        if multi_file and name and not raw_clean.casefold().startswith(name.casefold() + "/"):
            physical = _normalize_relative_path(f"{name}/{raw_clean}")
        clean = raw_clean
        # TorrentServerPath identifies the directory inside the Torrent that
        # maps to ClientPath.  Refuse ambiguous paths outside that mapping.
        candidates = [mapping_prefix]
        if name and mapping_prefix.casefold().startswith(name.casefold() + "/"):
            candidates.append(mapping_prefix[len(name) + 1:])
        if mapping_prefix:
            matched = next((prefix for prefix in candidates if clean.casefold() == prefix.casefold() or clean.casefold().startswith(prefix.casefold() + "/")), None)
            if matched is None:
                continue
            clean = clean[len(matched):].lstrip("/")
        elif name and clean.casefold().startswith(name.casefold() + "/"):
            clean = clean[len(name) + 1:]
        if not clean:
            continue
        output.append(ModUpdateRemoteFile(
            source_url=manifest.source_url,
            manifest_guid=manifest.guid,
            relative_path=clean,
            remote_url=f"torrent:///?descriptor={descriptor_text}&path={urllib.parse.quote(physical)}",
            size=size,
            torrent_path=physical,
        ))
    return output


def _torrent_descriptor_url(manifest: ModUpdateManifest) -> str:
    path = manifest.torrent_server_path or manifest.server_path
    if not manifest.torrent_file_name:
        return ""
    return _join_remote_url(_join_remote_url(manifest.source_url, path), manifest.torrent_file_name)


def _read_torrent_descriptor(manifest: ModUpdateManifest, timeout: float, config: Mapping[str, object] | None = None) -> bytes:
    source = manifest.source_url
    scheme = urllib.parse.urlparse(source).scheme.casefold()
    if scheme == "file" and _file_url_path(source).is_file():
        return _archive_read_member(_file_url_path(source), manifest.torrent_file_name)
    if scheme == "csb":
        _host, _access, _secret, _bucket, prefix = _s3_parts(source)
        key = "/".join(part for part in (prefix.strip("/"), (manifest.torrent_server_path or manifest.server_path).strip("/"), manifest.torrent_file_name.strip("/")) if part)
        return _s3_signed_request(source, query={}, object_key=key, timeout=timeout)
    if source_kind(source) == "mega":
        adapter = MegacmdAdapter(source, dict(config or {}))
        fd, raw_path = tempfile.mkstemp(prefix="onion_mega_torrent_", suffix=".torrent")
        os.close(fd)
        target = Path(raw_path)
        try:
            adapter.download({"remote_path": (manifest.torrent_server_path or manifest.server_path).rstrip("/") + "/" + manifest.torrent_file_name}, target, timeout)
            return target.read_bytes()
        finally:
            target.unlink(missing_ok=True)
    return _http_read(_torrent_descriptor_url(manifest), timeout)


def _archive_url(archive_path: Path, member: str) -> str:
    query = urllib.parse.urlencode({"archive": str(archive_path), "member": member})
    return f"archive:///?{query}"


def _file_url_path(url: str) -> Path:
    parsed = urllib.parse.urlparse(str(url or ""))
    raw = urllib.request.url2pathname(urllib.parse.unquote(parsed.path))
    if parsed.netloc and parsed.netloc not in {"", "localhost"}:
        raw = f"//{parsed.netloc}{raw}"
    return Path(raw).expanduser().resolve(strict=False)


def _remote_files_from_archive(url: str, guid: str, server_path: str, recursive: bool) -> list[ModUpdateRemoteFile]:
    parsed = urllib.parse.urlparse(url)
    archive_path = _file_url_path(url)
    prefix = _normalize_relative_path(server_path, allow_empty=True).rstrip("/")
    output: list[ModUpdateRemoteFile] = []
    for name, size, modified in _archive_members(archive_path):
        if prefix and not (name.casefold() == prefix.casefold() or name.casefold().startswith(prefix.casefold() + "/")):
            continue
        relative = name[len(prefix):].lstrip("/") if prefix else name
        if not relative or ("/" in relative and not recursive):
            continue
        output.append(ModUpdateRemoteFile(
            source_url=url,
            manifest_guid=guid,
            relative_path=relative,
            remote_url=_archive_url(archive_path, name),
            size=size,
            modified_at=modified,
        ))
    return output


def _remote_files_from_s3(url: str, guid: str, server_path: str, recursive: bool, timeout: float, cancel: Callable[[], bool]) -> list[ModUpdateRemoteFile]:
    _host, _access, _secret, _bucket, source_prefix = _s3_parts(url)
    prefix = "/".join(part for part in (source_prefix.strip("/"), str(server_path or "").strip("/")) if part)
    output: list[ModUpdateRemoteFile] = []
    token = ""
    while not cancel():
        query: dict[str, str] = {"list-type": "2", "prefix": prefix}
        if token:
            query["continuation-token"] = token
        body = _s3_signed_request(url, query=query, timeout=timeout)
        root = ET.fromstring(body)
        for node in _descendants(root, "Contents"):
            key = _text(next(iter(_children(node, "Key")), None))
            if not key or key.endswith("/"):
                continue
            relative = key[len(prefix):].lstrip("/") if prefix else key
            if not relative or ("/" in relative and not recursive):
                continue
            size = 0
            try:
                size = int(_text(next(iter(_children(node, "Size")), None), "0") or 0)
            except ValueError:
                pass
            modified = 0.0
            try:
                modified = datetime.fromisoformat(_text(next(iter(_children(node, "LastModified")), None)).replace("Z", "+00:00")).timestamp()
            except (TypeError, ValueError, OverflowError):
                pass
            object_query = urllib.parse.urlencode({"source": url, "key": key})
            output.append(ModUpdateRemoteFile(url, guid, relative, f"csb-object:///?{object_query}", size=size, modified_at=modified))
        truncated = _text(next(iter(_descendants(root, "IsTruncated")), None)).casefold() == "true"
        token = _text(next(iter(_descendants(root, "NextContinuationToken")), None)) if truncated else ""
        if not token:
            break
    return output


def _batch_path(game_root: Path, batch_id: str) -> Path:
    return game_root / "OnionProtocol_Backups" / "ModUpdates" / batch_id


def _aria2_path(config: Mapping[str, object] | None = None) -> Path | None:
    config = config or {}
    candidates = [
        str(config.get("aria2_path") or "").strip(),
        str(config.get("mod_upgrade_aria2_path") or "").strip(),
    ]
    bundled_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    candidates.extend((
        str(bundled_root / "tools" / "aria2" / "aria2c.exe"),
        str(Path(__file__).resolve().parents[2] / "third_party" / "aria2" / "aria2c.exe"),
    ))
    for raw in candidates:
        if raw and Path(raw).is_file():
            return Path(raw)
    return None


def _download_cache_path(
    game_root: Path,
    url: str,
    relative_path: str,
    expected_size: int = 0,
) -> Path:
    """Return a stable seven-day resumable target for one remote file."""
    cache_root = game_root / "OnionProtocol_Backups" / "ModUpdates" / ".downloads"
    identity = "|".join((source_ref(url), str(relative_path), str(int(expected_size or 0))))
    digest = hashlib.sha256(identity.encode("utf-8", errors="replace")).hexdigest()
    suffix = Path(str(relative_path or "")).suffix or ".download"
    return cache_root / digest[:2] / f"{digest}{suffix}"


def _cleanup_download_cache(game_root: str | Path, retention_days: int = 7) -> list[str]:
    """Remove only stale resumable download artifacts, never formal backups."""
    root = (Path(game_root).resolve(strict=False) / "OnionProtocol_Backups" / "ModUpdates" / ".downloads").resolve(strict=False)
    if not root.is_dir():
        return []
    cutoff = time.time() - max(1, int(retention_days or 7)) * 86400
    removed: list[str] = []
    for path in root.rglob("*"):
        try:
            if not path.is_file() or path.stat().st_mtime > cutoff:
                continue
        except OSError:
            continue
        try:
            path.unlink()
            removed.append(str(path))
        except OSError:
            continue
    for directory in sorted((item for item in root.rglob("*") if item.is_dir()), reverse=True):
        try:
            directory.rmdir()
        except OSError:
            pass
    return removed


def _monotorrent_path(config: Mapping[str, object] | None = None) -> Path | None:
    config = config or {}
    candidates = [
        str(config.get("monotorrent_path") or "").strip(),
        str(config.get("mod_upgrade_monotorrent_path") or "").strip(),
    ]
    bundled_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    candidates.extend((
        str(bundled_root / "tools" / "monotorrent" / "OnionProtocol.MonoTorrentHost.exe"),
        str(Path(__file__).resolve().parents[2] / "third_party" / "monotorrent" / "OnionProtocol.MonoTorrentHost.exe"),
    ))
    for raw in candidates:
        if raw and Path(raw).is_file():
            return Path(raw)
    return None


def _run_resumable_process(
    command: list[str],
    *,
    control: ModUpdateTransferControl | None,
    cancel: Callable[[], bool] | None,
    inactivity_timeout: float,
    activity_probe: Callable[[], int] | None = None,
    progress_callback: Callable[[int], None] | None = None,
) -> None:
    """Run a hidden transfer process and safely restart it after a pause."""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    last_activity = time.monotonic()
    last_value = activity_probe() if activity_probe else 0
    while True:
        if control:
            control.wait(cancel)
        elif cancel and cancel():
            raise InterruptedError("cancelled")
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=creationflags,
        )
        if control:
            control.register(process)
        paused_restart = False
        try:
            while process.poll() is None:
                if (control and control.cancelled) or (cancel and cancel()):
                    process.terminate()
                    raise InterruptedError("cancelled")
                if control and control.paused:
                    process.terminate()
                    paused_restart = True
                    break
                if activity_probe:
                    value = activity_probe()
                    if progress_callback:
                        progress_callback(max(0, int(value)))
                    if value != last_value:
                        last_value = value
                        last_activity = time.monotonic()
                    elif time.monotonic() - last_activity >= max(1.0, inactivity_timeout):
                        process.terminate()
                        raise TimeoutError("transfer made no progress")
                time.sleep(0.1)
            try:
                stdout, stderr = process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()
        finally:
            if control:
                control.unregister(process)
        if paused_restart:
            if control:
                control.wait(cancel)
            continue
        if process.returncode != 0:
            raise IOError((stderr or stdout or "transfer failed").strip())
        return


def _run_monotorrent_process(
    command: list[str],
    completion_path: Path,
    *,
    keep_seeding: bool,
    control: ModUpdateTransferControl | None,
    cancel: Callable[[], bool] | None,
    inactivity_timeout: float,
    activity_probe: Callable[[], int],
) -> subprocess.Popen | None:
    """Wait for the selected files, then detach a successful seed process."""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    last_activity = time.monotonic()
    last_value = activity_probe()
    while True:
        completion_path.unlink(missing_ok=True)
        if control:
            control.wait(cancel)
        elif cancel and cancel():
            raise InterruptedError("cancelled")
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=creationflags,
        )
        if control:
            control.register(process)
        paused_restart = False
        detached = False
        try:
            while process.poll() is None and not completion_path.is_file():
                if (control and control.cancelled) or (cancel and cancel()):
                    process.terminate()
                    raise InterruptedError("cancelled")
                if control and control.paused:
                    process.terminate()
                    paused_restart = True
                    break
                value = activity_probe()
                if value != last_value:
                    last_value = value
                    last_activity = time.monotonic()
                elif time.monotonic() - last_activity >= max(1.0, inactivity_timeout):
                    process.terminate()
                    raise TimeoutError("Torrent transfer made no progress")
                time.sleep(0.1)
            if completion_path.is_file():
                if keep_seeding and process.poll() is None:
                    with _MONOTORRENT_SEED_LOCK:
                        _MONOTORRENT_SEED_PROCESSES.add(process)
                    detached = True
                    return process
                process.wait(timeout=1)
            stdout, stderr = process.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate()
        finally:
            if control:
                control.unregister(process)
            if not detached and process.poll() is None:
                process.terminate()
        if paused_restart:
            if control:
                control.wait(cancel)
            continue
        if process.returncode != 0:
            raise IOError((stderr or stdout or "MonoTorrent transfer failed").strip())
        return None


def _download_torrent_with_monotorrent(
    descriptor: bytes,
    destination: Path,
    *,
    timeout: float,
    config: Mapping[str, object] | None = None,
    selected_paths: Iterable[str] = (),
    control: ModUpdateTransferControl | None = None,
    cancel: Callable[[], bool] | None = None,
) -> subprocess.Popen | None:
    binary = _monotorrent_path(config)
    if binary is None:
        raise FileNotFoundError("MonoTorrent host is not bundled or configured")
    destination.mkdir(parents=True, exist_ok=True)
    cache_directory = destination / ".monotorrent-cache"
    cache_directory.mkdir(parents=True, exist_ok=True)
    torrent_path = cache_directory / ".onion-update.torrent"
    torrent_path.write_bytes(descriptor)
    remote_entries = _torrent_remote_files(descriptor, ModUpdateManifest("", "", "", ""))
    selected = {_normalize_relative_path(item).casefold() for item in selected_paths if str(item or "").strip()}
    selected_entries = [item for item in remote_entries if not selected or item.torrent_path.casefold() in selected]
    if selected and not selected_entries:
        raise ValueError("selected Torrent files are not present in metadata")
    torrent_settings = config.get("mod_upgrade") if isinstance(config, Mapping) and isinstance(config.get("mod_upgrade"), dict) else {}
    request_path = cache_directory / "request.json"
    completion_path = cache_directory / "complete.marker"
    keep_seeding = bool(torrent_settings.get("p2p_seed_after_complete", True))
    request = {
        "torrentPath": str(torrent_path),
        "destination": str(destination),
        "cacheDirectory": str(cache_directory),
        "selectedPaths": [item.torrent_path for item in selected_entries],
        "listenPort": max(0, int(torrent_settings.get("p2p_port") or 0)),
        "portForward": bool(torrent_settings.get("p2p_port_forward", False)),
        "downloadLimit": max(0, int(torrent_settings.get("download_limit") or 0)),
        "uploadLimit": max(0, int(torrent_settings.get("p2p_upload_limit") or 0)),
        "seedAfterComplete": keep_seeding,
        "completionPath": str(completion_path),
    }
    request_path.write_text(json.dumps(request, ensure_ascii=True), encoding="utf-8")
    command = [str(binary), str(request_path)]
    try:
        seed_process = _run_monotorrent_process(
            command,
            completion_path,
            keep_seeding=keep_seeding,
            control=control,
            cancel=cancel,
            inactivity_timeout=max(180.0, float(timeout)),
            activity_probe=lambda: sum(path.stat().st_size for path in destination.rglob("*") if path.is_file() and path != torrent_path and path != request_path),
        )
    finally:
        request_path.unlink(missing_ok=True)
        completion_path.unlink(missing_ok=True)
        if locals().get("seed_process") is None:
            torrent_path.unlink(missing_ok=True)
    return locals().get("seed_process")


def _download_with_backend(
    url: str,
    target: Path,
    timeout: float,
    config: Mapping[str, object] | None = None,
    *,
    control: ModUpdateTransferControl | None = None,
    cancel: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
    progress_total: int = 0,
) -> None:
    config = config or {}
    settings = config.get("mod_upgrade") if isinstance(config.get("mod_upgrade"), dict) else {}
    use_aria2 = bool(settings.get("use_aria2", True))
    url = _normalize_remote_url(str(url or ""))
    if target.is_file() and int(progress_total or 0) > 0 and target.stat().st_size == int(progress_total):
        if progress:
            progress(int(progress_total), int(progress_total))
        return
    scheme = urllib.parse.urlparse(url).scheme.casefold()
    binary = _aria2_path(config) if use_aria2 and scheme in {"http", "https", "ftp"} else None
    if binary is None:
        try:
            _download_file(url, target, timeout, progress=progress, control=control, cancel=cancel, config=config)
        except TypeError as exc:
            # Keep the small transfer seam compatible with older test and
            # plugin downloaders that accept only (url, target, timeout).
            if "unexpected keyword" not in str(exc):
                raise
            _download_file(url, target, timeout)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [
        str(binary), "--no-conf=true", "--enable-rpc=true", "--rpc-listen-all=false",
        f"--rpc-listen-port={secrets.randbelow(10000) + 40000}", f"--rpc-secret={secrets.token_urlsafe(24)}", "--allow-overwrite=true",
        "--auto-file-renaming=false", "--continue=true", "--file-allocation=none", "--check-integrity=true",
        "--dir", str(target.parent), "--out", target.name, str(url),
    ]
    direct_limit = int(settings.get("download_limit") or 0)
    if direct_limit > 0:
        command.insert(-1, f"--max-overall-download-limit={direct_limit}")
    _run_resumable_process(
        command,
        control=control,
        cancel=cancel,
        inactivity_timeout=max(180.0, float(timeout)),
        activity_probe=lambda: target.stat().st_size if target.is_file() else 0,
        progress_callback=(lambda value: progress(value, int(progress_total or 0))) if progress else None,
    )


def _game_relative(root: Path, target: Path) -> str:
    try:
        return target.resolve(strict=False).relative_to(root.resolve(strict=False)).as_posix()
    except ValueError as exc:
        raise ValueError(tr("modupgrade.path_outside_game", value1=target)) from exc


def _safe_batch_backup(batch_root: Path, backup: Path) -> Path:
    candidate = backup.resolve(strict=False)
    try:
        candidate.relative_to(batch_root.resolve(strict=False))
    except ValueError as exc:
        raise ValueError(tr("modupgrade.invalid_path", value1=backup)) from exc
    probe = backup
    base = batch_root.resolve(strict=False)
    while probe != batch_root and probe != probe.parent:
        if probe.is_symlink():
            raise ValueError(tr("modupgrade.invalid_path", value1=backup))
        probe = probe.parent
    return candidate


def _rollback_task_items(task_items: list[ModUpdateBatchItem], root: Path) -> None:
    """Best-effort rollback for one Modpack; never overwrites a changed file."""
    for item in reversed(task_items):
        target = Path(item.target_path)
        if item.journal_state in {"staging", "verified"}:
            item.status = "rolled_back"
            continue
        try:
            target.resolve(strict=False).relative_to(root.resolve(strict=False))
        except ValueError:
            item.status = "rollback_invalid_target"
            continue
        try:
            if item.action == "extra":
                if item.backup_path and Path(item.backup_path).is_file() and not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item.backup_path, target)
                    item.status = "rolled_back"
                elif target.exists():
                    item.status = "rolled_back"
                else:
                    item.status = "rollback_missing_backup"
                continue
            if item.action == "new":
                if target.is_file() and item.new_sha256 and _file_sha256(target) == item.new_sha256:
                    target.unlink()
                    item.status = "rolled_back"
                elif not target.exists():
                    item.status = "rolled_back"
                else:
                    item.status = "rollback_conflict"
                continue
            if item.backup_path and Path(item.backup_path).is_file():
                if target.exists():
                    actual = _file_sha256(target)
                    if item.old_sha256 and actual == item.old_sha256:
                        item.status = "rolled_back"
                        continue
                    if item.new_sha256 and actual != item.new_sha256:
                        item.status = "rollback_conflict"
                        continue
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    target.unlink()
                shutil.copy2(item.backup_path, target)
                item.status = "rolled_back"
            else:
                item.status = "rollback_missing_backup"
        except Exception as exc:
            item.status = "rollback_failed"
            item.error = _redacted_error(exc)


def apply_mod_update(
    plan: ModUpdatePlan,
    *,
    selected_extra_paths: Iterable[str] = (),
    config: Mapping[str, object] | None = None,
    timeout: float = 60.0,
    cancel_callback: Callable[[], bool] | None = None,
    progress_callback: ProgressCallback | None = None,
    transfer_control: ModUpdateTransferControl | None = None,
) -> ModUpdateBatch:
    root = Path(plan.game_root).resolve(strict=False)
    batch_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + hashlib.sha1(os.urandom(8)).hexdigest()[:6]
    batch_root = _batch_path(root, batch_id)
    manifest_path = batch_root / "batch.json"
    stage_root = batch_root / "staging"
    batch = ModUpdateBatch(
        batch_id=batch_id,
        game=plan.game,
        game_root=str(root),
        manifest_guids=[task.manifest.guid for task in plan.selected_tasks],
        manifest_path=str(manifest_path),
        staging_path=str(stage_root),
    )
    cancel = cancel_callback or (lambda: False)
    control = transfer_control or ModUpdateTransferControl()
    check = check_running_game_processes()
    if not check.checked:
        batch.status = "blocked"
        batch.errors.append(check.error or tr("modupgrade.game_check_failed"))
        _atomic_json(manifest_path, asdict(batch))
        return batch
    if check.running_processes:
        batch.status = "blocked"
        batch.errors.append(tr("modupgrade.game_running", value1=", ".join(check.running_processes)))
        _atomic_json(manifest_path, asdict(batch))
        return batch
    selected_extra = {str(item).casefold() for item in selected_extra_paths}
    try:
        stage_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        batch.status = "failed"
        batch.errors.append(_redacted_error(exc))
        _atomic_json(manifest_path, asdict(batch))
        return batch
    changed = False
    changed_paths: list[Path] = []
    progress = progress_callback or (lambda *_args: True)
    try:
        downloads = [item for item in plan.selected_items if item.is_download and item.safe]
        extra_count = sum(
            1
            for task in plan.selected_tasks
            for item in task.items
            if item.action == "extra" and str(item.target_path).casefold() in selected_extra
        )
        # Downloads are reported once after validation and once after commit so
        # the UI keeps moving during the staging phase instead of staying at 0%.
        total = len(downloads) * 2 + extra_count
        current = 0
        for task in plan.selected_tasks:
            selected_items = [
                item for item in task.items
                if (item.is_download and item.selected and item.safe)
                or (item.action == "extra" and item.selected and str(item.target_path).casefold() in selected_extra)
            ]
            if not selected_items:
                continue
            task_root = stage_root / task.manifest.guid
            task_items: list[ModUpdateBatchItem] = []
            task_changed = False
            task_failed = False
            torrent_detached = False
            torrent_seed_process: subprocess.Popen | None = None
            try:
                # Phase 1: download and validate everything before touching the game.
                required = sum(max(0, int(item.remote_size or 0)) for item in selected_items if item.is_download)
                required += sum(max(0, int(item.local_size or 0)) for item in selected_items if item.action in {"update", "extra"})
                free = shutil.disk_usage(stage_root).free
                if required and free < required:
                    raise OSError(f"insufficient disk space: {free} < {required}")
                torrent_items = [item for item in selected_items if item.is_download and str(item.remote_url).startswith("torrent://")]
                if torrent_items:
                    try:
                        selected_torrent_paths = [
                            urllib.parse.unquote(str((urllib.parse.parse_qs(urllib.parse.urlparse(item.remote_url).query).get("path") or [item.relative_path])[0]))
                            for item in torrent_items
                        ]
                        torrent_seed_process = _download_torrent_with_monotorrent(
                            task.torrent_descriptor,
                            task_root,
                            timeout=timeout,
                            config=config,
                            selected_paths=selected_torrent_paths,
                            control=control,
                            cancel=cancel,
                        )
                        torrent_detached = torrent_seed_process is not None
                    except InterruptedError:
                        raise
                    except Exception as torrent_error:
                        fallback_files: dict[str, ModUpdateRemoteFile] = {}
                        fallback_error: Exception = torrent_error
                        if task.fallback_files:
                            fallback_files = {
                                remote.relative_path.casefold(): remote for remote in task.fallback_files
                            }
                        for candidate in [task.manifest, *task.alternative_sources]:
                            if fallback_files:
                                break
                            try:
                                fallback_files = {
                                    remote.relative_path.casefold(): remote
                                    for remote in list_remote_files(candidate, timeout=timeout, cancel=cancel, config=config)
                                }
                                if fallback_files:
                                    break
                            except Exception as exc:
                                fallback_error = exc
                        if not fallback_files:
                            raise fallback_error
                        for torrent_item in torrent_items:
                            direct = fallback_files.get(torrent_item.relative_path.casefold())
                            if direct is None:
                                raise FileNotFoundError(torrent_item.relative_path)
                            torrent_item.remote_url = direct.remote_url
                        batch.warnings.append(f"{task.manifest.name}: Torrent fallback: {_redacted_error(torrent_error)}")
                for item in selected_items:
                    control.wait(cancel)
                    if item.action == "extra":
                        if not Path(item.target_path).is_file():
                            raise FileNotFoundError(item.target_path)
                        continue
                    target = Path(item.target_path)
                    batch_item = ModUpdateBatchItem(
                        item.relative_path,
                        str(target),
                        action=item.action,
                        task_guid=task.manifest.guid,
                        game_relative_path=_game_relative(root, target),
                        journal_state="staging",
                        source_ref=source_ref(item.remote_url),
                        verify_method=item.verify_method,
                    )
                    task_items.append(batch_item)
                    if target.exists():
                        current_stat = target.stat()
                        if item.local_size != current_stat.st_size or (item.local_mtime and abs(item.local_mtime - current_stat.st_mtime) > 0.001):
                            raise RuntimeError(tr("modupgrade.local_changed", value1=item.relative_path))
                        batch_item.old_size = current_stat.st_size
                        batch_item.old_sha256 = _file_sha256(target)
                        relative = _game_relative(root, target)
                        predicted_backup = _safe_batch_backup(
                            batch_root,
                            batch_root / "tasks" / task.manifest.guid / "replaced" / Path(*PurePosixPath(relative).parts),
                        )
                        batch_item.backup_path = str(predicted_backup)
                        batch_item.backup_kind = "replaced"
                    transfer_target: Path | None = None
                    if str(item.remote_url).startswith("torrent://"):
                        query = urllib.parse.parse_qs(urllib.parse.urlparse(item.remote_url).query)
                        torrent_path = urllib.parse.unquote(str((query.get("path") or [item.relative_path])[0]))
                        temp_target = task_root / Path(*PurePosixPath(torrent_path).parts)
                        if not temp_target.is_file():
                            raise FileNotFoundError(torrent_path)
                    else:
                        temp_target = task_root / Path(*PurePosixPath(item.relative_path).parts)
                        temp_target.parent.mkdir(parents=True, exist_ok=True)
                        transfer_target = _download_cache_path(
                            root,
                            item.remote_url,
                            item.relative_path,
                            item.remote_size,
                        )
                        transfer_target.parent.mkdir(parents=True, exist_ok=True)
                        # Journal the item before opening the network stream.
                        # A crash or process kill can then be recovered from
                        # the stable cache target on the next attempt.
                        batch_item.staged_path = str(temp_target)
                        batch_item.journal_state = "staging"
                        if batch_item not in batch.items:
                            batch.items.append(batch_item)
                        _atomic_json(manifest_path, asdict(batch))
                        byte_progress = (
                            (lambda done, expected, path=item.relative_path: progress("download-bytes", done, expected, path))
                            if urllib.parse.urlsplit(str(item.remote_url or "")).scheme.casefold() in {"http", "https", "ftp"}
                            else None
                        )
                        try:
                            _download_with_backend(
                                item.remote_url,
                                transfer_target,
                                timeout,
                                config,
                                control=control,
                                cancel=cancel,
                                progress=byte_progress,
                                progress_total=item.remote_size,
                            )
                            shutil.copy2(transfer_target, temp_target)
                        except InterruptedError:
                            raise
                        except Exception as primary_error:
                            if cancel():
                                raise InterruptedError("cancelled") from primary_error
                            fallback_url = ""
                            fallback_remote = next(
                                (remote for remote in task.fallback_files if remote.relative_path.casefold() == item.relative_path.casefold()),
                                None,
                            )
                            if fallback_remote is not None:
                                fallback_url = fallback_remote.remote_url
                            for candidate in task.alternative_sources:
                                if fallback_url:
                                    break
                                try:
                                    alternate = next(
                                        (remote for remote in list_remote_files(candidate, timeout=timeout, cancel=cancel, config=config)
                                         if remote.relative_path.casefold() == item.relative_path.casefold()),
                                        None,
                                    )
                                    if alternate is not None:
                                        fallback_url = alternate.remote_url
                                        break
                                except Exception:
                                    continue
                            if not fallback_url:
                                raise primary_error
                            batch.warnings.append(f"{task.manifest.name}/{item.relative_path}: source retry")
                            item.remote_url = fallback_url
                            transfer_target = _download_cache_path(
                                root,
                                fallback_url,
                                item.relative_path,
                                item.remote_size,
                            )
                            transfer_target.parent.mkdir(parents=True, exist_ok=True)
                            _download_with_backend(
                                fallback_url,
                                transfer_target,
                                timeout,
                                config,
                                control=control,
                                cancel=cancel,
                                progress=(
                                    (lambda done, expected, path=item.relative_path: progress("download-bytes", done, expected, path))
                                    if urllib.parse.urlsplit(str(fallback_url or "")).scheme.casefold() in {"http", "https", "ftp"}
                                    else None
                                ),
                                progress_total=item.remote_size,
                            )
                            shutil.copy2(transfer_target, temp_target)
                    try:
                        if item.remote_size and temp_target.stat().st_size != item.remote_size:
                            raise IOError(tr("modupgrade.download_size_mismatch", value1=item.relative_path))
                        if item.expected_crc32 and _file_crc32(temp_target) != item.expected_crc32:
                            raise IOError(tr("modupgrade.download_hash_mismatch", value1=item.relative_path))
                        if item.expected_sb3u_hash:
                            actual_sb3u = _file_sb3u_hash(temp_target)
                            if actual_sb3u and actual_sb3u != item.expected_sb3u_hash:
                                raise IOError(tr("modupgrade.download_hash_mismatch", value1=item.relative_path))
                        if item.expected_sha256 and _file_sha256(temp_target).casefold() != item.expected_sha256.casefold():
                            raise IOError(tr("modupgrade.download_hash_mismatch", value1=item.relative_path))
                    except Exception:
                        if transfer_target is not None:
                            transfer_target.unlink(missing_ok=True)
                            Path(str(transfer_target) + ".aria2").unlink(missing_ok=True)
                        raise
                    batch_item.new_size = temp_target.stat().st_size
                    batch_item.new_sha256 = _file_sha256(temp_target)
                    batch_item.staged_path = str(temp_target)
                    batch_item.status = "staged"
                    batch_item.journal_state = "verified"
                    if batch_item not in batch.items:
                        batch.items.append(batch_item)
                    _atomic_json(manifest_path, asdict(batch))
                    current += 1
                    progress("download", current, total, item.relative_path)
                # Phase 2: commit this Modpack and journal each mutation.
                for item in selected_items:
                    control.wait(cancel)
                    target = Path(item.target_path)
                    relative = _game_relative(root, target)
                    if item.action == "extra":
                        batch_item = ModUpdateBatchItem(
                            item.relative_path,
                            str(target),
                            action="extra",
                            task_guid=task.manifest.guid,
                            game_relative_path=relative,
                            backup_kind="extra",
                            journal_state="extra_move_planned",
                        )
                        task_items.append(batch_item)
                        backup = _safe_batch_backup(batch_root, batch_root / "tasks" / task.manifest.guid / "extra" / Path(*PurePosixPath(relative).parts))
                        batch_item.backup_path = str(backup)
                        if batch_item not in batch.items:
                            batch.items.append(batch_item)
                        _atomic_json(manifest_path, asdict(batch))
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(target), str(backup))
                        batch_item.status = "backed_up"
                        batch_item.journal_state = "committed"
                        batch_item.committed_at = time.time()
                        task_changed = True
                    else:
                        batch_item = next(item2 for item2 in task_items if item2.target_path == str(target) and item2.action == item.action)
                        if target.exists():
                            old_stat = target.stat()
                            batch_item.old_size = old_stat.st_size
                            batch_item.old_sha256 = _file_sha256(target)
                            backup = _safe_batch_backup(batch_root, batch_root / "tasks" / task.manifest.guid / "replaced" / Path(*PurePosixPath(relative).parts))
                            batch_item.backup_path = str(backup)
                            batch_item.backup_kind = "replaced"
                            batch_item.journal_state = "backup_planned"
                            _atomic_json(manifest_path, asdict(batch))
                            backup.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(target, backup)
                            batch_item.journal_state = "backup_complete"
                            _atomic_json(manifest_path, asdict(batch))
                        staged = Path(batch_item.staged_path)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        batch_item.journal_state = "replace_planned"
                        _atomic_json(manifest_path, asdict(batch))
                        if torrent_detached and str(item.remote_url).startswith("torrent://"):
                            shutil.copy2(staged, target)
                        else:
                            os.replace(staged, target)
                        batch_item.new_size = target.stat().st_size
                        batch_item.new_sha256 = _file_sha256(target)
                        batch_item.status = "applied"
                        batch_item.journal_state = "committed"
                        batch_item.committed_at = time.time()
                        task_changed = True
                    if batch_item not in batch.items:
                        batch.items.append(batch_item)
                    _atomic_json(manifest_path, asdict(batch))
                    current += 1
                    progress("apply", current, total, item.relative_path)
                changed = changed or task_changed
                if task_changed:
                    changed_paths.extend(Path(item.target_path) for item in task_items if item.status in {"applied", "backed_up"})
            except Exception as exc:
                task_failed = True
                if torrent_seed_process is not None:
                    with _MONOTORRENT_SEED_LOCK:
                        _MONOTORRENT_SEED_PROCESSES.discard(torrent_seed_process)
                    try:
                        if torrent_seed_process.poll() is None:
                            torrent_seed_process.terminate()
                    except OSError:
                        pass
                if isinstance(exc, InterruptedError):
                    batch.status = "cancelled"
                else:
                    batch.errors.append(f"{task.manifest.name}: {_redacted_error(exc)}")
                _rollback_task_items(task_items, root)
                batch.items.extend(item for item in task_items if item not in batch.items)
                _atomic_json(manifest_path, asdict(batch))
                if batch.status == "cancelled":
                    break
            finally:
                if not task_failed and not torrent_detached:
                    shutil.rmtree(task_root, ignore_errors=True)
            if task_failed and batch.status == "cancelled":
                break
        if batch.status != "cancelled":
            succeeded = any(item.status in {"applied", "backed_up"} for item in batch.items)
            failed = bool(batch.errors) or any(item.status.startswith(("failed", "rollback", "stale")) for item in batch.items)
            batch.status = "partial" if succeeded and failed else ("completed" if succeeded else "failed")
    except Exception as exc:
        batch.errors.append(_redacted_error(exc))
        batch.status = "partial" if changed else "failed"
    finally:
        batch.finished_at = time.time()
        _atomic_json(manifest_path, asdict(batch))
        if batch.status == "completed" and not _MONOTORRENT_SEED_PROCESSES:
            shutil.rmtree(stage_root, ignore_errors=True)
    if changed:
        cleanup = clear_sideloader_zipmod_cache(config or {})
        if cleanup.errors:
            batch.errors.extend(cleanup.errors)
        _atomic_json(manifest_path, asdict(batch))
        batch.warnings.extend(_refresh_updated_zipmod_index(changed_paths, plan, config or {}))
        _atomic_json(manifest_path, asdict(batch))
    return batch


def restore_mod_update_batch(
    manifest_path: str | Path,
    *,
    cancel_callback: Callable[[], bool] | None = None,
) -> ModUpdateBatch:
    path = Path(manifest_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    check = check_running_game_processes()
    if not check.checked:
        raise RuntimeError(check.error or tr("modupgrade.game_check_failed"))
    if check.running_processes:
        raise RuntimeError(tr("modupgrade.game_running", value1=", ".join(check.running_processes)))
    batch = ModUpdateBatch(
        batch_id=str(data.get("batch_id") or path.parent.name),
        game=str(data.get("game") or ""),
        game_root=str(data.get("game_root") or ""),
        manifest_guids=list(data.get("manifest_guids") or []),
        manifest_path=str(path),
        status="restoring",
        schema_version=int(data.get("schema_version") or 1),
    )
    cancel = cancel_callback or (lambda: False)
    for raw in data.get("items") or []:
        item = ModUpdateBatchItem(**{key: raw.get(key, default) for key, default in asdict(ModUpdateBatchItem("", "")).items()})
        if cancel():
            item.status = "restore_cancelled"
        else:
            target = Path(item.target_path)
            try:
                target.resolve(strict=False).relative_to(Path(batch.game_root).resolve(strict=False))
                probe = target
                while probe != Path(batch.game_root) and probe != probe.parent:
                    if probe.is_symlink():
                        raise ValueError("restore target is a symbolic link")
                    probe = probe.parent
            except ValueError:
                item.status = "restore_invalid_target"
                batch.items.append(item)
                continue
            if item.backup_path:
                try:
                    _safe_batch_backup(path.parent, Path(item.backup_path))
                except ValueError:
                    item.status = "restore_invalid_backup"
                    batch.items.append(item)
                    continue
            if item.action == "new" and target.is_file() and item.new_sha256 and _file_sha256(target) == item.new_sha256:
                target.unlink()
                item.status = "restored"
            elif not item.backup_path or not Path(item.backup_path).is_file():
                item.status = "restore_missing_backup"
            else:
                try:
                    if target.exists():
                        actual = _file_sha256(target)
                        if item.old_sha256 and actual == item.old_sha256:
                            item.status = "restored"
                            batch.items.append(item)
                            continue
                        if item.new_sha256 and actual == item.new_sha256:
                            target.unlink()
                        else:
                            item.status = "restore_conflict"
                            batch.items.append(item)
                            continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item.backup_path, target)
                    item.status = "restored"
                except Exception as exc:
                    item.status = "restore_failed"
            item.error = _redacted_error(exc)
        batch.items.append(item)
    batch.status = "restored" if batch.items and all(item.status == "restored" for item in batch.items) else "partial"
    _atomic_json(path, asdict(batch))
    cleanup = clear_sideloader_zipmod_cache({
        "kk_mods": str(Path(batch.game_root) / "mods"),
        "kks_mods": str(Path(batch.game_root) / "mods"),
    })
    if cleanup.errors:
        batch.errors.extend(cleanup.errors)
        _atomic_json(path, asdict(batch))
    return batch


def resume_mod_update_batch(
    manifest_path: str | Path,
    *,
    cancel_callback: Callable[[], bool] | None = None,
) -> ModUpdateBatch:
    """Continue a schema-v2 journal that stopped during the commit phase."""
    path = Path(manifest_path).resolve(strict=False)
    data = json.loads(path.read_text(encoding="utf-8"))
    if int(data.get("schema_version") or 1) < 2:
        raise ValueError("legacy batches can be restored but cannot resume commit")
    root = Path(str(data.get("game_root") or "")).resolve(strict=False)
    expected_root = (root / "OnionProtocol_Backups" / "ModUpdates").resolve(strict=False)
    try:
        path.relative_to(expected_root)
    except ValueError as exc:
        raise ValueError(tr("modupgrade.invalid_path", value1=path)) from exc
    check = check_running_game_processes()
    if not check.checked:
        raise RuntimeError(check.error or tr("modupgrade.game_check_failed"))
    if check.running_processes:
        raise RuntimeError(tr("modupgrade.game_running", value1=", ".join(check.running_processes)))
    defaults = asdict(ModUpdateBatchItem("", ""))
    items = [ModUpdateBatchItem(**{key: raw.get(key, default) for key, default in defaults.items()}) for raw in data.get("items") or []]
    batch = ModUpdateBatch(
        batch_id=str(data.get("batch_id") or path.parent.name),
        game=str(data.get("game") or ""),
        game_root=str(root),
        manifest_guids=list(data.get("manifest_guids") or []),
        items=items,
        manifest_path=str(path),
        status="resuming",
        errors=list(data.get("errors") or []),
        warnings=list(data.get("warnings") or []),
        staging_path=str(data.get("staging_path") or ""),
        started_at=float(data.get("started_at") or time.time()),
        schema_version=2,
    )
    cancel = cancel_callback or (lambda: False)
    grouped: dict[str, list[ModUpdateBatchItem]] = {}
    for item in items:
        grouped.setdefault(item.task_guid or "legacy", []).append(item)
    for guid, task_items in grouped.items():
        try:
            for item in task_items:
                if cancel():
                    raise InterruptedError("cancelled")
                if item.journal_state == "committed":
                    continue
                target = _safe_target(root, item.game_relative_path)
                if str(target) != str(Path(item.target_path).resolve(strict=False)):
                    raise ValueError(tr("modupgrade.invalid_path", value1=item.target_path))
                if item.action == "extra":
                    backup = _safe_batch_backup(path.parent, Path(item.backup_path))
                    if backup.is_file() and not target.exists():
                        item.status = "backed_up"
                        item.journal_state = "committed"
                    elif target.is_file() and not backup.exists():
                        item.journal_state = "extra_move_planned"
                        _atomic_json(path, asdict(batch))
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(target, backup)
                        item.status = "backed_up"
                        item.journal_state = "committed"
                    else:
                        raise RuntimeError(f"resume conflict: {item.relative_path}")
                    item.committed_at = time.time()
                    _atomic_json(path, asdict(batch))
                    continue
                staged = _safe_batch_backup(path.parent, Path(item.staged_path))
                if not staged.is_file() or (item.new_sha256 and _file_sha256(staged) != item.new_sha256):
                    raise IOError(f"staged file is unavailable or changed: {item.relative_path}")
                if item.action == "new":
                    if target.exists():
                        raise RuntimeError(f"resume conflict: {item.relative_path}")
                else:
                    if not target.is_file() or (item.old_sha256 and _file_sha256(target) != item.old_sha256):
                        raise RuntimeError(f"resume conflict: {item.relative_path}")
                    backup = _safe_batch_backup(path.parent, Path(item.backup_path))
                    if not backup.is_file():
                        item.journal_state = "backup_planned"
                        _atomic_json(path, asdict(batch))
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(target, backup)
                    item.journal_state = "backup_complete"
                    _atomic_json(path, asdict(batch))
                item.journal_state = "replace_planned"
                _atomic_json(path, asdict(batch))
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged, target)
                item.status = "applied"
                item.journal_state = "committed"
                item.committed_at = time.time()
                _atomic_json(path, asdict(batch))
        except InterruptedError:
            batch.status = "cancelled"
            _atomic_json(path, asdict(batch))
            break
        except Exception as exc:
            batch.errors.append(f"{guid}: {_redacted_error(exc)}")
            _rollback_task_items(task_items, root)
            _atomic_json(path, asdict(batch))
    if batch.status != "cancelled":
        committed = any(item.journal_state == "committed" for item in items)
        incomplete = any(item.journal_state != "committed" for item in items)
        batch.status = "partial" if committed and (incomplete or batch.errors) else ("completed" if committed else "failed")
    batch.finished_at = time.time()
    if batch.status == "completed" and batch.staging_path:
        staging = _safe_batch_backup(path.parent, Path(batch.staging_path))
        shutil.rmtree(staging, ignore_errors=True)
    _atomic_json(path, asdict(batch))
    return batch


def _refresh_updated_zipmod_index(paths: Iterable[Path], plan: ModUpdatePlan, config: Mapping[str, object]) -> list[str]:
    """Refresh only the configured source that contains each downloaded file."""
    grouped: dict[tuple[str, str, str], list[Path]] = {}
    roots = {
        "kk": (str(config.get("kk_mods", "") or ""), "kk_mods", "KK Mods"),
        "kks": (str(config.get("kks_mods", "") or ""), "kks_mods", "KKS Mods"),
    }
    for raw in paths:
        path = Path(raw).resolve(strict=False)
        for game, (root_text, source_key, label) in roots.items():
            if not root_text:
                continue
            root = Path(root_text).resolve(strict=False)
            try:
                path.relative_to(root)
            except ValueError:
                continue
            grouped.setdefault((game, source_key, label), []).append(path)
            break
    warnings: list[str] = []
    for (game, source_key, label), files in grouped.items():
        try:
            add_zipmods_to_global_index(files, source_key=source_key, source_label=label, game=game, root=Path(roots[game][0]))
        except Exception as exc:
            # The update itself has already succeeded; a later full index rebuild can repair this.
            warnings.append(f"zipmod index refresh ({game}): {_redacted_error(exc)}")
    return warnings


def list_mod_update_batches(game_root: str | Path) -> list[dict[str, object]]:
    root = Path(game_root) / "OnionProtocol_Backups" / "ModUpdates"
    output: list[dict[str, object]] = []
    for path in sorted(root.glob("*/batch.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["manifest_path"] = str(path)
            data["recoverable"] = bool(
                int(data.get("schema_version") or 1) >= 2
                and any(str(item.get("journal_state") or "") not in {"", "committed"} for item in (data.get("items") or []))
            )
            output.append(data)
        except Exception:
            continue
    return output


def cleanup_mod_update_staging(game_root: str | Path, retention_days: int = 7) -> list[str]:
    """Remove only expired staging data from terminal batches; backups remain."""
    root = (Path(game_root).resolve(strict=False) / "OnionProtocol_Backups" / "ModUpdates").resolve(strict=False)
    removed: list[str] = []
    removed.extend(_cleanup_download_cache(game_root, retention_days))
    cutoff = time.time() - max(1, int(retention_days or 7)) * 86400
    for manifest in root.glob("*/batch.json"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if str(data.get("status") or "").casefold() not in {"completed", "cancelled", "failed", "restored"}:
                continue
            finished = float(data.get("finished_at") or manifest.stat().st_mtime)
            if finished > cutoff:
                continue
            staging = Path(str(data.get("staging_path") or (manifest.parent / "staging"))).resolve(strict=False)
            _safe_batch_backup(manifest.parent, staging)
            if staging.is_dir():
                shutil.rmtree(staging)
                removed.append(str(staging))
        except Exception:
            continue
    return removed


def delete_mod_update_batch(manifest_path: str | Path, game_root: str | Path) -> None:
    """Delete one backup batch after validating it is below the backup root."""
    manifest = Path(manifest_path).resolve(strict=False)
    root = Path(game_root).resolve(strict=False)
    backup_root = (root / "OnionProtocol_Backups" / "ModUpdates").resolve(strict=False)
    try:
        manifest.relative_to(backup_root)
    except ValueError as exc:
        raise ValueError(tr("modupgrade.invalid_path", value1=manifest)) from exc
    if manifest.name.casefold() != "batch.json" or not manifest.is_file():
        raise FileNotFoundError(manifest)
    batch_dir = manifest.parent
    if batch_dir == backup_root:
        raise ValueError(tr("modupgrade.invalid_path", value1=batch_dir))
    shutil.rmtree(batch_dir)
