"""Mod repository index, compatibility, organization, and archive page."""

from __future__ import annotations

from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QVBoxLayout,
)

from app.i18n import tr
from ui.floating_scrollbars import FloatingScrollBars
from ui.mod_repository.export_actions import export_mods_from_missing_mod_list
from ui.mod_repository.help_dialog import show_mod_repository_help
from ui.mod_repository.indexing import (
    build_global_zipmod_index_ui,
    clear_zipmod_cache_ui,
    organize_zipmods_by_author_ui,
    show_global_zipmod_index_status,
)
from ui.mod_repository.preview import (
    _apply_zipmod_preview_header_height,
    _initialize_zipmod_thumbnail_preview,
    _on_zipmod_preview_search_changed,
    _on_zipmod_thumbnail_visibility_changed,
    _refresh_zipmod_preview_from_global_cache,
    _update_zipmod_reveal_button_state,
    reveal_selected_zipmod_in_folder,
)
from ui.mod_repository.state import (
    _invalidate_zipmod_status_cache,
    _update_zipmod_author_organize_button_state,
    ensure_mod_repository_events,
)
from ui.mod_repository.unused_archive import move_unused_zipmods_to_repository_ui
from ui.rounded_tables import wrap_table


def _apply_zipmod_card_layout(layout) -> None:
    layout.setContentsMargins(18, 14, 18, 14)
    layout.setSpacing(8)


def setup_koi_zipmod_page(window) -> None:
    page = window.tab_koi_zipmod
    page.setObjectName("KoiZipmodPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    actions_card, actions_layout = window.create_card(
        tr("modrepo.scan.title"), "KoiSharePanel"
    )
    _apply_zipmod_card_layout(actions_layout)
    hint = QLabel(tr("modrepo.scan.hint"))
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    actions_layout.addWidget(hint)
    actions_row = QHBoxLayout()
    actions_row.setSpacing(8)
    build_button = QPushButton(tr("modrepo.scan.build"))
    build_button.setObjectName("PrimaryActionButton")
    build_button.clicked.connect(lambda: build_global_zipmod_index_ui(window))
    status_button = QPushButton(tr("modrepo.scan.status"))
    status_button.clicked.connect(lambda: show_global_zipmod_index_status(window))
    author_button = QPushButton(tr("modrepo.scan.organize"))
    author_button.clicked.connect(lambda: organize_zipmods_by_author_ui(window))
    unused_button = QPushButton(tr("modrepo.scan.unused"))
    unused_button.clicked.connect(
        lambda: move_unused_zipmods_to_repository_ui(window)
    )
    cache_button = QPushButton(tr("modrepo.scan.clear"))
    cache_button.clicked.connect(lambda: clear_zipmod_cache_ui(window))
    window.koi_zipmod_import_missing_list_button = QPushButton(
        tr("modrepo.scan.export_list")
    )
    window.koi_zipmod_import_missing_list_button.clicked.connect(
        lambda: export_mods_from_missing_mod_list(window)
    )
    for button in (
        build_button,
        status_button,
        author_button,
        unused_button,
        cache_button,
        window.koi_zipmod_import_missing_list_button,
    ):
        button.setFixedHeight(30)
        actions_row.addWidget(button)
    actions_row.addStretch(1)
    help_button = QPushButton("?")
    help_button.setObjectName("KoiZipmodRepositoryHelpButton")
    help_button.setProperty("koiOutlinedButton", True)
    help_button.setFixedSize(30, 30)
    help_button.setToolTip(tr("modrepo.help.tooltip"))
    help_button.setAccessibleName(tr("modrepo.help.tooltip"))
    help_button.clicked.connect(lambda: show_mod_repository_help(window))
    actions_row.addWidget(help_button)
    actions_layout.addLayout(actions_row)
    layout.addWidget(actions_card)

    preview_card, preview_layout = window.create_card(
        tr("modrepo.workbench.preview"), "KoiShareQueuePanel"
    )
    _apply_zipmod_card_layout(preview_layout)
    preview_card.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
    )
    preview_header = QHBoxLayout()
    preview_header.setSpacing(8)
    window.koi_zipmod_preview_info = QLabel(tr("modrepo.preview.empty"))
    window.koi_zipmod_preview_info.setObjectName("ToolHintLabel")
    window.koi_zipmod_preview_info.setSizePolicy(
        QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
    )
    preview_header.addWidget(window.koi_zipmod_preview_info, 1)
    window.koi_zipmod_thumbnail_toggle = QCheckBox(
        tr("modrepo.preview.show_thumbnails")
    )
    window.koi_zipmod_thumbnail_toggle.setToolTip(
        tr("modrepo.preview.thumbnail_tooltip")
    )
    window.koi_zipmod_thumbnail_toggle.setChecked(
        bool(
            (getattr(window, "koi_paths", {}) or {}).get(
                "mod_repository_show_thumbnails", True
            )
        )
    )
    preview_header.addWidget(window.koi_zipmod_thumbnail_toggle)
    preview_header.addWidget(QLabel(tr("modrepo.search.label")))
    window.koi_zipmod_guid_search = QLineEdit()
    window.koi_zipmod_guid_search.setPlaceholderText(
        tr("modrepo.search.placeholder")
    )
    window.koi_zipmod_guid_search.setClearButtonEnabled(True)
    window.koi_zipmod_guid_search.setMinimumWidth(260)
    window.koi_zipmod_guid_search.setMaximumWidth(420)
    preview_header.addWidget(window.koi_zipmod_guid_search)
    window.koi_zipmod_reveal_button = QPushButton(tr("modrepo.reveal"))
    window.koi_zipmod_reveal_button.setEnabled(False)
    window.koi_zipmod_reveal_button.clicked.connect(
        lambda: reveal_selected_zipmod_in_folder(window)
    )
    preview_header.addWidget(window.koi_zipmod_reveal_button)
    preview_layout.addLayout(preview_header)

    window.koi_zipmod_preview_table = QTableWidget()
    window.koi_zipmod_preview_table.setObjectName("ZipmodPreviewTable")
    window.koi_zipmod_preview_table.setColumnCount(10)
    window.koi_zipmod_preview_table.setHorizontalHeaderLabels(
        [
            tr("modrepo.column.preview"),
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
    window.koi_zipmod_preview_table.setEditTriggers(
        QAbstractItemView.EditTrigger.NoEditTriggers
    )
    window.koi_zipmod_preview_table.setSelectionBehavior(
        QAbstractItemView.SelectionBehavior.SelectRows
    )
    window.koi_zipmod_preview_table.setSelectionMode(
        QAbstractItemView.SelectionMode.SingleSelection
    )
    window.koi_zipmod_preview_table.setAlternatingRowColors(True)
    window.koi_zipmod_preview_table.setSortingEnabled(True)
    window.koi_zipmod_preview_table.setIconSize(QSize(48, 48))
    window.koi_zipmod_preview_table.setHorizontalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel
    )
    window.koi_zipmod_preview_table.itemSelectionChanged.connect(
        lambda: _update_zipmod_reveal_button_state(window)
    )
    header = window.koi_zipmod_preview_table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setMinimumSectionSize(70)
    _apply_zipmod_preview_header_height(window)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
    for column in range(1, 9):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    for column, width in enumerate((64, 110, 150, 180, 110, 120, 90, 220, 420)):
        window.koi_zipmod_preview_table.setColumnWidth(column, width)
    window.koi_zipmod_preview_table.setColumnHidden(9, True)
    window.koi_zipmod_preview_floating_scrollbars = FloatingScrollBars(
        window.koi_zipmod_preview_table
    )
    window.koi_zipmod_preview_table_frame = wrap_table(
        window.koi_zipmod_preview_table
    )
    preview_layout.addWidget(window.koi_zipmod_preview_table_frame, 1)
    layout.addWidget(preview_card, 1)

    window.koi_zipmod_operation_busy = False
    window.koi_zipmod_busy_controls = [
        build_button,
        status_button,
        cache_button,
        unused_button,
        window.koi_zipmod_import_missing_list_button,
        window.koi_zipmod_reveal_button,
    ]
    window.koi_zipmod_author_sort_button = author_button
    window.koi_zipmod_move_unused_button = unused_button
    window.koi_zipmod_preview_rows = []
    window.koi_zipmod_preview_all_rows = []
    window.koi_zipmod_preview_mode = "global_cache"
    window.koi_zipmod_preview_summary = ""
    window.koi_zipmod_preview_default_rows = []
    window.koi_zipmod_preview_default_total = 0
    window.koi_zipmod_preview_render_signature = None
    window.koi_zipmod_preview_query_seq = 0
    window.koi_zipmod_preview_query_threads = []
    window.koi_zipmod_preview_query_jobs = []
    _initialize_zipmod_thumbnail_preview(window)
    window.koi_zipmod_thumbnail_toggle.toggled.connect(
        lambda checked: _on_zipmod_thumbnail_visibility_changed(window, checked)
    )
    window.koi_zipmod_preview_search_timer = QTimer(window)
    window.koi_zipmod_preview_search_timer.setSingleShot(True)
    window.koi_zipmod_preview_search_timer.setInterval(260)
    window.koi_zipmod_preview_search_timer.timeout.connect(
        lambda: _refresh_zipmod_preview_from_global_cache(window)
    )
    window.koi_zipmod_guid_search.textChanged.connect(
        lambda text: _on_zipmod_preview_search_changed(window, text)
    )
    ensure_mod_repository_events(window)
    _invalidate_zipmod_status_cache(window)
    _update_zipmod_author_organize_button_state(window)
    QTimer.singleShot(0, lambda: _apply_zipmod_preview_header_height(window))
