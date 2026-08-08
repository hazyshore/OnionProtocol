import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.koi_loader import sideloader_cache


class SideloaderCacheTests(unittest.TestCase):
    def test_parse_tasklist_csv_only_returns_game_processes(self):
        output = (
            '"explorer.exe","100","Console","1","10,000 K"\n'
            '"CharaStudio.exe","200","Console","1","20,000 K"\n'
            '"KOIKATU.EXE","300","Console","1","30,000 K"\n'
        )

        self.assertEqual(
            sideloader_cache.parse_tasklist_csv(output),
            ("CharaStudio.exe", "KOIKATU.EXE"),
        )

    def test_process_check_reports_running_game(self):
        def runner(*_args, **_kwargs):
            return SimpleNamespace(
                stdout='"KoikatsuSunshine.exe","123","Console","1","10 K"\n'
            )

        with patch.object(sideloader_cache.os, "name", "nt"):
            result = sideloader_cache.check_running_game_processes(runner=runner)

        self.assertTrue(result.checked)
        self.assertEqual(result.running_processes, ("KoikatsuSunshine.exe",))

    def test_process_check_failure_is_unverified(self):
        def runner(*_args, **_kwargs):
            raise OSError("tasklist unavailable")

        with patch.object(sideloader_cache.os, "name", "nt"):
            result = sideloader_cache.check_running_game_processes(runner=runner)

        self.assertFalse(result.checked)
        self.assertIn("tasklist unavailable", result.error)

    def test_cleanup_deletes_the_complete_cache_folder(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "Koikatu"
            bepinex = root / "BepInEx"
            cache = bepinex / "cache" / sideloader_cache.SIDELOADER_ZIPMOD_CACHE_NAME
            cache.parent.mkdir(parents=True)
            cache.write_bytes(b"cache")
            parts = [cache.with_name(f"{cache.name}.{index}") for index in range(3)]
            for part in parts:
                part.write_bytes(b"cache-part")
            (cache.parent / "another_plugin_cache.bin").write_bytes(b"other-cache")

            result = sideloader_cache.clear_sideloader_zipmod_cache(
                {"kk_bepinex": str(bepinex)},
                process_check=sideloader_cache.GameProcessCheck(),
            )

            self.assertFalse(cache.parent.exists())
            self.assertEqual(result.deleted_paths, [str(cache.parent)])
            self.assertEqual(result.errors, [])
            self.assertEqual(result.missing_paths, [])

    def test_cleanup_does_not_delete_cache_when_game_is_running(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "Koikatu"
            bepinex = root / "BepInEx"
            cache = bepinex / "cache" / sideloader_cache.SIDELOADER_ZIPMOD_CACHE_NAME
            cache.parent.mkdir(parents=True)
            cache.write_bytes(b"cache")

            result = sideloader_cache.clear_sideloader_zipmod_cache(
                {"kk_bepinex": str(bepinex)},
                process_check=sideloader_cache.GameProcessCheck(
                    running_processes=("CharaStudio.exe",),
                ),
            )

            self.assertTrue(cache.exists())
            self.assertEqual(result.deleted_paths, [])
            self.assertIn("CharaStudio.exe", result.skipped_reason)


if __name__ == "__main__":
    unittest.main()
