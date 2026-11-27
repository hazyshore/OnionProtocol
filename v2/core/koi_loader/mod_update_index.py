"""Build complete remote file indexes for KKManager Modpack sources.

This module is intentionally independent from local update comparison.  It
enumerates the remote trees once and writes metadata that a client can fetch
over HTTP instead of opening one FTP directory at a time.
"""

from __future__ import annotations

import gzip
import json
import os
import time
import urllib.error
import urllib.parse
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .mod_updater import (
    UPDATE_MANIFEST_NAMES,
    ModUpdateManifest,
    ModUpdateRemoteFile,
    ModUpdateSource,
    _http_read,
    _archive_read_member,
    _file_url_path,
    _s3_parts,
    _s3_signed_request,
    _join_remote_url,
    fetch_update_sources,
    list_remote_files,
    parse_update_manifest,
)
from .mod_update_sources import redact_source_url


INDEX_SCHEMA_VERSION = 2
ProgressCallback = Callable[[str, int, int, str], bool]


@dataclass
class RemoteIndexFile:
    relative_path: str
    size: int = 0
    modified_at: float = 0.0
    remote_url: str = ""
    crc32: int = 0
    sb3u_hash: int = 0
    sha256: str = ""


@dataclass
class RemoteIndexPack:
    identity: str
    guid: str
    name: str
    client_path: str
    server_path: str
    source_url: str
    recursive: bool = False
    versioning: str = "size"
    remove_extra_client_files: bool = False
    install_by_default: str = "never"
    supported_games: list[str] = field(default_factory=list)
    conditions: list[dict[str, str]] = field(default_factory=list)
    content_hashes: list[dict[str, object]] = field(default_factory=list)
    alternative_sources: list[str] = field(default_factory=list)
    source_ref: str = ""
    manifest_version: int = 5
    expands_guid: str = ""
    torrent_file_name: str = ""
    torrent_server_path: str = ""
    torrent_artifact: dict[str, object] = field(default_factory=dict)
    files: list[RemoteIndexFile] = field(default_factory=list)
    status: str = "pending"
    error: str = ""

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def total_size(self) -> int:
        return sum(max(0, int(item.size or 0)) for item in self.files)


@dataclass
class RemoteModUpdateIndex:
    game: str
    generated_at: float = field(default_factory=time.time)
    sources: list[ModUpdateSource] = field(default_factory=list)
    packs: list[RemoteIndexPack] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    complete: bool = False
    filter_text: str = ""

    @property
    def file_count(self) -> int:
        return sum(pack.file_count for pack in self.packs)

    @property
    def total_size(self) -> int:
        return sum(pack.total_size for pack in self.packs)

    def to_dict(self) -> dict[str, object]:
        packs = []
        for pack in self.packs:
            payload = asdict(pack)
            payload["file_count"] = pack.file_count
            payload["total_size"] = pack.total_size
            packs.append(payload)
        return {
            "schema": INDEX_SCHEMA_VERSION,
            "kind": "kkmanager_mod_update_index",
            "game": self.game,
            "generated_at": self.generated_at,
            "generated_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.generated_at)),
            "complete": bool(self.complete),
            "cancelled": bool(self.cancelled),
            "filter": self.filter_text,
            "counts": {
                "packs": len(self.packs),
                "files": self.file_count,
                "bytes": self.total_size,
            },
            "sources": [
                {**asdict(source), "url": _public_url(source.url)}
                for source in self.sources
            ],
            "packs": packs,
            "errors": list(self.errors),
        }


def _public_url(value: str) -> str:
    """Remove FTP credentials before an index is published publicly."""
    value = redact_source_url(str(value or ""))
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme.casefold() == "csb-object":
        query = urllib.parse.parse_qs(parsed.query)
        source = str((query.get("source") or query.get("source_ref") or [""])[0])
        key = str((query.get("key") or [""])[0])
        return f"csb-object:///?source_ref={urllib.parse.quote(_source_ref(source), safe='')}&key={urllib.parse.quote(key, safe='')}"
    if not parsed.hostname:
        return str(value or "")
    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if parsed.port is not None:
        host = f"{host}:{parsed.port}"
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, parsed.query, parsed.fragment))


def _error_text(error: BaseException) -> str:
    return str(error).strip() or type(error).__name__


def _supports_game(manifest: ModUpdateManifest, game: str) -> bool:
    supported = {item.casefold() for item in manifest.supported_games}
    if not supported or "unknown" in supported:
        return True
    aliases = {
        "kk": {"kk", "koikatsu", "koikatsusteam", "emotioncreators"},
        "kks": {"kks", "koikatsusunshine"},
    }
    return bool(supported & aliases.get(str(game or "").casefold(), {str(game or "").casefold()}))


def _manifest_content_hashes(manifest: ModUpdateManifest) -> list[dict[str, object]]:
    return [
        {
            "relative_path": item.relative_path,
            "file_hash": int(item.file_hash or 0),
            "sb3u_hash": int(item.sb3u_hash or 0),
        }
        for item in manifest.content_hashes
    ]


def _pack_from_manifest(manifest: ModUpdateManifest) -> RemoteIndexPack:
    identity = "|".join(
        (
            manifest.guid.casefold(),
            manifest.client_path.casefold().replace("\\", "/"),
            manifest.server_path.casefold().replace("\\", "/"),
        )
    )
    return RemoteIndexPack(
        identity=identity,
        guid=manifest.guid,
        name=manifest.name,
        client_path=manifest.client_path,
        server_path=manifest.server_path,
        source_url=_public_url(manifest.source_url),
        recursive=manifest.recursive,
        versioning=manifest.versioning,
        remove_extra_client_files=manifest.remove_extra_client_files,
        install_by_default=manifest.install_by_default,
        supported_games=list(manifest.supported_games),
        conditions=[asdict(item) for item in manifest.conditions],
        content_hashes=_manifest_content_hashes(manifest),
        alternative_sources=[_public_url(item.source_url) for item in manifest.alternative_sources],
        source_ref=_source_ref(manifest.source_url),
        manifest_version=int(manifest.manifest_version or 5),
        expands_guid=manifest.expands_guid,
        torrent_file_name=manifest.torrent_file_name,
        torrent_server_path=manifest.torrent_server_path,
        torrent_artifact=dict(manifest.torrent_artifact or {}),
    )


def _source_ref(value: str) -> str:
    parsed = urllib.parse.urlsplit(str(value or ""))
    host = (parsed.hostname or "").casefold()
    port = f":{parsed.port}" if parsed.port else ""
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit((parsed.scheme.casefold(), host + port, path, "", ""))


def _files_from_remote(manifest: ModUpdateManifest, files: Iterable[ModUpdateRemoteFile]) -> list[RemoteIndexFile]:
    hashes = {item.relative_path.casefold().replace("\\", "/"): item for item in manifest.content_hashes}
    result = []
    for item in files:
        relative_path = str(item.relative_path or "").replace("\\", "/").strip("/")
        content_hash = hashes.get(relative_path.casefold())
        result.append(
            RemoteIndexFile(
                relative_path=relative_path,
                size=max(0, int(item.size or 0)),
                modified_at=float(item.modified_at or 0),
                remote_url=_public_url(item.remote_url),
                crc32=int(content_hash.file_hash or item.crc32 or 0) if content_hash else int(item.crc32 or 0),
                sb3u_hash=int(content_hash.sb3u_hash or item.sb3u_hash or 0) if content_hash else int(item.sb3u_hash or 0),
                sha256=str(getattr(item, "sha256", "") or "").casefold(),
            )
        )
    return sorted(result, key=lambda item: item.relative_path.casefold())


def _fetch_manifests(
    sources: list[ModUpdateSource],
    *,
    timeout: float,
    cancel: Callable[[], bool],
    progress: ProgressCallback,
) -> list[ModUpdateManifest]:
    manifests: list[ModUpdateManifest] = []
    total = len(sources) * len(UPDATE_MANIFEST_NAMES)
    completed = 0
    for source in sources:
        parsed_source: list[ModUpdateManifest] = []
        errors: list[str] = []
        for manifest_name in UPDATE_MANIFEST_NAMES:
            if cancel():
                return manifests
            try:
                scheme = urllib.parse.urlparse(source.url).scheme.casefold()
                if scheme == "file" and _file_url_path(source.url).is_file():
                    body = _archive_read_member(_file_url_path(source.url), manifest_name)
                elif scheme == "csb":
                    _host, _access, _secret, _bucket, prefix = _s3_parts(source.url)
                    key = "/".join(part for part in (prefix.strip("/"), manifest_name) if part)
                    body = _s3_signed_request(source.url, query={}, object_key=key, timeout=timeout)
                else:
                    body = _http_read(_join_remote_url(source.url, manifest_name), timeout)
                parsed = parse_update_manifest(body, source.url, discovery_priority=source.priority)
                parsed_source.extend(parsed)
                manifests.extend(parsed)
            except urllib.error.HTTPError as exc:
                if exc.code not in {404, 550}:
                    errors.append(f"{manifest_name}: {_error_text(exc)}")
            except urllib.error.URLError as exc:
                if "550" not in _error_text(exc):
                    errors.append(f"{manifest_name}: {_error_text(exc)}")
            except Exception as exc:
                errors.append(f"{manifest_name}: {_error_text(exc)}")
            completed += 1
            if progress("manifest", completed, total, f"{source.url}/{manifest_name}") is False:
                return manifests
        source.status = "available" if parsed_source else ("error" if errors else "unknown")
        source.error = "\n".join(errors)
        source.fetched_at = time.time()
    return manifests


def _select_manifest_entries(manifests: Iterable[ModUpdateManifest]) -> list[ModUpdateManifest]:
    """Select one source per remote tree, keeping same-GUID trees separate."""
    selected: dict[tuple[str, str, str], ModUpdateManifest] = {}
    alternatives: dict[tuple[str, str, str], list[ModUpdateManifest]] = {}
    for manifest in manifests:
        key = (
            manifest.guid.casefold(),
            manifest.client_path.casefold().replace("\\", "/"),
            manifest.server_path.casefold().replace("\\", "/"),
        )
        current = selected.get(key)
        current_key = (current.modified_at, current.discovery_priority) if current else (-1, -1)
        manifest_key = (manifest.modified_at, manifest.discovery_priority)
        if current is None or manifest_key > current_key:
            if current is not None:
                alternatives.setdefault(key, []).append(current)
            selected[key] = manifest
        else:
            alternatives.setdefault(key, []).append(manifest)
    result = list(selected.values())
    for manifest in result:
        key = (
            manifest.guid.casefold(),
            manifest.client_path.casefold().replace("\\", "/"),
            manifest.server_path.casefold().replace("\\", "/"),
        )
        manifest.alternative_sources = alternatives.get(key, [])
    return result


def build_remote_mod_update_index(
    game: str,
    *,
    source_urls: Iterable[str] | None = None,
    pack_guid: str = "",
    server_path: str = "",
    pack_filter: str = "",
    timeout: float = 30.0,
    progress_callback: ProgressCallback | None = None,
    cancel_callback: Callable[[], bool] | None = None,
) -> RemoteModUpdateIndex:
    """Enumerate applicable remote Modpacks and return a publishable index."""
    cancel = cancel_callback or (lambda: False)
    progress = progress_callback or (lambda *_args: True)
    urls = [str(url).strip() for url in (source_urls or ()) if str(url).strip()]
    if urls:
        sources = [ModUpdateSource(url, priority=-index) for index, url in enumerate(urls)]
    else:
        try:
            sources = fetch_update_sources(timeout=timeout)
        except Exception as exc:
            return RemoteModUpdateIndex(game=str(game or "").casefold(), errors=[_error_text(exc)])
    result = RemoteModUpdateIndex(game=str(game or "").casefold(), sources=sources, filter_text=str(pack_guid or pack_filter or ""))
    manifests = _fetch_manifests(sources, timeout=timeout, cancel=cancel, progress=progress)
    if cancel():
        result.cancelled = True
        return result
    selected = [item for item in _select_manifest_entries(manifests) if _supports_game(item, result.game)]
    guid_key = str(pack_guid or "").casefold().strip()
    server_key = str(server_path or "").replace("\\", "/").strip("/").casefold()
    filter_key = str(pack_filter or "").casefold().strip()
    if guid_key:
        selected = [item for item in selected if item.guid.casefold() == guid_key]
    if server_key:
        selected = [item for item in selected if item.server_path.casefold().replace("\\", "/").strip("/") == server_key]
    elif filter_key:
        selected = [item for item in selected if filter_key in item.guid.casefold() or filter_key in item.name.casefold()]
    total = len(selected)
    for index, manifest in enumerate(selected, 1):
        pack = _pack_from_manifest(manifest)
        active_manifest: ModUpdateManifest | None = None
        last_error: BaseException | None = None
        for candidate in [manifest, *manifest.alternative_sources]:
            if cancel():
                result.cancelled = True
                break
            try:
                files = list_remote_files(candidate, timeout=timeout, cancel=cancel)
                pack = _pack_from_manifest(candidate)
                pack.alternative_sources = [
                    _public_url(item.source_url)
                    for item in [manifest, *manifest.alternative_sources]
                    if item is not candidate
                ]
                pack.files = _files_from_remote(candidate, files)
                pack.status = "complete"
                active_manifest = candidate
                break
            except Exception as exc:
                last_error = exc
        if active_manifest is None:
            pack.status = "error"
            pack.error = _error_text(last_error) if last_error else "unknown error"
            result.errors.append(f"{manifest.name}: {pack.error}")
        result.packs.append(pack)
        if progress("pack", index, total, manifest.name) is False:
            result.cancelled = True
            break
    result.complete = bool(
        not result.cancelled
        and result.packs
        and not result.errors
        and all(pack.status == "complete" for pack in result.packs)
    )
    return result


def write_remote_mod_update_index(
    index: RemoteModUpdateIndex,
    path: str | Path,
    *,
    allow_partial: bool = False,
    indent: int | None = None,
) -> Path:
    """Write JSON or gzip JSON atomically; refuse incomplete indexes by default."""
    if not index.complete and not allow_partial:
        raise ValueError("refusing to publish an incomplete Modpack index")
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(index.to_dict(), ensure_ascii=False, separators=(",", ":") if indent is None else None, indent=indent).encode("utf-8")
    temp = target.with_name(f".{target.name}.tmp")
    if target.suffix.casefold() == ".gz":
        with gzip.open(temp, "wb", compresslevel=9) as stream:
            stream.write(payload)
    else:
        temp.write_bytes(payload)
    os.replace(temp, target)
    return target


__all__ = [
    "INDEX_SCHEMA_VERSION",
    "RemoteIndexFile",
    "RemoteIndexPack",
    "RemoteModUpdateIndex",
    "build_remote_mod_update_index",
    "write_remote_mod_update_index",
]
