import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.koi_loader import analyze_scene_mod_dependencies
from core.koi_loader.models import DependencyCheckResult, ModRequirement
from ui.resource_browser_v2.browser.card_file_ops import ResourceBrowserCardFileOpsMixin
from ui.resource_browser_v2.dependency_report import dependency_report_to_text


class _Dialog:
    calls = []

    def __init__(self, title, text, parent=None):
        self.calls.append((title, text, parent))

    def exec(self):
        return 0


class _Browser(ResourceBrowserCardFileOpsMixin):
    def __init__(self):
        self.owner_window = SimpleNamespace(
            koi_paths={
                "kk_mods": "D:/game/mods",
                "mod_repository": "D:/repository",
            }
        )


def _report(path: Path, card_type: str) -> DependencyCheckResult:
    return DependencyCheckResult(
        card_path=str(path),
        game="kk",
        game_mods_path="D:/game/mods",
        repository_path="D:/repository",
        card_type=card_type,
    )


class ResourceBrowserDependencyDialogTests(unittest.TestCase):
    def setUp(self):
        _Dialog.calls.clear()

    def test_scene_card_uses_scene_parser_and_complete_report(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "scene.png"
            path.write_bytes(b"png")
            report = _report(path, "scene")
            entry = SimpleNamespace(path=str(path), game="kk", file_type="scene")

            with (
                patch("core.koi_loader.analyze_scene_mod_dependencies", return_value=report) as analyze_scene,
                patch("core.koi_loader.analyze_card_mod_dependencies") as analyze_card,
                patch("ui.resource_browser_v2.dependency_report.dependency_report_to_text", return_value="full report") as format_report,
                patch("ui.resource_browser_v2.browser.card_file_ops.DependencyReportDialog", _Dialog),
            ):
                _Browser()._show_card_dependencies(entry)

            analyze_scene.assert_called_once_with(path, "D:/game/mods", "D:/repository", game="kk")
            analyze_card.assert_not_called()
            format_report.assert_called_once_with(report, include_all=True)
            self.assertEqual(_Dialog.calls[0][1], "full report")

    def test_character_and_coordinate_cards_use_generic_parser(self):
        for file_type in ("character", "coordinate"):
            with self.subTest(file_type=file_type), tempfile.TemporaryDirectory() as raw_tmp:
                path = Path(raw_tmp) / f"{file_type}.png"
                path.write_bytes(b"png")
                report = _report(path, file_type)
                entry = SimpleNamespace(path=str(path), game="kk", file_type=file_type)

                with (
                    patch("core.koi_loader.analyze_scene_mod_dependencies") as analyze_scene,
                    patch("core.koi_loader.analyze_card_mod_dependencies", return_value=report) as analyze_card,
                    patch("ui.resource_browser_v2.dependency_report.dependency_report_to_text", return_value="full report"),
                    patch("ui.resource_browser_v2.browser.card_file_ops.DependencyReportDialog", _Dialog),
                ):
                    _Browser()._show_card_dependencies(entry)

                analyze_card.assert_called_once_with(path, "D:/game/mods", "D:/repository", game="kk")
                analyze_scene.assert_not_called()

    def test_scene_parser_allows_an_unconfigured_game_mods_path(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "scene.png"
            path.write_bytes(b"not-a-png")

            report = analyze_scene_mod_dependencies(path, "", None, game="kk")

            self.assertEqual(report.card_path, str(path))
            self.assertEqual(report.game_index, {})
            self.assertEqual(report.game_mods_path, "")

    def test_complete_report_does_not_truncate_installed_dependencies(self):
        report = DependencyCheckResult(
            card_path="D:/cards/a.png",
            game="kk",
            game_mods_path="D:/game/mods",
            installed=[ModRequirement(guid=f"example.mod.{index:03d}") for index in range(125)],
        )

        text = dependency_report_to_text(report, include_all=True)

        self.assertIn("example.mod.124", text)
        self.assertNotIn("已省略", text)


if __name__ == "__main__":
    unittest.main()
