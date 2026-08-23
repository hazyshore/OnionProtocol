import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QMessageBox

from core.koi_loader.models import DependencyResolution, MaterialShaderRequirement, MaterialShaderResolution, ModRequirement, ZipmodInfo
from ui.mod_completion import check_queue as koi_zipmod_page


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


class _MultiReport:
    def __init__(self, *, card_path: Path, game: str, sources: dict[str, Path], author: str = "Test Author"):
        self.card_path = str(card_path)
        self.game = game
        self.available = [ModRequirement(guid) for guid in sources]
        self._resolutions = {
            guid: DependencyResolution(
                guid=guid,
                status="available",
                source="repository",
                path=str(source),
            )
            for guid, source in sources.items()
        }
        self.repo_index = {
            guid: ZipmodInfo(
                guid=guid,
                name=f"Mod {guid}",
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
            for guid, source in sources.items()
        }

    def resolution_for(self, guid):
        return self._resolutions.get(str(guid or "").strip().lower())


class _SceneReport(_MultiReport):
    def __init__(self, *, card_path: Path, game: str, sources: dict[str, Path], author: str = "Scene Author"):
        super().__init__(card_path=card_path, game=game, sources=sources, author=author)
        self.card_type = "scene"
        self.available = [
            ModRequirement("scene.body", source="scene_modid"),
            ModRequirement("scene.embedded", source="scene_embedded_kkex"),
        ]


class _Harness:
    def __init__(self, report):
        self.koi_paths = {}
        self.koi_zipmod_mod_check_reports = {
            koi_zipmod_page._path_match_key(report.card_path): report,
        }
        self.logs = []

    def log(self, text):
        self.logs.append(str(text))


class _ShaderReport:
    def __init__(self, *, card_path: Path, game: str, source: Path):
        self.card_path = str(card_path)
        self.game = game
        self.available = []
        self.repo_index = {}
        self.shader_required = [MaterialShaderRequirement("KKUTS")]
        self._shader_resolution = MaterialShaderResolution(
            shader_name="KKUTS",
            status="available",
            source="repository",
            mod_name="KKUTS",
            path=str(source),
        )

    def resolution_for(self, _guid):
        return None

    def shader_resolution_for(self, _shader_name):
        return self._shader_resolution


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

    def test_queue_copy_uses_selected_dependency_rows_when_present(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            card = tmp / "card.png"
            source_one = tmp / "repo" / "one.zipmod"
            source_two = tmp / "repo" / "two.zipmod"
            mods = tmp / "Game" / "mods"
            card.write_bytes(b"card")
            source_one.parent.mkdir(parents=True)
            source_one.write_bytes(b"one")
            source_two.write_bytes(b"two")
            report = _MultiReport(
                card_path=card,
                game="kk",
                sources={
                    "com.example.one": source_one,
                    "com.example.two": source_two,
                },
            )
            harness = _Harness(report)
            copied = []

            def fake_copy(sources, target):
                copied.append((list(sources), Path(target)))
                return len(list(sources)), [], []

            selected_rows = [
                {
                    "card_path": str(card),
                    "guid": "com.example.two",
                    "local_status": "仓库可补",
                }
            ]

            with (
                patch.object(koi_zipmod_page, "mod_check_queue_paths", return_value=[str(card)]),
                patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=(selected_rows, True)),
                patch.object(koi_zipmod_page, "_paths_for_game", return_value=(str(mods), "")),
                patch.object(koi_zipmod_page, "_copy_files_skip_existing", side_effect=fake_copy),
                patch.object(koi_zipmod_page.QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
                patch.object(koi_zipmod_page.QMessageBox, "information"),
            ):
                koi_zipmod_page.copy_available_mods_from_mod_check_queue(harness)

            self.assertEqual(copied, [([source_two], mods / "ForCharactersLoading" / "Test Author")])

    def test_queue_copy_allows_guid_only_report_items_for_trial_completion(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            card = tmp / "card.png"
            source = tmp / "repo" / "mod.zipmod"
            card.write_bytes(b"card")
            source.parent.mkdir(parents=True)
            source.write_bytes(b"mod")
            report = _Report(card_path=card, game="kk", source=source)
            report.available = []
            report.not_found = [ModRequirement("com.example.mod")]
            report._resolution = DependencyResolution(
                guid="com.example.mod",
                status="guid_only",
                source="none",
                path=str(source),
            )
            harness = _Harness(report)
            copied = []

            def fake_copy(sources, target):
                copied.append((list(sources), Path(target)))
                return len(list(sources)), [], []

            with (
                patch.object(koi_zipmod_page, "mod_check_queue_paths", return_value=[str(card)]),
                patch.object(koi_zipmod_page, "_paths_for_game", return_value=(str(tmp / "Game" / "mods"), "")),
                patch.object(koi_zipmod_page, "_copy_files_skip_existing", side_effect=fake_copy),
                patch.object(koi_zipmod_page.QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
                patch.object(koi_zipmod_page.QMessageBox, "information"),
            ):
                koi_zipmod_page.copy_available_mods_from_mod_check_queue(harness)

            self.assertEqual(copied, [([source], tmp / "Game" / "mods" / "ForCharactersLoading" / "Test Author")])

    def test_queue_copy_can_copy_selected_shader_available_row(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            card = tmp / "card.png"
            source = tmp / "repo" / "shader.zipmod"
            mods = tmp / "Game" / "mods"
            card.write_bytes(b"card")
            source.parent.mkdir(parents=True)
            with zipfile.ZipFile(source, "w") as zf:
                zf.writestr(
                    "manifest.xml",
                    '<manifest><guid>shader.guid</guid><author>Shader Author</author><MaterialEditor><Shader Name="KKUTS" /></MaterialEditor></manifest>',
                )
            report = _ShaderReport(card_path=card, game="kk", source=source)
            harness = _Harness(report)
            copied = []

            def fake_copy(sources, target):
                copied.append((list(sources), Path(target)))
                return len(list(sources)), [], []

            selected_rows = [
                {
                    "card_path": str(card),
                    "guid": "",
                    "shader_name": "KKUTS",
                    "local_status": "Shader仓库有",
                }
            ]

            with (
                patch.object(koi_zipmod_page, "mod_check_queue_paths", return_value=[str(card)]),
                patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=(selected_rows, True)),
                patch.object(koi_zipmod_page, "_paths_for_game", return_value=(str(mods), "")),
                patch.object(koi_zipmod_page, "_copy_files_skip_existing", side_effect=fake_copy),
                patch.object(koi_zipmod_page.QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
                patch.object(koi_zipmod_page.QMessageBox, "information"),
            ):
                koi_zipmod_page.copy_available_mods_from_mod_check_queue(harness)

            self.assertEqual(copied, [([source], mods / "ForCharactersLoading" / "Shader Author")])

    def test_queue_copy_splits_scene_body_and_embedded_character_targets(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            card = tmp / "scene.png"
            scene_source = tmp / "repo" / "scene.zipmod"
            embedded_source = tmp / "repo" / "hair.zipmod"
            mods = tmp / "Game" / "mods"
            card.write_bytes(b"card")
            scene_source.parent.mkdir(parents=True)
            scene_source.write_bytes(b"scene")
            embedded_source.write_bytes(b"hair")
            report = _SceneReport(
                card_path=card,
                game="kk",
                sources={
                    "scene.body": scene_source,
                    "scene.embedded": embedded_source,
                },
            )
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

            self.assertIn(([scene_source], mods / "ForStudioScenesLoading" / "Scene Author"), copied)
            self.assertIn(([embedded_source], mods / "ForCharactersLoading" / "Scene Author"), copied)


if __name__ == "__main__":
    unittest.main()
