from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.koi_loader.plugin_manager import (
    PluginDeclaration,
    PluginDependency,
    PluginFileRecord,
    PluginManagerError,
    PluginScanResult,
    _enabled_path,
    _finalize_dependency_graph,
    _apply_plugin_load_log,
    _normalize_archive_payload,
    _validate_archive_name,
    archive_plugins,
    discover_plugin_files,
    prepare_plugin_install,
    restore_plugin_operation_batch,
    scan_plugins,
    set_plugins_enabled,
)
from core.koi_loader.sideloader_cache import GameProcessCheck


STOPPED = GameProcessCheck(checked=True)


def _game(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    root = tmp_path / "Koikatu"
    bepinex = root / "BepInEx"
    (bepinex / "plugins").mkdir(parents=True)
    (bepinex / "patchers").mkdir()
    (bepinex / "config").mkdir()
    return root, bepinex, {"kk_root": str(root), "kk_bepinex": str(bepinex)}


def _record(path: Path, bepinex: Path, *, guid: str = "example.plugin") -> PluginFileRecord:
    stat = path.stat()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return PluginFileRecord(
        path=str(path.resolve()),
        relative_path=path.relative_to(bepinex).as_posix(),
        file_name=path.name,
        enabled=path.name.lower().endswith(".dll"),
        declarations=[PluginDeclaration(guid=guid, name=guid, version="1.0")],
        file_size=stat.st_size,
        modified_ns=stat.st_mtime_ns,
        sha256=digest,
    )


def test_discovery_and_disabled_suffixes(tmp_path: Path) -> None:
    _root, bepinex, _config = _game(tmp_path)
    root_dll = bepinex / "doorstop.dll"
    nested = bepinex / "plugins" / "Pack" / "Plugin.dl_"
    disabled = bepinex / "patchers" / "Patcher.dll.disabled"
    native_noise = bepinex / "plugins" / "readme.txt"
    nested.parent.mkdir()
    for path in (root_dll, nested, disabled, native_noise):
        path.write_bytes(b"x")
    found = {path.name for path in discover_plugin_files(bepinex)}
    assert found == {"doorstop.dll", "Plugin.dl_", "Patcher.dll.disabled"}
    assert _enabled_path(nested, True).name == "Plugin.dll"
    assert _enabled_path(root_dll, False).name == "doorstop.dl_"
    assert _enabled_path(disabled, True).name == "Patcher.dll"


def test_startup_plugin_scan_uses_only_configured_readable_games(tmp_path: Path, monkeypatch) -> None:
    from ui.plugin_manager import page as plugin_page

    kk_root = tmp_path / "Koikatu"
    kk_bepinex = kk_root / "BepInEx"
    kk_bepinex.mkdir(parents=True)
    invalid_kks_root = tmp_path / "KoikatsuSunshine"
    config = {
        "kk_root": str(kk_root),
        "kk_bepinex": str(kk_bepinex),
        "kks_root": str(invalid_kks_root),
    }
    assert plugin_page.configured_startup_plugin_games(config) == ["kk"]
    assert plugin_page.configured_startup_plugin_games({}) == []

    calls = []
    window = type("StartupPluginWindow", (), {})()
    window.koi_paths = config
    window.plugin_startup_scan_started = False
    window.plugin_startup_scan_queue = []
    window.plugin_scan_thread = None
    monkeypatch.setattr(
        plugin_page,
        "_start_plugin_scan",
        lambda _window, **kwargs: calls.append(kwargs),
    )
    plugin_page.start_configured_plugin_scans_on_startup(window)
    assert calls == [{"game": "kk", "show_progress": False, "startup": True}]

    skipped = type("SkippedPluginWindow", (), {})()
    skipped.koi_paths = {}
    skipped.plugin_startup_scan_started = False
    skipped.plugin_startup_scan_queue = []
    skipped.plugin_scan_thread = None
    plugin_page.start_configured_plugin_scans_on_startup(skipped)
    assert len(calls) == 1


def test_enable_archive_restore_and_fingerprint_guard(tmp_path: Path, monkeypatch) -> None:
    _root, bepinex, config = _game(tmp_path)
    plugin = bepinex / "plugins" / "Demo.dll"
    plugin.write_bytes(b"v1")
    record = _record(plugin, bepinex)
    monkeypatch.setattr("core.koi_loader.plugin_manager.clear_sideloader_zipmod_cache", lambda *a, **k: None)
    set_plugins_enabled([record, record], False, game="kk", config=config, process_check=STOPPED)
    disabled = plugin.with_suffix(".dl_")
    assert disabled.is_file()

    disabled_record = _record(disabled, bepinex)
    batch = archive_plugins([disabled_record], game="kk", config=config, process_check=STOPPED)
    assert not disabled.exists()
    restored = restore_plugin_operation_batch(batch.manifest_path, process_check=STOPPED)
    assert restored.status == "restored"
    assert disabled.read_bytes() == b"v1"

    changed = _record(disabled, bepinex)
    disabled.write_bytes(b"changed")
    with pytest.raises(PluginManagerError) as exc:
        set_plugins_enabled([changed], True, game="kk", config=config, process_check=STOPPED)
    assert exc.value.code == "file_changed"


def test_process_guard_blocks_writes(tmp_path: Path) -> None:
    _root, bepinex, config = _game(tmp_path)
    plugin = bepinex / "plugins" / "Demo.dll"
    plugin.write_bytes(b"v1")
    record = _record(plugin, bepinex)
    with pytest.raises(PluginManagerError) as exc:
        set_plugins_enabled(
            [record], False, game="kk", config=config,
            process_check=GameProcessCheck(running_processes=("Koikatu.exe",)),
        )
    assert exc.value.code == "game_running"


def test_archive_path_validation_and_wrapper_normalization(tmp_path: Path) -> None:
    for unsafe in ("../evil.dll", "/abs.dll", "C:/evil.dll", "safe/stream:ads", "CON.dll", "safe/NUL.txt", "safe/trailing. "):
        with pytest.raises(PluginManagerError):
            _validate_archive_name(unsafe)
    raw = tmp_path / "raw"
    payload = tmp_path / "payload"
    source = raw / "Wrapper" / "Another" / "BepInEx" / "plugins" / "Demo.dll"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"dll")
    payload.mkdir()
    _normalize_archive_payload(raw, payload)
    assert (payload / "BepInEx" / "plugins" / "Demo.dll").read_bytes() == b"dll"


def test_install_preview_whitelist_and_same_hash(tmp_path: Path, monkeypatch) -> None:
    _root, bepinex, config = _game(tmp_path)
    archive = tmp_path / "plugin.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("Wrapper/BepInEx/plugins/Demo.dll", b"plugin")
        output.writestr("Wrapper/BepInEx/config/demo.cfg", b"cfg")
        output.writestr("Wrapper/BepInEx/core/forbidden.dll", b"no")
    monkeypatch.setattr("core.koi_loader.plugin_manager._enrich_install_conflicts", lambda *a, **k: None)
    plan = prepare_plugin_install(archive, game="kk", config=config, current_scan=PluginScanResult("kk", str(bepinex)))
    by_rel = {item.relative_path: item for item in plan.items}
    assert by_rel["BepInEx/plugins/Demo.dll"].supported
    assert by_rel["BepInEx/config/demo.cfg"].supported
    assert not by_rel["BepInEx/core/forbidden.dll"].supported


def test_dependency_graph_tracks_hard_soft_duplicate_and_process_mismatch() -> None:
    provider = PluginFileRecord(
        path="C:/BepInEx/plugins/A.dll", file_name="A.dll", kind="plugin",
        declarations=[PluginDeclaration(guid="a", name="Provider")],
    )
    consumer = PluginFileRecord(
        path="C:/BepInEx/plugins/B.dll", file_name="B.dll", kind="plugin",
        declarations=[PluginDeclaration(
            guid="b", name="Consumer", processes=["DifferentGame.exe"],
            dependencies=[],
        )],
    )
    consumer.declarations[0].dependencies = [PluginDependency("a", "soft"), PluginDependency("missing", "hard")]
    duplicate = PluginFileRecord(
        path="C:/BepInEx/plugins/A2.dll", file_name="A2.dll", kind="plugin",
        declarations=[PluginDeclaration(guid="a", name="Duplicate")],
    )
    result = PluginScanResult("kk", "C:/BepInEx", [provider, consumer, duplicate])
    _finalize_dependency_graph(result)
    assert "Consumer" in provider.reverse_soft_dependencies
    assert consumer.missing_hard_dependencies == ["missing"]
    assert provider.duplicate_guids == ["a"]
    assert consumer.process_mismatch


def test_compatibility_checks_dependency_versions_and_disabled_dependencies() -> None:
    provider = PluginFileRecord(
        path="C:/BepInEx/plugins/API.dll", file_name="API.dll", kind="plugin", enabled=True,
        declarations=[PluginDeclaration(guid="api", name="API", version="1.2.0")],
    )
    consumer = PluginFileRecord(
        path="C:/BepInEx/plugins/Consumer.dll", file_name="Consumer.dll", kind="plugin",
        declarations=[PluginDeclaration(
            guid="consumer", name="Consumer", version="1.0",
            dependencies=[PluginDependency("api", "hard", "2.0.0")],
        )],
    )
    result = PluginScanResult("kk", "C:/BepInEx", [provider, consumer])
    _finalize_dependency_graph(result)
    assert consumer.compatibility_status == "incompatible"
    assert any(issue.startswith("version_too_low:api:1.2.0:2.0.0:hard") for issue in consumer.compatibility_issues)

    provider.enabled = False
    provider.declarations[0].version = "3.0.0"
    _finalize_dependency_graph(result)
    assert any(issue.startswith("dependency_disabled:api:hard") for issue in consumer.compatibility_issues)


def test_missing_soft_dependency_is_compatibility_risk() -> None:
    record = PluginFileRecord(
        path="C:/BepInEx/plugins/Consumer.dll", file_name="Consumer.dll", kind="plugin",
        declarations=[PluginDeclaration(
            guid="consumer", name="Consumer", version="1.0",
            dependencies=[PluginDependency("optional.api", "soft", "1.0")],
        )],
    )
    result = PluginScanResult("kk", "C:/BepInEx", [record])
    _finalize_dependency_graph(result)
    assert record.compatibility_status == "risk"
    assert "missing_soft:optional.api" in record.compatibility_issues


def test_plugin_load_log_analysis_reports_loaded_failed_disabled_and_outdated(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    plugins = bepinex / "plugins"
    plugins.mkdir(parents=True)
    log = bepinex / "LogOutput.log"
    log.write_text(
        "[Error  :   BepInEx] Could not load Unrelated.NativeHelper.dll: Format of the executable is invalid\n"
        "[Info   :   BepInEx] Loading [Good Plugin 1.2.0]\n"
        "[Error  : Unity Log] Could not load Bad Plugin: MissingMethodException\n"
        "[Warning:   BepInEx] Skipping [Studio Plugin 1.0.0] because of process filters (CharaStudio)\n",
        encoding="utf-8",
    )
    old_time = log.stat().st_mtime - 60
    records = []
    for file_name, guid, name, enabled in (
        ("Good.dll", "good.guid", "Good Plugin", True),
        ("Bad.dll", "bad.guid", "Bad Plugin", True),
        ("Off.dl_", "off.guid", "Off Plugin", False),
        ("New.dll", "new.guid", "New Plugin", True),
        ("Studio.dll", "studio.guid", "Studio Plugin", True),
    ):
        path = plugins / file_name
        path.write_bytes(b"dll")
        if file_name == "New.dll":
            new_time = log.stat().st_mtime + 10
            os.utime(path, (new_time, new_time))
        else:
            os.utime(path, (old_time, old_time))
        records.append(PluginFileRecord(
            path=str(path), file_name=file_name, enabled=enabled, kind="plugin",
            declarations=[PluginDeclaration(guid=guid, name=name, version="1.2.0")],
        ))
    result = PluginScanResult("kk", str(bepinex), records)
    _apply_plugin_load_log(result)
    _finalize_dependency_graph(result)
    assert records[0].load_status == "loaded"
    assert records[1].load_status == "failed"
    assert records[1].compatibility_status == "incompatible"
    assert records[2].load_status == "disabled"
    assert records[3].load_status == "outdated"
    assert records[4].load_status == "process_filtered"
    assert records[4].compatibility_status == "compatible"


def test_navigation_keeps_plugin_page_at_index_13() -> None:
    source = (Path(__file__).resolve().parents[1] / "app/main_window.py").read_text(encoding="utf-8")
    assert "PLUGIN_MANAGER_PAGE_INDEX = 13" in source
    assert source.index("sidebar_layout.addWidget(self.btn_nav_mod_upgrade)") < source.index("sidebar_layout.addWidget(self.btn_nav_plugin_manager)") < source.index("sidebar_layout.addWidget(self.btn_nav_koi_scene)")


def test_plugin_manager_combos_use_shared_value_combo_style() -> None:
    source = (Path(__file__).resolve().parents[1] / "ui/plugin_manager/page.py").read_text(encoding="utf-8")
    assert source.count('setObjectName("ValueComboBox")') >= 2


def test_metadata_host_jsonl_end_to_end(tmp_path: Path) -> None:
    _root, bepinex, config = _game(tmp_path)
    built = Path("tools/plugin_metadata_host/bin/Debug/net8.0/win-x64/OnionProtocol.PluginMetadataHost.dll")
    if not built.is_file():
        pytest.skip("metadata host debug assembly has not been built")
    target = bepinex / "plugins" / "MetadataHost.dll"
    target.write_bytes(built.read_bytes())
    result = scan_plugins("kk", config)
    assert len(result.records) == 1
    assert result.records[0].managed
    assert result.records[0].kind == "managed_unknown"
    assert result.records[0].sha256


def test_metadata_host_reads_dependency_minimum_version(tmp_path: Path) -> None:
    dotnet = shutil.which("dotnet")
    host_project = Path("tools/plugin_metadata_host/OnionProtocol.PluginMetadataHost.csproj").resolve()
    if not dotnet or not host_project.is_file():
        pytest.skip(".NET SDK or metadata host project is unavailable")
    project = tmp_path / "fixture"
    project.mkdir()
    (project / "Fixture.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework>'
        '<ImplicitUsings>enable</ImplicitUsings></PropertyGroup></Project>',
        encoding="utf-8",
    )
    (project / "Plugin.cs").write_text(
        """
namespace BepInEx {
    [System.AttributeUsage(System.AttributeTargets.Class)]
    public sealed class BepInPlugin : System.Attribute {
        public BepInPlugin(string guid, string name, string version) { }
    }
    public enum DependencyFlags { HardDependency = 1, SoftDependency = 2 }
    [System.AttributeUsage(System.AttributeTargets.Class, AllowMultiple = true)]
    public sealed class BepInDependency : System.Attribute {
        public BepInDependency(string guid, string minimumVersion, DependencyFlags flags) { }
    }
}
[BepInEx.BepInPlugin("fixture.consumer", "Fixture Consumer", "1.0.0")]
[BepInEx.BepInDependency("fixture.api", "2", BepInEx.DependencyFlags.SoftDependency)]
public sealed class FixturePlugin { }
""".strip(),
        encoding="utf-8",
    )
    subprocess.run(
        [dotnet, "build", str(project / "Fixture.csproj"), "-c", "Release", "--nologo"],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    fixture = project / "bin" / "Release" / "net8.0" / "Fixture.dll"
    request = tmp_path / "request.json"
    request.write_text(json.dumps({
        "version": 1,
        "bepinexPath": str(project),
        "files": [str(fixture)],
    }), encoding="utf-8")
    result = subprocess.run(
        [dotnet, "run", "--project", str(host_project), "--", str(request)],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    file_event = next(json.loads(line) for line in result.stdout.splitlines() if '"event":"file"' in line)
    dependency = file_event["declarations"][0]["dependencies"][0]
    assert dependency == {"guid": "fixture.api", "kind": "soft", "minimumVersion": "2"}


def test_all_locales_load_with_plugin_catalog() -> None:
    from app.i18n import available_locales, configure_i18n, tr_for_locale

    configure_i18n("zh-CN")
    for locale in available_locales():
        value = tr_for_locale(locale.locale, "nav.plugin_manager")
        assert value and value != "nav.plugin_manager"


def test_plugin_manager_worker_bridges_run_ui_callbacks_on_gui_thread(monkeypatch) -> None:
    from PySide6.QtCore import QEventLoop, QObject, QThread, QTimer, Qt, Signal, Slot
    from PySide6.QtWidgets import QApplication, QProgressDialog, QWidget
    from ui.plugin_manager import page as plugin_page

    app = QApplication.instance() or QApplication([])
    window = QWidget()
    progress = QProgressDialog(window)
    worker_thread = QThread()
    result = PluginScanResult("kk", "C:/BepInEx")
    callback_threads = []
    loop = QEventLoop()

    class Emitter(QObject):
        finished = Signal(object)

        @Slot()
        def run(self) -> None:
            self.finished.emit(result)

    emitter = Emitter()
    emitter.moveToThread(worker_thread)
    bridge = plugin_page._PluginScanUiBridge(window, progress, worker_thread)

    def finish_on_ui_thread(_window, received, _progress) -> None:
        assert received is result
        callback_threads.append(QThread.currentThread())
        worker_thread.quit()
        loop.quit()

    monkeypatch.setattr(plugin_page, "_finish_plugin_scan", finish_on_ui_thread)
    emitter.finished.connect(bridge.scan_finished, Qt.ConnectionType.QueuedConnection)
    worker_thread.started.connect(emitter.run)
    QTimer.singleShot(3000, loop.quit)
    worker_thread.start()
    loop.exec()
    worker_thread.quit()
    assert worker_thread.wait(3000)
    assert callback_threads == [app.thread()]

    requirement_progress = QProgressDialog(window)
    requirement_thread = QThread()
    requirement_callbacks = []
    requirement_loop = QEventLoop()
    rows = [{"guid": "example.plugin", "kind": "explicit", "cards": []}]

    class RequirementEmitter(QObject):
        finished = Signal(object)

        @Slot()
        def run(self) -> None:
            self.finished.emit(rows)

    requirement_emitter = RequirementEmitter()
    requirement_emitter.moveToThread(requirement_thread)
    requirement_bridge = plugin_page._PluginRequirementUiBridge(
        window, requirement_progress, requirement_thread,
    )

    def finish_requirements_on_ui_thread(_window, received, _progress) -> None:
        assert received is rows
        requirement_callbacks.append(QThread.currentThread())
        requirement_thread.quit()
        requirement_loop.quit()

    monkeypatch.setattr(
        plugin_page, "_finish_plugin_requirements", finish_requirements_on_ui_thread,
    )
    requirement_emitter.finished.connect(
        requirement_bridge.requirements_finished,
        Qt.ConnectionType.QueuedConnection,
    )
    requirement_thread.started.connect(requirement_emitter.run)
    QTimer.singleShot(3000, requirement_loop.quit)
    requirement_thread.start()
    requirement_loop.exec()
    requirement_thread.quit()
    assert requirement_thread.wait(3000)
    assert requirement_callbacks == [app.thread()]


def test_plugin_manager_worker_signals_do_not_use_lambda_ui_callbacks() -> None:
    source = (Path(__file__).resolve().parents[1] / "ui/plugin_manager/page.py").read_text(encoding="utf-8")
    assert "worker.progress.connect(lambda" not in source
    assert "worker.finished.connect(lambda" not in source
    assert "worker.failed.connect(lambda" not in source


def test_plugin_manager_default_theme_matches_existing_tabs_and_buttons() -> None:
    from ui.styles import get_stylesheet
    from ui.themes import default_theme

    stylesheet = get_stylesheet(default_theme())
    tab_start = stylesheet.index(
        "QWidget#PluginManagerPage QTabWidget#PluginManagerTabs QTabBar::tab {"
    )
    tab_style = stylesheet[tab_start:tab_start + 650]
    assert "color: #6f7891;" in tab_style
    assert "border-bottom: 2px solid transparent;" in tab_style
    assert "border-radius: 0px;" in tab_style

    selected_start = stylesheet.index(
        "QWidget#PluginManagerPage QTabWidget#PluginManagerTabs QTabBar::tab:selected {"
    )
    selected_style = stylesheet[selected_start:selected_start + 350]
    assert "color: #ec6f9d;" in selected_style
    assert "border-bottom-color: #ec6f9d;" in selected_style

    button_start = stylesheet.index("QWidget#PluginManagerPage QPushButton {")
    button_style = stylesheet[button_start:button_start + 650]
    assert "background-color: #ffe8f0;" in button_style
    assert "border: 1px solid #f7b6c5;" in button_style
    assert "border-radius: 10px;" in button_style

    primary_start = stylesheet.index(
        "QWidget#PluginManagerPage QPushButton#PrimaryActionButton {"
    )
    primary_style = stylesheet[primary_start:primary_start + 750]
    assert "stop:0 #f48cac, stop:1 #78b4f0" in primary_style
    assert "border-radius: 12px;" in primary_style


def test_plugin_manager_table_headers_are_user_resizable() -> None:
    from PySide6.QtGui import QStandardItemModel
    from PySide6.QtWidgets import QHeaderView, QTableView
    from ui.plugin_manager.page import _configure_resizable_plugin_header

    table = QTableView()
    table.setModel(QStandardItemModel(0, 3, table))
    _configure_resizable_plugin_header(table, (120, 240, 180))
    header = table.horizontalHeader()
    assert not header.stretchLastSection()
    assert header.minimumSectionSize() == 56
    for column in range(3):
        assert header.sectionResizeMode(column) == QHeaderView.ResizeMode.Interactive
    assert [table.columnWidth(column) for column in range(3)] == [120, 240, 180]


def test_plugin_requirement_table_uses_proportional_default_widths() -> None:
    from PySide6.QtGui import QStandardItemModel
    from PySide6.QtWidgets import QTableView
    from ui.plugin_manager.page import (
        _apply_proportional_plugin_header,
        _configure_resizable_plugin_header,
    )

    table = QTableView()
    table.resize(1000, 600)
    table.setModel(QStandardItemModel(0, 4, table))
    _configure_resizable_plugin_header(table, (740, 90, 110, 160))
    _apply_proportional_plugin_header(table, (74, 7, 8, 11))
    widths = [table.columnWidth(column) for column in range(4)]
    assert widths[0] < table.viewport().width()
    assert all(width >= 56 for width in widths[1:])
    assert widths[0] > widths[3] > widths[2] > widths[1]


def test_plugin_enabled_switch_delegate_requests_inverse_state() -> None:
    from PySide6.QtCore import QEvent, QRect, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QStyleOptionViewItem, QTableView
    from ui.plugin_manager.delegates import PluginEnabledSwitchDelegate
    from ui.plugin_manager.models import PluginFileTableModel

    table = QTableView()
    model = PluginFileTableModel(table)
    model.set_records([PluginFileRecord(path="C:/BepInEx/plugins/Test.dll", enabled=True)])
    table.setModel(model)
    delegate = PluginEnabledSwitchDelegate(table)
    requested = []
    delegate.toggleRequested.connect(lambda index, enabled: requested.append((index.row(), enabled)))
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, 90, 32)
    event = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        delegate.switch_rect(option).center(),
        delegate.switch_rect(option).center(),
        delegate.switch_rect(option).center(),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    assert delegate.editorEvent(event, model, option, model.index(0, 0))
    assert requested == [(0, False)]


def test_managed_assembly_rows_distinguish_plugin_libraries_from_other_dlls() -> None:
    from PySide6.QtCore import Qt
    from ui.plugin_manager.models import PluginFileTableModel

    model = PluginFileTableModel()
    library = PluginFileRecord(
        path="C:/BepInEx/plugins/Newtonsoft.Json.dll",
        kind="managed_unknown",
        assembly_name="Newtonsoft.Json",
        reverse_dependencies=["XUnity.AutoTranslator.Plugin.Core"],
    )
    other = PluginFileRecord(
        path="C:/BepInEx/plugins/StandaloneLibrary.dll",
        kind="managed_unknown",
        assembly_name="StandaloneLibrary",
    )
    model.set_records([library, other])

    assert model.data(model.index(0, 1), Qt.ItemDataRole.DisplayRole) == "插件依赖库"
    assert "XUnity.AutoTranslator.Plugin.Core" in model.data(
        model.index(0, 8), Qt.ItemDataRole.DisplayRole
    )
    assert model.data(model.index(1, 1), Qt.ItemDataRole.DisplayRole) == "其他托管程序集"


def test_plugin_enabled_column_is_rendered_by_switch_delegate() -> None:
    source = (Path(__file__).resolve().parents[1] / "ui/plugin_manager/page.py").read_text(encoding="utf-8")
    assert "table.setItemDelegateForColumn(0, self.plugin_enabled_delegate)" in source
    assert "_toggle_plugin_from_switch" in source


def test_plugin_switch_animation_key_survives_enabled_suffix_rename() -> None:
    from ui.plugin_manager.delegates import PluginEnabledSwitchDelegate

    enabled = PluginFileRecord(
        path="C:/BepInEx/plugins/Test.dll",
        relative_path="plugins/Test.dll",
        enabled=True,
    )
    disabled = PluginFileRecord(
        path="C:/BepInEx/plugins/Test.dl_",
        relative_path="plugins/Test.dl_",
        enabled=False,
    )
    assert PluginEnabledSwitchDelegate.record_key(enabled) == PluginEnabledSwitchDelegate.record_key(disabled)


def test_plugin_switch_uses_time_based_precise_animation() -> None:
    source = (Path(__file__).resolve().parents[1] / "ui/plugin_manager/delegates.py").read_text(encoding="utf-8")
    assert "QElapsedTimer" in source
    assert "Qt.TimerType.PreciseTimer" in source
    assert "1.0 - (1.0 - progress) ** 3" in source
    assert "duration_ms: int = 220" in source


def test_plugin_switch_operations_run_in_background_without_global_dimming() -> None:
    page_source = (Path(__file__).resolve().parents[1] / "ui/plugin_manager/page.py").read_text(encoding="utf-8")
    delegate_source = (Path(__file__).resolve().parents[1] / "ui/plugin_manager/delegates.py").read_text(encoding="utf-8")
    toggle_body = page_source.split("def _toggle_plugin_from_switch", 1)[1].split(
        "def _start_next_plugin_toggle", 1,
    )[0]
    assert "set_plugins_enabled(" not in toggle_body
    assert "PluginToggleWorker" in page_source
    assert "set_busy" not in page_source
    assert "setAlpha(105)" not in delegate_source
    assert "self._pending" in delegate_source


def test_plugin_toggle_worker_reports_result(monkeypatch) -> None:
    from ui.plugin_manager.worker import PluginToggleWorker

    record = PluginFileRecord(path="C:/BepInEx/plugins/Test.dll", enabled=True)
    scan = PluginScanResult("kk", "C:/BepInEx")
    monkeypatch.setattr("ui.plugin_manager.worker.set_plugins_enabled", lambda *args, **kwargs: "batch")
    monkeypatch.setattr("ui.plugin_manager.worker.scan_plugins", lambda *args, **kwargs: scan)
    worker = PluginToggleWorker(record, False, "kk", {})
    finished = []
    worker.finished.connect(lambda *payload: finished.append(payload))
    worker.run()
    assert len(finished) == 1
    assert finished[0][0:4] == (record, False, "batch", scan)


def test_plugin_toggle_worker_does_not_block_gui_event_loop(monkeypatch) -> None:
    import time

    from PySide6.QtCore import QEventLoop, QThread, QTimer
    from ui.plugin_manager.worker import PluginToggleWorker

    record = PluginFileRecord(path="C:/BepInEx/plugins/Test.dll", enabled=True)

    def slow_toggle(*args, **kwargs):
        time.sleep(0.15)
        return "batch"

    monkeypatch.setattr("ui.plugin_manager.worker.set_plugins_enabled", slow_toggle)
    monkeypatch.setattr(
        "ui.plugin_manager.worker.scan_plugins",
        lambda *args, **kwargs: PluginScanResult("kk", "C:/BepInEx"),
    )
    thread = QThread()
    worker = PluginToggleWorker(record, False, "kk", {})
    worker.moveToThread(thread)
    ticks = []
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(15)
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    worker.finished.connect(thread.quit)
    thread.finished.connect(loop.quit)
    thread.started.connect(worker.run)
    timer.start()
    thread.start()
    QTimer.singleShot(3000, loop.quit)
    loop.exec()
    timer.stop()
    thread.quit()
    assert thread.wait(3000)
    assert len(ticks) >= 4


def test_plugin_history_uses_visible_plain_list_style() -> None:
    source = (Path(__file__).resolve().parents[1] / "ui/plugin_manager/page.py").read_text(encoding="utf-8")
    history_body = source.split("def _show_plugin_history", 1)[1].split(
        "def add_cards_to_plugin_check_queue", 1,
    )[0]
    assert 'listing.setObjectName("FastPlainQueue")' in history_body
