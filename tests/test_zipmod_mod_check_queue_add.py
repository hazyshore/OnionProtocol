import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ui.mod_repository import check_queue as koi_zipmod_page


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


class ModCheckQueueAddTests(unittest.TestCase):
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
