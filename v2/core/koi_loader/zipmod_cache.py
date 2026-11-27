from __future__ import annotations


from app.i18n import tr
import json
import os
import shutil
import sqlite3
import threading
import time
import ctypes
import ctypes.wintypes
import unicodedata
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, Mapping, Optional, Sequence

from .dependency_reader import extract_requirements_from_card, extract_requirements_from_bytes, filter_zipmod_requirements
from .models import ModRequirement, ZipmodInfo, ZipmodScanResult
from .png_reader import file_sha256, read_png_payload
from .zipmod_reader import ZIPMOD_METADATA_VERSION, iter_zipmod_files, read_zipmod_manifest
from .zipmod_compatibility import (
    ZipmodCompatibilityReport,
    analyze_zipmod_compatibility,
    compatibility_report_from_dict,
)

ZIPMOD_CACHE_DIR_ENV = "ONION_KOI_ZIPMOD_CACHE_DIR"
_ZIPMOD_THUMBNAIL_CACHE_LOCK = threading.RLock()

CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS zipmod_cache (
    root TEXT NOT NULL,
    path TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    mtime REAL NOT NULL,
    size INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    payload TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(root, path)
);
CREATE INDEX IF NOT EXISTS idx_zipmod_cache_root ON zipmod_cache(root);

CREATE TABLE IF NOT EXISTS zipmod_global_sources (
    source_key TEXT PRIMARY KEY,
    source_label TEXT NOT NULL,
    game TEXT NOT NULL,
    source_root TEXT NOT NULL,
    source_root_key TEXT NOT NULL,
    total_valid INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    bad_file_count INTEGER NOT NULL DEFAULT 0,
    warnings TEXT NOT NULL DEFAULT '[]',
    duplicates TEXT NOT NULL DEFAULT '[]',
    bad_files TEXT NOT NULL DEFAULT '[]',
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_sources_root ON zipmod_global_sources(source_root_key);

CREATE TABLE IF NOT EXISTS zipmod_global_index (
    source_key TEXT NOT NULL,
    guid TEXT NOT NULL,
    primary_guid TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    game TEXT NOT NULL DEFAULT '',
    schema_ver TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    relative_path TEXT NOT NULL DEFAULT '',
    file_name TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 0,
    source_root TEXT NOT NULL DEFAULT '',
    migration_guids TEXT NOT NULL DEFAULT '[]',
    manifest_path TEXT NOT NULL DEFAULT '',
    assetbundle_count INTEGER NOT NULL DEFAULT 0,
    texture_file_count INTEGER NOT NULL DEFAULT 0,
    thumbnail_count INTEGER NOT NULL DEFAULT 0,
    text_file_count INTEGER NOT NULL DEFAULT 0,
    list_file_count INTEGER NOT NULL DEFAULT 0,
    bundle_candidate_count INTEGER NOT NULL DEFAULT 0,
    total_entries INTEGER NOT NULL DEFAULT 0,
    total_uncompressed_size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(source_key, guid)
);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_guid ON zipmod_global_index(guid);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_primary_guid ON zipmod_global_index(primary_guid);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_source_guid ON zipmod_global_index(source_key, guid);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_source_primary_guid ON zipmod_global_index(source_key, primary_guid);

CREATE TABLE IF NOT EXISTS zipmod_global_compatibility (
    source_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS zipmod_duplicate_deep_analysis (
    path_key TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    analyzer_version INTEGER NOT NULL,
    payload TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zipmod_duplicate_deep_analysis_updated
ON zipmod_duplicate_deep_analysis(updated_at);

CREATE TABLE IF NOT EXISTS zipmod_thumbnail_cache (
    path_key TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    extractor_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    thumbnail_path TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zipmod_thumbnail_cache_updated
ON zipmod_thumbnail_cache(updated_at);
"""


@dataclass(frozen=True)
class ZipmodLookupHit:
    info: ZipmodInfo
    requested_guid: str
    matched_guid: str
    primary_guid: str
    match_method: str

    @property
    def used_fallback(self) -> bool:
        method = (self.match_method or "").lower()
        return bool(self.matched_guid and (self.matched_guid != self.requested_guid or method not in {"", "exact"}))


@dataclass
class ZipmodGlobalSourceResult:
    source_key: str
    source_label: str
    game: str
    root: str
    scan: ZipmodScanResult | None = None
    skipped_reason: str = ""

    @property
    def ok(self) -> bool:
        return self.scan is not None and not self.skipped_reason


@dataclass
class ZipmodGlobalIndexBuildResult:
    sources: list[ZipmodGlobalSourceResult] = field(default_factory=list)
    cache_path: str = ""
    updated_at: float = 0.0
    unique_guid_count: int = 0
    warnings: list[str] = field(default_factory=list)
    compatibility: ZipmodCompatibilityReport | None = None

    @property
    def combined_index(self) -> Dict[str, ZipmodInfo]:
        """Return a best-effort merged index, preserving source order as priority."""
        merged: Dict[str, ZipmodInfo] = {}
        for source in self.sources:
            if not source.scan:
                continue
            for guid, info in source.scan.index.items():
                merged.setdefault(guid, info)
        return merged

    @property
    def total_sources(self) -> int:
        return len(self.sources)

    @property
    def scanned_sources(self) -> int:
        return sum(1 for source in self.sources if source.scan is not None)

    @property
    def total_valid_entries(self) -> int:
        return sum(len(source.scan.index) for source in self.sources if source.scan)

    @property
    def unique_guids(self) -> int:
        if self.unique_guid_count:
            return int(self.unique_guid_count)
        seen: set[str] = set()
        for source in self.sources:
            if source.scan:
                seen.update(source.scan.index.keys())
        return len(seen)

    @property
    def duplicate_count(self) -> int:
        return sum(len(source.scan.duplicates) for source in self.sources if source.scan)

    @property
    def bad_file_count(self) -> int:
        return sum(len(source.scan.bad_files) for source in self.sources if source.scan)


@dataclass
class ZipmodAuthorOrganizeResult:
    scanned: int = 0
    moved: int = 0
    recycled_duplicates: int = 0
    skipped_existing: int = 0
    skipped_excluded: int = 0
    skipped_protected: int = 0
    skipped_mixed: int = 0
    skipped_unknown: int = 0
    skipped_unhandled: int = 0
    skipped_missing: int = 0
    skipped_outside_root: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    destination_roots: list[str] = field(default_factory=list)
    sideloader_cache_deleted: list[str] = field(default_factory=list)
    sideloader_cache_missing: list[str] = field(default_factory=list)
    sideloader_cache_errors: list[str] = field(default_factory=list)
    sideloader_cache_skipped_reason: str = ""
    skipped_hard_protected: int = 0
    skipped_user_protected: int = 0
    skipped_sideloader_protected: int = 0
    skipped_compatibility_protected: int = 0

    @property
    def skipped_total(self) -> int:
        return (
            int(self.skipped_existing)
            + int(self.skipped_excluded)
            + int(self.skipped_protected)
            + int(self.skipped_mixed)
            + int(self.skipped_unknown)
            + int(self.skipped_unhandled)
            + int(self.skipped_missing)
            + int(self.skipped_outside_root)
        )


@dataclass
class ZipmodUnusedMoveSourceResult:
    source_key: str = ""
    source_label: str = ""
    game: str = ""
    mods_root: str = ""
    card_roots: list[str] = field(default_factory=list)
    scanned_cards: int = 0
    used_guid_count: int = 0
    indexed_mods: int = 0
    moved: int = 0
    skipped_used: int = 0
    skipped_missing: int = 0
    skipped_outside_root: int = 0
    skipped_no_cards: int = 0
    index_conflicts: int = 0
    moved_paths: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def skipped_total(self) -> int:
        return (
            int(self.skipped_used)
            + int(self.skipped_missing)
            + int(self.skipped_outside_root)
            + int(self.skipped_no_cards)
        )


@dataclass
class ZipmodUnusedMoveResult:
    repository_path: str = ""
    sources: list[ZipmodUnusedMoveSourceResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def scanned_cards(self) -> int:
        return sum(int(source.scanned_cards) for source in self.sources)

    @property
    def used_guid_count(self) -> int:
        return sum(int(source.used_guid_count) for source in self.sources)

    @property
    def indexed_mods(self) -> int:
        return sum(int(source.indexed_mods) for source in self.sources)

    @property
    def moved(self) -> int:
        return sum(int(source.moved) for source in self.sources)

    @property
    def skipped_used(self) -> int:
        return sum(int(source.skipped_used) for source in self.sources)

    @property
    def skipped_missing(self) -> int:
        return sum(int(source.skipped_missing) for source in self.sources)

    @property
    def skipped_outside_root(self) -> int:
        return sum(int(source.skipped_outside_root) for source in self.sources)

    @property
    def skipped_no_cards(self) -> int:
        return sum(int(source.skipped_no_cards) for source in self.sources)

    @property
    def index_conflicts(self) -> int:
        return sum(int(source.index_conflicts) for source in self.sources)

    @property
    def skipped_total(self) -> int:
        return (
            int(self.skipped_used)
            + int(self.skipped_missing)
            + int(self.skipped_outside_root)
            + int(self.skipped_no_cards)
        )


@dataclass
class ZipmodCacheClearResult:
    manifest_cache_count: int = 0
    global_index_count: int = 0
    global_source_count: int = 0
    compatibility_count: int = 0
    duplicate_deep_analysis_count: int = 0
    thumbnail_cache_count: int = 0

    @property
    def total_count(self) -> int:
        return (
            int(self.manifest_cache_count)
            + int(self.global_index_count)
            + int(self.global_source_count)
            + int(self.compatibility_count)
            + int(self.duplicate_deep_analysis_count)
            + int(self.thumbnail_cache_count)
        )


@dataclass
class ZipmodAuthorOrganizePlanItem:
    source_key: str
    source_label: str
    source_root: str
    path: str
    relative_path: str
    file_name: str
    author: str
    category: str
    action: str
    reason: str
    destination_root: str = ""
    destination_path: str = ""
    sha256: str = ""
    indexed: bool = True
    row: dict[str, object] = field(default_factory=dict, repr=False)


@dataclass
class ZipmodAuthorOrganizePreview:
    items: list[ZipmodAuthorOrganizePlanItem] = field(default_factory=list)
    protected_paths: list[dict[str, str]] = field(default_factory=list)
    protect_sideloader_modpack: bool = True
    protect_compatibility_directories: bool = True
    cancelled: bool = False

    def action_count(self, action: str) -> int:
        expected = str(action or "")
        return sum(1 for item in self.items if item.action == expected)

    @property
    def scanned(self) -> int:
        return len(self.items)


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.wintypes.HWND),
        ("wFunc", ctypes.wintypes.UINT),
        ("pFrom", ctypes.wintypes.LPCWSTR),
        ("pTo", ctypes.wintypes.LPCWSTR),
        ("fFlags", ctypes.wintypes.USHORT),
        ("fAnyOperationsAborted", ctypes.wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.wintypes.LPCWSTR),
    ]


def _fallback_cache_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        return Path(base) / "OnionProtocol" / "cache"
    return Path.home() / ".cache" / "OnionProtocol"


def configure_zipmod_cache_dir(path: str | Path | None) -> Path:
    text = str(path or "").strip()
    if text:
        os.environ[ZIPMOD_CACHE_DIR_ENV] = text
    else:
        os.environ.pop(ZIPMOD_CACHE_DIR_ENV, None)
    return default_cache_path()


def default_cache_path() -> Path:
    configured = os.environ.get(ZIPMOD_CACHE_DIR_ENV, "").strip()
    if configured:
        root = Path(configured).expanduser()
    else:
        root = _fallback_cache_root()
    root.mkdir(parents=True, exist_ok=True)
    return root / "koi_zipmod_cache.sqlite3"


def zipmod_thumbnail_cache_dir(cache_path: str | Path | None = None) -> Path:
    database = Path(cache_path) if cache_path else default_cache_path()
    name = (
        "zipmod_thumbnails"
        if database.name == "koi_zipmod_cache.sqlite3"
        else f"{database.stem}_thumbnails"
    )
    return database.parent / name


def _connect(cache_path: str | Path | None = None):
    path = Path(cache_path) if cache_path else default_cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5)
    conn.execute("PRAGMA busy_timeout=5000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    conn.executescript(CACHE_SCHEMA)
    return conn


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except Exception:
        return False


def _path_key(path: str | Path) -> str:
    return str(Path(path).resolve(strict=False)).lower()


def _suspicious_path_unicode_chars(text: str) -> list[str]:
    chars: list[str] = []
    seen: set[str] = set()
    for ch in str(text or ""):
        category = unicodedata.category(ch)
        if category not in {"Cc", "Cf", "Cs"}:
            continue
        code = f"U+{ord(ch):04X}"
        if code in seen:
            continue
        seen.add(code)
        name = unicodedata.name(ch, "UNKNOWN")
        chars.append(f"{code} {name}")
    return chars


def _visible_suspicious_path(text: str) -> str:
    parts: list[str] = []
    for ch in str(text or ""):
        if unicodedata.category(ch) in {"Cc", "Cf", "Cs"}:
            parts.append(f"<U+{ord(ch):04X}>")
        else:
            parts.append(ch)
    return "".join(parts)


def _zipmod_suspicious_path_warning(rel: str) -> str:
    chars = _suspicious_path_unicode_chars(rel)
    if not chars:
        return ""
    shown = ", ".join(chars[:6])
    if len(chars) > 6:
        shown += tr("report.zipmod_suspicious_path_warning.text_eec344e632", value1=len(chars))
    return tr("report.zipmod_suspicious_path_warning.text_32ff57993d", value1=_visible_suspicious_path(rel), value2=shown)


def _json_list(value) -> str:
    return json.dumps(list(value or []), ensure_ascii=False)


def guid_lookup_candidate_details(raw_guid: str) -> list[tuple[str, str]]:
    """Return ordered ``(candidate, method)`` values for dependency GUID lookup.

    The exact value always wins.  Only when that misses do callers fall back to
    known status markers and finally one-character trimming, which avoids turning
    the fallback into a false positive machine.
    """
    text = str(raw_guid or "").strip().lower()
    if not text:
        return []

    candidates: list[tuple[str, str]] = []

    def add(value: str, method: str) -> None:
        value = str(value or "").strip().lower()
        if not value:
            return
        if any(old == value for old, _ in candidates):
            return
        candidates.append((value, method))

    add(text, "exact")

    stripped_known = text.lstrip("!&").strip()
    if stripped_known != text:
        add(stripped_known, "strip_known_marker")

    if len(stripped_known) > 1 and stripped_known != text:
        add(stripped_known[1:], "trim_first_after_marker")
    if len(text) > 1:
        add(text[1:], "trim_first")

    return candidates


def guid_lookup_candidates(raw_guid: str) -> list[str]:
    """Return lookup candidates for card dependency GUIDs."""
    return [candidate for candidate, _method in guid_lookup_candidate_details(raw_guid)]


def _method_with_migration(method: str, info: ZipmodInfo, matched_guid: str) -> str:
    primary = str(getattr(info, "guid", "") or "").strip().lower()
    matched = str(matched_guid or "").strip().lower()
    if primary and matched and matched != primary:
        if method and method != "exact":
            return f"{method}+migration_info"
        return "migration_info"
    return method or "exact"


def lookup_zipmod_hit(index: Dict[str, ZipmodInfo] | None, raw_guid: str) -> ZipmodLookupHit | None:
    """Lookup a zipmod by GUID candidates and return match metadata."""
    if not index:
        return None
    requested = str(raw_guid or "").strip().lower()
    for candidate, method in guid_lookup_candidate_details(raw_guid):
        info = index.get(candidate)
        if info is not None:
            primary = str(getattr(info, "guid", "") or candidate).strip().lower()
            return ZipmodLookupHit(
                info=info,
                requested_guid=requested,
                matched_guid=candidate,
                primary_guid=primary,
                match_method=_method_with_migration(method, info, candidate),
            )
    return None


def lookup_zipmod_info(index: Dict[str, ZipmodInfo] | None, raw_guid: str) -> tuple[ZipmodInfo | None, str]:
    """Lookup a zipmod by GUID candidates, returning ``(info, matched_guid)``."""
    hit = lookup_zipmod_hit(index, raw_guid)
    if hit is None:
        return None, ""
    return hit.info, hit.matched_guid


def _zipmod_info_from_manifest(path: Path, root: Path, rel: str, manifest: dict, *, with_hash: bool = False) -> ZipmodInfo:
    guid = str(manifest.get("guid", "")).strip().lower()
    enabled = path.suffix.lower() in {".zipmod", ".zip"}
    return ZipmodInfo(
        guid=guid,
        name=str(manifest.get("name") or path.stem),
        version=str(manifest.get("version") or ""),
        author=str(manifest.get("author") or ""),
        description=str(manifest.get("description") or ""),
        game=str(manifest.get("game") or ""),
        schema_ver=str(manifest.get("schema_ver") or ""),
        path=str(path),
        relative_path=rel,
        file_name=path.name,
        file_size=path.stat().st_size if path.exists() else 0,
        enabled=enabled,
        source_root=str(root),
        migration_guids=list(manifest.get("migration_guids") or []),
        migration_pairs=list(manifest.get("migration_pairs") or []),
        material_editor_shaders=list(manifest.get("material_editor_shaders") or []),
        material_editor_shader_runtime_names=list(
            manifest.get("material_editor_shader_runtime_names") or []
        ),
        content_flags=list(manifest.get("content_flags") or []),
        content_evidence=list(manifest.get("content_evidence") or []),
        content_profile_version=int(manifest.get("content_profile_version") or 0),
        studio_csv_issues=list(manifest.get("studio_csv_issues") or []),
        manifest_path=str(manifest.get("manifest_path") or ""),
        assetbundle_count=int(manifest.get("assetbundle_count") or 0),
        texture_file_count=int(manifest.get("texture_file_count") or 0),
        thumbnail_count=int(manifest.get("thumbnail_count") or 0),
        text_file_count=int(manifest.get("text_file_count") or 0),
        list_file_count=int(manifest.get("list_file_count") or 0),
        bundle_candidate_count=int(manifest.get("bundle_candidate_count") or 0),
        total_entries=int(manifest.get("total_entries") or 0),
        total_uncompressed_size=int(manifest.get("total_uncompressed_size") or 0),
        sha256=file_sha256(path) if with_hash else "",
    )


def _cache_get(conn, root: str, path: str, mtime: float, size: int) -> Optional[tuple[bool, str]]:
    row = conn.execute(
        "SELECT ok, payload FROM zipmod_cache WHERE root=? AND path=? AND mtime=? AND size=?",
        (root, path, mtime, size),
    ).fetchone()
    if not row:
        return None
    return bool(row[0]), str(row[1])


def _cache_put(conn, root: str, path: str, rel: str, mtime: float, size: int, ok: bool, payload: str) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO zipmod_cache(root, path, relative_path, mtime, size, ok, payload, updated_at)
        VALUES(?,?,?,?,?,?,?,?)
        """,
        (root, path, rel, mtime, size, 1 if ok else 0, payload, time.time()),
    )


def _rebuild_index(result: ZipmodScanResult, info: ZipmodInfo) -> None:
    guid = (info.guid or "").strip().lower()
    if not guid:
        result.bad_files.append(info.relative_path or info.file_name)
        return
    if guid in result.index:
        result.duplicates.append(info)
        return
    result.index[guid] = info
    for migrated in info.migration_guids:
        migrated = (migrated or "").strip().lower()
        if migrated and migrated not in result.index:
            result.index[migrated] = info


def scan_zipmods_result_cached(
    root: str | Path,
    *,
    with_hash: bool = False,
    cache_path: str | Path | None = None,
    force_refresh: bool = False,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> ZipmodScanResult:
    root = Path(root)
    result = ZipmodScanResult(root=str(root))
    if not root.is_dir():
        result.bad_files.append(tr("report.scan_zipmods_result_cached.text_38218ad819", value1=root))
        return result

    root_key = _path_key(root)
    parsed = reused = bad_reused = refreshed = 0
    zipmod_paths = [Path(path) for path in iter_zipmod_files(root)]
    total_paths = len(zipmod_paths)
    if progress_callback and total_paths <= 0:
        progress_callback(0, 1, tr("report.scan_zipmods_result_cached.text_b43eb02c8c"))
    conn = _connect(cache_path)
    try:
        valid_paths: set[str] = set()
        scanned = 0
        cancelled = False
        for path in zipmod_paths:
            rel = str(path.relative_to(root)) if _is_relative_to(path, root) else path.name
            suspicious_path_warning = _zipmod_suspicious_path_warning(rel)
            if suspicious_path_warning:
                result.bad_files.append(suspicious_path_warning)
            scanned += 1
            if progress_callback and progress_callback(scanned, total_paths, str(path)) is False:
                cancelled = True
                result.warnings.append(tr("report.scan_zipmods_result_cached.text_997926238e"))
                break
            path_key = _path_key(path)
            valid_paths.add(path_key)
            try:
                stat = path.stat()
                mtime = float(stat.st_mtime)
                size = int(stat.st_size)
            except Exception as exc:
                result.bad_files.append(tr("report.scan_zipmods_result_cached.text_0b5abf48f5", value1=rel, value2=exc))
                continue

            cached = None if force_refresh else _cache_get(conn, root_key, path_key, mtime, size)
            if cached is not None:
                ok, payload = cached
                if ok:
                    try:
                        data = json.loads(payload)
                        info = ZipmodInfo(**data)
                        # Keep live path/root in case folder moved only by case or symlink.
                        info.path = str(path)
                        info.source_root = str(root)
                        info.relative_path = rel
                        if int(getattr(info, "content_profile_version", 0) or 0) >= ZIPMOD_METADATA_VERSION:
                            _rebuild_index(result, info)
                            reused += 1
                            continue
                    except Exception:
                        pass
                else:
                    manifest = read_zipmod_manifest(path)
                    if manifest and not manifest.get("guid"):
                        result.bad_files.append(tr("report.add_zipmods_to_global_index.text_5511d39349", value1=rel))
                        _cache_put(conn, root_key, path_key, rel, mtime, size, False, json.dumps({"reason": tr("report.scan_zipmods_result_cached.text_21d52e2307")}, ensure_ascii=False))
                    else:
                        result.bad_files.append(tr("report.add_zipmods_to_global_index.text_aadbdc7432", value1=rel))
                        _cache_put(conn, root_key, path_key, rel, mtime, size, False, json.dumps({"reason": tr("report.scan_zipmods_result_cached.text_a3956cb8b0")}, ensure_ascii=False))
                    bad_reused += 1
                    continue

            manifest = read_zipmod_manifest(path)
            refreshed += 1
            if not manifest:
                result.bad_files.append(tr("report.add_zipmods_to_global_index.text_aadbdc7432", value1=rel))
                _cache_put(conn, root_key, path_key, rel, mtime, size, False, json.dumps({"reason": tr("report.scan_zipmods_result_cached.text_a3956cb8b0")}, ensure_ascii=False))
                continue
            if not manifest.get("guid"):
                result.bad_files.append(tr("report.add_zipmods_to_global_index.text_5511d39349", value1=rel))
                _cache_put(conn, root_key, path_key, rel, mtime, size, False, json.dumps({"reason": tr("report.scan_zipmods_result_cached.text_21d52e2307")}, ensure_ascii=False))
                continue
            info = _zipmod_info_from_manifest(path, root, rel, manifest, with_hash=with_hash)
            _rebuild_index(result, info)
            _cache_put(conn, root_key, path_key, rel, mtime, size, True, json.dumps(info.to_dict(), ensure_ascii=False))
            parsed += 1

        # Best-effort pruning of files no longer present under this root.
        if not cancelled:
            try:
                rows = conn.execute("SELECT path FROM zipmod_cache WHERE root=?", (root_key,)).fetchall()
                stale = [(root_key, row[0]) for row in rows if row[0] not in valid_paths]
                conn.executemany("DELETE FROM zipmod_cache WHERE root=? AND path=?", stale)
            except Exception:
                pass
        conn.commit()
    finally:
        conn.close()

    result.warnings.append(tr("report.scan_zipmods_result_cached.text_00aa96784a", value1=reused, value2=refreshed, value3=bad_reused))
    return result


def _scan_result_to_global_rows(source_key: str, result: ZipmodScanResult, updated_at: float) -> list[tuple]:
    rows: list[tuple] = []
    for guid, info in sorted(result.index.items()):
        guid_key = (guid or "").strip().lower()
        if not guid_key:
            continue
        primary_guid = (info.guid or guid_key).strip().lower()
        payload = json.dumps(info.to_dict(), ensure_ascii=False)
        rows.append(
            (
                source_key,
                guid_key,
                primary_guid,
                info.name or "",
                info.version or "",
                info.author or "",
                info.description or "",
                info.game or "",
                info.schema_ver or "",
                info.path or "",
                info.relative_path or "",
                info.file_name or "",
                int(info.file_size or 0),
                1 if info.enabled else 0,
                info.source_root or "",
                _json_list(info.migration_guids),
                info.manifest_path or "",
                int(info.assetbundle_count or 0),
                int(info.texture_file_count or 0),
                int(info.thumbnail_count or 0),
                int(info.text_file_count or 0),
                int(info.list_file_count or 0),
                int(info.bundle_candidate_count or 0),
                int(info.total_entries or 0),
                int(info.total_uncompressed_size or 0),
                info.sha256 or "",
                payload,
                updated_at,
            )
        )
    return rows


def _replace_global_source(
    conn,
    *,
    source_key: str,
    source_label: str,
    game: str,
    root: str | Path,
    result: ZipmodScanResult,
    updated_at: float,
) -> None:
    root_text = str(root)
    root_key = _path_key(root)
    duplicates = [item.to_dict() for item in result.duplicates]
    conn.execute("DELETE FROM zipmod_global_index WHERE source_key=?", (source_key,))
    conn.execute("DELETE FROM zipmod_global_sources WHERE source_key=?", (source_key,))
    conn.execute(
        """
        INSERT INTO zipmod_global_sources(
            source_key, source_label, game, source_root, source_root_key,
            total_valid, duplicate_count, bad_file_count, warnings, duplicates, bad_files, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            source_key,
            source_label,
            game,
            root_text,
            root_key,
            len(result.index),
            len(result.duplicates),
            len(result.bad_files),
            json.dumps(result.warnings or [], ensure_ascii=False),
            json.dumps(duplicates, ensure_ascii=False),
            json.dumps(result.bad_files or [], ensure_ascii=False),
            updated_at,
        ),
    )
    rows = _scan_result_to_global_rows(source_key, result, updated_at)
    conn.executemany(
        """
        INSERT OR REPLACE INTO zipmod_global_index(
            source_key, guid, primary_guid, name, version, author, description, game, schema_ver,
            path, relative_path, file_name, file_size, enabled, source_root, migration_guids,
            manifest_path, assetbundle_count, texture_file_count, thumbnail_count, text_file_count,
            list_file_count, bundle_candidate_count, total_entries, total_uncompressed_size, sha256,
            payload, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        rows,
    )


def _replace_global_compatibility(
    conn: sqlite3.Connection,
    report: ZipmodCompatibilityReport,
    updated_at: float,
) -> None:
    conn.execute("DELETE FROM zipmod_global_compatibility")
    rows = [
        (
            item.source_key,
            json.dumps(item.to_dict(), ensure_ascii=False),
            float(updated_at),
        )
        for item in report.sources
        if item.source_key
    ]
    if rows:
        conn.executemany(
            """
            INSERT OR REPLACE INTO zipmod_global_compatibility(source_key, payload, updated_at)
            VALUES(?,?,?)
            """,
            rows,
        )


def build_global_zipmod_index(
    sources: Iterable[dict[str, object]],
    *,
    cache_path: str | Path | None = None,
    force_refresh: bool = False,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> ZipmodGlobalIndexBuildResult:
    """Scan multiple KK/KKS/repository roots and persist a shared GUID index.

    The per-file manifest cache is still used to avoid re-reading unchanged zipmods,
    while ``zipmod_global_index`` stores query-ready rows for other modules.
    """
    sources = list(sources or [])
    cache_file = Path(cache_path) if cache_path else default_cache_path()
    result = ZipmodGlobalIndexBuildResult(cache_path=str(cache_file), updated_at=time.time())
    source_file_counts: dict[tuple[str, str], int] = {}
    total_file_count = 0
    if progress_callback:
        progress_callback(0, 1, tr("report.build_global_zipmod_index.text_1f8a3c26f3"))
        for raw in sources:
            source_key = str(raw.get("source_key") or raw.get("key") or "").strip()
            root_raw = str(raw.get("root") or "").strip()
            if not source_key or not root_raw:
                continue
            root = Path(root_raw)
            if not root.is_dir():
                continue
            try:
                count = sum(1 for _ in iter_zipmod_files(root))
            except Exception:
                count = 0
            source_file_counts[(source_key, str(root))] = count
            total_file_count += count
    processed_before = 0
    for raw in sources:
        source_key = str(raw.get("source_key") or raw.get("key") or "").strip()
        source_label = str(raw.get("source_label") or raw.get("label") or source_key or tr("report.build_global_zipmod_index.text_9a25ff4a6d")).strip()
        game = str(raw.get("game") or "").strip().lower()
        root_raw = str(raw.get("root") or "").strip()
        if not source_key:
            result.warnings.append(tr("report.build_global_zipmod_index.text_c844ac3eb4", value1=source_label))
            result.sources.append(ZipmodGlobalSourceResult(source_key="", source_label=source_label, game=game, root=root_raw, skipped_reason=tr("report.build_global_zipmod_index.text_9e32acfa30")))
            continue
        if not root_raw:
            reason = tr("report.build_global_zipmod_index.text_30f3a468aa")
            result.sources.append(ZipmodGlobalSourceResult(source_key=source_key, source_label=source_label, game=game, root=root_raw, skipped_reason=reason))
            conn = _connect(cache_file)
            try:
                conn.execute("DELETE FROM zipmod_global_index WHERE source_key=?", (source_key,))
                conn.execute("DELETE FROM zipmod_global_sources WHERE source_key=?", (source_key,))
                conn.commit()
            finally:
                conn.close()
            continue
        root = Path(root_raw)
        if not root.is_dir():
            reason = tr("report.scan_zipmods_result_cached.text_38218ad819", value1=root)
            result.warnings.append(f"{source_label}：{reason}")
            result.sources.append(ZipmodGlobalSourceResult(source_key=source_key, source_label=source_label, game=game, root=str(root), skipped_reason=reason))
            conn = _connect(cache_file)
            try:
                conn.execute("DELETE FROM zipmod_global_index WHERE source_key=?", (source_key,))
                conn.execute("DELETE FROM zipmod_global_sources WHERE source_key=?", (source_key,))
                conn.commit()
            finally:
                conn.close()
            continue

        # Important: scan_zipmods_result_cached writes the manifest cache, so do
        # not keep another SQLite write connection open while it runs.
        def source_progress(current: int, total: int, path: str, label: str = source_label) -> bool:
            if not progress_callback:
                return True
            overall_total = int(total_file_count or total or 1)
            overall_current = min(max(int(processed_before) + int(current or 0), 0), overall_total)
            return progress_callback(overall_current, overall_total, f"{label}\n{path}")

        scan = scan_zipmods_result_cached(
            root,
            cache_path=cache_file,
            force_refresh=force_refresh,
            progress_callback=source_progress if progress_callback else None,
        )
        conn = _connect(cache_file)
        try:
            _replace_global_source(
                conn,
                source_key=source_key,
                source_label=source_label,
                game=game,
                root=root,
                result=scan,
                updated_at=result.updated_at,
            )
            conn.commit()
        finally:
            conn.close()
        result.sources.append(ZipmodGlobalSourceResult(source_key=source_key, source_label=source_label, game=game, root=str(root), scan=scan))
        if progress_callback:
            processed_before += int(source_file_counts.get((source_key, str(root)), 0) or 0)
    if result.scanned_sources == 0:
        result.warnings.append(tr("report.build_global_zipmod_index.text_3200323a35"))
    try:
        seen: set[str] = set()
        for source in result.sources:
            if source.scan:
                seen.update(source.scan.index.keys())
        result.unique_guid_count = len(seen)
    except Exception:
        result.unique_guid_count = 0
    result.compatibility = analyze_zipmod_compatibility(
        result.sources,
        generated_at=result.updated_at,
    )
    conn = _connect(cache_file)
    try:
        _replace_global_compatibility(conn, result.compatibility, result.updated_at)
        conn.commit()
    finally:
        conn.close()
    return result

def _info_from_payload(payload: str) -> ZipmodInfo | None:
    try:
        return ZipmodInfo(**json.loads(payload))
    except Exception:
        return None


def load_global_zipmod_scan(
    source_key: str,
    root: str | Path | None = None,
    *,
    cache_path: str | Path | None = None,
) -> ZipmodScanResult | None:
    """Load a query-ready global index source without walking the Mod folder.

    If ``root`` is supplied, the cached source must point at the same normalized
    folder; otherwise ``None`` is returned so callers can safely fall back to a
    live scan.
    """
    key = str(source_key or "").strip()
    if not key:
        return None
    conn = _connect(cache_path)
    try:
        meta = conn.execute(
            "SELECT source_root, source_root_key, warnings, duplicates, bad_files, updated_at FROM zipmod_global_sources WHERE source_key=?",
            (key,),
        ).fetchone()
        if not meta:
            return None
        source_root, source_root_key, warnings_json, duplicates_json, bad_files_json, updated_at = meta
        if root is not None and str(root).strip():
            if _path_key(root) != str(source_root_key):
                return None
        scan = ZipmodScanResult(root=str(root or source_root))
        rows = conn.execute(
            "SELECT guid, payload FROM zipmod_global_index WHERE source_key=? ORDER BY guid",
            (key,),
        ).fetchall()
        for guid, payload in rows:
            info = _info_from_payload(str(payload))
            if info is not None:
                scan.index[str(guid)] = info
        try:
            scan.duplicates = [ZipmodInfo(**item) for item in json.loads(duplicates_json or "[]")]
        except Exception:
            scan.duplicates = []
        try:
            scan.bad_files = list(json.loads(bad_files_json or "[]"))
        except Exception:
            scan.bad_files = []
        try:
            old_warnings = list(json.loads(warnings_json or "[]"))
        except Exception:
            old_warnings = []
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(updated_at or 0)))
        scan.warnings = [tr("report.load_global_zipmod_scan.text_d1f902113c", value1=stamp), *old_warnings]
        return scan
    finally:
        conn.close()


def load_global_zipmod_scan_for_guids(
    source_key: str,
    guids: Iterable[str],
    root: str | Path | None = None,
    *,
    cache_path: str | Path | None = None,
) -> ZipmodScanResult | None:
    """Load only global-index rows needed to resolve the requested GUIDs."""

    key = str(source_key or "").strip()
    if not key:
        return None
    candidates: set[str] = set()
    for guid in guids or []:
        for candidate in guid_lookup_candidates(str(guid or "")):
            value = str(candidate or "").strip().lower()
            if value:
                candidates.add(value)
    if not candidates:
        return ZipmodScanResult(root=str(root or ""))
    conn = _connect(cache_path)
    try:
        meta = conn.execute(
            "SELECT source_root, source_root_key, warnings, duplicates, bad_files, updated_at FROM zipmod_global_sources WHERE source_key=?",
            (key,),
        ).fetchone()
        if not meta:
            return None
        source_root, source_root_key, warnings_json, duplicates_json, bad_files_json, updated_at = meta
        if root is not None and str(root).strip():
            if _path_key(root) != str(source_root_key):
                return None
        scan = ZipmodScanResult(root=str(root or source_root))
        values = sorted(candidates)
        for offset in range(0, len(values), 800):
            chunk = values[offset : offset + 800]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT guid, payload
                FROM zipmod_global_index
                WHERE source_key=?
                  AND (guid IN ({placeholders}) OR primary_guid IN ({placeholders}))
                """,
                tuple([key, *chunk, *chunk]),
            ).fetchall()
            for guid, payload in rows:
                info = _info_from_payload(str(payload))
                if info is not None:
                    scan.index[str(guid)] = info
        try:
            scan.duplicates = [ZipmodInfo(**item) for item in json.loads(duplicates_json or "[]")]
        except Exception:
            scan.duplicates = []
        try:
            scan.bad_files = list(json.loads(bad_files_json or "[]"))
        except Exception:
            scan.bad_files = []
        try:
            old_warnings = list(json.loads(warnings_json or "[]"))
        except Exception:
            old_warnings = []
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(updated_at or 0)))
        scan.warnings = [tr("report.load_global_zipmod_scan_for_guids.text_bfa54b1675", value1=stamp), *old_warnings]
        return scan
    finally:
        conn.close()


def load_global_zipmod_status(cache_path: str | Path | None = None) -> list[dict[str, object]]:
    conn = _connect(cache_path)
    try:
        rows = conn.execute(
            """
            SELECT source_key, source_label, game, source_root, total_valid, duplicate_count, bad_file_count, updated_at
            FROM zipmod_global_sources
            ORDER BY source_key
            """
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "source_key": row[0],
            "source_label": row[1],
            "game": row[2],
            "source_root": row[3],
            "total_valid": int(row[4] or 0),
            "duplicate_count": int(row[5] or 0),
            "bad_file_count": int(row[6] or 0),
            "updated_at": float(row[7] or 0),
        }
        for row in rows
    ]


def load_global_zipmod_compatibility_status(cache_path: str | Path | None = None) -> list[dict[str, object]]:
    """Load the persisted compatibility summaries without scanning Mod files."""
    conn = _connect(cache_path)
    try:
        rows = conn.execute(
            "SELECT source_key, payload, updated_at FROM zipmod_global_compatibility ORDER BY source_key"
        ).fetchall()
    finally:
        conn.close()
    result: list[dict[str, object]] = []
    for source_key, payload, updated_at in rows:
        try:
            parsed = json.loads(str(payload or "{}"))
        except (TypeError, ValueError):
            parsed = {}
        report = compatibility_report_from_dict(parsed)
        if report is None:
            continue
        item = report.to_dict()
        item["source_key"] = str(source_key or "")
        item["updated_at"] = float(updated_at or 0.0)
        result.append(item)
    return result


def refresh_global_zipmod_compatibility(
    cache_path: str | Path | None = None,
) -> ZipmodCompatibilityReport:
    """Rebuild compatibility summaries from the persisted index without scanning files."""
    status_rows = load_global_zipmod_status(cache_path)
    sources: list[ZipmodGlobalSourceResult] = []
    generated_at = time.time()
    for row in status_rows:
        source_key = str(row.get("source_key") or "")
        source_root = str(row.get("source_root") or "")
        scan = load_global_zipmod_scan(
            source_key,
            source_root or None,
            cache_path=cache_path,
        )
        sources.append(
            ZipmodGlobalSourceResult(
                source_key=source_key,
                source_label=str(row.get("source_label") or source_key),
                game=str(row.get("game") or ""),
                root=source_root,
                scan=scan,
                skipped_reason="" if scan is not None else "index unavailable",
            )
        )
    report = analyze_zipmod_compatibility(sources, generated_at=generated_at)
    conn = _connect(cache_path)
    try:
        _replace_global_compatibility(conn, report, generated_at)
        conn.commit()
    finally:
        conn.close()
    return report


def load_zipmod_duplicate_deep_analysis(
    path: str | Path,
    *,
    file_size: int,
    mtime_ns: int,
    analyzer_version: int,
    cache_path: str | Path | None = None,
) -> dict[str, object] | None:
    """Load one unchanged zipmod's persisted logical-content analysis."""
    path_key = _path_key(path)
    conn = _connect(cache_path)
    try:
        row = conn.execute(
            """
            SELECT payload
            FROM zipmod_duplicate_deep_analysis
            WHERE path_key=? AND file_size=? AND mtime_ns=? AND analyzer_version=?
            """,
            (
                path_key,
                max(0, int(file_size or 0)),
                max(0, int(mtime_ns or 0)),
                max(0, int(analyzer_version or 0)),
            ),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    try:
        payload = json.loads(str(row[0] or "{}"))
    except (TypeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def save_zipmod_duplicate_deep_analysis(
    path: str | Path,
    *,
    file_size: int,
    mtime_ns: int,
    analyzer_version: int,
    payload: Mapping[str, object],
    cache_path: str | Path | None = None,
) -> None:
    """Persist one complete logical-content analysis, replacing stale signatures."""
    resolved = Path(path).expanduser().resolve(strict=False)
    conn = _connect(cache_path)
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO zipmod_duplicate_deep_analysis(
                path_key, path, file_size, mtime_ns, analyzer_version, payload, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _path_key(resolved),
                str(resolved),
                max(0, int(file_size or 0)),
                max(0, int(mtime_ns or 0)),
                max(0, int(analyzer_version or 0)),
                json.dumps(dict(payload), ensure_ascii=False, separators=(",", ":")),
                time.time(),
            ),
        )
        conn.commit()
    finally:
        conn.close()





def load_global_zipmod_preview_rows(
    guid_query: str = "",
    *,
    limit: int = 500,
    source_keys: Iterable[str] | None = None,
    cache_path: str | Path | None = None,
) -> tuple[list[dict[str, object]], int]:
    """Return a lightweight, limited preview of the persisted global index.

    This intentionally avoids reconstructing ``ZipmodInfo`` objects for every
    cached row. GUI callers can show a small table or search result without
    freezing the main Qt thread on very large Mod folders.
    """
    safe_limit = max(1, min(int(limit or 500), 5000))
    needle = str(guid_query or "").strip().lower()
    keys = [str(item or "").strip() for item in (source_keys or []) if str(item or "").strip()]

    where: list[str] = []
    params: list[object] = []
    if keys:
        where.append("i.source_key IN (%s)" % ",".join("?" for _ in keys))
        params.extend(keys)
    if needle:
        like = f"%{needle}%"
        where.append("(i.guid LIKE ? OR i.primary_guid LIKE ? OR lower(i.migration_guids) LIKE ? OR lower(i.name) LIKE ?)")
        params.extend([like, like, like, like])
    where_sql = " WHERE " + " AND ".join(where) if where else ""

    conn = _connect(cache_path)
    try:
        total = int(
            conn.execute(
                f"""
                SELECT COUNT(*)
                FROM zipmod_global_index i
                {where_sql}
                """,
                tuple(params),
            ).fetchone()[0]
            or 0
        )
        rows = conn.execute(
            f"""
            SELECT
                i.source_key,
                COALESCE(s.source_label, i.source_key),
                i.guid,
                i.primary_guid,
                i.name,
                i.version,
                i.author,
                i.game,
                i.enabled,
                i.file_name,
                i.relative_path,
                i.path,
                i.migration_guids
            FROM zipmod_global_index i
            LEFT JOIN zipmod_global_sources s ON s.source_key = i.source_key
            {where_sql}
            ORDER BY i.source_key, i.guid
            LIMIT ?
            """,
            tuple(params + [safe_limit]),
        ).fetchall()
    finally:
        conn.close()

    preview: list[dict[str, object]] = []
    for row in rows:
        migration_blob = str(row[12] or "")
        preview.append(
            {
                "source_key": row[0] or "",
                "source_label": row[1] or row[0] or "-",
                "guid": row[2] or "",
                "primary_guid": row[3] or row[2] or "",
                "name": row[4] or "",
                "version": row[5] or "",
                "author": row[6] or "",
                "game": row[7] or "",
                "enabled": bool(row[8]),
                "file_name": row[9] or "",
                "relative_path": row[10] or "",
                "path": row[11] or "",
                "search_blob": " ".join([str(row[2] or ""), str(row[3] or ""), str(row[4] or ""), migration_blob]).lower(),
            }
        )
    return preview, total


_CARD_SCAN_EXCLUDED_DIR_NAMES = {".onion_resource_cache"}


def _iter_card_png_files(root: str | Path) -> list[Path]:
    folder = Path(root)
    if not folder.is_dir():
        return []
    return sorted(
        (
            p
            for p in folder.rglob("*.png")
            if p.is_file() and not any(part.lower() in _CARD_SCAN_EXCLUDED_DIR_NAMES for part in p.parts)
        ),
        key=lambda p: str(p).lower(),
    )


def _requirements_from_scene_card(path: Path) -> list[ModRequirement]:
    try:
        from .scene_data import inspect_scene_card

        info = inspect_scene_card(path)
        return [ModRequirement(guid=str(guid or "").strip().lower(), source="scene") for guid in getattr(info, "required_mod_guids", []) or [] if str(guid or "").strip()]
    except Exception:
        try:
            payload = read_png_payload(path)
            blob = payload.extra_bytes if payload.is_png else path.read_bytes()
        except Exception:
            blob = path.read_bytes()
        return filter_zipmod_requirements(extract_requirements_from_bytes(blob, source="scene_extra"))


def _requirements_from_game_card(path: Path, kind: str = "") -> list[ModRequirement]:
    if str(kind or "").strip().lower() == "scene":
        return _requirements_from_scene_card(path)
    return extract_requirements_from_card(path)


def _unused_move_card_scan_workers(total: int) -> int:
    if total <= 1:
        return 1
    cpu_count = os.cpu_count() or 1
    return max(1, min(8, cpu_count, int(total)))


def _scan_unused_move_card_target(target: tuple[Path, str, str]) -> tuple[Path, str, str, list[ModRequirement]]:
    path, kind, label = target
    return path, kind, label, _requirements_from_game_card(path, kind)


def _scan_unused_move_card_dependencies(
    card_targets: list[tuple[Path, str, str]],
    source_result: ZipmodUnusedMoveSourceResult,
    scan: ZipmodScanResult,
    progress: Callable[[int, int, str], bool],
) -> tuple[set[str], set[str], bool]:
    used_guids: set[str] = set()
    used_path_keys: set[str] = set()
    total = len(card_targets)
    if total <= 0:
        return used_guids, used_path_keys, False

    max_workers = _unused_move_card_scan_workers(total)
    targets_iter = iter(card_targets)
    futures = {}
    completed = 0
    cancelled = False
    executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="unused-card-scan")

    def submit_next() -> bool:
        try:
            target = next(targets_iter)
        except StopIteration:
            return False
        futures[executor.submit(_scan_unused_move_card_target, target)] = target
        return True

    try:
        for _index in range(max_workers):
            if not submit_next():
                break

        while futures:
            done, _pending = wait(futures, return_when=FIRST_COMPLETED)
            for future in done:
                path, _kind, label = futures.pop(future)
                completed += 1
                if progress(completed, total, tr("report.scan_unused_move_card_dependencies.text_4d4c7f683c", value1=source_result.source_label, value2=label, value3=path)) is False:
                    cancelled = True
                    break
                try:
                    _path, _kind, _label, requirements = future.result()
                except Exception as exc:
                    source_result.errors.append(tr("report.scan_unused_move_card_dependencies.text_e1c6bc6223", value1=path, value2=exc))
                else:
                    source_result.scanned_cards += 1
                    for req in requirements:
                        guid = str(getattr(req, "guid", "") or "").strip().lower()
                        if not guid:
                            continue
                        used_guids.add(guid)
                        hit = lookup_zipmod_hit(scan.index, guid)
                        if hit is not None and getattr(hit.info, "path", ""):
                            used_path_keys.add(_path_key(hit.info.path))
                submit_next()
            if cancelled:
                break
    finally:
        if cancelled:
            for future in futures:
                future.cancel()
            executor.shutdown(wait=False, cancel_futures=True)
        else:
            executor.shutdown(wait=True)

    return used_guids, used_path_keys, cancelled


def _normalise_card_roots(raw_roots: Iterable[object]) -> list[dict[str, str]]:
    roots: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in raw_roots or []:
        if isinstance(raw, dict):
            raw_path = raw.get("path") or raw.get("root") or ""
            kind = str(raw.get("kind") or raw.get("type") or "").strip().lower()
            label = str(raw.get("label") or raw_path or "").strip()
        else:
            raw_path = str(raw or "")
            kind = ""
            label = raw_path
        text = str(raw_path or "").strip()
        if not text:
            continue
        key = _path_key(text)
        if key in seen:
            continue
        seen.add(key)
        roots.append({"path": text, "kind": kind, "label": label or text})
    return roots


def _collect_card_scan_targets(
    roots: Iterable[object],
    source_result: ZipmodUnusedMoveSourceResult,
) -> list[tuple[Path, str, str]]:
    targets: list[tuple[Path, str, str]] = []
    seen_files: set[str] = set()
    for root in _normalise_card_roots(roots):
        root_path = Path(root["path"])
        kind = root.get("kind", "")
        label = root.get("label", "") or str(root_path)
        if not root_path.is_dir():
            source_result.warnings.append(tr("report.collect_card_scan_targets.text_c53176ec31", value1=root_path))
            continue
        source_result.card_roots.append(str(root_path))
        for path in _iter_card_png_files(root_path):
            key = _path_key(path)
            if key in seen_files:
                continue
            seen_files.add(key)
            targets.append((path, kind, label))
    return targets


def _unique_index_infos(scan: ZipmodScanResult) -> list[ZipmodInfo]:
    infos: list[ZipmodInfo] = []
    seen_paths: set[str] = set()
    for _guid, info in sorted((scan.index or {}).items(), key=lambda item: str(getattr(item[1], "path", "") or item[0]).lower()):
        path = str(getattr(info, "path", "") or "")
        key = _path_key(path) if path else str(id(info))
        if key in seen_paths:
            continue
        seen_paths.add(key)
        infos.append(info)
    return infos


def _info_guid_aliases(scan: ZipmodScanResult, info: ZipmodInfo) -> set[str]:
    aliases = {
        str(getattr(info, "guid", "") or "").strip().lower(),
        *[str(item or "").strip().lower() for item in (getattr(info, "migration_guids", []) or [])],
    }
    path_key = _path_key(getattr(info, "path", "") or "")
    for guid, other in (scan.index or {}).items():
        if _path_key(getattr(other, "path", "") or "") == path_key:
            aliases.add(str(guid or "").strip().lower())
    return {item for item in aliases if item}


def _index_info_aliases_by_path(scan: ZipmodScanResult) -> dict[str, set[str]]:
    aliases_by_path: dict[str, set[str]] = {}
    for guid, info in (scan.index or {}).items():
        path = str(getattr(info, "path", "") or "")
        if not path:
            continue
        aliases = aliases_by_path.setdefault(_path_key(path), set())
        aliases.add(str(guid or "").strip().lower())
        aliases.add(str(getattr(info, "guid", "") or "").strip().lower())
        aliases.update(str(item or "").strip().lower() for item in (getattr(info, "migration_guids", []) or []))
    return {path_key: {item for item in aliases if item} for path_key, aliases in aliases_by_path.items()}


def _make_progress_emitter(
    progress_callback: Optional[Callable[[int, int, str], bool]],
    *,
    step_interval: int = 25,
    time_interval: float = 0.12,
) -> Callable[[int, int, str, bool], bool]:
    if progress_callback is None:
        return lambda _current, _total, _message, _force=False: True

    last_emit = 0.0

    def emit(current: int, total: int, message: str, force: bool = False) -> bool:
        nonlocal last_emit
        current = int(current or 0)
        total = int(total or 0)
        now = time.monotonic()
        should_emit = (
            force
            or current <= 1
            or (total > 0 and current >= total)
            or (step_interval > 0 and current % step_interval == 0)
            or (now - last_emit) >= time_interval
        )
        if not should_emit:
            return True
        last_emit = now
        return progress_callback(current, total, message)

    return emit


def _ensure_repository_global_source(conn, repository_root: Path, updated_at: float) -> None:
    existing = conn.execute(
        "SELECT source_key FROM zipmod_global_sources WHERE source_key=?",
        ("mod_repository",),
    ).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE zipmod_global_sources
            SET source_label=?, game=?, source_root=?, source_root_key=?, updated_at=?
            WHERE source_key=?
            """,
            (tr("report.build_card_resource_link_report.text_2be34e432b"), "repository", str(repository_root), _path_key(repository_root), updated_at, "mod_repository"),
        )
        return
    conn.execute(
        """
        INSERT INTO zipmod_global_sources(
            source_key, source_label, game, source_root, source_root_key,
            total_valid, duplicate_count, bad_file_count, warnings, duplicates, bad_files, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        ("mod_repository", tr("report.build_card_resource_link_report.text_2be34e432b"), "repository", str(repository_root), _path_key(repository_root), 0, 0, 0, "[]", "[]", "[]", updated_at),
    )


def _insert_global_rows_ignore_conflicts(conn, rows: list[tuple]) -> int:
    conflicts = 0
    for row in rows:
        before = int(conn.total_changes)
        conn.execute(
            """
            INSERT OR IGNORE INTO zipmod_global_index(
                source_key, guid, primary_guid, name, version, author, description, game, schema_ver,
                path, relative_path, file_name, file_size, enabled, source_root, migration_guids,
                manifest_path, assetbundle_count, texture_file_count, thumbnail_count, text_file_count,
                list_file_count, bundle_candidate_count, total_entries, total_uncompressed_size, sha256,
                payload, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            row,
        )
        if int(conn.total_changes) == before:
            conflicts += 1
    return conflicts


def _refresh_global_source_valid_count(conn, source_key: str, updated_at: float) -> None:
    count = int(
        conn.execute(
            "SELECT COUNT(*) FROM zipmod_global_index WHERE source_key=?",
            (source_key,),
        ).fetchone()[0]
        or 0
    )
    conn.execute(
        "UPDATE zipmod_global_sources SET total_valid=?, updated_at=? WHERE source_key=?",
        (count, updated_at, source_key),
    )


def _upsert_global_source_meta(
    conn,
    *,
    source_key: str,
    source_label: str,
    game: str,
    root: Path,
    updated_at: float,
) -> None:
    existing = conn.execute(
        "SELECT source_key FROM zipmod_global_sources WHERE source_key=?",
        (source_key,),
    ).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE zipmod_global_sources
            SET source_label=?, game=?, source_root=?, source_root_key=?, updated_at=?
            WHERE source_key=?
            """,
            (source_label, game, str(root), _path_key(root), updated_at, source_key),
        )
        return
    conn.execute(
        """
        INSERT INTO zipmod_global_sources(
            source_key, source_label, game, source_root, source_root_key,
            total_valid, duplicate_count, bad_file_count, warnings, duplicates, bad_files, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (source_key, source_label, game, str(root), _path_key(root), 0, 0, 0, "[]", "[]", "[]", updated_at),
    )


def _upsert_global_rows(conn, rows: list[tuple]) -> int:
    if not rows:
        return 0
    conn.executemany(
        """
        INSERT OR REPLACE INTO zipmod_global_index(
            source_key, guid, primary_guid, name, version, author, description, game, schema_ver,
            path, relative_path, file_name, file_size, enabled, source_root, migration_guids,
            manifest_path, assetbundle_count, texture_file_count, thumbnail_count, text_file_count,
            list_file_count, bundle_candidate_count, total_entries, total_uncompressed_size, sha256,
            payload, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        rows,
    )
    return len(rows)


def add_zipmods_to_global_index(
    files: Iterable[str | Path],
    *,
    source_key: str = "mod_repository",
    source_label: str = tr("report.build_card_resource_link_report.text_2be34e432b"),
    game: str = "repository",
    root: str | Path,
    cache_path: str | Path | None = None,
) -> dict[str, object]:
    """Incrementally add downloaded zipmods to the shared global GUID index."""

    root_path = Path(root).expanduser()
    source_key = str(source_key or "").strip() or "mod_repository"
    source_label = str(source_label or source_key).strip() or source_key
    game = str(game or "").strip().lower() or "repository"
    updated_at = time.time()
    scan = ZipmodScanResult(root=str(root_path))
    indexed_paths: list[str] = []
    bad_files: list[str] = []
    cache_rows: list[tuple[str, str, str, float, int, bool, str]] = []

    for raw in files or []:
        path = Path(raw).expanduser()
        if not path.is_file():
            bad_files.append(tr("report.export_zipmod_unity_previews.text_c5c84d23a1", value1=path))
            continue
        rel = _relative_path_text(path, root_path)
        suspicious_path_warning = _zipmod_suspicious_path_warning(rel)
        if suspicious_path_warning:
            bad_files.append(suspicious_path_warning)
        try:
            stat = path.stat()
        except Exception as exc:
            bad_files.append(tr("report.add_zipmods_to_global_index.text_6ba75099c6", value1=rel, value2=exc))
            continue
        manifest = read_zipmod_manifest(path)
        if not manifest:
            bad_files.append(tr("report.add_zipmods_to_global_index.text_aadbdc7432", value1=rel))
            cache_rows.append((_path_key(root_path), _path_key(path), rel, float(stat.st_mtime), int(stat.st_size), False, json.dumps({"reason": tr("report.scan_zipmods_result_cached.text_a3956cb8b0")}, ensure_ascii=False)))
            continue
        if not manifest.get("guid"):
            bad_files.append(tr("report.add_zipmods_to_global_index.text_5511d39349", value1=rel))
            cache_rows.append((_path_key(root_path), _path_key(path), rel, float(stat.st_mtime), int(stat.st_size), False, json.dumps({"reason": tr("report.scan_zipmods_result_cached.text_21d52e2307")}, ensure_ascii=False)))
            continue
        info = _zipmod_info_from_manifest(path, root_path, rel, manifest, with_hash=False)
        _rebuild_index(scan, info)
        cache_rows.append((_path_key(root_path), _path_key(path), rel, float(stat.st_mtime), int(stat.st_size), True, json.dumps(info.to_dict(), ensure_ascii=False)))
        indexed_paths.append(str(path))

    rows = _scan_result_to_global_rows(source_key, scan, updated_at)
    conn = _connect(cache_path)
    try:
        for root_key, path_key, rel, mtime, size, ok, payload in cache_rows:
            _cache_put(conn, root_key, path_key, rel, mtime, size, ok, payload)
        _upsert_global_source_meta(
            conn,
            source_key=source_key,
            source_label=source_label,
            game=game,
            root=root_path,
            updated_at=updated_at,
        )
        if indexed_paths:
            conn.executemany(
                "DELETE FROM zipmod_global_index WHERE source_key=? AND path=?",
                [(source_key, path) for path in indexed_paths],
            )
        upserted = _upsert_global_rows(conn, rows)
        _refresh_global_source_valid_count(conn, source_key, updated_at)
        conn.commit()
    finally:
        conn.close()

    return {
        "source_key": source_key,
        "indexed_files": len(indexed_paths),
        "indexed_rows": upserted,
        "bad_files": bad_files,
        "paths": indexed_paths,
    }


def _move_index_info_to_repository(
    conn,
    *,
    source_key: str,
    info: ZipmodInfo,
    old_path: Path,
    new_path: Path,
    repository_root: Path,
    updated_at: float,
) -> int:
    conn.execute(
        "DELETE FROM zipmod_global_index WHERE source_key=? AND path=?",
        (source_key, str(old_path)),
    )
    data = info.to_dict()
    data["path"] = str(new_path)
    data["relative_path"] = _relative_path_text(new_path, repository_root)
    data["file_name"] = new_path.name
    data["source_root"] = str(repository_root)
    moved_info = ZipmodInfo(**data)
    scan = ZipmodScanResult(root=str(repository_root))
    _rebuild_index(scan, moved_info)
    return _insert_global_rows_ignore_conflicts(conn, _scan_result_to_global_rows("mod_repository", scan, updated_at))


def _unused_move_repository_game_folder(source_result: ZipmodUnusedMoveSourceResult) -> str:
    game = str(getattr(source_result, "game", "") or "").strip().lower()
    if game == "kk":
        return "KK"
    if game == "kks":
        return "KKS"
    label = str(getattr(source_result, "source_label", "") or "").strip().lower()
    if "kks" in label:
        return "KKS"
    if "kk" in label:
        return "KK"
    return "Other"


def move_unused_zipmods_to_repository(
    sources: Iterable[dict[str, object]],
    repository_path: str | Path,
    *,
    cache_path: str | Path | None = None,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> ZipmodUnusedMoveResult:
    repository_root = Path(repository_path).expanduser()
    result = ZipmodUnusedMoveResult(repository_path=str(repository_root))
    if not repository_root.is_dir():
        raise ValueError(tr("report.move_unused_zipmods_to_repository.text_c49eee8bdd", value1=repository_root))

    prepared: list[tuple[dict[str, object], ZipmodUnusedMoveSourceResult, ZipmodScanResult, list[tuple[Path, str, str]]]] = []
    for raw in sources or []:
        source_key = str(raw.get("source_key") or "").strip()
        source_label = str(raw.get("source_label") or raw.get("label") or source_key or "Mods").strip()
        game = str(raw.get("game") or "").strip().lower()
        mods_root_text = str(raw.get("mods_root") or raw.get("root") or "").strip()
        source_result = ZipmodUnusedMoveSourceResult(
            source_key=source_key,
            source_label=source_label,
            game=game,
            mods_root=mods_root_text,
        )
        result.sources.append(source_result)
        if not source_key:
            source_result.errors.append(tr("report.move_unused_zipmods_to_repository.text_b027cf349c"))
            continue
        if not mods_root_text:
            source_result.warnings.append(tr("report.move_unused_zipmods_to_repository.text_7f5edf0965"))
            continue
        mods_root = Path(mods_root_text).expanduser()
        if not mods_root.is_dir():
            source_result.warnings.append(tr("report.move_unused_zipmods_to_repository.text_a8b0a89911", value1=mods_root))
            continue
        if (
            _path_key(mods_root) == _path_key(repository_root)
            or _is_relative_to(repository_root, mods_root)
            or _is_relative_to(mods_root, repository_root)
        ):
            source_result.errors.append(tr("report.move_unused_zipmods_to_repository.text_1e5cf3f577"))
            continue
        scan = load_global_zipmod_scan(source_key, mods_root, cache_path=cache_path)
        if scan is None:
            source_result.errors.append(tr("report.move_unused_zipmods_to_repository.text_d70458a44f"))
            continue
        card_targets = _collect_card_scan_targets(raw.get("card_roots") or [], source_result)
        if not card_targets:
            source_result.skipped_no_cards = len(_unique_index_infos(scan))
            source_result.warnings.append(tr("report.move_unused_zipmods_to_repository.text_7da9c68c7b"))
            continue
        prepared.append((raw, source_result, scan, card_targets))

    progress = _make_progress_emitter(progress_callback)

    for _raw, source_result, scan, card_targets in prepared:
        used_guids, used_path_keys, card_scan_cancelled = _scan_unused_move_card_dependencies(
            card_targets,
            source_result,
            scan,
            progress,
        )
        if card_scan_cancelled:
            source_result.warnings.append(tr("report.move_unused_zipmods_to_repository.text_1734457f1a"))
        source_result.used_guid_count = len(used_guids)

        infos = _unique_index_infos(scan)
        aliases_by_path = _index_info_aliases_by_path(scan)
        source_result.indexed_mods = len(infos)
        if card_scan_cancelled:
            source_result.warnings.append(tr("report.move_unused_zipmods_to_repository.text_bbe6ece639"))
            continue
        if source_result.errors:
            source_result.warnings.append(tr("report.move_unused_zipmods_to_repository.text_da58d5f6d8"))
            continue

        conn = _connect(cache_path)
        updated_sources = {source_result.source_key, "mod_repository"}
        try:
            now = time.time()
            _ensure_repository_global_source(conn, repository_root, now)
            for index, info in enumerate(infos, 1):
                source_path = Path(str(getattr(info, "path", "") or ""))
                if progress(index, len(infos), tr("report.move_unused_zipmods_to_repository.text_9db3e60063", value1=source_result.source_label, value2=source_path)) is False:
                    source_result.warnings.append(tr("report.move_unused_zipmods_to_repository.text_1dcfa38ccf"))
                    break
                if not source_path.exists() or not source_path.is_file():
                    source_result.skipped_missing += 1
                    continue
                mods_root = Path(source_result.mods_root).expanduser()
                try:
                    rel = source_path.relative_to(mods_root)
                except Exception:
                    source_result.skipped_outside_root += 1
                    continue
                source_path_key = _path_key(source_path)
                aliases = aliases_by_path.get(source_path_key)
                if aliases is None:
                    aliases = _info_guid_aliases(scan, info)
                if source_path_key in used_path_keys or aliases.intersection(used_guids):
                    source_result.skipped_used += 1
                    continue
                destination_root = repository_root / _unused_move_repository_game_folder(source_result)
                destination = _unique_move_destination(destination_root / rel)
                try:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    moved_path = Path(shutil.move(str(source_path), str(destination)))
                    source_result.index_conflicts += _move_index_info_to_repository(
                        conn,
                        source_key=source_result.source_key,
                        info=info,
                        old_path=source_path,
                        new_path=moved_path,
                        repository_root=repository_root,
                        updated_at=now,
                    )
                    source_result.moved += 1
                    source_result.moved_paths.append(f"{source_path} -> {moved_path}")
                except Exception as exc:
                    source_result.errors.append(f"{source_path} -> {destination} | {exc}")
            for key in updated_sources:
                _refresh_global_source_valid_count(conn, key, now)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    return result


AUTHOR_ORGANIZE_SOURCE_KEYS = ("kk_mods", "kks_mods", "mod_repository", "mod_repository_2")
AUTHOR_ORGANIZE_FOLDER = "ForCharactersLoading"
AUTHOR_ORGANIZE_UNKNOWN = "Unknown"
AUTHOR_ORGANIZE_OUTPUT_ROOT = "OnionProtocol Modpack"
AUTHOR_ORGANIZE_TARGETS = {
    "characters": f"{AUTHOR_ORGANIZE_OUTPUT_ROOT}/Characters",
    "maps": f"{AUTHOR_ORGANIZE_OUTPUT_ROOT}/Maps",
    "studio": f"{AUTHOR_ORGANIZE_OUTPUT_ROOT}/Studio",
    "animations": f"{AUTHOR_ORGANIZE_OUTPUT_ROOT}/Animations",
    "shaders": f"{AUTHOR_ORGANIZE_OUTPUT_ROOT}/Shaders",
}
AUTHOR_ORGANIZE_HARD_PROTECTED_TOP_LEVEL = {
    "_duplicatearchive",
    "_unusedarchive",
    "onionprotocol modpack",
}
AUTHOR_ORGANIZE_COMPATIBILITY_TOP_LEVEL = {
    "additionalposes",
    "basisandshaders",
    "kk_-exclusivesanduncensors",
    "kk_-extramaps",
    "betterpenetration",
    "darkness",
    "forcharactersloading",
    "forstudioscenesloading",
}
AUTHOR_ORGANIZE_EXCLUDED_TOP_LEVEL = (
    AUTHOR_ORGANIZE_HARD_PROTECTED_TOP_LEVEL
    | AUTHOR_ORGANIZE_COMPATIBILITY_TOP_LEVEL
    | {"sideloader modpack"}
)
_WINDOWS_RESERVED_NAMES = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def _clean_author_organize_name(text: str, *, fallback: str, max_length: int) -> str:
    text = unicodedata.normalize("NFKC", str(text or ""))
    invalid = '<>:"/\\|?*'
    chars: list[str] = []
    for ch in text:
        category = unicodedata.category(ch)
        if category in {"Cc", "Cf", "Cs"}:
            continue
        if ch in invalid:
            chars.append("_")
        elif ch.isspace():
            chars.append(" ")
        else:
            chars.append(ch)
    cleaned = "".join(chars)
    cleaned = " ".join(cleaned.split()).strip(" .")
    if not cleaned:
        return fallback
    if cleaned.lower() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned[:max(1, int(max_length))].rstrip(" .") or fallback


def _author_folder_name(author: str) -> str:
    return _clean_author_organize_name(author, fallback=AUTHOR_ORGANIZE_UNKNOWN, max_length=80)


def _author_zipmod_file_name(file_name: str) -> str:
    cleaned = _clean_author_organize_name(file_name, fallback="mod.zipmod", max_length=140)
    if not cleaned.casefold().endswith(".zipmod"):
        stem = cleaned.rsplit(".", 1)[0] if "." in cleaned else cleaned
        stem = stem.strip(" .") or "mod"
        cleaned = f"{stem}.zipmod"
    stem = cleaned[:-7].strip(" .")
    if stem.lower() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def _unique_move_destination(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    for index in range(1, 10000):
        candidate = parent / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    raise FileExistsError(tr("report.unique_move_destination.text_ad6ca96488", value1=path))


def _path_file_size(path: Path) -> int:
    try:
        return int(Path(path).stat().st_size)
    except Exception:
        return -1


def _same_sha256_file_in_dir(source: Path, directory: Path, source_sha256: str = "") -> Path | None:
    if not directory.is_dir():
        return None
    source_size = _path_file_size(source)
    if source_size < 0:
        return None
    candidates: list[Path] = []
    try:
        for path in iter_zipmod_files(directory):
            candidate = Path(path)
            if _path_key(candidate) == _path_key(source):
                continue
            if _path_file_size(candidate) == source_size:
                candidates.append(candidate)
    except Exception:
        return None
    if not candidates:
        return None
    digest = str(source_sha256 or "").strip().lower()
    if not digest:
        try:
            digest = file_sha256(source).strip().lower()
        except Exception:
            return None
    if not digest:
        return None
    for candidate in candidates:
        try:
            if file_sha256(candidate).strip().lower() == digest:
                return candidate
        except Exception:
            continue
    return None


def _move_file_to_recycle_bin(path: str | Path) -> bool:
    if os.name != "nt":
        return False
    target = Path(path)
    if not target.exists():
        return True
    op = _SHFILEOPSTRUCTW()
    op.hwnd = 0
    op.wFunc = 3  # FO_DELETE
    op.pFrom = str(target) + "\0\0"
    op.pTo = None
    op.fFlags = 0x0040 | 0x0010 | 0x0400  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return result == 0 and not bool(op.fAnyOperationsAborted)


def _recycle_duplicate_file(path: Path) -> None:
    target = Path(path)
    if not target.exists():
        return
    if not _move_file_to_recycle_bin(target):
        raise OSError(tr("report.recycle_duplicate_file.text_5278550ed1"))
    if target.exists():
        raise OSError(tr("report.recycle_duplicate_file.text_624a326d6d"))


def _remove_global_index_path(conn, source_key: str, path: Path, root: Path) -> int:
    path_text = str(path)
    deleted = int(
        conn.execute(
            "DELETE FROM zipmod_global_index WHERE source_key=? AND path=?",
            (source_key, path_text),
        ).rowcount
        or 0
    )
    conn.execute(
        "DELETE FROM zipmod_cache WHERE root=? AND path=?",
        (_path_key(root), _path_key(path)),
    )
    return deleted


def _relative_path_text(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except Exception:
        return path.name


def _author_repository_partition(rel: Path, source_key: str) -> str:
    if not str(source_key or "").strip().startswith("mod_repository") or not rel.parts:
        return ""
    first = rel.parts[0].strip()
    if first.lower() == "kk":
        return first
    if first.lower() == "kks":
        return first
    return ""


def _author_organize_excluded_top_level(rel: Path, source_key: str) -> str:
    if not rel.parts:
        return ""
    partition = _author_repository_partition(rel, source_key)
    if partition and len(rel.parts) >= 2:
        return rel.parts[1].lower()
    return rel.parts[0].lower()


def _author_organize_is_sideloader_top_level(top_level: str) -> bool:
    normalized = str(top_level or "").strip().lower()
    return normalized == "sideloader modpack" or normalized.startswith("sideloader modpack - ")


def _author_organize_is_excluded_top_level(
    top_level: str,
    *,
    protect_sideloader_modpack: bool = True,
    protect_compatibility_directories: bool = True,
) -> bool:
    normalized = str(top_level or "").strip().lower()
    if normalized in AUTHOR_ORGANIZE_HARD_PROTECTED_TOP_LEVEL:
        return True
    if protect_compatibility_directories and normalized in AUTHOR_ORGANIZE_COMPATIBILITY_TOP_LEVEL:
        return True
    return protect_sideloader_modpack and _author_organize_is_sideloader_top_level(normalized)


def normalize_author_organize_protected_paths(
    rules: Iterable[Mapping[str, object]],
) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    allowed_sources = {"all", *AUTHOR_ORGANIZE_SOURCE_KEYS}
    for raw in rules or ():
        if not isinstance(raw, Mapping):
            raise ValueError(tr("report.author_organize.invalid_protected_path", value1=""))
        source = str(raw.get("source") or raw.get("source_key") or "all").strip().lower()
        if source not in allowed_sources:
            raise ValueError(tr("report.author_organize.invalid_protected_source", value1=source))
        raw_text = str(raw.get("path") or "").strip().replace("\\", "/")
        absolute = raw_text.startswith("/") or (len(raw_text) >= 2 and raw_text[1] == ":")
        path = "/".join(part.strip() for part in raw_text.split("/") if part.strip())
        if not path or absolute or any(part in {".", ".."} for part in path.split("/")):
            raise ValueError(tr("report.author_organize.invalid_protected_path", value1=path))
        key = (source, path.casefold())
        if key in seen:
            continue
        seen.add(key)
        normalized.append({"source": source, "path": path})
    return normalized


def _author_organize_matching_user_path(
    source_key: str,
    relative_path: str,
    rules: Sequence[Mapping[str, str]],
) -> str:
    relative = str(relative_path or "").replace("\\", "/").strip("/").casefold()
    for rule in rules:
        scope = str(rule.get("source") or "all").casefold()
        if scope not in {"all", str(source_key or "").casefold()}:
            continue
        protected = str(rule.get("path") or "").replace("\\", "/").strip("/")
        key = protected.casefold()
        if relative == key or relative.startswith(key + "/"):
            return protected
    return ""


def _author_organize_target_folder(category: str) -> str:
    return AUTHOR_ORGANIZE_TARGETS.get(category, "")


def _author_organize_destination_root_for_category(
    root: Path,
    rel: Path,
    source_key: str,
    category: str,
) -> Path | None:
    target_folder = _author_organize_target_folder(category)
    if not target_folder:
        return None
    partition = _author_repository_partition(rel, source_key)
    if partition:
        return root / partition / target_folder
    return root / target_folder


def _author_organize_category(row: dict[str, object]) -> str:
    """Return a conservative destination category for one indexed zipmod.

    ``map_or_studio`` is retained for compatibility, but the newer evidence
    flags distinguish explicit map paths from Studio item paths.  A mixed or
    unknown resource is intentionally not assigned a destination.
    """
    flags = {
        str(item or "").strip().lower()
        for item in row.get("content_flags", []) or []
        if str(item or "").strip()
    }
    evidence = [
        str(item or "").replace("\\", "/").strip().lower()
        for item in row.get("content_evidence", []) or []
        if str(item or "").strip()
    ]
    rel_text = str(row.get("relative_path", "") or "").replace("\\", "/").lower()
    name_text = " ".join(
        str(row.get(key, "") or "")
        for key in ("file_name", "name", "guid", "author")
    ).lower()
    name_tokens = {
        token
        for token in "".join(ch if ch.isalnum() else " " for ch in name_text).split()
        if token
    }
    path_text = "/".join([rel_text, name_text, *evidence])

    protected_tokens = (
        "uncensor",
        "unc_outline",
        "uncensorselector",
        "betterpenetration",
        "darkness",
        "fixes",
        "exclusive",
    )
    if "uncensor_or_base" in flags or any(token in path_text for token in protected_tokens):
        return "protected"
    if "shader" in flags or "shader" in name_tokens or "shaders" in name_tokens:
        return "shaders"

    has_character = "character_custom" in flags
    has_map = "map_resource" in flags or any(
        "/abdata/map/" in f"/{item}/" or item.startswith(("abdata/map/", "map/"))
        for item in evidence
    )
    has_studio = "studio_item" in flags or "map_or_studio" in flags
    animation_tokens = {"animation", "animations", "anime", "anim", "anims", "pose", "poses"}
    has_animation = bool(animation_tokens.intersection(name_tokens)) or "pose_or_animation" in flags or any(
        animation_tokens.intersection(item.split("/")) for item in evidence
    )

    if has_animation:
        if has_character or has_map:
            return "mixed"
        return "animations"
    if has_map:
        if has_character or "studio_item" in flags:
            return "mixed"
        return "maps"
    if has_studio:
        if has_character:
            return "mixed"
        return "studio"
    if has_character:
        return "characters"
    return "unknown"


def _load_author_organize_rows(
    conn,
    source_keys: Iterable[str],
    *,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> tuple[list[dict[str, object]], bool]:
    keys = [str(item or "").strip() for item in source_keys if str(item or "").strip()]
    if not keys:
        return [], False
    source_rows = conn.execute(
        f"""
        SELECT source_key, source_label, source_root
        FROM zipmod_global_sources
        WHERE source_key IN ({",".join("?" for _ in keys)})
        """,
        tuple(keys),
    ).fetchall()
    sources = {
        str(row[0] or ""): {
            "source_label": str(row[1] or row[0] or ""),
            "source_root": str(row[2] or ""),
        }
        for row in source_rows
        if str(row[0] or "")
    }
    rows = conn.execute(
        f"""
        SELECT
            i.source_key,
            COALESCE(s.source_label, i.source_key),
            COALESCE(s.source_root, i.source_root),
            i.path,
            i.author,
            i.file_name,
            i.sha256,
            i.payload
        FROM zipmod_global_index i
        LEFT JOIN zipmod_global_sources s ON s.source_key = i.source_key
        WHERE i.source_key IN ({",".join("?" for _ in keys)})
        ORDER BY i.source_key, i.path
        """,
        tuple(keys),
    ).fetchall()
    result: list[dict[str, object]] = []
    seen: set[str] = set()

    def report_collection(current: int, detail: str) -> bool:
        if progress_callback is None:
            return True
        return progress_callback(int(current), 0, str(detail or "")) is not False

    def add_row(
        source_key: str,
        source_label: str,
        source_root: str,
        path: str,
        author: str,
        file_name: str,
        indexed: bool,
        sha256: str = "",
        content_flags: Iterable[str] = (),
        content_evidence: Iterable[str] = (),
    ) -> None:
        path = str(path or "").strip()
        if not path:
            return
        key = _path_key(path)
        if key in seen:
            return
        seen.add(key)
        result.append(
            {
                "source_key": str(source_key or ""),
                "source_label": str(source_label or source_key or ""),
                "source_root": str(source_root or ""),
                "path": path,
                "author": str(author or ""),
                "file_name": str(file_name or ""),
                "indexed": "1" if indexed else "0",
                "sha256": str(sha256 or ""),
                "content_flags": [str(item or "") for item in content_flags if str(item or "")],
                "content_evidence": [str(item or "") for item in content_evidence if str(item or "")],
            }
        )

    if not report_collection(0, "collect\n读取全局索引"):
        return result, True
    for index, row in enumerate(rows, 1):
        path = str(row[3] or "").strip()
        if not path:
            continue
        if not report_collection(index, f"collect\n读取全局索引\n{path}"):
            return result, True
        payload: dict[str, object] = {}
        try:
            payload = json.loads(str(row[7] or "{}"))
            if not isinstance(payload, dict):
                payload = {}
        except Exception:
            payload = {}
        add_row(
            str(row[0] or ""),
            str(row[1] or row[0] or ""),
            str(row[2] or ""),
            path,
            str(row[4] or ""),
            str(row[5] or ""),
            True,
            str(row[6] or ""),
            payload.get("content_flags") or [],
            payload.get("content_evidence") or [],
        )

    for source_key, source in sources.items():
        root_text = str(source.get("source_root") or "").strip()
        if not root_text:
            continue
        root = Path(root_text)
        if not root.is_dir():
            continue
        for path in iter_zipmod_files(root):
            path = Path(path)
            if _path_key(path) in seen:
                continue
            if not report_collection(
                len(result) + 1,
                f"collect\n扫描来源目录：{source.get('source_label') or source_key}\n{path}",
            ):
                return result, True
            manifest = read_zipmod_manifest(path)
            if not manifest or not manifest.get("guid"):
                continue
            add_row(
                source_key,
                str(source.get("source_label") or source_key),
                root_text,
                str(path),
                str(manifest.get("author") or ""),
                path.name,
                False,
                content_flags=manifest.get("content_flags") or [],
                content_evidence=manifest.get("content_evidence") or [],
            )
    return result, False


def _update_global_index_path(conn, source_key: str, old_path: Path, new_path: Path, root: Path) -> None:
    old_text = str(old_path)
    new_text = str(new_path)
    new_relative = _relative_path_text(new_path, root)
    rows = conn.execute(
        "SELECT guid, payload FROM zipmod_global_index WHERE source_key=? AND path=?",
        (source_key, old_text),
    ).fetchall()
    now = time.time()
    for guid, payload in rows:
        try:
            data = json.loads(str(payload or "{}"))
            data["path"] = new_text
            data["relative_path"] = new_relative
            data["file_name"] = new_path.name
            data["source_root"] = str(root)
            payload_text = json.dumps(data, ensure_ascii=False)
        except Exception:
            payload_text = str(payload or "{}")
        conn.execute(
            """
            UPDATE zipmod_global_index
            SET path=?, relative_path=?, file_name=?, source_root=?, payload=?, updated_at=?
            WHERE source_key=? AND guid=?
            """,
            (new_text, new_relative, new_path.name, str(root), payload_text, now, source_key, guid),
        )
    conn.execute(
        "UPDATE zipmod_global_sources SET updated_at=? WHERE source_key=?",
        (now, source_key),
    )


def _global_index_path_update_rows(
    conn,
    source_key: str,
    old_path: Path,
    new_path: Path,
    root: Path,
    updated_at: float,
) -> list[tuple]:
    old_text = str(old_path)
    new_text = str(new_path)
    new_relative = _relative_path_text(new_path, root)
    rows = conn.execute(
        "SELECT guid, payload FROM zipmod_global_index WHERE source_key=? AND path=?",
        (source_key, old_text),
    ).fetchall()
    updates: list[tuple] = []
    for guid, payload in rows:
        try:
            data = json.loads(str(payload or "{}"))
            data["path"] = new_text
            data["relative_path"] = new_relative
            data["file_name"] = new_path.name
            data["source_root"] = str(root)
            payload_text = json.dumps(data, ensure_ascii=False)
        except Exception:
            payload_text = str(payload or "{}")
        updates.append((new_text, new_relative, new_path.name, str(root), payload_text, updated_at, source_key, guid))
    return updates


def _apply_global_index_path_updates(conn, updates: list[tuple], source_keys: Iterable[str], updated_at: float) -> None:
    if updates:
        conn.executemany(
            """
            UPDATE zipmod_global_index
            SET path=?, relative_path=?, file_name=?, source_root=?, payload=?, updated_at=?
            WHERE source_key=? AND guid=?
            """,
            updates,
        )
    for source_key in sorted({str(item or "").strip() for item in source_keys if str(item or "").strip()}):
        conn.execute(
            "UPDATE zipmod_global_sources SET updated_at=? WHERE source_key=?",
            (updated_at, source_key),
        )


def analyze_zipmods_by_author_organization(
    *,
    source_keys: Iterable[str] = AUTHOR_ORGANIZE_SOURCE_KEYS,
    protected_paths: Iterable[Mapping[str, object]] = (),
    protect_sideloader_modpack: bool = True,
    protect_compatibility_directories: bool = True,
    cache_path: str | Path | None = None,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> ZipmodAuthorOrganizePreview:
    """Build a side-effect-free organization plan from the current global index."""
    keys = tuple(str(item or "").strip() for item in source_keys if str(item or "").strip())
    rules = normalize_author_organize_protected_paths(protected_paths)
    progress = _make_progress_emitter(progress_callback)
    conn = _connect(cache_path)
    try:
        rows, collection_cancelled = _load_author_organize_rows(
            conn,
            keys,
            progress_callback=progress,
        )
    finally:
        conn.close()

    preview = ZipmodAuthorOrganizePreview(
        protected_paths=rules,
        protect_sideloader_modpack=bool(protect_sideloader_modpack),
        protect_compatibility_directories=bool(protect_compatibility_directories),
        cancelled=collection_cancelled,
    )
    if collection_cancelled:
        return preview
    occupied: dict[tuple[str, str, str], dict[str, str]] = {}
    for row in rows:
        digest = str(row.get("sha256") or "").strip().lower()
        path = Path(str(row.get("path") or ""))
        if not digest or not path.is_file():
            continue
        key = (str(row.get("source_key") or ""), _path_key(path.parent), digest)
        occupied.setdefault(key, {})[_path_key(path)] = str(path)

    for index, row in enumerate(rows, 1):
        source_key = str(row.get("source_key") or "")
        source_label = str(row.get("source_label") or source_key)
        source_path = Path(str(row.get("path") or ""))
        root_text = str(row.get("source_root") or "").strip()
        root = Path(root_text) if root_text else source_path.parent
        item_values = {
            "source_key": source_key,
            "source_label": source_label,
            "source_root": str(root),
            "path": str(source_path),
            "relative_path": source_path.name,
            "file_name": str(row.get("file_name") or source_path.name),
            "author": str(row.get("author") or ""),
            "category": "",
            "action": "unknown",
            "reason": "",
            "sha256": str(row.get("sha256") or ""),
            "indexed": str(row.get("indexed", "1") or "1") == "1",
            "row": dict(row),
        }
        if progress(index, len(rows), f"{source_label}\n{source_path}") is False:
            preview.cancelled = True
            break
        if not source_path.is_file():
            item_values.update(action="missing", reason=tr("report.author_organize.reason_missing"))
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        try:
            rel = source_path.relative_to(root)
        except Exception:
            item_values.update(action="outside_root", reason=tr("report.author_organize.reason_outside"))
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        relative_text = str(rel).replace("\\", "/")
        item_values["relative_path"] = relative_text
        top_level = _author_organize_excluded_top_level(rel, source_key)
        if str(top_level).lower() in AUTHOR_ORGANIZE_HARD_PROTECTED_TOP_LEVEL:
            item_values.update(action="hard_protected", reason=tr("report.author_organize.reason_hard_protected"))
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        if protect_sideloader_modpack and _author_organize_is_sideloader_top_level(top_level):
            item_values.update(action="sideloader_protected", reason=tr("report.author_organize.reason_sideloader"))
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        if protect_compatibility_directories and str(top_level).lower() in AUTHOR_ORGANIZE_COMPATIBILITY_TOP_LEVEL:
            item_values.update(action="compatibility_protected", reason=tr("report.author_organize.reason_compatibility"))
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        matched_rule = _author_organize_matching_user_path(source_key, relative_text, rules)
        if matched_rule:
            item_values.update(
                action="user_protected",
                reason=tr("report.author_organize.reason_user_protected", value1=matched_rule),
            )
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue

        category = _author_organize_category({**row, "relative_path": str(rel)})
        item_values["category"] = category
        blocked_actions = {
            "protected": ("content_protected", "report.author_organize.reason_content_protected"),
            "mixed": ("mixed", "report.author_organize.reason_mixed"),
            "unknown": ("unknown", "report.author_organize.reason_unknown"),
        }
        if category in blocked_actions:
            action, reason_key = blocked_actions[category]
            item_values.update(action=action, reason=tr(reason_key))
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        destination_root = _author_organize_destination_root_for_category(root, rel, source_key, category)
        if destination_root is None:
            item_values.update(action="unhandled", reason=tr("report.author_organize.reason_unhandled"))
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        destination_dir = destination_root / _author_folder_name(row.get("author", ""))
        destination = destination_dir / _author_zipmod_file_name(source_path.name)
        item_values["destination_root"] = str(destination_root)
        if _path_key(source_path) == _path_key(destination):
            item_values.update(
                action="existing",
                reason=tr("report.author_organize.reason_existing"),
                destination_path=str(destination),
            )
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        digest = str(row.get("sha256") or "").strip().lower()
        occupied_key = (source_key, _path_key(destination_dir), digest)
        same_hash_paths = occupied.get(occupied_key, {}) if digest else {}
        other_hash_path = next(
            (
                actual_path
                for path_key, actual_path in same_hash_paths.items()
                if path_key != _path_key(source_path)
            ),
            "",
        )
        if other_hash_path:
            item_values.update(
                action="duplicate",
                reason=tr("report.author_organize.reason_duplicate"),
                destination_path=other_hash_path,
            )
            preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
            continue
        planned_destination = _unique_move_destination(destination)
        item_values.update(
            action="move",
            reason=tr("report.author_organize.reason_move"),
            destination_path=str(planned_destination),
        )
        preview.items.append(ZipmodAuthorOrganizePlanItem(**item_values))
        if digest:
            occupied.setdefault(occupied_key, {})[_path_key(planned_destination)] = str(planned_destination)
    return preview


def organize_zipmods_by_author_from_global_index(
    *,
    source_keys: Iterable[str] = AUTHOR_ORGANIZE_SOURCE_KEYS,
    protected_paths: Iterable[Mapping[str, object]] = (),
    protect_sideloader_modpack: bool = True,
    protect_compatibility_directories: bool = True,
    plan: ZipmodAuthorOrganizePreview | None = None,
    cache_path: str | Path | None = None,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> ZipmodAuthorOrganizeResult:
    """Move indexed zipmods into OnionProtocol Modpack category/author folders.

    The operation uses the persisted global index as its source of truth, then
    updates global-index paths for moved files so follow-up lookups still work
    without forcing a full rescan.
    """
    if plan is None:
        plan = analyze_zipmods_by_author_organization(
            source_keys=source_keys,
            protected_paths=protected_paths,
            protect_sideloader_modpack=protect_sideloader_modpack,
            protect_compatibility_directories=protect_compatibility_directories,
            cache_path=cache_path,
            progress_callback=progress_callback,
        )
    result = ZipmodAuthorOrganizeResult(scanned=plan.scanned)
    if plan.cancelled:
        result.warnings.append(tr("report.organize_zipmods_by_author_from_global_index.text_90871f4bcf"))
        return result
    conn = _connect(cache_path)
    try:
        destination_roots: set[str] = set()
        index_updates: list[tuple] = []
        updated_source_keys: set[str] = set()
        deleted_source_keys: set[str] = set()
        updated_at = time.time()
        progress = _make_progress_emitter(progress_callback)
        for index, planned in enumerate(plan.items, 1):
            row = planned.row
            source_key = row["source_key"]
            root_text = row["source_root"]
            source_path = Path(row["path"])
            root = Path(root_text) if root_text else Path(row["path"]).parent
            indexed_row = str(row.get("indexed", "1") or "1") == "1"
            if progress(index, len(plan.items), tr("report.organize_zipmods_by_author_from_global_index.text_97aa0d74bf", value1=row.get('source_label') or source_key, value2=source_path)) is False:
                result.warnings.append(tr("report.organize_zipmods_by_author_from_global_index.text_90871f4bcf"))
                break

            if not source_path.exists() or not source_path.is_file():
                result.skipped_missing += 1
                continue

            try:
                rel = source_path.relative_to(root)
            except Exception:
                result.skipped_outside_root += 1
                continue

            if planned.action == "hard_protected":
                result.skipped_excluded += 1
                result.skipped_hard_protected += 1
                continue
            if planned.action == "sideloader_protected":
                result.skipped_excluded += 1
                result.skipped_sideloader_protected += 1
                continue
            if planned.action == "compatibility_protected":
                result.skipped_excluded += 1
                result.skipped_compatibility_protected += 1
                continue
            if planned.action == "user_protected":
                result.skipped_excluded += 1
                result.skipped_user_protected += 1
                continue
            if planned.action == "content_protected":
                result.skipped_protected += 1
                continue
            if planned.action == "mixed":
                result.skipped_mixed += 1
                continue
            if planned.action == "unknown":
                result.skipped_unknown += 1
                continue
            if planned.action == "unhandled":
                result.skipped_unhandled += 1
                continue
            if planned.action == "existing":
                result.skipped_existing += 1
                continue

            category = planned.category
            author_folder = _author_folder_name(row.get("author", ""))
            destination_root = _author_organize_destination_root_for_category(
                root,
                rel,
                source_key,
                category,
            )
            if destination_root is None:
                result.skipped_unhandled += 1
                continue
            destination_dir = destination_root / author_folder
            destination = destination_dir / _author_zipmod_file_name(source_path.name)
            duplicate_by_hash = _same_sha256_file_in_dir(source_path, destination_dir, row.get("sha256", ""))
            if duplicate_by_hash is not None:
                source_is_destination = _path_key(source_path) == _path_key(destination)
                keep_current = source_is_destination and str(source_path).casefold() <= str(duplicate_by_hash).casefold()
                destination_roots.add(str(destination_root))
                if keep_current:
                    result.skipped_existing += 1
                    continue
                try:
                    _recycle_duplicate_file(source_path)
                    removed_rows = _remove_global_index_path(conn, source_key, source_path, root)
                    if indexed_row or removed_rows:
                        deleted_source_keys.add(source_key)
                    result.recycled_duplicates += 1
                    continue
                except Exception as exc:
                    result.errors.append(tr("report.organize_zipmods_by_author_from_global_index.text_85cfd99c6f", value1=source_path, value2=duplicate_by_hash, value3=exc))
                    continue
            if _path_key(source_path) == _path_key(destination):
                result.skipped_existing += 1
                destination_roots.add(str(destination_root))
                continue

            try:
                destination_dir.mkdir(parents=True, exist_ok=True)
                destination = _unique_move_destination(destination)
                moved_path = Path(shutil.move(str(source_path), str(destination)))
                if indexed_row:
                    index_updates.extend(_global_index_path_update_rows(conn, source_key, source_path, moved_path, root, updated_at))
                    updated_source_keys.add(source_key)
                else:
                    result.warnings.append(tr("report.organize_zipmods_by_author_from_global_index.text_3468e0b95e", value1=source_path.name))
                result.moved += 1
                destination_roots.add(str(destination_root))
            except Exception as exc:
                result.errors.append(f"{source_path} -> {destination} | {exc}")
        _apply_global_index_path_updates(conn, index_updates, updated_source_keys, updated_at)
        for source_key in sorted(deleted_source_keys):
            _refresh_global_source_valid_count(conn, source_key, updated_at)
        conn.commit()
        result.destination_roots = sorted(destination_roots)
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def clear_zipmod_global_index(cache_path: str | Path | None = None) -> int:
    conn = _connect(cache_path)
    try:
        total = 0
        for table in ("zipmod_global_index", "zipmod_global_sources", "zipmod_global_compatibility"):
            cur = conn.execute(f"DELETE FROM {table}")
            total += int(cur.rowcount or 0)
        conn.commit()
        return total
    finally:
        conn.close()


def clear_zipmod_cache(cache_path: str | Path | None = None) -> int:
    return clear_zipmod_cache_detail(cache_path).total_count


def clear_zipmod_cache_detail(cache_path: str | Path | None = None) -> ZipmodCacheClearResult:
    with _ZIPMOD_THUMBNAIL_CACHE_LOCK:
        conn = _connect(cache_path)
        try:
            result = ZipmodCacheClearResult()
            result.manifest_cache_count = int(conn.execute("DELETE FROM zipmod_cache").rowcount or 0)
            result.global_index_count = int(conn.execute("DELETE FROM zipmod_global_index").rowcount or 0)
            result.global_source_count = int(conn.execute("DELETE FROM zipmod_global_sources").rowcount or 0)
            result.compatibility_count = int(conn.execute("DELETE FROM zipmod_global_compatibility").rowcount or 0)
            result.duplicate_deep_analysis_count = int(
                conn.execute("DELETE FROM zipmod_duplicate_deep_analysis").rowcount or 0
            )
            result.thumbnail_cache_count = int(
                conn.execute("DELETE FROM zipmod_thumbnail_cache").rowcount or 0
            )
            conn.commit()
            thumbnail_root = zipmod_thumbnail_cache_dir(cache_path)
            if thumbnail_root.is_dir():
                shutil.rmtree(thumbnail_root, ignore_errors=True)
            return result
        finally:
            conn.close()
