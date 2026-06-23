import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QMessageBox

from core.koi_loader.models import DependencyResolution, ModRequirement, ZipmodInfo
from ui.pages import koi_zipmod_page


class _Report:
    def __init__(self, *, card_path: Path, game: str, source: Path, author: str = "Test Author"):
        self.card_path = str(card_path)
        self.game = game
        self.available = [ModRequirement("com.example.mod")]
        self._resolution = DependencyResolution(
            guid="com.example.mod",
            status="available",
            source="repository",
            path=str(source),
        )
        self.repo_index = {
            "com.example.mod": ZipmodInfo(
                guid="com.example.mod",
                name="Example Mod",
                version="1.0",
                author=author,
                description="",
                game=game,
                schema_ver="1",
                path=str(source),
                relative_path=source.name,
                file_name=source.name,
                file_size=1,
                enabled=True,
                source_root=str(source.parent),
            )
        }

    def resolution_for(self, _guid):
        return self._resolution


class _Harness:
    def __init__(self, report):
        self.koi_paths = {}
        self.koi_zipmod_mod_check_reports = {
            koi_zipmod_page._path_match_key(report.card_path): report,
        }
        self.logs = []

    def log(self, text):
        self.logs.append(str(text))


class ZipmodCopyAvailableModsTests(unittest.TestCase):
    def test_author_target_uses_for_characters_loading_folder(self):
        target = koi_zipmod_page._available_mod_author_target(
            Path("D:/Game/Mods"),
            'Bad:/Author',
        )

        self.assertEqual(target, Path("D:/Game/Mods/ForCharactersLoading/Bad__Author"))

    def test_queue_copy_targets_game_mods_author_folder(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            card = tmp / "card.png"
            source = tmp / "repo" / "mod.zipmod"
            mods = tmp / "Game" / "mods"
            card.write_bytes(b"card")
            source.parent.mkdir(parents=True)
            source.write_bytes(b"mod")
            report = _Report(card_path=card, game="kk", source=source, author="Author One")
            harness = _Harness(report)
            copied = []

            def fake_copy(sources, target):
                copied.append((list(sources), Path(target)))
                return len(list(sources)), [], []

            with (
                patch.object(koi_zipmod_page, "mod_check_queue_paths", return_value=[str(card)]),
                patch.object(koi_zipmod_page, "_paths_for_game", return_value=(str(mods), "")),
                patch.object(koi_zipmod_page, "_copy_files_skip_existing", side_effect=fake_copy),
                patch.object(koi_zipmod_page.QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
                patch.object(koi_zipmod_page.QMessageBox, "information"),
            ):
                koi_zipmod_page.copy_available_mods_from_mod_check_queue(harness)

            self.assertEqual(copied, [([source], mods / "ForCharactersLoading" / "Author One")])

    def test_queue_copy_requires_configured_game_mods_path(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            card = tmp / "card.png"
            source = tmp / "repo" / "mod.zipmod"
            card.write_bytes(b"card")
            source.parent.mkdir(parents=True)
            source.write_bytes(b"mod")
            report = _Report(card_path=card, game="kk", source=source)
            harness = _Harness(report)

            with (
                patch.object(koi_zipmod_page, "mod_check_queue_paths", return_value=[str(card)]),
                patch.object(koi_zipmod_page, "_paths_for_game", return_value=("", "")),
                patch.object(koi_zipmod_page, "_copy_files_skip_existing") as copy_mock,
                patch.object(koi_zipmod_page.QMessageBox, "information") as info_mock,
            ):
                koi_zipmod_page.copy_available_mods_from_mod_check_queue(harness)

            copy_mock.assert_not_called()
            message = str(info_mock.call_args.args[2])
            self.assertIn("游戏 Mods 路径未配置", message)
            self.assertIn("KK Mods", message)


if __name__ == "__main__":
    unittest.main()
