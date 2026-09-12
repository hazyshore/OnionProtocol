import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from ui.pages import settings_page


_app = QApplication.instance() or QApplication([])


class _Line:
    def __init__(self, value: str = "") -> None:
        self.value = value
        self.blocked = False

    def text(self) -> str:
        return self.value

    def setText(self, value: str) -> None:
        self.value = value

    def blockSignals(self, blocked: bool) -> None:
        self.blocked = blocked


def test_path_row_is_editable_and_commits_typed_path():
    host = QWidget()
    layout = QVBoxLayout(host)
    owner = SimpleNamespace(tab_settings=host)
    committed = Mock()

    line = settings_page._path_row(
        owner,
        layout,
        "目录",
        lambda: None,
        lambda: None,
        manual_callback=committed,
    )

    assert not line.isReadOnly()
    assert line.isClearButtonEnabled()
    line.setText(r"D:\Cards")
    line.editingFinished.emit()
    committed.assert_called_once_with()


def test_manual_scene_directory_accepts_quoted_explorer_path():
    with tempfile.TemporaryDirectory() as tmp:
        saved = Mock()
        line = _Line(f'"{tmp}"')
        owner = SimpleNamespace(
            koi_paths={},
            koi_scene_extract_line=line,
            save_config=saved,
        )
        with patch.object(settings_page, "refresh_koi_path_settings") as refresh:
            settings_page.commit_scene_extract_dir(owner)

        expected = str(Path(tmp).resolve(strict=False))
        assert owner.koi_paths["koi_scene_extract_dir"] == expected
        assert line.text() == expected
        saved.assert_called_once_with()
        refresh.assert_called_once_with(owner)


def test_manual_game_root_derives_paths_and_saves_valid_entry():
    saved = Mock()
    line = _Line(r'"D:\Games\KK"')
    owner = SimpleNamespace(
        koi_paths={},
        koi_kk_root_line=line,
        save_config=saved,
    )
    derived = {
        "kk_root": r"D:\Games\KK",
        "kk_mods": r"D:\Games\KK\mods",
    }
    with (
        patch.object(settings_page, "validate_game_root_pair", return_value=(True, "")),
        patch.object(settings_page, "derive_game_paths", return_value=derived),
        patch.object(settings_page, "refresh_koi_path_settings") as refresh,
    ):
        settings_page.commit_game_root(owner, "kk")

    assert owner.koi_paths == derived
    saved.assert_called_once_with()
    refresh.assert_called_once_with(owner)


def test_manual_tool_path_validates_and_persists_executable():
    with tempfile.TemporaryDirectory() as tmp:
        executable = Path(tmp) / "7z.exe"
        executable.write_bytes(b"")
        saved = Mock()
        refresh_tools = Mock()
        owner = SimpleNamespace(
            tool_paths={},
            sevenzip_tool_line=_Line(f'"{executable}"'),
            sz_path="",
            save_config=saved,
            refresh_compression_tool_paths=refresh_tools,
        )
        with patch.object(settings_page, "refresh_tool_path_settings") as refresh:
            settings_page.commit_tool_exe(owner, "sevenzip", "7-Zip", "7z.exe")

        expected = str(executable.resolve(strict=False))
        assert owner.tool_paths["sevenzip"] == expected
        saved.assert_called_once_with()
        refresh_tools.assert_called_once_with()
        refresh.assert_called_once_with(owner)


def test_manual_resource_cache_path_updates_runtime_configuration():
    with tempfile.TemporaryDirectory() as tmp:
        saved = Mock()
        owner = SimpleNamespace(
            koi_paths={},
            resource_browser_cache_line=_Line(f'"{tmp}"'),
            save_config=saved,
        )
        with (
            patch.object(settings_page.rb_cache, "configure_resource_browser_cache_dir") as configure,
            patch.object(settings_page, "refresh_koi_path_settings") as refresh,
        ):
            settings_page.commit_resource_browser_cache_dir(owner)

        expected = str(Path(tmp).resolve(strict=False))
        assert owner.koi_paths["resource_browser_cache_dir"] == expected
        configure.assert_called_once_with(expected)
        saved.assert_called_once_with()
        refresh.assert_called_once_with(owner)
