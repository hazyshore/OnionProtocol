from __future__ import annotations

import os
from typing import Any, Mapping

from PySide6 import QtWidgets
from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from app.i18n import tr
from ui.elided_label import ElidedLabel


_THEMED_DIALOGS_INSTALLED = False
_ORIGINAL_QPROGRESS_DIALOG = None
_ORIGINAL_MESSAGEBOX_METHODS: dict[str, Any] = {}


class ThemedDialogTitleBar(QFrame):
    """Small frameless-window title bar shared by themed dialogs."""

    def __init__(self, parent: QDialog, title: str = "", close_callback=None) -> None:
        super().__init__(parent)
        self._drag_pos = None
        self._close_callback = close_callback or parent.reject
        self.setObjectName("ThemedDialogTitleBar")
        self.setFixedHeight(44)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 12, 0)
        layout.setSpacing(8)

        self.icon_label = QLabel(self)
        self.icon_label.setObjectName("ThemedDialogIconLabel")
        self.icon_label.setFixedSize(20, 20)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self._icon_visible = False

        self.title_label = QLabel(title, self)
        self.title_label.setObjectName("ThemedDialogTitleLabel")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.title_label, 1)

        self.close_button = QPushButton("×", self)
        self.close_button.setObjectName("TitleBarCloseButton")
        self.close_button.setToolTip(tr("card_browser.show_detail_tag_picker.text_6c14bd7f6f"))
        self.close_button.setFixedSize(18, 18)
        self.close_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.close_button.clicked.connect(self._close_callback)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.refresh_icon()

    def set_icon_visible(self, visible: bool) -> None:
        self._icon_visible = bool(visible)
        self.refresh_icon()

    def set_title(self, title: str) -> None:
        self.title_label.setText(str(title or ""))

    def refresh_icon(self) -> None:
        if not self._icon_visible:
            self.icon_label.clear()
            self.icon_label.hide()
            return
        window = self.window()
        icon = window.windowIcon() if window is not None else QIcon()
        if icon.isNull():
            app = QApplication.instance()
            icon = app.windowIcon() if app is not None else QIcon()
        pixmap = icon.pixmap(18, 18) if not icon.isNull() else None
        if pixmap is not None and not pixmap.isNull():
            self.icon_label.setPixmap(pixmap)
            self.icon_label.show()
        else:
            self.icon_label.hide()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)


class _ThemedDialogBase(QDialog):
    def __init__(self, parent=None, *, title: str = "") -> None:
        super().__init__(parent)
        self._dialog_result = QDialog.DialogCode.Rejected
        self.setProperty("themedDialog", True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.shell = QFrame(self)
        self.shell.setObjectName("ThemedDialogShell")
        self.shell.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root.addWidget(self.shell)

        self.shell_layout = QVBoxLayout(self.shell)
        self.shell_layout.setContentsMargins(0, 0, 0, 0)
        self.shell_layout.setSpacing(0)

        self.title_bar = ThemedDialogTitleBar(self, title, self._titlebar_close)
        self.shell_layout.addWidget(self.title_bar)

        self.content_frame = QFrame(self.shell)
        self.content_frame.setObjectName("ThemedDialogContent")
        self.content_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.content_layout = QVBoxLayout(self.content_frame)
        self.content_layout.setContentsMargins(18, 16, 18, 16)
        self.content_layout.setSpacing(12)
        self.shell_layout.addWidget(self.content_frame, 1)

        if title:
            self.setWindowTitle(title)

    def setWindowTitle(self, title: str) -> None:
        super().setWindowTitle(str(title or ""))
        if hasattr(self, "title_bar"):
            self.title_bar.set_title(str(title or ""))

    def setWindowIcon(self, icon: QIcon) -> None:
        super().setWindowIcon(icon)
        if hasattr(self, "title_bar"):
            self.title_bar.refresh_icon()

    def _titlebar_close(self) -> None:
        self.reject()


class ThemedDialog(_ThemedDialogBase):
    """Generic themed dialog shell for custom dialog content."""

    def __init__(self, parent=None, *, title: str = "") -> None:
        super().__init__(parent, title=title)
        self.setObjectName("ThemedDialog")


class ThemedMessageBox(_ThemedDialogBase):
    def __init__(
        self,
        parent=None,
        *,
        icon: QMessageBox.Icon = QMessageBox.Icon.NoIcon,
        title: str = "",
        text: str = "",
        buttons=QMessageBox.StandardButton.Ok,
        default_button=QMessageBox.StandardButton.NoButton,
        highlight_default_button: bool = True,
        button_texts: Mapping[QMessageBox.StandardButton, str] | None = None,
    ) -> None:
        super().__init__(parent, title=title)
        self.setObjectName("ThemedMessageBox")
        # Message prompts must remain fully opaque. A translucent top-level
        # window can expose the page below when Windows or a glass theme skips
        # painting one of the child surfaces.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
        self.setAutoFillBackground(True)
        self.setMinimumWidth(420)
        self._clicked_button = QMessageBox.StandardButton.NoButton
        self._default_button = default_button or QMessageBox.StandardButton.NoButton
        self._highlight_default_button = bool(highlight_default_button)
        self._button_texts = dict(button_texts or {})
        self._standard_buttons = _ordered_message_buttons(buttons)
        self._escape_button = self._resolve_escape_button(self._standard_buttons)
        self._opaque_shell_color = ""

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)

        marker = QLabel(_message_icon_text(icon), self)
        marker.setObjectName("ThemedMessageIcon")
        marker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        marker.setFixedSize(34, 30)
        body.addWidget(marker, 0, Qt.AlignmentFlag.AlignTop)

        label = QLabel(str(text or ""), self)
        label.setObjectName("ThemedMessageText")
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(label, 1, Qt.AlignmentFlag.AlignTop)
        self.content_layout.addLayout(body)

        button_row = QHBoxLayout()
        button_row.setContentsMargins(0, 4, 0, 0)
        button_row.setSpacing(8)
        button_row.addStretch(1)
        self._buttons: dict[QPushButton, QMessageBox.StandardButton] = {}
        for standard_button in self._standard_buttons:
            button = QPushButton(
                self._button_texts.get(standard_button)
                or _message_button_text(standard_button),
                self,
            )
            if self._highlight_default_button and _is_primary_message_button(standard_button, default_button):
                button.setObjectName("PrimaryActionButton")
            else:
                button.setProperty("koiOutlinedButton", True)
            button.clicked.connect(lambda _checked=False, value=standard_button: self._finish(value))
            self._buttons[button] = standard_button
            button_row.addWidget(button)
            if standard_button == default_button:
                button.setDefault(True)
                button.setFocus(Qt.FocusReason.OtherFocusReason)
        self.content_layout.addLayout(button_row)

    def _ensure_opaque_shell_background(self) -> None:
        """Keep modal prompts readable even when a theme uses glass colors."""
        self.ensurePolished()
        self.shell.ensurePolished()
        color = self.shell.palette().color(QPalette.ColorRole.Window)
        if not color.isValid() or color.alpha() <= 0:
            color = self.content_frame.palette().color(QPalette.ColorRole.Window)
        if not color.isValid() or color.alpha() <= 0:
            color = self.palette().color(QPalette.ColorRole.Base)
        color.setAlpha(255)
        color_name = color.name()
        if color_name == self._opaque_shell_color:
            return
        self._opaque_shell_color = color_name
        self.setStyleSheet(
            f"QDialog#ThemedMessageBox {{ background-color: {color_name}; }}"
        )
        self.shell.setStyleSheet(
            f"QFrame#ThemedDialogShell {{ background-color: {color_name}; }}"
        )

    def showEvent(self, event) -> None:
        self._ensure_opaque_shell_background()
        super().showEvent(event)

    def _finish(self, button: QMessageBox.StandardButton) -> None:
        self._clicked_button = button
        self.done(int(button.value))

    @staticmethod
    def _resolve_escape_button(buttons: list[QMessageBox.StandardButton]) -> QMessageBox.StandardButton:
        if QMessageBox.StandardButton.Cancel in buttons:
            return QMessageBox.StandardButton.Cancel
        if QMessageBox.StandardButton.Close in buttons:
            return QMessageBox.StandardButton.Close
        if len(buttons) == 1:
            return buttons[0]
        if QMessageBox.StandardButton.No in buttons:
            return QMessageBox.StandardButton.No
        return QMessageBox.StandardButton.NoButton

    def reject(self) -> None:
        button = self._escape_button or QMessageBox.StandardButton.NoButton
        if button == QMessageBox.StandardButton.NoButton:
            self._clicked_button = button
            super().reject()
            return
        self._finish(button)

    def clicked_standard_button(self):
        return self._clicked_button


class ThemedProgressDialog(_ThemedDialogBase):
    canceled = Signal()

    def __init__(self, label_text: str = "", cancel_button_text: str = "", minimum: int = 0, maximum: int = 100, parent=None) -> None:
        super().__init__(parent, title="")
        self.setObjectName("ThemedProgressDialog")
        self.setMinimumWidth(520)
        self._minimum_duration = 0
        self._auto_close = True
        self._auto_reset = True
        self._cancelled = False
        self._cancel_button_text = str(cancel_button_text or "")
        self._label_text = str(label_text or "")

        self.label = ElidedLabel(_progress_label_display_text(self._label_text), self, Qt.TextElideMode.ElideMiddle)
        self.label.setObjectName("ThemedProgressLabel")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setWordWrap(False)
        self.label.setToolTip(self._label_text)
        self.content_layout.addWidget(self.label)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("TaskProgressBar")
        self.progress_bar.setRange(int(minimum), int(maximum))
        self.progress_bar.setValue(int(minimum))
        self.progress_bar.setTextVisible(True)
        self.content_layout.addWidget(self.progress_bar)

        self.button_row = QHBoxLayout()
        self.button_row.setContentsMargins(0, 0, 0, 0)
        self.button_row.addStretch(1)
        self.cancel_button = QPushButton(self._cancel_button_text or tr("dialog.progress.cancel"), self)
        self._style_cancel_button(self.cancel_button)
        self.cancel_button.clicked.connect(self.cancel)
        self.button_row.addWidget(self.cancel_button)
        self.content_layout.addLayout(self.button_row)
        self._sync_cancel_button()

    def _titlebar_close(self) -> None:
        self.cancel()

    def setLabelText(self, text: str) -> None:
        self._label_text = str(text or "")
        self.label.setText(_progress_label_display_text(self._label_text))
        self.label.setToolTip(self._label_text)

    def labelText(self) -> str:
        return self._label_text

    def setCancelButtonText(self, text: str) -> None:
        self._cancel_button_text = str(text or "")
        self.cancel_button.setText(self._cancel_button_text or tr("dialog.progress.cancel"))
        self._sync_cancel_button()

    def setCancelButton(self, button) -> None:
        if button is None:
            self.cancel_button.hide()
            return
        try:
            self.button_row.replaceWidget(self.cancel_button, button)
            self.cancel_button.deleteLater()
        except Exception:
            pass
        self.cancel_button = button
        self._style_cancel_button(self.cancel_button)
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.show()

    def setMinimumDuration(self, value: int) -> None:
        self._minimum_duration = int(value or 0)

    def setAutoClose(self, value: bool) -> None:
        self._auto_close = bool(value)

    def setAutoReset(self, value: bool) -> None:
        self._auto_reset = bool(value)

    def setRange(self, minimum: int, maximum: int) -> None:
        self.progress_bar.setRange(int(minimum), int(maximum))
        if self.progress_bar.value() < int(minimum):
            self.progress_bar.setValue(int(minimum))

    def setMinimum(self, value: int) -> None:
        self.progress_bar.setMinimum(int(value))

    def setMaximum(self, value: int) -> None:
        self.progress_bar.setMaximum(int(value))

    def minimum(self) -> int:
        return self.progress_bar.minimum()

    def maximum(self) -> int:
        return self.progress_bar.maximum()

    def setValue(self, value: int) -> None:
        self.progress_bar.setValue(int(value))
        if self._auto_close and self.maximum() > self.minimum() and int(value) >= self.maximum():
            self.close()
            if self._auto_reset:
                self.reset()

    def value(self) -> int:
        return self.progress_bar.value()

    def reset(self) -> None:
        self._cancelled = False
        self.progress_bar.reset()

    def cancel(self) -> None:
        self._cancelled = True
        self.canceled.emit()
        self.reject()

    def wasCanceled(self) -> bool:
        return self._cancelled

    def _sync_cancel_button(self) -> None:
        self.cancel_button.setVisible(bool(self._cancel_button_text))

    @staticmethod
    def _style_cancel_button(button: QPushButton) -> None:
        button.setObjectName("SecondaryActionButton")
        button.setProperty("koiOutlinedButton", True)


def _message_icon_text(icon: QMessageBox.Icon) -> str:
    if icon == QMessageBox.Icon.Warning:
        return "!"
    if icon == QMessageBox.Icon.Critical:
        return "×"
    if icon == QMessageBox.Icon.Question:
        return "?"
    if icon == QMessageBox.Icon.Information:
        return "i"
    return ""


def _progress_label_display_text(text: str) -> str:
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    return "  ".join(lines) if lines else str(text or "")


def _message_button_text(button: QMessageBox.StandardButton) -> str:
    labels = {
        QMessageBox.StandardButton.Ok: tr("dialog.button.ok"),
        QMessageBox.StandardButton.Cancel: tr("dialog.button.cancel"),
        QMessageBox.StandardButton.Yes: tr("dialog.button.yes"),
        QMessageBox.StandardButton.No: tr("dialog.button.no"),
        QMessageBox.StandardButton.Apply: tr("dialog.button.apply"),
        QMessageBox.StandardButton.Close: tr("dialog.button.close"),
        QMessageBox.StandardButton.Save: tr("dialog.button.save"),
        QMessageBox.StandardButton.Discard: tr("dialog.button.discard"),
        QMessageBox.StandardButton.Abort: tr("dialog.button.abort"),
        QMessageBox.StandardButton.Retry: tr("dialog.button.retry"),
        QMessageBox.StandardButton.Ignore: tr("dialog.button.ignore"),
    }
    return labels.get(button, str(button).split(".")[-1])


def _message_button_in_mask(buttons, button: QMessageBox.StandardButton) -> bool:
    try:
        return bool(buttons & button)
    except Exception:
        try:
            return bool(int(buttons) & int(button.value))
        except Exception:
            return button == buttons


def _ordered_message_buttons(buttons) -> list[QMessageBox.StandardButton]:
    order = [
        QMessageBox.StandardButton.Yes,
        QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Ok,
        QMessageBox.StandardButton.Save,
        QMessageBox.StandardButton.Apply,
        QMessageBox.StandardButton.Retry,
        QMessageBox.StandardButton.Ignore,
        QMessageBox.StandardButton.Discard,
        QMessageBox.StandardButton.Abort,
        QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Close,
    ]
    selected = [button for button in order if _message_button_in_mask(buttons, button)]
    return selected or [QMessageBox.StandardButton.Ok]


def _is_primary_message_button(button: QMessageBox.StandardButton, default_button) -> bool:
    if default_button and default_button != QMessageBox.StandardButton.NoButton:
        return button == default_button
    return button in {QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Save}


def _show_themed_message(parent, icon, title, text, buttons, default_button):
    dialog = ThemedMessageBox(
        parent,
        icon=icon,
        title=str(title or ""),
        text=str(text or ""),
        buttons=buttons,
        default_button=default_button,
    )
    dialog.exec()
    return dialog.clicked_standard_button()


def install_themed_dialog_chrome() -> None:
    """Patch common Qt dialog entry points to use the app's themed chrome."""
    global _THEMED_DIALOGS_INSTALLED, _ORIGINAL_QPROGRESS_DIALOG
    if _THEMED_DIALOGS_INSTALLED:
        return
    platform = os.environ.get("QT_QPA_PLATFORM", "").strip().lower()
    if platform in {"offscreen", "minimal"}:
        return
    if getattr(QtWidgets.QProgressDialog, "__name__", "") == "_HeadlessProgressDialog":
        return

    _ORIGINAL_QPROGRESS_DIALOG = QtWidgets.QProgressDialog
    QtWidgets.QProgressDialog = ThemedProgressDialog

    def information(parent, title, text, buttons=QMessageBox.StandardButton.Ok, defaultButton=QMessageBox.StandardButton.NoButton):
        return _show_themed_message(parent, QMessageBox.Icon.Information, title, text, buttons, defaultButton)

    def warning(parent, title, text, buttons=QMessageBox.StandardButton.Ok, defaultButton=QMessageBox.StandardButton.NoButton):
        return _show_themed_message(parent, QMessageBox.Icon.Warning, title, text, buttons, defaultButton)

    def critical(parent, title, text, buttons=QMessageBox.StandardButton.Ok, defaultButton=QMessageBox.StandardButton.NoButton):
        return _show_themed_message(parent, QMessageBox.Icon.Critical, title, text, buttons, defaultButton)

    def question(
        parent,
        title,
        text,
        buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        defaultButton=QMessageBox.StandardButton.NoButton,
    ):
        return _show_themed_message(parent, QMessageBox.Icon.Question, title, text, buttons, defaultButton)

    for name, func in {
        "information": information,
        "warning": warning,
        "critical": critical,
        "question": question,
    }.items():
        _ORIGINAL_MESSAGEBOX_METHODS[name] = getattr(QtWidgets.QMessageBox, name)
        setattr(QtWidgets.QMessageBox, name, staticmethod(func))
    _THEMED_DIALOGS_INSTALLED = True

class MissingToolDialog(QDialog):
    def __init__(self, parent, msg):
        super().__init__(parent)
        self.setWindowTitle(tr("ui.init.text_a6aa129bbe"))
        self.setMinimumWidth(450)
        
        if parent:
            self.setStyleSheet(parent.styleSheet())
            
        layout = QVBoxLayout(self)
        layout.setSpacing(15)
        layout.setContentsMargins(20, 20, 20, 20)
        
        label = QLabel(msg)
        label.setWordWrap(True)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #f38ba8;")
        layout.addWidget(label)
        
        path_warning = QLabel(tr("ui.init.text_6d5fe871a7"))
        path_warning.setWordWrap(True)
        path_warning.setStyleSheet("font-size: 13px; font-weight: bold; color: #f9e2af;") 
        layout.addWidget(path_warning)
        
        layout.addSpacing(5) 
        
        btn_layout = QHBoxLayout()
        btn_winrar = QPushButton(tr("ui.init.text_aba01cbf77"))
        btn_winrar.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://www.winrar.com.cn")))
        btn_7zip = QPushButton(tr("ui.init.text_03c456250b"))
        btn_7zip.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://www.7-zip.org/")))
        
        btn_ok = QPushButton(tr("ui.init.text_f526c89937"))
        btn_ok.clicked.connect(self.accept)
        
        btn_layout.addWidget(btn_winrar)
        btn_layout.addWidget(btn_7zip)
        btn_layout.addStretch() 
        btn_layout.addWidget(btn_ok)
        layout.addLayout(btn_layout)


def fix_progress_dialog_width(progress, width: int = 520):
    """Keep QProgressDialog from resizing horizontally for long file names."""
    try:
        width = int(width or 520)
        progress.setMinimumWidth(width)
        progress.setMaximumWidth(width)
        progress.setFixedWidth(width)
        label = progress.findChild(QLabel)
        if label is not None:
            if label.objectName() == "ThemedProgressLabel" or hasattr(label, "fullText"):
                label.setWordWrap(False)
            else:
                label.setWordWrap(True)
            label.setMinimumWidth(max(260, width - 64))
            label.setMaximumWidth(max(260, width - 64))
    except Exception:
        pass
    return progress


def configure_total_progress_dialog(progress, format_text: str = tr("ui.configure_total_progress_dialog.text_408766ad39")):
    """Make a QProgressDialog use the same determinate total-progress bar style as task pages."""
    try:
        if progress.minimum() == 0 and progress.maximum() == 0:
            progress.setRange(0, 1)
            progress.setValue(0)
        for bar in progress.findChildren(QProgressBar):
            bar.setObjectName("TaskProgressBar")
            bar.setTextVisible(True)
            bar.setFormat(str(format_text or "%p%"))
            bar.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            bar.setInvertedAppearance(False)
    except Exception:
        pass
    return progress
