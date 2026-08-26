"""Guided card dependency checking and missing Mod completion page."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
)

from app.i18n import tr
from ui.floating_scrollbars import FloatingScrollBars
from ui.queue_widgets import DropListWidget
from ui.mod_completion.check_queue import (
    add_card_folders_to_mod_check_queue,
    add_cards_to_mod_check_queue,
    add_configured_card_directory_to_mod_check_queue,
    check_mod_check_queue,
    clear_mod_check_queue,
    copy_available_mods_from_mod_check_queue,
    update_mod_check_queue_status,
)
from ui.mod_completion.cloud_actions import (
    check_mod_usage_cloud_status,
    download_mod_usage_cloud_available,
)
from ui.mod_completion.dependency_table import (
    ModUsageTableModel,
    _update_mod_usage_cloud_button_state,
    refresh_mod_usage_table,
)
from ui.mod_completion.export_actions import export_missing_mod_list_from_queue
from ui.mod_completion.help_dialog import show_mod_completion_help
from ui.mod_repository.indexing import build_global_zipmod_index_ui
from ui.mod_repository.state import (
    _global_zipmod_sources,
    _global_zipmod_status_rows,
    ensure_mod_repository_events,
)
from ui.rounded_tables import RoundedTableFrame, RoundedTableView


def _apply_card_layout(layout) -> None:
    layout.setContentsMargins(18, 14, 18, 14)
    layout.setSpacing(8)


def _mod_usage_columns() -> list[str]:
    return [
        tr("modrepo.column.card"),
        tr("modrepo.column.game"),
        tr("modrepo.column.guid"),
        tr("modrepo.column.name"),
        tr("modrepo.column.local"),
        tr("modrepo.column.cloud"),
    ]


def _configured_mod_source_available(window) -> bool:
    for source in _global_zipmod_sources(window):
        raw = str(source.get("root", "") or "").strip()
        if not raw:
            continue
        try:
            if Path(raw).is_dir():
                return True
        except OSError:
            continue
    return False


def refresh_mod_completion_index_state(window, *_args) -> None:
    rows = _global_zipmod_status_rows(window)
    total = sum(max(0, int(row.get("total_valid", 0) or 0)) for row in rows)
    updated_at = max(
        (float(row.get("updated_at", 0.0) or 0.0) for row in rows), default=0.0
    )
    busy = bool(getattr(window, "koi_zipmod_operation_busy", False))
    source_available = _configured_mod_source_available(window)

    status = getattr(window, "mod_completion_index_status", None)
    if status is not None:
        if total > 0:
            updated = (
                datetime.fromtimestamp(updated_at).strftime("%Y-%m-%d %H:%M")
                if updated_at > 0
                else tr("mod_completion.index.unknown_time")
            )
            status.setText(
                tr("mod_completion.index.ready", count=total, updated=updated)
            )
            status.setProperty("state", "ready")
        elif source_available:
            status.setText(tr("mod_completion.index.not_ready"))
            status.setProperty("state", "waiting")
        else:
            status.setText(tr("mod_completion.index.no_source"))
            status.setProperty("state", "warning")
        status.style().unpolish(status)
        status.style().polish(status)

    build_button = getattr(window, "mod_completion_build_index_button", None)
    if build_button is not None:
        build_button.setEnabled(source_available and not busy)
        build_button.setText(
            tr("mod_completion.index.rebuild")
            if total > 0
            else tr("mod_completion.index.build")
        )
    settings_button = getattr(window, "mod_completion_open_settings_button", None)
    if settings_button is not None:
        settings_button.setVisible(not source_available)
        settings_button.setEnabled(not busy)
    update_mod_check_queue_status(window)
    _update_mod_usage_cloud_button_state(window)


def _open_settings(window) -> None:
    button = getattr(window, "btn_nav_settings", None)
    if button is not None:
        button.click()


def _choose_card_files(window) -> None:
    paths, _selected = QFileDialog.getOpenFileNames(
        window,
        tr("mod_completion.queue.add_cards"),
        "",
        tr("mod_completion.queue.card_filter"),
    )
    if paths:
        add_cards_to_mod_check_queue(
            window, paths, source_label=tr("mod_completion.source.files")
        )


def _choose_card_folder(window) -> None:
    path = QFileDialog.getExistingDirectory(
        window, tr("mod_completion.queue.add_folder")
    )
    if path:
        add_card_folders_to_mod_check_queue(window, [path])


def _set_completion_scope(window, mode: str) -> None:
    mode = "selected" if str(mode) == "selected" else "all"
    window.koi_zipmod_mod_usage_scope_mode = mode
    all_button = getattr(window, "mod_completion_scope_all_button", None)
    selected_button = getattr(window, "mod_completion_scope_selected_button", None)
    if all_button is not None:
        all_button.setChecked(mode == "all")
    if selected_button is not None:
        selected_button.setChecked(mode == "selected")
    _update_mod_usage_cloud_button_state(window)


def _add_configured_source_actions(window, menu: QMenu) -> None:
    labels = {
        "character": tr("mod_completion.source.kind.character"),
        "coordinate": tr("mod_completion.source.kind.coordinate"),
        "scene": tr("mod_completion.source.kind.scene"),
    }
    for game in ("kk", "kks"):
        for kind in ("character", "coordinate", "scene"):
            action = menu.addAction(f"{game.upper()} - {labels[kind]}")
            action.triggered.connect(
                lambda _checked=False, g=game, k=kind: (
                    add_configured_card_directory_to_mod_check_queue(window, g, k)
                )
            )
        if game == "kk":
            menu.addSeparator()


def _create_mod_completion_help_button(window) -> QPushButton:
    button = QPushButton("?")
    button.setObjectName("KoiModCompletionHelpButton")
    button.setProperty("koiOutlinedButton", True)
    button.setFixedSize(30, 30)
    button.setToolTip(tr("mod_completion.help.tooltip"))
    button.setAccessibleName(tr("mod_completion.help.tooltip"))
    button.clicked.connect(lambda: show_mod_completion_help(window))
    return button


def setup_mod_completion_page(window) -> None:
    page = window.tab_mod_completion
    page.setObjectName("ModCompletionPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    index_card, index_layout = window.create_card(
        tr("mod_completion.step.index"), "KoiSharePanel"
    )
    _apply_card_layout(index_layout)
    index_row = QHBoxLayout()
    index_row.setSpacing(8)
    window.mod_completion_index_status = QLabel()
    window.mod_completion_index_status.setObjectName("ToolHintLabel")
    index_row.addWidget(window.mod_completion_index_status, 1)
    window.mod_completion_open_settings_button = QPushButton(
        tr("mod_completion.index.open_settings")
    )
    window.mod_completion_open_settings_button.clicked.connect(
        lambda: _open_settings(window)
    )
    index_row.addWidget(window.mod_completion_open_settings_button)
    window.mod_completion_build_index_button = QPushButton()
    window.mod_completion_build_index_button.setObjectName("PrimaryActionButton")
    window.mod_completion_build_index_button.clicked.connect(
        lambda: build_global_zipmod_index_ui(window)
    )
    index_row.addWidget(window.mod_completion_build_index_button)
    help_button = _create_mod_completion_help_button(window)
    index_row.addWidget(help_button)
    index_layout.addLayout(index_row)
    layout.addWidget(index_card)

    queue_card, queue_layout = window.create_card(
        tr("mod_completion.step.queue"), "KoiShareQueuePanel"
    )
    _apply_card_layout(queue_layout)
    queue_header = QHBoxLayout()
    queue_header.setSpacing(8)
    window.koi_zipmod_mod_check_queue_status = QLabel()
    window.koi_zipmod_mod_check_queue_status.setObjectName("QueueCountBadge")
    queue_header.addWidget(window.koi_zipmod_mod_check_queue_status)
    queue_header.addStretch(1)
    add_files = QPushButton(tr("mod_completion.queue.add_cards"))
    add_files.setObjectName("SecondaryActionButton")
    add_files.clicked.connect(lambda: _choose_card_files(window))
    queue_header.addWidget(add_files)
    add_folder = QPushButton(tr("mod_completion.queue.add_folder"))
    add_folder.setObjectName("SecondaryActionButton")
    add_folder.clicked.connect(lambda: _choose_card_folder(window))
    queue_header.addWidget(add_folder)
    configured_button = QPushButton(tr("mod_completion.queue.add_game_directory"))
    configured_button.setObjectName("SecondaryActionButton")
    configured_menu = QMenu(configured_button)
    configured_menu.setObjectName("ModCompletionSourceMenu")
    _add_configured_source_actions(window, configured_menu)
    configured_button.setMenu(configured_menu)
    queue_header.addWidget(configured_button)
    window.koi_zipmod_mod_check_button = QPushButton(
        tr("mod_completion.queue.check")
    )
    window.koi_zipmod_mod_check_button.setObjectName("PrimaryActionButton")
    window.koi_zipmod_mod_check_button.clicked.connect(
        lambda: check_mod_check_queue(window)
    )
    queue_header.addWidget(window.koi_zipmod_mod_check_button)
    window.koi_zipmod_mod_queue_clear_button = QPushButton(
        tr("mod_completion.queue.clear")
    )
    window.koi_zipmod_mod_queue_clear_button.setObjectName(
        "SecondaryActionButton"
    )
    window.koi_zipmod_mod_queue_clear_button.clicked.connect(
        lambda: clear_mod_check_queue(window)
    )
    queue_header.addWidget(window.koi_zipmod_mod_queue_clear_button)
    queue_layout.addLayout(queue_header)

    window.koi_zipmod_mod_check_queue = DropListWidget(window, placeholder_text="")
    window.koi_zipmod_mod_check_queue.set_fast_plain_queue_items()
    window.koi_zipmod_mod_check_queue.setMinimumHeight(150)
    window.koi_zipmod_mod_check_queue.setMaximumHeight(210)
    window.koi_zipmod_mod_check_queue.set_folder_drop_scan(
        True,
        recursive=True,
        file_filter=lambda path: Path(path).suffix.lower() == ".png",
    )
    window.koi_zipmod_mod_check_queue.set_drop_paths_handler(
        lambda paths: add_cards_to_mod_check_queue(
            window, paths, source_label=tr("modrepo.source.drag")
        )
    )
    window.koi_zipmod_mod_check_queue.set_folder_drop_handler(
        lambda folders: add_card_folders_to_mod_check_queue(window, folders)
    )
    window.koi_zipmod_mod_check_queue.queueChanged.connect(
        lambda: update_mod_check_queue_status(window)
    )
    queue_layout.addWidget(window.koi_zipmod_mod_check_queue)
    layout.addWidget(queue_card)

    result_card, result_layout = window.create_card(
        tr("mod_completion.step.complete"), "KoiShareQueuePanel"
    )
    _apply_card_layout(result_layout)
    result_card.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
    )
    result_header = QHBoxLayout()
    result_header.setSpacing(8)
    window.koi_zipmod_mod_usage_summary = QLabel(tr("modrepo.table.initial"))
    window.koi_zipmod_mod_usage_summary.setObjectName("ToolHintLabel")
    result_header.addWidget(window.koi_zipmod_mod_usage_summary, 1)
    window.koi_zipmod_mod_usage_filter = QComboBox()
    window.koi_zipmod_mod_usage_filter.setObjectName("ValueComboBox")
    window.koi_zipmod_mod_usage_filter.setProperty(
        "modCompletionUsageFilter", True
    )
    for key in (
        "all",
        "missing",
        "available",
        "not_found",
        "cloud_available",
        "cloud_checked",
        "installed",
    ):
        window.koi_zipmod_mod_usage_filter.addItem(
            tr(f"modrepo.filter.{key}"), key
        )
    missing_index = window.koi_zipmod_mod_usage_filter.findData("missing")
    window.koi_zipmod_mod_usage_filter.setCurrentIndex(max(0, missing_index))
    window.koi_zipmod_mod_usage_filter.currentIndexChanged.connect(
        lambda _index: refresh_mod_usage_table(window)
    )
    result_header.addWidget(window.koi_zipmod_mod_usage_filter)

    window.mod_completion_scope_all_button = QPushButton(
        tr("mod_completion.scope.all")
    )
    window.mod_completion_scope_selected_button = QPushButton(
        tr("mod_completion.scope.selected")
    )
    for button in (
        window.mod_completion_scope_all_button,
        window.mod_completion_scope_selected_button,
    ):
        button.setObjectName("SecondaryActionButton")
        button.setCheckable(True)
    window.mod_completion_scope_all_button.clicked.connect(
        lambda: _set_completion_scope(window, "all")
    )
    window.mod_completion_scope_selected_button.clicked.connect(
        lambda: _set_completion_scope(window, "selected")
    )
    result_header.addWidget(window.mod_completion_scope_all_button)
    result_header.addWidget(window.mod_completion_scope_selected_button)

    window.koi_zipmod_mod_copy_button = QPushButton(
        tr("modrepo.completion.copy_to_game")
    )
    window.koi_zipmod_mod_copy_button.setObjectName("SecondaryActionButton")
    window.koi_zipmod_mod_copy_button.clicked.connect(
        lambda: copy_available_mods_from_mod_check_queue(window)
    )
    result_header.addWidget(window.koi_zipmod_mod_copy_button)
    window.koi_zipmod_cloud_status_button = QPushButton(
        tr("mod_completion.complete.cloud_check")
    )
    window.koi_zipmod_cloud_status_button.setObjectName(
        "SecondaryActionButton"
    )
    window.koi_zipmod_cloud_status_button.clicked.connect(
        lambda: check_mod_usage_cloud_status(window)
    )
    result_header.addWidget(window.koi_zipmod_cloud_status_button)
    window.koi_zipmod_cloud_download_button = QPushButton(
        tr("mod_completion.complete.cloud_download")
    )
    window.koi_zipmod_cloud_download_button.setObjectName(
        "SecondaryActionButton"
    )
    window.koi_zipmod_cloud_download_button.clicked.connect(
        lambda: download_mod_usage_cloud_available(window)
    )
    result_header.addWidget(window.koi_zipmod_cloud_download_button)
    window.koi_zipmod_export_missing_list_button = QPushButton(
        tr("mod_completion.complete.export")
    )
    window.koi_zipmod_export_missing_list_button.setObjectName(
        "SecondaryActionButton"
    )
    window.koi_zipmod_export_missing_list_button.clicked.connect(
        lambda: export_missing_mod_list_from_queue(window)
    )
    result_header.addWidget(window.koi_zipmod_export_missing_list_button)
    result_layout.addLayout(result_header)

    window.koi_zipmod_result_stack = QStackedWidget()
    window.koi_zipmod_mod_usage_table_frame = RoundedTableFrame()
    window.koi_zipmod_mod_usage_table = RoundedTableView(
        window.koi_zipmod_mod_usage_table_frame
    )
    window.koi_zipmod_mod_usage_table.setObjectName("ModUsageTable")
    columns = _mod_usage_columns()
    window.koi_zipmod_mod_usage_model = ModUsageTableModel(
        columns, window.koi_zipmod_mod_usage_table
    )
    window.koi_zipmod_mod_usage_table.setModel(window.koi_zipmod_mod_usage_model)
    window.koi_zipmod_mod_usage_table.setEditTriggers(
        QAbstractItemView.EditTrigger.NoEditTriggers
    )
    window.koi_zipmod_mod_usage_table.setSelectionBehavior(
        QAbstractItemView.SelectionBehavior.SelectRows
    )
    window.koi_zipmod_mod_usage_table.setSelectionMode(
        QAbstractItemView.SelectionMode.ExtendedSelection
    )
    window.koi_zipmod_mod_usage_table.setAlternatingRowColors(True)
    window.koi_zipmod_mod_usage_table.setSortingEnabled(True)
    window.koi_zipmod_mod_usage_table.setHorizontalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel
    )
    window.koi_zipmod_mod_usage_table.verticalHeader().setDefaultSectionSize(28)
    header = window.koi_zipmod_mod_usage_table.horizontalHeader()
    header.setStretchLastSection(True)
    header.setMinimumSectionSize(70)
    header.setFixedHeight(28)
    for column in range(len(columns)):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    for column, width in enumerate((220, 70, 230, 260, 100, 110)):
        window.koi_zipmod_mod_usage_table.setColumnWidth(column, width)
    selection = window.koi_zipmod_mod_usage_table.selectionModel()
    if selection is not None:
        selection.selectionChanged.connect(
            lambda *_args: _update_mod_usage_cloud_button_state(window)
        )
    window.koi_zipmod_mod_usage_floating_scrollbars = FloatingScrollBars(
        window.koi_zipmod_mod_usage_table
    )
    window.koi_zipmod_mod_usage_table_frame.addWidget(
        window.koi_zipmod_mod_usage_table
    )
    window.koi_zipmod_result_stack.addWidget(
        window.koi_zipmod_mod_usage_table_frame
    )
    result_layout.addWidget(window.koi_zipmod_result_stack, 1)

    progress_row = QHBoxLayout()
    window.koi_zipmod_cloud_download_progress_label = QLabel(
        tr("modrepo.download.initial")
    )
    window.koi_zipmod_cloud_download_progress_label.setObjectName(
        "TaskProgressLabel"
    )
    window.koi_zipmod_cloud_download_progress_bar = QProgressBar()
    window.koi_zipmod_cloud_download_progress_bar.setObjectName("TaskProgressBar")
    window.koi_zipmod_cloud_download_progress_bar.setRange(0, 1)
    window.koi_zipmod_cloud_download_progress_bar.setValue(0)
    window.koi_zipmod_cloud_download_progress_bar.setFixedHeight(24)
    window.koi_zipmod_cloud_download_progress_label.hide()
    window.koi_zipmod_cloud_download_progress_bar.hide()
    progress_row.addWidget(window.koi_zipmod_cloud_download_progress_label)
    progress_row.addWidget(window.koi_zipmod_cloud_download_progress_bar, 1)
    result_layout.addLayout(progress_row)
    layout.addWidget(result_card, 1)

    window.koi_zipmod_mod_check_queue_metadata = {}
    window.koi_zipmod_mod_check_reports = {}
    window.koi_zipmod_mod_usage_rows = []
    window.koi_zipmod_mod_check_thread = None
    window.koi_zipmod_mod_check_worker = None
    window.koi_zipmod_mod_check_bridge = None
    window.koi_zipmod_mod_check_preparation = None
    window.koi_zipmod_mod_check_active_paths = None
    window.koi_zipmod_mod_check_progress = None
    window.koi_zipmod_cloud_status_worker = None
    window.koi_zipmod_cloud_download_worker = None
    window.koi_zipmod_card_folder_scan_active = False
    window.koi_zipmod_mod_usage_scope_mode = "all"
    if not hasattr(window, "koi_zipmod_busy_controls"):
        window.koi_zipmod_busy_controls = []
    window.koi_zipmod_busy_controls.extend(
        [
            add_files,
            add_folder,
            configured_button,
            window.koi_zipmod_mod_check_button,
            window.koi_zipmod_mod_queue_clear_button,
            window.koi_zipmod_mod_copy_button,
            window.koi_zipmod_cloud_status_button,
            window.koi_zipmod_cloud_download_button,
            window.koi_zipmod_export_missing_list_button,
            window.mod_completion_build_index_button,
        ]
    )
    _set_completion_scope(window, "all")
    update_mod_check_queue_status(window)

    events = ensure_mod_repository_events(window)
    events.busyChanged.connect(
        lambda _busy, _message: refresh_mod_completion_index_state(window)
    )
    events.indexChanged.connect(
        lambda _result: refresh_mod_completion_index_state(window)
    )
    events.indexBuildFailed.connect(
        lambda _error: refresh_mod_completion_index_state(window)
    )
    refresh_mod_completion_index_state(window)


def open_mod_completion_page(window) -> None:
    stack = getattr(window, "content_stack", None)
    page = getattr(window, "tab_mod_completion", None)
    if stack is None or page is None:
        return
    index = stack.indexOf(page)
    if index < 0:
        return
    switch_page = getattr(window, "switch_page", None)
    if callable(switch_page):
        switch_page(index)
    else:
        stack.setCurrentIndex(index)
