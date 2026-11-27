from __future__ import annotations

import hashlib
import json
from pathlib import Path

from core.koi_loader.plugin_environment_profile import (
    check_environment_profile,
    parse_environment_profiles,
)
from core.koi_loader.plugin_manager import PluginDeclaration, PluginFileRecord, PluginScanResult
from core.koi_loader.plugin_package import inspect_plugin_package
from tools.plugin_environment_packages import build_environment_packages


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _profile(path: str, payload: bytes) -> dict[str, object]:
    return {
        "schema": 1,
        "profile_id": "onion.kk.recommended",
        "game": "kk",
        "version": "2026.08.29.1",
        "name": "KK 推荐环境",
        "components": [{
            "component_id": "sample",
            "package_id": "onion.kk.component.sample",
            "release_id": "sample-1",
            "name": "Sample",
            "importance": "foundation",
            "guids": ["com.example.sample"],
            "guid_versions": {"com.example.sample": "1.0"},
            "files": [{"path": path, "size": len(payload), "sha256": _digest(payload)}],
        }],
        "optional_files": [],
    }


def test_environment_health_reports_healthy_version_missing_and_damage(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    dll = bepinex / "plugins" / "Sample.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"sample")
    profile = parse_environment_profiles([_profile("BepInEx/plugins/Sample.dll", b"sample")])[0]
    record = PluginFileRecord(
        path=str(dll),
        relative_path="plugins/Sample.dll",
        declarations=[PluginDeclaration(guid="com.example.sample", version="1.0")],
    )
    scan = PluginScanResult("kk", str(bepinex), [record])

    assert check_environment_profile(profile, scan).components[0].status == "healthy"
    duplicate = PluginFileRecord(
        path=str(dll.with_name("Other.dll")),
        relative_path="plugins/Other.dll",
        declarations=[PluginDeclaration(guid="com.example.sample", version="1.0")],
    )
    scan.records.append(duplicate)
    assert check_environment_profile(profile, scan).components[0].status == "duplicate_guid"
    scan.records.pop()
    record.declarations[0].version = "2.0"
    assert check_environment_profile(profile, scan).components[0].status == "version_mismatch"
    record.declarations.clear()
    assert check_environment_profile(profile, scan).components[0].status == "missing"
    record.declarations.append(PluginDeclaration(guid="com.example.sample", version="1.0"))
    dll.write_bytes(b"broken")
    assert check_environment_profile(profile, scan).components[0].status == "damaged"


def test_environment_builder_creates_complete_package_profile_and_catalog(tmp_path: Path) -> None:
    bepinex = tmp_path / "BepInEx"
    first = bepinex / "plugins" / "Suite" / "A.dll"
    second = bepinex / "plugins" / "Suite" / "B.dll"
    resource = bepinex / "plugins" / "Suite" / "asset.bin"
    first.parent.mkdir(parents=True)
    first.write_bytes(b"a")
    second.write_bytes(b"bb")
    resource.write_bytes(b"resource")
    report = {
        "schema": 1,
        "game": "kk",
        "bepinex_path": str(bepinex),
        "components": [{
            "component_id": "plugins.suite",
            "name": "Suite",
            "kind": "suite",
            "confidence": "high",
            "entrypoints": ["plugins/Suite/A.dll", "plugins/Suite/B.dll"],
            "guids": ["com.example.a", "com.example.b"],
            "guid_versions": {"com.example.a": "1.0", "com.example.b": "2.0"},
            "files": [
                {"path": "plugins/Suite/A.dll", "size": 1, "sha256": _digest(b"a"), "role": "assembly"},
                {"path": "plugins/Suite/B.dll", "size": 2, "sha256": _digest(b"bb"), "role": "assembly"},
                {"path": "plugins/Suite/asset.bin", "size": 8, "sha256": _digest(b"resource"), "role": "resource"},
            ],
            "dependencies": [{"guid": "com.example.api", "kind": "hard", "minimum_version": "3.0"}],
            "processes": ["Koikatu"],
        }],
        "unassigned_files": [],
        "excluded_mutable_files": [],
        "optional_content_files": [],
        "quarantined_files": [],
        "parse_warnings": [],
    }
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")

    plan = build_environment_packages(
        report_path,
        tmp_path / "output",
        profile_version="2026.08.29.1",
        foundation_components=["plugins.suite"],
    )

    assert plan["component_count"] == 1
    package = inspect_plugin_package(Path(plan["packages"][0]["archive"]))
    assert package.manifest.guid_versions == {"com.example.a": "1.0", "com.example.b": "2.0"}
    assert {item.path for item in package.manifest.files} == {
        "BepInEx/plugins/Suite/A.dll",
        "BepInEx/plugins/Suite/B.dll",
        "BepInEx/plugins/Suite/asset.bin",
    }
    catalog = json.loads((tmp_path / "output" / "component-catalog.json").read_text(encoding="utf-8"))
    release = catalog["packages"][0]["releases"][0]
    assert release["dependencies"] == [{
        "guid": "com.example.api", "kind": "hard", "minimum_version": "3.0",
    }]
    assert catalog["environment_profiles"][0]["components"][0]["importance"] == "foundation"
