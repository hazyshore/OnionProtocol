from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QSlider

from ui.qt_lifecycle import qt_is_valid


CARD_BROWSER_PAGE_INDEX = 2


class CardBrowserTitleToolbarController:
    """Owns the card browser controls embedded in the main title bar."""

    def __init__(self, window):
        self.window = window
        self.toolbar = None
        self.btn_kk = None
        self.btn_kks = None
        self.thumb_minus = None
        self.thumb_slider = None
        self.thumb_plus = None
        self.search = None

    def setup(self) -> None:
        top_bar = getattr(self.window, "top_bar", None)
        title_layout = getattr(top_bar, "title_area_layout", None)
        if title_layout is None or self.toolbar is not None:
            return

        toolbar = QFrame()
        toolbar.setObjectName("CardBrowserTitleToolbar")
        toolbar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        toolbar.setFixedHeight(44)
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(0, 0, 0, 0)
        toolbar_layout.setSpacing(10)

        menu_button = QPushButton("☰")
        menu_button.setObjectName("CardBrowserTitleIconButton")
        menu_button.setFixedSize(30, 30)
        menu_button.setEnabled(False)
        toolbar_layout.addWidget(menu_button)

        title = QLabel("卡片浏览器")
        title.setObjectName("CardBrowserTitleText")
        toolbar_layout.addWidget(title)

        separator = QFrame()
        separator.setObjectName("CardBrowserTitleSeparator")
        separator.setFixedSize(1, 24)
        toolbar_layout.addWidget(separator)

        self.btn_kk = QPushButton("选择 KK UserData")
        self.btn_kk.setObjectName("CardBrowserTitleUserDataButton")
        self.btn_kk.setFixedHeight(30)
        self.btn_kk.clicked.connect(lambda: self.choose_userdata("kk"))
        toolbar_layout.addWidget(self.btn_kk)

        self.btn_kks = QPushButton("选择 KKS UserData")
        self.btn_kks.setObjectName("CardBrowserTitleUserDataButton")
        self.btn_kks.setFixedHeight(30)
        self.btn_kks.clicked.connect(lambda: self.choose_userdata("kks"))
        toolbar_layout.addWidget(self.btn_kks)

        toolbar_layout.addStretch(1)

        self.thumb_minus = QPushButton("-")
        self.thumb_minus.setObjectName("CardBrowserTitleThumbButton")
        self.thumb_minus.setFixedSize(24, 24)
        self.thumb_minus.clicked.connect(lambda: self.nudge_thumb(-12))
        toolbar_layout.addWidget(self.thumb_minus)

        self.thumb_slider = QSlider(Qt.Orientation.Horizontal)
        self.thumb_slider.setRange(84, 230)
        self.thumb_slider.setValue(168)
        self.thumb_slider.setFixedWidth(150)
        self.thumb_slider.valueChanged.connect(self.on_thumb_changed)
        toolbar_layout.addWidget(self.thumb_slider)

        self.thumb_plus = QPushButton("+")
        self.thumb_plus.setObjectName("CardBrowserTitleThumbButton")
        self.thumb_plus.setFixedSize(24, 24)
        self.thumb_plus.clicked.connect(lambda: self.nudge_thumb(12))
        toolbar_layout.addWidget(self.thumb_plus)

        self.search = QLineEdit()
        self.search.setObjectName("CardBrowserTitleSearch")
        self.search.setPlaceholderText("搜索角色名 / 文件名 / 类型")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(300)
        self.search.textChanged.connect(self.on_search_changed)
        toolbar_layout.addWidget(self.search)

        button_count = 3
        insert_index = max(1, title_layout.count() - button_count)
        title_layout.insertWidget(insert_index, toolbar, 1)
        toolbar.hide()

        self.toolbar = toolbar
        self._publish_legacy_attributes()

    def _publish_legacy_attributes(self) -> None:
        self.window.card_browser_title_toolbar = self.toolbar
        self.window.card_browser_title_btn_kk = self.btn_kk
        self.window.card_browser_title_btn_kks = self.btn_kks
        self.window.card_browser_title_thumb_minus = self.thumb_minus
        self.window.card_browser_title_thumb_slider = self.thumb_slider
        self.window.card_browser_title_thumb_plus = self.thumb_plus
        self.window.card_browser_title_search = self.search

    def current_browser(self):
        browser = getattr(self.window, "koi_manage_embedded_resource_browser", None)
        try:
            if bool(getattr(browser, "_managed_embed_removing", False)):
                return None
            if browser is not None and not qt_is_valid(browser):
                return None
            if browser is not None:
                browser.isVisible()
        except RuntimeError:
            return None
        return browser

    def choose_userdata(self, game: str) -> None:
        callback = getattr(self.window, "koi_manage_choose_userdata_folder", None)
        if callable(callback):
            callback(game)

    def on_search_changed(self, text: str) -> None:
        browser = self.current_browser()
        if browser is None or not hasattr(browser, "search_line"):
            return
        if browser.search_line.text() != text:
            browser.search_line.setText(text)

    def on_thumb_changed(self, value: int) -> None:
        browser = self.current_browser()
        if browser is None or not hasattr(browser, "thumb_slider"):
            return
        if browser.thumb_slider.value() != int(value):
            browser.thumb_slider.setValue(int(value))

    def nudge_thumb(self, delta: int) -> None:
        if self.thumb_slider is None:
            return
        value = self.thumb_slider.value() + int(delta)
        self.thumb_slider.setValue(max(self.thumb_slider.minimum(), min(self.thumb_slider.maximum(), value)))

    def sync(self) -> None:
        toolbar = self.toolbar
        top_bar = getattr(self.window, "top_bar", None)
        content_stack = getattr(self.window, "content_stack", None)
        if toolbar is None or content_stack is None:
            return

        visible = content_stack.currentIndex() == CARD_BROWSER_PAGE_INDEX
        toolbar.setVisible(visible)
        if top_bar is not None and hasattr(top_bar, "title_label"):
            top_bar.title_label.setVisible(not visible)
        if not visible:
            return

        browser = self.current_browser()
        if browser is None:
            return

        if self.thumb_slider is not None and hasattr(browser, "thumb_slider"):
            blocker = QSignalBlocker(self.thumb_slider)
            try:
                self.thumb_slider.setRange(browser.thumb_slider.minimum(), browser.thumb_slider.maximum())
                self.thumb_slider.setValue(browser.thumb_slider.value())
            finally:
                del blocker

        if self.search is not None and hasattr(browser, "search_line"):
            blocker = QSignalBlocker(self.search)
            try:
                self.search.setText(browser.search_line.text())
            finally:
                del blocker
