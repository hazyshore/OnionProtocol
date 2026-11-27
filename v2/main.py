import sys
import faulthandler
import multiprocessing
import os
import traceback
from datetime import datetime
from pathlib import Path


def _add_vendor_path() -> None:
    bases = [
        Path(__file__).resolve().parent,
        Path(sys.executable).resolve().parent,
    ]
    bundled_base = getattr(sys, "_MEIPASS", None)
    if bundled_base:
        bases.append(Path(bundled_base))

    seen = set()
    for base in bases:
        try:
            vendor = (base / "vendor").resolve()
        except Exception:
            continue
        if vendor in seen:
            continue
        seen.add(vendor)
        if vendor.is_dir():
            vendor_text = str(vendor)
            if vendor_text not in sys.path:
                sys.path.insert(0, vendor_text)
            return


_add_vendor_path()

from PySide6 import QtWidgets  # noqa: E402
from PySide6.QtCore import QEvent, QObject, Qt, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


_CRASH_LOG_HANDLE = None
_ORIGINAL_MESSAGEBOX_INFORMATION = None
_ORIGINAL_MESSAGEBOX_WARNING = None


def _write_crash_log(text: str) -> None:
    try:
        if _CRASH_LOG_HANDLE is not None:
            _CRASH_LOG_HANDLE.write(str(text))
            if not str(text).endswith("\n"):
                _CRASH_LOG_HANDLE.write("\n")
    except Exception:
        pass


class _HeadlessProgressDialog(QObject):
    canceled = Signal()

    def __init__(self, *args, **kwargs):
        parent = kwargs.get("parent")
        if parent is None and args:
            candidate = args[-1]
            if isinstance(candidate, QObject):
                parent = candidate
        super().__init__(parent)
        self._value = 0
        self._minimum = 0
        self._maximum = 100
        self._label = str(args[0]) if args else ""
        self._title = ""
        self._cancelled = False
        _write_crash_log(f"[popup-blocked] QProgressDialog label={self._label!r}")

    def setWindowTitle(self, title): self._title = str(title or "")
    def setWindowModality(self, *_): pass
    def setMinimumDuration(self, *_): pass
    def setAutoClose(self, *_): pass
    def setAutoReset(self, *_): pass
    def setStyleSheet(self, *_): pass
    def setMinimumWidth(self, *_): pass
    def setMaximumWidth(self, *_): pass
    def setFixedWidth(self, *_): pass
    def setCancelButton(self, *_): pass
    def setCancelButtonText(self, *_): pass
    def setLabelText(self, text): self._label = str(text or "")
    def setMinimum(self, value): self._minimum = int(value or 0)
    def setMaximum(self, value): self._maximum = int(value or 0)
    def setValue(self, value): self._value = int(value or 0)
    def setRange(self, minimum, maximum):
        self._minimum = int(minimum or 0)
        self._maximum = int(maximum or 0)
    def value(self): return self._value
    def minimum(self): return self._minimum
    def maximum(self): return self._maximum
    def findChild(self, *_): return None
    def show(self): _write_crash_log(f"[popup-blocked] QProgressDialog.show title={self._title!r} label={self._label!r}")
    def hide(self): pass
    def close(self): pass
    def reset(self): pass
    def cancel(self):
        self._cancelled = True
        self.canceled.emit()
    def wasCanceled(self): return self._cancelled


class _TopLevelWindowLogger(QObject):
    def eventFilter(self, obj, event):
        try:
            if event.type() == QEvent.Type.Show and isinstance(obj, QtWidgets.QWidget) and obj.isWindow():
                title = obj.windowTitle()
                cls = obj.__class__.__name__
                name = obj.objectName()
                _write_crash_log(f"[window-show] class={cls} title={title!r} object={name!r}")
                flags = obj.windowFlags()
                if flags & (Qt.WindowType.Popup | Qt.WindowType.ToolTip):
                    return False
                if cls in {"QWidget", "QFrame"} and not title and not name:
                    _write_crash_log(f"[window-observed-empty] class={cls} title={title!r} object={name!r}")
        except Exception:
            pass
        return False


def _install_qt_dialog_guards() -> None:
    global _ORIGINAL_MESSAGEBOX_INFORMATION, _ORIGINAL_MESSAGEBOX_WARNING
    guard_flag = os.environ.get("ONION_HEADLESS_DIALOG_GUARD", "").strip().lower()
    platform = os.environ.get("QT_QPA_PLATFORM", "").strip().lower()
    if guard_flag not in {"1", "true", "yes", "on"} and platform not in {"offscreen", "minimal"}:
        return
    try:
        QtWidgets.QProgressDialog = _HeadlessProgressDialog
    except Exception:
        pass
    try:
        if _ORIGINAL_MESSAGEBOX_INFORMATION is None:
            _ORIGINAL_MESSAGEBOX_INFORMATION = QtWidgets.QMessageBox.information
        if _ORIGINAL_MESSAGEBOX_WARNING is None:
            _ORIGINAL_MESSAGEBOX_WARNING = QtWidgets.QMessageBox.warning

        def log_information(parent, title, text, *args, **kwargs):
            _write_crash_log(f"[popup-blocked] QMessageBox.information title={str(title or '')!r} text={str(text or '')[:300]!r}")
            return QtWidgets.QMessageBox.StandardButton.Ok

        def log_warning(parent, title, text, *args, **kwargs):
            _write_crash_log(f"[popup-blocked] QMessageBox.warning title={str(title or '')!r} text={str(text or '')[:300]!r}")
            return QtWidgets.QMessageBox.StandardButton.Ok

        QtWidgets.QMessageBox.information = log_information
        QtWidgets.QMessageBox.warning = log_warning
    except Exception:
        pass


def _install_crash_logging() -> None:
    global _CRASH_LOG_HANDLE
    try:
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        log_dir = root / "OnionProtocol" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "crash.log"
        _CRASH_LOG_HANDLE = log_path.open("a", encoding="utf-8", buffering=1)
        _CRASH_LOG_HANDLE.write(f"\n=== OnionProtocol start {datetime.now().isoformat(timespec='seconds')} ===\n")
        faulthandler.enable(file=_CRASH_LOG_HANDLE, all_threads=True)

        def log_unhandled_exception(exc_type, exc, tb):
            try:
                _CRASH_LOG_HANDLE.write("\n--- Unhandled Python exception ---\n")
                traceback.print_exception(exc_type, exc, tb, file=_CRASH_LOG_HANDLE)
            except Exception:
                pass
            sys.__excepthook__(exc_type, exc, tb)

        sys.excepthook = log_unhandled_exception
    except Exception:
        pass


def main() -> int:
    multiprocessing.freeze_support()
    _install_crash_logging()
    _install_qt_dialog_guards()
    app = QApplication(sys.argv)
    app._onion_window_logger = _TopLevelWindowLogger(app)
    app.installEventFilter(app._onion_window_logger)
    splash = None
    from app.paths import resource_root as shared_resource_root

    resource_root = shared_resource_root()
    try:
        from ui.startup_splash import StartupSplash

        splash = StartupSplash(resource_root)
        splash.set_progress(2)
        splash.show()
        app._onion_startup_splash = splash
        splash.destroyed.connect(lambda: setattr(app, "_onion_startup_splash", None))
        app.processEvents()

        from app.i18n import (
            configure_i18n,
            default_startup_config_paths,
            startup_locale_from_config,
            tr,
        )

        app_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        startup_locale = startup_locale_from_config(default_startup_config_paths(app_dir))
        configure_i18n(startup_locale, resource_root)
        from app.version import APP_RELEASE_CHANNEL, APP_VERSION_DISPLAY, app_display_name, release_channel_label

        splash.set_product_info(
            app_display_name(),
            APP_VERSION_DISPLAY,
            release_channel_label(APP_RELEASE_CHANNEL),
        )
        splash.set_progress(8, tr("startup.loading.application"))

        splash.set_progress(16, tr("startup.loading.modules"))
        from ui.dialogs import install_themed_dialog_chrome
        from ui.table_focus import install_global_table_cell_focus_suppression

        install_themed_dialog_chrome()
        install_global_table_cell_focus_suppression(app)
        splash.set_progress(24, tr("startup.loading.modules"))
        from app.main_window import AutoUnpackerApp

        window = AutoUnpackerApp(startup_progress=splash.set_progress)
        splash.set_progress(100, tr("startup.ready"))
        window.show()
        splash.finish(window)
        return app.exec()
    except Exception:
        if splash is not None:
            try:
                splash.abort()
            except RuntimeError:
                pass
        raise


if __name__ == "__main__":
    sys.exit(main())
