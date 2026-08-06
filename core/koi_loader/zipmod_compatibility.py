"""Static compatibility checks for the global zipmod index.

The checks in this module deliberately operate on ``ZipmodScanResult`` objects
already produced by the indexer.  A compatibility report must not turn the
status button into another full Mod-folder scan.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Iterable


KNOWN_GAMES = {"kk", "kks"}
SPECIAL_FLAGS = {
    "map_or_studio",
    "pose_or_animation",
    "shader",
    "uncensor_or_base",
}


@dataclass(frozen=True)
class ZipmodCompatibilityIssue:
    code: str
    severity: str = "warning"  # critical / warning / info
    guid: str = ""
    path: str = ""
    details: str = ""


@dataclass
class ZipmodCompatibilitySourceReport:
    source_key: str = ""
    source_label: str = ""
    game: str = ""
    root: str = ""
    status: str = "unavailable"  # ok / warning / critical / unavailable
    valid_mods: int = 0
    severe_count: int = 0
    warning_count: int = 0
    game_mismatch_count: int = 0
    duplicate_guid_count: int = 0
    special_resource_count: int = 0
    issues: list[ZipmodCompatibilityIssue] = field(default_factory=list)

    @property
    def has_findings(self) -> bool:
        return bool(self.severe_count or self.warning_count or self.special_resource_count)

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["issues"] = [asdict(item) for item in self.issues]
        return payload


@dataclass
class ZipmodCompatibilityReport:
    version: int = 1
    generated_at: float = 0.0
    sources: list[ZipmodCompatibilitySourceReport] = field(default_factory=list)

    @property
    def scanned_sources(self) -> int:
        return sum(1 for item in self.sources if item.status != "unavailable")

    @property
    def unavailable_sources(self) -> int:
        return sum(1 for item in self.sources if item.status == "unavailable")

    @property
    def severe_count(self) -> int:
        return sum(item.severe_count for item in self.sources)

    @property
    def warning_count(self) -> int:
        return sum(item.warning_count for item in self.sources)

    @property
    def game_mismatch_count(self) -> int:
        return sum(item.game_mismatch_count for item in self.sources)

    @property
    def duplicate_guid_count(self) -> int:
        return sum(item.duplicate_guid_count for item in self.sources)

    @property
    def special_resource_count(self) -> int:
        return sum(item.special_resource_count for item in self.sources)

    def to_dict(self) -> dict[str, object]:
        return {
            "version": self.version,
            "generated_at": self.generated_at,
            "sources": [item.to_dict() for item in self.sources],
        }


def _normalise_game(value: object) -> str:
    text = str(value or "").strip().lower().replace("-", "").replace("_", "")
    if text in {"kk", "koikatu", "koikatsu", "koikatsupartystyle"}:
        return "kk"
    if text in {"kks", "koikatsusunshine", "sunshine"}:
        return "kks"
    return ""


def _manifest_game_tokens(value: object) -> set[str]:
    text = str(value or "").strip().lower()
    if not text:
        return set()
    tokens = {part for part in text.replace(";", ",").replace("/", ",").split(",") if part.strip()}
    result = {_normalise_game(token) for token in tokens}
    result.discard("")
    if not result:
        one = _normalise_game(text)
        if one:
            result.add(one)
    return result


def _issue(report: ZipmodCompatibilitySourceReport, item: ZipmodCompatibilityIssue) -> None:
    if len(report.issues) < 200:
        report.issues.append(item)
    if item.severity == "critical":
        report.severe_count += 1
    elif item.severity == "warning":
        report.warning_count += 1


def _unique_infos(scan: object) -> list[object]:
    """Return primary files once; migration aliases must not multiply findings."""
    values = [*getattr(scan, "index", {}).values(), *getattr(scan, "duplicates", [])]
    result: list[object] = []
    seen: set[str] = set()
    for info in values:
        key = str(getattr(info, "path", "") or "").casefold()
        if not key:
            key = f"{getattr(info, 'guid', '')}|{getattr(info, 'relative_path', '')}".casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(info)
    return result


def _source_report(source: object) -> ZipmodCompatibilitySourceReport:
    scan = getattr(source, "scan", None)
    report = ZipmodCompatibilitySourceReport(
        source_key=str(getattr(source, "source_key", "") or ""),
        source_label=str(getattr(source, "source_label", "") or ""),
        game=str(getattr(source, "game", "") or "").lower(),
        root=str(getattr(source, "root", "") or ""),
    )
    if scan is None:
        _issue(report, ZipmodCompatibilityIssue("scan_unavailable", "critical", details=str(getattr(source, "skipped_reason", "") or "")))
        report.status = "unavailable"
        return report

    infos = _unique_infos(scan)
    report.valid_mods = len(infos)
    for bad in getattr(scan, "bad_files", []) or []:
        text = str(bad or "")
        lower = text.lower()
        code = "suspicious_path" if "u+200b" in lower or "不可见" in text or "invisible" in lower else "invalid_zipmod"
        severity = "warning" if code == "suspicious_path" else "critical"
        _issue(report, ZipmodCompatibilityIssue(code, severity, path=text))

    expected_game = str(report.game or "").lower()
    expected_game = expected_game if expected_game in KNOWN_GAMES else ""
    primary_paths: dict[str, set[str]] = {}
    for info in infos:
        guid = str(getattr(info, "guid", "") or "").strip().lower()
        path = str(getattr(info, "path", "") or getattr(info, "relative_path", "") or "")
        if guid:
            primary_paths.setdefault(guid, set()).add(path.casefold())
        if expected_game:
            declared = _manifest_game_tokens(getattr(info, "game", ""))
            if declared and expected_game not in declared:
                report.game_mismatch_count += 1
                _issue(
                    report,
                    ZipmodCompatibilityIssue(
                        "game_mismatch",
                        "warning",
                        guid=guid,
                        path=path,
                        details=f"expected={expected_game};declared={','.join(sorted(declared))}",
                    ),
                )
        flags = {str(flag or "").strip().lower() for flag in getattr(info, "content_flags", []) or []}
        special = flags & SPECIAL_FLAGS
        if special:
            report.special_resource_count += 1
            _issue(
                report,
                ZipmodCompatibilityIssue(
                    "special_resource",
                    "info",
                    guid=guid,
                    path=path,
                    details=",".join(sorted(special)),
                ),
            )
        if "character_custom" in flags and special:
            _issue(
                report,
                ZipmodCompatibilityIssue(
                    "mixed_content",
                    "warning",
                    guid=guid,
                    path=path,
                    details=",".join(sorted(special | {"character_custom"})),
                ),
            )
        for csv_issue in getattr(info, "studio_csv_issues", []) or []:
            if not isinstance(csv_issue, dict):
                continue
            csv_path = str(csv_issue.get("path") or "").strip()
            line = int(csv_issue.get("line") or 0)
            actual = int(csv_issue.get("actual_columns") or 0)
            expected = int(csv_issue.get("expected_columns") or 0)
            bad_rows = int(csv_issue.get("bad_row_count") or 0)
            kind = str(csv_issue.get("kind") or "format_error")
            details = str(csv_issue.get("details") or "").strip()
            if kind == "short_row":
                details = (
                    f"csv={csv_path}; line={line}; columns={actual}; "
                    f"expected>={expected}; bad_rows={bad_rows}"
                )
            elif kind == "short_header":
                details = f"csv={csv_path}; line={line}; columns={actual}; expected>={expected}"
            elif kind == "empty_file":
                details = f"csv={csv_path}; file has no rows"
            else:
                details = f"csv={csv_path}; line={line}; {details or kind}"
            _issue(
                report,
                ZipmodCompatibilityIssue(
                    "studio_csv_invalid",
                    "critical",
                    guid=guid,
                    path=path,
                    details=details,
                ),
            )

    duplicate_groups = 0
    for guid, paths in primary_paths.items():
        if len(paths) > 1:
            duplicate_groups += 1
            _issue(report, ZipmodCompatibilityIssue("duplicate_guid", "warning", guid=guid, details=f"versions={len(paths)}"))
    report.duplicate_guid_count = duplicate_groups
    if report.severe_count:
        report.status = "critical"
    elif report.warning_count:
        report.status = "warning"
    else:
        report.status = "ok"
    return report


def analyze_zipmod_compatibility(sources: Iterable[object], *, generated_at: float = 0.0) -> ZipmodCompatibilityReport:
    """Analyze already-indexed sources without touching the filesystem."""
    return ZipmodCompatibilityReport(
        generated_at=float(generated_at or 0.0),
        sources=[_source_report(source) for source in sources or []],
    )


def compatibility_report_from_dict(payload: object) -> ZipmodCompatibilitySourceReport | None:
    if not isinstance(payload, dict):
        return None
    try:
        issues = [ZipmodCompatibilityIssue(**item) for item in payload.get("issues", []) if isinstance(item, dict)]
        values = {key: payload.get(key) for key in ZipmodCompatibilitySourceReport.__dataclass_fields__ if key != "issues"}
        return ZipmodCompatibilitySourceReport(issues=issues, **values)
    except (TypeError, ValueError):
        return None


def compatibility_status_label(status: str) -> str:
    return {
        "ok": "ok",
        "warning": "warning",
        "critical": "critical",
        "unavailable": "unavailable",
    }.get(str(status or ""), "unavailable")
