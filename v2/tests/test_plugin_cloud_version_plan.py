from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from core.koi_loader.plugin_cloud_catalog import CloudArtifact, CloudPluginDependency, CloudPluginRelease
from core.koi_loader.plugin_manager import (
    PluginDependency,
    PluginDeclaration,
    PluginFileRecord,
    PluginScanResult,
    restore_plugin_operation_batch,
)
from core.koi_loader.plugin_package import PluginPackageFile, PluginPackageManifest, ValidatedPluginPackage
from core.koi_loader.plugin_version_plan import (
    CloudPluginInstallPlan,
    CloudPluginTargetFile,
    PluginReceipt,
    PluginReceiptFile,
    PluginVersionPlanError,
    _evaluate_cloud_plan,
    apply_cloud_plugin_install,
    load_plugin_receipt,
    prepare_cloud_plugin_install,
)
from core.koi_loader.sideloader_cache import GameProcessCheck


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _plan(tmp_path: Path):
    root = tmp_path / "Koikatu"
    bepinex = root / "BepInEx"
    target = bepinex / "plugins" / "Sample.dat"
    target.parent.mkdir(parents=True)
    old = b"old-version"
    new = b"new-version"
    target.write_bytes(old)
    staging = tmp_path / "staging"
    source = staging / "payload" / "BepInEx" / "plugins" / "Sample.dat"
    source.parent.mkdir(parents=True)
    source.write_bytes(new)
    release = CloudPluginRelease(
        package_id="sample.plugin", release_id="sample-2", version="2.0.0", channel="stable",
        status="active", games=("kk",), published_at="", changelog="", minimum_client_version="",
        guids=("com.example.sample",), dependencies=(), conflicts=(),
        owned_paths=("BepInEx/plugins/Sample.dat",),
        artifact=CloudArtifact("kk/sample.plugin/2.0.0/package.zip", 1, "a" * 64),
    )
    previous = PluginReceipt(
        package_id="sample.plugin", release_id="sample-1", version="1.0.0", channel="stable",
        guids=["com.example.sample"], artifact_sha256="b" * 64,
        installed_files=[PluginReceiptFile("BepInEx/plugins/Sample.dat", _sha256(old), len(old))],
        operation_batch_id="previous",
    )
    receipt_path = root / "OnionProtocol_Backups" / "Plugins" / "receipts" / "sample.plugin.json"
    receipt_path.parent.mkdir(parents=True)
    from core.koi_loader.plugin_version_plan import _write_receipt
    _write_receipt(receipt_path, previous)
    package = ValidatedPluginPackage(
        str(tmp_path / "unused.zip"), "a" * 64, 1,
        PluginPackageManifest("sample.plugin", "sample-2", "2.0.0", ("kk",), ("com.example.sample",), []),
    )
    plan = CloudPluginInstallPlan(
        game="kk", game_root=str(root), bepinex_path=str(bepinex), release=release,
        package=package, staging_path=str(staging),
        target_files=[CloudPluginTargetFile(
            str(source), str(target), "BepInEx/plugins/Sample.dat", _sha256(new), len(new), False, True,
        )],
        candidate_scan=PluginScanResult("kk", str(staging / "payload" / "BepInEx")),
        current_receipt=previous,
        action="upgrade",
    )
    return plan, root, target, old, new, {"kk_root": str(root), "kk_bepinex": str(bepinex)}


def test_version_switch_receipt_and_restore_previous(tmp_path: Path, monkeypatch) -> None:
    plan, root, target, old, new, config = _plan(tmp_path)
    monkeypatch.setattr("core.koi_loader.plugin_version_plan.scan_plugins", lambda *_a, **_k: PluginScanResult("kk", plan.bepinex_path))
    monkeypatch.setattr("core.koi_loader.plugin_version_plan.clear_sideloader_zipmod_cache", lambda *_a, **_k: None)
    monkeypatch.setattr("core.koi_loader.plugin_manager.clear_sideloader_zipmod_cache", lambda *_a, **_k: None)
    batch = apply_cloud_plugin_install(plan, config=config, process_check=GameProcessCheck())
    assert batch.status == "completed"
    assert target.read_bytes() == new
    assert load_plugin_receipt(root, "sample.plugin").release_id == "sample-2"

    restored = restore_plugin_operation_batch(batch.manifest_path, process_check=GameProcessCheck())
    assert restored.status == "restored"
    assert target.read_bytes() == old
    assert load_plugin_receipt(root, "sample.plugin").release_id == "sample-1"


def test_failed_post_install_verification_rolls_back_files_and_receipt(tmp_path: Path, monkeypatch) -> None:
    plan, root, target, old, _new, config = _plan(tmp_path)
    monkeypatch.setattr(
        "core.koi_loader.plugin_version_plan.scan_plugins",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("metadata host failed")),
    )
    monkeypatch.setattr("core.koi_loader.plugin_version_plan.clear_sideloader_zipmod_cache", lambda *_a, **_k: None)
    with pytest.raises(RuntimeError, match="metadata host failed"):
        apply_cloud_plugin_install(plan, config=config, process_check=GameProcessCheck())
    assert target.read_bytes() == old
    assert load_plugin_receipt(root, "sample.plugin").release_id == "sample-1"


def _prepare_fixture(tmp_path: Path, *, candidate_dependency_kind: str = "hard"):
    root = tmp_path / "Koikatu"
    bepinex = root / "BepInEx"
    plugins = bepinex / "plugins"
    plugins.mkdir(parents=True)
    dependency_record = PluginFileRecord(
        path=str(plugins / "ExtendedSave.dll"),
        declarations=[PluginDeclaration(guid="com.bepis.bepinex.extendedsave", version="21.1.3")],
    )
    current_scan = PluginScanResult("kk", str(bepinex), records=[dependency_record])
    candidate_record = PluginFileRecord(
        path=str(tmp_path / "candidate" / "BepInEx" / "plugins" / "Sample.dll"),
        declarations=[PluginDeclaration(
            guid="com.example.sample",
            version="2.0.0",
            dependencies=[PluginDependency("com.bepis.bepinex.extendedsave", candidate_dependency_kind)],
        )],
    )
    candidate_scan = PluginScanResult("kk", str(tmp_path / "candidate" / "BepInEx"), records=[candidate_record])
    release = CloudPluginRelease(
        package_id="sample.plugin", release_id="sample-2", version="2.0.0", channel="stable",
        status="active", games=("kk",), published_at="", changelog="", minimum_client_version="",
        guids=("com.example.sample",),
        dependencies=(CloudPluginDependency("com.bepis.bepinex.extendedsave", "hard", "19.4"),),
        conflicts=(), owned_paths=(),
        artifact=CloudArtifact("kk/sample.plugin/2.0.0/package.zip", 1, "a" * 64),
    )
    package = ValidatedPluginPackage(
        str(tmp_path / "candidate.zip"), "a" * 64, 1,
        PluginPackageManifest("sample.plugin", "sample-2", "2.0.0", ("kk",), ("com.example.sample",), []),
    )
    return root, bepinex, current_scan, candidate_scan, release, package


def test_prepare_allows_catalog_minimum_when_candidate_metadata_omits_it(tmp_path: Path, monkeypatch) -> None:
    root, bepinex, current_scan, candidate_scan, release, package = _prepare_fixture(tmp_path)

    monkeypatch.setattr(
        "core.koi_loader.plugin_version_plan.inspect_plugin_package",
        lambda *_args, **_kwargs: package,
    )

    def fake_extract(_package, target):
        path = Path(target)
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr("core.koi_loader.plugin_version_plan.extract_plugin_package", fake_extract)
    monkeypatch.setattr("core.koi_loader.plugin_version_plan._copy_metadata_reference_assemblies", lambda *_args: None)
    monkeypatch.setattr("core.koi_loader.plugin_version_plan._scan_plugin_path", lambda *_args: candidate_scan)

    plan = prepare_cloud_plugin_install(
        package.archive_path, release, game="kk",
        config={"kk_root": str(root), "kk_bepinex": str(bepinex)}, current_scan=current_scan,
    )
    assert plan.blockers == []


def test_prepare_still_rejects_candidate_dependency_kind_mismatch(tmp_path: Path, monkeypatch) -> None:
    root, bepinex, current_scan, candidate_scan, release, package = _prepare_fixture(
        tmp_path, candidate_dependency_kind="soft",
    )
    monkeypatch.setattr(
        "core.koi_loader.plugin_version_plan.inspect_plugin_package",
        lambda *_args, **_kwargs: package,
    )

    def fake_extract(_package, target):
        path = Path(target)
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr("core.koi_loader.plugin_version_plan.extract_plugin_package", fake_extract)
    monkeypatch.setattr("core.koi_loader.plugin_version_plan._copy_metadata_reference_assemblies", lambda *_args: None)
    monkeypatch.setattr("core.koi_loader.plugin_version_plan._scan_plugin_path", lambda *_args: candidate_scan)

    with pytest.raises(PluginVersionPlanError) as exc_info:
        prepare_cloud_plugin_install(
            package.archive_path, release, game="kk",
            config={"kk_root": str(root), "kk_bepinex": str(bepinex)}, current_scan=current_scan,
        )
    assert exc_info.value.code == "candidate_dependency_mismatch"


def _path_conflict_plan(
    tmp_path: Path,
    relative_path: str,
    existing: bytes,
    incoming: bytes,
) -> tuple[CloudPluginInstallPlan, PluginScanResult, PluginPackageFile]:
    root = tmp_path / "Koikatu"
    bepinex = root / "BepInEx"
    target = root / Path(*Path(relative_path).parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(existing)
    source = tmp_path / "staging" / "payload" / Path(*Path(relative_path).parts)
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(incoming)
    manifest_file = PluginPackageFile(relative_path, len(incoming), _sha256(incoming), "resource", False)
    release = CloudPluginRelease(
        package_id="sample.plugin", release_id="sample-2", version="2.0.0", channel="stable",
        status="active", games=("kk",), published_at="", changelog="", minimum_client_version="",
        guids=("com.example.sample",), dependencies=(), conflicts=(), owned_paths=(relative_path,),
        artifact=CloudArtifact("kk/sample.plugin/2.0.0/package.zip", 1, "a" * 64),
    )
    package = ValidatedPluginPackage(
        str(tmp_path / "candidate.zip"), "a" * 64, 1,
        PluginPackageManifest(
            "sample.plugin", "sample-2", "2.0.0", ("kk",), ("com.example.sample",), [manifest_file],
        ),
    )
    current_scan = PluginScanResult("kk", str(bepinex))
    plan = CloudPluginInstallPlan(
        game="kk", game_root=str(root), bepinex_path=str(bepinex), release=release,
        package=package, staging_path=str(tmp_path / "staging"),
        target_files=[CloudPluginTargetFile(
            str(source), str(target), relative_path, _sha256(incoming), len(incoming), False, True,
        )],
        candidate_scan=PluginScanResult("kk", str(tmp_path / "staging" / "payload" / "BepInEx")),
    )
    return plan, current_scan, manifest_file


def test_identical_unmanaged_resource_does_not_block_install(tmp_path: Path) -> None:
    plan, current_scan, manifest_file = _path_conflict_plan(
        tmp_path, "BepInEx/plugins/VideoExport/gifski/gifski.exe", b"same-helper", b"same-helper",
    )

    _evaluate_cloud_plan(plan, current_scan, {manifest_file.path.casefold(): manifest_file})

    assert plan.blockers == []
    assert len(plan.target_files) == 1


def test_existing_documentation_is_preserved_instead_of_blocking_install(tmp_path: Path) -> None:
    plan, current_scan, manifest_file = _path_conflict_plan(
        tmp_path,
        "BepInEx/plugins/OnionProtocol Licenses/IllusionMods-HSPlugins-LICENSE.txt",
        b"existing-license",
        b"incoming-license",
    )

    _evaluate_cloud_plan(plan, current_scan, {manifest_file.path.casefold(): manifest_file})

    assert plan.blockers == []
    assert plan.target_files == []
    assert plan.warnings and plan.warnings[0].startswith("existing_document_preserved:")


def test_different_unmanaged_executable_still_blocks_install(tmp_path: Path) -> None:
    plan, current_scan, manifest_file = _path_conflict_plan(
        tmp_path, "BepInEx/plugins/VideoExport/gifski/gifski.exe", b"old-helper", b"new-helper",
    )

    _evaluate_cloud_plan(plan, current_scan, {manifest_file.path.casefold(): manifest_file})

    assert len(plan.blockers) == 1
    assert plan.blockers[0].startswith("path_conflict:")
    assert len(plan.target_files) == 1
