"""Evidence-based duplicate zipmod recommendations and recoverable archiving."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping

from .chalist_parser import ChaListEntry
from .models import ZipmodInfo
from .sideloader_cache import (
    GameProcessCheck,
    check_running_game_processes,
    clear_sideloader_zipmod_cache,
)
from .unused_mod_archive import _add_index_path, _remove_index_path
from .zipmod_cache import refresh_global_zipmod_compatibility


DUPLICATE_ARCHIVE_FOLDER_NAME = "_DuplicateArchive"
DUPLICATE_ARCHIVE_SCHEMA_VERSION = 1
ProgressCallback = Callable[[str, int, int, str], bool]
_RESTORABLE_ITEM_STATUSES = {
    "archived",
    "restore_cancelled",
    "restore_conflict",
    "restore_failed",
}


class DuplicateModArchiveError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = str(code or "archive_failed")
        self.detail = str(detail or "")
        super().__init__(self.detail or self.code)


@dataclass(frozen=True)
class DuplicateModRecommendation:
    archive_side: str = ""  # left / right / empty
    confidence: str = "none"  # exact / likely / none
    reason: str = "unavailable"


@dataclass(frozen=True)
class DuplicateModArchiveRequest:
    source_key: str
    source_label: str
    game: str
    source_root: str
    source_path: str
    relative_path: str
    file_size: int
    mtime_ns: int
    guid: str
    name: str
    version: str
    recommendation_reason: str = ""


@dataclass
class DuplicateModArchiveItem:
    source_key: str
    source_label: str
    game: str
    source_root: str
    source_path: str
    archive_path: str
    relative_path: str
    file_size: int
    mtime_ns: int
    guid: str
    name: str
    version: str
    recommendation_reason: str = ""
    sha256: str = ""
    status: str = "pending"
    error: str = ""
    archived_at: float = 0.0
    restored_at: float = 0.0


@dataclass
class DuplicateModArchiveBatch:
    batch_id: str
    repository_path: str
    created_at: float
    schema_version: int = DUPLICATE_ARCHIVE_SCHEMA_VERSION
    status: str = "pending"
    items: list[DuplicateModArchiveItem] = field(default_factory=list)
    manifest_path: str = ""
    warnings: list[str] = field(default_factory=list)
    sideloader_cache_deleted: list[str] = field(default_factory=list)
    sideloader_cache_missing: list[str] = field(default_factory=list)
    sideloader_cache_errors: list[str] = field(default_factory=list)
    sideloader_cache_skipped_reason: str = ""

    @property
    def archived_count(self) -> int:
        return sum(item.status == "archived" for item in self.items)

    @property
    def restored_count(self) -> int:
        return sum(item.status == "restored" for item in self.items)

    @property
    def total_size(self) -> int:
        return sum(max(0, int(item.file_size or 0)) for item in self.items)


def _normalise_entry_name(value: str) -> str:
    return str(value or "").replace("\\", "/").lstrip("/").casefold()


def zipmod_content_fingerprint(path: str | Path) -> str:
    """Hash uncompressed entry identities without depending on ZIP compression metadata."""
    digest = hashlib.sha256()
    with zipfile.ZipFile(Path(path), "r") as archive:
        entries = sorted(
            (
                (_normalise_entry_name(item.filename), int(item.file_size), int(item.CRC))
                for item in archive.infolist()
                if not item.is_dir()
            ),
            key=lambda item: item[0],
        )
        for name, size, crc in entries:
            digest.update(name.encode("utf-8", errors="surrogatepass"))
            digest.update(b"\0")
            digest.update(str(size).encode("ascii"))
            digest.update(b"\0")
            digest.update(f"{crc:08x}".encode("ascii"))
            digest.update(b"\n")
    return digest.hexdigest()


def chalist_signature(entries: Iterable[ChaListEntry]) -> frozenset[tuple[object, ...]]:
    def number(value: object) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return -1

    return frozenset(
        (
            number(getattr(item, "category_no", -1)),
            number(getattr(item, "id", -1)),
            str(getattr(item, "name", "") or "").strip().casefold(),
            str(getattr(item, "main_ab", "") or "").strip().casefold(),
            str(getattr(item, "main_data", "") or "").strip().casefold(),
            str(getattr(item, "thumb_ab", "") or "").strip().casefold(),
            str(getattr(item, "thumb_tex", "") or "").strip().casefold(),
        )
        for item in entries
    )


def _version_parts(value: object) -> tuple[int, ...]:
    parts = tuple(int(item) for item in re.findall(r"\d+", str(value or "")))
    return parts


def _compare_versions(left: object, right: object) -> int:
    left_parts = _version_parts(left)
    right_parts = _version_parts(right)
    if not left_parts or not right_parts:
        return 0
    width = max(len(left_parts), len(right_parts))
    left_key = left_parts + (0,) * (width - len(left_parts))
    right_key = right_parts + (0,) * (width - len(right_parts))
    return (left_key > right_key) - (left_key < right_key)


def recommend_duplicate_mod(
    left: ZipmodInfo | None,
    right: ZipmodInfo | None,
    left_chalist: Iterable[ChaListEntry] = (),
    right_chalist: Iterable[ChaListEntry] = (),
) -> DuplicateModRecommendation:
    if left is None or right is None:
        return DuplicateModRecommendation(reason="unavailable")
    if str(left.path or "").casefold() == str(right.path or "").casefold():
        return DuplicateModRecommendation(reason="same_candidate")
    if str(left.guid or "").strip().casefold() != str(right.guid or "").strip().casefold():
        return DuplicateModRecommendation(reason="different_guid")

    try:
        left_fingerprint = zipmod_content_fingerprint(left.path)
        right_fingerprint = zipmod_content_fingerprint(right.path)
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile):
        return DuplicateModRecommendation(reason="content_unavailable")

    if left_fingerprint == right_fingerprint:
        left_size = max(0, int(getattr(left, "file_size", 0) or 0))
        right_size = max(0, int(getattr(right, "file_size", 0) or 0))
        if left_size != right_size:
            side = "left" if left_size > right_size else "right"
        else:
            version_order = _compare_versions(left.version, right.version)
            side = "right" if version_order >= 0 else "left"
        return DuplicateModRecommendation(side, "exact", "identical_contents")

    left_signature = chalist_signature(left_chalist)
    right_signature = chalist_signature(right_chalist)
    if left_signature and right_signature:
        if left_signature == right_signature:
            return DuplicateModRecommendation(reason="same_chalist_content_differs")
        version_order = _compare_versions(left.version, right.version)
        if version_order > 0 and right_signature < left_signature:
            return DuplicateModRecommendation("right", "likely", "older_chalist_subset")
        if version_order < 0 and left_signature < right_signature:
            return DuplicateModRecommendation("left", "likely", "older_chalist_subset")
        return DuplicateModRecommendation(reason="different_chalist")
    return DuplicateModRecommendation(reason="insufficient_evidence")


def _archive_root(repository: Path) -> Path:
    return repository / DUPLICATE_ARCHIVE_FOLDER_NAME


def _batch_manifest_path(repository: Path, batch_id: str) -> Path:
    return _archive_root(repository) / "_batches" / f"{batch_id}.json"


def _safe_source_folder(source_key: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(source_key or "source")).strip("._")
    return value or "source"


def _atomic_write_json(path: Path, payload: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _write_batch(batch: DuplicateModArchiveBatch) -> None:
    if not batch.manifest_path:
        batch.manifest_path = str(_batch_manifest_path(Path(batch.repository_path), batch.batch_id))
    _atomic_write_json(Path(batch.manifest_path), asdict(batch))


def _batch_from_path(path: Path) -> DuplicateModArchiveBatch:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    items = [DuplicateModArchiveItem(**item) for item in payload.pop("items", [])]
    batch = DuplicateModArchiveBatch(items=items, **payload)
    batch.manifest_path = str(path)
    return batch


def list_duplicate_archive_batches(repository_path: str | Path) -> list[DuplicateModArchiveBatch]:
    root = _archive_root(Path(repository_path).expanduser()) / "_batches"
    if not root.is_dir():
        return []
    batches: list[DuplicateModArchiveBatch] = []
    for path in root.glob("*.json"):
        try:
            batches.append(_batch_from_path(path))
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            continue
    return sorted(batches, key=lambda item: (item.created_at, item.batch_id), reverse=True)


def _emit(callback: ProgressCallback | None, stage: str, current: int, total: int, detail: str) -> bool:
    return True if callback is None else callback(stage, current, total, detail) is not False


def _sha256_with_progress(path: Path, callback: ProgressCallback | None) -> str:
    total = max(1, int(path.stat().st_size))
    current = 0
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
            current += len(block)
            if not _emit(callback, "hash", min(current, total), total, str(path)):
                raise DuplicateModArchiveError("cancelled")
    return digest.hexdigest()


def _validate_process_state(source_keys: Iterable[str], process_check: GameProcessCheck | None) -> GameProcessCheck | None:
    if not any(str(key or "").casefold() in {"kk_mods", "kks_mods"} for key in source_keys):
        return None
    check = process_check or check_running_game_processes()
    if not check.checked:
        raise DuplicateModArchiveError("process_check_failed", check.error)
    if check.running_processes:
        raise DuplicateModArchiveError("game_running", ", ".join(check.running_processes))
    return check


def archive_duplicate_mods(
    requests: Iterable[DuplicateModArchiveRequest],
    repository_path: str | Path,
    *,
    cache_path: str | Path | None = None,
    cache_config: Mapping[str, object] | None = None,
    process_check: GameProcessCheck | None = None,
    progress_callback: ProgressCallback | None = None,
) -> DuplicateModArchiveBatch:
    repository = Path(repository_path).expanduser().resolve(strict=False)
    if not repository.is_dir():
        raise DuplicateModArchiveError("repository_missing", str(repository))
    chosen = list(requests)
    if not chosen:
        raise DuplicateModArchiveError("nothing_selected")
    verified_process = _validate_process_state((item.source_key for item in chosen), process_check)
    batch_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    batch = DuplicateModArchiveBatch(batch_id, str(repository), time.time())

    for request in chosen:
        source = Path(request.source_path).expanduser().resolve(strict=False)
        source_root = Path(request.source_root).expanduser().resolve(strict=False)
        try:
            relative = source.relative_to(source_root)
        except ValueError as exc:
            raise DuplicateModArchiveError("outside_source", str(source)) from exc
        destination = (
            _archive_root(repository)
            / _safe_source_folder(request.source_key)
            / batch_id
            / relative
        )
        batch.items.append(
            DuplicateModArchiveItem(
                source_key=request.source_key,
                source_label=request.source_label,
                game=request.game,
                source_root=str(source_root),
                source_path=str(source),
                archive_path=str(destination),
                relative_path=str(relative),
                file_size=int(request.file_size),
                mtime_ns=int(request.mtime_ns),
                guid=request.guid,
                name=request.name,
                version=request.version,
                recommendation_reason=request.recommendation_reason,
            )
        )
    _write_batch(batch)

    total = len(batch.items)
    for index, item in enumerate(batch.items, 1):
        source = Path(item.source_path)
        destination = Path(item.archive_path)
        try:
            if not source.is_file():
                raise DuplicateModArchiveError("source_missing", str(source))
            stat = source.stat()
            if int(stat.st_size) != item.file_size or int(stat.st_mtime_ns) != item.mtime_ns:
                raise DuplicateModArchiveError("source_changed", str(source))
            item.sha256 = _sha256_with_progress(source, progress_callback)
            if not _emit(progress_callback, "move", index - 1, total, str(source)):
                raise DuplicateModArchiveError("cancelled")
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                raise DuplicateModArchiveError("destination_exists", str(destination))
            shutil.move(str(source), str(destination))
            item.status = "archived"
            item.archived_at = time.time()
            try:
                _remove_index_path(
                    item.source_key,
                    Path(item.source_root),
                    source,
                    source_label=item.source_label,
                    game=item.game,
                    cache_path=cache_path,
                )
            except Exception as exc:
                batch.warnings.append(f"index_remove:{source}:{exc}")
        except DuplicateModArchiveError as exc:
            item.status = "cancelled" if exc.code == "cancelled" else "failed"
            item.error = exc.code + (f":{exc.detail}" if exc.detail else "")
            if exc.code == "cancelled":
                batch.status = "cancelled"
        except Exception as exc:
            item.status = "failed"
            item.error = str(exc)
        _write_batch(batch)
        _emit(progress_callback, "move", index, total, item.source_path)
        if batch.status == "cancelled":
            break

    if batch.status != "cancelled":
        batch.status = "complete" if all(item.status == "archived" for item in batch.items) else "partial"
    if batch.archived_count and verified_process is not None:
        cleanup = clear_sideloader_zipmod_cache(cache_config, process_check=verified_process)
        batch.sideloader_cache_deleted = list(cleanup.deleted_paths)
        batch.sideloader_cache_missing = list(cleanup.missing_paths)
        batch.sideloader_cache_errors = list(cleanup.errors)
        batch.sideloader_cache_skipped_reason = str(cleanup.skipped_reason or "")
    if batch.archived_count:
        try:
            refresh_global_zipmod_compatibility(cache_path)
        except Exception as exc:
            batch.warnings.append(f"compatibility_refresh:{exc}")
    _write_batch(batch)
    return batch


def restore_duplicate_archive_batch(
    batch_or_path: DuplicateModArchiveBatch | str | Path,
    allowed_sources: Mapping[str, str | Path],
    *,
    cache_path: str | Path | None = None,
    cache_config: Mapping[str, object] | None = None,
    process_check: GameProcessCheck | None = None,
    progress_callback: ProgressCallback | None = None,
) -> DuplicateModArchiveBatch:
    batch = batch_or_path if isinstance(batch_or_path, DuplicateModArchiveBatch) else _batch_from_path(Path(batch_or_path))
    restorable = [item for item in batch.items if item.status in _RESTORABLE_ITEM_STATUSES]
    verified_process = _validate_process_state((item.source_key for item in restorable), process_check)
    total = len(restorable)
    cancelled_this_run = False
    for index, item in enumerate(restorable, 1):
        archived = Path(item.archive_path)
        try:
            configured_root = allowed_sources.get(item.source_key)
            if not configured_root:
                raise DuplicateModArchiveError("source_not_configured", item.source_key)
            source_root = Path(configured_root).expanduser().resolve(strict=False)
            original = Path(item.source_path).resolve(strict=False)
            try:
                original.relative_to(source_root)
            except ValueError as exc:
                raise DuplicateModArchiveError("outside_source", str(original)) from exc
            if not archived.is_file():
                raise DuplicateModArchiveError("archive_missing", str(archived))
            if item.sha256 and _sha256_with_progress(archived, progress_callback) != item.sha256:
                raise DuplicateModArchiveError("archive_hash_changed", str(archived))
            if original.exists():
                if original.is_file() and item.sha256 and _sha256_with_progress(original, progress_callback) == item.sha256:
                    item.status = "already_present"
                else:
                    item.status = "restore_conflict"
                    item.error = "restore_conflict"
                _write_batch(batch)
                continue
            if not _emit(progress_callback, "restore", index - 1, total, str(original)):
                raise DuplicateModArchiveError("cancelled")
            original.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(archived), str(original))
            item.status = "restored"
            item.restored_at = time.time()
            item.error = ""
            try:
                _add_index_path(
                    original,
                    item.source_key,
                    item.source_label,
                    item.game,
                    source_root,
                    cache_path=cache_path,
                )
            except Exception as exc:
                batch.warnings.append(f"index_add:{original}:{exc}")
        except DuplicateModArchiveError as exc:
            item.status = "restore_cancelled" if exc.code == "cancelled" else "restore_failed"
            item.error = exc.code + (f":{exc.detail}" if exc.detail else "")
            if exc.code == "cancelled":
                cancelled_this_run = True
                batch.status = "restore_cancelled"
        except Exception as exc:
            item.status = "restore_failed"
            item.error = str(exc)
        _write_batch(batch)
        _emit(progress_callback, "restore", index, total, item.source_path)
        if batch.status == "restore_cancelled":
            break

    if not cancelled_this_run:
        remaining = sum(item.status in _RESTORABLE_ITEM_STATUSES for item in batch.items)
        batch.status = "restored" if remaining == 0 else "restore_partial"
    if batch.restored_count and verified_process is not None:
        cleanup = clear_sideloader_zipmod_cache(cache_config, process_check=verified_process)
        batch.sideloader_cache_deleted = list(cleanup.deleted_paths)
        batch.sideloader_cache_missing = list(cleanup.missing_paths)
        batch.sideloader_cache_errors = list(cleanup.errors)
        batch.sideloader_cache_skipped_reason = str(cleanup.skipped_reason or "")
    if batch.restored_count:
        try:
            refresh_global_zipmod_compatibility(cache_path)
        except Exception as exc:
            batch.warnings.append(f"compatibility_refresh:{exc}")
    _write_batch(batch)
    return batch


__all__ = [
    "DUPLICATE_ARCHIVE_FOLDER_NAME",
    "DuplicateModArchiveBatch",
    "DuplicateModArchiveError",
    "DuplicateModArchiveItem",
    "DuplicateModArchiveRequest",
    "DuplicateModRecommendation",
    "archive_duplicate_mods",
    "chalist_signature",
    "list_duplicate_archive_batches",
    "recommend_duplicate_mod",
    "restore_duplicate_archive_batch",
    "zipmod_content_fingerprint",
]
