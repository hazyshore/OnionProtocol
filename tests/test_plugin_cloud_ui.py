from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QComboBox, QTabWidget, QWidget

from app.i18n import configure_i18n, tr
from core.koi_loader.plugin_cloud_catalog import (
    CloudArtifact,
    CloudPluginPackage,
    CloudPluginRelease,
    PluginCatalog,
)
from core.koi_loader.plugin_environment_profile import (
    PluginEnvironmentComponentHealth,
    PluginEnvironmentHealth,
)
from core.koi_loader.plugin_manager import PluginDeclaration, PluginFileRecord, PluginScanResult
from ui.plugin_manager import cloud_page


ROOT = Path(__file__).resolve().parents[1]


class _Window(QWidget):
    def __init__(self):
        super().__init__()
        self.plugin_tabs = QTabWidget(self)
        self.plugin_game_combo = QComboBox(self)
        self.plugin_game_combo.addItem("KK", "kk")
        self.koi_paths = {}
        self.plugin_scans = {}


def _app():
    configure_i18n("zh-CN", ROOT)
    return QApplication.instance() or QApplication([])


def _release(version: str, *, channel: str = "stable", status: str = "active") -> CloudPluginRelease:
    release_id = f"sample-{version}-{channel}-{status}"
    return CloudPluginRelease(
        package_id="sample.plugin",
        release_id=release_id,
        version=version,
        channel=channel,
        status=status,
        games=("kk",),
        published_at=f"2026-08-{version.split('.')[0].zfill(2)}T00:00:00Z",
        changelog=f"Changes in {version}",
        minimum_client_version="",
        guids=("com.example.sample",),
        dependencies=(),
        conflicts=(),
        owned_paths=("BepInEx/plugins/Sample.dll",),
        artifact=CloudArtifact(f"kk/sample/{release_id}.zip", 100, "a" * 64),
    )


def _package() -> CloudPluginPackage:
    return CloudPluginPackage(
        package_id="sample.plugin",
        primary_guid="com.example.sample",
        name="Sample",
        releases=[
            _release("2.0.0"),
            _release("1.0.0"),
            _release("3.0.0", channel="beta"),
            _release("0.9.0", status="withdrawn"),
            _release("0.8.0", status="hidden"),
        ],
    )


def test_cloud_table_has_one_row_and_version_picker_contains_stable_history() -> None:
    app = _app()
    window = _Window()
    cloud_page.build_cloud_plugin_tab(window)
    assert window.plugin_cloud_table.isColumnHidden(1)  # 作者
    assert window.plugin_cloud_table.isColumnHidden(5)  # 操作
    assert window.plugin_cloud_table.columnWidth(0) == cloud_page.CLOUD_PLUGIN_NAME_DEFAULT_WIDTH
    assert not window.plugin_cloud_table.isColumnHidden(0)
    assert not window.plugin_cloud_table.isColumnHidden(2)
    package = _package()
    window.plugin_cloud_catalog = PluginCatalog(
        "catalog-1", "2026-08-29T00:00:00Z", "b" * 64, [package], service_enabled=True,
    )

    cloud_page.refresh_plugin_cloud_rows(window)
    assert window.plugin_cloud_model.rowCount() == 1
    assert window.plugin_cloud_model.row_at(0).release.version == "2.0.0"

    window.plugin_cloud_table.selectRow(0)
    cloud_page._show_cloud_detail(window)
    versions = [
        window.plugin_cloud_version_combo.itemData(index).version
        for index in range(window.plugin_cloud_version_combo.count())
    ]
    assert versions == ["2.0.0", "1.0.0"]
    assert "最新稳定版" in window.plugin_cloud_version_combo.itemText(0)
    assert all(window.plugin_cloud_version_combo.model().item(index).isEnabled() for index in range(2))

    window.plugin_cloud_include_beta.setChecked(True)
    app.processEvents()
    assert window.plugin_cloud_model.rowCount() == 1
    window.plugin_cloud_table.selectRow(0)
    cloud_page._show_cloud_detail(window)
    assert "3.0.0" in [
        window.plugin_cloud_version_combo.itemData(index).version
        for index in range(window.plugin_cloud_version_combo.count())
    ]
    window.close()


def test_selecting_historical_release_explicitly_becomes_downgrade() -> None:
    app = _app()
    window = _Window()
    cloud_page.build_cloud_plugin_tab(window)
    package = _package()
    window.plugin_cloud_catalog = PluginCatalog(
        "catalog-1", "2026-08-29T00:00:00Z", "b" * 64, [package], service_enabled=True,
    )
    current = package.releases[0]
    row = cloud_page.CloudPluginRow(package, current, "2.0.0", current.release_id)
    window.plugin_cloud_model.set_rows([row])
    window.plugin_cloud_table.selectRow(0)
    cloud_page._show_cloud_detail(window)

    target_index = next(
        index for index in range(window.plugin_cloud_version_combo.count())
        if window.plugin_cloud_version_combo.itemData(index).version == "1.0.0"
    )
    window.plugin_cloud_version_combo.setCurrentIndex(target_index)
    assert row.action == "downgrade"
    assert window.plugin_cloud_install_button.text() == tr("plugin.cloud.action.downgrade")
    assert "本地版本: 2.0.0" in window.plugin_cloud_version_summary.text()
    assert "目标版本: 1.0.0" in window.plugin_cloud_version_summary.text()
    assert "操作: 降级" in window.plugin_cloud_version_summary.text()
    window.close()


def test_installed_hidden_or_beta_release_remains_identifiable_but_not_installable() -> None:
    package = _package()
    hidden = package.releases[-1]
    choices = cloud_page._release_choices(
        package,
        "kk",
        include_beta=False,
        installed_release_id=hidden.release_id,
        installed_version=hidden.version,
    )
    assert hidden in choices
    assert package.releases[2] not in choices
    assert hidden.downloadable is False


def test_changelog_never_presents_cloud_audit_note_as_plugin_release_note() -> None:
    configure_i18n("zh-CN", ROOT)
    assert cloud_page._display_changelog("") == "插件作者未提供更新说明。"
    assert cloud_page._display_changelog("重建为经过完整性审核的组件包") == "插件作者未提供更新说明。"
    assert cloud_page._display_changelog("Fixed a crash in maker mode.") == "Fixed a crash in maker mode."


def test_player_facing_cloud_copy_hides_friend_provenance_annotation() -> None:
    assert cloud_page._visible_cloud_text("在工作室中编辑角色（朋友提供版本）。") == "在工作室中编辑角色。"
    assert cloud_page._visible_cloud_text("Studio utility (friend-provided build).") == "Studio utility."
    assert cloud_page._visible_cloud_text("朋友提供") == ""


def test_cloud_detail_does_not_show_friend_provenance_annotation() -> None:
    app = _app()
    window = _Window()
    cloud_page.build_cloud_plugin_tab(window)
    release = _release("1.0.0")
    package = CloudPluginPackage(
        package_id="sample.plugin",
        primary_guid="com.example.sample",
        name="Sample",
        author="朋友提供",
        description="一个工作室工具（朋友提供版本）",
        license="LicenseRef-Unverified",
        releases=[release],
    )
    window.plugin_cloud_model.set_rows([cloud_page.CloudPluginRow(package, release)])
    window.plugin_cloud_table.selectRow(0)
    cloud_page._show_cloud_detail(window)
    detail = window.plugin_cloud_detail.toPlainText()
    assert "朋友提供" not in detail
    assert "一个工作室工具" in detail
    window.close()
    app.processEvents()


def test_cloud_search_finds_plugin_bundled_under_a_different_package_name() -> None:
    app = _app()
    window = _Window()
    cloud_page.build_cloud_plugin_tab(window)
    package = CloudPluginPackage(
        package_id="onion.kk.component.plugins.kk_bepisplugins",
        primary_guid="com.bepis.bepinex.colorcorrector",
        name="KK_BepisPlugins",
        releases=[CloudPluginRelease(
            package_id="onion.kk.component.plugins.kk_bepisplugins",
            release_id="bepis-21.1.3",
            version="21.1.3",
            channel="stable",
            status="active",
            games=("kk",),
            published_at="2026-08-29T00:00:00Z",
            changelog="",
            minimum_client_version="",
            guids=("com.bepis.bepinex.colorcorrector", "com.bepis.bepinex.sideloader"),
            dependencies=(),
            conflicts=(),
            owned_paths=(
                "BepInEx/plugins/KK_BepisPlugins/ColorCorrector.dll",
                "BepInEx/plugins/KK_BepisPlugins/Sideloader.dll",
            ),
            artifact=CloudArtifact("kk/bepis.zip", 100, "a" * 64),
        )],
    )
    window.plugin_cloud_catalog = PluginCatalog(
        "catalog-1", "2026-08-29T00:00:00Z", "b" * 64, [package], service_enabled=True,
    )

    window.plugin_cloud_search.setText("sideloader")
    app.processEvents()
    assert window.plugin_cloud_model.rowCount() == 1
    assert window.plugin_cloud_model.row_at(0).package.name == "KK_BepisPlugins"

    window.plugin_cloud_search.setText("does-not-exist")
    app.processEvents()
    assert window.plugin_cloud_model.rowCount() == 0
    window.close()


def test_environment_duplicate_dialog_lists_guid_files_and_versions(monkeypatch) -> None:
    _app()
    window = _Window()
    window.plugin_game_combo.setCurrentIndex(0)
    window.plugin_scans["kk"] = PluginScanResult(
        "kk",
        r"D:\\KK\\BepInEx",
        records=[
            PluginFileRecord(
                path=r"D:\\KK\\BepInEx\\plugins\\First.dll",
                relative_path="plugins/First.dll",
                declarations=[PluginDeclaration(guid="com.example.duplicate", version="1.0.0")],
            ),
            PluginFileRecord(
                path=r"D:\\KK\\BepInEx\\plugins\\nested\\Second.dll",
                relative_path="plugins\\nested\\Second.dll",
                declarations=[PluginDeclaration(guid="com.example.duplicate", version="2.0.0")],
            ),
        ],
    )
    health = PluginEnvironmentHealth(
        "profile",
        "kk",
        "1",
        components=(PluginEnvironmentComponentHealth(
            "component",
            "package",
            "Example",
            "foundation",
            "duplicate_guid",
            duplicate_guids=("com.example.duplicate",),
        ),),
    )
    captured: list[str] = []
    monkeypatch.setattr(
        cloud_page,
        "_show_scrollable_environment_dialog",
        lambda _window, _title, text: captured.append(text),
    )

    cloud_page._show_environment_health(window, health)
    assert captured
    text = captured[0]
    assert "GUID：com.example.duplicate" in text
    assert "plugins/First.dll v1.0.0" in text
    assert "plugins/nested/Second.dll v2.0.0" in text
    window.close()
