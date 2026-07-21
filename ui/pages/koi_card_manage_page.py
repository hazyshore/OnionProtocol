from __future__ import annotations


from app.i18n import tr

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.resource_browser_v2.shared import (
    update_manage_organize_button_state,
)
from ui.resource_browser_v2.selection import (
    update_manage_selection_state,
)
from ui.resource_browser_v2.embed import (
    setup_manage_resource_browser_host,
    _on_manage_visible_filter_changed,
    _refresh_manage_embedded_resource_browser,
)
from ui.resource_browser_v2.indexing.scan import (
    _activate_recent_manage_folder,
    _forget_manage_recent_folder,
    _refresh_manage_recent_folder_combo,
    _scan_manage_dropped_folder,
    choose_game_userdata_folder,
)


class _ManageFolderComboBox(QComboBox):
    def eventFilter(self, source, event) -> bool:
        if source is self.lineEdit() and self.count() > 0:
            if (
                event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton
            ):
                self.showPopup()
                return True
        return super().eventFilter(source, event)

    def text(self) -> str:
        return self.currentText()

    def setText(self, text: str) -> None:
        value = str(text or "")
        index = self.findText(value)
        if index >= 0:
            self.setCurrentIndex(index)
        elif self.lineEdit() is not None:
            self.lineEdit().setText(value)

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self.count() > 0:
            self.showPopup()


class _ManageFolderDropFilter(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    def _folder_from_event(self, event) -> str:
        mime = event.mimeData() if event is not None else None
        if mime is None or not mime.hasUrls():
            return ""
        for url in mime.urls():
            path = url.toLocalFile()
            if path and Path(path).is_dir():
                return path
        return ""

    def eventFilter(self, source, event) -> bool:
        event_type = event.type()
        if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if self._folder_from_event(event):
                event.acceptProposedAction()
                return True
        if event_type == QEvent.Type.Drop:
            folder = self._folder_from_event(event)
            if folder:
                _scan_manage_dropped_folder(self.owner, folder)
                event.acceptProposedAction()
                return True
        return super().eventFilter(source, event)


def _set_path_line(line, placeholder: str):
    if isinstance(line, QComboBox):
        line.setObjectName("PathComboBox")
        line.setEditable(True)
        line.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        if line.lineEdit() is not None:
            line.lineEdit().setObjectName("PathLineEdit")
            line.lineEdit().setReadOnly(True)
            line.lineEdit().setPlaceholderText(placeholder)
            line.lineEdit().installEventFilter(line)
        return
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText(placeholder)


def setup_koi_card_manage_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi_manage)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    self.tab_koi_manage.setAcceptDrops(True)
    self.koi_manage_folder_drop_filter = _ManageFolderDropFilter(self)
    self.tab_koi_manage.installEventFilter(self.koi_manage_folder_drop_filter)
    self.koi_manage_choose_userdata_folder = lambda game: choose_game_userdata_folder(
        self, game
    )
    self.koi_manage_forget_recent_folder = lambda folder: _forget_manage_recent_folder(
        self, folder
    )
    self.koi_manage_scan_dropped_folder = lambda folder: _scan_manage_dropped_folder(
        self, folder
    )

    self.koi_manage_folder_line = _ManageFolderComboBox()
    _set_path_line(self.koi_manage_folder_line, tr("ui.setup_koi_card_manage_page.text_7d9e02c0ad"))
    self.koi_manage_folder_line.setToolTip(tr("ui.setup_koi_card_manage_page.text_706e4ab236"))
    self.koi_manage_folder_line.activated[int].connect(
        lambda index: _activate_recent_manage_folder(
            self, self.koi_manage_folder_line.itemText(index)
        )
    )
    _refresh_manage_recent_folder_combo(self)
    self.koi_manage_organize_folder_button = None
    self.koi_manage_current_game = "kk"
    self.koi_manage_recursive_check = QCheckBox(tr("ui.setup_koi_card_manage_page.text_793b43b660"))
    self.koi_manage_recursive_check.setChecked(True)
    self.koi_manage_organize_fill_mods_check = QCheckBox(tr("ui.setup_koi_card_manage_page.text_cabb96346d"))
    self.koi_manage_organize_fill_mods_check.setToolTip(
        tr("ui.setup_koi_card_manage_page.text_b9882b82ed")
    )
    self.koi_manage_organize_move_sources_check = QCheckBox(tr("ui.setup_koi_card_manage_page.text_523e16f85b"))
    self.koi_manage_organize_move_sources_check.setChecked(False)
    self.koi_manage_organize_move_sources_check.setToolTip(
        tr("ui.setup_koi_card_manage_page.text_ef5fb4018f")
    )
    self.koi_manage_filter_combo = QComboBox()
    self.koi_manage_filter_combo.setObjectName("ValueComboBox")
    self.koi_manage_filter_combo.addItem(tr("card_browser.make_tag_manager_tree.text_778fc8f994"), "all")
    self.koi_manage_filter_combo.addItem(tr("card_browser.organize_current_manage_folder.text_5faece5e08"), "character")
    self.koi_manage_filter_combo.addItem(tr("card_browser.organize_current_manage_folder.text_65bef0dc74"), "coordinate")
    self.koi_manage_filter_combo.addItem(tr("card_browser.organize_current_manage_folder.text_f02fb4430f"), "scene")
    self.koi_manage_filter_combo.addItem(tr("ui.setup_koi_card_manage_page.text_dbb647fddb"), "missing")
    self.koi_manage_filter_combo.addItem(tr("ui.setup_koi_card_manage_page.text_006946c9c5"), "available")
    self.koi_manage_filter_combo.addItem(tr("ui.setup_koi_card_manage_page.text_7ddff69eda"), "not_found")
    self.koi_manage_filter_combo.currentIndexChanged.connect(
        lambda *_: _on_manage_visible_filter_changed(self)
    )
    self.koi_manage_search_line = QLineEdit()
    self.koi_manage_search_line.setObjectName("PathLineEdit")
    self.koi_manage_search_line.setPlaceholderText(tr("ui.setup_koi_card_manage_page.text_ff73383c1c"))
    self.koi_manage_search_line.setMinimumWidth(180)
    self.koi_manage_search_line.setMaximumWidth(280)
    self.koi_manage_search_line.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
    )
    self.koi_manage_search_line.textChanged.connect(
        lambda *_: _on_manage_visible_filter_changed(self)
    )
    self.koi_manage_select_card = None
    update_manage_organize_button_state(self)

    browser_page = QWidget()
    browser_page.setObjectName("KoiManageResourceBrowserPage")
    browser_page.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
    )
    preview_layout = QVBoxLayout(browser_page)
    preview_layout.setContentsMargins(0, 0, 0, 0)
    preview_layout.setSpacing(0)
    self.koi_manage_selection_count_label = None
    self.koi_manage_send_scene_button = None
    self.koi_manage_import_game_button = None
    self.koi_manage_selection_required_buttons = []
    self.koi_manage_single_selection_buttons = []
    update_manage_organize_button_state(self)
    self.koi_manage_legacy_header_layout = None

    body = QHBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(0)

    self.koi_manage_preview_label = None

    self.koi_manage_table = None
    self.koi_manage_table_floating_scrollbars = None

    setup_manage_resource_browser_host(self, body)
    preview_layout.addLayout(body, 1)
    layout.addWidget(browser_page, 1)

    self.koi_manage_last_report = None
    self.koi_manage_selected_dependency_report = None
    self._koi_manage_filter_ordinary_png = True
    self._koi_manage_card_type_filter = "all"
    self.koi_manage_preview_cache = {}
    self.koi_manage_preview_pending_path = ""
    self.koi_manage_preview_timer = None
    update_manage_selection_state(self)
    _refresh_manage_embedded_resource_browser(self)
