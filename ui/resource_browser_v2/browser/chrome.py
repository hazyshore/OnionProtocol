# 卡片浏览器标题栏控件：承接搜索框、缩略图滑条和外壳同步。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider

from ui.resource_browser_v2.browser.density import (
    DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE,
    resource_browser_thumb_density_tooltip,
    resource_browser_thumb_slider_range,
)


# 这个类块封装资源浏览器标题Bar，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserTitleBar(QFrame):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, window: "ResourceBrowserWindow"):
        super().__init__(window)
        self.window_ref = window
        self._drag_pos = None
        self.setObjectName("ResourceBrowserChrome")
        self.setFixedHeight(48)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 0, 12, 0)
        layout.setSpacing(10)
        embedded = bool(getattr(window, "_embedded", False))

        menu_button = QPushButton("☰")
        menu_button.setObjectName("ResourceBrowserChromeIconButton")
        menu_button.setFixedSize(30, 30)
        menu_button.setEnabled(False)
        layout.addWidget(menu_button)

        title = QLabel(tr("card_browser.send_card_paths_to_share_center.text_fb54b56c3a") if embedded else tr("card_browser.send_selected_to_share_queue.text_4a28c95496"))
        title.setObjectName("ResourceBrowserChromeTitle")
        layout.addWidget(title)

        separator = QFrame()
        separator.setObjectName("ResourceBrowserChromeSeparator")
        separator.setFixedSize(1, 24)
        layout.addWidget(separator)

        self.library_label = QLabel(Path(window.folder).name if window.folder else tr("card_browser.setup_ui.text_d0389885b0"))
        self.library_label.setObjectName("ResourceBrowserTitle")
        layout.addWidget(self.library_label)

        layout.addStretch(1)

        thumb_minus = QPushButton("-")
        thumb_minus.setObjectName("ResourceBrowserThumbButton")
        thumb_minus.setFixedSize(24, 24)
        thumb_minus.setToolTip(tr("card_browser.init.text_d22e3110bf"))
        layout.addWidget(thumb_minus)
        self.thumb_slider = QSlider(Qt.Orientation.Horizontal)
        self.thumb_slider.setObjectName("ResourceBrowserThumbSlider")
        slider_min, slider_max = resource_browser_thumb_slider_range()
        self.thumb_slider.setRange(slider_min, slider_max)
        self.thumb_slider.setSingleStep(1)
        self.thumb_slider.setPageStep(1)
        self.thumb_slider.setValue(int(getattr(window, "_thumb_density_value", DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE)))
        self.thumb_slider.setToolTip(resource_browser_thumb_density_tooltip(self.thumb_slider.value()))
        self.thumb_slider.setFixedWidth(150)
        layout.addWidget(self.thumb_slider)
        thumb_plus = QPushButton("+")
        thumb_plus.setObjectName("ResourceBrowserThumbButton")
        thumb_plus.setFixedSize(24, 24)
        thumb_plus.setToolTip(tr("card_browser.init.text_93e8eb7492"))
        layout.addWidget(thumb_plus)
        thumb_minus.clicked.connect(lambda: self.thumb_slider.setValue(max(self.thumb_slider.minimum(), self.thumb_slider.value() - 1)))
        thumb_plus.clicked.connect(lambda: self.thumb_slider.setValue(min(self.thumb_slider.maximum(), self.thumb_slider.value() + 1)))

        self.search_line = QLineEdit()
        self.search_line.setObjectName("ResourceBrowserSearch")
        self.search_line.setPlaceholderText(tr("card_browser.setup_ui.text_0af8a5b1d4"))
        self.search_line.setClearButtonEnabled(True)
        self.search_line.setFixedWidth(270)
        layout.addWidget(self.search_line)

        pin = QPushButton("⌁")
        pin.setObjectName("ResourceBrowserChromeIconButton")
        pin.setFixedSize(30, 30)
        pin.setEnabled(False)
        layout.addWidget(pin)

        self.btn_min = QPushButton("−")
        self.btn_min.setObjectName("ResourceBrowserWindowButton")
        self.btn_min.setFixedSize(34, 30)
        self.btn_min.setToolTip(tr("card_browser.init.text_ca8223c5fc"))
        self.btn_min.clicked.connect(window.showMinimized)
        layout.addWidget(self.btn_min)

        self.btn_max = QPushButton("□")
        self.btn_max.setObjectName("ResourceBrowserWindowButton")
        self.btn_max.setFixedSize(34, 30)
        self.btn_max.setToolTip(tr("card_browser.init.text_572113a0f6"))
        self.btn_max.clicked.connect(self.toggle_max_restore)
        layout.addWidget(self.btn_max)

        self.btn_close = QPushButton("×")
        self.btn_close.setObjectName("ResourceBrowserCloseButton")
        self.btn_close.setFixedSize(34, 30)
        self.btn_close.setToolTip(tr("card_browser.show_detail_tag_picker.text_6c14bd7f6f"))
        self.btn_close.clicked.connect(window.close)
        layout.addWidget(self.btn_close)

        if embedded:
            pin.hide()
            self.btn_min.hide()
            self.btn_max.hide()
            self.btn_close.hide()

    # 这个函数块负责处理togglemax恢复，服务浏览器网格、侧栏或详情的当前运行路径。
    def toggle_max_restore(self) -> None:
        window = self.window_ref
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()
        self.update_window_state()

    # 这个函数块负责更新窗口状态状态，避免调用方直接改多个控件。
    def update_window_state(self) -> None:
        self.btn_max.setText("❐" if self.window_ref.isMaximized() else "□")

    # 这个函数块负责处理mouseDoubleClick事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseDoubleClickEvent(self, event):
        if bool(getattr(self.window_ref, "_embedded", False)):
            super().mouseDoubleClickEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_max_restore()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    # 这个函数块负责处理mousePress事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mousePressEvent(self, event):
        if bool(getattr(self.window_ref, "_embedded", False)):
            super().mousePressEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    # 这个函数块负责处理mouse移动事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseMoveEvent(self, event):
        if bool(getattr(self.window_ref, "_embedded", False)):
            super().mouseMoveEvent(event)
            return
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton and not self.window().isMaximized():
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    # 这个函数块负责处理mouseRelease事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)
