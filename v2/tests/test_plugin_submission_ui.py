from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QComboBox, QTabWidget, QVBoxLayout, QWidget

from app.i18n import configure_i18n, tr
from core.koi_loader.plugin_cloud_catalog import (
    CloudArtifact,
    CloudPluginPackage,
    CloudPluginRelease,
)
from core.koi_loader.plugin_submission import (
    PluginSubmissionDraft,
    PluginSubmissionScan,
    PluginUploadBatch,
)
from ui.plugin_manager import cloud_page, submission_page
from ui.plugin_manager.page import setup_plugin_manager_page


ROOT = Path(__file__).resolve().parents[1]


class _Window(QWidget):
    def __init__(self):
        super().__init__()
        self.plugin_tabs = QTabWidget(self)
        self.plugin_game_combo = QComboBox(self)
        self.plugin_game_combo.addItem("KK", "kk")
        self.plugin_game_combo.addItem("KKS", "kks")
        self.koi_paths = {}
        self.plugin_scans = {}


class _ManagerWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.tab_plugin_manager = QWidget(self)
        self.koi_paths = {}

    def create_card(self, _title, _object_name):
        card = QWidget(self.tab_plugin_manager)
        return card, QVBoxLayout(card)


def _app():
    configure_i18n("zh-CN", ROOT)
    return QApplication.instance() or QApplication([])


def test_submission_tab_defaults_closed_and_game_change_discards_draft(tmp_path: Path) -> None:
    app = _app()
    window = _Window()
    page = submission_page.build_plugin_submission_tab(window)
    window.plugin_tabs.addTab(page, "投稿")
    assert window.plugin_submission_submit.isEnabled() is False
    assert window.plugin_submission_agreement.isEnabled() is False
    assert window.plugin_submission_choose_directory.isEnabled() is True

    staging = tmp_path / "staging"
    staging.mkdir()
    archive = staging / "submission.zip"
    archive.write_bytes(b"zip")
    draft = PluginSubmissionDraft(
        "kk", "dll", "Sample.dll", str(staging), str(archive), 3, "a" * 64,
        "request-id", PluginSubmissionScan(guids=("com.example.sample",)),
    )
    window.plugin_submission_draft = PluginUploadBatch("kk", str(tmp_path), (draft,))
    window.plugin_submission_enabled = True
    window.plugin_submission_agreement.setEnabled(True)
    window.plugin_submission_agreement.setChecked(True)
    submission_page._update_submission_controls(window)
    assert window.plugin_submission_submit.isEnabled() is True

    window.plugin_game_combo.setCurrentIndex(1)
    submission_page.invalidate_plugin_submission_draft(window)
    assert window.plugin_submission_draft is None
    assert not staging.exists()
    assert window.plugin_submission_submit.isEnabled() is False
    window.close()
    app.processEvents()


def test_submission_directory_switches_to_configured_kks_game(tmp_path: Path, monkeypatch) -> None:
    app = _app()
    window = _Window()
    submission_page.build_plugin_submission_tab(window)
    kk_root = tmp_path / "Koikatu"
    kks_root = tmp_path / "KoikatsuSunshine"
    (kk_root / "BepInEx" / "plugins").mkdir(parents=True)
    kks_plugins = kks_root / "BepInEx" / "plugins"
    kks_plugins.mkdir(parents=True)
    window.koi_paths = {"kk_root": str(kk_root), "kks_root": str(kks_root)}
    captured = {}
    monkeypatch.setattr(
        submission_page,
        "_start_submission_task",
        lambda _window, action, payload, **_kwargs: captured.update(action=action, payload=payload),
    )

    submission_page._prepare_submission_source(window, str(kks_plugins))

    assert window.plugin_game_combo.currentData() == "kks"
    assert captured["action"] == "prepare"
    assert captured["payload"]["game"] == "kks"
    window.close()
    app.processEvents()


def test_plugin_manager_tab_order_includes_independent_submission_tab() -> None:
    app = _app()
    window = _ManagerWindow()
    setup_plugin_manager_page(window)
    assert [window.plugin_tabs.tabText(index) for index in range(window.plugin_tabs.count())] == [
        tr("plugin.tab.local"), tr("plugin.cloud.tab"), tr("plugin.submission.tab"), tr("plugin.tab.requirements"),
    ]
    assert window.plugin_submission_submit.isEnabled() is False
    window.close()
    app.processEvents()


def test_cloud_detail_shows_description_changelog_and_only_safe_links() -> None:
    app = _app()
    window = _Window()
    page = cloud_page.build_cloud_plugin_tab(window)
    window.plugin_tabs.addTab(page, "云端")
    release = CloudPluginRelease(
        package_id="sample.plugin",
        release_id="sample-1",
        version="1.0.0",
        channel="stable",
        status="active",
        games=("kk",),
        published_at="2026-08-28T00:00:00Z",
        changelog="Fixed an important bug.",
        minimum_client_version="",
        guids=("com.example.sample",),
        dependencies=(),
        conflicts=(),
        owned_paths=("BepInEx/plugins/Sample.dll",),
        artifact=CloudArtifact("kk/sample/1/file.zip", 100, "a" * 64),
    )
    package = CloudPluginPackage(
        package_id="sample.plugin",
        primary_guid="com.example.sample",
        name="Sample",
        author="Author",
        description="A useful plugin.",
        website="https://example.invalid/home",
        source_url="javascript:alert(1)",
        license="MIT",
        releases=[release],
    )
    window.plugin_cloud_model.set_rows([cloud_page.CloudPluginRow(package, release)])
    window.plugin_cloud_table.selectRow(0)
    cloud_page._show_cloud_detail(window)
    detail = window.plugin_cloud_detail.toPlainText()
    assert "A useful plugin." in detail
    assert "Fixed an important bug." in detail
    assert window.plugin_cloud_homepage_button.isEnabled() is True
    assert window.plugin_cloud_source_button.isEnabled() is False
    assert cloud_page._safe_cloud_url("https://user:pass@example.invalid/") == ""
    assert cloud_page._safe_cloud_url("file:///C:/secret") == ""
    window.close()
    app.processEvents()
