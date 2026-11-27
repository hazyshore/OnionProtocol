"""On-demand logical-content analysis for duplicate zipmods."""

from __future__ import annotations

import gc
import hashlib
import importlib.util
import json
import tempfile
import time
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Callable, Mapping
from xml.etree import ElementTree

from .zipmod_cache import (
    load_zipmod_duplicate_deep_analysis,
    save_zipmod_duplicate_deep_analysis,
)


DUPLICATE_DEEP_ANALYZER_VERSION = 1
MAX_DEEP_BUNDLE_SIZE = 2 * 1024 * 1024 * 1024
MAX_NORMALIZED_TEXT_OR_IMAGE_SIZE = 256 * 1024 * 1024
ProgressCallback = Callable[[str, int, int, str], bool]

_UNITY_BUNDLE_SUFFIXES = {".ab", ".assetbundle", ".bundle", ".unity3d"}
_IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tga", ".webp"}
_TEXT_SUFFIXES = {".bytes", ".csv", ".ini", ".md", ".txt"}


class DuplicateModDeepAnalysisError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = str(code or "analysis_failed")
        self.detail = str(detail or "")
        super().__init__(self.detail or self.code)


@dataclass(frozen=True)
class DuplicateModDeepEntryFingerprint:
    name: str
    kind: str
    fingerprint: str
    uncompressed_size: int = 0
    object_count: int = 0
    type_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class DuplicateModDeepFileResult:
    path: str
    file_size: int
    mtime_ns: int
    analyzer_version: int
    logical_fingerprint: str
    total_entries: int
    total_uncompressed_size: int
    unity_bundle_count: int
    unity_object_count: int
    type_counts: dict[str, int]
    entries: tuple[DuplicateModDeepEntryFingerprint, ...]
    elapsed_seconds: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "DuplicateModDeepFileResult":
        entries = tuple(
            DuplicateModDeepEntryFingerprint(
                name=str(item.get("name") or ""),
                kind=str(item.get("kind") or "raw"),
                fingerprint=str(item.get("fingerprint") or ""),
                uncompressed_size=int(item.get("uncompressed_size") or 0),
                object_count=int(item.get("object_count") or 0),
                type_counts={
                    str(key): int(value or 0)
                    for key, value in dict(item.get("type_counts") or {}).items()
                },
            )
            for raw in list(payload.get("entries") or [])
            if isinstance(raw, Mapping)
            for item in (raw,)
        )
        return cls(
            path=str(payload.get("path") or ""),
            file_size=int(payload.get("file_size") or 0),
            mtime_ns=int(payload.get("mtime_ns") or 0),
            analyzer_version=int(payload.get("analyzer_version") or 0),
            logical_fingerprint=str(payload.get("logical_fingerprint") or ""),
            total_entries=int(payload.get("total_entries") or 0),
            total_uncompressed_size=int(payload.get("total_uncompressed_size") or 0),
            unity_bundle_count=int(payload.get("unity_bundle_count") or 0),
            unity_object_count=int(payload.get("unity_object_count") or 0),
            type_counts={
                str(key): int(value or 0)
                for key, value in dict(payload.get("type_counts") or {}).items()
            },
            entries=entries,
            elapsed_seconds=float(payload.get("elapsed_seconds") or 0.0),
        )


@dataclass(frozen=True)
class DuplicateModDeepAnalysisResult:
    outcome: str  # logically_identical / different
    archive_side: str
    confidence: str
    reason: str
    left: DuplicateModDeepFileResult
    right: DuplicateModDeepFileResult
    left_cache_hit: bool = False
    right_cache_hit: bool = False
    matching_entry_count: int = 0
    different_entry_count: int = 0
    left_only_entry_count: int = 0
    right_only_entry_count: int = 0
    elapsed_seconds: float = 0.0


def _emit(
    callback: ProgressCallback | None,
    stage: str,
    current: int,
    total: int,
    detail: str,
) -> None:
    if callback is not None and callback(stage, current, total, detail) is False:
        raise DuplicateModDeepAnalysisError("cancelled")


def _entry_name(value: str) -> str:
    return str(value or "").replace("\\", "/").lstrip("/").casefold()


def _is_unity_bundle_entry(name: str) -> bool:
    normalized = _entry_name(name)
    suffix = Path(normalized).suffix
    if suffix in _UNITY_BUNDLE_SUFFIXES:
        return True
    if suffix or not normalized.startswith("abdata/"):
        return False
    return not normalized.endswith("/")


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical_xml_node(node: ElementTree.Element) -> tuple[object, ...]:
    return (
        str(node.tag),
        tuple(sorted((str(key), str(value)) for key, value in node.attrib.items())),
        str(node.text or "").strip(),
        tuple(_canonical_xml_node(child) for child in list(node)),
    )


def _fingerprint_xml(raw: bytes) -> str:
    root = ElementTree.fromstring(raw.decode("utf-8-sig", errors="strict"))
    canonical = json.dumps(
        _canonical_xml_node(root),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return _sha256_bytes(canonical)


def _fingerprint_text(raw: bytes) -> str:
    text = raw.decode("utf-8-sig", errors="strict")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return _sha256_bytes(normalized.encode("utf-8"))


def _fingerprint_json(raw: bytes) -> str:
    payload = json.loads(raw.decode("utf-8-sig", errors="strict"))
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return _sha256_bytes(canonical)


def _fingerprint_image(raw: bytes) -> str:
    from PIL import Image

    with Image.open(BytesIO(raw)) as image:
        image.load()
        normalized = image.convert("RGBA")
        digest = hashlib.sha256()
        digest.update(f"{normalized.width}x{normalized.height}:RGBA\n".encode("ascii"))
        digest.update(normalized.tobytes())
        return digest.hexdigest()


def _load_unity_environment(path: Path):
    if importlib.util.find_spec("UnityPy") is None:
        raise DuplicateModDeepAnalysisError("unitypy_unavailable")
    try:
        import UnityPy  # type: ignore

        return UnityPy.load(str(path))
    except DuplicateModDeepAnalysisError:
        raise
    except Exception as exc:
        raise DuplicateModDeepAnalysisError("bundle_parse_failed", f"{path.name}: {exc}") from exc


def _object_type_name(obj: object) -> str:
    try:
        return str(getattr(getattr(obj, "type"), "name"))
    except Exception:
        return "Unknown"


def _fingerprint_unity_bundle(
    path: Path,
    callback: Callable[[int, int], None] | None = None,
) -> tuple[str, int, dict[str, int]]:
    environment = _load_unity_environment(path)
    try:
        objects = list(getattr(environment, "objects", []) or [])
        total = max(1, len(objects))
        signatures: list[tuple[int, str, int, str]] = []
        type_counts: Counter[str] = Counter()
        for index, obj in enumerate(objects, 1):
            if callback is not None and (index == 1 or index % 64 == 0 or index == total):
                callback(index, total)
            try:
                raw = bytes(obj.get_raw_data())
                path_id = int(getattr(obj, "path_id", 0) or 0)
            except DuplicateModDeepAnalysisError:
                raise
            except Exception as exc:
                raise DuplicateModDeepAnalysisError(
                    "bundle_object_read_failed",
                    f"{path.name}: {exc}",
                ) from exc
            type_name = _object_type_name(obj)
            type_counts[type_name] += 1
            signatures.append((path_id, type_name, len(raw), _sha256_bytes(raw)))

        containers: list[tuple[str, int, str]] = []
        try:
            for key, pointer in environment.container.items():
                containers.append(
                    (
                        str(key).replace("\\", "/").casefold(),
                        int(getattr(pointer, "path_id", 0) or 0),
                        _object_type_name(pointer),
                    )
                )
        except Exception as exc:
            raise DuplicateModDeepAnalysisError(
                "bundle_container_read_failed",
                f"{path.name}: {exc}",
            ) from exc

        digest = hashlib.sha256()
        for signature in sorted(signatures):
            digest.update(json.dumps(signature, separators=(",", ":")).encode("utf-8"))
            digest.update(b"\n")
        digest.update(b"--containers--\n")
        for container in sorted(containers):
            digest.update(
                json.dumps(container, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            )
            digest.update(b"\n")
        return digest.hexdigest(), len(objects), dict(sorted(type_counts.items()))
    finally:
        del environment
        gc.collect()


def _copy_zip_entry(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    destination: Path,
    progress: Callable[[float], None],
) -> None:
    total = max(1, int(info.file_size or 0))
    current = 0
    with archive.open(info, "r") as source, destination.open("wb") as target:
        while True:
            block = source.read(4 * 1024 * 1024)
            if not block:
                break
            target.write(block)
            current += len(block)
            progress(min(1.0, current / total))


def _read_zip_entry(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    progress: Callable[[float], None],
) -> bytes:
    total = max(1, int(info.file_size or 0))
    current = 0
    chunks: list[bytes] = []
    with archive.open(info, "r") as source:
        while True:
            block = source.read(4 * 1024 * 1024)
            if not block:
                break
            chunks.append(block)
            current += len(block)
            progress(min(1.0, current / total))
    return b"".join(chunks)


def _hash_zip_entry(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    progress: Callable[[float], None],
) -> str:
    total = max(1, int(info.file_size or 0))
    current = 0
    digest = hashlib.sha256()
    with archive.open(info, "r") as source:
        while True:
            block = source.read(4 * 1024 * 1024)
            if not block:
                break
            digest.update(block)
            current += len(block)
            progress(min(1.0, current / total))
    return digest.hexdigest()


def _analyze_zipmod_file(
    path: Path,
    *,
    cache_path: str | Path | None,
    progress_callback: ProgressCallback | None,
) -> DuplicateModDeepFileResult:
    target = path.expanduser().resolve(strict=False)
    try:
        initial_stat = target.stat()
    except OSError as exc:
        raise DuplicateModDeepAnalysisError("source_missing", str(target)) from exc
    started = time.monotonic()
    entries: list[DuplicateModDeepEntryFingerprint] = []
    aggregate_types: Counter[str] = Counter()
    unity_bundle_count = 0
    unity_object_count = 0

    try:
        with zipfile.ZipFile(target, "r") as archive, tempfile.TemporaryDirectory(
            prefix="onion-duplicate-analysis-"
        ) as temp_raw:
            infos = sorted(
                (info for info in archive.infolist() if not info.is_dir()),
                key=lambda item: _entry_name(item.filename),
            )
            total_entries = max(1, len(infos))
            _emit(progress_callback, "scan", 2, 100, target.name)
            for entry_index, info in enumerate(infos):
                normalized_name = _entry_name(info.filename)
                entry_start = entry_index / total_entries
                entry_width = 1.0 / total_entries

                def report_entry(fraction: float, *, stage: str = "entry") -> None:
                    percent = int((entry_start + entry_width * max(0.0, min(1.0, fraction))) * 100)
                    _emit(progress_callback, stage, percent, 100, normalized_name)

                suffix = Path(normalized_name).suffix
                object_count = 0
                type_counts: dict[str, int] = {}
                if _is_unity_bundle_entry(normalized_name):
                    if int(info.file_size or 0) > MAX_DEEP_BUNDLE_SIZE:
                        raise DuplicateModDeepAnalysisError(
                            "bundle_too_large",
                            f"{normalized_name}: {int(info.file_size or 0)}",
                        )
                    unity_bundle_count += 1
                    temp_path = Path(temp_raw) / f"bundle-{entry_index}{suffix or '.unity3d'}"
                    _copy_zip_entry(
                        archive,
                        info,
                        temp_path,
                        lambda fraction: report_entry(fraction * 0.25, stage="extract"),
                    )
                    fingerprint, object_count, type_counts = _fingerprint_unity_bundle(
                        temp_path,
                        callback=lambda current, total: report_entry(
                            0.25 + (current / max(1, total)) * 0.75,
                            stage="objects",
                        ),
                    )
                    kind = "unity_bundle"
                    unity_object_count += object_count
                    aggregate_types.update(type_counts)
                elif suffix in _IMAGE_SUFFIXES and int(info.file_size or 0) <= MAX_NORMALIZED_TEXT_OR_IMAGE_SIZE:
                    raw = _read_zip_entry(archive, info, report_entry)
                    try:
                        fingerprint = _fingerprint_image(raw)
                        kind = "image_pixels"
                    except Exception:
                        fingerprint = _sha256_bytes(raw)
                        kind = "raw_image"
                elif suffix == ".xml" and int(info.file_size or 0) <= MAX_NORMALIZED_TEXT_OR_IMAGE_SIZE:
                    raw = _read_zip_entry(archive, info, report_entry)
                    try:
                        fingerprint = _fingerprint_xml(raw)
                        kind = "xml"
                    except Exception:
                        fingerprint = _sha256_bytes(raw)
                        kind = "raw_xml"
                elif suffix == ".json" and int(info.file_size or 0) <= MAX_NORMALIZED_TEXT_OR_IMAGE_SIZE:
                    raw = _read_zip_entry(archive, info, report_entry)
                    try:
                        fingerprint = _fingerprint_json(raw)
                        kind = "json"
                    except Exception:
                        fingerprint = _sha256_bytes(raw)
                        kind = "raw_json"
                elif suffix in _TEXT_SUFFIXES and int(info.file_size or 0) <= MAX_NORMALIZED_TEXT_OR_IMAGE_SIZE:
                    raw = _read_zip_entry(archive, info, report_entry)
                    try:
                        fingerprint = _fingerprint_text(raw)
                        kind = "text"
                    except Exception:
                        fingerprint = _sha256_bytes(raw)
                        kind = "raw_text"
                else:
                    fingerprint = _hash_zip_entry(archive, info, report_entry)
                    kind = "raw"
                entries.append(
                    DuplicateModDeepEntryFingerprint(
                        name=normalized_name,
                        kind=kind,
                        fingerprint=fingerprint,
                        uncompressed_size=int(info.file_size or 0),
                        object_count=object_count,
                        type_counts=type_counts,
                    )
                )
                report_entry(1.0)
    except DuplicateModDeepAnalysisError:
        raise
    except zipfile.BadZipFile as exc:
        raise DuplicateModDeepAnalysisError("invalid_zipmod", str(target)) from exc
    except OSError as exc:
        raise DuplicateModDeepAnalysisError("analysis_io_failed", f"{target}: {exc}") from exc

    try:
        final_stat = target.stat()
    except OSError as exc:
        raise DuplicateModDeepAnalysisError("source_missing", str(target)) from exc
    if (
        int(initial_stat.st_size) != int(final_stat.st_size)
        or int(initial_stat.st_mtime_ns) != int(final_stat.st_mtime_ns)
    ):
        raise DuplicateModDeepAnalysisError("source_changed", str(target))

    digest = hashlib.sha256()
    for entry in entries:
        digest.update(
            json.dumps(
                (entry.name, entry.kind, entry.fingerprint),
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        digest.update(b"\n")
    result = DuplicateModDeepFileResult(
        path=str(target),
        file_size=int(final_stat.st_size),
        mtime_ns=int(final_stat.st_mtime_ns),
        analyzer_version=DUPLICATE_DEEP_ANALYZER_VERSION,
        logical_fingerprint=digest.hexdigest(),
        total_entries=len(entries),
        total_uncompressed_size=sum(entry.uncompressed_size for entry in entries),
        unity_bundle_count=unity_bundle_count,
        unity_object_count=unity_object_count,
        type_counts=dict(sorted(aggregate_types.items())),
        entries=tuple(entries),
        elapsed_seconds=max(0.0, time.monotonic() - started),
    )
    save_zipmod_duplicate_deep_analysis(
        target,
        file_size=result.file_size,
        mtime_ns=result.mtime_ns,
        analyzer_version=result.analyzer_version,
        payload=result.to_dict(),
        cache_path=cache_path,
    )
    return result


def _load_cached_file_result(
    path: Path,
    cache_path: str | Path | None,
) -> DuplicateModDeepFileResult | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    payload = load_zipmod_duplicate_deep_analysis(
        path,
        file_size=int(stat.st_size),
        mtime_ns=int(stat.st_mtime_ns),
        analyzer_version=DUPLICATE_DEEP_ANALYZER_VERSION,
        cache_path=cache_path,
    )
    if payload is None:
        return None
    try:
        result = DuplicateModDeepFileResult.from_dict(payload)
    except (TypeError, ValueError):
        return None
    if not result.logical_fingerprint or result.analyzer_version != DUPLICATE_DEEP_ANALYZER_VERSION:
        return None
    return result


def _build_pair_result(
    left: DuplicateModDeepFileResult,
    right: DuplicateModDeepFileResult,
    *,
    left_cache_hit: bool,
    right_cache_hit: bool,
    elapsed_seconds: float,
) -> DuplicateModDeepAnalysisResult:
    left_by_name = {entry.name: entry for entry in left.entries}
    right_by_name = {entry.name: entry for entry in right.entries}
    common = set(left_by_name) & set(right_by_name)
    matching = sum(
        left_by_name[name].kind == right_by_name[name].kind
        and left_by_name[name].fingerprint == right_by_name[name].fingerprint
        for name in common
    )
    different = len(common) - matching
    logically_identical = left.logical_fingerprint == right.logical_fingerprint
    archive_side = ""
    if logically_identical:
        left_weight = (left.file_size, left.total_uncompressed_size)
        right_weight = (right.file_size, right.total_uncompressed_size)
        archive_side = "left" if left_weight > right_weight else "right"
    return DuplicateModDeepAnalysisResult(
        outcome="logically_identical" if logically_identical else "different",
        archive_side=archive_side,
        confidence="exact" if logically_identical else "none",
        reason="deep_logically_identical" if logically_identical else "deep_fingerprint_differs",
        left=left,
        right=right,
        left_cache_hit=left_cache_hit,
        right_cache_hit=right_cache_hit,
        matching_entry_count=matching,
        different_entry_count=different,
        left_only_entry_count=len(set(left_by_name) - set(right_by_name)),
        right_only_entry_count=len(set(right_by_name) - set(left_by_name)),
        elapsed_seconds=max(0.0, elapsed_seconds),
    )


def load_cached_duplicate_mod_deep_analysis(
    left_path: str | Path,
    right_path: str | Path,
    *,
    cache_path: str | Path | None = None,
) -> DuplicateModDeepAnalysisResult | None:
    left_target = Path(left_path).expanduser().resolve(strict=False)
    right_target = Path(right_path).expanduser().resolve(strict=False)
    if str(left_target).casefold() == str(right_target).casefold():
        return None
    left = _load_cached_file_result(left_target, cache_path)
    right = _load_cached_file_result(right_target, cache_path)
    if left is None or right is None:
        return None
    return _build_pair_result(
        left,
        right,
        left_cache_hit=True,
        right_cache_hit=True,
        elapsed_seconds=0.0,
    )


def analyze_duplicate_mod_deep(
    left_path: str | Path,
    right_path: str | Path,
    *,
    cache_path: str | Path | None = None,
    force: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> DuplicateModDeepAnalysisResult:
    left_target = Path(left_path).expanduser().resolve(strict=False)
    right_target = Path(right_path).expanduser().resolve(strict=False)
    if str(left_target).casefold() == str(right_target).casefold():
        raise DuplicateModDeepAnalysisError("same_candidate", str(left_target))
    if not left_target.is_file():
        raise DuplicateModDeepAnalysisError("source_missing", str(left_target))
    if not right_target.is_file():
        raise DuplicateModDeepAnalysisError("source_missing", str(right_target))
    started = time.monotonic()
    results: list[DuplicateModDeepFileResult] = []
    cache_hits: list[bool] = []
    for side_index, (side, target) in enumerate(
        (("left", left_target), ("right", right_target))
    ):
        base = side_index * 50
        cached = None if force else _load_cached_file_result(target, cache_path)
        if cached is not None:
            _emit(progress_callback, f"{side}_cache", base + 50, 100, target.name)
            results.append(cached)
            cache_hits.append(True)
            continue

        def forward(stage: str, current: int, total: int, detail: str) -> bool:
            local_percent = int(max(0, current) * 50 / max(1, total))
            _emit(
                progress_callback,
                f"{side}_{stage}",
                min(100, base + local_percent),
                100,
                detail,
            )
            return True

        result = _analyze_zipmod_file(
            target,
            cache_path=cache_path,
            progress_callback=forward,
        )
        results.append(result)
        cache_hits.append(False)
        _emit(progress_callback, f"{side}_complete", base + 50, 100, target.name)

    return _build_pair_result(
        results[0],
        results[1],
        left_cache_hit=cache_hits[0],
        right_cache_hit=cache_hits[1],
        elapsed_seconds=time.monotonic() - started,
    )


__all__ = [
    "DUPLICATE_DEEP_ANALYZER_VERSION",
    "DuplicateModDeepAnalysisError",
    "DuplicateModDeepAnalysisResult",
    "DuplicateModDeepEntryFingerprint",
    "DuplicateModDeepFileResult",
    "analyze_duplicate_mod_deep",
    "load_cached_duplicate_mod_deep_analysis",
]
