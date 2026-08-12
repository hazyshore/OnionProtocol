from __future__ import annotations


from app.i18n import tr
import json
import os
import shutil
import time
import uuid
from concurrent.futures import (
    FIRST_COMPLETED,
    ProcessPoolExecutor,
    ThreadPoolExecutor,
    wait,
)
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

from .card_detector import detect_card
from .card_parse_limits import (
    calculate_regular_worker_runtime_limit,
    calculate_scene_worker_runtime_limit,
)
from .dependency_reader import extract_requirements_from_card
from .models import ModRequirement, ZipmodInfo, ZipmodScanResult
from .png_reader import file_sha256, read_png_payload
from .scene_data import (
    extract_scene_zipmod_requirements,
    parse_scene_zipmod_requirements_job,
)
from .sideloader_cache import clear_sideloader_zipmod_cache
from .zipmod_cache import (
    _connect,
    _path_key,
    _rebuild_index,
    _refresh_global_source_valid_count,
    _replace_global_source,
    _zipmod_info_from_manifest,
    add_zipmods_to_global_index,
    load_global_zipmod_scan,
    scan_zipmods_result_cached,
)
from .zipmod_reader import read_zipmod_manifest


ARCHIVE_FOLDER_NAME = "_UnusedArchive"
CARD_DEPENDENCY_PARSER_VERSION = 1
CONTENT_PROFILE_VERSION = 1
UNUSED_STATUS_UNREFERENCED = "unreferenced"
UNUSED_STATUS_REFERENCED = "referenced"
UNUSED_STATUS_PROTECTED = "protected"
UNUSED_STATUS_UNKNOWN = "unknown"
UNUSED_STATUS_INDEX_ERROR = "index_error"
UNUSED_CARD_TYPES = ("character", "coordinate", "scene")
UNUSED_CARD_PARSE_BATCH_SIZE = 16
UNUSED_CARD_PARSE_LARGE_BYTES = 64 * 1024 * 1024
UNUSED_CARD_PARSE_MEDIUM_BYTES = 16 * 1024 * 1024
UNUSED_CARD_PARSE_SMALL_BYTES = 4 * 1024 * 1024
UNUSED_CARD_PROCESS_TASKS_PER_CHILD = 128
UNUSED_SCENE_THREAD_FALLBACK_MAX = 4

# i18n: exclude-start - legacy persisted status labels remain readable
_LEGACY_UNUSED_STATUS_IDS = {
    "未发现引用": UNUSED_STATUS_UNREFERENCED,
    "已发现引用": UNUSED_STATUS_REFERENCED,
    "受保护": UNUSED_STATUS_PROTECTED,
    "无法判断": UNUSED_STATUS_UNKNOWN,
    "索引异常": UNUSED_STATUS_INDEX_ERROR,
}
# i18n: exclude-end
ProgressCallback = Callable[[str, int, int, int, str], bool]


def normalize_unused_mod_status(value: object) -> str:
    text = str(value or "").strip()
    return _LEGACY_UNUSED_STATUS_IDS.get(text, text)


@dataclass
class CardDependencyCacheRecord:
    path: str
    path_key: str
    file_size: int
    mtime_ns: int
    card_type: str
    parser_version: int = CARD_DEPENDENCY_PARSER_VERSION
    requirements: list[ModRequirement] = field(default_factory=list)
    parse_status: str = "ok"
    diagnostic: str = ""
    updated_at: float = 0.0


@dataclass
class ZipmodContentProfile:
    flags: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)

    @property
    def protected_flags(self) -> list[str]:
        protected = {"shader", "pose_or_animation", "uncensor_or_base", "map_or_studio"}
        return sorted(protected.intersection(self.flags))

    @property
    def is_character_custom(self) -> bool:
        return "character_custom" in self.flags


@dataclass
class UnusedModCandidate:
    source_key: str
    source_label: str
    game: str
    mods_root: str
    path: str
    relative_path: str
    file_name: str
    file_size: int
    mtime_ns: int
    guid: str
    migration_guids: list[str]
    name: str
    author: str
    content_flags: list[str]
    content_evidence: list[str]
    status: str
    reason: str

    def __post_init__(self) -> None:
        self.status = normalize_unused_mod_status(self.status)

    @property
    def selectable(self) -> bool:
        return normalize_unused_mod_status(self.status) == UNUSED_STATUS_UNREFERENCED


@dataclass
class UnusedModAnalysisSourceResult:
    source_key: str
    source_label: str
    game: str
    mods_root: str
    card_roots: list[str] = field(default_factory=list)
    scanned_cards: int = 0
    cache_hits: int = 0
    parsed_cards: int = 0
    used_guid_count: int = 0
    complete: bool = True
    cancelled: bool = False
    candidates: list[UnusedModCandidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    selected_card_types: list[str] = field(default_factory=list)


@dataclass
class UnusedModAnalysisResult:
    repository_path: str
    workers: int
    scene_workers: int = 4
    sources: list[UnusedModAnalysisSourceResult] = field(default_factory=list)
    started_at: float = 0.0
    finished_at: float = 0.0
    cancelled: bool = False
    selected_card_types: list[str] = field(default_factory=list)
    protect_sideloader_modpack: bool = True
    protected_mod_paths: list[dict[str, str]] = field(default_factory=list)

    @property
    def candidates(self) -> list[UnusedModCandidate]:
        return [item for source in self.sources for item in source.candidates]

    def status_count(self, status: str) -> int:
        expected = normalize_unused_mod_status(status)
        return sum(
            1
            for item in self.candidates
            if normalize_unused_mod_status(item.status) == expected
        )


@dataclass
class UnusedModArchiveItem:
    source_key: str
    source_label: str
    game: str
    mods_root: str
    source_path: str
    destination_path: str
    relative_path: str
    file_size: int
    mtime_ns: int
    sha256: str = ""
    status: str = "pending"
    error: str = ""
    archived_at: float = 0.0
    restored_at: float = 0.0


@dataclass
class UnusedModArchiveBatch:
    batch_id: str
    repository_path: str
    created_at: float
    status: str = "pending"
    items: list[UnusedModArchiveItem] = field(default_factory=list)
    manifest_path: str = ""
    warnings: list[str] = field(default_factory=list)
    sideloader_cache_cleanup_attempted: bool = False
    sideloader_cache_deleted: list[str] = field(default_factory=list)
    sideloader_cache_missing: list[str] = field(default_factory=list)
    sideloader_cache_errors: list[str] = field(default_factory=list)
    sideloader_cache_skipped_reason: str = ""

    @property
    def archived_count(self) -> int:
        return sum(1 for item in self.items if item.status == "archived")

    @property
    def restored_count(self) -> int:
        return sum(1 for item in self.items if item.status == "restored")

    @property
    def total_size(self) -> int:
        return sum(max(0, int(item.file_size or 0)) for item in self.items)


def _ensure_dependency_cache_schema(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS unused_mod_card_dependencies (
            path_key TEXT PRIMARY KEY,
            path TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            mtime_ns INTEGER NOT NULL,
            card_type TEXT NOT NULL,
            parser_version INTEGER NOT NULL,
            requirements_json TEXT NOT NULL DEFAULT '[]',
            parse_status TEXT NOT NULL DEFAULT 'ok',
            diagnostic TEXT NOT NULL DEFAULT '',
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_unused_mod_card_dependencies_path ON unused_mod_card_dependencies(path)")


def _requirement_from_dict(raw: dict) -> ModRequirement:
    allowed = {"guid", "source", "raw_key", "slot", "local_slot", "category", "property_name", "ext_id"}
    return ModRequirement(**{key: raw.get(key, "") for key in allowed})


def _load_dependency_cache(
    targets: Sequence[tuple[Path, str, str]],
    *,
    cache_path: str | Path | None = None,
) -> tuple[dict[str, CardDependencyCacheRecord], list[tuple[Path, str, str]]]:
    cached: dict[str, CardDependencyCacheRecord] = {}
    missing: list[tuple[Path, str, str]] = []
    conn = _connect(cache_path)
    try:
        _ensure_dependency_cache_schema(conn)
        for path, card_type, label in targets:
            try:
                stat = path.stat()
            except Exception:
                missing.append((path, card_type, label))
                continue
            key = _path_key(path)
            row = conn.execute(
                """
                SELECT path, file_size, mtime_ns, card_type, parser_version,
                       requirements_json, parse_status, diagnostic, updated_at
                FROM unused_mod_card_dependencies WHERE path_key=?
                """,
                (key,),
            ).fetchone()
            if not row:
                missing.append((path, card_type, label))
                continue
            if (
                int(row[1]) != int(stat.st_size)
                or int(row[2]) != int(stat.st_mtime_ns)
                or str(row[3]) != str(card_type)
                or int(row[4]) != CARD_DEPENDENCY_PARSER_VERSION
            ):
                missing.append((path, card_type, label))
                continue
            try:
                requirements = [_requirement_from_dict(item) for item in json.loads(row[5] or "[]")]
            except Exception:
                missing.append((path, card_type, label))
                continue
            cached[key] = CardDependencyCacheRecord(
                path=str(row[0]),
                path_key=key,
                file_size=int(row[1]),
                mtime_ns=int(row[2]),
                card_type=str(row[3]),
                parser_version=int(row[4]),
                requirements=requirements,
                parse_status=str(row[6]),
                diagnostic=str(row[7]),
                updated_at=float(row[8]),
            )
    finally:
        conn.close()
    return cached, missing


def load_cached_full_card_dependencies(
    path: str | Path,
    card_type: str,
    *,
    cache_path: str | Path | None = None,
) -> list[ModRequirement] | None:
    cached, missing = _load_dependency_cache([(Path(path), str(card_type or ""), "")], cache_path=cache_path)
    if missing:
        return None
    record = cached.get(_path_key(path))
    if record is None or record.parse_status != "ok":
        return None
    return list(record.requirements)


def load_cached_full_card_dependencies_many(
    items: Iterable[tuple[str | Path, str]],
    *,
    cache_path: str | Path | None = None,
) -> dict[str, list[ModRequirement]]:
    targets = [(Path(path), str(card_type or ""), "") for path, card_type in items]
    cached, _missing = _load_dependency_cache(targets, cache_path=cache_path)
    return {
        key: list(record.requirements)
        for key, record in cached.items()
        if record.parse_status == "ok"
    }


def _write_dependency_cache(records: Sequence[CardDependencyCacheRecord], *, cache_path: str | Path | None = None) -> None:
    if not records:
        return
    conn = _connect(cache_path)
    try:
        _ensure_dependency_cache_schema(conn)
        conn.executemany(
            """
            INSERT OR REPLACE INTO unused_mod_card_dependencies(
                path_key, path, file_size, mtime_ns, card_type, parser_version,
                requirements_json, parse_status, diagnostic, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?)
            """,
            [
                (
                    item.path_key,
                    item.path,
                    item.file_size,
                    item.mtime_ns,
                    item.card_type,
                    item.parser_version,
                    json.dumps([asdict(req) for req in item.requirements], ensure_ascii=False),
                    item.parse_status,
                    item.diagnostic,
                    item.updated_at or time.time(),
                )
                for item in records
            ],
        )
        conn.commit()
    finally:
        conn.close()


def write_full_card_dependency_cache(
    records: Sequence[CardDependencyCacheRecord],
    *,
    cache_path: str | Path | None = None,
) -> None:
    """Persist completed full-parser results for reuse by other card workflows."""
    _write_dependency_cache(records, cache_path=cache_path)


def _prune_dependency_cache(roots: Iterable[str | Path], live_keys: set[str], *, cache_path: str | Path | None = None) -> None:
    normalized_roots = [_path_key(root) for root in roots if str(root or "").strip()]
    if not normalized_roots:
        return
    conn = _connect(cache_path)
    try:
        _ensure_dependency_cache_schema(conn)
        rows = conn.execute("SELECT path_key, path FROM unused_mod_card_dependencies").fetchall()
        stale = []
        for path_key, path in rows:
            key = str(path_key)
            path_text = _path_key(path)
            under_scanned_root = any(path_text == root or path_text.startswith(root + os.sep.lower()) for root in normalized_roots)
            if under_scanned_root and key not in live_keys and not Path(path).is_file():
                stale.append((key,))
        conn.executemany("DELETE FROM unused_mod_card_dependencies WHERE path_key=?", stale)
        conn.commit()
    finally:
        conn.close()


def _parse_card_target(target: tuple[Path, str, str]) -> CardDependencyCacheRecord:
    path, card_type, _label = target
    stat = path.stat()
    try:
        requirements = (
            list(extract_scene_zipmod_requirements(path))
            if card_type == "scene"
            else list(extract_requirements_from_card(path))
        )
        status = "ok"
        diagnostic = ""
    except Exception as exc:
        requirements = []
        status = "error"
        diagnostic = str(exc)
    return CardDependencyCacheRecord(
        path=str(path),
        path_key=_path_key(path),
        file_size=int(stat.st_size),
        mtime_ns=int(stat.st_mtime_ns),
        card_type=card_type,
        requirements=requirements,
        parse_status=status,
        diagnostic=diagnostic,
        updated_at=time.time(),
    )


def _parse_regular_card_target_job(
    target: tuple[str, str, str],
) -> CardDependencyCacheRecord:
    path, card_type, label = target
    return _parse_card_target((Path(path), card_type, label))


def _parse_regular_card_target_batch(
    targets: list[tuple[str, str, str]],
) -> list[CardDependencyCacheRecord]:
    return [_parse_regular_card_target_job(target) for target in targets]


def _record_from_scene_job(
    target: tuple[Path, str, str],
    result: tuple[int, str, list[ModRequirement], float, str],
) -> CardDependencyCacheRecord:
    path, card_type, _label = target
    _index, parsed_path, requirements, _elapsed, error = result
    stat = path.stat()
    return CardDependencyCacheRecord(
        path=str(parsed_path or path),
        path_key=_path_key(path),
        file_size=int(stat.st_size),
        mtime_ns=int(stat.st_mtime_ns),
        card_type=card_type,
        requirements=list(requirements or []),
        parse_status="error" if error else "ok",
        diagnostic=str(error or ""),
        updated_at=time.time(),
    )


def _regular_parse_batches(
    targets: Sequence[tuple[Path, str, str]],
) -> list[list[tuple[str, str, str]]]:
    ordered: list[tuple[int, str, str, str]] = []
    for path, card_type, label in targets:
        try:
            size = max(0, int(path.stat().st_size))
        except Exception:
            size = 0
        ordered.append((size, str(path), card_type, label))
    ordered.sort(key=lambda item: (-item[0], item[1].casefold()))
    batches: list[list[tuple[str, str, str]]] = []
    offset = 0
    while offset < len(ordered):
        size = ordered[offset][0]
        if size >= UNUSED_CARD_PARSE_LARGE_BYTES:
            batch_size = 1
        elif size >= UNUSED_CARD_PARSE_MEDIUM_BYTES:
            batch_size = 2
        elif size >= UNUSED_CARD_PARSE_SMALL_BYTES:
            batch_size = 4
        else:
            batch_size = UNUSED_CARD_PARSE_BATCH_SIZE
        selected = ordered[offset : offset + batch_size]
        batches.append([(path, card_type, label) for _size, path, card_type, label in selected])
        offset += len(selected)
    return batches


def _scene_extra_size(path: Path) -> int:
    try:
        payload = read_png_payload(path, keep_png_bytes=False, extra_read_limit=0)
        return max(0, int(getattr(payload, "extra_size", 0) or 0))
    except Exception:
        return 0


def _create_unused_card_process_executor(max_workers: int):
    try:
        return ProcessPoolExecutor(
            max_workers=max(1, int(max_workers)),
            max_tasks_per_child=UNUSED_CARD_PROCESS_TASKS_PER_CHILD,
        )
    except TypeError:
        return ProcessPoolExecutor(max_workers=max(1, int(max_workers)))


def _iter_png_files(root: Path):
    if not root.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name.lower() != ".onion_resource_cache"]
        for filename in filenames:
            if filename.lower().endswith(".png"):
                yield Path(dirpath) / filename


def _detect_extra_card_type(path: Path) -> str:
    try:
        info = detect_card(path, use_optional_kkloader=False, compute_sha256=False, extract_dependencies=False)
    except Exception:
        return ""
    raw = str(getattr(info, "card_type", "") or "").lower()
    if raw == "scene":
        return "scene"
    if raw == "clothes":
        return "coordinate"
    if "character" in raw:
        return "character"
    return ""


def _collect_card_targets(
    roots: Iterable[object],
    extra_roots: Iterable[str | Path],
    source: UnusedModAnalysisSourceResult,
    *,
    selected_card_types: set[str],
) -> list[tuple[Path, str, str]]:
    targets: list[tuple[Path, str, str]] = []
    seen: set[str] = set()
    normalized: list[tuple[Path, str, str, bool]] = []
    for raw in roots or []:
        if isinstance(raw, dict):
            path = Path(str(raw.get("path") or raw.get("root") or ""))
            kind = str(raw.get("kind") or "").strip().lower()
            label = str(raw.get("label") or path)
        else:
            path = Path(str(raw or ""))
            kind = ""
            label = str(path)
        normalized.append((path, kind, label, False))
    for raw in extra_roots or []:
        path = Path(raw)
        normalized.append((path, "", tr("report.collect_card_targets.text_3fc3a44d06", value1=path), True))

    for root, kind, label, detect_type in normalized:
        if kind and kind not in selected_card_types:
            continue
        if not root.is_dir():
            source.warnings.append(tr("report.collect_card_scan_targets.text_c53176ec31", value1=root))
            continue
        source.card_roots.append(str(root))
        for path in _iter_png_files(root):
            key = _path_key(path)
            if key in seen:
                continue
            seen.add(key)
            target_kind = _detect_extra_card_type(path) if detect_type or not kind else kind
            if target_kind not in selected_card_types:
                continue
            targets.append((path, target_kind, label))
    return targets


def normalize_unused_mod_protected_paths(
    rules: Iterable[Mapping[str, object]],
) -> list[dict[str, str]]:
    """Validate and normalize user-managed Mods-relative protection rules."""
    normalized: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for raw in rules or ():
        if not isinstance(raw, Mapping):
            raise ValueError(
                tr("report.unused_archive.invalid_protected_path", value1="")
            )
        game = str(raw.get("game") or "both").strip().lower()
        if game not in {"kk", "kks", "both"}:
            raise ValueError(tr("report.unused_archive.invalid_protected_game", value1=game))
        raw_text = str(raw.get("path") or "").strip().replace("\\", "/")
        is_absolute = (
            raw_text.startswith("/")
            or raw_text.startswith("//")
            or (len(raw_text) >= 2 and raw_text[1] == ":")
        )
        text = "/".join(part.strip() for part in raw_text.split("/") if part.strip())
        parts = text.split("/") if text else []
        if (
            not text
            or is_absolute
            or any(part in {".", ".."} for part in parts)
        ):
            raise ValueError(tr("report.unused_archive.invalid_protected_path", value1=text))
        key = (game, text.casefold())
        if key in seen:
            continue
        seen.add(key)
        normalized.append({"game": game, "path": text})
    return normalized


def _matching_user_protection(
    relative_path: str,
    game: str,
    rules: Sequence[Mapping[str, str]],
) -> str:
    relative = str(relative_path or "").replace("\\", "/").strip("/")
    relative_key = relative.casefold()
    for rule in rules:
        rule_game = str(rule.get("game") or "both").casefold()
        if rule_game not in {"both", str(game or "").casefold()}:
            continue
        protected = str(rule.get("path") or "").replace("\\", "/").strip("/")
        protected_key = protected.casefold()
        if relative_key == protected_key or relative_key.startswith(protected_key + "/"):
            return protected
    return ""


def _is_sideloader_modpack_path(relative_path: str) -> bool:
    top = str(relative_path or "").replace("\\", "/").split("/", 1)[0].strip().casefold()
    return top == "sideloader modpack" or top.startswith("sideloader modpack - ")


def _all_scan_infos(scan: ZipmodScanResult) -> list[ZipmodInfo]:
    out: list[ZipmodInfo] = []
    seen: set[str] = set()
    for info in [*(scan.index or {}).values(), *(scan.duplicates or [])]:
        path = str(getattr(info, "path", "") or "")
        key = _path_key(path) if path else f"missing:{id(info)}"
        if key in seen:
            continue
        seen.add(key)
        out.append(info)
    return sorted(out, key=lambda item: str(getattr(item, "path", "") or "").lower())


def _path_protection(info: ZipmodInfo) -> tuple[list[str], list[str]]:
    rel = str(getattr(info, "relative_path", "") or getattr(info, "file_name", "") or "").replace("\\", "/")
    top = rel.split("/", 1)[0].strip().lower()
    flags: set[str] = set()
    evidence: list[str] = []

    def protect(flag: str, reason: str) -> None:
        flags.add(flag)
        if reason not in evidence:
            evidence.append(reason)

    if top in {"additionalposes"}:
        protect("pose_or_animation", tr("report.batch_report_to_text.text_c75343a74e", value1=top))
    if top in {"basisandshaders"}:
        protect("shader", tr("report.batch_report_to_text.text_c75343a74e", value1=top))
    if top == "forstudioscenesloading":
        protect("map_or_studio", tr("report.batch_report_to_text.text_c75343a74e", value1=top))
    token_map = {
        "uncensor": "uncensor_or_base",
        "animation": "pose_or_animation",
        tr("report.path_protection.text_0682db1475"): "pose_or_animation",
        "materialeditor": "shader",
        "shader": "shader",
        "extramap": "map_or_studio",
        "_maps": "map_or_studio",
        " maps": "map_or_studio",
        "fixes": "uncensor_or_base",
        "exclusive": "uncensor_or_base",
    }
    for token, flag in token_map.items():
        if token in top:
            protect(flag, tr("report.batch_report_to_text.text_c75343a74e", value1=top))
    return sorted(flags), evidence


def content_profile_for_info(info: ZipmodInfo) -> ZipmodContentProfile:
    flags = set(str(item or "") for item in getattr(info, "content_flags", []) or [] if str(item or ""))
    evidence = list(getattr(info, "content_evidence", []) or [])
    path_flags, path_evidence = _path_protection(info)
    flags.update(path_flags)
    for item in path_evidence:
        if item not in evidence:
            evidence.append(item)
    if getattr(info, "material_editor_shaders", None):
        flags.add("shader")
        if "manifest:MaterialEditor/Shader" not in evidence:
            evidence.append("manifest:MaterialEditor/Shader")
    return ZipmodContentProfile(flags=sorted(flags), evidence=evidence[:16])


def _info_aliases(info: ZipmodInfo) -> set[str]:
    values = {str(getattr(info, "guid", "") or "").strip().lower()}
    values.update(str(item or "").strip().lower() for item in getattr(info, "migration_guids", []) or [])
    return {item for item in values if item}


def _candidate_from_info(
    info: ZipmodInfo,
    source: UnusedModAnalysisSourceResult,
    used_guids: set[str],
    *,
    protected_mod_paths: Sequence[Mapping[str, str]] = (),
    protect_sideloader_modpack: bool = True,
) -> UnusedModCandidate:
    path = Path(str(getattr(info, "path", "") or ""))
    profile = content_profile_for_info(info)
    try:
        stat = path.stat()
        file_size = int(stat.st_size)
        mtime_ns = int(stat.st_mtime_ns)
    except Exception:
        file_size = int(getattr(info, "file_size", 0) or 0)
        mtime_ns = 0
    aliases = _info_aliases(info)
    relative_path = str(getattr(info, "relative_path", "") or path.name)
    user_protection = _matching_user_protection(
        relative_path,
        source.game,
        protected_mod_paths,
    )
    if not path.is_file():
        status = UNUSED_STATUS_INDEX_ERROR
        reason = tr("report.candidate_from_info.text_4d95b86bdb")
    elif user_protection:
        status = UNUSED_STATUS_PROTECTED
        reason = tr(
            "report.unused_archive.user_protected_path",
            value1=user_protection,
        )
    elif protect_sideloader_modpack and _is_sideloader_modpack_path(relative_path):
        status = UNUSED_STATUS_PROTECTED
        reason = tr("report.unused_archive.sideloader_modpack_protected")
    elif profile.protected_flags:
        status = UNUSED_STATUS_PROTECTED
        reason = tr("report.candidate_from_info.text_2aaed719c6") + "、".join(profile.protected_flags)
    elif aliases.intersection(used_guids):
        status = UNUSED_STATUS_REFERENCED
        reason = tr("report.candidate_from_info.text_716f6d8594") + sorted(aliases.intersection(used_guids))[0]
    elif not source.complete:
        status = UNUSED_STATUS_UNKNOWN
        reason = tr("report.candidate_from_info.text_5a746de46b")
    elif not profile.is_character_custom:
        status = UNUSED_STATUS_UNKNOWN
        reason = tr("report.candidate_from_info.text_047c53e70c")
    else:
        status = UNUSED_STATUS_UNREFERENCED
        reason = tr("report.unused_archive.not_referenced_in_selected_scope")
    return UnusedModCandidate(
        source_key=source.source_key,
        source_label=source.source_label,
        game=source.game,
        mods_root=source.mods_root,
        path=str(path),
        relative_path=relative_path,
        file_name=str(getattr(info, "file_name", "") or path.name),
        file_size=file_size,
        mtime_ns=mtime_ns,
        guid=str(getattr(info, "guid", "") or "").strip().lower(),
        migration_guids=list(getattr(info, "migration_guids", []) or []),
        name=str(getattr(info, "name", "") or path.stem),
        author=str(getattr(info, "author", "") or ""),
        content_flags=list(profile.flags),
        content_evidence=list(profile.evidence),
        status=status,
        reason=reason,
    )


def _emit(callback: ProgressCallback | None, stage: str, current: int, total: int, cache_hits: int, detail: str) -> bool:
    if callback is None:
        return True
    return callback(stage, int(current), int(total), int(cache_hits), str(detail or "")) is not False


def _scan_source_cards(
    source: UnusedModAnalysisSourceResult,
    targets: list[tuple[Path, str, str]],
    *,
    workers: int,
    scene_workers: int,
    cache_path: str | Path | None,
    progress_callback: ProgressCallback | None,
) -> set[str]:
    cached, pending = _load_dependency_cache(targets, cache_path=cache_path)
    source.cache_hits = len(cached)
    source.scanned_cards = len(cached)
    records = list(cached.values())
    used_guids = {
        str(req.guid or "").strip().lower()
        for record in records
        if record.parse_status == "ok"
        for req in record.requirements
        if str(req.guid or "").strip()
    }
    if any(record.parse_status != "ok" for record in records):
        source.complete = False
        source.errors.extend(
            f"{record.path} | {record.diagnostic or tr("report.scan_source_cards.text_562f56edb4")}"
            for record in records
            if record.parse_status != "ok"
        )
    total = len(targets)
    completed = len(cached)
    if not _emit(progress_callback, "cache", completed, total, source.cache_hits, source.source_label):
        source.cancelled = True
        source.complete = False
        return used_guids
    if not pending:
        return used_guids

    regular_targets = [target for target in pending if target[1] != "scene"]
    scene_targets = [target for target in pending if target[1] == "scene"]
    regular_batches = _regular_parse_batches(regular_targets)
    regular_limit = calculate_regular_worker_runtime_limit(
        workers,
        batch_count=len(regular_batches),
    )
    largest_scene_extra = max(
        (_scene_extra_size(path) for path, _kind, _label in scene_targets),
        default=0,
    )
    scene_limit = calculate_scene_worker_runtime_limit(
        scene_workers,
        largest_scene_extra_bytes=largest_scene_extra,
        scene_count=len(scene_targets),
    )
    regular_workers = max(0, int(regular_limit.actual))
    actual_scene_workers = max(0, int(scene_limit.actual))
    write_buffer: list[CardDependencyCacheRecord] = []

    completed_keys: set[str] = set()

    def accept_record(record: CardDependencyCacheRecord) -> bool:
        nonlocal completed
        key = record.path_key or _path_key(record.path)
        if key in completed_keys:
            return True
        completed_keys.add(key)
        write_buffer.append(record)
        completed += 1
        source.scanned_cards += 1
        source.parsed_cards += 1
        if record.parse_status != "ok":
            source.complete = False
            source.errors.append(
                tr(
                    "report.scan_unused_move_card_dependencies.text_e1c6bc6223",
                    value1=record.path,
                    value2=record.diagnostic,
                )
            )
        else:
            used_guids.update(
                str(req.guid or "").strip().lower()
                for req in record.requirements
                if str(req.guid or "").strip()
            )
        if len(write_buffer) >= 64:
            _write_dependency_cache(write_buffer, cache_path=cache_path)
            write_buffer.clear()
        if not _emit(
            progress_callback,
            "parse",
            completed,
            total,
            source.cache_hits,
            record.path,
        ):
            source.cancelled = True
            source.complete = False
            return False
        return True

    def error_record(target: tuple[Path, str, str], error: Exception) -> CardDependencyCacheRecord:
        path, card_type, _label = target
        try:
            stat = path.stat()
            size = int(stat.st_size)
            mtime_ns = int(stat.st_mtime_ns)
        except Exception:
            size = 0
            mtime_ns = 0
        return CardDependencyCacheRecord(
            path=str(path),
            path_key=_path_key(path),
            file_size=size,
            mtime_ns=mtime_ns,
            card_type=card_type,
            parse_status="error",
            diagnostic=str(error),
            updated_at=time.time(),
        )

    def run_scheduler(executor, *, process_mode: bool) -> bool:
        regular_pending = [
            batch
            for batch in regular_batches
            if any(_path_key(path) not in completed_keys for path, _kind, _label in batch)
        ]
        scene_pending = [
            target for target in scene_targets if _path_key(target[0]) not in completed_keys
        ]
        regular_iter = iter(regular_pending)
        scene_iter = iter(enumerate(scene_pending))
        futures: dict[object, tuple[str, object]] = {}
        regular_inflight = 0
        scene_inflight = 0
        scheduler_failed = False

        def submit_regular() -> bool:
            nonlocal regular_inflight
            try:
                batch = next(regular_iter)
            except StopIteration:
                return False
            originals = [(Path(path), kind, label) for path, kind, label in batch]
            future = executor.submit(_parse_regular_card_target_batch, batch)
            futures[future] = ("regular", originals)
            regular_inflight += 1
            return True

        def submit_scene() -> bool:
            nonlocal scene_inflight
            try:
                index, target = next(scene_iter)
            except StopIteration:
                return False
            future = executor.submit(
                parse_scene_zipmod_requirements_job,
                (index, str(target[0])),
            )
            futures[future] = ("scene", target)
            scene_inflight += 1
            return True

        try:
            while regular_inflight < regular_workers and submit_regular():
                pass
            while scene_inflight < actual_scene_workers and submit_scene():
                pass
            while futures and not source.cancelled:
                done, _waiting = wait(
                    set(futures), timeout=0.1, return_when=FIRST_COMPLETED
                )
                if not done:
                    continue
                for future in done:
                    kind, payload = futures.pop(future)
                    try:
                        if kind == "regular":
                            regular_inflight -= 1
                            records = list(future.result())
                        else:
                            scene_inflight -= 1
                            target = payload
                            records = [_record_from_scene_job(target, future.result())]
                    except Exception as exc:
                        if process_mode:
                            scheduler_failed = True
                            break
                        originals = payload if kind == "regular" else [payload]
                        records = [error_record(target, exc) for target in originals]
                    for record in records:
                        if not accept_record(record):
                            break
                    if source.cancelled or scheduler_failed:
                        break
                    if kind == "regular":
                        while regular_inflight < regular_workers and submit_regular():
                            pass
                    else:
                        while scene_inflight < actual_scene_workers and submit_scene():
                            pass
                if scheduler_failed:
                    break
        except Exception:
            scheduler_failed = process_mode
            if not process_mode:
                raise
        finally:
            if source.cancelled or scheduler_failed:
                for future in futures:
                    future.cancel()
        return scheduler_failed

    process_failed = False
    pool_workers = max(regular_workers, actual_scene_workers, 1)
    use_processes = len(pending) >= 8 and pool_workers > 1
    if use_processes:
        executor = None
        try:
            executor = _create_unused_card_process_executor(pool_workers)
            process_failed = run_scheduler(executor, process_mode=True)
        except Exception:
            process_failed = True
        finally:
            if executor is not None:
                executor.shutdown(
                    wait=not (source.cancelled or process_failed),
                    cancel_futures=source.cancelled or process_failed,
                )

    remaining = [target for target in pending if _path_key(target[0]) not in completed_keys]
    if remaining and not source.cancelled:
        thread_regular = min(max(1, workers), len(regular_targets) or 1)
        thread_scene = min(
            max(1, actual_scene_workers), UNUSED_SCENE_THREAD_FALLBACK_MAX
        )
        thread_workers = max(thread_regular, thread_scene, 1)
        executor = ThreadPoolExecutor(
            max_workers=thread_workers,
            thread_name_prefix="unused-mod-card",
        )
        try:
            process_failed = run_scheduler(executor, process_mode=False)
        finally:
            executor.shutdown(
                wait=not source.cancelled,
                cancel_futures=source.cancelled,
            )

    if write_buffer:
        _write_dependency_cache(write_buffer, cache_path=cache_path)
    return used_guids


def analyze_unused_zipmods(
    sources: Iterable[dict[str, object]],
    repository_path: str | Path,
    *,
    extra_card_roots: Iterable[str | Path] = (),
    protected_mod_paths: Iterable[Mapping[str, object]] = (),
    protect_sideloader_modpack: bool = True,
    selected_card_types: Iterable[str] = UNUSED_CARD_TYPES,
    workers: int = 3,
    scene_workers: int = 4,
    cache_path: str | Path | None = None,
    progress_callback: ProgressCallback | None = None,
) -> UnusedModAnalysisResult:
    repository = Path(repository_path).expanduser()
    if not repository.is_dir():
        raise ValueError(tr("report.move_unused_zipmods_to_repository.text_c49eee8bdd", value1=repository))
    workers = max(1, min(16, int(workers or 3)))
    scene_workers = max(1, min(16, int(scene_workers or 4)))
    selected_type_set = {
        str(item or "").strip().lower()
        for item in selected_card_types or ()
        if str(item or "").strip().lower() in UNUSED_CARD_TYPES
    }
    if not selected_type_set:
        raise ValueError(tr("report.unused_archive.select_card_type_required"))
    selected_types = [item for item in UNUSED_CARD_TYPES if item in selected_type_set]
    normalized_protected_paths = normalize_unused_mod_protected_paths(protected_mod_paths)
    result = UnusedModAnalysisResult(
        repository_path=str(repository),
        workers=workers,
        scene_workers=scene_workers,
        started_at=time.time(),
        selected_card_types=selected_types,
        protect_sideloader_modpack=bool(protect_sideloader_modpack),
        protected_mod_paths=normalized_protected_paths,
    )
    extra_by_game: dict[str, list[str | Path]] = {"kk": [], "kks": []}
    shared_extra: list[str | Path] = []
    for raw_extra in extra_card_roots or []:
        if isinstance(raw_extra, dict):
            game_key = str(raw_extra.get("game") or "").strip().lower()
            extra_path = raw_extra.get("path") or raw_extra.get("root") or ""
            if game_key in extra_by_game and str(extra_path or "").strip():
                extra_by_game[game_key].append(extra_path)
        elif str(raw_extra or "").strip():
            shared_extra.append(raw_extra)
    for raw in sources or []:
        source = UnusedModAnalysisSourceResult(
            source_key=str(raw.get("source_key") or "").strip(),
            source_label=str(raw.get("source_label") or raw.get("source_key") or "Mods").strip(),
            game=str(raw.get("game") or "").strip().lower(),
            mods_root=str(raw.get("mods_root") or raw.get("root") or "").strip(),
            selected_card_types=list(selected_types),
        )
        result.sources.append(source)
        root = Path(source.mods_root)
        if not source.source_key or not root.is_dir():
            source.complete = False
            source.errors.append(tr("report.analyze_unused_zipmods.text_06e8f847ff", value1=root))
            continue
        if (
            _path_key(root) == _path_key(repository)
            or _path_key(repository).startswith(_path_key(root) + os.sep.lower())
            or _path_key(root).startswith(_path_key(repository) + os.sep.lower())
        ):
            source.complete = False
            source.errors.append(tr("report.analyze_unused_zipmods.text_e4462ac207"))
            continue

        index_cancelled = False

        def index_progress(current: int, total: int, detail: str) -> bool:
            nonlocal index_cancelled
            keep_going = _emit(progress_callback, "index", current, total, 0, f"{source.source_label}\n{detail}")
            if not keep_going:
                index_cancelled = True
            return keep_going

        scan = scan_zipmods_result_cached(root, cache_path=cache_path, progress_callback=index_progress)
        if index_cancelled:
            source.complete = False
            source.cancelled = True
            result.cancelled = True
            break
        conn = _connect(cache_path)
        try:
            _replace_global_source(
                conn,
                source_key=source.source_key,
                source_label=source.source_label,
                game=source.game,
                root=root,
                result=scan,
                updated_at=time.time(),
            )
            conn.commit()
        finally:
            conn.close()

        source_extra = [*shared_extra, *extra_by_game.get(source.game, [])]
        targets = _collect_card_targets(
            raw.get("card_roots") or [],
            source_extra,
            source,
            selected_card_types=selected_type_set,
        )
        if not targets:
            source.complete = False
            source.warnings.append(tr("report.analyze_unused_zipmods.text_f97a842d26"))
        used_guids = _scan_source_cards(
            source,
            targets,
            workers=workers,
            scene_workers=scene_workers,
            cache_path=cache_path,
            progress_callback=progress_callback,
        ) if targets else set()
        source.used_guid_count = len(used_guids)
        _prune_dependency_cache(source.card_roots, {_path_key(path) for path, _kind, _label in targets}, cache_path=cache_path)
        infos = _all_scan_infos(scan)
        for index, info in enumerate(infos, 1):
            source.candidates.append(
                _candidate_from_info(
                    info,
                    source,
                    used_guids,
                    protected_mod_paths=normalized_protected_paths,
                    protect_sideloader_modpack=bool(protect_sideloader_modpack),
                )
            )
            if not _emit(progress_callback, "classify", index, len(infos), source.cache_hits, str(getattr(info, "path", "") or "")):
                source.cancelled = True
                source.complete = False
                result.cancelled = True
                break
        if source.cancelled:
            break
    result.finished_at = time.time()
    return result


def _archive_root(repository: str | Path) -> Path:
    return Path(repository) / ARCHIVE_FOLDER_NAME


def _batch_manifest_path(repository: str | Path, batch_id: str) -> Path:
    return _archive_root(repository) / "_batches" / f"{batch_id}.json"


def _write_batch(batch: UnusedModArchiveBatch) -> None:
    target = Path(batch.manifest_path or _batch_manifest_path(batch.repository_path, batch.batch_id))
    batch.manifest_path = str(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(asdict(batch), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, target)


def _batch_from_dict(raw: dict, manifest_path: Path | None = None) -> UnusedModArchiveBatch:
    items = [UnusedModArchiveItem(**item) for item in raw.get("items") or []]
    allowed = {
        "batch_id",
        "repository_path",
        "created_at",
        "status",
        "manifest_path",
        "warnings",
        "sideloader_cache_cleanup_attempted",
        "sideloader_cache_deleted",
        "sideloader_cache_missing",
        "sideloader_cache_errors",
        "sideloader_cache_skipped_reason",
    }
    values = {key: raw.get(key) for key in allowed if key in raw}
    batch = UnusedModArchiveBatch(items=items, **values)
    if manifest_path is not None:
        batch.manifest_path = str(manifest_path)
    return batch


def list_unused_archive_batches(repository_path: str | Path) -> list[UnusedModArchiveBatch]:
    folder = _archive_root(repository_path) / "_batches"
    if not folder.is_dir():
        return []
    batches: list[UnusedModArchiveBatch] = []
    for path in folder.glob("*.json"):
        try:
            batches.append(_batch_from_dict(json.loads(path.read_text(encoding="utf-8")), path))
        except Exception:
            continue
    return sorted(batches, key=lambda item: item.created_at, reverse=True)


def _clear_sideloader_cache_after_move(
    batch: UnusedModArchiveBatch,
    cache_config: Mapping[str, object] | None,
    moved_count: int,
) -> None:
    """Clear Sideloader's complete cache after a successful file move."""
    if cache_config is None or moved_count <= 0:
        return
    batch.sideloader_cache_cleanup_attempted = True
    try:
        cleanup = clear_sideloader_zipmod_cache(cache_config)
    except Exception as exc:
        batch.sideloader_cache_errors.append(str(exc))
        return
    batch.sideloader_cache_deleted = list(cleanup.deleted_paths)
    batch.sideloader_cache_missing = list(cleanup.missing_paths)
    batch.sideloader_cache_errors = list(cleanup.errors)
    batch.sideloader_cache_skipped_reason = str(cleanup.skipped_reason or "")


def _remove_index_path(
    source_key: str,
    root: Path,
    path: Path,
    *,
    source_label: str = "",
    game: str = "",
    cache_path: str | Path | None = None,
) -> None:
    existing = load_global_zipmod_scan(source_key, root, cache_path=cache_path)
    if existing is not None:
        removed_key = _path_key(path)
        rebuilt = ZipmodScanResult(
            root=str(root),
            warnings=[item for item in existing.warnings if not str(item).startswith(tr("report.remove_index_path.text_d3d148c54b"))],
            bad_files=list(existing.bad_files),
        )
        seen: set[str] = set()
        for info in [*(existing.index or {}).values(), *(existing.duplicates or [])]:
            info_path_key = _path_key(getattr(info, "path", "") or "")
            if not info_path_key or info_path_key == removed_key or info_path_key in seen:
                continue
            seen.add(info_path_key)
            _rebuild_index(rebuilt, info)
        conn = _connect(cache_path)
        try:
            _replace_global_source(
                conn,
                source_key=source_key,
                source_label=source_label or source_key,
                game=game or ("repository" if source_key.startswith("mod_repository") else source_key.removesuffix("_mods")),
                root=root,
                result=rebuilt,
                updated_at=time.time(),
            )
            conn.execute("DELETE FROM zipmod_cache WHERE root=? AND path=?", (_path_key(root), removed_key))
            conn.commit()
        finally:
            conn.close()
        return
    conn = _connect(cache_path)
    try:
        conn.execute("DELETE FROM zipmod_global_index WHERE source_key=? AND path=?", (source_key, str(path)))
        conn.execute("DELETE FROM zipmod_cache WHERE root=? AND path=?", (_path_key(root), _path_key(path)))
        _refresh_global_source_valid_count(conn, source_key, time.time())
        conn.commit()
    finally:
        conn.close()


def _add_index_path(path: Path, source_key: str, source_label: str, game: str, root: Path, *, cache_path=None) -> None:
    existing = load_global_zipmod_scan(source_key, root, cache_path=cache_path)
    manifest = read_zipmod_manifest(path)
    if existing is not None and manifest and manifest.get("guid"):
        path_key = _path_key(path)
        existing.index = {
            guid: info
            for guid, info in existing.index.items()
            if _path_key(getattr(info, "path", "") or "") != path_key
        }
        existing.duplicates = [
            info for info in existing.duplicates
            if _path_key(getattr(info, "path", "") or "") != path_key
        ]
        info = _zipmod_info_from_manifest(
            path,
            root,
            str(path.relative_to(root)),
            manifest,
            with_hash=False,
        )
        _rebuild_index(existing, info)
        conn = _connect(cache_path)
        try:
            _replace_global_source(
                conn,
                source_key=source_key,
                source_label=source_label,
                game=game,
                root=root,
                result=existing,
                updated_at=time.time(),
            )
            conn.commit()
        finally:
            conn.close()
        return
    add_zipmods_to_global_index(
        [path],
        source_key=source_key,
        source_label=source_label,
        game=game,
        root=root,
        cache_path=cache_path,
    )


def archive_selected_zipmods(
    selected: Sequence[UnusedModCandidate],
    repository_path: str | Path,
    *,
    cache_path: str | Path | None = None,
    cache_config: Mapping[str, object] | None = None,
    progress_callback: ProgressCallback | None = None,
) -> UnusedModArchiveBatch:
    repository = Path(repository_path).expanduser()
    if not repository.is_dir():
        raise ValueError(tr("report.move_unused_zipmods_to_repository.text_c49eee8bdd", value1=repository))
    chosen = [item for item in selected if item.selectable]
    if not chosen:
        raise ValueError(tr("report.archive_selected_zipmods.text_4a17ac8907"))
    batch_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    batch = UnusedModArchiveBatch(batch_id=batch_id, repository_path=str(repository), created_at=time.time())
    for candidate in chosen:
        game_folder = "KKS" if candidate.game.lower() == "kks" else "KK" if candidate.game.lower() == "kk" else "Other"
        destination = _archive_root(repository) / game_folder / batch_id / Path(candidate.relative_path)
        batch.items.append(
            UnusedModArchiveItem(
                source_key=candidate.source_key,
                source_label=candidate.source_label,
                game=candidate.game,
                mods_root=candidate.mods_root,
                source_path=candidate.path,
                destination_path=str(destination),
                relative_path=candidate.relative_path,
                file_size=candidate.file_size,
                mtime_ns=candidate.mtime_ns,
            )
        )
    batch.manifest_path = str(_batch_manifest_path(repository, batch_id))
    _write_batch(batch)
    total = len(batch.items)
    for index, item in enumerate(batch.items, 1):
        if not _emit(progress_callback, "archive", index - 1, total, 0, item.source_path):
            batch.status = "cancelled"
            break
        source = Path(item.source_path)
        destination = Path(item.destination_path)
        root = Path(item.mods_root)
        try:
            if not source.is_file():
                raise FileNotFoundError(tr("report.archive_selected_zipmods.text_82b719d7d2"))
            if not (source.resolve(strict=False) == root.resolve(strict=False) or root.resolve(strict=False) in source.resolve(strict=False).parents):
                raise ValueError(tr("report.archive_selected_zipmods.text_9bede9ed65"))
            relative = source.resolve(strict=False).relative_to(root.resolve(strict=False))
            game_folder = "KKS" if item.game.lower() == "kks" else "KK" if item.game.lower() == "kk" else "Other"
            destination = _archive_root(repository) / game_folder / batch.batch_id / relative
            item.relative_path = str(relative)
            item.destination_path = str(destination)
            stat = source.stat()
            if int(stat.st_size) != item.file_size or int(stat.st_mtime_ns) != item.mtime_ns:
                raise ValueError(tr("report.archive_selected_zipmods.text_6abeb69faa"))
            item.sha256 = file_sha256(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                raise FileExistsError(tr("report.archive_selected_zipmods.text_760442d5e3", value1=destination))
            moved = Path(shutil.move(str(source), str(destination)))
            item.destination_path = str(moved)
            item.status = "archived"
            item.archived_at = time.time()
        except Exception as exc:
            item.status = "failed"
            item.error = str(exc)
        if item.status == "archived":
            try:
                _remove_index_path(
                    item.source_key,
                    root,
                    source,
                    source_label=item.source_label,
                    game=item.game,
                    cache_path=cache_path,
                )
                _add_index_path(moved, "mod_repository", tr("report.build_card_resource_link_report.text_2be34e432b"), "repository", repository, cache_path=cache_path)
            except Exception as exc:
                item.error = tr("report.archive_selected_zipmods.text_a3ede68f16", value1=exc)
                batch.warnings.append(f"{moved} | {item.error}")
        _write_batch(batch)
        _emit(progress_callback, "archive", index, total, 0, item.source_path)
    if batch.status != "cancelled":
        failed = sum(1 for item in batch.items if item.status == "failed")
        batch.status = "complete" if failed == 0 else "partial"
    _clear_sideloader_cache_after_move(batch, cache_config, batch.archived_count)
    _write_batch(batch)
    return batch


def restore_unused_archive_batch(
    batch_or_path: UnusedModArchiveBatch | str | Path,
    allowed_sources: dict[str, str | Path],
    *,
    cache_path: str | Path | None = None,
    cache_config: Mapping[str, object] | None = None,
    progress_callback: ProgressCallback | None = None,
) -> UnusedModArchiveBatch:
    if isinstance(batch_or_path, UnusedModArchiveBatch):
        batch = batch_or_path
    else:
        path = Path(batch_or_path)
        batch = _batch_from_dict(json.loads(path.read_text(encoding="utf-8")), path)
    repository = Path(batch.repository_path)
    restorable = [item for item in batch.items if item.status in {"archived", "restore_failed", "restore_conflict"}]
    total = len(restorable)
    for index, item in enumerate(restorable, 1):
        if not _emit(progress_callback, "restore", index - 1, total, 0, item.destination_path):
            batch.status = "restore_cancelled"
            break
        archived = Path(item.destination_path)
        source_root_raw = allowed_sources.get(item.source_key)
        try:
            if not source_root_raw:
                raise ValueError(tr("report.restore_unused_archive_batch.text_fdb7c4da8d"))
            source_root = Path(source_root_raw).resolve(strict=False)
            original = Path(item.source_path).resolve(strict=False)
            if original != source_root and source_root not in original.parents:
                raise ValueError(tr("report.restore_unused_archive_batch.text_696cdbd5ac"))
            if not archived.is_file():
                raise FileNotFoundError(tr("report.restore_unused_archive_batch.text_e701a8b67f"))
            if item.sha256 and file_sha256(archived).lower() != item.sha256.lower():
                raise ValueError(tr("report.restore_unused_archive_batch.text_9ebb790668"))
            if original.exists():
                if item.sha256 and original.is_file() and file_sha256(original).lower() == item.sha256.lower():
                    item.status = "already_present"
                    item.error = tr("report.restore_unused_archive_batch.text_cb57ee9813")
                else:
                    item.status = "restore_conflict"
                    item.error = tr("report.restore_unused_archive_batch.text_9e0205b42d")
                _write_batch(batch)
                continue
            original.parent.mkdir(parents=True, exist_ok=True)
            moved = Path(shutil.move(str(archived), str(original)))
            item.status = "restored"
            item.restored_at = time.time()
            item.error = ""
        except Exception as exc:
            if item.status != "restore_conflict":
                item.status = "restore_failed"
            item.error = str(exc)
        if item.status == "restored":
            try:
                _remove_index_path(
                    "mod_repository",
                    repository,
                    archived,
                    source_label=tr("report.build_card_resource_link_report.text_2be34e432b"),
                    game="repository",
                    cache_path=cache_path,
                )
                _add_index_path(moved, item.source_key, item.source_label, item.game, source_root, cache_path=cache_path)
            except Exception as exc:
                item.error = tr("report.restore_unused_archive_batch.text_4c8b6d66c9", value1=exc)
                batch.warnings.append(f"{moved} | {item.error}")
        _write_batch(batch)
        _emit(progress_callback, "restore", index, total, 0, item.destination_path)
    if batch.status != "restore_cancelled":
        remaining = sum(1 for item in batch.items if item.status in {"archived", "restore_failed", "restore_conflict"})
        batch.status = "restored" if remaining == 0 else "restore_partial"
    _clear_sideloader_cache_after_move(batch, cache_config, batch.restored_count)
    _write_batch(batch)
    return batch
