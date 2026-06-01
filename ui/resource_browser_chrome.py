from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider


class ResourceBrowserTitleBar(QFrame):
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

        title = QLabel("卡片浏览器" if embedded else "资源浏览器")
        title.setObjectName("ResourceBrowserChromeTitle")
        layout.addWidget(title)

        separator = QFrame()
        separator.setObjectName("ResourceBrowserChromeSeparator")
        separator.setFixedSize(1, 24)
        layout.addWidget(separator)

        if embedded:
            self.btn_kk_userdata = QPushButton("选择 KK UserData")
            self.btn_kk_userdata.setObjectName("ResourceBrowserUserDataButton")
            self.btn_kk_userdata.setFixedHeight(30)
            self.btn_kk_userdata.setToolTip("扫描 KK UserData 下的角色卡、服装卡和场景卡")
            self.btn_kk_userdata.clicked.connect(lambda: window._request_userdata_scan("kk"))
            layout.addWidget(self.btn_kk_userdata)

            self.btn_kks_userdata = QPushButton("选择 KKS UserData")
            self.btn_kks_userdata.setObjectName("ResourceBrowserUserDataButton")
            self.btn_kks_userdata.setFixedHeight(30)
            self.btn_kks_userdata.setToolTip("扫描 KKS UserData 下的角色卡、服装卡和场景卡")
            self.btn_kks_userdata.clicked.connect(lambda: window._request_userdata_scan("kks"))
            layout.addWidget(self.btn_kks_userdata)

        self.library_label = QLabel(Path(window.folder).name if window.folder else "当前扫描结果")
        self.library_label.setObjectName("ResourceBrowserTitle")
        layout.addWidget(self.library_label)

        layout.addStretch(1)

        thumb_minus = QPushButton("-")
        thumb_minus.setObjectName("ResourceBrowserThumbButton")
        thumb_minus.setFixedSize(24, 24)
        thumb_minus.setToolTip("缩小缩略图")
        layout.addWidget(thumb_minus)
        self.thumb_slider = QSlider(Qt.Orientation.Horizontal)
        self.thumb_slider.setRange(84, 208)
        self.thumb_slider.setValue(window.thumb_width)
        self.thumb_slider.setFixedWidth(150)
        layout.addWidget(self.thumb_slider)
        thumb_plus = QPushButton("+")
        thumb_plus.setObjectName("ResourceBrowserThumbButton")
        thumb_plus.setFixedSize(24, 24)
        thumb_plus.setToolTip("放大缩略图")
        layout.addWidget(thumb_plus)
        thumb_minus.clicked.connect(lambda: self.thumb_slider.setValue(max(self.thumb_slider.minimum(), self.thumb_slider.value() - 12)))
        thumb_plus.clicked.connect(lambda: self.thumb_slider.setValue(min(self.thumb_slider.maximum(), self.thumb_slider.value() + 12)))

        self.search_line = QLineEdit()
        self.search_line.setObjectName("ResourceBrowserSearch")
        self.search_line.setPlaceholderText("搜索角色名 / 文件名 / 类型")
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
        self.btn_min.setToolTip("最小化")
        self.btn_min.clicked.connect(window.showMinimized)
        layout.addWidget(self.btn_min)

        self.btn_max = QPushButton("□")
        self.btn_max.setObjectName("ResourceBrowserWindowButton")
        self.btn_max.setFixedSize(34, 30)
        self.btn_max.setToolTip("最大化 / 还原")
        self.btn_max.clicked.connect(self.toggle_max_restore)
        layout.addWidget(self.btn_max)

        self.btn_close = QPushButton("×")
        self.btn_close.setObjectName("ResourceBrowserCloseButton")
        self.btn_close.setFixedSize(34, 30)
        self.btn_close.setToolTip("关闭")
        self.btn_close.clicked.connect(window.close)
        layout.addWidget(self.btn_close)

        if embedded:
            pin.hide()
            self.btn_min.hide()
            self.btn_max.hide()
            self.btn_close.hide()

    def toggle_max_restore(self) -> None:
        window = self.window_ref
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()
        self.update_window_state()

    def update_window_state(self) -> None:
        self.btn_max.setText("❐" if self.window_ref.isMaximized() else "□")

    def mouseDoubleClickEvent(self, event):
        if bool(getattr(self.window_ref, "_embedded", False)):
            super().mouseDoubleClickEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_max_restore()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if bool(getattr(self.window_ref, "_embedded", False)):
            super().mousePressEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if bool(getattr(self.window_ref, "_embedded", False)):
            super().mouseMoveEvent(event)
            return
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton and not self.window().isMaximized():
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)


