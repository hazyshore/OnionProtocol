# 卡片浏览器布局 mixin：组装侧栏、网格、详情和窗口区域。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QStandardItemModel
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from ui.resource_browser_v2.browser.chrome import ResourceBrowserTitleBar
from ui.resource_browser_v2.browser.density import (
    DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE,
    resource_browser_thumb_density_tooltip,
    resource_browser_thumb_slider_range,
)
from ui.resource_browser_v2.browser.painted_grid import ResourcePaintedGridHost
from ui.resource_browser_v2.browser.widgets import (
    ResourceColorPalette,
    ResourceFloatingScrollArea,
    ResourceFlowLayout,
    ResourceFolderTreeDelegate,
    ResourceFolderTreeView,
    ResourceStackPreviewLabel,
    _resource_icon_path,
)


# 这个类块封装资源浏览器布局Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserLayoutMixin:

    # 这个函数块负责处理setupui，服务浏览器网格、侧栏或详情的当前运行路径。
    def _setup_ui(self) -> None:
        root = QWidget()
        root.setObjectName("ResourceBrowserRoot")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(root)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.title_bar = ResourceBrowserTitleBar(self)
        self.library_label = self.title_bar.library_label
        self.thumb_slider = self.title_bar.thumb_slider
        self.search_line = self.title_bar.search_line
        self.thumb_slider.valueChanged.connect(self._on_thumb_size_changed)
        self.search_line.textChanged.connect(lambda *_: self._apply_filters())
        root_layout.addWidget(self.title_bar)
        if self._embedded:
            self.title_bar.hide()

        body = QWidget()
        body.setObjectName("ResourceBrowserBody")
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        root_layout.addWidget(body, 1)

        self.category_model = QStandardItemModel(self)
        self.category_tree = ResourceFolderTreeView()
        self.category_tree.setObjectName("ResourceBrowserSidebar")
        self.category_tree.setMinimumWidth(180)
        self.category_tree.setMaximumWidth(560)
        self.category_tree.resize(260, self.category_tree.height())
        self.category_tree.setModel(self.category_model)
        self._folder_open_icon = QIcon(_resource_icon_path("Folder-Open.svg"))
        self._folder_close_icon = QIcon(_resource_icon_path("Folder-Close.svg"))
        self._folder_icon = self._folder_close_icon if not self._folder_close_icon.isNull() else QIcon(_resource_icon_path("wenjianjia.svg"))
        if self._folder_icon.isNull():
            self._folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self._expand_icon = QIcon(_resource_icon_path("zhankai.svg"))
        self._tag_tree_icon = QIcon(_resource_icon_path("tag-tree.svg"))
        self._tag_icon = QIcon(_resource_icon_path("tag.svg"))
        self.category_tree.setItemDelegate(
            ResourceFolderTreeDelegate(
                self.category_tree,
                expand_icon=self._expand_icon,
                folder_icon=self._folder_icon,
                folder_open_icon=self._folder_open_icon,
                folder_close_icon=self._folder_close_icon,
                tag_tree_icon=self._tag_tree_icon,
                tag_icon=self._tag_icon,
            )
        )
        self.category_tree.set_folder_add_tooltip_provider(self._recent_folder_tooltip_text)
        self.category_tree.set_folder_drag_allowed_provider(lambda key: bool(str(key or "")))
        self.category_tree.folderAddRequested.connect(self._request_add_folder_from_sidebar)
        self.category_tree.folderBackgroundColorRequested.connect(self._choose_folder_background_color_from_key)
        self.category_tree.folderDropRequested.connect(self._move_dropped_cards_to_folder)
        self.category_tree.folderMoveRequested.connect(self._move_folder_to_folder_from_tree)
        self.category_tree.folderCopyRequested.connect(self._copy_folder_to_folder_from_tree)
        self.category_tree.folderRootOrderRequested.connect(self._reorder_index_root_from_tree)
        self.category_tree.folderExternalDropRequested.connect(self._scan_folder_from_sidebar)
        self.category_tree.folderExternalItemsDropRequested.connect(self._paste_external_paths_to_folder)
        self.category_tree.selectionModel().currentChanged.connect(lambda *_: self._apply_filters())
        self.category_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.category_tree.customContextMenuRequested.connect(self._show_folder_tree_context_menu)

        middle = QWidget()
        middle.setObjectName("ResourceBrowserMiddle")
        middle.setMinimumWidth(360)
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.setSpacing(0)
        middle_content = QWidget()
        middle_content.setObjectName("ResourceBrowserMiddleContent")
        middle_content_layout = QVBoxLayout(middle_content)
        middle_content_layout.setContentsMargins(14, 4, 6, 0)
        middle_content_layout.setSpacing(6)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        self.library_label = QLabel(Path(self.folder).name if self.folder else tr("card_browser.setup_ui.text_d0389885b0"))
        self.library_label.setObjectName("ResourceBrowserTitle")
        toolbar.addWidget(self.library_label)
        toolbar.addStretch(1)
        thumb_minus = QLabel("-")
        thumb_minus.setObjectName("ResourceBrowserThumbMark")
        toolbar.addWidget(thumb_minus)
        self.thumb_slider = QSlider(Qt.Orientation.Horizontal)
        self.thumb_slider.setObjectName("ResourceBrowserThumbSlider")
        slider_min, slider_max = resource_browser_thumb_slider_range()
        self.thumb_slider.setRange(slider_min, slider_max)
        self.thumb_slider.setSingleStep(1)
        self.thumb_slider.setPageStep(1)
        self.thumb_slider.setValue(int(getattr(self, "_thumb_density_value", DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE)))
        self.thumb_slider.setToolTip(resource_browser_thumb_density_tooltip(self.thumb_slider.value()))
        self.thumb_slider.setFixedWidth(150)
        self.thumb_slider.valueChanged.connect(self._on_thumb_size_changed)
        toolbar.addWidget(self.thumb_slider)
        thumb_plus = QLabel("+")
        thumb_plus.setObjectName("ResourceBrowserThumbMark")
        toolbar.addWidget(thumb_plus)
        toolbar.addStretch(1)
        self.search_line = QLineEdit()
        self.search_line.setObjectName("ResourceBrowserSearch")
        self.search_line.setPlaceholderText(tr("card_browser.setup_ui.text_0af8a5b1d4"))
        self.search_line.setClearButtonEnabled(True)
        self.search_line.setFixedWidth(270)
        self.search_line.textChanged.connect(lambda *_: self._apply_filters())
        toolbar.addWidget(self.search_line)
        middle_content_layout.addLayout(toolbar)
        for index in range(toolbar.count()):
            widget = toolbar.itemAt(index).widget()
            if widget is not None:
                widget.hide()
        self.library_label = self.title_bar.library_label
        self.thumb_slider = self.title_bar.thumb_slider
        self.search_line = self.title_bar.search_line

        self.action_toolbar = QFrame()
        self.action_toolbar.setObjectName("ResourceBrowserActionToolbar")
        action_layout = QHBoxLayout(self.action_toolbar)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(8)
        self.resource_btn_clear = self._make_action_toolbar_button(tr("card_browser.setup_ui.text_a6d3de0e86"), self._clear_resource_selection)
        self.resource_btn_refresh = self._make_action_toolbar_button(tr("card_browser.refresh_current_folder.text_e72b682bc0"), self._refresh_current_folder)
        self.resource_btn_import = self._make_action_toolbar_button(tr("card_browser.build_game_import_plan.text_212eaa9464"), self._run_import_selected_to_game)
        self.resource_btn_multi_select = self._make_action_toolbar_button(tr("card_browser.setup_ui.text_83c68005f4"), self._toggle_multi_select_mode)
        self.resource_btn_multi_select.setCheckable(True)
        self.resource_btn_multi_select.setFixedWidth(86)
        self.resource_btn_folder_recursive = self._make_action_toolbar_button(tr("card_browser.setup_ui.text_e11aa0f43c"), self._toggle_folder_filter_recursive)
        self.resource_btn_folder_recursive.setCheckable(True)
        self.resource_btn_folder_recursive.setFixedWidth(112)
        self.resource_btn_cleanup = self._make_action_toolbar_button(tr("card_browser.setup_ui.text_a9678228d8"), self._show_cleanup_menu)
        self.resource_btn_cleanup.setFixedWidth(86)
        self.resource_btn_cleanup.setToolTip(tr("card_browser.setup_ui.text_26f9c3fbf1"))
        for button in (
            self.resource_btn_clear,
            self.resource_btn_refresh,
            self.resource_btn_import,
            self.resource_btn_multi_select,
            self.resource_btn_folder_recursive,
            self.resource_btn_cleanup,
        ):
            action_layout.addWidget(button)
        self._update_multi_select_button()
        self._update_folder_filter_recursive_button()
        action_layout.addStretch(1)
        self.resource_btn_sort = self._make_sort_button()
        action_layout.addWidget(self.resource_btn_sort)
        middle_content_layout.addWidget(self.action_toolbar)
        self._update_action_toolbar_state()

        self.duplicate_bar = QFrame()
        self.duplicate_bar.setObjectName("ResourceBrowserDuplicateBar")
        duplicate_layout = QHBoxLayout(self.duplicate_bar)
        duplicate_layout.setContentsMargins(8, 5, 8, 5)
        duplicate_layout.setSpacing(8)
        self.duplicate_label = QLabel(tr("card_browser.setup_ui.text_725d914855"))
        self.duplicate_label.setObjectName("ResourceBrowserDuplicateLabel")
        duplicate_layout.addWidget(self.duplicate_label, 1)
        self.duplicate_btn_delete = self._make_action_toolbar_button(tr("card_browser.setup_ui.text_1456592572"), self._delete_suggested_duplicate_cards)
        self.duplicate_btn_delete.setToolTip(tr("card_browser.setup_ui.text_9dd8fa9824"))
        self.duplicate_btn_only_delete = self._make_action_toolbar_button(tr("card_browser.enter_duplicate_view.text_e64b867ed1"), self._toggle_duplicate_only_delete)
        self.duplicate_btn_only_delete.setCheckable(True)
        self.duplicate_btn_exit = self._make_action_toolbar_button(tr("card_browser.show_cleanup_menu.text_d21be418b4"), lambda *_: self._exit_duplicate_view())
        for button in (
            self.duplicate_btn_delete,
            self.duplicate_btn_only_delete,
            self.duplicate_btn_exit,
        ):
            duplicate_layout.addWidget(button)
        self.duplicate_bar.hide()
        middle_content_layout.addWidget(self.duplicate_bar)

        self.count_label = QLabel("")
        self.count_label.setObjectName("ResourceBrowserHint")
        self.count_label.setVisible(False)
        middle_content_layout.addWidget(self.count_label)

        self.scroll = ResourceFloatingScrollArea()
        self.scroll.setObjectName("ResourceBrowserScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.scroll.viewport().setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.scroll.viewport().setAutoFillBackground(False)
        self.grid_host = ResourcePaintedGridHost(self)
        self.grid_host.setObjectName("ResourceBrowserGridHost")
        self.grid = QVBoxLayout(self.grid_host)
        self.grid.setContentsMargins(0, 4, 0, 0)
        self.grid.setSpacing(0)
        self.scroll.setWidget(self.grid_host)
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_grid_scroll_value_changed)
        middle_content_layout.addWidget(self.scroll, 1)

        self.scan_progress_frame = QFrame()
        self.scan_progress_frame.setObjectName("ResourceBrowserScanProgress")
        scan_progress_layout = QHBoxLayout(self.scan_progress_frame)
        scan_progress_layout.setContentsMargins(8, 5, 8, 5)
        scan_progress_layout.setSpacing(8)
        self.scan_progress_bar = QProgressBar()
        self.scan_progress_bar.setObjectName("ResourceBrowserScanProgressBar")
        self.scan_progress_bar.setTextVisible(True)
        self.scan_progress_bar.setRange(0, 100)
        scan_progress_layout.addWidget(self.scan_progress_bar, 1)
        self.scan_progress_label = QLabel("")
        self.scan_progress_label.setObjectName("ResourceBrowserScanProgressLabel")
        self.scan_progress_label.setMinimumWidth(128)
        self.scan_progress_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        scan_progress_layout.addWidget(self.scan_progress_label)
        self.scan_progress_cancel = QPushButton("X")
        self.scan_progress_cancel.setObjectName("ResourceBrowserScanCancelButton")
        self.scan_progress_cancel.setFixedSize(26, 24)
        self.scan_progress_cancel.setToolTip(tr("card_browser.setup_ui.text_a0e98fb6bb"))
        self.scan_progress_cancel.clicked.connect(self._cancel_stream_scan)
        scan_progress_layout.addWidget(self.scan_progress_cancel)
        self.scan_progress_frame.hide()
        middle_layout.addWidget(middle_content, 1)
        middle_layout.addWidget(self.scan_progress_frame)

        self.tag_manager_panel = QWidget()
        self.tag_manager_panel.setObjectName("ResourceBrowserTagManager")
        self.tag_manager_layout = QVBoxLayout(self.tag_manager_panel)
        self.tag_manager_layout.setContentsMargins(18, 16, 18, 16)
        self.tag_manager_layout.setSpacing(10)
        self.tag_manager_panel.hide()
        middle_content_layout.addWidget(self.tag_manager_panel, 1)

        main_splitter = QSplitter(Qt.Orientation.Horizontal)
        main_splitter.setObjectName("ResourceBrowserMainSplitter")
        main_splitter.setChildrenCollapsible(False)
        main_splitter.setHandleWidth(7)
        main_splitter.addWidget(self.category_tree)
        main_splitter.addWidget(middle)
        main_splitter.setStretchFactor(0, 0)
        main_splitter.setStretchFactor(1, 1)
        main_splitter.setSizes([260, 900])
        self.resource_main_splitter = main_splitter
        layout.addWidget(main_splitter, 1)

        detail_scroll = ResourceFloatingScrollArea()
        detail_scroll.setObjectName("ResourceBrowserDetailScroll")
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFixedWidth(240)
        self.detail_scroll = detail_scroll

        detail = QWidget()
        detail.setObjectName("ResourceBrowserDetail")
        self.detail_panel = detail
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(12, 12, 12, 12)
        detail_layout.setSpacing(8)

        self.detail_preview_palette_panel = QWidget()
        self.detail_preview_palette_panel.setObjectName("ResourceBrowserPreviewPalettePanel")
        preview_palette_layout = QVBoxLayout(self.detail_preview_palette_panel)
        preview_palette_layout.setContentsMargins(0, 0, 0, 0)
        preview_palette_layout.setSpacing(14)

        self.detail_preview = ResourceStackPreviewLabel(tr("card_browser.show_empty_detail.text_291a5c63e6"))
        self.detail_preview.setObjectName("ResourceBrowserDetailPreview")
        self.detail_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_preview.setFixedSize(216, 302)
        preview_palette_layout.addWidget(self.detail_preview, 0, Qt.AlignmentFlag.AlignHCenter)

        self.detail_palette = ResourceColorPalette()
        self.detail_palette.setObjectName("ResourceBrowserPalette")
        preview_palette_layout.addWidget(self.detail_palette)
        detail_layout.addWidget(self.detail_preview_palette_panel)

        self.detail_title = QLineEdit("-")
        self.detail_title.setObjectName("ResourceBrowserDetailTitle")
        self.detail_title.setReadOnly(True)
        self.detail_title.setClearButtonEnabled(False)
        self.detail_title.setToolTip(tr("card_browser.setup_ui.text_bd50def436"))
        self.detail_title.editingFinished.connect(self._commit_detail_name_edit)
        detail_layout.addWidget(self.detail_title)

        self.detail_separator = QFrame()
        self.detail_separator.setObjectName("ResourceBrowserDetailSeparator")
        self.detail_separator.setFrameShape(QFrame.Shape.HLine)
        detail_layout.addWidget(self.detail_separator)

        self.detail_tag_title = QLabel(tr("card_browser.setup_ui.text_ae0a7afece"))
        self.detail_tag_title.setObjectName("ResourceBrowserDetailSection")
        detail_layout.addWidget(self.detail_tag_title)

        self.detail_tag_row = QWidget()
        self.detail_tag_row.setObjectName("ResourceBrowserTagRowInline")
        self.detail_tag_layout = ResourceFlowLayout(self.detail_tag_row, horizontal_spacing=7, vertical_spacing=7)
        self.detail_tag_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.addWidget(self.detail_tag_row)

        self.detail_info_separator = QFrame()
        self.detail_info_separator.setObjectName("ResourceBrowserDetailSeparator")
        self.detail_info_separator.setFrameShape(QFrame.Shape.HLine)
        detail_layout.addWidget(self.detail_info_separator)

        self.detail_multi_panel = QWidget()
        self.detail_multi_panel.setObjectName("ResourceBrowserMultiDetail")
        self.detail_multi_layout = QGridLayout(self.detail_multi_panel)
        self.detail_multi_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_multi_layout.setHorizontalSpacing(10)
        self.detail_multi_layout.setVerticalSpacing(6)
        self.detail_multi_layout.setColumnStretch(1, 1)
        self.detail_multi_panel.hide()
        detail_layout.addWidget(self.detail_multi_panel)

        self.detail_text = QLabel("")
        self.detail_text.setObjectName("ResourceBrowserDetailText")
        self.detail_text.setWordWrap(True)
        detail_layout.addWidget(self.detail_text)

        btn_row = QHBoxLayout()
        self.btn_open = QPushButton(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_3120403417"))
        self.btn_open.clicked.connect(self._open_selected_folder)
        btn_row.addWidget(self.btn_open)
        detail_layout.addLayout(btn_row)

        self.detail_single_actions = QWidget()
        self.detail_single_actions.setObjectName("ResourceBrowserSingleActions")
        self.detail_single_actions.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.detail_single_actions.setMinimumWidth(0)
        single_action_layout = QGridLayout(self.detail_single_actions)
        single_action_layout.setContentsMargins(0, 0, 0, 0)
        single_action_layout.setHorizontalSpacing(5)
        single_action_layout.setVerticalSpacing(8)
        single_action_layout.setColumnStretch(0, 1)
        single_action_layout.setColumnStretch(1, 1)
        self.detail_single_action_grid = single_action_layout
        self.detail_btn_info = self._make_detail_action_button(
            tr("card_browser.log_card_path_detail.text_dfb4ba15d1"),
            lambda: self._run_owner_single_card_action("log_selected_card_detail"),
        )
        self.detail_btn_edit = self._make_detail_action_button(
            tr("card_browser.setup_ui.text_06831c6fcd"),
            lambda: self._run_owner_single_card_action("open_selected_card_in_editor"),
        )
        single_action_layout.addWidget(self.detail_btn_info, 0, 0)
        single_action_layout.addWidget(self.detail_btn_edit, 0, 1)
        self.detail_single_actions.hide()
        detail_layout.addWidget(self.detail_single_actions)
        self.detail_selection_actions = QWidget()
        self.detail_selection_actions.setObjectName("ResourceBrowserSelectionActions")
        self.detail_selection_actions.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.detail_selection_actions.setMinimumWidth(0)
        selection_action_layout = ResourceFlowLayout(
            self.detail_selection_actions,
            horizontal_spacing=5,
            vertical_spacing=8,
            preferred_item_width=84,
            fill_rows=True,
            max_columns=2,
            expand_last_single=True,
        )
        selection_action_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_selection_action_layout = selection_action_layout
        self.detail_selection_action_grid = selection_action_layout
        self.detail_btn_scene = self._make_detail_action_button(
            tr("card_browser.setup_ui.text_bc6afde586"),
            lambda: self._run_owner_single_card_action("send_selected_scene_to_scene_tool"),
        )
        self.detail_btn_share = self._make_detail_action_button(
            tr("card_browser.setup_ui.text_76eda39e26"),
            self._run_send_selected_to_share_center,
        )
        self.detail_btn_editor_queue = self._make_detail_action_button(
            tr("card_browser.setup_ui.text_8869139ff6"),
            self._run_send_selected_to_editor_queue,
        )
        self.detail_btn_mod_queue = self._make_detail_action_button(
            tr("card_browser.setup_ui.text_ecd6467cc5"),
            self._run_send_selected_to_mod_check_queue,
        )
        self.detail_btn_plugin_queue = self._make_detail_action_button(
            tr("card_browser.plugin_check.send"),
            self._run_send_selected_to_plugin_check_queue,
        )
        for button in (
            self.detail_btn_scene,
            self.detail_btn_share,
            self.detail_btn_editor_queue,
            self.detail_btn_mod_queue,
            self.detail_btn_plugin_queue,
        ):
            selection_action_layout.addWidget(button)
        self.detail_btn_scene.hide()
        self.detail_btn_share.hide()
        self.detail_btn_editor_queue.hide()
        self.detail_btn_mod_queue.hide()
        self.detail_btn_plugin_queue.hide()
        self.detail_selection_actions.hide()
        detail_layout.addWidget(self.detail_selection_actions)
        detail_layout.addStretch(1)
        detail_scroll.setWidget(detail)
        layout.addWidget(detail_scroll)

    # 这个函数块负责创建动作工具栏按钮对象，集中处理默认值和兼容参数。
    def _make_action_toolbar_button(self, text: str, callback) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("ResourceBrowserActionButton")
        button.setFixedHeight(30)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(callback)
        return button

    # 这个函数块负责创建详情动作按钮对象，集中处理默认值和兼容参数。
    def _make_detail_action_button(self, text: str, callback) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("ResourceBrowserDetailActionButton")
        button.setFixedHeight(30)
        button.setMinimumWidth(84)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(callback)
        return button
