from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSortFilterProxyModel, QThread, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QMessageBox, QProgressDialog, QPushButton, QSplitter,
    QTabWidget, QTableView, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from app.i18n import tr
from core.koi_loader.plugin_manager import (
    PluginFileRecord, PluginInstallPlan, PluginManagerError, PluginScanResult, apply_plugin_install,
    archive_plugins, configured_plugin_paths, list_plugin_operation_batches, prepare_plugin_install,
    restore_plugin_operation_batch, set_plugins_enabled,
)
from ui.plugin_manager.delegates import PluginEnabledSwitchDelegate
from ui.plugin_manager.cloud_page import (
    build_cloud_plugin_tab, plugin_cloud_tab_activated, refresh_plugin_cloud_rows,
)
from ui.plugin_manager.submission_page import (
    build_plugin_submission_tab, invalidate_plugin_submission_draft,
    plugin_submission_tab_activated,
)
from ui.plugin_manager.models import PluginFileTableModel, PluginRequirementTableModel, plugin_kind_text
from ui.plugin_manager.worker import PluginRequirementWorker, PluginScanWorker, PluginToggleWorker
from ui.plugin_manager.splitter import configure_plugin_splitter
from ui.rounded_tables import wrap_table


class _PluginScanUiBridge(QObject):
    """Deliver worker results to Qt widgets only from the GUI thread."""

    def __init__(
        self,
        window,
        progress: QProgressDialog | None,
        thread: QThread,
        *,
        game: str = "",
        silent: bool = False,
        startup: bool = False,
    ) -> None:
        super().__init__(window)
        self.window = window
        self.progress = progress
        self.thread = thread
        self.game = str(game)
        self.silent = bool(silent)
        self.startup = bool(startup)

    @Slot(int, int, str)
    def progress_changed(self, current: int, total: int, path: str) -> None:
        if self.progress is not None:
            _plugin_scan_progress(self.progress, current, total, path)

    @Slot(object)
    def scan_finished(self, result: PluginScanResult) -> None:
        _finish_plugin_scan(self.window, result, self.progress)

    @Slot(str, str)
    def scan_failed(self, code: str, detail: str) -> None:
        _fail_plugin_scan(
            self.window,
            code,
            detail,
            self.progress,
            silent=self.silent,
            game=self.game,
        )

    @Slot()
    def thread_finished(self) -> None:
        _clear_plugin_scan_refs(
            self.window,
            self.thread,
            self,
            startup=self.startup,
        )


class _PluginRequirementUiBridge(QObject):
    """Keep card-requirement model and dialogs on the GUI thread."""

    def __init__(
        self,
        window,
        progress: QProgressDialog,
        thread: QThread,
        queue_revision: int | None = None,
    ) -> None:
        super().__init__(window)
        self.window = window
        self.progress = progress
        self.thread = thread
        self.queue_revision = queue_revision

    @Slot(int, int, str)
    def progress_changed(self, current: int, total: int, path: str) -> None:
        _plugin_requirement_progress(self.progress, current, total, path)

    @Slot(object)
    def requirements_finished(self, result) -> None:
        if self.queue_revision is None:
            # Keep the old three-argument callback contract for integrations
            # that construct the bridge directly.
            _finish_plugin_requirements(self.window, result, self.progress)
        else:
            _finish_plugin_requirements(
                self.window,
                result,
                self.progress,
                queue_revision=self.queue_revision,
            )

    @Slot(str)
    def requirements_failed(self, message: str) -> None:
        if self.queue_revision is None:
            _fail_plugin_requirements(self.window, message, self.progress)
        else:
            _fail_plugin_requirements(
                self.window,
                message,
                self.progress,
                queue_revision=self.queue_revision,
            )

    @Slot()
    def thread_finished(self) -> None:
        _clear_plugin_requirement_refs(self.window, self.thread, self)


class _PluginToggleUiBridge(QObject):
    def __init__(self, window, thread: QThread) -> None:
        super().__init__(window)
        self.window = window
        self.thread = thread

    @Slot(object, bool, object, object, str, str)
    def toggle_finished(self, record, enabled: bool, _batch, result, scan_code: str, scan_detail: str) -> None:
        _finish_plugin_switch_toggle(self.window, record, enabled, result, scan_code, scan_detail)

    @Slot(object, bool, str, str)
    def toggle_failed(self, record, enabled: bool, code: str, detail: str) -> None:
        _fail_plugin_switch_toggle(self.window, record, enabled, code, detail)

    @Slot()
    def thread_finished(self) -> None:
        _clear_plugin_toggle_thread(self.window, self.thread, self)


def _message_for_error(exc: Exception) -> str:
    code = str(getattr(exc, "code", "operation_failed") or "operation_failed")
    detail = str(getattr(exc, "detail", "") or exc)
    translated = tr("plugin.scan.not_scanned") if code == "scan_required" else tr(f"plugin.error.{code}")
    return f"{translated}\n\n{detail}" if detail and detail != code else translated


def setup_plugin_manager_page(window) -> None:
    self = window
    page = self.tab_plugin_manager
    page.setObjectName("PluginManagerPage")
    self.plugin_scans: dict[str, PluginScanResult] = {}
    self.plugin_check_queue: list[dict[str, str]] = []
    self.plugin_requirement_rows: list[dict[str, object]] = []
    self.plugin_requirement_cache: dict[tuple[str, int, int], dict[str, tuple[str, ...]]] = {}
    self.plugin_requirement_queue_revision = 0
    self.plugin_scan_thread = None
    self.plugin_scan_worker = None
    self.plugin_scan_bridge = None
    self.plugin_scan_game = ""
    self.plugin_startup_scan_queue: list[str] = []
    self.plugin_startup_scan_started = False
    self.plugin_toggle_queue: list[tuple[PluginFileRecord, bool, str, str, dict]] = []
    self.plugin_toggle_thread = None
    self.plugin_toggle_worker = None
    self.plugin_toggle_bridge = None
    self.plugin_requirement_thread = None
    self.plugin_requirement_worker = None
    self.plugin_requirement_bridge = None
    self.plugin_drop_filter = _PluginInstallDropFilter(self)
    page.setAcceptDrops(True)
    page.installEventFilter(self.plugin_drop_filter)

    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    actions, actions_layout = self.create_card(tr("plugin.actions.title"), "KoiSharePanel")
    top = QHBoxLayout()
    self.plugin_game_combo = QComboBox(actions)
    self.plugin_game_combo.setObjectName("ValueComboBox")
    self.plugin_game_combo.addItem("KK", "kk")
    self.plugin_game_combo.addItem("KKS", "kks")
    self.plugin_game_combo.currentIndexChanged.connect(lambda _index: _on_plugin_game_changed(self))
    self.plugin_path_label = QLabel("", actions)
    self.plugin_path_label.setObjectName("ToolDetailLabel")
    self.plugin_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    self.plugin_scan_button = QPushButton(tr("plugin.scan"), actions)
    self.plugin_scan_button.setObjectName("PrimaryActionButton")
    self.plugin_scan_button.clicked.connect(lambda: _start_plugin_scan(self))
    install = QPushButton(tr("plugin.install"), actions)
    install.clicked.connect(lambda: _choose_plugin_install(self))
    open_dir = QPushButton(tr("plugin.open_dir"), actions)
    open_dir.clicked.connect(lambda: _open_plugin_dir(self))
    history = QPushButton(tr("plugin.history"), actions)
    history.clicked.connect(lambda: _show_plugin_history(self))
    top.addWidget(self.plugin_game_combo)
    top.addWidget(self.plugin_path_label, 1)
    for button in (self.plugin_scan_button, install, open_dir, history):
        top.addWidget(button)
    actions_layout.addLayout(top)
    self.plugin_scan_status = QLabel(tr("plugin.scan.not_scanned"), actions)
    self.plugin_scan_status.setObjectName("ToolHintLabel")
    actions_layout.addWidget(self.plugin_scan_status)
    layout.addWidget(actions)

    self.plugin_tabs = QTabWidget(page)
    self.plugin_tabs.setObjectName("PluginManagerTabs")
    self.plugin_tabs.addTab(_build_local_plugin_tab(self), tr("plugin.tab.local"))
    self.plugin_tabs.addTab(build_cloud_plugin_tab(self), tr("plugin.cloud.tab"))
    self.plugin_tabs.addTab(build_plugin_submission_tab(self), tr("plugin.submission.tab"))
    self.plugin_tabs.addTab(_build_requirement_tab(self), tr("plugin.tab.requirements"))
    self.plugin_tabs.currentChanged.connect(lambda index: _on_plugin_tab_changed(self, index))
    layout.addWidget(self.plugin_tabs, 1)
    _on_plugin_game_changed(self)


def _build_local_plugin_tab(self) -> QWidget:
    page = QWidget(self.plugin_tabs)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(8, 8, 8, 8)
    filters = QHBoxLayout()
    self.plugin_search = QLineEdit(page)
    self.plugin_search.setPlaceholderText(tr("plugin.search.placeholder"))
    self.plugin_filter = QComboBox(page)
    self.plugin_filter.setObjectName("ValueComboBox")
    for key in ("all", "enabled", "disabled", "problem", "plugin", "patcher", "managed_unknown", "native", "error"):
        self.plugin_filter.addItem(tr(f"plugin.filter.{key}"), key)
    filters.addWidget(self.plugin_search, 1)
    filters.addWidget(self.plugin_filter)
    layout.addLayout(filters)

    splitter = QSplitter(Qt.Orientation.Horizontal, page)
    configure_plugin_splitter(splitter)
    self.plugin_model = PluginFileTableModel(splitter)
    self.plugin_proxy = QSortFilterProxyModel(splitter)
    self.plugin_proxy.setSourceModel(self.plugin_model)
    self.plugin_proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    self.plugin_proxy.setFilterKeyColumn(-1)
    table = QTableView()
    self.plugin_table = table
    table.setModel(self.plugin_proxy)
    table.setSortingEnabled(True)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    table.verticalHeader().setVisible(False)
    self.plugin_enabled_delegate = PluginEnabledSwitchDelegate(
        table,
        lambda: getattr(self, "current_theme", None),
    )
    self.plugin_enabled_delegate.toggleRequested.connect(
        lambda index, enabled: _toggle_plugin_from_switch(self, index, enabled),
    )
    table.setItemDelegateForColumn(0, self.plugin_enabled_delegate)
    _configure_resizable_plugin_header(
        table,
        (88, 120, 220, 260, 92, 110, 110, 180, 170, 300),
    )
    table.selectionModel().selectionChanged.connect(lambda *_args: _show_plugin_detail(self))
    self.plugin_table_frame = wrap_table(table, splitter)
    splitter.addWidget(self.plugin_table_frame)

    detail = QWidget(splitter)
    detail_layout = QVBoxLayout(detail)
    detail_layout.setContentsMargins(8, 0, 0, 0)
    self.plugin_detail_title = QLabel(tr("plugin.detail.empty"), detail)
    self.plugin_detail_title.setObjectName("CardTitle")
    self.plugin_detail = QTextEdit(detail)
    self.plugin_detail.setReadOnly(True)
    detail_layout.addWidget(self.plugin_detail_title)
    detail_layout.addWidget(self.plugin_detail, 1)
    button_row = QHBoxLayout()
    for label, callback, attr in (
        ("plugin.enable", lambda: _toggle_selected_plugins(self, True), "plugin_enable_button"),
        ("plugin.disable", lambda: _toggle_selected_plugins(self, False), "plugin_disable_button"),
        ("plugin.archive", lambda: _archive_selected_plugins(self), "plugin_archive_button"),
    ):
        button = QPushButton(tr(label), detail)
        setattr(self, attr, button)
        button.clicked.connect(callback)
        button_row.addWidget(button)
    detail_layout.addLayout(button_row)
    second = QHBoxLayout()
    for label, callback in (
        ("plugin.open_location", lambda: _open_selected_plugin_location(self)),
        ("plugin.open_config", lambda: _open_selected_plugin_config(self)),
        ("plugin.open_website", lambda: _open_selected_plugin_website(self)),
        ("plugin.copy_guid", lambda: _copy_selected_plugin_guid(self)),
    ):
        button = QPushButton(tr(label), detail)
        button.clicked.connect(callback)
        second.addWidget(button)
    detail_layout.addLayout(second)
    splitter.addWidget(detail)
    splitter.setSizes([900, 420])
    layout.addWidget(splitter, 1)
    self.plugin_search.textChanged.connect(lambda text: self.plugin_proxy.setFilterFixedString(text))
    self.plugin_filter.currentIndexChanged.connect(lambda _index: _apply_plugin_filter(self))
    return page


class _PluginFilterProxy(QSortFilterProxyModel):
    pass


def _configure_resizable_plugin_header(
    table: QTableView,
    widths: tuple[int, ...],
) -> None:
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setMinimumSectionSize(56)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    for column, width in enumerate(widths):
        table.setColumnWidth(column, width)


def _apply_proportional_plugin_header(table: QTableView, weights: tuple[int, ...]) -> None:
    header = table.horizontalHeader()
    available = max(1, table.viewport().width())
    total = max(1, sum(weights))
    widths = [max(header.minimumSectionSize(), round(available * weight / total)) for weight in weights]
    overflow = sum(widths) - available
    if overflow > 0:
        widths[0] = max(header.minimumSectionSize(), widths[0] - overflow)
    for column, width in enumerate(widths):
        table.setColumnWidth(column, width)


class _PluginHeaderInitialSizer(QObject):
    def __init__(self, table: QTableView, weights: tuple[int, ...]) -> None:
        super().__init__(table)
        self.table = table
        self.weights = weights
        self.applied = False
        table.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self.table and event.type() == QEvent.Type.Show and not self.applied:
            self.applied = True
            QTimer.singleShot(0, self._apply)
        return super().eventFilter(watched, event)

    def _apply(self) -> None:
        try:
            _apply_proportional_plugin_header(self.table, self.weights)
        except RuntimeError:
            pass


def _build_requirement_tab(self) -> QWidget:
    page = QWidget(self.plugin_tabs)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(8, 8, 8, 8)
    hint = QLabel(tr("plugin.requirement.hint"), page)
    hint.setWordWrap(True)
    layout.addWidget(hint)
    actions = QHBoxLayout()
    check = QPushButton(tr("plugin.requirement.check"), page)
    check.setObjectName("PrimaryActionButton")
    check.clicked.connect(lambda: _check_plugin_requirements(self))
    remove = QPushButton(tr("plugin.requirement.remove"), page)
    remove.clicked.connect(lambda: _remove_selected_requirement_cards(self))
    clear = QPushButton(tr("plugin.requirement.clear"), page)
    clear.clicked.connect(lambda: _clear_plugin_requirement_queue(self))
    export = QPushButton(tr("plugin.requirement.export"), page)
    export.clicked.connect(lambda: _export_missing_plugin_requirements(self))
    self.plugin_requirement_check_button = check
    self.plugin_requirement_remove_button = remove
    self.plugin_requirement_clear_button = clear
    self.plugin_requirement_export_button = export
    for button in (check, remove, clear, export):
        actions.addWidget(button)
    actions.addStretch()
    layout.addLayout(actions)
    self.plugin_requirement_queue_label = QLabel(tr("plugin.requirement.queue", value1=0), page)
    layout.addWidget(self.plugin_requirement_queue_label)
    self.plugin_requirement_model = PluginRequirementTableModel(page)
    table = QTableView(page)
    self.plugin_requirement_table = table
    table.setModel(self.plugin_requirement_model)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setSortingEnabled(False)
    table.verticalHeader().setVisible(False)
    _configure_resizable_plugin_header(table, (740, 90, 110, 160))
    self.plugin_requirement_header_sizer = _PluginHeaderInitialSizer(table, (74, 7, 8, 11))
    table.doubleClicked.connect(lambda _index: _show_requirement_cards(self))
    self.plugin_requirement_table_frame = wrap_table(table, page)
    layout.addWidget(self.plugin_requirement_table_frame, 1)
    row_actions = QHBoxLayout()
    open_card = QPushButton(tr("plugin.requirement.open_card"), page)
    open_card.clicked.connect(lambda: _open_requirement_card_location(self))
    copy_guid = QPushButton(tr("plugin.requirement.copy_guid"), page)
    copy_guid.clicked.connect(lambda: _copy_requirement_guid(self))
    self.plugin_requirement_open_button = open_card
    self.plugin_requirement_copy_button = copy_guid
    row_actions.addWidget(open_card)
    row_actions.addWidget(copy_guid)
    row_actions.addStretch()
    layout.addLayout(row_actions)
    return page


class _PluginInstallDropFilter(QObject):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window

    def eventFilter(self, watched, event):
        if event.type() in {QEvent.Type.DragEnter, QEvent.Type.DragMove}:
            paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
            if any(_is_supported_install_source(path) for path in paths):
                event.acceptProposedAction()
                return True
        elif event.type() == QEvent.Type.Drop:
            paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
            source = next((path for path in paths if _is_supported_install_source(path)), None)
            if source is not None:
                event.acceptProposedAction()
                QTimer.singleShot(0, lambda value=str(source): _prepare_plugin_install_source(self.window, value))
                return True
        return super().eventFilter(watched, event)


def _is_supported_install_source(path: Path) -> bool:
    lower = path.name.casefold()
    return path.is_file() and (
        lower.endswith((".dll", ".dl_", ".dll.disabled", ".zip", ".7z", ".rar"))
    )


def _game(self) -> str:
    return str(self.plugin_game_combo.currentData() or "kk")


def _on_plugin_game_changed(self) -> None:
    game = _game(self)
    try:
        _root, bepinex = configured_plugin_paths(getattr(self, "koi_paths", {}), game)
        self.plugin_path_label.setText(str(bepinex))
    except Exception as exc:
        self.plugin_path_label.setText(_message_for_error(exc))
    _apply_plugin_scan_to_ui(self, self.plugin_scans.get(game))
    if getattr(self, "plugin_scan_thread", None) is not None and getattr(self, "plugin_scan_game", "") == game:
        self.plugin_scan_status.setText(tr("plugin.scan.progress"))
    _refresh_requirement_statuses(self)
    refresh_plugin_cloud_rows(self)
    invalidate_plugin_submission_draft(self)


def _on_plugin_tab_changed(self, index: int) -> None:
    if index == 1:
        plugin_cloud_tab_activated(self)
    elif index == 2:
        plugin_submission_tab_activated(self)


def configured_startup_plugin_games(config: dict | None) -> list[str]:
    """Return configured games whose local BepInEx directory is readable."""
    paths = config if isinstance(config, dict) else {}
    games: list[str] = []
    for game in ("kk", "kks"):
        if not str(paths.get(f"{game}_root") or "").strip():
            continue
        try:
            configured_plugin_paths(paths, game)
        except PluginManagerError:
            continue
        games.append(game)
    return games


def start_configured_plugin_scans_on_startup(window) -> None:
    """Quietly scan every configured game once after the main window starts."""
    if getattr(window, "plugin_startup_scan_started", False):
        return
    window.plugin_startup_scan_started = True
    window.plugin_startup_scan_queue = configured_startup_plugin_games(
        getattr(window, "koi_paths", {}) or {},
    )
    _start_next_startup_plugin_scan(window)


def _start_next_startup_plugin_scan(window) -> None:
    if getattr(window, "plugin_scan_thread", None) is not None:
        return
    if getattr(window, "_plugin_scan_close_pending", False):
        window.plugin_startup_scan_queue = []
        return
    queue = getattr(window, "plugin_startup_scan_queue", [])
    if not queue:
        return
    game = queue.pop(0)
    _start_plugin_scan(window, game=game, show_progress=False, startup=True)


def _start_plugin_scan(
    self,
    game: str | None = None,
    *,
    show_progress: bool = True,
    startup: bool = False,
) -> None:
    if self.plugin_scan_thread is not None:
        return
    game = str(game or _game(self)).strip().casefold()
    if game not in {"kk", "kks"}:
        return
    progress = None
    if show_progress:
        progress = QProgressDialog(tr("plugin.scan.progress"), tr("common.cancel"), 0, 100, self)
        progress.setWindowTitle(tr("plugin.scan"))
        progress.setAutoClose(False)
        progress.setValue(0)
    thread = QThread(self)
    worker = PluginScanWorker(game, getattr(self, "koi_paths", {}) or {})
    worker.moveToThread(thread)
    bridge = _PluginScanUiBridge(
        self,
        progress,
        thread,
        game=game,
        silent=not show_progress,
        startup=startup,
    )
    thread.started.connect(worker.run)
    worker.progress.connect(bridge.progress_changed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.scan_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.scan_failed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(bridge.thread_finished, Qt.ConnectionType.QueuedConnection)
    if progress is not None:
        progress.canceled.connect(lambda: setattr(worker, "cancelled", True))
    self.plugin_scan_thread, self.plugin_scan_worker, self.plugin_scan_bridge = thread, worker, bridge
    self.plugin_scan_game = game
    self.plugin_scan_button.setEnabled(False)
    if _game(self) == game:
        self.plugin_scan_status.setText(tr("plugin.scan.progress"))
    thread.start()


def _plugin_scan_progress(progress, current: int, total: int, path: str) -> None:
    progress.setMaximum(max(1, total))
    progress.setValue(min(current, max(1, total)))
    progress.setLabelText(tr("plugin.scan.item", value1=Path(path).name, value2=current, value3=total))


def _finish_plugin_scan(self, result: PluginScanResult, progress) -> None:
    if progress is not None:
        progress.close()
    self.plugin_scans[result.game] = result
    if _game(self) == result.game:
        _apply_plugin_scan_to_ui(self, result)
    _refresh_requirement_statuses(self)
    refresh_plugin_cloud_rows(self)
    if hasattr(self, "log"):
        self.log(tr("plugin.log.scan_finished", value1=result.game.upper(), value2=len(result.records)))


def _fail_plugin_scan(
    self,
    code: str,
    detail: str,
    progress,
    *,
    silent: bool = False,
    game: str = "",
) -> None:
    if progress is not None:
        progress.close()
    error = PluginManagerError(code, detail)
    if silent:
        if _game(self) == str(game).casefold():
            self.plugin_scan_status.setText(_message_for_error(error))
        return
    QMessageBox.warning(self, tr("plugin.scan"), _message_for_error(error))


def _clear_plugin_scan_refs(self, thread, bridge=None, *, startup: bool = False) -> None:
    if self.plugin_scan_thread is thread:
        self.plugin_scan_thread = self.plugin_scan_worker = None
        self.plugin_scan_game = ""
        if bridge is None or self.plugin_scan_bridge is bridge:
            self.plugin_scan_bridge = None
        has_next_startup_scan = bool(
            startup
            and getattr(self, "plugin_startup_scan_queue", [])
            and not getattr(self, "_plugin_scan_close_pending", False)
        )
        self.plugin_scan_button.setEnabled(not has_next_startup_scan)
    thread.deleteLater()
    if bridge is not None:
        bridge.deleteLater()
    if startup and getattr(self, "_plugin_scan_close_pending", False):
        self.plugin_startup_scan_queue = []
    elif startup and getattr(self, "plugin_startup_scan_queue", []):
        QTimer.singleShot(0, lambda: _start_next_startup_plugin_scan(self))


def _apply_plugin_scan_to_ui(self, result: PluginScanResult | None) -> None:
    self.plugin_model.set_records(result.records if result else [])
    if result:
        problems = sum(
            row.compatibility_status in {"risk", "incompatible"} or row.load_status == "failed"
            for row in result.records
        )
        self.plugin_scan_status.setText(tr("plugin.scan.summary", value1=len(result.records), value2=problems))
    else:
        self.plugin_scan_status.setText(tr("plugin.scan.not_scanned"))
    self.plugin_detail.clear()
    self.plugin_detail_title.setText(tr("plugin.detail.empty"))


def _apply_plugin_filter(self) -> None:
    mode = str(self.plugin_filter.currentData() or "all")
    text = self.plugin_search.text()
    records = list((self.plugin_scans.get(_game(self)) or PluginScanResult(_game(self), "")).records)
    if mode == "enabled":
        records = [row for row in records if row.enabled]
    elif mode == "disabled":
        records = [row for row in records if not row.enabled]
    elif mode == "problem":
        records = [
            row for row in records
            if row.compatibility_status in {"risk", "incompatible"} or row.load_status == "failed"
        ]
    elif mode != "all":
        records = [row for row in records if row.kind == mode]
    self.plugin_model.set_records(records)
    self.plugin_proxy.setFilterFixedString(text)


def _selected_plugin_records(self) -> list[PluginFileRecord]:
    rows = sorted({index.row() for index in self.plugin_table.selectionModel().selectedRows()})
    result = []
    for proxy_row in rows:
        source = self.plugin_proxy.mapToSource(self.plugin_proxy.index(proxy_row, 0))
        record = self.plugin_model.record_at(source.row())
        if record:
            result.append(record)
    return result


def _show_plugin_detail(self) -> None:
    records = _selected_plugin_records(self)
    if not records:
        return
    record = records[-1]
    self.plugin_detail_title.setText(record.primary_name)
    lines = [f"{tr('plugin.detail.file')}: {record.path}", f"SHA256: {record.sha256}", f"{tr('plugin.detail.kind')}: {plugin_kind_text(record)}"]
    if record.author:
        lines.append(f"{tr('plugin.detail.author')}: {record.author}")
    if record.ext_data_guids:
        lines.append(f"{tr('plugin.detail.extdata')}: " + ", ".join(record.ext_data_guids))
    if record.config_files:
        lines.append(f"{tr('plugin.open_config')}: " + ", ".join(record.config_files))
    if record.process_mismatch:
        lines.append(tr("plugin.detail.process_mismatch"))
    for declaration in record.declarations:
        lines.extend(["", f"[{declaration.name}]", f"GUID: {declaration.guid}", f"{tr('plugin.version')}: {declaration.version or '-'}"])
        if declaration.dependencies:
            lines.append(
                f"{tr('plugin.detail.dependencies')}: "
                + ", ".join(
                    f"{dep.guid} ({dep.kind}{f', >= {dep.minimum_version}' if dep.minimum_version else ''})"
                    for dep in declaration.dependencies
                )
            )
        if declaration.processes:
            lines.append(f"{tr('plugin.detail.processes')}: " + ", ".join(declaration.processes))
        if declaration.website:
            lines.append(f"{tr('plugin.detail.website')}: {declaration.website}")
    if record.reverse_dependencies:
        lines.append(f"{tr('plugin.detail.reverse')}: " + ", ".join(record.reverse_dependencies))
    if record.reverse_hard_dependencies:
        lines.append(f"{tr('plugin.detail.reverse_hard')}: " + ", ".join(record.reverse_hard_dependencies))
    if record.reverse_soft_dependencies:
        lines.append(f"{tr('plugin.detail.reverse_soft')}: " + ", ".join(record.reverse_soft_dependencies))
    if record.missing_hard_dependencies:
        lines.append(f"{tr('plugin.detail.missing')}: " + ", ".join(record.missing_hard_dependencies))
    lines.append(
        f"{tr('plugin.compatibility')}: "
        f"{tr(f'plugin.compatibility.{record.compatibility_status}')}"
    )
    for issue in record.compatibility_issues:
        lines.append("  - " + _compatibility_issue_text(issue))
    lines.append(f"{tr('plugin.detail.load_status')}: {tr(f'plugin.load_status.{record.load_status}')}")
    if record.load_log_path:
        from datetime import datetime
        timestamp = datetime.fromtimestamp(record.load_log_modified).strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"{tr('plugin.detail.load_log')}: {record.load_log_path} ({timestamp})")
    for message in record.load_messages:
        lines.append("  - " + message)
    if record.assembly_references:
        lines.append(f"{tr('plugin.detail.references')}:\n" + "\n".join(record.assembly_references))
    if record.error:
        lines.append(f"{tr('plugin.detail.error')}: {record.error}")
    self.plugin_detail.setPlainText("\n".join(lines))


def _compatibility_issue_text(issue: str) -> str:
    parts = str(issue or "").split(":")
    code = parts[0]
    if code == "process_mismatch":
        return tr("plugin.detail.process_mismatch")
    if code == "parse_error":
        return tr("plugin.compatibility.issue.parse_error", value1=":".join(parts[1:]))
    if code == "missing_hard" and len(parts) >= 2:
        return tr("plugin.compatibility.issue.missing_hard", value1=parts[1])
    if code == "missing_soft" and len(parts) >= 2:
        return tr("plugin.compatibility.issue.missing_soft", value1=parts[1])
    if code == "duplicate_guid" and len(parts) >= 2:
        return tr("plugin.compatibility.issue.duplicate_guid", value1=parts[1])
    if code == "dependency_disabled" and len(parts) >= 3:
        return tr("plugin.compatibility.issue.dependency_disabled", value1=parts[1], value2=parts[2])
    if code == "version_too_low" and len(parts) >= 5:
        return tr(
            "plugin.compatibility.issue.version_too_low",
            value1=parts[1], value2=parts[2], value3=parts[3], value4=parts[4],
        )
    if code == "version_unknown" and len(parts) >= 4:
        return tr(
            "plugin.compatibility.issue.version_unknown",
            value1=parts[1], value2=parts[2], value3=parts[3],
        )
    return issue


def _confirm_dependency_risk(self, records: list[PluginFileRecord]) -> bool:
    hard = sorted({name for record in records for name in record.reverse_hard_dependencies}, key=str.casefold)
    soft = sorted({name for record in records for name in record.reverse_soft_dependencies}, key=str.casefold)
    auxiliary = sorted(
        {name for record in records for name in record.reverse_dependencies} - set(hard) - set(soft),
        key=str.casefold,
    )
    affected = [*(f"[Hard] {name}" for name in hard), *(f"[Soft] {name}" for name in soft), *(f"[Assembly] {name}" for name in auxiliary)]
    if not affected:
        return True
    return QMessageBox.warning(
        self, tr("plugin.risk.title"), tr("plugin.risk.text", value1="\n".join(affected[:40])),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    ) == QMessageBox.StandardButton.Yes


def _toggle_selected_plugins(self, enabled: bool) -> None:
    records = [record for record in _selected_plugin_records(self) if record.enabled != enabled]
    if not records or (not enabled and not _confirm_dependency_risk(self, records)):
        return
    try:
        set_plugins_enabled(records, enabled, game=_game(self), config=getattr(self, "koi_paths", {}))
        QMessageBox.information(self, tr("common.completed"), tr("plugin.operation.completed"))
        _start_plugin_scan(self)
    except Exception as exc:
        QMessageBox.warning(self, tr("plugin.operation.failed"), _message_for_error(exc))


def _toggle_plugin_from_switch(self, proxy_index, enabled: bool) -> None:
    source = self.plugin_proxy.mapToSource(proxy_index)
    record = self.plugin_model.record_at(source.row())
    if record is None or record.enabled == enabled:
        return
    key = self.plugin_enabled_delegate.record_key(record)
    active_worker = getattr(self, "plugin_toggle_worker", None)
    active_key = self.plugin_enabled_delegate.record_key(active_worker.record) if active_worker is not None else ""
    if key == active_key or any(item_key == key for _record, _enabled, item_key, _game_key, _config in self.plugin_toggle_queue):
        return
    if not enabled and not _confirm_dependency_risk(self, [record]):
        return

    self.plugin_enabled_delegate.set_pending(record, True)
    self.plugin_enabled_delegate.animate(record, enabled)
    self.plugin_toggle_queue.append((record, enabled, key, _game(self), dict(getattr(self, "koi_paths", {}) or {})))
    _start_next_plugin_toggle(self)


def _start_next_plugin_toggle(self) -> None:
    if self.plugin_toggle_thread is not None or not self.plugin_toggle_queue:
        return
    record, enabled, _key, game, config = self.plugin_toggle_queue.pop(0)
    thread = QThread(self)
    worker = PluginToggleWorker(record, enabled, game, config)
    worker.moveToThread(thread)
    bridge = _PluginToggleUiBridge(self, thread)
    thread.started.connect(worker.run)
    worker.finished.connect(bridge.toggle_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.toggle_failed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(bridge.thread_finished, Qt.ConnectionType.QueuedConnection)
    self.plugin_toggle_thread = thread
    self.plugin_toggle_worker = worker
    self.plugin_toggle_bridge = bridge
    thread.start()


def _finish_plugin_switch_toggle(self, record, enabled: bool, result, scan_code: str, scan_detail: str) -> None:
    self.plugin_enabled_delegate.set_pending(record, False)
    self.plugin_enabled_delegate.settle(record, enabled)
    if isinstance(result, PluginScanResult):
        self.plugin_scans[result.game] = result
        if _game(self) == result.game:
            _apply_plugin_scan_to_ui(self, result)
        _refresh_requirement_statuses(self)
    elif scan_code:
        QMessageBox.warning(self, tr("plugin.scan"), _message_for_error(PluginManagerError(scan_code, scan_detail)))


def _fail_plugin_switch_toggle(self, record, _enabled: bool, code: str, detail: str) -> None:
    self.plugin_enabled_delegate.set_pending(record, False)
    self.plugin_enabled_delegate.animate(record, record.enabled, duration_ms=180)
    QMessageBox.warning(self, tr("plugin.operation.failed"), _message_for_error(PluginManagerError(code, detail)))


def _clear_plugin_toggle_thread(self, thread, bridge=None) -> None:
    if self.plugin_toggle_thread is thread:
        self.plugin_toggle_thread = None
        self.plugin_toggle_worker = None
        if bridge is None or self.plugin_toggle_bridge is bridge:
            self.plugin_toggle_bridge = None
    thread.deleteLater()
    if bridge is not None:
        bridge.deleteLater()
    QTimer.singleShot(0, lambda: _start_next_plugin_toggle(self))


def _archive_selected_plugins(self) -> None:
    records = _selected_plugin_records(self)
    if not records or not _confirm_dependency_risk(self, records):
        return
    dialog = QMessageBox(self)
    dialog.setWindowTitle(tr("plugin.archive"))
    dialog.setText(tr("plugin.archive.confirm", value1=len(records)))
    config_check = QCheckBox(tr("plugin.archive.configs"), dialog)
    dialog.setCheckBox(config_check)
    dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
    dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
    if dialog.exec() != QMessageBox.StandardButton.Yes:
        return
    try:
        archive_plugins(records, game=_game(self), config=getattr(self, "koi_paths", {}), include_configs=config_check.isChecked())
        QMessageBox.information(self, tr("common.completed"), tr("plugin.operation.completed"))
        _start_plugin_scan(self)
    except Exception as exc:
        QMessageBox.warning(self, tr("plugin.operation.failed"), _message_for_error(exc))


def _open_plugin_dir(self) -> None:
    try:
        _root, bepinex = configured_plugin_paths(getattr(self, "koi_paths", {}), _game(self))
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(bepinex / "plugins")))
    except Exception as exc:
        QMessageBox.warning(self, tr("plugin.open_dir"), _message_for_error(exc))


def _open_selected_plugin_location(self) -> None:
    records = _selected_plugin_records(self)
    if not records:
        return

    target = Path(str(records[-1].path or "").strip().strip('"')).expanduser()
    try:
        # Windows Explorer supports ``/select,`` to open the containing
        # directory and highlight the actual plugin file.  Keep a folder
        # fallback for records whose file has already been removed.
        if sys.platform.startswith("win") and target.is_file():
            subprocess.Popen(["explorer.exe", "/select,", str(target.resolve())])
            return

        location = target if target.is_dir() else target.parent
        if sys.platform.startswith("win"):
            os.startfile(str(location))
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(location.resolve())))
    except (OSError, RuntimeError) as exc:
        QMessageBox.warning(self, tr("plugin.open_location"), _message_for_error(exc))


def _open_selected_plugin_config(self) -> None:
    records = _selected_plugin_records(self)
    if not records:
        return
    try:
        _root, bepinex = configured_plugin_paths(getattr(self, "koi_paths", {}), _game(self))
        guid = records[-1].primary_guid
        path = bepinex / "config" / f"{guid}.cfg"
        if path.is_file():
            os.startfile(str(path))
        else:
            QMessageBox.information(self, tr("plugin.open_config"), tr("plugin.config.missing"))
    except Exception as exc:
        QMessageBox.warning(self, tr("plugin.open_config"), _message_for_error(exc))


def _open_selected_plugin_website(self) -> None:
    records = _selected_plugin_records(self)
    website = next((item.website for item in records[-1].declarations if item.website), "") if records else ""
    if website:
        webbrowser.open(website)


def _copy_selected_plugin_guid(self) -> None:
    records = _selected_plugin_records(self)
    if records:
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(records[-1].primary_guid)


def _choose_plugin_install(self) -> None:
    source, _filter = QFileDialog.getOpenFileName(self, tr("plugin.install"), "", tr("plugin.install.filter"))
    if not source:
        return
    _prepare_plugin_install_source(self, source)


def _prepare_plugin_install_source(self, source: str) -> None:
    current_scan = self.plugin_scans.get(_game(self))
    if current_scan is None:
        QMessageBox.information(self, tr("plugin.install"), tr("plugin.scan.not_scanned"))
        return
    try:
        plan = prepare_plugin_install(source, game=_game(self), config=getattr(self, "koi_paths", {}), current_scan=current_scan, sevenzip_path=str(getattr(self, "sz_path", "") or ""))
        _show_install_plan(self, plan)
    except Exception as exc:
        QMessageBox.warning(self, tr("plugin.install"), _message_for_error(exc))


def _show_install_plan(self, plan: PluginInstallPlan) -> None:
    dialog = QDialog(self)
    dialog.setWindowTitle(tr("plugin.install.preview"))
    dialog.resize(1050, 650)
    layout = QVBoxLayout(dialog)
    hint = QLabel(tr("plugin.install.preview_hint"), dialog)
    hint.setWordWrap(True)
    layout.addWidget(hint)
    table = QTableWidget(len(plan.items), 6, dialog)
    table.setHorizontalHeaderLabels([tr("plugin.install.select"), tr("plugin.install.relative"), tr("plugin.install.status"), tr("plugin.guid"), tr("plugin.version"), tr("plugin.install.target")])
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    for row, item in enumerate(plan.items):
        check = QTableWidgetItem()
        check.setFlags(Qt.ItemFlag.ItemIsEnabled | (Qt.ItemFlag.ItemIsUserCheckable if item.supported else Qt.ItemFlag.NoItemFlags))
        check.setCheckState(Qt.CheckState.Checked if item.selected else Qt.CheckState.Unchecked)
        table.setItem(row, 0, check)
        for column, value in enumerate((item.relative_path, tr(f"plugin.install.status.{item.status}"), item.candidate_guid or "-", item.candidate_version or "-", item.target_path), start=1):
            table.setItem(row, column, QTableWidgetItem(str(value)))
    layout.addWidget(wrap_table(table, dialog), 1)
    buttons = QHBoxLayout()
    cancel = QPushButton(tr("common.cancel"), dialog)
    apply = QPushButton(tr("plugin.install.apply"), dialog)
    apply.setObjectName("PrimaryActionButton")
    cancel.clicked.connect(dialog.reject)
    apply.clicked.connect(dialog.accept)
    buttons.addStretch()
    buttons.addWidget(cancel)
    buttons.addWidget(apply)
    layout.addLayout(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        shutil.rmtree(plan.staging_path, ignore_errors=True)
        return
    selected = [row for row in range(table.rowCount()) if table.item(row, 0) and table.item(row, 0).checkState() == Qt.CheckState.Checked]
    if not selected:
        QMessageBox.information(dialog, tr("plugin.install"), tr("plugin.requirement.empty"))
        shutil.rmtree(plan.staging_path, ignore_errors=True)
        return
    risky = [plan.items[row] for row in selected if plan.items[row].status in {"downgrade", "guid_conflict", "same_version", "missing_dependency", "path_conflict"}]
    if risky and QMessageBox.warning(self, tr("plugin.risk.title"), tr("plugin.install.risk_confirm", value1=len(risky)), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
        shutil.rmtree(plan.staging_path, ignore_errors=True)
        return
    try:
        apply_plugin_install(plan, selected_indexes=selected, config=getattr(self, "koi_paths", {}))
        QMessageBox.information(self, tr("common.completed"), tr("plugin.operation.completed"))
        _start_plugin_scan(self)
    except Exception as exc:
        QMessageBox.warning(self, tr("plugin.operation.failed"), _message_for_error(exc))


def _show_plugin_history(self) -> None:
    try:
        game_root, _bepinex = configured_plugin_paths(getattr(self, "koi_paths", {}), _game(self))
        batches = list_plugin_operation_batches(game_root)
    except Exception as exc:
        QMessageBox.warning(self, tr("plugin.history"), _message_for_error(exc))
        return
    dialog = QDialog(self)
    dialog.setWindowTitle(tr("plugin.history"))
    dialog.resize(760, 480)
    layout = QVBoxLayout(dialog)
    listing = QListWidget(dialog)
    # The global QListWidget item style hides text because file queues paint
    # custom row widgets. History uses ordinary text items, so opt into the
    # visible plain-list style explicitly.
    listing.setObjectName("FastPlainQueue")
    for batch in batches:
        listing.addItem(f"{batch.get('batch_id')} · {batch.get('operation')} · {batch.get('status')} · {len(batch.get('items') or [])}")
    layout.addWidget(listing, 1)
    restore = QPushButton(tr("plugin.history.restore"), dialog)
    restore.setEnabled(False)
    layout.addWidget(restore)
    def update_restore_state(row: int) -> None:
        operation = str(batches[row].get("operation") or "") if 0 <= row < len(batches) else ""
        restore.setEnabled(operation in {"archive", "install", "version_switch"})
    listing.currentRowChanged.connect(update_restore_state)
    if batches:
        listing.setCurrentRow(0)
    def do_restore():
        row = listing.currentRow()
        if row < 0:
            return
        try:
            restore_plugin_operation_batch(str(batches[row].get("manifest_path") or ""))
            QMessageBox.information(dialog, tr("common.completed"), tr("plugin.operation.completed"))
            dialog.accept()
            _start_plugin_scan(self)
        except Exception as exc:
            QMessageBox.warning(dialog, tr("plugin.operation.failed"), _message_for_error(exc))
    restore.clicked.connect(do_restore)
    dialog.exec()


def add_cards_to_plugin_check_queue(window, paths: list[str], *, card_metadata: dict[str, dict[str, object]] | None = None) -> tuple[list[str], list[str]]:
    accepted, rejected = [], []
    metadata = card_metadata or {}
    existing = {str(Path(item["path"]).resolve(strict=False)).casefold() for item in getattr(window, "plugin_check_queue", [])}
    for raw in paths:
        path = Path(raw).expanduser().resolve(strict=False)
        key = str(path).casefold()
        row_meta = metadata.get(str(path), metadata.get(str(path).lower(), {})) or {}
        file_type = str(row_meta.get("file_type") or "").lower()
        if not path.is_file() or (file_type and file_type not in {"character", "coordinate", "scene"}):
            rejected.append(str(path))
            continue
        if key not in existing:
            game = str(row_meta.get("game") or "").lower()
            window.plugin_check_queue.append({"path": str(path), "game": game, "file_type": file_type})
            existing.add(key)
            accepted.append(str(path))
    if accepted:
        window.plugin_requirement_queue_revision = int(
            getattr(window, "plugin_requirement_queue_revision", 0)
        ) + 1
    _refresh_plugin_queue_label(window)
    return accepted, rejected


def _refresh_plugin_queue_label(self) -> None:
    if hasattr(self, "plugin_requirement_queue_label"):
        self.plugin_requirement_queue_label.setText(tr("plugin.requirement.queue", value1=len(getattr(self, "plugin_check_queue", []))))


def _check_plugin_requirements(self) -> None:
    queue = list(getattr(self, "plugin_check_queue", []))
    if not queue:
        QMessageBox.information(self, tr("plugin.tab.requirements"), tr("plugin.requirement.empty"))
        return
    if self.plugin_requirement_thread is not None:
        return
    revision = int(getattr(self, "plugin_requirement_queue_revision", 0))
    progress = QProgressDialog(tr("plugin.requirement.check"), tr("common.cancel"), 0, len(queue), self)
    progress.setWindowTitle(tr("plugin.tab.requirements"))
    progress.setMinimumDuration(0)
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setAutoClose(False)
    progress.setValue(0)
    progress.show()
    _set_plugin_requirement_busy(self, True)
    thread = QThread(self)
    worker = PluginRequirementWorker(
        queue,
        cache=getattr(self, "plugin_requirement_cache", {}),
    )
    worker.moveToThread(thread)
    bridge = _PluginRequirementUiBridge(self, progress, thread, queue_revision=revision)
    thread.started.connect(worker.run)
    worker.progress.connect(bridge.progress_changed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.requirements_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.requirements_failed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(bridge.thread_finished, Qt.ConnectionType.QueuedConnection)
    # ``run`` occupies the worker thread, so a queued cancel slot cannot be
    # delivered until the whole batch ends.  This slot only flips a boolean;
    # invoke it directly from the GUI thread so the worker can observe it.
    progress.canceled.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
    self.plugin_requirement_thread, self.plugin_requirement_worker, self.plugin_requirement_bridge = thread, worker, bridge
    thread.start()


def _plugin_requirement_progress(progress, current: int, total: int, path: str) -> None:
    progress.setMaximum(max(1, total))
    progress.setValue(min(current, max(1, total)))
    progress.setLabelText(f"{Path(path).name} ({current}/{total})")


def _finish_plugin_requirements(
    self,
    result,
    progress,
    *,
    queue_revision: int | None = None,
) -> None:
    progress.close()
    if isinstance(result, dict):
        rows = result.get("rows") or []
        updates = result.get("cache_updates") or {}
    else:
        rows = result or []
        updates = {}
    cache = getattr(self, "plugin_requirement_cache", None)
    if cache is None:
        cache = self.plugin_requirement_cache = {}
    cache.update(updates)
    while len(cache) > 4096:
        cache.pop(next(iter(cache)))
    if (
        queue_revision is not None
        and queue_revision != int(getattr(self, "plugin_requirement_queue_revision", 0))
    ):
        return
    self.plugin_requirement_rows = list(rows or [])
    _refresh_requirement_statuses(self)


def _fail_plugin_requirements(
    self,
    message: str,
    progress,
    *,
    queue_revision: int | None = None,
) -> None:
    progress.close()
    if (
        message != "cancelled"
        and (
            queue_revision is None
            or queue_revision == int(getattr(self, "plugin_requirement_queue_revision", 0))
        )
    ):
        QMessageBox.warning(self, tr("plugin.tab.requirements"), message)


def _set_plugin_requirement_busy(self, busy: bool) -> None:
    """Keep requirement queue actions consistent while a check is running."""
    buttons = (
        getattr(self, "plugin_requirement_check_button", None),
        getattr(self, "plugin_requirement_remove_button", None),
        getattr(self, "plugin_requirement_clear_button", None),
        getattr(self, "plugin_requirement_export_button", None),
    )
    for button in buttons:
        if button is not None:
            button.setEnabled(not busy)


def _clear_plugin_requirement_refs(self, thread, bridge=None) -> None:
    if self.plugin_requirement_thread is thread:
        self.plugin_requirement_thread = self.plugin_requirement_worker = None
        if bridge is None or self.plugin_requirement_bridge is bridge:
            self.plugin_requirement_bridge = None
    _set_plugin_requirement_busy(self, False)
    thread.deleteLater()
    if bridge is not None:
        bridge.deleteLater()


def _refresh_requirement_statuses(self) -> None:
    scan = self.plugin_scans.get(_game(self)) if hasattr(self, "plugin_scans") else None
    index = scan.guid_index() if scan else {}
    rows = []
    for row in getattr(self, "plugin_requirement_rows", []):
        item = dict(row)
        item["status"] = "installed" if scan and str(item.get("guid") or "").casefold() in index else "missing" if scan else "unscanned"
        rows.append(item)
    if hasattr(self, "plugin_requirement_model"):
        self.plugin_requirement_model.set_rows(rows)


def _show_requirement_cards(self) -> None:
    row = self.plugin_requirement_table.currentIndex().row()
    item = self.plugin_requirement_model.row_at(row)
    if not item:
        return
    QMessageBox.information(self, str(item.get("guid") or ""), "\n".join(item.get("cards", []) or []))


def _selected_requirement(self) -> dict[str, object] | None:
    return self.plugin_requirement_model.row_at(self.plugin_requirement_table.currentIndex().row())


def _open_requirement_card_location(self) -> None:
    item = _selected_requirement(self)
    cards = list(item.get("cards", []) or []) if item else []
    if cards:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(cards[0]).parent)))


def _copy_requirement_guid(self) -> None:
    item = _selected_requirement(self)
    if item:
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(str(item.get("guid") or ""))


def _remove_selected_requirement_cards(self) -> None:
    row = self.plugin_requirement_table.currentIndex().row()
    item = self.plugin_requirement_model.row_at(row)
    if not item:
        return
    targets = {str(Path(path).resolve(strict=False)).casefold() for path in item.get("cards", []) or []}
    original_count = len(self.plugin_check_queue)
    self.plugin_check_queue = [entry for entry in self.plugin_check_queue if str(Path(entry["path"]).resolve(strict=False)).casefold() not in targets]
    if len(self.plugin_check_queue) != original_count:
        self.plugin_requirement_queue_revision = int(
            getattr(self, "plugin_requirement_queue_revision", 0)
        ) + 1
    _refresh_plugin_queue_label(self)
    _check_plugin_requirements(self) if self.plugin_check_queue else _clear_plugin_requirement_rows(self)


def _clear_plugin_requirement_rows(self) -> None:
    self.plugin_requirement_rows = []
    self.plugin_requirement_model.set_rows([])


def _clear_plugin_requirement_queue(self) -> None:
    if self.plugin_check_queue:
        self.plugin_requirement_queue_revision = int(
            getattr(self, "plugin_requirement_queue_revision", 0)
        ) + 1
    self.plugin_check_queue = []
    _refresh_plugin_queue_label(self)
    _clear_plugin_requirement_rows(self)


def _export_missing_plugin_requirements(self) -> None:
    rows = [row for row in self.plugin_requirement_model.rows if row.get("kind") == "explicit" and row.get("status") == "missing"]
    if not rows:
        QMessageBox.information(self, tr("plugin.requirement.export"), tr("plugin.requirement.no_missing"))
        return
    target, _filter = QFileDialog.getSaveFileName(self, tr("plugin.requirement.export"), "missing_plugins.txt", "Text (*.txt)")
    if target:
        Path(target).write_text("\n".join(str(row["guid"]) for row in rows) + "\n", encoding="utf-8")
