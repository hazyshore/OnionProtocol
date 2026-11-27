import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QTextEdit,
    QWidget,
)

import app.main_window as main_window_module
from app.main_window import AutoUnpackerApp


class _TopLevelShowRecorder(QObject):
    def __init__(self):
        super().__init__()
        self.widgets = []

    def eventFilter(self, watched, event):
        if (
            event.type() == QEvent.Type.Show
            and isinstance(watched, QWidget)
            and watched.parentWidget() is None
            and not isinstance(watched, (QFileDialog, QMessageBox))
        ):
            self.widgets.append(watched)
        return False


def _assert_owned_by(window, widget):
    assert widget is not None
    assert widget.parentWidget() is not None
    assert widget.window() is window


def test_startup_does_not_show_orphaned_top_level_widgets(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        main_window_module,
        "auto_load_zipmod_index_on_startup",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        main_window_module,
        "start_configured_plugin_scans_on_startup",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(AutoUnpackerApp, "check_environment_startup", lambda _self: None)
    monkeypatch.setattr(AutoUnpackerApp, "ensure_output_dirs", lambda _self: None)
    monkeypatch.setattr(AutoUnpackerApp, "start_update_check", lambda _self, silent=True: None)

    recorder = _TopLevelShowRecorder()
    app.installEventFilter(recorder)
    window = None
    startup_progress = []
    try:
        window = AutoUnpackerApp(
            startup_progress=lambda value, text: startup_progress.append((value, text))
        )
        window.show()
        for page_index in (0, 2, 4, 6):
            window.content_stack.setCurrentIndex(page_index)
            app.processEvents()

        unexpected = [widget for widget in recorder.widgets if widget is not window]
        assert unexpected == []

        unexpected_stack_children = [
            widget
            for widget in window.content_stack.findChildren(
                QWidget,
                options=Qt.FindChildOption.FindDirectChildrenOnly,
            )
            if isinstance(widget, (QAbstractButton, QComboBox, QLineEdit, QTextEdit))
        ]
        assert unexpected_stack_children == []

        for name in (
            "koi_kk_root_line",
            "btn_cloud_member_status",
            "btn_refresh_themes",
            "about_update_check_button",
            "btn_pack_choose_image_key",
            "btn_unpack_choose_image_key",
            "btn_checkin_run",
        ):
            _assert_owned_by(window, getattr(window, name, None))

        values = [value for value, _text in startup_progress]
        assert values
        assert values == sorted(values)
        assert values[0] == 28
        assert values[-1] == 97
        assert all(text for _value, text in startup_progress)
    finally:
        app.removeEventFilter(recorder)
        if window is not None:
            window.close()
            window.deleteLater()
        app.processEvents()
