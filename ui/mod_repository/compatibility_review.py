"""Preflight review dialog for author-based Mod organization."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.i18n import tr

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPainterPath, QRegion
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTableView,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
)

from core.koi_loader.models import ZipmodInfo, ZipmodScanResult
from ui.dialogs import ThemedDialog


def _mask_round(widget: QFrame | QTableView, radius: int = 10) -> None:
    rect = widget.rect()
    if rect.isEmpty():
        return
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    widget.setMask(QRegion(path.toFillPolygon().toPolygon()))


class _RoundedTableView(QTableView):
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _mask_round(self)


class _RoundedFrame(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("KoiZipmodCompatibilityTableFrame")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _mask_round(self)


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


class CompatibilityIssueTableModel(QAbstractTableModel):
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
        return None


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


def _candidate_text(info: ZipmodInfo | None) -> str:
    if info is None:
        return tr("modrepo.compatibility_review.no_candidate")
    flags = ", ".join(str(item) for item in (getattr(info, "content_flags", []) or [])) or "-"
    return "\n".join(
        (
            f"{tr('modrepo.column.name')}：{info.name or '-'}",
            f"{tr('modrepo.column.version')}：{info.version or '-'}",
            f"{tr('modrepo.column.author')}：{info.author or '-'}",
            f"{tr('modrepo.column.guid')}：{info.guid or '-'}",
            f"{tr('modrepo.compatibility_review.field_hash')}：{info.sha256 or tr('modrepo.compatibility_review.hash_not_recorded')}",
            f"{tr('modrepo.compatibility_review.field_size')}：{_format_size(info.file_size)}",
            f"{tr('modrepo.compatibility_review.field_game')}：{info.game or '-'}",
            f"{tr('modrepo.compatibility_review.field_content')}：{flags}",
            f"{tr('modrepo.column.relative_path')}：{info.relative_path or '-'}",
            f"{tr('modrepo.column.full_path')}：{info.path or '-'}",
        )
    )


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
        self._build_ui()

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
                    )
                )
        return rows

    def _build_ui(self) -> None:
        issue_rows = self._issue_rows()
        severe = sum(1 for row in issue_rows if row.severity == "critical")
        warning = sum(1 for row in issue_rows if row.severity == "warning")
        header = QLabel(
            tr(
                "modrepo.compatibility_review.summary",
                value1=severe,
                value2=warning,
                value3=len(self.groups),
            ),
            self,
        )
        header.setObjectName("ToolDetailLabel")
        header.setWordWrap(True)
        self.content_layout.addWidget(header)
        hint_key = "modrepo.compatibility_review.no_report" if not self.reports else "modrepo.compatibility_review.hint"
        hint = QLabel(tr(hint_key), self)
        hint.setObjectName("ToolDetailLabel")
        hint.setWordWrap(True)
        self.content_layout.addWidget(hint)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("KoiZipmodCompatibilityTabs")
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
        table = _RoundedTableView(page)
        table.setModel(CompatibilityIssueTableModel(rows, table))
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(True)
        table.verticalHeader().hide()
        table.setFrameShape(QFrame.Shape.NoFrame)
        table.horizontalHeader().setStretchLastSection(True)
        for column, width in {0: 120, 1: 140, 2: 120, 3: 220, 4: 180, 5: 140, 6: 360}.items():
            table.setColumnWidth(column, width)
        frame = _RoundedFrame(page)
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(1, 1, 1, 1)
        frame_layout.setSpacing(0)
        frame_layout.addWidget(table)
        layout.addWidget(frame, 1)
        return page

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
        selector_row.addWidget(self.left_combo, 1)
        selector_row.addWidget(QLabel(tr("modrepo.compatibility_review.right_candidate"), page))
        self.right_combo = QComboBox(page)
        selector_row.addWidget(self.right_combo, 1)
        layout.addLayout(selector_row)

        splitter = QSplitter(Qt.Orientation.Horizontal, page)
        self.left_text = QTextEdit(splitter)
        self.right_text = QTextEdit(splitter)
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
        self.left_text.setPlainText(_candidate_text(self.left_combo.currentData()))
        self.right_text.setPlainText(_candidate_text(self.right_combo.currentData()))

    @staticmethod
    def _open_candidate(info: ZipmodInfo | None) -> None:
        path = str(getattr(info, "path", "") or "")
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


def show_compatibility_review(parent, reports: list[object], scans: dict[str, ZipmodScanResult]) -> None:
    """Show the indexed compatibility report as a modal status window."""
    dialog = CompatibilityReviewDialog(parent, reports, scans)
    dialog.exec()
