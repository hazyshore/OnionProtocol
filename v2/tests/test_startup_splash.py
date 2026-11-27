import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QProgressBar

from ui.startup_splash import StartupSplash


def _app():
    return QApplication.instance() or QApplication([])


def _flush_deferred_deletes():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _app().processEvents()


def test_startup_splash_uses_gradient_when_background_is_missing(tmp_path):
    _app()
    splash = StartupSplash(tmp_path)
    try:
        assert splash.objectName() == "StartupSplash"
        assert not splash.has_background_image
        splash.show()
        splash.repaint()
        assert splash.isVisible()
    finally:
        splash.abort()
        _flush_deferred_deletes()


def test_startup_splash_loads_optional_background(tmp_path):
    _app()
    icons_dir = tmp_path / "icons"
    icons_dir.mkdir()
    image = QImage(96, 48, QImage.Format.Format_RGB32)
    image.fill(QColor("#24683f"))
    assert image.save(str(icons_dir / "splash_background.jpg"))

    splash = StartupSplash(tmp_path)
    try:
        assert splash.has_background_image
        splash.show()
        splash.repaint()
    finally:
        splash.abort()
        _flush_deferred_deletes()


def test_startup_splash_prefers_random_background_directory(tmp_path):
    _app()
    icons_dir = tmp_path / "icons"
    backgrounds_dir = icons_dir / "splash_backgrounds"
    backgrounds_dir.mkdir(parents=True)
    image = QImage(96, 48, QImage.Format.Format_RGB32)
    image.fill(QColor("#24683f"))
    expected = backgrounds_dir / "candidate.jpg"
    assert image.save(str(expected))
    image.fill(QColor("#683f24"))
    assert image.save(str(icons_dir / "splash_background.jpg"))

    splash = StartupSplash(tmp_path)
    try:
        assert splash.has_background_image
        assert splash.background_path == expected
    finally:
        splash.abort()
        _flush_deferred_deletes()


def test_startup_progress_is_clamped_and_never_moves_backwards(tmp_path):
    _app()
    splash = StartupSplash(tmp_path)
    try:
        splash.set_product_info("OnionProtocol Test", "9.9.9", "Test")
        splash.set_progress(62, "Loading cards")
        splash.set_progress(15, "Still loading")
        assert splash.progress_value == 62
        assert splash.status_label.fullText() == "Still loading"
        assert splash.product_label.fullText() == "OnionProtocol Test"
        assert splash.version_label.fullText() == "9.9.9"
        assert splash.channel_label.fullText() == "Test"
        assert splash.findChildren(QProgressBar) == []

        splash.set_progress(400, "Ready")
        assert splash.progress_value == 100
    finally:
        splash.abort()
        _flush_deferred_deletes()


def test_startup_splash_fades_out_and_deletes_itself(tmp_path):
    _app()
    splash = StartupSplash(tmp_path)
    destroyed = []
    splash.destroyed.connect(lambda: destroyed.append(True))
    splash.show()
    splash.finish()

    QTest.qWait(220)
    _flush_deferred_deletes()
    assert destroyed == [True]


def test_localized_product_name_is_split_to_avoid_footer_clipping(tmp_path):
    _app()
    splash = StartupSplash(tmp_path)
    try:
        splash.set_product_info("洋葱协议（OnionProtocol）", "2.2.6 Alpha", "Alpha 内测")
        assert splash.product_label.fullText() == "洋葱协议"
        assert splash.channel_label.fullText() == "OnionProtocol · Alpha 内测"
        assert splash.version_label.fullText() == "2.2.6 Alpha"
    finally:
        splash.abort()
        _flush_deferred_deletes()
