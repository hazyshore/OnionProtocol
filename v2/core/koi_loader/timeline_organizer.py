from __future__ import annotations

import hashlib
import json
import os
import re
import string
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Literal

from .scene_timeline import SceneTimelineInfo, timeline_filename_token


DEFAULT_TIMELINE_FILENAME_TEMPLATE = (
    "{author_prefix}{base_name} ({timeline_token}){sfx_tag}{tags}"
)
MANIFEST_SCHEMA_VERSION = 1
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_INFO_SUFFIX_PATTERN = re.compile(
    r"^(?P<base>.+) \((?P<token>static|dynamic(?:;\d+m\d{1,2})?|animation|\d+m\d{1,2})\)(?P<tags>(?:\s*\[[^\]]+\])*)$",
    re.IGNORECASE,
)
_AUTHOR_PATTERN = re.compile(r"^\[(?P<author>[^\]]+)\]\s+(?P<rest>.+)$")
_TAG_PATTERN = re.compile(r"\[([^\]]+)\]")
_ALLOWED_TEMPLATE_FIELDS = {
    "author_prefix",
    "base_name",
    "timeline_token",
    "sfx_tag",
    "tags",
}


@dataclass
class TimelineRenameOptions:
    author_mode: Literal["preserve", "parent", "custom", "remove"] = "preserve"
    author: str = ""
    tag_mode: Literal["merge", "replace"] = "merge"
    tags: list[str] = field(default_factory=list)
    sfx_mode: Literal["add_only", "synchronize"] = "add_only"
    filename_template: str = DEFAULT_TIMELINE_FILENAME_TEMPLATE


@dataclass
class TimelineRenamePlanEntry:
    source: str
    target: str
    sha256: str = ""
    size: int = 0
    mtime_ns: int = 0
    classification: str = "unknown"
    status: str = "ready"
    reason: str = ""
    temp: str = ""


@dataclass
class TimelineRenamePlan:
    root: str
    options: TimelineRenameOptions = field(default_factory=TimelineRenameOptions)
    entries: list[TimelineRenamePlanEntry] = field(default_factory=list)
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    status: str = "planned"
    manifest_path: str = ""
    error: str = ""


@dataclass
class TimelineRenameResult:
    completed: list[dict[str, str]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    manifest_path: str = ""
    canceled: bool = False
    rolled_back: bool = False


class TimelineRenameCanceled(RuntimeError):
    pass


def _path_key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path))).replace("\\", "/")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _clean_tag(value: str) -> str:
    return str(value or "").strip().replace("[", "").replace("]", "")


def _validate_template(template: str) -> str:
    template = str(template or "").strip()
    if not template:
        raise ValueError("filename template is empty")
    fields = {
        field_name
        for _, field_name, _, _ in string.Formatter().parse(template)
        if field_name
    }
    unknown = fields - _ALLOWED_TEMPLATE_FIELDS
    if unknown:
        raise ValueError(f"unsupported template fields: {', '.join(sorted(unknown))}")
    if not {"base_name", "timeline_token"}.issubset(fields):
        raise ValueError("filename template must contain {base_name} and {timeline_token}")
    return template


def _parse_existing_name(stem: str) -> tuple[str, str, set[str]]:
    author = ""
    match = _AUTHOR_PATTERN.match(stem)
    rest = stem
    if match:
        author = match.group("author").strip()
        rest = match.group("rest")
    tags: set[str] = set()
    info_match = _INFO_SUFFIX_PATTERN.match(rest)
    if info_match:
        rest = info_match.group("base").rstrip()
        tags.update(_clean_tag(value) for value in _TAG_PATTERN.findall(info_match.group("tags")))
    return rest, author, {tag for tag in tags if tag}


def _author_for(source: Path, existing: str, options: TimelineRenameOptions) -> str:
    if options.author_mode == "preserve":
        return existing
    if options.author_mode == "parent":
        name = source.parent.name.strip()
        return name[1:-1].strip() if name.startswith("[") and name.endswith("]") else name
    if options.author_mode == "custom":
        return options.author.strip()
    if options.author_mode == "remove":
        return ""
    raise ValueError(f"unsupported author mode: {options.author_mode}")


def render_timeline_filename(
    source: str | Path,
    timeline: SceneTimelineInfo,
    options: TimelineRenameOptions,
) -> str:
    source = Path(source)
    if source.suffix.lower() != ".png":
        raise ValueError("only PNG scene cards can be renamed")
    if timeline.classification == "unknown":
        raise ValueError("unknown Timeline classification")
    template = _validate_template(options.filename_template)
    base_name, existing_author, existing_tags = _parse_existing_name(source.stem)
    author = _author_for(source, existing_author, options)
    if _INVALID_FILENAME_CHARS.search(author):
        raise ValueError("author contains invalid filename characters")

    configured_tags = {_clean_tag(value) for value in options.tags}
    configured_tags.discard("")
    tags = set(configured_tags) if options.tag_mode == "replace" else existing_tags | configured_tags
    detected_sfx = bool(timeline.sfx_detected)
    existing_sfx = any(tag.casefold() == "sfx" for tag in tags)
    tags = {tag for tag in tags if tag.casefold() != "sfx"}
    include_sfx = detected_sfx or (existing_sfx and options.sfx_mode == "add_only")

    sorted_tags = sorted(tags, key=lambda value: value.casefold())
    sfx_text = " [SFX]" if include_sfx else ""
    tags_text = "".join(f"[{tag}]" for tag in sorted_tags)
    if tags_text and not sfx_text:
        tags_text = " " + tags_text
    stem = template.format(
        author_prefix=f"[{author}] " if author else "",
        base_name=base_name,
        timeline_token=timeline_filename_token(timeline),
        sfx_tag=sfx_text,
        tags=tags_text,
    ).strip()
    if not stem or stem in {".", ".."}:
        raise ValueError("rendered filename is empty")
    if stem[-1:] in {" ", "."} or _INVALID_FILENAME_CHARS.search(stem):
        raise ValueError("rendered filename contains invalid characters")
    if stem.split(".", 1)[0].upper() in _RESERVED_NAMES:
        raise ValueError("rendered filename is reserved by Windows")
    filename = stem + source.suffix
    if len(filename) > 240:
        raise ValueError("rendered filename is too long")
    return filename


def build_timeline_rename_plan(
    items: Iterable[tuple[str | Path, SceneTimelineInfo]],
    *,
    root: str | Path,
    options: TimelineRenameOptions | None = None,
) -> TimelineRenamePlan:
    options = options or TimelineRenameOptions()
    _validate_template(options.filename_template)
    plan = TimelineRenamePlan(root=str(Path(root)), options=options)
    reserved: set[str] = set()
    candidates: list[TimelineRenamePlanEntry] = []
    for source_raw, timeline in items:
        source = Path(source_raw)
        entry = TimelineRenamePlanEntry(
            source=str(source),
            target=str(source),
            classification=timeline.classification,
        )
        try:
            if not source.is_file():
                raise ValueError("source file does not exist")
            filename = render_timeline_filename(source, timeline, options)
            target = source.with_name(filename)
            entry.target = str(target)
            source_key = _path_key(source)
            target_key = _path_key(target)
            if source_key == target_key and source.name == target.name:
                entry.status = "skipped"
                entry.reason = "unchanged"
            elif target_key in reserved:
                entry.status = "skipped"
                entry.reason = "duplicate target in plan"
            elif target.exists() and target_key != source_key:
                entry.status = "skipped"
                entry.reason = "target already exists"
            else:
                stat = source.stat()
                entry.size = int(stat.st_size)
                entry.mtime_ns = int(stat.st_mtime_ns)
                entry.sha256 = _sha256(source)
                reserved.add(target_key)
        except Exception as exc:
            entry.status = "skipped"
            entry.reason = str(exc)
        candidates.append(entry)
    plan.entries = candidates
    return plan


def _manifest_default_path(plan: TimelineRenamePlan) -> Path:
    created = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path(plan.root) / f"OnionProtocol_Timeline重命名记录_{created}_{plan.operation_id[:8]}.json"


def _write_manifest(plan: TimelineRenamePlan, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(plan)
    payload["schema_version"] = MANIFEST_SCHEMA_VERSION
    pending = path.with_name(f".{path.name}.{plan.operation_id[:8]}.tmp")
    pending.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(pending, path)


def load_timeline_rename_manifest(path: str | Path) -> TimelineRenamePlan:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if int(raw.get("schema_version", 0)) != MANIFEST_SCHEMA_VERSION:
        raise ValueError("unsupported Timeline rename manifest version")
    options = TimelineRenameOptions(**dict(raw.get("options") or {}))
    entries = [TimelineRenamePlanEntry(**dict(item)) for item in raw.get("entries", [])]
    return TimelineRenamePlan(
        root=str(raw.get("root") or ""),
        options=options,
        entries=entries,
        operation_id=str(raw.get("operation_id") or uuid.uuid4().hex),
        created_at=str(raw.get("created_at") or ""),
        status=str(raw.get("status") or "planned"),
        manifest_path=str(path),
        error=str(raw.get("error") or ""),
    )


def _entry_matches(path: Path, entry: TimelineRenamePlanEntry) -> bool:
    try:
        stat = path.stat()
        return int(stat.st_size) == entry.size and _sha256(path) == entry.sha256
    except Exception:
        return False


def _rollback_entries(entries: list[TimelineRenamePlanEntry]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    for entry in reversed(entries):
        source = Path(entry.source)
        target = Path(entry.target)
        temp = Path(entry.temp) if entry.temp else None
        current = None
        if temp is not None and temp.exists():
            current = temp
        elif target.exists() and _entry_matches(target, entry):
            current = target
        if current is None:
            if source.exists() and _entry_matches(source, entry):
                entry.status = "rolled_back"
                continue
            errors.append(f"cannot locate original content for {source.name}")
            continue
        if source.exists() and _path_key(source) != _path_key(current):
            errors.append(f"rollback target already exists: {source}")
            continue
        try:
            os.replace(current, source)
            entry.status = "rolled_back"
        except Exception as exc:
            errors.append(f"{source.name}: {exc}")
    return not errors, errors


def apply_timeline_rename_plan(
    plan: TimelineRenamePlan,
    *,
    manifest_path: str | Path | None = None,
    cancel_check: Callable[[], bool] | None = None,
    progress: Callable[[int, int, str], None] | None = None,
) -> TimelineRenameResult:
    result = TimelineRenameResult()
    ready = [entry for entry in plan.entries if entry.status == "ready"]
    result.skipped = [
        {"source": entry.source, "target": entry.target, "reason": entry.reason}
        for entry in plan.entries
        if entry.status != "ready"
    ]
    if not ready:
        return result
    for entry in ready:
        source = Path(entry.source)
        target = Path(entry.target)
        if not source.is_file() or not _entry_matches(source, entry):
            raise ValueError(f"source changed since preview: {source}")
        if target.exists() and _path_key(source) != _path_key(target):
            raise FileExistsError(f"target already exists: {target}")

    manifest = Path(manifest_path) if manifest_path else _manifest_default_path(plan)
    plan.manifest_path = str(manifest)
    result.manifest_path = str(manifest)
    plan.status = "prepared"
    _write_manifest(plan, manifest)
    total = len(ready) * 2
    done = 0
    try:
        plan.status = "applying"
        _write_manifest(plan, manifest)
        for index, entry in enumerate(ready):
            if cancel_check and cancel_check():
                raise TimelineRenameCanceled("operation canceled")
            source = Path(entry.source)
            temp = source.with_name(f".onion_timeline_{plan.operation_id}_{index}.tmp")
            if temp.exists():
                raise FileExistsError(f"temporary path already exists: {temp}")
            entry.temp = str(temp)
            os.replace(source, temp)
            entry.status = "staged"
            done += 1
            _write_manifest(plan, manifest)
            if progress:
                progress(done, total, source.name)
        for entry in ready:
            if cancel_check and cancel_check():
                raise TimelineRenameCanceled("operation canceled")
            temp = Path(entry.temp)
            target = Path(entry.target)
            if target.exists():
                raise FileExistsError(f"target appeared during operation: {target}")
            os.replace(temp, target)
            entry.status = "applied"
            done += 1
            _write_manifest(plan, manifest)
            result.completed.append({"source": entry.source, "target": entry.target})
            if progress:
                progress(done, total, target.name)
        plan.status = "applied"
        _write_manifest(plan, manifest)
        return result
    except Exception as exc:
        result.canceled = isinstance(exc, TimelineRenameCanceled)
        plan.error = str(exc)
        plan.status = "rolling_back"
        _write_manifest(plan, manifest)
        rolled_back, errors = _rollback_entries(ready)
        result.rolled_back = rolled_back
        result.errors = [str(exc), *errors]
        result.completed.clear()
        plan.status = "rolled_back" if rolled_back else "recovery_required"
        _write_manifest(plan, manifest)
        return result


def undo_timeline_rename_manifest(
    manifest_path: str | Path,
    *,
    cancel_check: Callable[[], bool] | None = None,
    progress: Callable[[int, int, str], None] | None = None,
) -> TimelineRenameResult:
    manifest = Path(manifest_path)
    plan = load_timeline_rename_manifest(manifest)
    result = TimelineRenameResult(manifest_path=str(manifest))
    eligible: list[TimelineRenamePlanEntry] = []
    for entry in plan.entries:
        if entry.status != "applied":
            continue
        source = Path(entry.source)
        target = Path(entry.target)
        if source.exists() and _path_key(source) != _path_key(target):
            result.skipped.append({"source": entry.source, "target": entry.target, "reason": "original path is occupied"})
        elif not target.is_file() or not _entry_matches(target, entry):
            result.skipped.append({"source": entry.source, "target": entry.target, "reason": "renamed file is missing or modified"})
        else:
            eligible.append(entry)
    if not eligible:
        return result

    total = len(eligible) * 2
    done = 0
    staged: list[TimelineRenamePlanEntry] = []
    try:
        plan.status = "undoing"
        _write_manifest(plan, manifest)
        for index, entry in enumerate(eligible):
            if cancel_check and cancel_check():
                raise TimelineRenameCanceled("undo canceled")
            target = Path(entry.target)
            temp = target.with_name(f".onion_timeline_undo_{plan.operation_id}_{index}.tmp")
            if temp.exists():
                raise FileExistsError(f"temporary path already exists: {temp}")
            os.replace(target, temp)
            entry.temp = str(temp)
            entry.status = "undo_staged"
            staged.append(entry)
            done += 1
            _write_manifest(plan, manifest)
            if progress:
                progress(done, total, target.name)
        for entry in eligible:
            source = Path(entry.source)
            if source.exists():
                raise FileExistsError(f"original path appeared during undo: {source}")
            os.replace(Path(entry.temp), source)
            entry.status = "undone"
            done += 1
            result.completed.append({"source": entry.target, "target": entry.source})
            _write_manifest(plan, manifest)
            if progress:
                progress(done, total, source.name)
        plan.status = "undone" if not result.skipped else "partially_undone"
        _write_manifest(plan, manifest)
        return result
    except Exception as exc:
        result.canceled = isinstance(exc, TimelineRenameCanceled)
        result.errors.append(str(exc))
        # Restore staged files to their post-rename targets.
        for entry in reversed(staged):
            temp = Path(entry.temp)
            target = Path(entry.target)
            if temp.exists() and not target.exists():
                try:
                    os.replace(temp, target)
                    entry.status = "applied"
                except Exception as rollback_exc:
                    result.errors.append(str(rollback_exc))
        plan.status = "applied" if len(result.errors) == 1 else "recovery_required"
        plan.error = str(exc)
        _write_manifest(plan, manifest)
        return result


def recover_timeline_rename_manifest(path: str | Path) -> TimelineRenameResult:
    manifest = Path(path)
    plan = load_timeline_rename_manifest(manifest)
    result = TimelineRenameResult(manifest_path=str(manifest))
    if plan.status not in {"prepared", "applying", "rolling_back", "recovery_required"}:
        return result
    restored, errors = _rollback_entries(plan.entries)
    result.rolled_back = restored
    result.errors = errors
    plan.status = "rolled_back" if restored else "recovery_required"
    _write_manifest(plan, manifest)
    return result


__all__ = [
    "DEFAULT_TIMELINE_FILENAME_TEMPLATE",
    "TimelineRenameOptions",
    "TimelineRenamePlan",
    "TimelineRenamePlanEntry",
    "TimelineRenameResult",
    "apply_timeline_rename_plan",
    "build_timeline_rename_plan",
    "load_timeline_rename_manifest",
    "recover_timeline_rename_manifest",
    "render_timeline_filename",
    "undo_timeline_rename_manifest",
]
