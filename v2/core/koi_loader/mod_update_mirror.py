"""Read the public OnionProtocol Modpack index mirror.

The mirror contains only the remote file tree.  Actual update downloads still
use the URLs published in each catalog entry, so this module never needs COS
credentials and does not change the existing update/backup workflow.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from .mod_update_index import INDEX_SCHEMA_VERSION
from .mod_updater import (
    _ACTIVE_HTTP_RESPONSES,
    _ACTIVE_NETWORK_LOCK,
    ModUpdateCondition,
    ModUpdateContentHash,
    ModUpdateManifest,
    ModUpdatePlan,
    ModUpdateRemoteFile,
    ModUpdateSource,
    _apply_manifest_expansions,
    build_update_task,
    manifest_applies,
    _torrent_remote_files,
    fetch_update_sources,
)
from .mod_update_sources import source_ref


DEFAULT_MOD_UPDATE_MIRROR_URL = (
    "https://onionprotocol-mod-index-1301414656.cos.ap-shanghai.myqcloud.com/"
    "mod-index/latest.json"
)
# BetterRepack's public crawler is a file index, not a KKManager manifest.
# It is therefore used only as an optional HTTPS download node for manifests
# obtained from the official KKManager source.
DEFAULT_BETTERREPACK_MIRROR_INDEX_URL = "https://mod.xrmpc.com/betterrepack_crawl.ndjson"
BETTERREPACK_CACHE_MAX_AGE = 30 * 60
MIRROR_CACHE_MAX_AGE = 30 * 60
MIRROR_POINTER_SCHEMA = 2
MIRROR_KIND = "onionprotocol_mod_update_index_pointer"
CATALOG_KIND = "kkmanager_mod_update_index"
ProgressCallback = Callable[[str, int, int, str], bool]


class ModUpdateMirrorError(RuntimeError):
    """The mirror response is unavailable or failed validation."""


@dataclass(frozen=True)
class BetterRepackMirrorFile:
    """A file advertised by the BetterRepack crawler."""

    path: str
    url: str
    size: int = 0
    modified_at: float = 0.0


def _mirror_name(value: object) -> str:
    """Compare directory/file names while ignoring harmless punctuation."""
    import re
    return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())


def _parse_mirror_size(value: object) -> int:
    text = str(value or "").strip().upper().replace(" ", "")
    if not text or text in {"-", "DIR"}:
        return 0
    try:
        if text.isdigit():
            return int(text)
        units = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}
        for suffix, multiplier in units.items():
            if text.endswith(suffix):
                return int(float(text[:-1]) * multiplier)
    except (TypeError, ValueError, OverflowError):
        pass
    return 0


def _betterrepack_cache_path(cache_path: str | Path | None) -> Path:
    root = _cache_root(cache_path)
    return root / "betterrepack_crawl_index.json"


def _read_betterrepack_index(
    index_url: str = DEFAULT_BETTERREPACK_MIRROR_INDEX_URL,
    *,
    cache_path: str | Path | None = None,
    force_refresh: bool = False,
    timeout: float = 30.0,
    cancel: Callable[[], bool] | None = None,
) -> list[BetterRepackMirrorFile]:
    """Read the public NDJSON index and flatten it to safe file records.

    The crawler is intentionally treated as untrusted metadata: only HTTP(S)
    URLs and relative paths under the advertised download root are accepted.
    """
    cancel = cancel or (lambda: False)
    cache = _betterrepack_cache_path(cache_path)
    raw: bytes | None = None
    if not force_refresh:
        try:
            if cache.is_file() and time.time() - cache.stat().st_mtime <= BETTERREPACK_CACHE_MAX_AGE:
                raw = cache.read_bytes()
        except OSError:
            raw = None
    if raw is None:
        raw = _read_url(index_url, timeout, cancel, max_bytes=128 * 1024 * 1024)
        try:
            _atomic_write(cache, raw)
        except OSError:
            pass
    output: list[BetterRepackMirrorFile] = []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if cancel():
            break
        try:
            record = json.loads(line)
        except (TypeError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        directory = str(record.get("directory_url") or "").strip()
        entries = record.get("entries")
        if not directory or not isinstance(entries, list):
            continue
        base = urllib.parse.urlsplit(directory)
        if base.scheme.casefold() not in {"http", "https"} or not base.netloc:
            continue
        for entry in entries:
            if not isinstance(entry, dict) or str(entry.get("type") or "").casefold() == "folder":
                continue
            href = str(entry.get("href") or "").strip()
            parsed = urllib.parse.urlsplit(href)
            if parsed.scheme.casefold() not in {"http", "https"} or parsed.netloc != base.netloc:
                continue
            if not parsed.path.startswith(base.path.rstrip("/") + "/"):
                continue
            rel = urllib.parse.unquote(parsed.path[len(base.path.rstrip("/")) + 1:]).strip("/")
            if not rel or any(part in {"", ".", ".."} for part in rel.split("/")):
                continue
            size = _parse_mirror_size(entry.get("size"))
            output.append(BetterRepackMirrorFile(
                path=urllib.parse.unquote(parsed.path).strip("/"),
                url=urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, "")),
                size=size,
            ))
    if not output:
        raise ModUpdateMirrorError("BetterRepack mirror index contains no files")
    return output


def _betterrepack_manifest_files(
    manifest: ModUpdateManifest,
    mirror_files: list[BetterRepackMirrorFile],
    *,
    source_url: str,
) -> dict[str, BetterRepackMirrorFile]:
    pack_names = {
        _mirror_name(Path(str(manifest.server_path or "")).name),
        _mirror_name(str(manifest.name or "")),
        _mirror_name(Path(str(manifest.client_path or "")).name),
    }
    pack_names.discard("")
    if not pack_names:
        return {}
    candidates: dict[str, BetterRepackMirrorFile] = {}
    for item in mirror_files:
        parts = [p for p in str(item.path).split("/") if p]
        if len(parts) < 2:
            continue
        if not any(_mirror_name(part) in pack_names for part in parts[:-1]):
            continue
        marker = next(i for i, part in enumerate(parts[:-1]) if _mirror_name(part) in pack_names)
        rel = "/".join(parts[marker + 1:])
        candidates[_mirror_name(rel)] = item
    return candidates


def betterrepack_files_for_manifest(
    manifest: ModUpdateManifest,
    mirror_files: list[BetterRepackMirrorFile],
    *,
    source_url: str = DEFAULT_BETTERREPACK_MIRROR_INDEX_URL,
) -> list[ModUpdateRemoteFile]:
    """Build a remote file list when the official FTP tree is unavailable."""
    output: list[ModUpdateRemoteFile] = []
    candidates = _betterrepack_manifest_files(manifest, mirror_files, source_url=source_url)
    for key, mirror in candidates.items():
        parts = [part for part in str(mirror.path).split("/") if part]
        pack_names = {
            _mirror_name(Path(str(manifest.server_path or "")).name),
            _mirror_name(str(manifest.name or "")),
            _mirror_name(Path(str(manifest.client_path or "")).name),
        }
        marker = next((i for i, part in enumerate(parts[:-1]) if _mirror_name(part) in pack_names), -1)
        relative = "/".join(parts[marker + 1:]) if marker >= 0 else ""
        if not relative:
            continue
        output.append(ModUpdateRemoteFile(
            source_url=source_url,
            manifest_guid=manifest.guid,
            relative_path=relative,
            remote_url=mirror.url,
            size=mirror.size,
            modified_at=mirror.modified_at,
        ))
    return output


def match_betterrepack_files(
    manifest: ModUpdateManifest,
    official_files: list[ModUpdateRemoteFile],
    mirror_files: list[BetterRepackMirrorFile],
    *,
    source_url: str = DEFAULT_BETTERREPACK_MIRROR_INDEX_URL,
) -> list[ModUpdateRemoteFile]:
    """Match a KKManager manifest's relative files to the public mirror."""
    candidates = _betterrepack_manifest_files(manifest, mirror_files, source_url=source_url)
    output: list[ModUpdateRemoteFile] = []
    for official in official_files:
        mirror = candidates.get(_mirror_name(official.relative_path))
        if mirror is None:
            continue
        output.append(ModUpdateRemoteFile(
            source_url=source_url,
            manifest_guid=manifest.guid,
            relative_path=official.relative_path,
            remote_url=mirror.url,
            size=mirror.size or official.size,
            modified_at=mirror.modified_at or official.modified_at,
        ))
    return output


@dataclass(frozen=True)
class MirrorCatalog:
    game: str
    pointer: Mapping[str, object]
    payload: Mapping[str, object]


def _cache_root(cache_path: str | Path | None) -> Path:
    if cache_path:
        path = Path(cache_path).expanduser()
        if path.suffix.casefold() in {".db", ".sqlite", ".sqlite3"}:
            return path.parent
        return path
    from .zipmod_cache import default_cache_path

    return default_cache_path().parent


def _cache_paths(cache_path: str | Path | None, game: str) -> tuple[Path, Path]:
    root = _cache_root(cache_path)
    suffix = str(game or "").casefold()
    return (
        root / f"mod_update_mirror_{suffix}_latest.json",
        root / f"mod_update_mirror_{suffix}_catalog.json.gz",
    )


def _read_url(
    url: str,
    timeout: float,
    cancel: Callable[[], bool],
    *,
    max_bytes: int = 64 * 1024 * 1024,
) -> bytes:
    request = urllib.request.Request(
        str(url),
        headers={"User-Agent": "OnionProtocol ModUpdater/1.0"},
    )
    try:
        response = urllib.request.urlopen(request, timeout=min(5.0, max(1.0, float(timeout))))
        with _ACTIVE_NETWORK_LOCK:
            _ACTIVE_HTTP_RESPONSES.add(response)
        try:
            chunks: list[bytes] = []
            total = 0
            while True:
                if cancel():
                    raise ModUpdateMirrorError("mirror request cancelled")
                block = response.read(1024 * 1024)
                if not block:
                    break
                total += len(block)
                if total > max_bytes:
                    raise ModUpdateMirrorError("mirror response is too large")
                chunks.append(block)
            return b"".join(chunks)
        finally:
            with _ACTIVE_NETWORK_LOCK:
                _ACTIVE_HTTP_RESPONSES.discard(response)
            response.close()
    except ModUpdateMirrorError:
        raise
    except (OSError, urllib.error.URLError, urllib.error.HTTPError) as exc:
        raise ModUpdateMirrorError(str(exc).strip() or type(exc).__name__) from exc


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_bytes(payload)
        os.replace(temp, path)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _as_int(value: object) -> int:
    try:
        return int(str(value or "0"), 0) & 0xFFFFFFFF
    except (TypeError, ValueError):
        try:
            return int(str(value or "0"), 16) & 0xFFFFFFFF
        except (TypeError, ValueError):
            return 0


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().casefold() in {"1", "true", "yes", "on"}


def _artifact_url(pointer_url: str, key: object) -> str:
    value = str(key or "").strip()
    parsed = urllib.parse.urlsplit(pointer_url)
    if not value or not parsed.scheme or not parsed.netloc:
        raise ModUpdateMirrorError("mirror artifact path is invalid")
    if urllib.parse.urlsplit(value).scheme or value.startswith("/") or ".." in Path(value).parts:
        raise ModUpdateMirrorError("mirror artifact path is invalid")
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, "/" + value.lstrip("/"), "", "")
    )


def _validate_pointer(raw: bytes) -> dict[str, object]:
    try:
        pointer = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModUpdateMirrorError("mirror pointer is not valid JSON") from exc
    if not isinstance(pointer, dict):
        raise ModUpdateMirrorError("mirror pointer must be an object")
    if _as_int(pointer.get("schema")) not in {1, MIRROR_POINTER_SCHEMA}:
        raise ModUpdateMirrorError("mirror pointer schema is unsupported")
    if pointer.get("kind") != MIRROR_KIND:
        raise ModUpdateMirrorError("mirror pointer kind is invalid")
    artifacts = pointer.get("artifacts")
    if not isinstance(artifacts, dict):
        raise ModUpdateMirrorError("mirror pointer has no artifacts")
    for key in ("kk_json_gz", "kks_json_gz"):
        item = artifacts.get(key)
        if not isinstance(item, dict) or not item.get("key") or not item.get("sha256"):
            raise ModUpdateMirrorError(f"mirror artifact {key} is incomplete")
    torrents = pointer.get("torrents") or []
    if not isinstance(torrents, list):
        raise ModUpdateMirrorError("mirror torrent list is invalid")
    for item in torrents:
        if not isinstance(item, dict) or not item.get("key") or not item.get("sha256"):
            raise ModUpdateMirrorError("mirror torrent artifact is incomplete")
    return pointer


def _validate_catalog(raw: bytes, game: str, pointer: Mapping[str, object], digest: str) -> dict[str, object]:
    artifact = (pointer.get("artifacts") or {}).get(f"{game}_json_gz", {})
    expected_hash = str(artifact.get("sha256") or "").casefold()
    if expected_hash and digest.casefold() != expected_hash:
        raise ModUpdateMirrorError(f"{game} mirror catalog checksum mismatch")
    expected_bytes = _as_int(artifact.get("bytes"))
    if expected_bytes and len(raw) != expected_bytes:
        raise ModUpdateMirrorError(f"{game} mirror catalog size mismatch")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            payload = json.loads(stream.read(64 * 1024 * 1024).decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModUpdateMirrorError("mirror catalog cannot be decompressed") from exc
    if not isinstance(payload, dict):
        raise ModUpdateMirrorError("mirror catalog must be an object")
    if _as_int(payload.get("schema")) not in {1, INDEX_SCHEMA_VERSION} or payload.get("kind") != CATALOG_KIND:
        raise ModUpdateMirrorError("mirror catalog schema is unsupported")
    if str(payload.get("game") or "").casefold() != game:
        raise ModUpdateMirrorError("mirror catalog game does not match the selected target")
    if payload.get("complete") is not True or payload.get("cancelled") is True:
        raise ModUpdateMirrorError("mirror catalog is incomplete")
    packs = payload.get("packs")
    if not isinstance(packs, list):
        raise ModUpdateMirrorError("mirror catalog has no pack list")
    for pack in packs:
        if not isinstance(pack, dict) or pack.get("status") != "complete" or pack.get("error"):
            raise ModUpdateMirrorError("mirror catalog contains an incomplete pack")
    return payload


def _load_cached_catalog(
    pointer_path: Path,
    catalog_path: Path,
    game: str,
) -> MirrorCatalog:
    pointer = _validate_pointer(pointer_path.read_bytes())
    compressed = catalog_path.read_bytes()
    payload = _validate_catalog(compressed, game, pointer, hashlib.sha256(compressed).hexdigest())
    return MirrorCatalog(game, pointer, payload)


def _fetch_catalog(
    game: str,
    *,
    index_url: str,
    cache_path: str | Path | None,
    force_refresh: bool,
    timeout: float,
    cancel: Callable[[], bool],
    progress: ProgressCallback,
) -> MirrorCatalog:
    pointer_path, catalog_path = _cache_paths(cache_path, game)
    cached: MirrorCatalog | None = None
    try:
        if pointer_path.is_file() and catalog_path.is_file():
            cached = _load_cached_catalog(pointer_path, catalog_path, game)
            fresh = time.time() - max(pointer_path.stat().st_mtime, catalog_path.stat().st_mtime) <= MIRROR_CACHE_MAX_AGE
            if not force_refresh and fresh:
                progress("mirror-cache", 1, 1, f"{game} cached index")
                return cached
    except (OSError, ModUpdateMirrorError):
        cached = None
    if cancel():
        raise ModUpdateMirrorError("mirror request cancelled")
    try:
        pointer_raw = _read_url(index_url, timeout, cancel, max_bytes=1024 * 1024)
        pointer = _validate_pointer(pointer_raw)
        progress("mirror-pointer", 1, 2, index_url)
        artifact = (pointer.get("artifacts") or {}).get(f"{game}_json_gz")
        compressed = _read_url(_artifact_url(index_url, artifact.get("key")), timeout, cancel)
        digest = hashlib.sha256(compressed).hexdigest()
        payload = _validate_catalog(compressed, game, pointer, digest)
        _atomic_write(pointer_path, pointer_raw)
        _atomic_write(catalog_path, compressed)
        progress("mirror-catalog", 2, 2, f"{game} catalog")
        return MirrorCatalog(game, pointer, payload)
    except ModUpdateMirrorError:
        if cached is not None and not cancel():
            progress("mirror-cache", 1, 1, f"{game} cached index")
            return cached
        raise


def _manifest_from_pack(pack: Mapping[str, object]) -> ModUpdateManifest:
    conditions = [
        ModUpdateCondition(str(item.get("kind") or ""), str(item.get("operand") or ""))
        for item in (pack.get("conditions") or [])
        if isinstance(item, dict)
    ]
    hashes = [
        ModUpdateContentHash(
            relative_path=str(item.get("relative_path") or ""),
            file_hash=_as_int(item.get("file_hash")),
            sb3u_hash=_as_int(item.get("sb3u_hash")),
        )
        for item in (pack.get("content_hashes") or [])
        if isinstance(item, dict) and item.get("relative_path")
    ]
    manifest_version = int(pack.get("manifest_version") or 5)
    if manifest_version > 5 or manifest_version < 1:
        raise ModUpdateMirrorError("mirror pack manifest schema is unsupported")
    return ModUpdateManifest(
        source_url=str(pack.get("source_url") or ""),
        guid=str(pack.get("guid") or "").casefold(),
        name=str(pack.get("name") or pack.get("guid") or ""),
        client_path=str(pack.get("client_path") or ""),
        server_path=str(pack.get("server_path") or ""),
        recursive=_as_bool(pack.get("recursive")),
        remove_extra_client_files=_as_bool(pack.get("remove_extra_client_files")),
        versioning=str(pack.get("versioning") or "size").casefold(),
        content_hashes=hashes,
        supported_games=[str(item).casefold() for item in (pack.get("supported_games") or [])],
        conditions=conditions,
        install_by_default=str(pack.get("install_by_default") or "never").casefold(),
        source_supported=True,
        source_label="mirror",
        manifest_version=manifest_version,
        expands_guid=str(pack.get("expands_guid") or "").casefold(),
        torrent_file_name=str(pack.get("torrent_file_name") or ""),
        torrent_server_path=str(pack.get("torrent_server_path") or ""),
        torrent_artifact=dict(pack.get("torrent_artifact") or {}) if isinstance(pack.get("torrent_artifact"), dict) else {},
    )


def discover_mod_updates_from_mirror(
    game: str,
    game_root: str | Path,
    *,
    index_url: str = DEFAULT_MOD_UPDATE_MIRROR_URL,
    cache_path: str | Path | None = None,
    force_refresh: bool = False,
    timeout: float = 30.0,
    progress_callback: ProgressCallback | None = None,
    cancel_callback: Callable[[], bool] | None = None,
    p2p_enabled: bool = False,
    config: Mapping[str, object] | None = None,
) -> ModUpdatePlan:
    """Build the normal update plan from a verified public mirror catalog."""
    game_key = str(game or "").casefold()
    if game_key not in {"kk", "kks"}:
        raise ModUpdateMirrorError("unsupported mirror game")
    cancel = cancel_callback or (lambda: False)
    progress = progress_callback or (lambda *_args: True)
    catalog = _fetch_catalog(
        game_key,
        index_url=index_url,
        cache_path=cache_path,
        force_refresh=force_refresh,
        timeout=timeout,
        cancel=cancel,
        progress=progress,
    )
    plan = ModUpdatePlan(game=game_key, game_root=str(Path(game_root).expanduser().resolve(strict=False)), source_mode="mirror")
    mirror_source = ModUpdateSource(
        url=index_url,
        priority=10000,
        status="available",
        fetched_at=time.time(),
    )
    plan.sources = [mirror_source]
    packs = catalog.payload.get("packs") or []
    settings = config.get("mod_upgrade") if isinstance(config, Mapping) and isinstance(config.get("mod_upgrade"), dict) else {}
    configured_sources = [
        str(item.get("url") if isinstance(item, dict) else item).strip()
        for item in (settings.get("sources") or settings.get("custom_sources") or [])
        if str(item.get("url") if isinstance(item, dict) else item).strip()
    ]
    source_map = {source_ref(value): value for value in configured_sources}

    def restore_remote(value: str, reference: str) -> str:
        parsed = urllib.parse.urlsplit(value)
        query = urllib.parse.parse_qs(parsed.query)
        embedded_ref = str((query.get("source_ref") or [reference])[0])
        authenticated = source_map.get(embedded_ref) or source_map.get(reference)
        if parsed.scheme.casefold() == "csb-object" and authenticated:
            query.pop("source_ref", None)
            query["source"] = [authenticated]
            return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(query, doseq=True), ""))
        if authenticated and parsed.scheme.casefold() in {"ftp", "http", "https"}:
            auth = urllib.parse.urlsplit(authenticated)
            if auth.username:
                user = urllib.parse.quote(urllib.parse.unquote(auth.username), safe="")
                password = urllib.parse.quote(urllib.parse.unquote(auth.password or ""), safe="")
                host = auth.hostname or parsed.hostname or ""
                if auth.port:
                    host += f":{auth.port}"
                netloc = f"{user}:{password}@{host}"
                return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, ""))
        return value
    total = len(packs)
    for index, raw_pack in enumerate(packs, 1):
        if cancel():
            plan.cancelled = True
            break
        if not isinstance(raw_pack, dict):
            raise ModUpdateMirrorError("mirror catalog contains an invalid pack")
        manifest = _manifest_from_pack(raw_pack)
        pack_source_ref = str(raw_pack.get("source_ref") or source_ref(manifest.source_url))
        if pack_source_ref in source_map:
            manifest.source_url = source_map[pack_source_ref]
        if not source_map.get(pack_source_ref) and urllib.parse.urlsplit(manifest.source_url).scheme.casefold() in {"csb", "ftp"}:
            try:
                discovered_sources = fetch_update_sources(timeout=timeout)
                source_map.update({source_ref(item.url): item.url for item in discovered_sources})
                if source_map.get(pack_source_ref):
                    manifest.source_url = source_map[pack_source_ref]
            except Exception:
                pass
        if urllib.parse.urlsplit(manifest.source_url).scheme.casefold() == "csb":
            parsed_csb = urllib.parse.urlsplit(manifest.source_url)
            if not parsed_csb.username or parsed_csb.password is None:
                raise ModUpdateMirrorError(
                    f"credentials unavailable for mirror source {pack_source_ref}; use official discovery"
                )
        if not manifest_applies(manifest, game_key, plan.game_root):
            continue
        remote_files: list[ModUpdateRemoteFile] = []
        direct_fallback_files: list[ModUpdateRemoteFile] = []
        torrent_descriptor = b""
        artifact = manifest.torrent_artifact
        if p2p_enabled and artifact.get("key"):
            try:
                torrent_descriptor = _read_url(_artifact_url(index_url, artifact.get("key")), timeout, cancel)
                expected_hash = str(artifact.get("sha256") or "").casefold()
                if expected_hash and hashlib.sha256(torrent_descriptor).hexdigest().casefold() != expected_hash:
                    raise ModUpdateMirrorError(f"mirror torrent checksum mismatch: {manifest.name}")
                remote_files = _torrent_remote_files(torrent_descriptor, manifest)
            except Exception:
                torrent_descriptor = b""
                remote_files = []
        if not remote_files:
            raw_files = raw_pack.get("files")
            if not isinstance(raw_files, list):
                raise ModUpdateMirrorError(f"mirror pack {manifest.name} has no file list")
            for item in raw_files:
                if not isinstance(item, dict) or not item.get("relative_path") or not item.get("remote_url"):
                    raise ModUpdateMirrorError(f"mirror pack {manifest.name} contains an invalid file")
                remote_files.append(ModUpdateRemoteFile(
                    source_url=manifest.source_url,
                    manifest_guid=manifest.guid,
                    relative_path=str(item.get("relative_path") or ""),
                    remote_url=restore_remote(str(item.get("remote_url") or ""), pack_source_ref),
                    size=max(0, _as_int(item.get("size"))),
                    modified_at=float(item.get("modified_at") or 0),
                    crc32=_as_int(item.get("crc32")),
                    sb3u_hash=_as_int(item.get("sb3u_hash")),
                    sha256=str(item.get("sha256") or "").casefold(),
                ))
            direct_fallback_files = list(remote_files)
        task = build_update_task(manifest, remote_files, plan.game_root)
        task.torrent_descriptor = torrent_descriptor
        if torrent_descriptor and not direct_fallback_files:
            raw_files = raw_pack.get("files")
            if isinstance(raw_files, list):
                direct_fallback_files = [
                    ModUpdateRemoteFile(
                        source_url=manifest.source_url,
                        manifest_guid=manifest.guid,
                        relative_path=str(item.get("relative_path") or ""),
                        remote_url=restore_remote(str(item.get("remote_url") or ""), pack_source_ref),
                        size=max(0, _as_int(item.get("size"))),
                        modified_at=float(item.get("modified_at") or 0),
                        crc32=_as_int(item.get("crc32")),
                        sb3u_hash=_as_int(item.get("sb3u_hash")),
                        sha256=str(item.get("sha256") or "").casefold(),
                    )
                    for item in raw_files if isinstance(item, dict) and item.get("relative_path") and item.get("remote_url")
                ]
        task.fallback_files = direct_fallback_files
        if task.items:
            plan.tasks.append(task)
        if progress("compare", index, total, manifest.name) is False:
            plan.cancelled = True
            break
    plan.tasks.sort(key=lambda item: item.manifest.name.casefold())
    plan.errors.extend(_apply_manifest_expansions(plan.tasks))
    plan.tasks = [task for task in plan.tasks if task.items or task.status == "error"]
    return plan


__all__ = [
    "DEFAULT_MOD_UPDATE_MIRROR_URL",
    "MIRROR_CACHE_MAX_AGE",
    "ModUpdateMirrorError",
    "MirrorCatalog",
    "BetterRepackMirrorFile",
    "betterrepack_files_for_manifest",
    "match_betterrepack_files",
    "discover_mod_updates_from_mirror",
]
