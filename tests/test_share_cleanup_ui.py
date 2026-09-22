from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget

from core.koi_loader.resource_cleanup import CleanupEntry, CleanupOptions, scan_cleanup
from ui.cards import create_card
import ui.pages.koi_share_page as koi_share_page
from ui.pages.koi_share_page import (
    _cleanup_options_from_ui,
    _share_cleanup_output_folder_for_open,
    _set_share_organize_busy,
    _set_share_organize_mode,
    refresh_share_organize_table,
    setup_share_organize_tab,
)


_app = QApplication.instance() or QApplication([])


class _Host(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.koi_paths = {}

    def create_card(self, title="", object_name=""):
        return create_card(title, object_name, self)

    def save_config(self) -> None:
        pass


def test_cleanup_mode_controls_table_and_busy_state() -> None:
    host = _Host()
    tab = QWidget(host)
    setup_share_organize_tab(host, tab)
    assert host.koi_share_organize_mode_combo.findData("cleanup") >= 0
    assert host.koi_share_organize_mode_combo.findData("mixed") == -1
    assert not hasattr(host, "koi_share_cleanup_backup_check")
    assert not hasattr(host, "koi_share_cleanup_backup_line")
    assert not hasattr(host, "koi_share_cleanup_result_button")
    assert host.koi_share_cleanup_output_line.text() == ""
    for attr_name in (
        "koi_share_cleanup_normalize_mods_check",
        "koi_share_cleanup_split_scene_check",
        "koi_share_cleanup_skip_archives_check",
        "koi_share_cleanup_skip_resources_check",
        "koi_share_cleanup_author_group_combo",
        "koi_share_cleanup_split_generations_check",
        "koi_share_cleanup_remove_invalid_check",
        "koi_share_cleanup_flatten_check",
        "koi_share_cleanup_clean_garbage_check",
        "koi_share_cleanup_strict_check",
        "koi_share_cleanup_move_sources_check",
    ):
        assert getattr(host, attr_name).toolTip()
    assert not hasattr(host, "koi_share_cleanup_recursive_check")
    assert not host.koi_share_cleanup_normalize_mods_check.isChecked()
    assert host.koi_share_cleanup_split_scene_check.isChecked()
    assert host.koi_share_cleanup_skip_archives_check.isChecked()
    assert not host.koi_share_cleanup_skip_resources_check.isChecked()
    assert not hasattr(host, "koi_share_cleanup_preserve_top_level_check")
    assert host.koi_share_cleanup_author_group_combo.currentData() == "none"
    assert host.koi_share_cleanup_split_generations_check.isChecked()
    assert host.koi_share_cleanup_remove_invalid_check.isChecked()
    assert not host.koi_share_cleanup_flatten_check.isChecked()
    assert not host.koi_share_cleanup_clean_garbage_check.isChecked()
    assert host.koi_share_cleanup_strict_check.isChecked()
    assert not host.koi_share_cleanup_move_sources_check.isChecked()

    _set_share_organize_mode(host, "cleanup")
    assert host.koi_share_cleanup_panel.isVisibleTo(tab)
    host.koi_share_cleanup_entries = [
        CleanupEntry(source="C:/downloads/card.png", relative_source="card.png", kind="card", target="KK/角色卡/card.png")
    ]
    refresh_share_organize_table(host)
    assert host.koi_share_organize_table.columnCount() == 10
    assert host.koi_share_organize_table.rowCount() == 1

    _set_share_organize_busy(host, True)
    assert not host.koi_share_cleanup_restore_button.isEnabled()
    assert not host.koi_share_cleanup_move_sources_check.isEnabled()
    _set_share_organize_busy(host, False)
    assert host.koi_share_cleanup_restore_button.isEnabled()
    assert host.koi_share_cleanup_move_sources_check.isEnabled()


def test_scene_timeline_split_option_is_restored_from_config() -> None:
    host = _Host()
    host.koi_paths = {
        "share_organize_options": {
            "mode": "cleanup",
            "cleanup": {
                "output": "D:/old-cleanup-output",
                "recursive": False,
                "split_scene_timeline": False,
                "skip_unrelated_archives": False,
                "skip_unrelated_resources": True,
                "preserve_top_level_folders": True,
                "move_source_files": True,
            },
        }
    }
    tab = QWidget(host)

    setup_share_organize_tab(host, tab)

    assert not host.koi_share_cleanup_split_scene_check.isChecked()
    assert not host.koi_share_cleanup_skip_archives_check.isChecked()
    assert host.koi_share_cleanup_skip_resources_check.isChecked()
    assert host.koi_share_cleanup_author_group_combo.currentData() == "preserve"
    assert host.koi_share_cleanup_move_sources_check.isChecked()
    assert not hasattr(host, "koi_share_cleanup_recursive_check")
    assert host.koi_share_cleanup_output_line.text() == ""


def test_cleanup_ui_wraps_results_inside_selected_location(tmp_path) -> None:
    host = _Host()
    tab = QWidget(host)
    setup_share_organize_tab(host, tab)
    source = tmp_path / "资源包"
    output_parent = tmp_path / "整理存放位置"
    source.mkdir()
    output_parent.mkdir()
    host.koi_share_cleanup_source_line.setText(str(source))
    host.koi_share_cleanup_output_line.setText(str(output_parent))

    options = _cleanup_options_from_ui(host)
    output = Path(options.output_root)

    assert output.parent == output_parent
    assert output.name.startswith("资源包_整理_")
    assert options.recursive is True
    assert options.move_source_files is False
    assert host.koi_share_cleanup_output_line.text() == str(output_parent)


def test_author_grouping_modes_persist_and_invalidate_old_preview(tmp_path) -> None:
    host = _Host()
    tab = QWidget(host)
    setup_share_organize_tab(host, tab)
    _set_share_organize_mode(host, "cleanup")
    source = tmp_path / "source"
    source.mkdir()
    host.koi_share_cleanup_source_line.setText(str(source))
    combo = host.koi_share_cleanup_author_group_combo
    assert combo.count() == 3
    assert host.koi_share_cleanup_author_rules_button.isHidden()
    combo.setCurrentIndex(combo.findData("preserve"))
    assert _cleanup_options_from_ui(host).preserve_top_level_folders
    host.koi_share_cleanup_plan = object()
    host.koi_share_cleanup_entries = [CleanupEntry(source="card.png", relative_source="card.png", kind="card")]
    combo.setCurrentIndex(combo.findData("rules"))
    assert host.koi_share_cleanup_plan is None
    assert host.koi_share_cleanup_entries == []
    assert not host.koi_share_cleanup_execute_button.isEnabled()
    assert not host.koi_share_cleanup_author_rules_button.isHidden()
    assert not _cleanup_options_from_ui(host).preserve_top_level_folders
    host.koi_share_cleanup_author_rules = "一萌 | Yimeng\nNumb"
    koi_share_page._share_author_grouping_changed(host)
    saved = host.koi_paths["share_organize_options"]["cleanup"]
    assert saved["author_grouping"] == "rules"
    assert saved["author_rules"] == "一萌 | Yimeng\nNumb"
    _set_share_organize_busy(host, True)
    assert not combo.isEnabled()
    assert not host.koi_share_cleanup_author_rules_button.isEnabled()
    _set_share_organize_busy(host, False)
    restored = _Host()
    restored.koi_paths = host.koi_paths
    setup_share_organize_tab(restored, QWidget(restored))
    assert restored.koi_share_cleanup_author_group_combo.currentData() == "rules"
    assert restored.koi_share_cleanup_author_rules == saved["author_rules"]
    combo.setCurrentIndex(combo.findData("none"))
    assert _cleanup_options_from_ui(host).author_grouping == "none"


def test_author_rules_dialog_rejects_ambiguous_aliases() -> None:
    from ui.pages.koi_share_author_rules import AuthorRulesDialog
    dialog = AuthorRulesDialog("Alice | Shared\nBob | shared")
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialog.error_label.text()
    dialog.editor.setPlainText("一萌 | Yimeng\nNumb")
    dialog.accept()
    assert dialog.result() == dialog.DialogCode.Accepted


def test_open_cleanup_manifest_resolves_internal_records(tmp_path, monkeypatch):
    from core.koi_loader import resource_cleanup as cleanup
    monkeypatch.setattr(cleanup, "cleanup_records_root", lambda: tmp_path / "records")
    source = tmp_path / "source"
    source.mkdir()
    (source / "asset.txt").write_text("asset", encoding="utf-8")
    result = cleanup.execute_cleanup(scan_cleanup(CleanupOptions(source_root=str(source))))
    host = _Host()
    host.koi_share_cleanup_last_output = result.output_root
    with patch.object(koi_share_page.QDesktopServices, "openUrl") as open_url:
        koi_share_page.open_share_cleanup_artifact(host, "manifest")
    assert Path(open_url.call_args.args[0].toLocalFile()) == Path(result.manifest_path)


def test_cleanup_paths_accept_manually_pasted_quoted_addresses(tmp_path) -> None:
    host = _Host()
    tab = QWidget(host)
    setup_share_organize_tab(host, tab)
    source = tmp_path / "手动粘贴源目录"
    output_parent = tmp_path / "手动粘贴输出目录"
    source.mkdir()
    output_parent.mkdir()

    assert not host.koi_share_cleanup_scan_button.isEnabled()
    host.koi_share_cleanup_source_line.setText(f'"{source}"')
    host.koi_share_cleanup_output_line.setText(f'"{output_parent}"')

    assert host.koi_share_cleanup_scan_button.isEnabled()
    options = _cleanup_options_from_ui(host)
    assert Path(options.source_root) == source.resolve()
    assert Path(options.output_parent) == output_parent.resolve()

    host.koi_share_cleanup_source_line.editingFinished.emit()
    host.koi_share_cleanup_output_line.editingFinished.emit()
    assert host.koi_share_cleanup_source_line.text() == str(source.resolve())
    assert host.koi_share_cleanup_output_line.text() == str(output_parent.resolve())


def test_blank_cleanup_output_stays_blank_when_building_scan_options(tmp_path) -> None:
    host = _Host()
    tab = QWidget(host)
    setup_share_organize_tab(host, tab)
    source = tmp_path / "下载目录"
    source.mkdir()
    host.koi_share_cleanup_source_line.setText(str(source))
    host.koi_share_cleanup_output_line.clear()

    options = _cleanup_options_from_ui(host)

    assert host.koi_share_cleanup_output_line.text() == ""
    assert Path(options.output_parent) == source.parent.resolve()
    assert Path(options.output_root).parent == source.parent.resolve()


def test_blank_cleanup_output_button_opens_generated_task_folder(tmp_path) -> None:
    host = _Host()
    tab = QWidget(host)
    setup_share_organize_tab(host, tab)
    source = tmp_path / "解压目录"
    source.mkdir()
    host.koi_share_cleanup_source_line.setText(str(source))
    host.koi_share_cleanup_output_line.clear()
    plan = scan_cleanup(CleanupOptions(source_root=str(source)))
    Path(plan.options.output_root).mkdir(parents=True)
    host.koi_share_cleanup_plan = plan

    assert _share_cleanup_output_folder_for_open(host) == plan.options.output_root
    with patch.object(koi_share_page.QDesktopServices, "openUrl") as open_url:
        host.koi_share_cleanup_open_output_button.click()

    open_url.assert_called_once()
    assert Path(open_url.call_args.args[0].toLocalFile()) == Path(plan.options.output_root)
