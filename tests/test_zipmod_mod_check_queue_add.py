import unittest
from pathlib import Path
from unittest.mock import patch

from ui.pages import koi_zipmod_page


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

    def test_untrusted_paths_still_use_filesystem_validation(self):
        harness = _Harness()
        calls = []
        path = str(Path("D:/cards/missing.png"))

        def fake_validate(path):
            calls.append(path)
            return False, "文件不存在"

        with (
            patch.object(koi_zipmod_page, "_mod_check_queue_card_is_valid", fake_validate),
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


if __name__ == "__main__":
    unittest.main()
