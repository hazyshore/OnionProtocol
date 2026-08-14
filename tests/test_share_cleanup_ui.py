from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget

from core.koi_loader.resource_cleanup import CleanupEntry
from ui.cards import create_card
from ui.pages.koi_share_page import (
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
    assert not hasattr(host, "koi_share_cleanup_move_sources_check")
    assert not hasattr(host, "koi_share_cleanup_result_button")
    for attr_name in (
        "koi_share_cleanup_recursive_check",
        "koi_share_cleanup_normalize_mods_check",
        "koi_share_cleanup_split_scene_check",
        "koi_share_cleanup_skip_archives_check",
        "koi_share_cleanup_split_generations_check",
        "koi_share_cleanup_remove_invalid_check",
        "koi_share_cleanup_flatten_check",
        "koi_share_cleanup_clean_garbage_check",
        "koi_share_cleanup_strict_check",
    ):
        assert getattr(host, attr_name).toolTip()
    assert host.koi_share_cleanup_recursive_check.isChecked()
    assert not host.koi_share_cleanup_normalize_mods_check.isChecked()
    assert host.koi_share_cleanup_split_scene_check.isChecked()
    assert host.koi_share_cleanup_skip_archives_check.isChecked()
    assert host.koi_share_cleanup_split_generations_check.isChecked()
    assert host.koi_share_cleanup_remove_invalid_check.isChecked()
    assert not host.koi_share_cleanup_flatten_check.isChecked()
    assert not host.koi_share_cleanup_clean_garbage_check.isChecked()
    assert host.koi_share_cleanup_strict_check.isChecked()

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
    _set_share_organize_busy(host, False)
    assert host.koi_share_cleanup_restore_button.isEnabled()


def test_scene_timeline_split_option_is_restored_from_config() -> None:
    host = _Host()
    host.koi_paths = {
        "share_organize_options": {
            "mode": "cleanup",
            "cleanup": {
                "split_scene_timeline": False,
                "skip_unrelated_archives": False,
            },
        }
    }
    tab = QWidget(host)

    setup_share_organize_tab(host, tab)

    assert not host.koi_share_cleanup_split_scene_check.isChecked()
    assert not host.koi_share_cleanup_skip_archives_check.isChecked()
