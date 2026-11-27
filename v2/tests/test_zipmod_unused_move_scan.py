import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.koi_loader.models import ModRequirement, ZipmodInfo, ZipmodScanResult
from core.koi_loader.zipmod_cache import (
    ZipmodUnusedMoveSourceResult,
    _path_key,
    _scan_unused_move_card_dependencies,
)


def _zipmod_info(path: Path, guid: str) -> ZipmodInfo:
    return ZipmodInfo(
        guid=guid,
        name=path.stem,
        version="1.0",
        author="Test Author",
        description="",
        game="kk",
        schema_ver="1",
        path=str(path),
        relative_path=path.name,
        file_name=path.name,
        file_size=1,
        enabled=True,
        source_root=str(path.parent),
    )


class ZipmodUnusedMoveScanTests(unittest.TestCase):
    def test_parallel_card_scan_collects_used_guids_and_paths(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            mod_path = tmp / "used.zipmod"
            info = _zipmod_info(mod_path, "com.example.used")
            scan = ZipmodScanResult(root=str(tmp), index={"com.example.used": info})
            source = ZipmodUnusedMoveSourceResult(source_label="KK Mods")
            targets = [
                (tmp / "card-a.png", "character", "Female"),
                (tmp / "card-b.png", "character", "Female"),
            ]

            def requirements(path, _kind):
                if path.name == "card-a.png":
                    return [ModRequirement("com.example.used")]
                return [ModRequirement("com.example.missing")]

            progresses = []

            with (
                patch("core.koi_loader.zipmod_cache._unused_move_card_scan_workers", return_value=2),
                patch("core.koi_loader.zipmod_cache._requirements_from_game_card", side_effect=requirements),
            ):
                used_guids, used_path_keys, cancelled = _scan_unused_move_card_dependencies(
                    targets,
                    source,
                    scan,
                    lambda current, total, message: progresses.append((current, total, message)) or True,
                )

            self.assertFalse(cancelled)
            self.assertEqual(source.scanned_cards, 2)
            self.assertEqual(used_guids, {"com.example.used", "com.example.missing"})
            self.assertEqual(used_path_keys, {_path_key(mod_path)})
            self.assertEqual([item[0] for item in progresses], [1, 2])

    def test_card_scan_cancellation_stops_before_submitting_more_work(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            scan = ZipmodScanResult(root=str(tmp))
            source = ZipmodUnusedMoveSourceResult(source_label="KK Mods")
            targets = [
                (tmp / "card-a.png", "character", "Female"),
                (tmp / "card-b.png", "character", "Female"),
            ]

            calls = []

            def requirements(path, _kind):
                calls.append(path.name)
                return [ModRequirement("com.example.used")]

            with (
                patch("core.koi_loader.zipmod_cache._unused_move_card_scan_workers", return_value=1),
                patch("core.koi_loader.zipmod_cache._requirements_from_game_card", side_effect=requirements),
            ):
                used_guids, used_path_keys, cancelled = _scan_unused_move_card_dependencies(
                    targets,
                    source,
                    scan,
                    lambda _current, _total, _message: False,
                )

            self.assertTrue(cancelled)
            self.assertEqual(calls, ["card-a.png"])
            self.assertEqual(source.scanned_cards, 0)
            self.assertEqual(used_guids, set())
            self.assertEqual(used_path_keys, set())


if __name__ == "__main__":
    unittest.main()
