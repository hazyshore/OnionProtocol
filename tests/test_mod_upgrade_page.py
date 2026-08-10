import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QSplitter, QWidget

from core.koi_loader.mod_updater import (
    ModUpdateItem,
    ModUpdateManifest,
    ModUpdatePlan,
    ModUpdateSource,
    ModUpdateTask,
)
from ui.cards import create_card
from ui.mod_upgrade.page import ModUpgradePage


def _app():
    return QApplication.instance() or QApplication([])


class _ModUpgradeHarness(QWidget):
    def __init__(self):
        super().__init__()
        self.tab_mod_upgrade = QWidget(self)
        self.koi_paths = {
            "kk_root": r"D:\ExampleGame",
            "kk_mods": r"D:\ExampleGame\mods",
        }

    def create_card(self, title, object_name):
        return create_card(title, object_name, self.tab_mod_upgrade)


def _sample_plan():
    changed_manifest = ModUpdateManifest(
        "https://example.invalid",
        "changed",
        "Changed Pack",
        "mods/Changed Pack",
        source_label="mirror",
    )
    changed_item = ModUpdateItem(
        "update",
        "changed.zipmod",
        r"D:\ExampleGame\mods\changed.zipmod",
        remote_size=8 * 1024 * 1024,
    )
    unchanged_manifest = ModUpdateManifest(
        "https://example.invalid",
        "current",
        "Current Pack",
        "mods/Current Pack",
        source_label="official",
    )
    return ModUpdatePlan(
        "kk",
        r"D:\ExampleGame",
        sources=[ModUpdateSource("https://example.invalid", status="available")],
        tasks=[
            ModUpdateTask(changed_manifest, [changed_item]),
            ModUpdateTask(unchanged_manifest, []),
        ],
        source_mode="mirror",
    )


def test_mod_upgrade_page_starts_as_guided_empty_workbench():
    _app()
    window = _ModUpgradeHarness()
    controller = ModUpgradePage(window)

    assert isinstance(controller.changed_button, QCheckBox)
    assert controller.changed_button.isChecked()
    assert controller.task_stack.currentIndex() == 0
    assert controller.file_stack.currentIndex() == 0
    assert not controller.apply_button.isEnabled()
    assert controller.summary_scanned.text() == "—"
    splitter = window.tab_mod_upgrade.findChild(QSplitter, "ModUpgradeWorkbenchSplitter")
    assert splitter is not None
    assert splitter.orientation() == Qt.Orientation.Vertical
    assert not controller.task_table.isColumnHidden(2)
    assert not controller.file_table.isColumnHidden(4)
    assert not controller.file_table.isColumnHidden(5)


def test_mod_upgrade_page_summarizes_plan_and_enables_selected_apply():
    app = _app()
    window = _ModUpgradeHarness()
    controller = ModUpgradePage(window)

    controller._on_check_finished(_sample_plan())
    app.processEvents()

    assert controller.summary_scanned.text() == "2"
    assert controller.summary_changed.text() == "1"
    assert controller.summary_files.text() == "1"
    assert controller.summary_download.text() == "8.0 MB"
    assert controller.task_count_badge.text() == "1"
    assert controller.task_stack.currentIndex() == 1

    controller.select_safe()
    assert controller.apply_button.isEnabled()
    assert "8.0 MB" in controller.selection_summary.text()

    controller.changed_button.setChecked(False)
    assert controller.task_count_badge.text() == "2"
