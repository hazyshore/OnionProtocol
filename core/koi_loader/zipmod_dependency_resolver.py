from __future__ import annotations


from app.i18n import tr
from dataclasses import dataclass
from pathlib import Path
from typing import Dict

from .models import DependencyResolution, ModRequirement, ZipmodInfo, ZipmodScanResult
from .zipmod_cache import guid_lookup_candidate_details
from .zipmod_preview_index import read_zipmod_chalist_entries


@dataclass(frozen=True)
class ZipmodCandidate:
    info: ZipmodInfo
    matched_guid: str
    primary_guid: str
    match_method: str


def _clean_guid(value: object) -> str:
    return str(value or "").strip().lower()


def _path_key(info: ZipmodInfo) -> str:
    raw = str(getattr(info, "path", "") or "").strip()
    if raw:
        return str(Path(raw).resolve(strict=False)).replace("\\", "/").lower()
    return f"{_clean_guid(getattr(info, 'guid', ''))}|{getattr(info, 'file_name', '')}"


def _candidate_file_is_current(info: ZipmodInfo) -> bool:
    """Reject stale persisted-index rows without walking an entire Mod root."""
    raw = str(getattr(info, "path", "") or "").strip()
    if not raw:
        return True
    try:
        stat = Path(raw).stat()
    except OSError:
        return False
    expected_size = int(getattr(info, "file_size", 0) or 0)
    return not expected_size or int(stat.st_size) == expected_size


def _as_int(value: object) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return int(text, 10)
    except Exception:
        return None


def _method_with_migration(method: str, info: ZipmodInfo, matched_guid: str) -> str:
    primary = _clean_guid(getattr(info, "guid", ""))
    matched = _clean_guid(matched_guid)
    if primary and matched and matched != primary:
        return f"{method}+migration_info" if method and method != "exact" else "migration_info"
    return method or "exact"


def _info_aliases(info: ZipmodInfo) -> set[str]:
    aliases = {_clean_guid(getattr(info, "guid", ""))}
    aliases.update(_clean_guid(item) for item in (getattr(info, "migration_guids", []) or []))
    for pair in getattr(info, "migration_pairs", []) or []:
        if isinstance(pair, dict):
            aliases.add(_clean_guid(pair.get("old_guid") or pair.get("OldGuid") or pair.get("from") or pair.get("old")))
    return {item for item in aliases if item}


def collect_zipmod_candidates(scan: ZipmodScanResult | None, raw_guid: str) -> list[ZipmodCandidate]:
    if scan is None:
        return []
    candidates: list[ZipmodCandidate] = []
    seen_paths: set[str] = set()

    def add(info: ZipmodInfo | None, matched_guid: str, method: str) -> None:
        if info is None or not _candidate_file_is_current(info):
            return
        key = _path_key(info)
        if key in seen_paths:
            return
        seen_paths.add(key)
        primary = _clean_guid(getattr(info, "guid", "")) or _clean_guid(matched_guid)
        candidates.append(
            ZipmodCandidate(
                info=info,
                matched_guid=_clean_guid(matched_guid),
                primary_guid=primary,
                match_method=_method_with_migration(method, info, matched_guid),
            )
        )

    index = getattr(scan, "index", {}) or {}
    candidate_details = guid_lookup_candidate_details(raw_guid)
    for candidate_guid, method in candidate_details:
        add(index.get(candidate_guid), candidate_guid, method)

    duplicates = list(getattr(scan, "duplicates", []) or [])
    for info in duplicates:
        aliases = _info_aliases(info)
        for candidate_guid, method in candidate_details:
            if candidate_guid in aliases:
                add(info, candidate_guid, method)
                break
    return candidates


class ZipmodDependencyResolver:
    def __init__(self) -> None:
        self._chalist_cache: Dict[str, tuple[list[object], str]] = {}

    def _entries_for(self, info: ZipmodInfo) -> tuple[list[object], str]:
        key = _path_key(info)
        if key in self._chalist_cache:
            return self._chalist_cache[key]
        try:
            entries = list(read_zipmod_chalist_entries(info))
            result = (entries, "")
        except Exception as exc:
            result = ([], str(exc))
        self._chalist_cache[key] = result
        return result

    def resolve(
        self,
        scan: ZipmodScanResult | None,
        req: ModRequirement,
        *,
        source: str,
        confirmed_status: str,
        allow_guid_only_installed: bool = False,
        skip_structured_validation: bool = False,
    ) -> DependencyResolution:
        req_guid = _clean_guid(getattr(req, "guid", ""))
        candidates = collect_zipmod_candidates(scan, req_guid)
        if not candidates:
            return DependencyResolution(
                guid=req_guid,
                status="not_found",
                source="none",
                validation_status="not_found",
                diagnostic=tr("report.resolve.text_cb2abcea06"),
            )
        if skip_structured_validation:
            first = candidates[0]
            return self._resolution_from_candidate(
                first,
                req_guid=req_guid,
                status=confirmed_status,
                source=source,
                confidence="guid_only",
                validation_status="guid_only",
                candidate_count=len(candidates),
                diagnostic=tr("report.resolve.text_ce588db897"),
            )
        if len(candidates) == 1:
            first = candidates[0]
            return self._resolution_from_candidate(
                first,
                req_guid=req_guid,
                status=confirmed_status,
                source=source,
                confidence="guid_only",
                validation_status="unique_guid",
                candidate_count=1,
                diagnostic=tr("report.resolve.text_10b5c50998"),
            )

        req_category = _as_int(getattr(req, "category", ""))
        req_slot = _as_int(getattr(req, "slot", ""))
        has_structured_key = req_category is not None and req_slot is not None
        if not has_structured_key:
            first = candidates[0]
            status = "installed" if allow_guid_only_installed else "guid_only"
            diagnostic = tr("report.resolve.text_5622877c2f")
            if status == "installed":
                diagnostic = tr("report.resolve.text_eda2550d45")
            return self._resolution_from_candidate(
                first,
                req_guid=req_guid,
                status=status,
                source=source if status == "installed" else "none",
                confidence="guid_only",
                validation_status="guid_only",
                candidate_count=len(candidates),
                diagnostic=diagnostic,
            )

        read_errors: list[str] = []
        saw_chalist = False
        for candidate in candidates:
            entries, error = self._entries_for(candidate.info)
            if error:
                read_errors.append(f"{getattr(candidate.info, 'file_name', '')}: {error}")
                continue
            if entries:
                saw_chalist = True
            for entry in entries:
                if int(getattr(entry, "category_no", -1)) == req_category and int(getattr(entry, "id", -1)) == req_slot:
                    return self._resolution_from_candidate(
                        candidate,
                        req_guid=req_guid,
                        status=confirmed_status,
                        source=source,
                        confidence="category_slot",
                        validation_status="confirmed",
                        candidate_count=len(candidates),
                        confirmed_category=str(req_category),
                        confirmed_slot=str(req_slot),
                        diagnostic=tr("report.resolve.text_bab02459e4", value1=req_category, value2=req_slot),
                    )

        first = candidates[0]
        if read_errors and not saw_chalist:
            diagnostic = tr("report.resolve.text_edf5c34a6a")
            status = "guid_only"
            validation_status = "unverified"
        else:
            diagnostic = tr("report.resolve.text_5e47852114", value1=req_category, value2=req_slot)
            status = "guid_only"
            validation_status = "multi_candidate_unverified"
        if read_errors:
            diagnostic = tr("report.resolve.text_0cfab9b422", value1=diagnostic, value2=read_errors[0])
        return self._resolution_from_candidate(
            first,
            req_guid=req_guid,
            status=status,
            source="none",
            confidence="guid_only",
            validation_status=validation_status,
            candidate_count=len(candidates),
            diagnostic=diagnostic,
        )

    def _resolution_from_candidate(
        self,
        candidate: ZipmodCandidate,
        *,
        req_guid: str,
        status: str,
        source: str,
        confidence: str,
        validation_status: str,
        candidate_count: int,
        confirmed_category: str = "",
        confirmed_slot: str = "",
        diagnostic: str = "",
    ) -> DependencyResolution:
        info = candidate.info
        return DependencyResolution(
            guid=req_guid,
            status=status,
            source=source,
            matched_guid=candidate.matched_guid,
            primary_guid=candidate.primary_guid,
            match_method=candidate.match_method,
            mod_name=info.name or info.file_name or candidate.primary_guid,
            relative_path=info.relative_path or "",
            path=info.path or "",
            confidence=confidence,
            validation_status=validation_status,
            candidate_count=int(candidate_count or 0),
            confirmed_category=confirmed_category,
            confirmed_slot=confirmed_slot,
            diagnostic=diagnostic,
        )
