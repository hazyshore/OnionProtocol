import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox, QWidget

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
    preexisting_top_levels = {id(widget) for widget in app.topLevelWidgets()}
    monkeypatch.setattr(
        main_window_module,
        "auto_load_zipmod_index_on_startup",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(AutoUnpackerApp, "check_environment_startup", lambda _self: None)
    monkeypatch.setattr(AutoUnpackerApp, "ensure_output_dirs", lambda _self: None)
    monkeypatch.setattr(AutoUnpackerApp, "start_update_check", lambda _self, silent=True: None)

    recorder = _TopLevelShowRecorder()
    app.installEventFilter(recorder)
    window = None
    try:
        window = AutoUnpackerApp()
        window.show()
        app.processEvents()

        unexpected = [widget for widget in recorder.widgets if widget is not window]
        assert unexpected == []

        orphaned = [
            widget
            for widget in app.topLevelWidgets()
            if widget is not window
            and id(widget) not in preexisting_top_levels
            and widget.parentWidget() is None
            and not isinstance(widget, (QFileDialog, QMessageBox, QMainWindow))
        ]
        assert orphaned == []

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
    finally:
        app.removeEventFilter(recorder)
        if window is not None:
            window.close()
            window.deleteLater()
        app.processEvents()
