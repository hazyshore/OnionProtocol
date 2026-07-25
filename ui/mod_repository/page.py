"""Mod repository page construction and workbench navigation."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QProgressBar,
    QComboBox,
    QSizePolicy,
    QStackedWidget,
    QTableView,
    QTableWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from ui.floating_scrollbars import FloatingScrollBars

from ui.queue_widgets import DropListWidget


from ui.mod_repository.check_queue import (
    add_cards_to_mod_check_queue,
    add_card_folders_to_mod_check_queue,
    add_game_character_cards_to_mod_check_queue,
    check_mod_check_queue,
    clear_mod_check_queue,
    copy_available_mods_from_mod_check_queue,
    update_mod_check_queue_status,
)
from ui.mod_repository.dependency_table import ModUsageTableModel

from ui.mod_repository.cloud_actions import (
    check_mod_usage_cloud_status,
    download_mod_usage_cloud_available,
)

from ui.mod_repository.common import _fit_zipmod_badge_label

from ui.mod_repository.dependency_table import (
    _update_mod_usage_cloud_button_state,
    refresh_mod_usage_table,
)

from ui.mod_repository.export_actions import (
    export_missing_mod_list_from_queue,
    export_mods_from_missing_mod_list,
)

from ui.mod_repository.indexing import (
    build_global_zipmod_index_ui,
    clear_zipmod_cache_ui,
    organize_zipmods_by_author_ui,
    show_global_zipmod_index_status,
)

from ui.mod_repository.preview import (
    _apply_zipmod_preview_header_height,
    _on_zipmod_preview_search_changed,
    _refresh_zipmod_preview_from_global_cache,
    _update_zipmod_reveal_button_state,
    reveal_selected_zipmod_in_folder,
)

from ui.mod_repository.state import (
    _invalidate_zipmod_status_cache,
    _update_zipmod_author_organize_button_state,
)
from ui.mod_repository.unused_archive import move_unused_zipmods_to_repository_ui


def _mod_usage_columns() -> list[str]:
    return [tr("modrepo.column.card"), tr("modrepo.column.game"), tr("modrepo.column.guid"), tr("modrepo.column.name"), tr("modrepo.column.local"), tr("modrepo.column.cloud")]


def _sync_zipmod_workbench_chrome(self) -> None:
    stack = getattr(self, "koi_zipmod_workbench_stack", None)
    index = int(stack.currentIndex()) if stack is not None else 0
    is_preview = index == 1

    title = getattr(self, "koi_zipmod_workbench_title", None)
    if title is not None:
        title.setText(tr("modrepo.workbench.preview") if is_preview else tr("modrepo.workbench.queue"))

    badge = getattr(self, "koi_zipmod_workbench_face_badge", None)
    if badge is not None:
        badge.setText(tr("modrepo.workbench.index_view") if is_preview else tr("modrepo.workbench.check_view"))
        _fit_zipmod_badge_label(badge)

    queue_status = getattr(self, "koi_zipmod_mod_check_queue_status", None)
    if queue_status is not None:
        _fit_zipmod_badge_label(queue_status)

    switch_button = getattr(self, "koi_zipmod_workbench_flip_button", None)
    if switch_button is not None:
        switch_button.setText(tr("modrepo.workbench.show_queue") if is_preview else tr("modrepo.workbench.show_preview"))
        switch_button.setToolTip(tr("modrepo.workbench.front") if is_preview else tr("modrepo.workbench.back"))
    for button in (
        getattr(self, "koi_zipmod_add_kk_cards_button", None),
        getattr(self, "koi_zipmod_add_kks_cards_button", None),
        getattr(self, "koi_zipmod_mod_check_button", None),
        getattr(self, "koi_zipmod_mod_queue_clear_button", None),
    ):
        if button is not None:
            button.setVisible(not is_preview)
    for widget in (
        getattr(self, "koi_zipmod_preview_info", None),
        getattr(self, "koi_zipmod_guid_search_label", None),
        getattr(self, "koi_zipmod_guid_search", None),
        getattr(self, "koi_zipmod_reveal_button", None),
    ):
        if widget is not None:
            widget.setVisible(is_preview)
    for widget in (
        getattr(self, "koi_zipmod_mod_check_button", None),
        getattr(self, "koi_zipmod_mod_queue_clear_button", None),
        getattr(self, "koi_zipmod_guid_search_label", None),
        getattr(self, "koi_zipmod_reveal_button", None),
    ):
        if widget is not None:
            try:
                widget.setFixedWidth(max(1, widget.sizeHint().width()))
            except RuntimeError:
                pass


def _set_zipmod_workbench_face(self, index: int, *, animated: bool = True) -> None:
    stack = getattr(self, "koi_zipmod_workbench_stack", None)
    if stack is None:
        return
    target = 1 if int(index or 0) == 1 else 0
    if stack.currentIndex() == target:
        _sync_zipmod_workbench_chrome(self)
        return

    switch_button = getattr(self, "koi_zipmod_workbench_flip_button", None)
    if not animated or not stack.isVisible() or stack.width() <= 8:
        stack.setCurrentIndex(target)
        _sync_zipmod_workbench_chrome(self)
        return

    if getattr(self, "koi_zipmod_workbench_animating", False):
        return
    self.koi_zipmod_workbench_animating = True
    if switch_button is not None:
        switch_button.setEnabled(False)

    natural_width = max(stack.width(), 320)
    stack.setMinimumWidth(0)
    stack.setMaximumWidth(natural_width)

    collapse = QPropertyAnimation(stack, b"maximumWidth", stack)
    collapse.setDuration(120)
    collapse.setStartValue(natural_width)
    collapse.setEndValue(1)
    collapse.setEasingCurve(QEasingCurve.Type.InCubic)

    expand = QPropertyAnimation(stack, b"maximumWidth", stack)
    expand.setDuration(150)
    expand.setStartValue(1)
    expand.setEndValue(natural_width)
    expand.setEasingCurve(QEasingCurve.Type.OutCubic)

    def switch_face() -> None:
        stack.setCurrentIndex(target)
        _sync_zipmod_workbench_chrome(self)
        expand.start()

    def finish() -> None:
        stack.setMaximumWidth(16777215)
        self.koi_zipmod_workbench_animating = False
        if switch_button is not None:
            switch_button.setEnabled(True)
        if target == 1:
            _update_zipmod_reveal_button_state(self)

    collapse.finished.connect(switch_face)
    expand.finished.connect(finish)
    self.koi_zipmod_workbench_collapse_animation = collapse
    self.koi_zipmod_workbench_expand_animation = expand
    collapse.start()


def toggle_zipmod_workbench_face(self) -> None:
    stack = getattr(self, "koi_zipmod_workbench_stack", None)
    if stack is None:
        return
    _set_zipmod_workbench_face(
        self, 0 if stack.currentIndex() == 1 else 1, animated=True
    )


def setup_koi_zipmod_page(window):
    self = window
    self.koi_zipmod_set_workbench_face = lambda index, animated=True: (
        _set_zipmod_workbench_face(
            self,
            index,
            animated=animated,
        )
    )
    self.tab_koi_zipmod.setObjectName("KoiZipmodPage")
    layout = QVBoxLayout(self.tab_koi_zipmod)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_actions, actions_layout = self.create_card(tr("modrepo.scan.title"), "KoiSharePanel")
    _apply_zipmod_card_layout(actions_layout)
    hint = QLabel(
        tr("modrepo.scan.hint")
    )
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    actions_layout.addWidget(hint)
    row = QHBoxLayout()
    btn_global = QPushButton(tr("modrepo.scan.build"))
    btn_global.setObjectName("PrimaryActionButton")
    btn_global.clicked.connect(lambda: build_global_zipmod_index_ui(self))
    btn_status = QPushButton(tr("modrepo.scan.status"))
    btn_status.clicked.connect(lambda: show_global_zipmod_index_status(self))
    btn_author = QPushButton(tr("modrepo.scan.organize"))
    btn_author.clicked.connect(lambda: organize_zipmods_by_author_ui(self))
    btn_move_unused = QPushButton(tr("modrepo.scan.unused"))
    btn_move_unused.clicked.connect(lambda: move_unused_zipmods_to_repository_ui(self))
    btn_cache = QPushButton(tr("modrepo.scan.clear"))
    btn_cache.clicked.connect(lambda: clear_zipmod_cache_ui(self))
    self.koi_zipmod_import_missing_list_button = QPushButton(tr("modrepo.scan.export_list"))
    self.koi_zipmod_import_missing_list_button.clicked.connect(
        lambda: export_mods_from_missing_mod_list(self)
    )
    for button in (
        btn_global,
        btn_status,
        btn_author,
        btn_move_unused,
        btn_cache,
        self.koi_zipmod_import_missing_list_button,
    ):
        button.setFixedHeight(30)
    self.koi_zipmod_operation_busy = False
    self.koi_zipmod_busy_controls = [
        btn_global,
        btn_status,
        btn_cache,
        btn_move_unused,
        self.koi_zipmod_import_missing_list_button,
    ]
    self.koi_zipmod_author_sort_button = btn_author
    self.koi_zipmod_move_unused_button = btn_move_unused
    row.addWidget(btn_global)
    row.addWidget(btn_status)
    row.addWidget(btn_author)
    row.addWidget(btn_move_unused)
    row.addWidget(btn_cache)
    row.addWidget(self.koi_zipmod_import_missing_list_button)
    row.addStretch(1)
    self.koi_zipmod_workbench_flip_button = QPushButton(tr("modrepo.workbench.show_preview"))
    self.koi_zipmod_workbench_flip_button.setObjectName("ZipmodWorkbenchFlipButton")
    self.koi_zipmod_workbench_flip_button.setFixedHeight(30)
    self.koi_zipmod_workbench_flip_button.clicked.connect(
        lambda: toggle_zipmod_workbench_face(self)
    )
    row.addWidget(self.koi_zipmod_workbench_flip_button)
    actions_layout.addLayout(row)
    layout.addWidget(group_actions)

    group_workbench, workbench_layout = self.create_card("", "KoiShareQueuePanel")
    _apply_zipmod_card_layout(workbench_layout)
    workbench_layout.setSpacing(5)
    group_workbench.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
    )
    group_workbench.setMinimumHeight(320)

    workbench_header = QHBoxLayout()
    workbench_header.setContentsMargins(0, 0, 0, 0)
    workbench_header.setSpacing(8)
    self.koi_zipmod_workbench_title = QLabel(tr("modrepo.workbench.queue"))
    self.koi_zipmod_workbench_title.setObjectName("CardTitle")
    self.koi_zipmod_workbench_title.setFixedHeight(26)
    self.koi_zipmod_workbench_title.setAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )
    workbench_header.addWidget(
        self.koi_zipmod_workbench_title, 0, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_workbench_face_badge = QLabel(tr("modrepo.workbench.check_view"))
    self.koi_zipmod_workbench_face_badge.setObjectName("QueueCountBadge")
    self.koi_zipmod_workbench_face_badge.setFixedHeight(26)
    self.koi_zipmod_workbench_face_badge.setAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_workbench_face_badge.setSizePolicy(
        QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
    )
    workbench_header.addWidget(
        self.koi_zipmod_workbench_face_badge, 0, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_mod_check_queue_status = QLabel(tr("modrepo.queue.initial"))
    self.koi_zipmod_mod_check_queue_status.setObjectName("QueueCountBadge")
    self.koi_zipmod_mod_check_queue_status.setFixedHeight(26)
    self.koi_zipmod_mod_check_queue_status.setAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_mod_check_queue_status.setSizePolicy(
        QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
    )
    workbench_header.addWidget(
        self.koi_zipmod_mod_check_queue_status, 0, Qt.AlignmentFlag.AlignVCenter
    )
    workbench_header.addStretch(1)

    self.koi_zipmod_add_kk_cards_button = QPushButton(tr("modrepo.queue.add_kk"))
    self.koi_zipmod_add_kk_cards_button.clicked.connect(
        lambda: add_game_character_cards_to_mod_check_queue(self, "kk")
    )
    self.koi_zipmod_add_kks_cards_button = QPushButton(tr("modrepo.queue.add_kks"))
    self.koi_zipmod_add_kks_cards_button.clicked.connect(
        lambda: add_game_character_cards_to_mod_check_queue(self, "kks")
    )
    self.koi_zipmod_export_missing_list_button = QPushButton(tr("modrepo.queue.export_missing"))
    self.koi_zipmod_export_missing_list_button.clicked.connect(
        lambda: export_missing_mod_list_from_queue(self)
    )
    for button in (
        self.koi_zipmod_add_kk_cards_button,
        self.koi_zipmod_add_kks_cards_button,
    ):
        button.setFixedHeight(26)
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        workbench_header.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_export_missing_list_button.setFixedHeight(28)
    self.koi_zipmod_export_missing_list_button.setSizePolicy(
        QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
    )

    self.koi_zipmod_preview_info = QLabel(
        tr("modrepo.preview.empty")
    )
    self.koi_zipmod_preview_info.setObjectName("ToolHintLabel")
    self.koi_zipmod_preview_info.setFixedHeight(26)
    self.koi_zipmod_preview_info.setAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_preview_info.setWordWrap(False)
    self.koi_zipmod_preview_info.setSizePolicy(
        QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
    )
    workbench_header.addWidget(
        self.koi_zipmod_preview_info, 1, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_mod_check_button = QPushButton(tr("modrepo.queue.check"))
    self.koi_zipmod_mod_check_button.clicked.connect(
        lambda: check_mod_check_queue(self)
    )
    self.koi_zipmod_mod_copy_button = QPushButton(tr("modrepo.queue.copy"))
    self.koi_zipmod_mod_copy_button.clicked.connect(
        lambda: copy_available_mods_from_mod_check_queue(self)
    )
    self.koi_zipmod_mod_queue_clear_button = QPushButton(tr("modrepo.queue.clear"))
    self.koi_zipmod_mod_queue_clear_button.clicked.connect(
        lambda: clear_mod_check_queue(self)
    )
    for button in (
        self.koi_zipmod_mod_check_button,
        self.koi_zipmod_mod_queue_clear_button,
    ):
        button.setFixedHeight(26)
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        workbench_header.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_mod_copy_button.setFixedHeight(28)
    self.koi_zipmod_mod_copy_button.setSizePolicy(
        QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
    )
    self.koi_zipmod_guid_search_label = QLabel(tr("modrepo.search.label"))
    self.koi_zipmod_guid_search_label.setFixedHeight(26)
    self.koi_zipmod_guid_search_label.setAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_guid_search_label.setSizePolicy(
        QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
    )
    workbench_header.addWidget(
        self.koi_zipmod_guid_search_label, 0, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_guid_search = QLineEdit()
    self.koi_zipmod_guid_search.setPlaceholderText(tr("modrepo.search.placeholder"))
    self.koi_zipmod_guid_search.setClearButtonEnabled(True)
    self.koi_zipmod_guid_search.setMinimumWidth(260)
    self.koi_zipmod_guid_search.setMaximumWidth(420)
    self.koi_zipmod_guid_search.setFixedHeight(26)
    self.koi_zipmod_guid_search.setSizePolicy(
        QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
    )
    workbench_header.addWidget(
        self.koi_zipmod_guid_search, 0, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_reveal_button = QPushButton(tr("modrepo.reveal"))
    self.koi_zipmod_reveal_button.setFixedHeight(26)
    self.koi_zipmod_reveal_button.setSizePolicy(
        QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
    )
    self.koi_zipmod_reveal_button.setEnabled(False)
    self.koi_zipmod_reveal_button.clicked.connect(
        lambda: reveal_selected_zipmod_in_folder(self)
    )
    workbench_header.addWidget(
        self.koi_zipmod_reveal_button, 0, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_busy_controls.append(self.koi_zipmod_reveal_button)
    workbench_layout.addLayout(workbench_header)
    self.koi_zipmod_busy_controls.extend(
        [
            self.koi_zipmod_add_kk_cards_button,
            self.koi_zipmod_add_kks_cards_button,
            self.koi_zipmod_export_missing_list_button,
        ]
    )

    self.koi_zipmod_workbench_stack = QStackedWidget()
    self.koi_zipmod_workbench_stack.setObjectName("ZipmodWorkbenchStack")
    self.koi_zipmod_workbench_stack.setContentsMargins(0, 0, 0, 0)
    self.koi_zipmod_workbench_stack.setMinimumHeight(240)
    self.koi_zipmod_workbench_stack.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
    )
    self.koi_zipmod_workbench_animating = False

    mod_queue_face = QWidget()
    mod_queue_face.setObjectName("ZipmodWorkbenchFace")
    mod_queue_layout = QVBoxLayout(mod_queue_face)
    mod_queue_layout.setContentsMargins(0, 0, 0, 0)
    mod_queue_layout.setSpacing(0)
    self.koi_zipmod_mod_check_queue = DropListWidget(
        self,
        placeholder_text="",
    )
    self.koi_zipmod_mod_check_queue.set_fast_plain_queue_items()
    self.koi_zipmod_mod_check_queue.setMinimumHeight(226)
    self.koi_zipmod_mod_check_queue.set_folder_drop_scan(
        True,
        recursive=True,
        file_filter=lambda path: Path(path).suffix.lower() == ".png",
    )
    self.koi_zipmod_mod_check_queue.set_drop_paths_handler(
        lambda paths: add_cards_to_mod_check_queue(self, paths, source_label=tr("modrepo.source.drag"))
    )
    self.koi_zipmod_mod_check_queue.set_folder_drop_handler(
        lambda folders: add_card_folders_to_mod_check_queue(self, folders)
    )
    self.koi_zipmod_mod_check_queue.queueChanged.connect(
        lambda: update_mod_check_queue_status(self)
    )
    self.koi_zipmod_mod_check_queue.folderScanFinished.connect(
        lambda added, scanned, folder: self.log(
            tr("modrepo.queue.scanned", scanned=scanned, added=added)
        )
    )
    self.koi_zipmod_mod_check_queue_metadata = {}
    self.koi_zipmod_mod_check_reports = {}
    self.koi_zipmod_mod_check_thread = None
    self.koi_zipmod_mod_check_worker = None
    self.koi_zipmod_mod_check_bridge = None
    self.koi_zipmod_mod_check_preparation = None
    self.koi_zipmod_mod_check_active_paths = None
    self.koi_zipmod_mod_check_progress = None
    mod_queue_layout.addWidget(self.koi_zipmod_mod_check_queue)
    self.koi_zipmod_busy_controls.extend(
        [
            self.koi_zipmod_mod_check_button,
            self.koi_zipmod_mod_copy_button,
            self.koi_zipmod_mod_queue_clear_button,
        ]
    )
    update_mod_check_queue_status(self)

    preview_face = QWidget()
    preview_face.setObjectName("ZipmodWorkbenchFace")
    preview_layout = QVBoxLayout(preview_face)
    preview_layout.setContentsMargins(0, 0, 0, 0)
    preview_layout.setSpacing(0)

    self.koi_zipmod_preview_search_timer = QTimer(self)
    self.koi_zipmod_preview_search_timer.setSingleShot(True)
    self.koi_zipmod_preview_search_timer.setInterval(260)
    self.koi_zipmod_preview_search_timer.timeout.connect(
        lambda: _refresh_zipmod_preview_from_global_cache(self)
    )
    self.koi_zipmod_guid_search.textChanged.connect(
        lambda text: _on_zipmod_preview_search_changed(self, text)
    )

    self.koi_zipmod_preview_table = QTableWidget()
    self.koi_zipmod_preview_table.setObjectName("ZipmodPreviewTable")
    self.koi_zipmod_preview_table.setColumnCount(9)
    self.koi_zipmod_preview_table.setHorizontalHeaderLabels(
        [
            tr("modrepo.column.source"),
            tr("modrepo.column.guid"),
            tr("modrepo.column.name"),
            tr("modrepo.column.version"),
            tr("modrepo.column.author"),
            tr("modrepo.column.status"),
            tr("modrepo.column.file"),
            tr("modrepo.column.relative_path"),
            tr("modrepo.column.full_path"),
        ]
    )
    self.koi_zipmod_preview_table.setEditTriggers(
        QAbstractItemView.EditTrigger.NoEditTriggers
    )
    self.koi_zipmod_preview_table.setSelectionBehavior(
        QAbstractItemView.SelectionBehavior.SelectRows
    )
    self.koi_zipmod_preview_table.setSelectionMode(
        QAbstractItemView.SelectionMode.SingleSelection
    )
    self.koi_zipmod_preview_table.itemSelectionChanged.connect(
        lambda: _update_zipmod_reveal_button_state(self)
    )
    self.koi_zipmod_preview_table.setAlternatingRowColors(True)
    self.koi_zipmod_preview_table.setSortingEnabled(True)
    self.koi_zipmod_preview_table.setHorizontalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    self.koi_zipmod_preview_table.setHorizontalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel
    )
    self.koi_zipmod_preview_table.setMinimumHeight(190)
    self.koi_zipmod_preview_table.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
    )
    header = self.koi_zipmod_preview_table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setMinimumSectionSize(70)
    _apply_zipmod_preview_header_height(self)
    for column in range(8):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    self.koi_zipmod_preview_table.setColumnWidth(0, 110)
    self.koi_zipmod_preview_table.setColumnWidth(1, 150)
    self.koi_zipmod_preview_table.setColumnWidth(2, 180)
    self.koi_zipmod_preview_table.setColumnWidth(3, 110)
    self.koi_zipmod_preview_table.setColumnWidth(4, 120)
    self.koi_zipmod_preview_table.setColumnWidth(5, 90)
    self.koi_zipmod_preview_table.setColumnWidth(6, 220)
    self.koi_zipmod_preview_table.setColumnWidth(7, 420)
    self.koi_zipmod_preview_table.setColumnHidden(8, True)
    self.koi_zipmod_preview_floating_scrollbars = FloatingScrollBars(
        self.koi_zipmod_preview_table
    )
    preview_layout.addWidget(self.koi_zipmod_preview_table)
    self.koi_zipmod_preview_rows = []
    self.koi_zipmod_preview_all_rows = []
    self.koi_zipmod_preview_mode = "global_cache"
    self.koi_zipmod_preview_summary = ""
    self.koi_zipmod_preview_default_rows = []
    self.koi_zipmod_preview_default_total = 0
    self.koi_zipmod_preview_render_signature = None
    self.koi_zipmod_preview_query_seq = 0
    self.koi_zipmod_preview_query_threads = []
    self.koi_zipmod_preview_query_jobs = []
    _invalidate_zipmod_status_cache(self)
    _update_zipmod_author_organize_button_state(self)
    update_mod_check_queue_status(self)

    self.koi_zipmod_workbench_stack.addWidget(mod_queue_face)
    self.koi_zipmod_workbench_stack.addWidget(preview_face)
    self.koi_zipmod_workbench_stack.setCurrentIndex(0)
    workbench_layout.addWidget(self.koi_zipmod_workbench_stack)
    _sync_zipmod_workbench_chrome(self)
    QTimer.singleShot(0, lambda: _sync_zipmod_workbench_chrome(self))
    QTimer.singleShot(0, lambda: _apply_zipmod_preview_header_height(self))
    layout.addWidget(group_workbench)

    group_result, result_layout = self.create_card("", "KoiShareQueuePanel")
    _apply_zipmod_card_layout(result_layout)
    group_result.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
    )
    result_header = QHBoxLayout()
    result_header.setContentsMargins(0, 0, 0, 0)
    result_header.setSpacing(8)
    result_title = QLabel(tr("modrepo.dependencies.title"))
    result_title.setObjectName("CardTitle")
    result_header.addWidget(result_title)
    self.koi_zipmod_mod_usage_summary = QLabel(tr("modrepo.table.initial"))
    self.koi_zipmod_mod_usage_summary.setObjectName("ToolHintLabel")
    result_header.addWidget(self.koi_zipmod_mod_usage_summary)
    result_header.addStretch(1)
    self.koi_zipmod_mod_usage_filter = QComboBox()
    self.koi_zipmod_mod_usage_filter.setObjectName("ValueComboBox")
    self.koi_zipmod_mod_usage_filter.addItem(tr("modrepo.filter.all"), "all")
    self.koi_zipmod_mod_usage_filter.addItem(tr("modrepo.filter.missing"), "missing")
    self.koi_zipmod_mod_usage_filter.addItem(tr("modrepo.filter.available"), "available")
    self.koi_zipmod_mod_usage_filter.addItem(tr("modrepo.filter.not_found"), "not_found")
    self.koi_zipmod_mod_usage_filter.addItem(tr("modrepo.filter.cloud_available"), "cloud_available")
    self.koi_zipmod_mod_usage_filter.addItem(tr("modrepo.filter.cloud_checked"), "cloud_checked")
    self.koi_zipmod_mod_usage_filter.addItem(tr("modrepo.filter.installed"), "installed")
    missing_filter_index = self.koi_zipmod_mod_usage_filter.findData("missing")
    if missing_filter_index >= 0:
        self.koi_zipmod_mod_usage_filter.setCurrentIndex(missing_filter_index)
    self.koi_zipmod_mod_usage_filter.currentIndexChanged.connect(
        lambda _index: refresh_mod_usage_table(self)
    )
    self.koi_zipmod_mod_usage_filter.setFixedHeight(28)
    result_header.addWidget(
        self.koi_zipmod_mod_usage_filter, 0, Qt.AlignmentFlag.AlignVCenter
    )
    result_header.addWidget(
        self.koi_zipmod_export_missing_list_button, 0, Qt.AlignmentFlag.AlignVCenter
    )
    result_header.addWidget(
        self.koi_zipmod_mod_copy_button, 0, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_cloud_status_button = QPushButton(tr("modrepo.cloud.check"))
    self.koi_zipmod_cloud_status_button.setObjectName("PrimaryActionButton")
    self.koi_zipmod_cloud_status_button.setFixedHeight(28)
    self.koi_zipmod_cloud_status_button.clicked.connect(
        lambda: check_mod_usage_cloud_status(self)
    )
    result_header.addWidget(
        self.koi_zipmod_cloud_status_button, 0, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_cloud_download_button = QPushButton(tr("modrepo.cloud.download"))
    self.koi_zipmod_cloud_download_button.setFixedHeight(28)
    self.koi_zipmod_cloud_download_button.clicked.connect(
        lambda: download_mod_usage_cloud_available(self)
    )
    result_header.addWidget(
        self.koi_zipmod_cloud_download_button, 0, Qt.AlignmentFlag.AlignVCenter
    )
    self.koi_zipmod_result_view_button = None
    result_layout.addLayout(result_header)

    self.koi_zipmod_result_stack = QStackedWidget()
    self.koi_zipmod_result_stack.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
    )
    self.koi_zipmod_result = QTextEdit()
    self.koi_zipmod_result.setReadOnly(True)
    self.koi_zipmod_result.setMinimumHeight(180)
    self.koi_zipmod_result.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
    )
    self.koi_zipmod_result.setPlaceholderText(tr("modrepo.report.placeholder"))

    usage_columns = _mod_usage_columns()
    self.koi_zipmod_mod_usage_table = QTableView()
    self.koi_zipmod_mod_usage_table.setObjectName("ModUsageTable")
    self.koi_zipmod_mod_usage_model = ModUsageTableModel(
        usage_columns,
        self.koi_zipmod_mod_usage_table,
    )
    self.koi_zipmod_mod_usage_table.setModel(self.koi_zipmod_mod_usage_model)
    self.koi_zipmod_mod_usage_table.setEditTriggers(
        QAbstractItemView.EditTrigger.NoEditTriggers
    )
    self.koi_zipmod_mod_usage_table.setSelectionBehavior(
        QAbstractItemView.SelectionBehavior.SelectRows
    )
    self.koi_zipmod_mod_usage_table.setSelectionMode(
        QAbstractItemView.SelectionMode.ExtendedSelection
    )
    self.koi_zipmod_mod_usage_table.setAlternatingRowColors(True)
    self.koi_zipmod_mod_usage_table.setSortingEnabled(True)
    self.koi_zipmod_mod_usage_table.setHorizontalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    self.koi_zipmod_mod_usage_table.setHorizontalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel
    )
    self.koi_zipmod_mod_usage_table.verticalHeader().setDefaultSectionSize(28)
    self.koi_zipmod_mod_usage_table.verticalHeader().setMinimumSectionSize(24)
    usage_header = self.koi_zipmod_mod_usage_table.horizontalHeader()
    usage_header.setStretchLastSection(True)
    usage_header.setMinimumSectionSize(70)
    usage_header.setFixedHeight(28)
    for column in range(len(usage_columns)):
        usage_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    self.koi_zipmod_mod_usage_table.setColumnWidth(0, 220)
    self.koi_zipmod_mod_usage_table.setColumnWidth(1, 70)
    self.koi_zipmod_mod_usage_table.setColumnWidth(2, 230)
    self.koi_zipmod_mod_usage_table.setColumnWidth(3, 260)
    self.koi_zipmod_mod_usage_table.setColumnWidth(4, 100)
    self.koi_zipmod_mod_usage_table.setColumnWidth(5, 110)
    selection_model = self.koi_zipmod_mod_usage_table.selectionModel()
    if selection_model is not None:
        selection_model.selectionChanged.connect(
            lambda *_args: _update_mod_usage_cloud_button_state(self)
        )
    self.koi_zipmod_mod_usage_rows = []
    self.koi_zipmod_result_stack.addWidget(self.koi_zipmod_mod_usage_table)
    self.koi_zipmod_result_stack.setCurrentIndex(0)
    result_layout.addWidget(self.koi_zipmod_result_stack, 1)

    download_progress_row = QHBoxLayout()
    download_progress_row.setContentsMargins(0, 0, 0, 0)
    download_progress_row.setSpacing(8)
    self.koi_zipmod_cloud_download_progress_label = QLabel(tr("modrepo.download.initial"))
    self.koi_zipmod_cloud_download_progress_label.setObjectName("TaskProgressLabel")
    self.koi_zipmod_cloud_download_progress_bar = QProgressBar()
    self.koi_zipmod_cloud_download_progress_bar.setObjectName("TaskProgressBar")
    self.koi_zipmod_cloud_download_progress_bar.setTextVisible(True)
    self.koi_zipmod_cloud_download_progress_bar.setMinimum(0)
    self.koi_zipmod_cloud_download_progress_bar.setMaximum(1)
    self.koi_zipmod_cloud_download_progress_bar.setValue(0)
    self.koi_zipmod_cloud_download_progress_bar.setFixedHeight(24)
    self.koi_zipmod_cloud_download_progress_bar.setStyleSheet(
        "QProgressBar#TaskProgressBar {"
        " background-color: #171923;"
        " border: 1px solid #3b4260;"
        " border-radius: 7px;"
        " color: #f8f8f2;"
        " text-align: center;"
        " font-weight: 700;"
        " padding: 2px;"
        "}"
        "QProgressBar#TaskProgressBar::chunk {"
        " background-color: #ff79c6;"
        " border-radius: 5px;"
        " margin: 0px;"
        "}"
    )
    self.koi_zipmod_cloud_download_progress_label.setVisible(False)
    self.koi_zipmod_cloud_download_progress_bar.setVisible(False)
    download_progress_row.addWidget(self.koi_zipmod_cloud_download_progress_label)
    download_progress_row.addWidget(self.koi_zipmod_cloud_download_progress_bar, 1)
    result_layout.addLayout(download_progress_row)
    self.koi_zipmod_busy_controls.extend(
        [
            self.koi_zipmod_cloud_status_button,
            self.koi_zipmod_cloud_download_button,
        ]
    )
    _update_mod_usage_cloud_button_state(self)
    layout.addWidget(group_result, 1)


def _apply_zipmod_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(8)
