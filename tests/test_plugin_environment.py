from __future__ import annotations

import hashlib
from pathlib import Path

from core.koi_loader.plugin_environment import analyze_plugin_environment
from core.koi_loader.plugin_manager import PluginDeclaration, PluginDependency, PluginFileRecord, PluginScanResult


def _write(root: Path, relative: str, payload: bytes = b"x") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _record(root: Path, relative: str, guid: str = "", version: str = "1.0", assembly: str = "") -> PluginFileRecord:
    path = root / relative
    return PluginFileRecord(
        path=str(path),
        relative_path=relative,
        file_name=path.name,
        assembly_name=assembly or path.stem,
        declarations=[PluginDeclaration(guid=guid, name=path.stem, version=version)] if guid else [],
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        file_size=path.stat().st_size,
    )


def test_single_entry_folder_keeps_runtime_and_resources(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/Tool/Tool.dll")
    _write(bepinex, "plugins/Tool/Tool.Core.dll")
    _write(bepinex, "plugins/Tool/data/icon.png")
    entry = _record(bepinex, "plugins/Tool/Tool.dll", "com.example.tool", assembly="Tool")
    library = _record(bepinex, "plugins/Tool/Tool.Core.dll", assembly="Tool.Core")
    entry.assembly_references = ["Tool.Core, Version=1.0.0.0"]

    report = analyze_plugin_environment(PluginScanResult("kks", str(bepinex), [entry, library]))

    assert len(report.components) == 1
    assert report.components[0].kind == "complete_folder"
    assert {item.path for item in report.components[0].files} == {
        "plugins/Tool/Tool.dll",
        "plugins/Tool/Tool.Core.dll",
        "plugins/Tool/data/icon.png",
    }
    assert not report.unassigned_files


def test_multi_entry_folder_is_suite_instead_of_arbitrary_split(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/Suite/A.dll")
    _write(bepinex, "plugins/Suite/B.dll")
    _write(bepinex, "plugins/Suite/Shared.dll")
    _write(bepinex, "plugins/Suite/images/icon.png")
    a = _record(bepinex, "plugins/Suite/A.dll", "com.example.a", "1.0", "A")
    b = _record(bepinex, "plugins/Suite/B.dll", "com.example.b", "2.0", "B")
    shared = _record(bepinex, "plugins/Suite/Shared.dll", assembly="Shared")

    report = analyze_plugin_environment(PluginScanResult("kks", str(bepinex), [a, b, shared]))

    assert len(report.components) == 1
    component = report.components[0]
    assert component.kind == "suite"
    assert component.guid_versions == {"com.example.a": "1.0", "com.example.b": "2.0"}
    assert len(component.files) == 4


def test_component_records_declared_dependencies_and_excludes_internal_guid(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/Suite/A.dll")
    _write(bepinex, "plugins/Suite/B.dll")
    a = _record(bepinex, "plugins/Suite/A.dll", "com.example.a")
    b = _record(bepinex, "plugins/Suite/B.dll", "com.example.b")
    a.declarations[0].dependencies = [
        PluginDependency("com.example.b", "hard", "2.0"),
        PluginDependency("com.external.api", "soft", "3.0"),
    ]
    a.declarations[0].processes = ["KoikatsuSunshine"]

    component = analyze_plugin_environment(PluginScanResult("kks", str(bepinex), [a, b])).components[0]

    assert [(item.guid, item.kind, item.minimum_version) for item in component.dependencies] == [
        ("com.external.api", "soft", "3.0")
    ]
    assert component.processes == ["koikatsusunshine"]


def test_components_sharing_runtime_file_are_merged_into_suite(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/A.dll")
    _write(bepinex, "plugins/B.dll")
    _write(bepinex, "plugins/Shared.dll")
    a = _record(bepinex, "plugins/A.dll", "com.example.a", assembly="A")
    b = _record(bepinex, "plugins/B.dll", "com.example.b", assembly="B")
    shared = _record(bepinex, "plugins/Shared.dll", assembly="Shared")
    a.assembly_references = ["Shared, Version=1.0.0.0"]
    b.assembly_references = ["Shared, Version=1.0.0.0"]

    report = analyze_plugin_environment(PluginScanResult("kk", str(bepinex), [a, b, shared]))

    assert len(report.components) == 1
    assert report.components[0].kind == "suite"
    assert set(report.components[0].guids) == {"com.example.a", "com.example.b"}
    assert {item.path for item in report.components[0].files} == {
        "plugins/A.dll", "plugins/B.dll", "plugins/Shared.dll",
    }


def test_duplicate_guid_keeps_newer_enabled_entry_and_quarantines_old_copy(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/New.dll", b"new")
    _write(bepinex, "plugins/Old/Old.dll", b"old")
    new = _record(bepinex, "plugins/New.dll", "com.example.same", "2.0")
    old = _record(bepinex, "plugins/Old/Old.dll", "com.example.same", "1.0")

    report = analyze_plugin_environment(PluginScanResult("kks", str(bepinex), [old, new]))

    assert len(report.components) == 1
    assert report.components[0].guid_versions == {"com.example.same": "2.0"}
    assert [item.path for item in report.quarantined_files] == ["plugins/Old/Old.dll"]


def test_root_entry_claims_matching_asset_folder_and_excludes_userprefs(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/Video.dll")
    _write(bepinex, "plugins/Video/bin/tool.exe")
    _write(bepinex, "plugins/Video/UserPrefs/settings.txt")
    record = _record(bepinex, "plugins/Video.dll", "com.example.video")

    report = analyze_plugin_environment(PluginScanResult("kks", str(bepinex), [record]))

    assert report.components[0].kind == "root_with_assets"
    assert {item.path for item in report.components[0].files} == {
        "plugins/Video.dll",
        "plugins/Video/bin/tool.exe",
    }
    assert [item.path for item in report.excluded_mutable_files] == [
        "plugins/Video/UserPrefs/settings.txt"
    ]


def test_admin_attachment_override_claims_dynamically_loaded_resources(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/Wrapper.dll")
    _write(bepinex, "plugins/Runtime/engine.dll")
    _write(bepinex, "plugins/Runtime/scripts/main.py")
    record = _record(bepinex, "plugins/Wrapper.dll", "com.example.wrapper")

    report = analyze_plugin_environment(
        PluginScanResult("kks", str(bepinex), [record]),
        attachment_overrides={"com.example.wrapper": ["plugins/Runtime/**"]},
    )

    assert {item.path for item in report.components[0].files} == {
        "plugins/Wrapper.dll",
        "plugins/Runtime/engine.dll",
        "plugins/Runtime/scripts/main.py",
    }
    assert not report.unassigned_files


def test_legacy_patcher_is_foundation_component_and_dll_residue_is_quarantined(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "patchers/CultureFix.dll")
    _write(bepinex, "plugins/Broken.dllold")
    patcher = _record(bepinex, "patchers/CultureFix.dll", assembly="CultureFix")
    patcher.kind = "patcher"

    report = analyze_plugin_environment(PluginScanResult("kks", str(bepinex), [patcher]))

    assert len(report.components) == 1
    assert report.components[0].kind == "standalone"
    assert report.components[0].guids == []
    assert [item.path for item in report.quarantined_files] == ["plugins/Broken.dllold"]
    assert not report.unassigned_files


def test_optional_content_is_separate_from_required_component_files(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/Loader.dll")
    _write(bepinex, "plugins/clips/custom.wav")
    record = _record(bepinex, "plugins/Loader.dll", "com.example.loader")

    report = analyze_plugin_environment(
        PluginScanResult("kk", str(bepinex), [record]),
        optional_content_patterns=["plugins/clips/**"],
    )

    assert [item.path for item in report.optional_content_files] == ["plugins/clips/custom.wav"]
    assert not report.unassigned_files


def test_declared_optional_plugin_folder_is_not_promoted_to_component(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    _write(bepinex, "plugins/Private/Private.dll")
    _write(bepinex, "plugins/Private/content/video.mp4")
    record = _record(bepinex, "plugins/Private/Private.dll", "com.example.private")

    report = analyze_plugin_environment(
        PluginScanResult("kks", str(bepinex), [record]),
        optional_content_patterns=["plugins/Private/**"],
    )

    assert not report.components
    assert {item.path for item in report.optional_content_files} == {
        "plugins/Private/Private.dll",
        "plugins/Private/content/video.mp4",
    }
    assert not report.unassigned_files
