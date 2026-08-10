"""Safe compatibility layer for KKManager modpack update manifests.

The module deliberately keeps remote discovery, diffing, and applying separate.
Discovery can be tested with cached XML/listing data while applying always stages
and verifies files before touching the game directory.
"""

from __future__ import annotations

import ftplib
import hashlib
import json
import os
import posixpath
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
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
        return [item for task in self.selected_tasks for item in task.items if item.selected]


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
    candidate = (root / Path(*PurePosixPath(rel).parts)).resolve(strict=False)
    base = root.resolve(strict=False)
    try:
        candidate.relative_to(base)
    except ValueError as exc:
        raise ValueError(tr("modupgrade.path_outside_game", value1=candidate)) from exc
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
            conditions.append(ModUpdateCondition(kind=kind.casefold(), operand=operand))
        hashes: list[ModUpdateContentHash] = []
        for item in _descendants(node, "contenthash"):
            attrs_hash = {str(k).casefold(): str(v or "") for k, v in item.attrib.items()}
            relative = attrs_hash.get("relativefilename") or attrs_hash.get("relative_file_name") or _text(item)
            if not relative:
                continue
            def parse_int(value: str) -> int:
                try:
                    return int(str(value or "0"), 0)
                except ValueError:
                    try:
                        return int(str(value or "0"), 16)
                    except ValueError:
                        return 0
            hashes.append(
                ModUpdateContentHash(
                    relative_path=_normalize_relative_path(relative),
                    file_hash=parse_int(attrs_hash.get("filehash", "0")),
                    sb3u_hash=parse_int(attrs_hash.get("sb3uhash", "0")),
                )
            )
        supported = [_text(item).casefold() for item in _descendants(node, "gametype") if _text(item)]
        if not supported:
            supported = [_text(item).casefold() for item in _descendants(node, "supportedgame") if _text(item)]
        server_path = _text(next(iter(_children(node, "serverpath")), None), attrs.get("serverpath", ""))
        torrent = _text(next(iter(_children(node, "torrentfilename")), None), attrs.get("torrentfilename", ""))
        supported_source = urllib.parse.urlparse(source_url).scheme.casefold() in {"ftp", "http", "https", "file"}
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
    if versioning == "date" and item.modified_at and item.modified_at > stat.st_mtime:
        return False, "date", tr("modupgrade.reason_remote_newer")
    if versioning == "contents" and content and content.file_hash:
        if _file_crc32(path) == content.file_hash:
            return True, "CRC32", tr("modupgrade.reason_same_contents")
        return False, "CRC32", tr("modupgrade.reason_content_changed")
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
        target = _safe_target(target_root, relative)
        if not target.exists():
            item = ModUpdateItem(
                action="new", relative_path=relative, target_path=str(target), remote_url=remote.remote_url,
                remote_size=remote.size, remote_mtime=remote.modified_at, versioning=manifest.versioning,
                verify_method="size", reason=tr("modupgrade.reason_missing"), selected=True,
            )
        else:
            same, method, reason = _local_matches(remote, manifest, target)
            item = ModUpdateItem(
                action="same" if same else "update", relative_path=relative, target_path=str(target), remote_url=remote.remote_url,
                local_size=target.stat().st_size, remote_size=remote.size,
                local_mtime=target.stat().st_mtime, remote_mtime=remote.modified_at,
                versioning=manifest.versioning, verify_method=method, reason=reason,
                safe=True, selected=not same,
            )
            content = _content_hash_for(manifest, relative)
            if content:
                item.expected_crc32 = content.file_hash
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
                    local_size=path.stat().st_size, versioning=manifest.versioning,
                    reason=tr("modupgrade.reason_extra_file"), safe=False, selected=False,
                )
            )
    default_mode = manifest.install_by_default.casefold()
    default_selected = default_mode == "always" or (default_mode == "ifexists" and target_root.exists())
    for item in items:
        if item.is_download:
            item.selected = bool(item.selected and default_selected)
    selected = any(item.selected for item in items)
    return ModUpdateTask(manifest=manifest, items=items, selected=selected)


def _cache_init(cache_path: str | Path | None):
    raw = Path(cache_path).expanduser() if cache_path else default_cache_path()
    if raw.suffix.casefold() not in {".db", ".sqlite", ".sqlite3"}:
        raw = raw / "koi_zipmod_cache.sqlite3"
    conn = _connect(raw)
    conn.executescript(UPDATE_CACHE_SCHEMA)
    return conn


def _json_dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def save_update_sources(sources: Iterable[ModUpdateSource], cache_path: str | Path | None = None) -> None:
    conn = _cache_init(cache_path)
    try:
        now = time.time()
        for source in sources:
            conn.execute(
                """INSERT OR REPLACE INTO mod_update_sources(source_url, priority, last_status, last_error, fetched_at, payload)
                VALUES(?,?,?,?,?,?)""",
                (source.url, source.priority, source.status, source.error, source.fetched_at or now, _json_dump(asdict(source))),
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
        (source.url, name, hashlib.sha256(body).hexdigest(), time.time(), body.decode("utf-8-sig", errors="replace")),
    )


def _load_cached_manifest(conn, source: ModUpdateSource, name: str, max_age: float) -> bytes | None:
    row = conn.execute("SELECT fetched_at, body FROM mod_update_manifests WHERE source_url=? AND manifest_name=?", (source.url, name)).fetchone()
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
                (item.source_url, item.manifest_guid, item.relative_path, item.remote_url, int(item.size or 0), float(item.modified_at or 0), _json_dump(asdict(item)), time.time())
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
            (manifest.source_url, manifest.guid),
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
        result.append(
            ModUpdateRemoteFile(
                source_url=str(payload.get("source_url") or manifest.source_url),
                manifest_guid=str(payload.get("manifest_guid") or manifest.guid),
                relative_path=str(payload.get("relative_path") or row[1] or ""),
                remote_url=str(payload.get("remote_url") or row[0] or ""),
                size=int(payload.get("size") or row[2] or 0),
                modified_at=float(payload.get("modified_at") or row[3] or 0),
                crc32=int(payload.get("crc32") or 0),
                sb3u_hash=int(payload.get("sb3u_hash") or 0),
            )
        )
    return result


def _join_remote_url(base: str, relative: str) -> str:
    return urllib.parse.urljoin(str(base).rstrip("/") + "/", str(relative).lstrip("/"))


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
            output.append(ModUpdateRemoteFile(source_url=root_url, manifest_guid=guid, relative_path=relative.strip("/"), remote_url=entry.url, size=entry.size_bytes, modified_at=modified_at))
    return output


def _ftp_url_parts(url: str) -> tuple[str, int, str, str, str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.casefold() != "ftp" or not parsed.hostname:
        raise ValueError(tr("modupgrade.unsupported_source", value1=url))
    username = urllib.parse.unquote(parsed.username or "anonymous")
    password = urllib.parse.unquote(parsed.password or "anonymous@")
    return parsed.hostname, int(parsed.port or 21), parsed.path or "/", username, password


def _remote_files_from_ftp(url: str, guid: str, recursive: bool, timeout: float, cancel: Callable[[], bool]) -> list[ModUpdateRemoteFile]:
    host, port, root_path, username, password = _ftp_url_parts(url)
    ftp = ftplib.FTP()
    ftp.connect(host, port, timeout=timeout)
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
            output.append(ModUpdateRemoteFile(source_url=url, manifest_guid=guid, relative_path=relative, remote_url=urllib.parse.urljoin(url.rstrip("/") + "/", urllib.parse.quote(relative)), size=size, modified_at=modified))
    try:
        walk(root_path.rstrip("/") or "/")
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return output


def list_remote_files(manifest: ModUpdateManifest, timeout: float = 30.0, cancel: Callable[[], bool] | None = None) -> list[ModUpdateRemoteFile]:
    cancel = cancel or (lambda: False)
    if not manifest.server_path:
        return []
    root_url = _join_remote_url(manifest.source_url, manifest.server_path)
    scheme = urllib.parse.urlparse(root_url).scheme.casefold()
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


def discover_mod_updates(
    game: str,
    game_root: str | Path,
    *,
    source_urls: Iterable[str] | None = None,
    cache_path: str | Path | None = None,
    force_refresh: bool = False,
    timeout: float = 30.0,
    workers: int = 4,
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
    if not sources:
        try:
            sources = fetch_update_sources(timeout=timeout)
        except Exception as exc:
            plan.errors.append(str(exc))
            return plan
        save_update_sources(sources, cache_path)
    plan.sources = sources
    def read_source(source: ModUpdateSource) -> tuple[ModUpdateSource, list[ModUpdateManifest], dict[str, bytes]]:
        parsed: list[ModUpdateManifest] = []
        bodies: dict[str, bytes] = {}
        errors: list[str] = []
        scheme = urllib.parse.urlparse(source.url).scheme.casefold()
        if scheme not in {"ftp", "http", "https", "file"}:
            source.status = "unsupported"
            source.error = tr("modupgrade.unsupported_source", value1=source.url)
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
                    body = _http_read(_join_remote_url(source.url, name), timeout)
                bodies[name] = body
                parsed.extend(parse_update_manifest(body, source.url, discovery_priority=source.priority))
            except urllib.error.HTTPError as exc:
                if exc.code not in {404, 550}:
                    errors.append(str(exc))
            except (FileNotFoundError, ValueError, ET.ParseError, OSError) as exc:
                errors.append(str(exc))
        source.error = "\n".join(errors)
        source.status = "available" if parsed else ("cancelled" if cancel() else "error")
        source.fetched_at = time.time()
        return source, parsed, bodies

    manifests: list[ModUpdateManifest] = []
    source_results: list[tuple[ModUpdateSource, list[ModUpdateManifest], dict[str, bytes]]] = []
    with ThreadPoolExecutor(max_workers=max(1, min(8, int(workers or 4)))) as executor:
        futures = [executor.submit(read_source, source) for source in sources]
        for index, future in enumerate(as_completed(futures), 1):
            if cancel():
                plan.cancelled = True
                break
            result = future.result()
            source_results.append(result)
            manifests.extend(result[1])
            progress("manifest", index, len(futures), result[0].url)
    conn = _cache_init(cache_path)
    try:
        for source, parsed, bodies in source_results:
            for name, body in bodies.items():
                _cache_manifest(conn, source, name, body)
            conn.execute("INSERT OR REPLACE INTO mod_update_sources(source_url, priority, last_status, last_error, fetched_at, payload) VALUES(?,?,?,?,?,?)", (source.url, source.priority, source.status, source.error, source.fetched_at, _json_dump(asdict(source))))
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
                remote_files = None if force_refresh else _load_cached_remote_files(candidate, cache_path)
                if remote_files is None:
                    remote_files = list_remote_files(candidate, timeout=timeout, cancel=cancel)
                    _cache_remote_files(remote_files, cache_path)
                active_manifest = candidate
                break
            except Exception as exc:
                last_error = exc
                continue
        if active_manifest is None:
            detail = str(last_error or "").strip() or type(last_error).__name__
            return ModUpdateTask(manifest=manifest, status="error", error=detail)
        try:
            task = build_update_task(active_manifest, remote_files or [], root)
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
            detail = str(exc).strip() or type(exc).__name__
            return ModUpdateTask(manifest=active_manifest, status="error", error=detail)
    with ThreadPoolExecutor(max_workers=max(1, min(8, int(workers or 4)))) as executor:
        futures = [executor.submit(build_one, manifest) for manifest in applicable]
        for index, future in enumerate(as_completed(futures), 1):
            if cancel():
                plan.cancelled = True
                break
            task = future.result()
            if task.items or task.status == "error":
                plan.tasks.append(task)
            progress("compare", index, len(futures), task.manifest.name)
    plan.tasks.sort(key=lambda item: item.manifest.name.casefold())
    return plan


def _atomic_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _download_file(url: str, target: Path, timeout: float, progress: Callable[[int, int], None] | None = None) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "OnionProtocol ModUpdater/1.0"})
    with urllib.request.urlopen(request, timeout=max(1.0, float(timeout))) as response, target.open("wb") as output:
        total = int(response.headers.get("Content-Length") or 0)
        current = 0
        while True:
            block = response.read(1024 * 1024)
            if not block:
                break
            output.write(block)
            current += len(block)
            if progress:
                progress(current, total)


def _batch_path(game_root: Path, batch_id: str) -> Path:
    return game_root / "OnionProtocol_Backups" / "ModUpdates" / batch_id


def apply_mod_update(
    plan: ModUpdatePlan,
    *,
    selected_extra_paths: Iterable[str] = (),
    config: Mapping[str, object] | None = None,
    timeout: float = 60.0,
    cancel_callback: Callable[[], bool] | None = None,
    progress_callback: ProgressCallback | None = None,
) -> ModUpdateBatch:
    root = Path(plan.game_root).resolve(strict=False)
    batch_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + hashlib.sha1(os.urandom(8)).hexdigest()[:6]
    batch_root = _batch_path(root, batch_id)
    manifest_path = batch_root / "batch.json"
    batch = ModUpdateBatch(batch_id=batch_id, game=plan.game, game_root=str(root), manifest_guids=[task.manifest.guid for task in plan.selected_tasks], manifest_path=str(manifest_path))
    cancel = cancel_callback or (lambda: False)
    check = check_running_game_processes()
    if not check.checked:
        batch.status = "blocked"
        batch.errors.append(check.error or tr("modupgrade.game_check_failed"))
        return batch
    if check.running_processes:
        batch.status = "blocked"
        batch.errors.append(tr("modupgrade.game_running", value1=", ".join(check.running_processes)))
        return batch
    selected_extra = {str(item).casefold() for item in selected_extra_paths}
    stage_root = Path(tempfile.mkdtemp(prefix="onion_mod_update_", dir=str(root.parent)))
    changed = False
    changed_paths: list[Path] = []
    progress = progress_callback or (lambda *_args: True)
    try:
        downloads = [item for item in plan.selected_items if item.is_download]
        total = len(downloads) + sum(1 for task in plan.selected_tasks for item in task.items if item.action == "extra" and str(item.target_path).casefold() in selected_extra)
        current = 0
        for task in plan.selected_tasks:
            for item in task.items:
                if cancel():
                    batch.status = "cancelled"
                    break
                if item.action == "extra":
                    if str(item.target_path).casefold() not in selected_extra:
                        continue
                    batch_item = ModUpdateBatchItem(item.relative_path, item.target_path, action="extra")
                    batch.items.append(batch_item)
                    target = Path(item.target_path)
                    if not target.is_file():
                        batch_item.status = "missing"
                        continue
                    backup = batch_root / "extra" / Path(*PurePosixPath(item.relative_path).parts)
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        shutil.move(str(target), str(backup))
                        batch_item.backup_path = str(backup)
                        batch_item.status = "backed_up"
                        changed = True
                        current += 1
                        progress("apply", current, total, item.relative_path)
                    except Exception as exc:
                        batch_item.status = "failed"
                        batch_item.error = str(exc)
                        batch.errors.append(f"{item.relative_path}: {exc}")
                    continue
                if not item.is_download or not item.selected:
                    continue
                batch_item = ModUpdateBatchItem(item.relative_path, item.target_path, action=item.action)
                target = Path(item.target_path)
                try:
                    if target.exists():
                        stat = target.stat()
                        if item.local_size != stat.st_size or (item.local_mtime and abs(item.local_mtime - stat.st_mtime) > 0.001):
                            batch_item.status = "stale"
                            batch_item.error = tr("modupgrade.local_changed", value1=item.relative_path)
                            continue
                        batch_item.old_size = stat.st_size
                        batch_item.old_sha256 = _file_sha256(target)
                        backup = batch_root / "replaced" / Path(*PurePosixPath(item.relative_path).parts)
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(target, backup)
                        batch_item.backup_path = str(backup)
                    temp_target = stage_root / Path(*PurePosixPath(item.relative_path).parts)
                    temp_target.parent.mkdir(parents=True, exist_ok=True)
                    _download_file(item.remote_url, temp_target, timeout)
                    if item.remote_size and temp_target.stat().st_size != item.remote_size:
                        raise IOError(tr("modupgrade.download_size_mismatch", value1=item.relative_path))
                    if item.expected_crc32 and _file_crc32(temp_target) != item.expected_crc32:
                        raise IOError(tr("modupgrade.download_hash_mismatch", value1=item.relative_path))
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(temp_target, target)
                    batch_item.new_size = target.stat().st_size
                    batch_item.new_sha256 = _file_sha256(target)
                    batch_item.status = "applied"
                    changed = True
                    changed_paths.append(target)
                    current += 1
                    progress("apply", current, total, item.relative_path)
                except Exception as exc:
                    batch_item.status = "failed"
                    batch_item.error = str(exc)
                    batch.errors.append(f"{item.relative_path}: {exc}")
                batch.items.append(batch_item)
            if batch.status == "cancelled":
                break
        if batch.status != "cancelled":
            batch.status = "completed" if not batch.errors else "partial"
    except Exception as exc:
        batch.errors.append(str(exc))
        batch.status = "partial" if changed else "failed"
    finally:
        _atomic_json(manifest_path, asdict(batch))
        shutil.rmtree(stage_root, ignore_errors=True)
    if changed:
        cleanup = clear_sideloader_zipmod_cache(config or {})
        if cleanup.errors:
            batch.errors.extend(cleanup.errors)
        _atomic_json(manifest_path, asdict(batch))
        _refresh_updated_zipmod_index(changed_paths, plan, config or {})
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
            except ValueError:
                item.status = "restore_invalid_target"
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
                        if item.new_sha256 and _file_sha256(target) == item.new_sha256:
                            target.unlink()
                        else:
                            item.status = "restore_conflict"
                            batch.items.append(item)
                            continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(item.backup_path, target)
                    item.status = "restored"
                except Exception as exc:
                    item.status = "restore_failed"
                    item.error = str(exc)
        batch.items.append(item)
    batch.status = "restored" if all(item.status == "restored" for item in batch.items) else "partial"
    _atomic_json(path, asdict(batch))
    cleanup = clear_sideloader_zipmod_cache({
        "kk_mods": str(Path(batch.game_root) / "mods"),
        "kks_mods": str(Path(batch.game_root) / "mods"),
    })
    if cleanup.errors:
        batch.errors.extend(cleanup.errors)
        _atomic_json(path, asdict(batch))
    return batch


def _refresh_updated_zipmod_index(paths: Iterable[Path], plan: ModUpdatePlan, config: Mapping[str, object]) -> None:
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
    for (game, source_key, label), files in grouped.items():
        try:
            add_zipmods_to_global_index(files, source_key=source_key, source_label=label, game=game, root=Path(roots[game][0]))
        except Exception:
            # The update itself has already succeeded; a later full index rebuild can repair this.
            continue


def list_mod_update_batches(game_root: str | Path) -> list[dict[str, object]]:
    root = Path(game_root) / "OnionProtocol_Backups" / "ModUpdates"
    output: list[dict[str, object]] = []
    for path in sorted(root.glob("*/batch.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["manifest_path"] = str(path)
            output.append(data)
        except Exception:
            continue
    return output
