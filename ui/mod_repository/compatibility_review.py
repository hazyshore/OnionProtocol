"""Preflight review dialog for author-based Mod organization."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys
import zipfile

from app.i18n import tr

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPainterPath, QPixmap, QRegion
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableView,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from core.koi_loader.chalist_parser import ChaListEntry
from core.koi_loader.game_resource_index import game_category_label
from core.koi_loader.models import ZipmodInfo, ZipmodScanResult
from core.koi_loader.zipmod_preview_index import read_zipmod_chalist_entries
from ui.dialogs import ThemedDialog
from ui.floating_scrollbars import FloatingScrollBars
from ui.tab_utils import make_tool_tabs_transparent


def _mask_round(widget: QWidget, radius: int = 10) -> None:
    rect = widget.rect()
    if rect.isEmpty():
        return
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    widget.setMask(QRegion(path.toFillPolygon().toPolygon()))


class _RoundedTableView(QTableView):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._floating_scrollbars = FloatingScrollBars(self)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _mask_round(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _mask_round(self)


class _RoundedFrame(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("KoiZipmodCompatibilityTableFrame")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _mask_round(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _mask_round(self)


def _select_mod_icon_entry(names: list[str]) -> str:
    """Select a directly decodable Mod thumbnail without treating arbitrary textures as icons."""
    candidates: list[tuple[int, str]] = []
    for raw_name in names:
        name = str(raw_name or "").replace("\\", "/")
        lower = name.lower()
        suffix = Path(lower).suffix
        if suffix not in {".png", ".jpg", ".jpeg"}:
            continue
        file_name = Path(lower).name
        in_thumb_dir = "/thumb/" in f"/{lower.lstrip('/')}"
        if not in_thumb_dir and not any(token in file_name for token in ("icon", "thumbnail", "mod")):
            continue
        if file_name in {"mod.png", "mod.jpg", "mod.jpeg", "thumbnail.png", "thumbnail.jpg", "thumbnail.jpeg"}:
            score = 0
        elif "icon" in file_name or "thumbnail" in file_name:
            score = 1
        else:
            score = 2
        candidates.append((score, name))
    if not candidates:
        return ""
    return min(candidates, key=lambda item: (item[0], item[1].casefold()))[1]


def _read_mod_icon(path: Path) -> QPixmap:
    try:
        with zipfile.ZipFile(path, "r") as archive:
            entry_name = _select_mod_icon_entry(archive.namelist())
            if not entry_name:
                return QPixmap()
            entry = archive.getinfo(entry_name)
            if int(entry.file_size or 0) > 8 * 1024 * 1024:
                return QPixmap()
            image = QImage.fromData(archive.read(entry_name))
            return QPixmap.fromImage(image) if not image.isNull() else QPixmap()
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile):
        return QPixmap()


class _CandidateTextEdit(QTextEdit):
    """Read-only candidate details with an optional Mod icon overlay in the lower-right."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._floating_scrollbars = FloatingScrollBars(
            self,
            vertical=True,
            horizontal=False,
        )
        self._mod_icon = QPixmap()
        self.mod_icon_label = QLabel(self)
        self.mod_icon_label.setObjectName("KoiZipmodCompatibilityModIcon")
        self.mod_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mod_icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.mod_icon_label.setToolTip(tr("modrepo.compatibility_review.icon_tooltip"))
        self.set_mod_icon(QPixmap())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_mod_icon()

    def set_mod_icon(self, pixmap: QPixmap) -> None:
        self._mod_icon = pixmap if pixmap is not None and not pixmap.isNull() else QPixmap()
        self._update_mod_icon()

    def _update_mod_icon(self) -> None:
        if not hasattr(self, "mod_icon_label"):
            return
        size = min(76, max(56, min(self.width(), self.height()) // 5))
        viewport_rect = self.viewport().geometry()
        margin = 8
        scrollbar_clearance = int(getattr(self._floating_scrollbars, "thickness", 8) or 8) + margin
        right_edge = viewport_rect.right() - scrollbar_clearance
        bottom_edge = viewport_rect.bottom()
        self.mod_icon_label.setGeometry(
            max(0, right_edge - size - margin),
            max(0, bottom_edge - size - margin),
            size,
            size,
        )
        _mask_round(self.mod_icon_label, radius=8)
        if self._mod_icon.isNull():
            self.mod_icon_label.setPixmap(QPixmap())
            self.mod_icon_label.setText(tr("modrepo.compatibility_review.icon_missing"))
        else:
            self.mod_icon_label.setText("")
            self.mod_icon_label.setPixmap(
                _fit_icon_pixmap(self._mod_icon, max(1, size - 2))
            )
        self.mod_icon_label.show()
        self.mod_icon_label.raise_()


def _fit_icon_pixmap(pixmap: QPixmap, size: int) -> QPixmap:
    """Fill a square icon frame and crop excess edges instead of leaving empty margins."""
    target = max(1, int(size))
    scaled = pixmap.scaled(
        QSize(target, target),
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    left = max(0, (scaled.width() - target) // 2)
    top = max(0, (scaled.height() - target) // 2)
    return scaled.copy(left, top, target, target)


@dataclass(frozen=True)
class _IssueRow:
    severity: str
    kind: str
    source: str
    guid: str
    name: str
    author: str
    relative_path: str
    details: str
    path: str = ""


class CompatibilityIssueTableModel(QAbstractTableModel):
    ROW_ROLE = Qt.ItemDataRole.UserRole + 1
    COLUMNS = (
        "modrepo.compatibility_review.column_severity",
        "modrepo.compatibility_review.column_type",
        "modrepo.column.source",
        "modrepo.column.guid",
        "modrepo.column.name",
        "modrepo.column.author",
        "modrepo.column.relative_path",
        "modrepo.compatibility_review.column_details",
    )

    def __init__(self, rows: list[_IssueRow], parent=None) -> None:
        super().__init__(parent)
        self.rows = list(rows)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(self.COLUMNS[section])
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        row = self.rows[index.row()]
        values = (
            _severity_label(row.severity),
            _issue_type_label(row.kind),
            row.source,
            row.guid or "-",
            row.name or "-",
            row.author or "-",
            row.relative_path or "-",
            row.details or "-",
        )
        if role == Qt.ItemDataRole.DisplayRole:
            return values[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return values[index.column()]
        if role == self.ROW_ROLE:
            return row
        return None


class CompatibilityIssueFilterProxyModel(QSortFilterProxyModel):
    """Filter the issue table without changing the indexed compatibility report."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._severity = ""

    def set_severity(self, severity: str) -> None:
        value = str(severity or "").strip().lower()
        if value not in {"", "critical", "warning"}:
            value = ""
        if value == self._severity:
            return
        if hasattr(self, "beginFilterChange") and hasattr(self, "endFilterChange"):
            self.beginFilterChange()
            self._severity = value
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self._severity = value
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if not self._severity:
            return True
        source = self.sourceModel()
        if source is None:
            return False
        index = source.index(source_row, 0, source_parent)
        row = source.data(index, CompatibilityIssueTableModel.ROW_ROLE)
        return str(getattr(row, "severity", "") or "").strip().lower() == self._severity


class CompatibilitySourceTableModel(QAbstractTableModel):
    COLUMNS = (
        "modrepo.column.source",
        "modrepo.column.game",
        "modrepo.column.status",
        "modrepo.compatibility_review.column_valid",
        "modrepo.compatibility_review.column_critical",
        "modrepo.compatibility_review.column_warning",
        "modrepo.compatibility_review.column_duplicate",
        "modrepo.column.full_path",
    )

    def __init__(self, reports: list[object], parent=None) -> None:
        super().__init__(parent)
        self.rows = list(reports or [])

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(self.COLUMNS[section])
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        report = self.rows[index.row()]
        status = str(_get(report, "status", "") or "")
        values = (
            str(_get(report, "source_label", "") or _get(report, "source_key", "") or "-"),
            str(_get(report, "game", "") or "-").upper(),
            {
                "ok": tr("modrepo.compatibility.status_ok"),
                "warning": tr("modrepo.compatibility.status_warning"),
                "critical": tr("modrepo.compatibility.status_critical"),
                "unavailable": tr("modrepo.compatibility.status_unavailable"),
            }.get(status, tr("modrepo.compatibility.status_unavailable")),
            int(_get(report, "valid_mods", 0) or 0),
            int(_get(report, "severe_count", 0) or 0),
            int(_get(report, "warning_count", 0) or 0),
            int(_get(report, "duplicate_guid_count", 0) or 0),
            str(_get(report, "root", "") or "-"),
        )
        if role == Qt.ItemDataRole.DisplayRole:
            return values[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(values[index.column()])
        return None


@dataclass(frozen=True)
class _DuplicateGroup:
    source: str
    guid: str
    candidates: tuple[ZipmodInfo, ...]


def _severity_label(value: str) -> str:
    return {
        "critical": tr("modrepo.compatibility.status_critical"),
        "warning": tr("modrepo.compatibility.status_warning"),
    }.get(str(value or ""), str(value or "-"))


def _issue_type_label(value: str) -> str:
    return {
        "invalid_zipmod": tr("modrepo.compatibility_review.type_invalid"),
        "suspicious_path": tr("modrepo.compatibility_review.type_suspicious_path"),
        "game_mismatch": tr("modrepo.compatibility_review.type_game_mismatch"),
        "duplicate_guid": tr("modrepo.compatibility_review.type_duplicate"),
        "mixed_content": tr("modrepo.compatibility_review.type_mixed"),
        "studio_csv_invalid": tr("modrepo.compatibility_review.type_studio_csv"),
        "scan_unavailable": tr("modrepo.compatibility_review.type_unavailable"),
    }.get(str(value or ""), str(value or "-"))


def _get(source: object, key: str, default=None):
    return source.get(key, default) if isinstance(source, dict) else getattr(source, key, default)


def _unique_scan_infos(scan: ZipmodScanResult | None) -> list[ZipmodInfo]:
    if scan is None:
        return []
    result: list[ZipmodInfo] = []
    seen: set[str] = set()
    for info in [*scan.index.values(), *scan.duplicates]:
        path = str(getattr(info, "path", "") or "").casefold()
        if path in seen:
            continue
        seen.add(path)
        result.append(info)
    return result


def _build_duplicate_groups(scans: dict[str, ZipmodScanResult]) -> list[_DuplicateGroup]:
    groups: list[_DuplicateGroup] = []
    for source, scan in scans.items():
        by_guid: dict[str, list[ZipmodInfo]] = {}
        for info in _unique_scan_infos(scan):
            guid = str(getattr(info, "guid", "") or "").strip().lower()
            if guid:
                by_guid.setdefault(guid, []).append(info)
        for guid, candidates in by_guid.items():
            if len(candidates) > 1:
                groups.append(
                    _DuplicateGroup(
                        source=source,
                        guid=guid,
                        candidates=tuple(sorted(candidates, key=lambda item: str(item.path).casefold())),
                    )
                )
    return sorted(groups, key=lambda item: (item.source.casefold(), item.guid.casefold()))


def _format_size(value: int) -> str:
    size = float(max(0, int(value or 0)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{size:.0f} B"
        size /= 1024
    return f"{size:.2f} TB"


def _compression_details(info: ZipmodInfo) -> tuple[str, str, str]:
    compressed = max(0, int(getattr(info, "file_size", 0) or 0))
    uncompressed = max(0, int(getattr(info, "total_uncompressed_size", 0) or 0))
    if uncompressed <= 0:
        unknown = tr("modrepo.compatibility_review.compression_not_recorded")
        return _format_size(compressed), unknown, unknown
    ratio = (1.0 - compressed / uncompressed) * 100.0
    return _format_size(compressed), _format_size(uncompressed), f"{ratio:.2f}%"


def _reveal_mod_path(path_text: str) -> bool:
    """Open a Mod's location, selecting the file in Windows Explorer."""
    target = Path(str(path_text or "").strip().strip('"')).expanduser()
    if not target.exists():
        return False
    try:
        if sys.platform.startswith("win") and target.is_file():
            subprocess.Popen(["explorer.exe", "/select,", str(target.resolve())])
            return True
        location = target if target.is_dir() else target.parent
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(location.resolve())))
    except (OSError, RuntimeError):
        return False


def _format_chalist_entries(entries: list[ChaListEntry]) -> str:
    """Format the parsed Mod CSV contents without exposing archive internals as raw JSON."""
    if not entries:
        return tr("modrepo.compatibility_review.chalist_none")

    grouped: dict[str, list[ChaListEntry]] = {}
    for entry in entries:
        source = str(getattr(entry, "source_path", "") or "")
        csv_path = source.split("!", 1)[1] if "!" in source else source
        grouped.setdefault(csv_path or str(getattr(entry, "list_name", "") or "-"), []).append(entry)

    lines = [f"{tr('modrepo.compatibility_review.field_chalist')}：{len(entries)}"]
    for csv_path, csv_entries in grouped.items():
        lines.append(f"  {tr('modrepo.compatibility_review.chalist_csv')}：{csv_path or '-'}")
        for entry in csv_entries:
            try:
                category = int(getattr(entry, "category_no", -1))
            except (TypeError, ValueError):
                category = -1
            category_text = _chalist_category_text(entry, category)
            try:
                entry_id = int(getattr(entry, "id", -1))
            except (TypeError, ValueError):
                entry_id = -1
            id_text = str(entry_id) if entry_id >= 0 else "-"
            name = str(getattr(entry, "name", "") or "").strip()
            detail = tr(
                "modrepo.compatibility_review.chalist_entry",
                value1=category_text,
                value2=id_text,
                value3=name or "-",
            )
            lines.append(f"    {detail}")
    return "\n".join(lines)


def _chalist_category_text(entry: ChaListEntry, category: int) -> str:
    """Turn common KK/KKS ChaList ranges into player-facing category names."""
    source = str(getattr(entry, "source_path", "") or "").replace("\\", "/").lower()
    list_name = str(getattr(entry, "list_name", "") or "").lower()
    hint_text = f"{source} {list_name}"

    if category == 100:
        kind = "head_face"
    elif 101 <= category <= 104 or category == 300:
        kind = "hair"
    elif 105 <= category <= 111 or 200 <= category <= 247:
        kind = "clothing"
    elif category == 112:
        kind = "footwear"
    elif 120 <= category <= 130:
        kind = "accessory"
    elif 400 <= category <= 416:
        kind = "head_face"
    elif 420 <= category <= 424:
        kind = "body"
    elif 430 <= category <= 433:
        kind = "material"
    elif any(token in hint_text for token in ("hair", "髪")):
        kind = "hair"
    elif any(token in hint_text for token in ("shoe", "shoes", "sock", "stocking", "boot")):
        kind = "footwear"
    else:
        kind = "unknown"

    label = game_category_label(kind)
    return f"{label}（{category}）" if category >= 0 else label


def _index_source_counts(reports: list[object]) -> tuple[int, int, int, int]:
    """Return total, KK, KKS, and repository index record counts."""
    total = kk = kks = repository = 0
    for report in reports:
        count = max(0, int(_get(report, "valid_mods", 0) or 0))
        total += count
        source_key = str(_get(report, "source_key", "") or "").strip().lower()
        game = str(_get(report, "game", "") or "").strip().lower()
        if game == "kk" or source_key == "kk_mods":
            kk += count
        elif game == "kks" or source_key == "kks_mods":
            kks += count
        else:
            repository += count
    return total, kk, kks, repository


def _candidate_text(
    info: ZipmodInfo | None,
    *,
    chalist_entries: list[ChaListEntry] | None = None,
    chalist_error: str = "",
) -> str:
    if info is None:
        return tr("modrepo.compatibility_review.no_candidate")
    flags = ", ".join(str(item) for item in (getattr(info, "content_flags", []) or [])) or "-"
    compressed_size, uncompressed_size, compression_ratio = _compression_details(info)
    lines = [
        f"{tr('modrepo.column.name')}：{info.name or '-'}",
        f"{tr('modrepo.column.version')}：{info.version or '-'}",
        f"{tr('modrepo.column.author')}：{info.author or '-'}",
        f"{tr('modrepo.column.guid')}：{info.guid or '-'}",
        f"{tr('modrepo.compatibility_review.field_hash')}：{info.sha256 or tr('modrepo.compatibility_review.hash_not_recorded')}",
        f"{tr('modrepo.compatibility_review.field_size')}：{compressed_size}",
        f"{tr('modrepo.compatibility_review.field_uncompressed_size')}：{uncompressed_size}",
        f"{tr('modrepo.compatibility_review.field_compression_ratio')}：{compression_ratio}",
        f"{tr('modrepo.compatibility_review.field_game')}：{info.game or '-'}",
        f"{tr('modrepo.compatibility_review.field_content')}：{flags}",
        f"{tr('modrepo.column.relative_path')}：{info.relative_path or '-'}",
        f"{tr('modrepo.column.full_path')}：{info.path or '-'}",
        "",
    ]
    if chalist_error:
        lines.append(f"{tr('modrepo.compatibility_review.field_chalist')}：{chalist_error}")
    else:
        lines.extend(_format_chalist_entries(list(chalist_entries or [])).splitlines())
    return "\n".join(lines)


class CompatibilityReviewDialog(ThemedDialog):
    """Show indexed issues and duplicate GUID candidates as a read-only report."""

    def __init__(self, parent, reports: list[object], scans: dict[str, ZipmodScanResult]):
        super().__init__(parent, title=tr("modrepo.compatibility_review.title"))
        self.setObjectName("KoiZipmodCompatibilityDialog")
        self.resize(1280, 780)
        self.setMinimumSize(980, 620)
        self.reports = list(reports or [])
        self.scans = dict(scans or {})
        self.groups = _build_duplicate_groups(self.scans)
        self._info_by_path = self._build_info_by_path()
        self._chalist_cache: dict[str, tuple[int, int, list[ChaListEntry], str]] = {}
        self._mod_icon_cache: dict[str, tuple[int, int, QPixmap]] = {}
        self._build_ui()

    def _show_help(self) -> None:
        CompatibilityHelpDialog(self).exec()

    def _build_info_by_path(self) -> dict[tuple[str, str], ZipmodInfo]:
        result: dict[tuple[str, str], ZipmodInfo] = {}
        for source, scan in self.scans.items():
            for info in _unique_scan_infos(scan):
                result[(source, str(info.path or "").casefold())] = info
        return result

    def _issue_rows(self) -> list[_IssueRow]:
        rows: list[_IssueRow] = []
        for report in self.reports:
            source_key = str(_get(report, "source_key", "") or "")
            source_label = str(_get(report, "source_label", "") or source_key or "-")
            for issue in list(_get(report, "issues", []) or []):
                severity = str(_get(issue, "severity", "") or "")
                if severity not in {"critical", "warning"}:
                    continue
                path = str(_get(issue, "path", "") or "")
                info = self._info_by_path.get((source_key, path.casefold()))
                if info is None:
                    guid = str(_get(issue, "guid", "") or "").casefold()
                    for candidate in _unique_scan_infos(self.scans.get(source_key)):
                        if str(candidate.guid or "").casefold() == guid:
                            info = candidate
                            break
                rows.append(
                    _IssueRow(
                        severity=severity,
                        kind=str(_get(issue, "code", "") or ""),
                        source=source_label,
                        guid=str(_get(issue, "guid", "") or getattr(info, "guid", "") or ""),
                        name=str(getattr(info, "name", "") or ""),
                        author=str(getattr(info, "author", "") or ""),
                        relative_path=str(getattr(info, "relative_path", "") or path),
                        details=str(_get(issue, "details", "") or ""),
                        path=str(getattr(info, "path", "") or path),
                    )
                )
        return rows

    def _build_ui(self) -> None:
        issue_rows = self._issue_rows()
        severe = sum(1 for row in issue_rows if row.severity == "critical")
        warning = sum(1 for row in issue_rows if row.severity == "warning")
        total_mods, kk_mods, kks_mods, repository_mods = _index_source_counts(self.reports)
        header = QLabel(
            tr(
                "modrepo.compatibility_review.summary",
                value1=severe,
                value2=warning,
                value3=len(self.groups),
                value4=total_mods,
                value5=kk_mods,
                value6=kks_mods,
                value7=repository_mods,
            ),
            self,
        )
        header.setObjectName("ToolDetailLabel")
        header.setWordWrap(True)
        header_row = QHBoxLayout()
        header_row.addWidget(header, 1)
        help_button = QPushButton("?", self)
        help_button.setObjectName("KoiZipmodCompatibilityHelpButton")
        help_button.setProperty("koiOutlinedButton", True)
        help_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        help_button.setToolTip(tr("modrepo.compatibility_review.help_button_tooltip"))
        help_button.clicked.connect(self._show_help)
        header_row.addWidget(help_button, 0, Qt.AlignmentFlag.AlignTop)
        self.content_layout.addLayout(header_row)
        hint_key = "modrepo.compatibility_review.no_report" if not self.reports else "modrepo.compatibility_review.hint"
        hint = QLabel(tr(hint_key), self)
        hint.setObjectName("ToolDetailLabel")
        hint.setWordWrap(True)
        self.content_layout.addWidget(hint)

        self.tabs = QTabWidget(self)
        # Reuse the role editor's transparent text-tab treatment and theme tokens.
        self.tabs.setObjectName("KoiEditorTabs")
        make_tool_tabs_transparent(self.tabs)
        self.tabs.tabBar().setUsesScrollButtons(True)
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.addTab(self._build_source_page(), tr("modrepo.compatibility_review.sources_tab"))
        self.tabs.addTab(self._build_issue_page(issue_rows), tr("modrepo.compatibility_review.issues_tab"))
        self.tabs.addTab(self._build_duplicate_page(), tr("modrepo.compatibility_review.duplicates_tab"))
        self.content_layout.addWidget(self.tabs, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close = QPushButton(tr("modrepo.compatibility_review.close"), self)
        close.setProperty("koiOutlinedButton", True)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        self.content_layout.addLayout(buttons)

    def _build_source_page(self):
        page = QFrame(self)
        layout = QVBoxLayout(page)
        if not self.reports:
            empty = QLabel(tr("modrepo.compatibility_review.no_report"), page)
            empty.setObjectName("ToolDetailLabel")
            empty.setWordWrap(True)
            layout.addWidget(empty)
            layout.addStretch(1)
            return page
        table = _RoundedTableView(page)
        table.setObjectName("KoiZipmodCompatibilitySourceTable")
        table.setModel(CompatibilitySourceTableModel(self.reports, table))
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        table.setFrameShape(QFrame.Shape.NoFrame)
        table.horizontalHeader().setStretchLastSection(True)
        for column, width in {0: 150, 1: 80, 2: 180, 3: 100, 4: 90, 5: 90, 6: 110}.items():
            table.setColumnWidth(column, width)
        frame = _RoundedFrame(page)
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(1, 1, 1, 1)
        frame_layout.setSpacing(0)
        frame_layout.addWidget(table)
        layout.addWidget(frame, 1)
        return page

    def _build_issue_page(self, rows: list[_IssueRow]):
        page = QFrame(self)
        layout = QVBoxLayout(page)
        if not rows:
            empty = QLabel(tr("modrepo.compatibility_review.no_issues"), page)
            empty.setObjectName("ToolDetailLabel")
            layout.addWidget(empty)
            layout.addStretch(1)
            return page
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel(tr("modrepo.compatibility_review.severity_filter_label"), page))
        severity_filter = QComboBox(page)
        severity_filter.setObjectName("KoiZipmodCompatibilitySeverityFilter")
        severity_filter.addItem(tr("modrepo.compatibility_review.severity_filter_all"), "")
        severity_filter.addItem(tr("modrepo.compatibility.status_critical"), "critical")
        severity_filter.addItem(tr("modrepo.compatibility.status_warning"), "warning")
        severity_filter.setToolTip(tr("modrepo.compatibility_review.severity_filter_tooltip"))
        filter_row.addWidget(severity_filter)
        filter_row.addStretch(1)
        layout.addLayout(filter_row)

        table = _RoundedTableView(page)
        table.setObjectName("KoiZipmodCompatibilityIssueTable")
        source_model = CompatibilityIssueTableModel(rows, table)
        proxy_model = CompatibilityIssueFilterProxyModel(table)
        proxy_model.setSourceModel(source_model)
        table.setModel(proxy_model)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(True)
        table.verticalHeader().hide()
        table.setFrameShape(QFrame.Shape.NoFrame)
        table.horizontalHeader().setStretchLastSection(True)
        for column, width in {0: 120, 1: 140, 2: 120, 3: 220, 4: 180, 5: 140, 6: 360}.items():
            table.setColumnWidth(column, width)
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.customContextMenuRequested.connect(lambda pos, view=table: self._show_issue_context_menu(view, pos))
        severity_filter.currentIndexChanged.connect(
            lambda index, combo=severity_filter, model=proxy_model: model.set_severity(combo.itemData(index))
        )
        self.issue_table = table
        self.issue_filter = severity_filter
        frame = _RoundedFrame(page)
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(1, 1, 1, 1)
        frame_layout.setSpacing(0)
        frame_layout.addWidget(table)
        layout.addWidget(frame, 1)
        return page

    def _show_issue_context_menu(self, table: QTableView, pos) -> None:
        index = table.indexAt(pos)
        if not index.isValid():
            return
        table.selectRow(index.row())
        row = table.model().data(index, CompatibilityIssueTableModel.ROW_ROLE)
        path = str(getattr(row, "path", "") or "")
        menu = QMenu(table)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        open_action = QWidgetAction(menu)
        open_button = QPushButton(tr("modrepo.compatibility_review.open_mod_location"), menu)
        open_button.setObjectName("KoiZipmodCompatibilityContextAction")
        open_button.setFlat(True)
        open_button.setMinimumWidth(180)
        open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        open_button.setEnabled(bool(path))
        open_button.setStyleSheet(
            "QPushButton#KoiZipmodCompatibilityContextAction {"
            " background: transparent; border: none; border-radius: 6px;"
            " padding: 8px 12px; text-align: center;"
            "}"
            "QPushButton#KoiZipmodCompatibilityContextAction:hover {"
            " background-color: palette(highlight); color: palette(highlighted-text);"
            "}"
        )
        open_action.setDefaultWidget(open_button)
        menu.addAction(open_action)

        def reveal_selected_mod() -> None:
            menu.close()
            _reveal_mod_path(path)

        open_button.clicked.connect(reveal_selected_mod)
        menu.exec(table.viewport().mapToGlobal(pos))


    def _build_duplicate_page(self):
        page = QFrame(self)
        layout = QVBoxLayout(page)
        if not self.groups:
            empty = QLabel(tr("modrepo.compatibility_review.no_duplicates"), page)
            empty.setObjectName("ToolDetailLabel")
            layout.addWidget(empty)
            layout.addStretch(1)
            return page
        group_row = QHBoxLayout()
        group_row.addWidget(QLabel(tr("modrepo.compatibility_review.group_label"), page))
        self.group_combo = QComboBox(page)
        self.group_combo.setObjectName("KoiZipmodCompatibilityGroupCombo")
        for group in self.groups:
            self.group_combo.addItem(
                tr("modrepo.compatibility_review.group_item", value1=group.guid, value2=len(group.candidates)),
                group,
            )
        group_row.addWidget(self.group_combo, 1)
        layout.addLayout(group_row)

        selector_row = QHBoxLayout()
        selector_row.addWidget(QLabel(tr("modrepo.compatibility_review.left_candidate"), page))
        self.left_combo = QComboBox(page)
        self.left_combo.setObjectName("KoiZipmodCompatibilityLeftCombo")
        selector_row.addWidget(self.left_combo, 1)
        selector_row.addWidget(QLabel(tr("modrepo.compatibility_review.right_candidate"), page))
        self.right_combo = QComboBox(page)
        self.right_combo.setObjectName("KoiZipmodCompatibilityRightCombo")
        selector_row.addWidget(self.right_combo, 1)
        layout.addLayout(selector_row)

        splitter = QSplitter(Qt.Orientation.Horizontal, page)
        self.left_text = _CandidateTextEdit(splitter)
        self.right_text = _CandidateTextEdit(splitter)
        for editor in (self.left_text, self.right_text):
            editor.setReadOnly(True)
            editor.setObjectName("KoiZipmodCompatibilityCandidateText")
        splitter.addWidget(self.left_text)
        splitter.addWidget(self.right_text)
        splitter.setSizes([1, 1])
        layout.addWidget(splitter, 1)

        action_row = QHBoxLayout()
        self.open_left = QPushButton(tr("modrepo.compatibility_review.open_left"), page)
        self.open_right = QPushButton(tr("modrepo.compatibility_review.open_right"), page)
        for button in (self.open_left, self.open_right):
            button.setProperty("koiOutlinedButton", True)
            action_row.addWidget(button)
        action_row.addStretch(1)
        layout.addLayout(action_row)

        self.group_combo.currentIndexChanged.connect(self._refresh_group)
        self.left_combo.currentIndexChanged.connect(self._refresh_candidates)
        self.right_combo.currentIndexChanged.connect(self._refresh_candidates)
        self.open_left.clicked.connect(lambda: self._open_candidate(self.left_combo.currentData()))
        self.open_right.clicked.connect(lambda: self._open_candidate(self.right_combo.currentData()))
        self._refresh_group(0)
        return page

    def _refresh_group(self, index: int) -> None:
        if not hasattr(self, "left_combo"):
            return
        self.left_combo.blockSignals(True)
        self.right_combo.blockSignals(True)
        self.left_combo.clear()
        self.right_combo.clear()
        group = self.group_combo.itemData(index)
        candidates = list(group.candidates) if group else []
        for offset, info in enumerate(candidates):
            label = f"{offset + 1}. {info.name or info.file_name or info.guid}"
            self.left_combo.addItem(label, info)
            self.right_combo.addItem(label, info)
        if len(candidates) > 1:
            self.left_combo.setCurrentIndex(0)
            self.right_combo.setCurrentIndex(1)
        self.left_combo.blockSignals(False)
        self.right_combo.blockSignals(False)
        self._refresh_candidates()

    def _refresh_candidates(self) -> None:
        left_info = self.left_combo.currentData()
        right_info = self.right_combo.currentData()
        self.left_text.setPlainText(self._candidate_text(left_info))
        self.right_text.setPlainText(self._candidate_text(right_info))
        self.left_text.set_mod_icon(self._candidate_icon(left_info))
        self.right_text.set_mod_icon(self._candidate_icon(right_info))

    def _candidate_text(self, info: ZipmodInfo | None) -> str:
        if info is None:
            return _candidate_text(info)
        path = Path(str(getattr(info, "path", "") or ""))
        cache_key = str(path).casefold()
        try:
            stat = path.stat()
            signature = (int(stat.st_size), int(stat.st_mtime_ns))
        except OSError:
            return _candidate_text(
                info,
                chalist_error=tr("modrepo.compatibility_review.chalist_missing"),
            )
        cached = self._chalist_cache.get(cache_key)
        if cached and cached[:2] == signature:
            _, _, entries, error = cached
            return _candidate_text(info, chalist_entries=entries, chalist_error=error)
        try:
            entries = read_zipmod_chalist_entries(info)
            error = ""
        except Exception:
            entries = []
            error = tr("modrepo.compatibility_review.chalist_read_error")
        self._chalist_cache[cache_key] = (signature[0], signature[1], entries, error)
        return _candidate_text(info, chalist_entries=entries, chalist_error=error)

    def _candidate_icon(self, info: ZipmodInfo | None) -> QPixmap:
        if info is None:
            return QPixmap()
        path_text = str(getattr(info, "path", "") or "").strip()
        if not path_text:
            return QPixmap()
        path = Path(path_text)
        cache_key = str(path).casefold()
        try:
            stat = path.stat()
            signature = (int(stat.st_size), int(stat.st_mtime_ns))
        except OSError:
            return QPixmap()
        cached = self._mod_icon_cache.get(cache_key)
        if cached and cached[:2] == signature:
            return cached[2]
        pixmap = _read_mod_icon(path)
        self._mod_icon_cache[cache_key] = (signature[0], signature[1], pixmap)
        return pixmap

    @staticmethod
    def _open_candidate(info: ZipmodInfo | None) -> None:
        _reveal_mod_path(str(getattr(info, "path", "") or ""))


class CompatibilityHelpDialog(ThemedDialog):
    """Explain compatibility report levels and issue types in a themed dialog."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent, title=tr("modrepo.compatibility_review.help_title"))
        self.resize(680, 500)
        self.setMinimumSize(560, 380)

        intro = QLabel(tr("modrepo.compatibility_review.help_intro"), self)
        intro.setObjectName("ToolDetailLabel")
        intro.setWordWrap(True)
        self.content_layout.addWidget(intro)

        body = QTextEdit(self)
        body.setObjectName("KoiZipmodCompatibilityHelpText")
        body.setReadOnly(True)
        body.setPlainText(tr("modrepo.compatibility_review.help_body"))
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(body, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close = QPushButton(tr("modrepo.compatibility_review.close"), self)
        close.setProperty("koiOutlinedButton", True)
        close.clicked.connect(self.accept)
        button_row.addWidget(close)
        self.content_layout.addLayout(button_row)


def show_compatibility_review(parent, reports: list[object], scans: dict[str, ZipmodScanResult]) -> None:
    """Show the indexed compatibility report as a modal status window."""
    dialog = CompatibilityReviewDialog(parent, reports, scans)
    dialog.exec()
