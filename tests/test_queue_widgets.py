import os
import tempfile
import threading
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QObject, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea, QScrollBar, QTableView, QWidget

from app.i18n import tr
from ui.dialogs import ThemedDialog, ThemedMessageBox, ThemedProgressDialog
from ui.floating_scrollbars import OVERLAY_SCROLLBAR_OBJECT_NAME, RoundedOverlayScrollBar
from ui.mod_upgrade.models import ModUpdateTaskModel
from ui.mod_upgrade.page import ModUpgradePage
from ui.queue_widgets import DropListWidget
import ui.mod_completion.card_queue_scan as card_queue_scan
from ui.mod_completion.card_queue_scan import CardFolderScanDialog, CardFolderScanWorker
from ui.mod_completion.card_queue_scan import CardFolderScanBridge
from ui.scrollbar_fade import install_scrollbar_fade_for_widgets


def _app():
    return QApplication.instance() or QApplication([])


class DropListWidgetTests(unittest.TestCase):
    def test_mod_upgrade_table_uses_pixel_scroll_in_both_directions(self):
        _app()
        table = QTableView()
        table.setObjectName("ModUpgradeTaskTable")
        model = ModUpdateTaskModel()

        ModUpgradePage._configure_table(table, model)

        self.assertEqual(
            table.horizontalScrollMode(),
            QTableView.ScrollMode.ScrollPerPixel,
        )
        self.assertEqual(
            table.verticalScrollMode(),
            QTableView.ScrollMode.ScrollPerPixel,
        )

    def test_mod_upgrade_progress_is_marshaled_to_gui_thread(self):
        app = _app()
        controller = ModUpgradePage.__new__(ModUpgradePage)
        QObject.__init__(controller)
        callback_threads = []
        event_loop = QEventLoop()
        worker_thread = QThread()

        class ProgressEmitter(QObject):
            progress = Signal(str, int, int, str)

        class ProgressBar:
            def setRange(self, _minimum, _maximum):
                callback_threads.append(QThread.currentThread())

            def setValue(self, _value):
                callback_threads.append(QThread.currentThread())
                worker_thread.quit()
                event_loop.quit()

        class StatusLabel:
            def setText(self, _text):
                callback_threads.append(QThread.currentThread())

        controller.progress_bar = ProgressBar()
        controller.status_label = StatusLabel()
        emitter = ProgressEmitter()
        emitter.moveToThread(worker_thread)
        emitter.progress.connect(
            controller._on_progress,
            Qt.ConnectionType.QueuedConnection,
        )
        worker_thread.started.connect(
            lambda: emitter.progress.emit("mirror", 1, 2, "latest.json")
        )

        QTimer.singleShot(3000, event_loop.quit)
        worker_thread.start()
        event_loop.exec()
        worker_thread.quit()
        self.assertTrue(worker_thread.wait(3000))
        self.assertGreaterEqual(len(callback_threads), 3)
        self.assertTrue(all(thread is app.thread() for thread in callback_threads))

    def test_mod_upgrade_apply_button_requires_completed_check(self):
        class FakeWidget:
            def __init__(self):
                self.enabled = None

            def setEnabled(self, value):
                self.enabled = bool(value)

            def setVisible(self, _value):
                pass

            def setValue(self, _value):
                pass

            def setText(self, _value):
                pass

        class FakeController:
            plan = None
            worker = None
            apply_button = FakeWidget()
            cancel_button = FakeWidget()
            pause_button = FakeWidget()
            progress_bar = FakeWidget()
            status_label = FakeWidget()

        controller = FakeController()
        for name in (
            "check_button", "force_button", "history_button", "sources_button",
            "p2p_button", "download_source_combo", "select_button", "clear_button", "changed_button",
            "extra_check",
        ):
            setattr(controller, name, FakeWidget())

        ModUpgradePage._set_busy(controller, False)
        self.assertFalse(controller.apply_button.enabled)
        controller.plan = object()
        ModUpgradePage._set_busy(controller, False)
        self.assertTrue(controller.apply_button.enabled)

    def test_mod_upgrade_apply_without_plan_shows_check_first_message(self):
        class FakeController:
            thread = None
            plan = None
            window = object()

        messages = []
        original = QMessageBox.information
        QMessageBox.information = lambda *args: messages.append(args)
        try:
            ModUpgradePage.apply(FakeController())
        finally:
            QMessageBox.information = original

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0][2], tr("modupgrade.simple.check_first"))

    def test_card_folder_scan_worker_collects_and_validates_pngs(self):
        _app()
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            nested = root / "nested"
            nested.mkdir()
            (root / "ignored.txt").write_text("ignored", encoding="utf-8")
            (root / "valid.png").write_bytes(b"png")
            (nested / "invalid.png").write_bytes(b"png")
            results = []
            progress = []

            def validate(path):
                if Path(path).stem == "valid":
                    return True, "", {"file_type": "character", "card_type": "kk_character"}
                return False, "普通 PNG", {}

            worker = CardFolderScanWorker([str(root)], validate)
            worker.finished.connect(lambda *payload: results.append(payload))
            worker.progress.connect(lambda *payload: progress.append(payload))
            worker.run()

            self.assertEqual(len(results), 1)
            accepted, metadata, rejected, errors, cancelled = results[0]
            self.assertFalse(cancelled)
            self.assertEqual([Path(path).name for path in accepted], ["valid.png"])
            self.assertEqual(metadata[accepted[0]]["file_type"], "character")
            self.assertEqual(len(rejected), 1)
            self.assertEqual(errors, [])
            self.assertTrue(any(item[0] >= 3 for item in progress))

    def test_card_folder_scan_bridge_marshals_finish_to_gui_thread(self):
        app = _app()
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "valid.png"
            path.write_bytes(b"png")

            def validate(_path):
                return True, "", {"file_type": "character"}

            worker_thread = QThread()
            worker = CardFolderScanWorker([raw_tmp], validate)
            bridge = CardFolderScanBridge()
            worker.moveToThread(worker_thread)
            callback_threads = []
            event_loop = QEventLoop()

            def on_finished(*_payload):
                callback_threads.append(QThread.currentThread())
                worker_thread.quit()
                event_loop.quit()

            worker.finished.connect(
                bridge.receive_finished,
                Qt.ConnectionType.QueuedConnection,
            )
            bridge.scanFinished.connect(on_finished)
            worker_thread.started.connect(worker.run)
            QTimer.singleShot(3000, event_loop.quit)
            worker_thread.start()
            event_loop.exec()
            worker_thread.quit()
            self.assertTrue(worker_thread.wait(3000))

            self.assertEqual(len(callback_threads), 1)
            self.assertEqual(callback_threads[0], app.thread())

    def test_card_folder_scan_dialog_is_fixed_size_and_themeable(self):
        _app()
        dialog = CardFolderScanDialog()

        self.assertEqual(dialog.size().width(), 560)
        self.assertEqual(dialog.size().height(), 218)
        self.assertTrue(bool(dialog.property("themedDialog")))
        self.assertEqual(dialog.progress_bar.minimum(), 0)
        self.assertEqual(dialog.progress_bar.maximum(), 0)
        self.assertTrue(bool(dialog.cancel_button.property("koiOutlinedButton")))

    def test_card_folder_scan_dialog_cancel_hides_immediately(self):
        _app()
        dialog = CardFolderScanDialog()
        cancelled = []
        dialog.cancelRequested.connect(lambda: cancelled.append(True))
        dialog.show()
        QApplication.processEvents()

        dialog.cancel_button.click()
        QApplication.processEvents()

        self.assertEqual(cancelled, [True])
        self.assertFalse(dialog.cancel_button.isEnabled())
        self.assertFalse(dialog.isVisible())
        self.assertTrue(dialog.status_label.text())

    def test_card_folder_scan_dialog_shows_determinate_queue_add_progress(self):
        _app()
        dialog = CardFolderScanDialog()

        dialog.begin_queue_add(1000)
        dialog.update_queue_add(256, 1000)

        self.assertEqual(dialog.progress_bar.minimum(), 0)
        self.assertEqual(dialog.progress_bar.maximum(), 1000)
        self.assertEqual(dialog.progress_bar.value(), 256)
        self.assertFalse(dialog.cancel_button.isEnabled())
        self.assertIn("256", dialog.count_label.text())
        self.assertIn("1000", dialog.count_label.text())

    def test_card_folder_scan_worker_cancel_does_not_wait_for_slow_validator(self):
        _app()
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "slow.png"
            path.write_bytes(b"png")
            validator_started = threading.Event()
            release_validator = threading.Event()

            def validate(_path):
                validator_started.set()
                release_validator.wait(5)
                return True, "", {"file_type": "character"}

            worker = CardFolderScanWorker([raw_tmp], validate)
            run_thread = threading.Thread(target=worker.run)
            run_thread.start()
            self.assertTrue(validator_started.wait(1))

            worker.cancel()
            run_thread.join(1)
            try:
                self.assertFalse(run_thread.is_alive())
            finally:
                release_validator.set()
                run_thread.join(1)

    def test_card_folder_scan_worker_skips_stalled_validation(self):
        _app()
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "stalled.png"
            path.write_bytes(b"png")
            validator_started = threading.Event()
            release_validator = threading.Event()
            results = []
            original_timeout = card_queue_scan.CARD_FOLDER_VALIDATION_STALL_TIMEOUT_SECONDS
            card_queue_scan.CARD_FOLDER_VALIDATION_STALL_TIMEOUT_SECONDS = 0.05

            def validate(_path):
                validator_started.set()
                release_validator.wait(5)
                return True, "", {"file_type": "character"}

            try:
                worker = CardFolderScanWorker([raw_tmp], validate)
                worker.finished.connect(lambda *payload: results.append(payload))
                run_thread = threading.Thread(target=worker.run)
                run_thread.start()
                self.assertTrue(validator_started.wait(1))
                run_thread.join(1)
                self.assertFalse(run_thread.is_alive())
                QApplication.processEvents()
                self.assertEqual(len(results), 1)
                self.assertTrue(results[0][2])
                self.assertIn("stalled.png", results[0][2][0])
            finally:
                release_validator.set()
                run_thread.join(1)
                card_queue_scan.CARD_FOLDER_VALIDATION_STALL_TIMEOUT_SECONDS = original_timeout

    def test_bulk_add_emits_queue_changed_once(self):
        _app()
        widget = DropListWidget()
        widget.set_fast_plain_queue_items()
        emissions = []
        widget.queueChanged.connect(lambda: emissions.append(True))

        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            paths = []
            for index in range(5):
                path = tmp / f"card_{index}.png"
                path.write_bytes(b"png")
                paths.append(str(path))

            added = widget.add_queue_paths(paths)

        self.assertEqual(added, 5)
        self.assertEqual(widget.real_count(), 5)
        self.assertEqual(len(emissions), 1)
        self.assertIsNone(widget.itemWidget(widget.item(0)))

    def test_folder_import_records_relative_parent_paths(self):
        _app()
        widget = DropListWidget(is_dir_only=False)

        with tempfile.TemporaryDirectory() as raw_tmp:
            downloads = Path(raw_tmp) / "Downloads"
            nested = downloads / "Alucid" / "Alucid(1)" / "25"
            nested.mkdir(parents=True)
            archive = nested / "1.mp4"
            archive.write_bytes(b"archive")
            direct = Path(raw_tmp) / "direct.zip"
            direct.write_bytes(b"archive")

            widget.add_queue_paths([str(archive)], source_root=str(downloads))
            widget.add_queue_path(str(direct))
            relative_parents = widget.folder_drop_relative_parent_map()

        self.assertEqual(
            Path(relative_parents[os.path.normpath(str(archive))]),
            Path("Alucid") / "Alucid(1)" / "25",
        )
        self.assertNotIn(os.path.normpath(str(direct)), relative_parents)

    def test_prepared_fast_queue_batch_preserves_paths_without_emitting(self):
        _app()
        widget = DropListWidget()
        widget.set_fast_plain_queue_items()
        emissions = []
        widget.queueChanged.connect(lambda: emissions.append(True))
        paths = [f"D:/cards/card_{index}.png" for index in range(2000)]

        added = widget.append_prepared_queue_paths(paths, emit_changed=False)

        self.assertEqual(added, len(paths))
        self.assertEqual(widget.real_count(), len(paths))
        self.assertEqual(emissions, [])
        self.assertEqual(widget.item(0).data(Qt.ItemDataRole.UserRole), os.path.normpath(paths[0]))
        self.assertEqual(widget.item(1999).data(Qt.ItemDataRole.UserRole), os.path.normpath(paths[-1]))

    def test_direct_file_drop_can_bypass_folder_scan_filter(self):
        _app()
        widget = DropListWidget(is_dir_only=False)
        widget.set_folder_drop_scan(
            True,
            recursive=True,
            file_filter=lambda path: str(path).lower().endswith(".png"),
            filter_direct_files=False,
        )

        with tempfile.TemporaryDirectory() as raw_tmp:
            archive = Path(raw_tmp) / "payload.tar.gz"
            archive.write_bytes(b"archive")

            self.assertTrue(widget.should_accept_dropped_file(str(archive)))

    def test_direct_file_drop_filter_stays_enabled_by_default(self):
        _app()
        widget = DropListWidget(is_dir_only=False)
        widget.set_folder_drop_scan(
            True,
            recursive=True,
            file_filter=lambda path: str(path).lower().endswith(".png"),
        )

        with tempfile.TemporaryDirectory() as raw_tmp:
            archive = Path(raw_tmp) / "payload.tar.gz"
            archive.write_bytes(b"archive")

            self.assertFalse(widget.should_accept_dropped_file(str(archive)))

    def test_themed_progress_dialog_hides_titlebar_icon(self):
        _app()
        dialog = ThemedProgressDialog("working", "取消", 0, 10)
        dialog.setWindowTitle("卡片Mod检查队列")

        self.assertEqual(dialog.windowTitle(), "卡片Mod检查队列")
        self.assertFalse(dialog.title_bar.icon_label.isVisible())
        self.assertEqual(dialog.title_bar.title_label.text(), "卡片Mod检查队列")

    def test_themed_progress_dialog_cancel_uses_outlined_action_style(self):
        _app()
        dialog = ThemedProgressDialog("working", "取消", 0, 10)

        self.assertEqual(dialog.cancel_button.objectName(), "SecondaryActionButton")
        self.assertTrue(bool(dialog.cancel_button.property("koiOutlinedButton")))

    def test_themed_message_box_hides_titlebar_icon_even_after_window_icon_set(self):
        _app()
        dialog = ThemedMessageBox(icon=QMessageBox.Icon.Information, title="提示", text="hello")
        pixmap = QPixmap(16, 16)
        pixmap.fill()

        dialog.setWindowIcon(QIcon(pixmap))

        self.assertFalse(dialog.title_bar.icon_label.isVisible())
        self.assertTrue(dialog.title_bar.icon_label.pixmap().isNull())
        self.assertEqual(dialog.title_bar.title_label.text(), "提示")

    def test_themed_message_box_non_primary_buttons_use_outline(self):
        _app()
        dialog = ThemedMessageBox(
            icon=QMessageBox.Icon.Question,
            title="确认升级",
            text="继续吗？",
            buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            default_button=QMessageBox.StandardButton.No,
        )
        yes_button = next(
            button for button, value in dialog._buttons.items()
            if value == QMessageBox.StandardButton.Yes
        )
        no_button = next(
            button for button, value in dialog._buttons.items()
            if value == QMessageBox.StandardButton.No
        )

        self.assertTrue(bool(yes_button.property("koiOutlinedButton")))
        self.assertEqual(no_button.objectName(), "PrimaryActionButton")
        self.assertFalse(bool(no_button.property("koiOutlinedButton")))

    def test_themed_dialog_top_level_is_transparent_for_rounded_shell(self):
        _app()
        dialog = ThemedDialog(title="普通弹窗")

        self.assertTrue(bool(dialog.property("themedDialog")))
        self.assertTrue(dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertTrue(dialog.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground))

    def test_themed_message_box_top_level_is_not_transparent(self):
        _app()
        dialog = ThemedMessageBox(
            icon=QMessageBox.Icon.Information,
            title="Mod升级",
            text="请先检查 Mod 更新",
        )
        dialog._ensure_opaque_shell_background()

        self.assertFalse(dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertFalse(dialog.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground))
        self.assertIn("background-color", dialog.styleSheet())

    def test_themed_message_box_forces_glass_shell_color_opaque(self):
        app = _app()
        previous = app.styleSheet()
        app.setStyleSheet(
            "QFrame#ThemedDialogShell { background-color: rgba(12, 34, 56, 24); }"
        )
        try:
            dialog = ThemedMessageBox(
                icon=QMessageBox.Icon.Information,
                title="Mod升级",
                text="请先检查 Mod 更新",
            )
            dialog._ensure_opaque_shell_background()

            self.assertIn("#0c2238", dialog.shell.styleSheet().casefold())
            self.assertNotIn("rgba", dialog.shell.styleSheet().casefold())
        finally:
            app.setStyleSheet(previous)

    def test_themed_dialog_close_button_stays_square(self):
        _app()
        dialog = ThemedMessageBox(icon=QMessageBox.Icon.Information, title="提示", text="hello")

        self.assertEqual(dialog.title_bar.close_button.minimumWidth(), 18)
        self.assertEqual(dialog.title_bar.close_button.maximumWidth(), 18)
        self.assertEqual(dialog.title_bar.close_button.minimumHeight(), 18)
        self.assertEqual(dialog.title_bar.close_button.maximumHeight(), 18)

    def test_themed_message_icon_uses_larger_aligned_box(self):
        _app()
        dialog = ThemedMessageBox(icon=QMessageBox.Icon.Warning, title="提示", text="hello")
        icon = dialog.findChild(type(dialog.title_bar.title_label), "ThemedMessageIcon")

        self.assertIsNotNone(icon)
        self.assertEqual(icon.minimumWidth(), 34)
        self.assertEqual(icon.maximumWidth(), 34)
        self.assertEqual(icon.minimumHeight(), 30)
        self.assertEqual(icon.maximumHeight(), 30)

    def test_themed_progress_dialog_label_is_single_line_with_full_tooltip(self):
        _app()
        dialog = ThemedProgressDialog("", "取消", 0, 10)
        text = "正在检查：1/5000\nD:/very/long/path/card_name_that_should_be_elided.png"

        dialog.setLabelText(text)

        self.assertFalse(dialog.label.wordWrap())
        self.assertNotIn("\n", dialog.label.text())
        self.assertEqual(dialog.labelText(), text)
        self.assertEqual(dialog.label.toolTip(), text)

    def test_scrollbar_fade_installs_themeable_overlay_scrollbars(self):
        _app()
        area = QScrollArea()
        area.setWidget(QWidget())

        install_scrollbar_fade_for_widgets(area)

        overlays = area.findChildren(QScrollBar, OVERLAY_SCROLLBAR_OBJECT_NAME)
        self.assertEqual(len(overlays), 2)
        self.assertTrue(bool(area.property("_onion_overlay_scrollbars_installed")))
        self.assertTrue(all(isinstance(bar, RoundedOverlayScrollBar) for bar in overlays))
        self.assertTrue(all(bar.styleSheet() == "" for bar in overlays))
        self.assertFalse(bool(area.verticalScrollBar().property("_onion_scrollbar_fade_installed")))

    def test_rounded_overlay_scrollbar_paints_transparent_corners(self):
        _app()
        bar = RoundedOverlayScrollBar(Qt.Orientation.Vertical)
        bar.resize(8, 120)
        bar.setRange(0, 100)
        bar.setPageStep(25)
        bar.setValue(30)
        bar.setHandleColor(QColor("#405060"))
        bar.setHandleRadius(4)
        bar.show()
        QApplication.processEvents()

        image = QImage(bar.size(), QImage.Format.Format_ARGB32)
        image.fill(QColor(0, 0, 0, 0))
        bar.render(image)
        painted = [
            (x, y)
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).alpha() > 0
        ]
        self.assertTrue(painted)
        xs = [point[0] for point in painted]
        ys = [point[1] for point in painted]
        top = min(ys)
        bottom = max(ys)
        left = min(xs)
        right = max(xs)

        self.assertEqual(image.pixelColor(left, top).alpha(), 0)
        self.assertEqual(image.pixelColor(right, top).alpha(), 0)
        self.assertEqual(image.pixelColor(left, bottom).alpha(), 0)
        self.assertEqual(image.pixelColor(right, bottom).alpha(), 0)
        self.assertGreater(image.pixelColor(bar.width() // 2, top).alpha(), 0)
        self.assertGreater(image.pixelColor(bar.width() // 2, bottom).alpha(), 0)

    def test_rounded_overlay_scrollbar_applies_theme_tokens_directly(self):
        _app()
        bar = RoundedOverlayScrollBar(Qt.Orientation.Vertical)

        bar.apply_theme_tokens("#b9cfee", "#5796df", 8)

        self.assertEqual(bar.getHandleColor().name(), "#b9cfee")
        self.assertEqual(bar.getHandleHoverColor().name(), "#5796df")
        self.assertEqual(bar.getHandleRadius(), 8)


if __name__ == "__main__":
    unittest.main()
