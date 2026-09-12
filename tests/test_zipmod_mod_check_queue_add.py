import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication

from ui.mod_completion import check_queue as koi_zipmod_page


class _FakeQueue:
    PLACEHOLDER_MARK = "__queue_placeholder__"

    def __init__(self):
        self.added = []

    def count(self):
        return 0

    def item(self, _index):
        return None

    def add_queue_paths(self, paths):
        self.added.extend(list(paths))
        return len(paths)

    def ensure_placeholder(self):
        return None


class _Harness:
    def __init__(self):
        self.koi_zipmod_mod_check_queue = _FakeQueue()
        self.koi_zipmod_mod_check_queue_metadata = {}


class _PreparedItem:
    def __init__(self, path):
        self.path = path

    def data(self, role):
        if role == Qt.ItemDataRole.UserRole:
            return self.path
        return None


class _PreparedQueue:
    PLACEHOLDER_MARK = "__queue_placeholder__"

    def __init__(self, paths):
        self.items = [_PreparedItem(path) for path in paths]
        self.item_calls = 0

    def count(self):
        return len(self.items)

    def item(self, index):
        self.item_calls += 1
        return self.items[index]


def _core_app():
    return QApplication.instance() or QApplication([])


class ModCheckQueueAddTests(unittest.TestCase):
    def test_check_preparation_uses_kks_target_for_kk_card_when_kk_mods_unset(self):
        _core_app()
        path = "D:/cards/kk_card.png"
        queue = _PreparedQueue([path])
        page = QObject()
        page.koi_paths = {"kk_mods": "", "kks_mods": "D:/KKS/mods"}
        page.koi_zipmod_mod_check_queue_metadata = {
            path: {"game": "kk", "card_type": "kk_character", "file_type": "character"}
        }
        preparation = koi_zipmod_page._ModCheckQueuePreparation(
            page,
            queue=queue,
            item_count=1,
            fallback_game="kk",
            kk_mods="",
            kks_mods="D:/KKS/mods",
            primary_repo="",
            repo_sources=[],
        )

        preparation._prepare_next_batch()

        self.assertEqual(len(preparation.jobs), 1)
        self.assertEqual(preparation.jobs[0]["game"], "kks")
        self.assertEqual(preparation.jobs[0]["mods"], "D:/KKS/mods")

    def test_queue_count_does_not_walk_large_queue(self):
        queue = _PreparedQueue([f"D:/cards/card_{index}.png" for index in range(1000)])
        owner = SimpleNamespace(koi_zipmod_mod_check_queue=queue)

        self.assertEqual(koi_zipmod_page._mod_check_queue_item_count(owner), 1000)
        self.assertEqual(queue.item_calls, 0)

    def test_check_preparation_yields_to_event_loop_and_preserves_order(self):
        _core_app()
        paths = [f"D:/cards/card_{index}.png" for index in range(1024)]
        queue = _PreparedQueue(paths)
        page = QObject()
        page.koi_paths = {}
        page.koi_zipmod_mod_check_queue_metadata = {
            path: {"card_type": "kk_character", "file_type": "character"}
            for path in paths
        }
        preparation = koi_zipmod_page._ModCheckQueuePreparation(
            page,
            queue=queue,
            item_count=len(paths),
            fallback_game="kk",
            kk_mods="D:/KK/mods",
            kks_mods="D:/KKS/mods",
            primary_repo="D:/repo",
            repo_sources=[{"root": "D:/repo"}],
            batch_size=64,
        )
        progress_values = []
        heartbeat_count = 0
        completed = []
        loop = QEventLoop()
        heartbeat = QTimer()
        heartbeat.setInterval(0)

        def on_heartbeat():
            nonlocal heartbeat_count
            heartbeat_count += 1

        preparation.progressChanged.connect(
            lambda current, _total, _message: progress_values.append(current)
        )
        preparation.completed.connect(
            lambda jobs, prepared_paths: (
                completed.append((list(jobs), list(prepared_paths))),
                loop.quit(),
            )
        )
        heartbeat.timeout.connect(on_heartbeat)
        QTimer.singleShot(3000, loop.quit)
        heartbeat.start()
        preparation.start()
        loop.exec()
        heartbeat.stop()

        self.assertEqual(len(completed), 1)
        jobs, prepared_paths = completed[0]
        self.assertEqual(prepared_paths, paths)
        self.assertEqual([job["path"] for job in jobs], paths)
        self.assertTrue(all(job["game"] == "kk" for job in jobs))
        self.assertGreater(len(progress_values), 2)
        self.assertGreater(heartbeat_count, 1)

    def test_check_preparation_can_cancel_between_batches(self):
        _core_app()
        paths = [f"D:/cards/card_{index}.png" for index in range(512)]
        queue = _PreparedQueue(paths)
        page = QObject()
        page.koi_paths = {}
        page.koi_zipmod_mod_check_queue_metadata = {
            path: {"card_type": "kks_character", "file_type": "character"}
            for path in paths
        }
        preparation = koi_zipmod_page._ModCheckQueuePreparation(
            page,
            queue=queue,
            item_count=len(paths),
            fallback_game="kk",
            kk_mods="D:/KK/mods",
            kks_mods="D:/KKS/mods",
            primary_repo="",
            repo_sources=[],
            batch_size=32,
        )
        cancelled = []
        completed = []
        loop = QEventLoop()

        def cancel_after_first_batch(current, _total, _message):
            if current >= 32:
                preparation.cancel()

        preparation.progressChanged.connect(cancel_after_first_batch)
        preparation.cancelled.connect(lambda: (cancelled.append(True), loop.quit()))
        preparation.completed.connect(lambda *_args: completed.append(True))
        QTimer.singleShot(3000, loop.quit)
        preparation.start()
        loop.exec()

        self.assertEqual(cancelled, [True])
        self.assertEqual(completed, [])
        self.assertEqual(len(preparation.jobs), 32)

    def test_trusted_existing_skips_filesystem_validation(self):
        harness = _Harness()
        path = str(Path("D:/cards/missing-but-indexed.png"))

        with (
            patch.object(
                koi_zipmod_page,
                "_mod_check_queue_card_is_valid",
                side_effect=AssertionError("trusted browser index paths should not be stat-checked"),
            ),
            patch.object(koi_zipmod_page, "update_mod_check_queue_status", lambda _self: None),
            patch.object(koi_zipmod_page, "_log_zipmod_report", lambda *_args, **_kwargs: None),
        ):
            accepted, rejected = koi_zipmod_page.add_cards_to_mod_check_queue(
                harness,
                [path],
                card_metadata={path: {"game": "kk", "file_type": "character"}},
                trusted_existing=True,
            )

        self.assertEqual(accepted, [path])
        self.assertEqual(rejected, [])
        self.assertEqual(harness.koi_zipmod_mod_check_queue.added, [path])
        self.assertEqual(
            harness.koi_zipmod_mod_check_queue_metadata[path]["file_type"],
            "character",
        )

    def test_trusted_existing_accepts_scene_metadata(self):
        harness = _Harness()
        path = str(Path("D:/cards/indexed-scene.png"))

        with (
            patch.object(
                koi_zipmod_page,
                "_mod_check_queue_card_is_valid",
                side_effect=AssertionError("trusted browser index paths should not be stat-checked"),
            ),
            patch.object(koi_zipmod_page, "update_mod_check_queue_status", lambda _self: None),
            patch.object(koi_zipmod_page, "_log_zipmod_report", lambda *_args, **_kwargs: None),
        ):
            accepted, rejected = koi_zipmod_page.add_cards_to_mod_check_queue(
                harness,
                [path],
                card_metadata={path: {"game": "kk", "file_type": "scene"}},
                trusted_existing=True,
            )

        self.assertEqual(accepted, [path])
        self.assertEqual(rejected, [])
        self.assertEqual(harness.koi_zipmod_mod_check_queue.added, [path])

    def test_untrusted_paths_still_use_filesystem_validation(self):
        harness = _Harness()
        calls = []
        path = str(Path("D:/cards/missing.png"))

        def fake_validate(path):
            calls.append(path)
            return False, "文件不存在", {}

        with (
            patch.object(koi_zipmod_page, "_mod_check_queue_card_metadata", fake_validate),
            patch.object(koi_zipmod_page, "update_mod_check_queue_status", lambda _self: None),
            patch.object(koi_zipmod_page, "_log_zipmod_report", lambda *_args, **_kwargs: None),
        ):
            accepted, rejected = koi_zipmod_page.add_cards_to_mod_check_queue(
                harness,
                [path],
                trusted_existing=False,
            )

        self.assertEqual(accepted, [])
        self.assertEqual(rejected, ["missing.png: 文件不存在"])
        self.assertEqual(calls, [path])

    def test_untrusted_rejects_non_png_before_card_detection(self):
        harness = _Harness()
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = str(Path(raw_tmp) / "readme.txt")
            Path(path).write_text("not a card", encoding="utf-8")

            with (
                patch.object(
                    koi_zipmod_page,
                    "detect_card",
                    side_effect=AssertionError("non-png files should be rejected before card detection"),
                ),
                patch.object(koi_zipmod_page, "update_mod_check_queue_status", lambda _self: None),
                patch.object(koi_zipmod_page, "_log_zipmod_report", lambda *_args, **_kwargs: None),
            ):
                accepted, rejected = koi_zipmod_page.add_cards_to_mod_check_queue(harness, [path])

        self.assertEqual(accepted, [])
        self.assertEqual(rejected, ["readme.txt: 只支持 PNG 卡片"])
        self.assertEqual(harness.koi_zipmod_mod_check_queue.added, [])

    def test_untrusted_accepts_scene_card_png(self):
        harness = _Harness()
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = str(Path(raw_tmp) / "scene.png")
            Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")

            with (
                patch.object(koi_zipmod_page, "detect_card", return_value=SimpleNamespace(is_card=True, card_type="scene")),
                patch.object(koi_zipmod_page, "update_mod_check_queue_status", lambda _self: None),
                patch.object(koi_zipmod_page, "_log_zipmod_report", lambda *_args, **_kwargs: None),
            ):
                accepted, rejected = koi_zipmod_page.add_cards_to_mod_check_queue(harness, [path])

        self.assertEqual(accepted, [path])
        self.assertEqual(rejected, [])
        self.assertEqual(harness.koi_zipmod_mod_check_queue.added, [path])
        self.assertEqual(harness.koi_zipmod_mod_check_queue_metadata[path]["file_type"], "scene")

    def test_untrusted_accepts_coordinate_card_png(self):
        harness = _Harness()
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = str(Path(raw_tmp) / "coordinate.png")
            Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")

            with (
                patch.object(koi_zipmod_page, "detect_card", return_value=SimpleNamespace(is_card=True, card_type="clothes")),
                patch.object(koi_zipmod_page, "update_mod_check_queue_status", lambda _self: None),
                patch.object(koi_zipmod_page, "_log_zipmod_report", lambda *_args, **_kwargs: None),
            ):
                accepted, rejected = koi_zipmod_page.add_cards_to_mod_check_queue(harness, [path])

        self.assertEqual(accepted, [path])
        self.assertEqual(rejected, [])
        self.assertEqual(harness.koi_zipmod_mod_check_queue.added, [path])

    def test_untrusted_accepts_character_card_png(self):
        harness = _Harness()
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = str(Path(raw_tmp) / "card.png")
            Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")

            with (
                patch.object(koi_zipmod_page, "detect_card", return_value=SimpleNamespace(is_card=True, card_type="kks_character")),
                patch.object(koi_zipmod_page, "update_mod_check_queue_status", lambda _self: None),
                patch.object(koi_zipmod_page, "_log_zipmod_report", lambda *_args, **_kwargs: None),
            ):
                accepted, rejected = koi_zipmod_page.add_cards_to_mod_check_queue(harness, [path])

        self.assertEqual(accepted, [path])
        self.assertEqual(rejected, [])
        self.assertEqual(harness.koi_zipmod_mod_check_queue.added, [path])


if __name__ == "__main__":
    unittest.main()
