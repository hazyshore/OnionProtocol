from __future__ import annotations


from app.i18n import tr
import subprocess
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QSortFilterProxyModel,
    QThread,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtCore import QTimer
from PySide6.QtGui import QDesktopServices, QPainterPath, QRegion
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core.koi_loader.unused_mod_archive import (
    UNUSED_STATUS_INDEX_ERROR,
    UNUSED_STATUS_PROTECTED,
    UNUSED_STATUS_REFERENCED,
    UNUSED_STATUS_UNKNOWN,
    UNUSED_STATUS_UNREFERENCED,
    UnusedModAnalysisResult,
    UnusedModArchiveBatch,
    UnusedModCandidate,
    analyze_unused_zipmods,
    archive_selected_zipmods,
    list_unused_archive_batches,
    normalize_unused_mod_status,
    restore_unused_archive_batch,
)
from ui.dialogs import ThemedDialog
from ui.floating_scrollbars import FloatingScrollBars
from ui.mod_repository.settings import (
    mod_check_queue_scene_parse_worker_options,
    mod_check_queue_scene_parse_workers,
    unused_mod_archive_parse_worker_options,
    unused_mod_archive_parse_workers,
)
from ui.mod_repository.unused_archive_rules import (
    PROTECTED_PATHS_CONFIG_KEY,
    PROTECT_SIDELOADER_CONFIG_KEY,
    UnusedModArchiveRulesDialog,
    load_unused_archive_rules,
)
from ui.mod_repository.state import (
    _configured_mod_repositories,
    _zipmod_repository_busy,
)


STATUS_ALL = "all"
STATUS_ORDER = (
    UNUSED_STATUS_UNREFERENCED,
    UNUSED_STATUS_REFERENCED,
    UNUSED_STATUS_PROTECTED,
    UNUSED_STATUS_UNKNOWN,
    UNUSED_STATUS_INDEX_ERROR,
)
STATUS_LABEL_KEYS = {
    UNUSED_STATUS_UNREFERENCED: "modrepo.unused.status.unreferenced",
    UNUSED_STATUS_REFERENCED: "modrepo.unused.status.referenced",
    UNUSED_STATUS_PROTECTED: "modrepo.unused.status.protected",
    UNUSED_STATUS_UNKNOWN: "modrepo.unused.status.unknown",
    UNUSED_STATUS_INDEX_ERROR: "modrepo.unused.status.index_error",
}


def _unused_status_label(status: object) -> str:
    code = normalize_unused_mod_status(status)
    key = STATUS_LABEL_KEYS.get(code)
    return tr(key) if key else code


def _scaled_corner_radius(widget, base_radius: int = 10) -> int:
    font_height = max(1, int(widget.fontMetrics().height()))
    return max(8, min(24, int(round(base_radius * font_height / 18.0))))


def _apply_rounded_widget_mask(widget, *, radius: int | None = None) -> None:
    rect = widget.rect()
    if rect.isEmpty():
        return
    corner_radius = max(
        0, int(radius if radius is not None else _scaled_corner_radius(widget))
    )
    path = QPainterPath()
    path.addRoundedRect(rect, corner_radius, corner_radius)
    widget.setMask(QRegion(path.toFillPolygon().toPolygon()))


class _RoundedListWidget(QListWidget):
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _apply_rounded_widget_mask(self)


class _RoundedTableView(QTableView):
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _apply_rounded_widget_mask(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _apply_rounded_widget_mask(self)


class _RoundedHistoryTable(QTableWidget):
    """Keep the archive history table contents inside its rounded border."""

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _apply_rounded_widget_mask(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _apply_rounded_widget_mask(self)


class _RoundedTableFrame(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("UnusedModArchiveTableFrame")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _apply_rounded_widget_mask(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _apply_rounded_widget_mask(self)


def _format_size(value: int) -> str:
    size = float(max(0, int(value or 0)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} TB"


class UnusedModTableModel(QAbstractTableModel):
    COLUMNS = (
        tr("modrepo.column.status"),
        tr("modrepo.unusedmodtablemodel.text_3bc1c0dbcf"),
        tr("modrepo.column.name"),
        "GUID",
        tr("modrepo.column.author"),
        tr("modrepo.unusedmodtablemodel.text_f1774913c9"),
        tr("modrepo.column.source"),
        tr("modrepo.choose_cloud_candidate_for_row.text_fd20702c73"),
        tr("modrepo.column.relative_path"),
        tr("modrepo.column.full_path"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows: list[UnusedModCandidate] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
        ):
            return self.COLUMNS[section]
        return super().headerData(section, orientation, role)

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled
        if self.rows[index.row()].selectable:
            flags |= Qt.ItemFlag.ItemIsSelectable
        return flags

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        item = self.rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return item
        if role == Qt.ItemDataRole.ToolTipRole:
            evidence = "\n".join(item.content_evidence[:10])
            return f"{item.reason}\n{item.path}" + (
                tr("modrepo.data.text_adb37334b0", value1=evidence) if evidence else ""
            )
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        values = (
            _unused_status_label(item.status),
            item.reason,
            item.name or item.file_name,
            item.guid,
            item.author or "-",
            "、".join(item.content_flags) or "unknown",
            item.source_label,
            _format_size(item.file_size),
            item.relative_path,
            item.path,
        )
        return values[index.column()]

    def set_rows(self, rows: list[UnusedModCandidate]) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def remove_paths(self, paths: set[str]) -> None:
        self.set_rows([item for item in self.rows if item.path not in paths])


class UnusedModFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.status = STATUS_ALL
        self.needle = ""
        self.setDynamicSortFilter(True)

    def set_status(self, status: str) -> None:
        self.status = normalize_unused_mod_status(status or STATUS_ALL)
        self.invalidateFilter()

    def set_needle(self, needle: str) -> None:
        self.needle = str(needle or "").strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if not isinstance(model, UnusedModTableModel) or not (
            0 <= source_row < len(model.rows)
        ):
            return False
        item = model.rows[source_row]
        if (
            self.status != STATUS_ALL
            and normalize_unused_mod_status(item.status) != self.status
        ):
            return False
        if not self.needle:
            return True
        haystack = " ".join(
            (
                item.guid,
                item.name,
                item.author,
                item.file_name,
                item.relative_path,
                item.path,
            )
        ).lower()
        return self.needle in haystack

    def visible_selectable_rows(self) -> list[int]:
        model = self.sourceModel()
        if not isinstance(model, UnusedModTableModel):
            return []
        rows: list[int] = []
        for proxy_row in range(self.rowCount()):
            source_index = self.mapToSource(self.index(proxy_row, 0))
            if not source_index.isValid():
                continue
            item = model.rows[source_index.row()]
            if item.selectable:
                rows.append(proxy_row)
        return rows


class _UnusedModTaskWorker(QObject):
    progress = Signal(str, int, int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, mode: str, payload: dict) -> None:
        super().__init__()
        self.mode = mode
        self.payload = payload
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self) -> None:
        def callback(
            stage: str, current: int, total: int, cache_hits: int, detail: str
        ) -> bool:
            self.progress.emit(stage, current, total, cache_hits, detail)
            return not self.cancelled

        try:
            if self.mode == "scan":
                value = analyze_unused_zipmods(
                    progress_callback=callback, **self.payload
                )
            elif self.mode == "archive":
                value = archive_selected_zipmods(
                    progress_callback=callback, **self.payload
                )
            elif self.mode == "restore":
                value = restore_unused_archive_batch(
                    progress_callback=callback, **self.payload
                )
            else:
                raise ValueError(tr("modrepo.run.text_2e6cf480e5", value1=self.mode))
            self.finished.emit(value)
        except Exception as exc:
            self.failed.emit(str(exc))


class UnusedModArchiveDialog(ThemedDialog):
    def __init__(
        self,
        parent,
        *,
        sources: list[dict[str, object]],
        repository_path: str,
        workers: int,
        scene_workers: int = 4,
        cache_config: dict[str, object] | None = None,
    ) -> None:
        super().__init__(parent, title=tr("modrepo.init.text_6fcbff68dd"))
        self.resize(1180, 760)
        self.setMinimumSize(880, 620)
        self.sources = list(sources)
        self.repository_path = str(repository_path)
        self.scene_workers = max(1, min(16, int(scene_workers or 4)))
        self.cache_config = dict(cache_config or {})
        (
            self.protected_mod_paths,
            self.protect_sideloader_modpack,
        ) = load_unused_archive_rules(self.cache_config)
        self.selected_card_types = ["character", "coordinate", "scene"]
        self.analysis: UnusedModAnalysisResult | None = None
        self.task_thread: QThread | None = None
        self.task_worker: _UnusedModTaskWorker | None = None
        self.task_mode = ""
        self.close_after_task = False
        self.rescan_after_task = False
        self._build_ui(workers)

    def _build_ui(self, workers: int) -> None:
        scope = QLabel(self)
        scope.setObjectName("ToolDetailLabel")
        source_lines = [
            f"{item.get('source_label')}: {item.get('mods_root') or tr("modrepo.build_ui.text_63595e95b7")}"
            for item in self.sources
        ]
        scope.setText(
            tr("modrepo.build_ui.text_d546f468c9")
            + "\n".join(source_lines)
            + tr("modrepo.build_ui.text_0d9babdeb7", value1=self.repository_path)
        )
        scope.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(scope)

        extra_row = QHBoxLayout()
        self.extra_game = QComboBox(self)
        self.extra_game.setObjectName("UnusedModArchiveComboBox")
        self.extra_game.setFixedHeight(28)
        self.extra_game.addItem("KK", "kk")
        self.extra_game.addItem("KKS", "kks")
        self.add_extra_button = QPushButton(tr("modrepo.build_ui.text_4a50481e40"), self)
        self.remove_extra_button = QPushButton(tr("modrepo.build_ui.text_cb8dd7dae0"), self)
        self.add_extra_button.clicked.connect(self._add_extra_root)
        self.remove_extra_button.clicked.connect(self._remove_extra_root)
        extra_row.addWidget(QLabel(tr("modrepo.build_ui.text_084ffcd62a"), self))
        extra_row.addWidget(self.extra_game)
        extra_row.addWidget(self.add_extra_button)
        extra_row.addWidget(self.remove_extra_button)
        extra_row.addStretch(1)
        extra_row.addWidget(QLabel(tr("modrepo.unused.workers.regular"), self))
        self.workers_combo = QComboBox(self)
        self.workers_combo.setObjectName("UnusedModArchiveComboBox")
        self.workers_combo.setFixedHeight(28)
        for value in unused_mod_archive_parse_worker_options():
            self.workers_combo.addItem(str(value), value)
        index = self.workers_combo.findData(int(workers))
        self.workers_combo.setCurrentIndex(max(0, index))
        extra_row.addWidget(self.workers_combo)
        extra_row.addWidget(QLabel(tr("modrepo.unused.workers.scene"), self))
        self.scene_workers_combo = QComboBox(self)
        self.scene_workers_combo.setObjectName("UnusedModArchiveComboBox")
        self.scene_workers_combo.setFixedHeight(28)
        for value in mod_check_queue_scene_parse_worker_options():
            self.scene_workers_combo.addItem(str(value), value)
        scene_index = self.scene_workers_combo.findData(self.scene_workers)
        if scene_index < 0 and self.scene_workers_combo.count():
            scene_index = self.scene_workers_combo.count() - 1
        self.scene_workers_combo.setCurrentIndex(max(0, scene_index))
        self.scene_workers_combo.setToolTip(tr("modrepo.unused.workers.scene_tooltip"))
        extra_row.addWidget(self.scene_workers_combo)
        self.content_layout.addLayout(extra_row)

        self.extra_roots = _RoundedListWidget(self)
        # Generic queue items hide their text for custom row widgets. This list uses
        # plain QListWidgetItems, so opt into the visible plain-queue item style.
        self.extra_roots.setObjectName("FastPlainQueue")
        self.extra_roots.setMaximumHeight(90)
        self.extra_roots.setAlternatingRowColors(True)
        self.content_layout.addWidget(self.extra_roots)

        protection_row = QHBoxLayout()
        self.protection_summary = QLabel(self)
        self.protection_summary.setObjectName("ToolDetailLabel")
        self.protection_summary.setWordWrap(True)
        self.rules_button = QPushButton(tr("modrepo.unused_rules.open_button"), self)
        self.rules_button.setProperty("koiOutlinedButton", True)
        self.rules_button.clicked.connect(self._open_rules)
        protection_row.addWidget(self.protection_summary, 1)
        protection_row.addWidget(self.rules_button, 0, Qt.AlignmentFlag.AlignTop)
        self.content_layout.addLayout(protection_row)
        self._update_protection_summary()

        filter_row = QHBoxLayout()
        self.status_filter = QComboBox(self)
        self.status_filter.setObjectName("UnusedModArchiveComboBox")
        self.status_filter.setFixedHeight(28)
        self.status_filter.addItem(tr("modrepo.init.text_1a4c26d92d"), STATUS_ALL)
        for status in STATUS_ORDER:
            self.status_filter.addItem(_unused_status_label(status), status)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText(tr("modrepo.build_ui.text_6771fbb61e"))
        self.scan_button = QPushButton(tr("modrepo.build_ui.text_057bc25337"), self)
        self.scan_button.setObjectName("PrimaryActionButton")
        self.select_all_button = QPushButton(tr("modrepo.build_ui.text_f9320a2ffe"), self)
        self.select_all_button.setToolTip(
            tr("modrepo.build_ui.text_32488c0aab")
        )
        self.clear_button = QPushButton(tr("modrepo.build_ui.text_55453a8aac"), self)
        self.clear_button.setToolTip(tr("modrepo.build_ui.text_72afac30b3"))
        self.reveal_button = QPushButton(tr("modrepo.build_ui.text_5ebf329729"), self)
        self.history_button = QPushButton(tr("modrepo.build_ui.text_28a4fa8e60"), self)
        filter_row.addWidget(self.status_filter)
        filter_row.addWidget(self.search, 1)
        filter_row.addWidget(self.scan_button)
        self.content_layout.addLayout(filter_row)

        action_row = QHBoxLayout()
        action_row.addStretch(1)
        action_row.addWidget(self.select_all_button)
        action_row.addWidget(self.clear_button)
        action_row.addWidget(self.reveal_button)
        action_row.addWidget(self.history_button)
        self.content_layout.addLayout(action_row)

        self.model = UnusedModTableModel(self)
        self.proxy = UnusedModFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = _RoundedTableView(self)
        self.table.setObjectName("UnusedModArchiveTable")
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().hide()
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 94)
        self.table.setColumnWidth(1, 260)
        self.table.setColumnWidth(2, 190)
        self.table.setColumnWidth(3, 190)
        self.table.setColumnWidth(4, 130)
        self.table.setColumnWidth(5, 170)
        self.table.setColumnWidth(6, 90)
        self.table.setColumnWidth(7, 85)
        self.table.setColumnWidth(8, 360)
        self.table.setColumnHidden(9, True)
        self.table_frame = _RoundedTableFrame(self)
        table_frame_layout = QVBoxLayout(self.table_frame)
        table_frame_layout.setContentsMargins(1, 1, 1, 1)
        table_frame_layout.setSpacing(0)
        table_frame_layout.addWidget(self.table)
        self.content_layout.addWidget(self.table_frame, 1)
        self.table_scrollbars = FloatingScrollBars(self.table)

        self.summary = QLabel(tr("modrepo.build_ui.text_ae06451710"), self)
        self.summary.setObjectName("ToolDetailLabel")
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.hide()
        self.content_layout.addWidget(self.summary)
        self.content_layout.addWidget(self.progress)

        bottom = QHBoxLayout()
        self.cancel_task_button = QPushButton(tr("modrepo.build_ui.text_d258a63cad"), self)
        self.cancel_task_button.hide()
        self.archive_button = QPushButton(tr("modrepo.build_ui.text_c7c8fb8246"), self)
        self.archive_button.setObjectName("PrimaryActionButton")
        self.archive_button.setEnabled(False)
        self.close_button = QPushButton(tr("modrepo.build_ui.text_6c14bd7f6f"), self)
        bottom.addWidget(self.cancel_task_button)
        bottom.addStretch(1)
        bottom.addWidget(self.archive_button)
        bottom.addWidget(self.close_button)
        self.content_layout.addLayout(bottom)

        self.status_filter.currentIndexChanged.connect(
            lambda _index: self.proxy.set_status(self.status_filter.currentData())
        )
        self.search.textChanged.connect(self.proxy.set_needle)
        self.scan_button.clicked.connect(self._start_scan)
        self.select_all_button.clicked.connect(lambda: self._set_all(True))
        self.clear_button.clicked.connect(lambda: self._set_all(False))
        self.reveal_button.clicked.connect(self._reveal_selected)
        self.history_button.clicked.connect(self._show_history)
        self.archive_button.clicked.connect(self._start_archive)
        self.cancel_task_button.clicked.connect(self._cancel_task)
        self.close_button.clicked.connect(self.reject)
        self.table.selectionModel().selectionChanged.connect(
            lambda *_args: self._update_archive_button()
        )
        self._apply_outlined_button_roles()

    def _apply_outlined_button_roles(self) -> None:
        for button in (
            self.add_extra_button,
            self.remove_extra_button,
            self.select_all_button,
            self.clear_button,
            self.reveal_button,
            self.history_button,
            self.rules_button,
            self.cancel_task_button,
            self.close_button,
        ):
            button.setProperty("koiOutlinedButton", True)

    def _add_extra_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("modrepo.add_extra_root.text_4e794d0141"))
        if not path:
            return
        game = str(self.extra_game.currentData() or "kk")
        for row in range(self.extra_roots.count()):
            item = self.extra_roots.item(row)
            payload = item.data(Qt.ItemDataRole.UserRole) or {}
            if (
                str(payload.get("path", "")).lower() == path.lower()
                and payload.get("game") == game
            ):
                return
        item = QListWidgetItem(f"{game.upper()} | {path}")
        item.setData(Qt.ItemDataRole.UserRole, {"game": game, "path": path})
        self.extra_roots.addItem(item)

    def _remove_extra_root(self) -> None:
        for item in self.extra_roots.selectedItems():
            self.extra_roots.takeItem(self.extra_roots.row(item))

    def _extra_root_payloads(self) -> list[dict[str, str]]:
        return [
            dict(self.extra_roots.item(row).data(Qt.ItemDataRole.UserRole) or {})
            for row in range(self.extra_roots.count())
        ]

    def _card_type_scope_text(self, card_types: list[str] | None = None) -> str:
        labels = {
            "character": tr("modrepo.card_type.character"),
            "coordinate": tr("modrepo.card_type.coordinate"),
            "scene": tr("modrepo.card_type.scene"),
        }
        return " / ".join(
            labels[item]
            for item in (card_types or self.selected_card_types)
            if item in labels
        )

    def _update_protection_summary(self) -> None:
        sideloader = tr(
            "modrepo.unused_rules.enabled"
            if self.protect_sideloader_modpack
            else "modrepo.unused_rules.disabled"
        )
        self.protection_summary.setText(
            tr("modrepo.build_ui.text_5bd651ccb9")
            + "\n"
            + tr(
                "modrepo.unused_rules.current_summary",
                value1=sideloader,
                value2=len(self.protected_mod_paths),
                value3=self._card_type_scope_text(),
            )
        )

    def _open_rules(self) -> None:
        dialog = UnusedModArchiveRulesDialog(
            self,
            sources=self.sources,
            protected_paths=self.protected_mod_paths,
            protect_sideloader_modpack=self.protect_sideloader_modpack,
            selected_card_types=self.selected_card_types,
        )
        if not dialog.exec():
            return
        self.protected_mod_paths = list(dialog.protected_paths)
        self.protect_sideloader_modpack = dialog.protect_sideloader_modpack
        self.selected_card_types = list(dialog.selected_card_types)
        self.cache_config[PROTECTED_PATHS_CONFIG_KEY] = list(self.protected_mod_paths)
        self.cache_config[PROTECT_SIDELOADER_CONFIG_KEY] = self.protect_sideloader_modpack
        owner = self.parent()
        cfg = getattr(owner, "koi_paths", None)
        if isinstance(cfg, dict):
            cfg[PROTECTED_PATHS_CONFIG_KEY] = list(self.protected_mod_paths)
            cfg[PROTECT_SIDELOADER_CONFIG_KEY] = self.protect_sideloader_modpack
            save_config = getattr(owner, "save_config", None)
            if callable(save_config):
                save_config()
        self._update_protection_summary()

    def _set_busy(self, busy: bool) -> None:
        for widget in (
            self.scan_button,
            self.add_extra_button,
            self.remove_extra_button,
            self.extra_game,
            self.workers_combo,
            self.scene_workers_combo,
            self.rules_button,
            self.select_all_button,
            self.clear_button,
            self.history_button,
        ):
            widget.setEnabled(not busy)
        self.cancel_task_button.setVisible(busy)
        self.progress.setVisible(busy)
        if not busy:
            self.progress.setValue(100)
        self._update_archive_button()

    def _run_task(self, mode: str, payload: dict) -> None:
        if self.task_thread is not None:
            return
        self.task_mode = mode
        self._set_busy(True)
        thread = QThread(self)
        worker = _UnusedModTaskWorker(mode, payload)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_task_finished)
        worker.failed.connect(self._on_task_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_task_refs)
        self.task_thread = thread
        self.task_worker = worker
        thread.start()

    def _start_scan(self) -> None:
        self.summary.setText(tr("modrepo.start_scan.text_338be1c8c6"))
        self._run_task(
            "scan",
            {
                "sources": self.sources,
                "repository_path": self.repository_path,
                "extra_card_roots": self._extra_root_payloads(),
                "protected_mod_paths": self.protected_mod_paths,
                "protect_sideloader_modpack": self.protect_sideloader_modpack,
                "selected_card_types": self.selected_card_types,
                "workers": int(self.workers_combo.currentData() or 3),
                "scene_workers": int(self.scene_workers_combo.currentData() or 4),
            },
        )

    def _start_archive(self) -> None:
        selected = self._selected_items()
        if not selected:
            QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.start_archive.text_13f6474cde"))
            return
        total_size = sum(item.file_size for item in selected)
        reply = QMessageBox.question(
            self,
            tr("modrepo.start_archive.text_49c00ff7cc"),
            tr("modrepo.start_archive.text_2c3dea635e", value1=len(selected), value2=_format_size(total_size), value3=self.repository_path),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._run_task(
            "archive",
            {
                "selected": selected,
                "repository_path": self.repository_path,
                "cache_config": self.cache_config,
            },
        )

    def _cancel_task(self) -> None:
        if self.task_worker is not None:
            self.task_worker.cancel()
            self.summary.setText(tr("modrepo.cancel_task.text_40f8acd915"))

    @Slot(str, int, int, int, str)
    def _on_progress(
        self, stage: str, current: int, total: int, cache_hits: int, detail: str
    ) -> None:
        labels = {
            "index": tr("modrepo.on_progress.text_602cf7f841"),
            "cache": tr("modrepo.on_progress.text_496b6e1bc0"),
            "parse": tr("modrepo.on_progress.text_4794105714"),
            "classify": tr("modrepo.on_progress.text_a2b0c21e97"),
            "archive": tr("modrepo.build_ui.text_c7c8fb8246"),
            "restore": tr("modrepo.on_progress.text_73f5fca5ee"),
        }
        percent = int(current * 100 / total) if total else 0
        self.progress.setValue(max(0, min(100, percent)))
        name = Path(detail.splitlines()[-1]).name if detail else tr("modrepo.on_progress.text_4f1f8aa3ff")
        cache_text = tr("modrepo.on_progress.text_7aa07d7ea0", value1=cache_hits) if cache_hits else ""
        self.summary.setText(
            f"{labels.get(stage, stage)}：{current}/{total}{cache_text} · {name}"
        )

    @Slot(object)
    def _on_task_finished(self, value) -> None:
        mode = self.task_mode
        self._set_busy(False)
        if mode == "scan" and isinstance(value, UnusedModAnalysisResult):
            self.analysis = value
            self.model.set_rows(value.candidates)
            counts = {status: value.status_count(status) for status in STATUS_ORDER}
            cache_hits = sum(source.cache_hits for source in value.sources)
            parsed = sum(source.parsed_cards for source in value.sources)
            self.summary.setText(
                tr("modrepo.on_task_finished.text_5fd070cc48", value1=counts[UNUSED_STATUS_UNREFERENCED], value2=counts[UNUSED_STATUS_REFERENCED], value3=counts[UNUSED_STATUS_PROTECTED], value4=counts[UNUSED_STATUS_UNKNOWN], value5=counts[UNUSED_STATUS_INDEX_ERROR], value6=cache_hits, value7=parsed)
            )
            if value.cancelled:
                QMessageBox.information(
                    self, tr("modrepo.on_task_finished.text_0cec337b3b"), tr("modrepo.on_task_finished.text_0be35342b1")
                )
            incomplete = [source for source in value.sources if not source.complete]
            if incomplete and not value.cancelled:
                details = []
                for source in incomplete:
                    reason = (source.errors or source.warnings or [tr("modrepo.on_task_finished.text_f045085052")])[0]
                    details.append(f"{source.source_label}：{reason}")
                QMessageBox.warning(
                    self,
                    tr("modrepo.on_task_finished.text_e2e77ba638"),
                    tr("modrepo.on_task_finished.text_0f4cc71e16") + "\n".join(details[:8]),
                )
            logger = getattr(self.parent(), "log", None)
            if callable(logger):
                logger(
                    tr("modrepo.on_task_finished.text_86b25007df", value1=counts[UNUSED_STATUS_UNREFERENCED], value2=counts[UNUSED_STATUS_REFERENCED], value3=counts[UNUSED_STATUS_PROTECTED], value4=counts[UNUSED_STATUS_UNKNOWN], value5=cache_hits, value6=parsed)
                    + "\n"
                    + tr(
                        "modrepo.unused_rules.scan_scope_log",
                        value1=self._card_type_scope_text(value.selected_card_types),
                        value2=(
                            tr("modrepo.unused_rules.enabled")
                            if value.protect_sideloader_modpack
                            else tr("modrepo.unused_rules.disabled")
                        ),
                        value3=len(value.protected_mod_paths),
                    )
                )
        elif mode == "archive" and isinstance(value, UnusedModArchiveBatch):
            archived_paths = {
                item.source_path for item in value.items if item.status == "archived"
            }
            self.model.remove_paths(archived_paths)
            cache_summary = self._sideloader_cache_summary(value)
            archive_summary = tr(
                "modrepo.on_task_finished.text_a8d428fca1",
                value1=value.batch_id,
                value2=value.archived_count,
                value3=len(value.items),
            )
            self.summary.setText(archive_summary + ("\n" + cache_summary if cache_summary else ""))
            completion_text = tr(
                "modrepo.on_task_finished.text_6774431df9",
                value1=value.batch_id,
                value2=value.archived_count,
                value3=len(value.items),
                value4=value.manifest_path,
            )
            if cache_summary:
                completion_text += "\n\n" + cache_summary
            QMessageBox.information(
                self,
                tr("modrepo.on_task_finished.text_35b597c9ef"),
                completion_text,
            )
            logger = getattr(self.parent(), "log", None)
            if callable(logger):
                logger(
                    tr("modrepo.on_task_finished.text_350775f462", value1=value.batch_id, value2=value.archived_count, value3=len(value.items), value4=len(value.warnings))
                    + ("\n" + cache_summary if cache_summary else "")
                )
        elif mode == "restore" and isinstance(value, UnusedModArchiveBatch):
            cache_summary = self._sideloader_cache_summary(value)
            restore_summary = tr(
                "modrepo.on_task_finished.text_253e98d443",
                value1=value.batch_id,
                value2=value.restored_count,
                value3=len(value.items),
                value4=value.status,
            )
            self.summary.setText(restore_summary + ("\n" + cache_summary if cache_summary else ""))
            completion_text = restore_summary
            if cache_summary:
                completion_text += "\n\n" + cache_summary
            QMessageBox.information(
                self,
                tr("modrepo.on_task_finished.text_4417fc90a0"),
                completion_text,
            )
            logger = getattr(self.parent(), "log", None)
            if callable(logger):
                logger(
                    tr("modrepo.on_task_finished.text_d2a1e8e95b", value1=value.batch_id, value2=value.restored_count, value3=len(value.items), value4=value.status)
                    + ("\n" + cache_summary if cache_summary else "")
                )
            self.rescan_after_task = True
        if self.close_after_task:
            self.close_after_task = False
            self.rescan_after_task = False
            super().reject()

    @Slot(str)
    def _on_task_failed(self, error: str) -> None:
        self._set_busy(False)
        QMessageBox.critical(self, tr("modrepo.on_task_failed.text_09e424b5e8"), error)
        self.summary.setText(tr("modrepo.on_task_failed.text_09695714ae", value1=error))

    @Slot()
    def _clear_task_refs(self) -> None:
        self.task_thread = None
        self.task_worker = None
        self.task_mode = ""
        self._update_archive_button()
        if self.rescan_after_task and not self.close_after_task:
            self.rescan_after_task = False
            QTimer.singleShot(0, self._start_scan)

    def _set_all(self, checked: bool) -> None:
        selection_model = self.table.selectionModel()
        if selection_model is None:
            return
        if not checked:
            selection_model.clearSelection()
            self._update_archive_button()
            return

        rows = self.proxy.visible_selectable_rows()
        selection = QItemSelection()
        last_column = max(0, self.proxy.columnCount() - 1)
        if rows:
            range_start = previous = rows[0]
            for proxy_row in rows[1:]:
                if proxy_row == previous + 1:
                    previous = proxy_row
                    continue
                selection.select(
                    self.proxy.index(range_start, 0),
                    self.proxy.index(previous, last_column),
                )
                range_start = previous = proxy_row
            selection.select(
                self.proxy.index(range_start, 0),
                self.proxy.index(previous, last_column),
            )
        selection_model.select(
            selection,
            QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        self._update_archive_button()

    def _update_archive_button(self) -> None:
        busy = self.task_thread is not None
        selection_model = self.table.selectionModel()
        has_selection = selection_model is not None and selection_model.hasSelection()
        self.archive_button.setEnabled(not busy and has_selection)

    def _selected_items(self) -> list[UnusedModCandidate]:
        selection_model = self.table.selectionModel()
        if selection_model is None:
            return []
        selected: list[UnusedModCandidate] = []
        for proxy_index in selection_model.selectedRows(0):
            source_index = self.proxy.mapToSource(proxy_index)
            if not source_index.isValid() or not (
                0 <= source_index.row() < len(self.model.rows)
            ):
                continue
            item = self.model.rows[source_index.row()]
            if item.selectable:
                selected.append(item)
        return selected

    def _selected_candidate(self) -> UnusedModCandidate | None:
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        source_index = self.proxy.mapToSource(index)
        if 0 <= source_index.row() < len(self.model.rows):
            return self.model.rows[source_index.row()]
        return None

    def _reveal_selected(self) -> None:
        item = self._selected_candidate()
        if item is None:
            return
        path = Path(item.path)
        if not path.exists():
            QMessageBox.warning(self, tr("modrepo.mod_check_queue_card_metadata.text_ffcf0a1eb0"), str(path))
            return
        try:
            subprocess.Popen(["explorer", "/select,", str(path)])
        except Exception:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def _show_history(self) -> None:
        batches = list_unused_archive_batches(self.repository_path)
        dialog = ThemedDialog(self, title=tr("modrepo.show_history.text_4c70a9643a"))
        dialog.resize(820, 480)
        table_frame = _RoundedTableFrame(dialog)
        table_layout = QVBoxLayout(table_frame)
        table_layout.setContentsMargins(1, 1, 1, 1)
        table_layout.setSpacing(0)
        table = _RoundedHistoryTable(table_frame)
        table.setObjectName("UnusedModArchiveTable")
        table.setColumnCount(5)
        table.setHorizontalHeaderLabels([tr("modrepo.show_history.text_6b2cf249ed"), tr("modrepo.column.status"), tr("modrepo.show_history.text_6aadb2e37a"), tr("modrepo.show_history.text_5cfbea2b76"), tr("modrepo.show_history.text_6aa9ad7241")])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setRowCount(len(batches))
        for row, batch in enumerate(batches):
            values = (
                batch.batch_id,
                batch.status,
                len(batch.items),
                batch.archived_count,
                batch.restored_count,
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                cell.setData(Qt.ItemDataRole.UserRole, batch.manifest_path)
                table.setItem(row, column, cell)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        for column in range(table.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        table_layout.addWidget(table)
        dialog.content_layout.addWidget(table_frame, 1)
        buttons = QHBoxLayout()
        restore_button = QPushButton(tr("modrepo.show_history.text_0e03f28a12"), dialog)
        close_button = QPushButton(tr("modrepo.build_ui.text_6c14bd7f6f"), dialog)
        restore_button.setProperty("koiOutlinedButton", True)
        close_button.setProperty("koiOutlinedButton", True)
        buttons.addStretch(1)
        buttons.addWidget(restore_button)
        buttons.addWidget(close_button)
        dialog.content_layout.addLayout(buttons)

        def restore_selected() -> None:
            row = table.currentRow()
            if row < 0:
                return
            batch = batches[row]
            reply = QMessageBox.question(
                dialog,
                tr("modrepo.restore_selected.text_51ee8ee496"),
                tr("modrepo.restore_selected.text_c4b8929a29", value1=batch.batch_id),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            allowed = {
                str(item.get("source_key") or ""): str(item.get("mods_root") or "")
                for item in self.sources
            }
            dialog.accept()
            self._run_task(
                "restore",
                {
                    "batch_or_path": batch.manifest_path,
                    "allowed_sources": allowed,
                    "cache_config": self.cache_config,
                },
            )

        restore_button.clicked.connect(restore_selected)
        close_button.clicked.connect(dialog.reject)
        restore_button.setEnabled(bool(batches))
        dialog.exec()

    def reject(self) -> None:
        if self.task_worker is not None:
            self.close_after_task = True
            self._cancel_task()
            return
        super().reject()

    @staticmethod
    def _sideloader_cache_summary(batch: UnusedModArchiveBatch) -> str:
        if not batch.sideloader_cache_cleanup_attempted:
            return ""
        summary = tr(
            "modrepo.render_zipmod_author_organize_result.text_sideloader_cache",
            deleted=len(batch.sideloader_cache_deleted),
            missing=len(batch.sideloader_cache_missing),
        )
        if batch.sideloader_cache_skipped_reason:
            summary += "\n" + tr(
                "modrepo.render_zipmod_author_organize_result.text_sideloader_cache_skipped",
                reason=batch.sideloader_cache_skipped_reason,
            )
        for error in batch.sideloader_cache_errors:
            summary += "\n" + tr(
                "modrepo.render_zipmod_author_organize_result.text_sideloader_cache_error",
                error=error,
            )
        return summary


def _zipmod_unused_move_card_roots(self, game: str, label: str) -> list[dict[str, str]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    roots: list[dict[str, str]] = []
    for key, kind, name in (
        ("female", "character", tr("modrepo.zipmod_unused_move_card_roots.text_17afba5523")),
        ("male", "character", tr("modrepo.zipmod_unused_move_card_roots.text_94fca1bb95")),
        ("coordinate", "coordinate", tr("modrepo.card_type.coordinate")),
        ("scene", "scene", tr("modrepo.card_type.scene")),
    ):
        raw = str(cfg.get(f"{game}_{key}", "") or "").strip()
        if raw:
            roots.append({"path": raw, "kind": kind, "label": f"{label} {name}"})
    return roots


def _zipmod_unused_move_sources(self) -> list[dict[str, object]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    sources: list[dict[str, object]] = []
    for game, label, source_key in (
        ("kk", "KK", "kk_mods"),
        ("kks", "KKS", "kks_mods"),
    ):
        mods_root = str(cfg.get(f"{game}_mods", "") or "").strip()
        card_roots = _zipmod_unused_move_card_roots(self, game, label)
        if mods_root or card_roots:
            sources.append(
                {
                    "source_key": source_key,
                    "source_label": f"{label} Mods",
                    "game": game,
                    "mods_root": mods_root,
                    "card_roots": card_roots,
                }
            )
    return sources


def move_unused_zipmods_to_repository_ui(self):
    from ui.mod_repository.preview import _refresh_zipmod_preview_from_global_cache

    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    repositories = _configured_mod_repositories(cfg)
    repository_path = next(
        (
            str(item.get("root") or "")
            for item in repositories
            if Path(str(item.get("root") or "")).is_dir()
        ),
        "",
    )
    if not repository_path:
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.move_unused_zipmods_to_repository_ui.text_d19931aa38"))
        return
    if not Path(repository_path).is_dir():
        QMessageBox.warning(
            self, tr("modrepo.move_unused_zipmods_to_repository_ui.text_fd610cdacf"), tr("modrepo.move_unused_zipmods_to_repository_ui.text_e62ce84e33", value1=repository_path)
        )
        return
    sources = _zipmod_unused_move_sources(self)
    usable = [item for item in sources if str(item.get("mods_root") or "").strip()]
    if not usable:
        QMessageBox.information(
            self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.move_unused_zipmods_to_repository_ui.text_436b1b7071")
        )
        return
    dialog = UnusedModArchiveDialog(
        self,
        sources=usable,
        repository_path=repository_path,
        workers=unused_mod_archive_parse_workers(self),
        scene_workers=mod_check_queue_scene_parse_workers(self),
        cache_config=cfg,
    )
    dialog.exec()
    _refresh_zipmod_preview_from_global_cache(self)
