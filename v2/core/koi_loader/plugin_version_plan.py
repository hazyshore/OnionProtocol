"""Transactional install, version switching, receipts and rollback for cloud plugins."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Mapping

from core.update_checker import compare_versions

from .plugin_cloud_catalog import CloudPluginRelease
from .plugin_manager import (
    PluginFileRecord,
    PluginManagerError,
    PluginOperationBatch,
    PluginOperationItem,
    PluginScanResult,
    _backup_root,
    _new_batch,
    _record_guids,
    _require_game_stopped,
    _require_inside,
    _restore_batch_items,
    _restore_batch_receipt,
    _scan_plugin_path,
    _sha256,
    _validate_record,
    _write_batch,
    configured_plugin_paths,
    discover_plugin_files,
    scan_plugins,
)
from .plugin_package import (
    PluginPackageFile,
    ValidatedPluginPackage,
    extract_plugin_package,
    inspect_plugin_package,
)
from .sideloader_cache import GameProcessCheck, clear_sideloader_zipmod_cache


PLUGIN_RECEIPT_SCHEMA = 1


class PluginVersionPlanError(PluginManagerError):
    pass


@dataclass(frozen=True)
class PluginReceiptFile:
    path: str
    sha256: str
    size: int
    entrypoint: bool = False
    enabled: bool = True


@dataclass
class PluginReceipt:
    package_id: str
    release_id: str
    version: str
    channel: str
    guids: list[str]
    artifact_sha256: str
    installed_files: list[PluginReceiptFile]
    operation_batch_id: str
    installed_at: float = field(default_factory=time.time)
    schema: int = PLUGIN_RECEIPT_SCHEMA


@dataclass(frozen=True)
class CloudPluginTargetFile:
    source_path: str
    target_path: str
    receipt_path: str
    sha256: str
    size: int
    entrypoint: bool
    enabled: bool


@dataclass
class CloudPluginInstallPlan:
    game: str
    game_root: str
    bepinex_path: str
    release: CloudPluginRelease
    package: ValidatedPluginPackage
    staging_path: str
    target_files: list[CloudPluginTargetFile]
    candidate_scan: PluginScanResult
    scan_records: list[PluginFileRecord] = field(default_factory=list)
    current_receipt: PluginReceipt | None = None
    adoption_records: list[PluginFileRecord] = field(default_factory=list)
    action: str = "install"
    warnings: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)


def plugin_receipt_path(game_root: str | Path, package_id: str) -> Path:
    safe = "".join(char if char.isalnum() or char in "._-" else "_" for char in str(package_id or ""))
    if not safe or safe.strip("._-") == "":
        raise PluginVersionPlanError("invalid_package_id", str(package_id))
    return _backup_root(Path(game_root)) / "receipts" / f"{safe}.json"


def load_plugin_receipt(game_root: str | Path, package_id: str) -> PluginReceipt | None:
    path = plugin_receipt_path(game_root, package_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data.get("schema") or 0) != PLUGIN_RECEIPT_SCHEMA:
            raise ValueError("unsupported receipt schema")
        files = [PluginReceiptFile(**item) for item in data.get("installed_files") or [] if isinstance(item, dict)]
        return PluginReceipt(
            package_id=str(data.get("package_id") or ""),
            release_id=str(data.get("release_id") or ""),
            version=str(data.get("version") or ""),
            channel=str(data.get("channel") or "stable"),
            guids=[str(value) for value in data.get("guids") or []],
            artifact_sha256=str(data.get("artifact_sha256") or ""),
            installed_files=files,
            operation_batch_id=str(data.get("operation_batch_id") or ""),
            installed_at=float(data.get("installed_at") or 0),
        )
    except Exception as exc:
        raise PluginVersionPlanError("receipt_invalid", str(path)) from exc


def list_plugin_receipts(game_root: str | Path) -> list[PluginReceipt]:
    root = _backup_root(Path(game_root)) / "receipts"
    values: list[PluginReceipt] = []
    if not root.is_dir():
        return values
    for path in sorted(root.glob("*.json"), key=lambda value: value.name.casefold()):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            package_id = str(data.get("package_id") or path.stem)
            receipt = load_plugin_receipt(game_root, package_id)
            if receipt:
                values.append(receipt)
        except Exception:
            continue
    return values


def prepare_cloud_plugin_install(
    archive_path: str | Path,
    release: CloudPluginRelease,
    *,
    game: str,
    config: Mapping[str, object] | None,
    current_scan: PluginScanResult,
) -> CloudPluginInstallPlan:
    if current_scan is None:
        raise PluginVersionPlanError("scan_required")
    game_root, bepinex = configured_plugin_paths(config, game)
    if str(current_scan.game).casefold() != str(game).casefold() or Path(current_scan.bepinex_path).resolve(strict=False) != bepinex:
        raise PluginVersionPlanError("scan_target_mismatch")
    if str(game).casefold() not in release.games:
        raise PluginVersionPlanError("release_game_mismatch")
    if not release.downloadable:
        raise PluginVersionPlanError("release_not_downloadable", release.status)
    package = inspect_plugin_package(archive_path, expected_release=release)
    staging = Path(tempfile.mkdtemp(prefix="OnionPluginVersion_"))
    try:
        extracted = extract_plugin_package(package, staging / "payload")
        candidate_bepinex = extracted / "BepInEx"
        _copy_metadata_reference_assemblies(bepinex, candidate_bepinex)
        candidate_scan = _scan_plugin_path(game, candidate_bepinex, discover_plugin_files(candidate_bepinex))
        actual_guids = {
            declaration.guid.casefold()
            for record in candidate_scan.records
            for declaration in record.declarations
            if declaration.guid
        }
        expected_guids = {guid.casefold() for guid in release.guids}
        if actual_guids != expected_guids:
            raise PluginVersionPlanError("candidate_guid_mismatch", f"actual={sorted(actual_guids)} expected={sorted(expected_guids)}")
        declared_versions = {
            declaration.guid.casefold(): declaration.version
            for record in candidate_scan.records
            for declaration in record.declarations
            if declaration.guid.casefold() in expected_guids and declaration.version
        }
        if release.guid_versions:
            expected_versions = {guid.casefold(): version for guid, version in release.guid_versions.items()}
            if declared_versions != expected_versions:
                raise PluginVersionPlanError(
                    "candidate_version_mismatch",
                    f"actual={declared_versions} expected={expected_versions}",
                )
        elif declared_versions and release.version not in set(declared_versions.values()):
            raise PluginVersionPlanError("candidate_version_mismatch", ", ".join(sorted(declared_versions.values())))
        actual_dependencies = {
            (dependency.guid.casefold(), dependency.kind.casefold(), dependency.minimum_version)
            for record in candidate_scan.records
            for declaration in record.declarations
            for dependency in declaration.dependencies
            if dependency.guid
        }
        expected_dependencies = {
            (dependency.guid.casefold(), dependency.kind.casefold(), dependency.minimum_version)
            for dependency in release.dependencies
        }
        # A plugin's metadata can omit a minimum version even when the cloud
        # catalog records one.  The catalog requirement is authoritative and
        # is checked against the final installed dependency set by
        # ``_evaluate_cloud_plan`` below.  At this stage we only validate the
        # dependency identity and kind advertised by the candidate, otherwise
        # a valid package is rejected solely because its DLL has less detail
        # than the catalog entry.
        actual_dependency_slots = {
            (guid, kind)
            for guid, kind, _minimum_version in actual_dependencies
        }
        expected_dependency_slots = {
            (guid, kind)
            for guid, kind, _minimum_version in expected_dependencies
        }
        if actual_dependency_slots != expected_dependency_slots:
            raise PluginVersionPlanError(
                "candidate_dependency_mismatch",
                f"actual={sorted(actual_dependencies)} expected={sorted(expected_dependencies)}",
            )
        actual_processes = {
            process.casefold()
            for record in candidate_scan.records
            for declaration in record.declarations
            for process in declaration.processes
            if process
        }
        if actual_processes != {process.casefold() for process in release.processes}:
            raise PluginVersionPlanError(
                "candidate_process_mismatch",
                f"actual={sorted(actual_processes)} expected={sorted(release.processes)}",
            )
        receipt = load_plugin_receipt(game_root, release.package_id)
        adoption = [
            record for record in current_scan.records
            if _record_guids(record) and {guid.casefold() for guid in _record_guids(record)} & expected_guids
        ]
        installed_version = receipt.version if receipt else next((record.primary_version for record in adoption if record.primary_version), "")
        action = "install"
        if release.guid_versions and adoption:
            installed_guid_versions = {
                declaration.guid.casefold(): declaration.version
                for record in adoption
                for declaration in record.declarations
                if declaration.guid.casefold() in expected_guids and declaration.version
            }
            expected_versions = {guid.casefold(): version for guid, version in release.guid_versions.items()}
            action = "reinstall" if installed_guid_versions == expected_versions else "switch"
        elif installed_version:
            order = compare_versions(release.version, installed_version)
            action = "upgrade" if order == 1 else "downgrade" if order == -1 else "reinstall" if order == 0 else "switch"
        adoption_by_guid: dict[str, list[PluginFileRecord]] = {}
        for record in adoption:
            for guid in _record_guids(record):
                adoption_by_guid.setdefault(guid.casefold(), []).append(record)
        entrypoint_enabled: dict[str, bool] = {}
        for record in candidate_scan.records:
            candidate_guids = {value.casefold() for value in _record_guids(record)}
            matching = {
                existing.path.casefold(): existing
                for guid in candidate_guids
                for existing in adoption_by_guid.get(guid, [])
            }.values()
            if matching:
                manifest_path = ("BepInEx/" + record.relative_path.lstrip("/\\")).replace("\\", "/").casefold()
                entrypoint_enabled[manifest_path] = any(existing.enabled for existing in matching)
        target_files = []
        manifest_by_path = {item.path.casefold(): item for item in package.manifest.files}
        for item in package.manifest.files:
            source = extracted / Path(*Path(item.path).parts)
            target = game_root / Path(*Path(item.path).parts)
            enabled = entrypoint_enabled.get(item.path.casefold(), True) if item.entrypoint else True
            if item.entrypoint and not enabled and target.name.casefold().endswith(".dll"):
                target = target.with_suffix(".dl_")
            receipt_rel = target.relative_to(game_root).as_posix()
            target_files.append(CloudPluginTargetFile(
                str(source), str(target), receipt_rel, item.sha256, item.size, item.entrypoint, enabled,
            ))
        plan = CloudPluginInstallPlan(
            game=str(game).casefold(), game_root=str(game_root), bepinex_path=str(bepinex), release=release,
            package=package, staging_path=str(staging), target_files=target_files, candidate_scan=candidate_scan,
            scan_records=list(current_scan.records), current_receipt=receipt, adoption_records=adoption, action=action,
        )
        _evaluate_cloud_plan(plan, current_scan, manifest_by_path)
        return plan
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def discard_cloud_plugin_plan(plan: CloudPluginInstallPlan) -> None:
    shutil.rmtree(plan.staging_path, ignore_errors=True)


def _copy_metadata_reference_assemblies(source_bepinex: Path, candidate_bepinex: Path) -> None:
    """Provide BepInEx APIs to the metadata host without adding them to the package."""
    source_core = source_bepinex / "core"
    if not source_core.is_dir():
        raise PluginVersionPlanError("metadata_reference_missing", str(source_core))
    target_core = candidate_bepinex / "core"
    target_core.mkdir(parents=True, exist_ok=True)
    copied = 0
    for source in sorted(source_core.glob("*.dll"), key=lambda value: value.name.casefold()):
        if not source.is_file() or source.is_symlink():
            continue
        shutil.copy2(source, target_core / source.name)
        copied += 1
    if not copied:
        raise PluginVersionPlanError("metadata_reference_missing", str(source_core))


def apply_cloud_plugin_install(
    plan: CloudPluginInstallPlan,
    *,
    config: Mapping[str, object] | None,
    process_check: GameProcessCheck | None = None,
    allow_reverse_dependency_risk: bool = False,
) -> PluginOperationBatch:
    if plan.blockers:
        raise PluginVersionPlanError("plan_blocked", "\n".join(plan.blockers))
    if any(value.startswith("reverse_dependency:") for value in plan.warnings) and not allow_reverse_dependency_risk:
        raise PluginVersionPlanError("reverse_dependency_confirmation_required")
    game_root, bepinex = configured_plugin_paths(config, plan.game)
    if game_root != Path(plan.game_root).resolve(strict=False) or bepinex != Path(plan.bepinex_path).resolve(strict=False):
        raise PluginVersionPlanError("target_changed")
    _require_game_stopped(process_check)
    for record in plan.scan_records:
        _validate_record(record, bepinex)
    receipt_path = plugin_receipt_path(game_root, plan.release.package_id)
    batch = _new_batch("version_switch", plan.game, game_root, bepinex)
    batch.package_id = plan.release.package_id
    batch.from_release_id = plan.current_receipt.release_id if plan.current_receipt else ""
    batch.to_release_id = plan.release.release_id
    batch.receipt_path = str(receipt_path)
    batch_root = Path(batch.manifest_path).parent
    affected = _affected_paths(plan, game_root, bepinex)
    operation_by_path: dict[str, PluginOperationItem] = {}
    _write_batch(batch)
    try:
        if receipt_path.is_file():
            receipt_backup = batch_root / "receipt_before.json"
            receipt_backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(receipt_path, receipt_backup)
            batch.receipt_backup_path = str(receipt_backup)
            batch.receipt_sha256_before = _sha256(receipt_backup)
        for path in affected:
            backup = ""
            digest = ""
            if path.is_file():
                backup_path = batch_root / "files" / path.relative_to(bepinex)
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, backup_path)
                backup = str(backup_path)
                digest = _sha256(backup_path)
            item = PluginOperationItem(str(path), target_path=str(path), backup_path=backup, status="pending", sha256_before=digest)
            batch.items.append(item)
            operation_by_path[str(path).casefold()] = item
        _write_batch(batch)
        for path in affected:
            if path.exists():
                if not path.is_file():
                    raise PluginVersionPlanError("target_not_file", str(path))
                path.unlink()
            operation_by_path[str(path).casefold()].status = "completed"
        _write_batch(batch)
        installed_receipt_files: list[PluginReceiptFile] = []
        for target_file in plan.target_files:
            source = Path(target_file.source_path).resolve(strict=False)
            _require_inside(source, Path(plan.staging_path))
            if not source.is_file() or source.stat().st_size != target_file.size or _sha256(source) != target_file.sha256:
                raise PluginVersionPlanError("staging_changed", str(source))
            target = Path(target_file.target_path).resolve(strict=False)
            _require_inside(target, bepinex)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".onion-version.tmp")
            shutil.copy2(source, temporary)
            os.replace(temporary, target)
            op = operation_by_path[str(target).casefold()]
            op.sha256_after = _sha256(target)
            installed_receipt_files.append(PluginReceiptFile(
                path=target_file.receipt_path, sha256=op.sha256_after, size=target.stat().st_size,
                entrypoint=target_file.entrypoint, enabled=target_file.enabled,
            ))
            _write_batch(batch)
        receipt = PluginReceipt(
            package_id=plan.release.package_id,
            release_id=plan.release.release_id,
            version=plan.release.version,
            channel=plan.release.channel,
            guids=list(plan.release.guids),
            artifact_sha256=plan.release.artifact.sha256,
            installed_files=installed_receipt_files,
            operation_batch_id=batch.batch_id,
        )
        _write_receipt(receipt_path, receipt)
        batch.receipt_sha256_after = _sha256(receipt_path)
        verified = scan_plugins(plan.game, config)
        installed_guids = {guid.casefold() for record in verified.records if record.enabled for guid in _record_guids(record)}
        expected_enabled = {guid.casefold() for guid in plan.release.guids} if any(item.enabled for item in installed_receipt_files if item.entrypoint) else set()
        if expected_enabled and not expected_enabled.issubset(installed_guids):
            raise PluginVersionPlanError("post_install_guid_missing", ", ".join(sorted(expected_enabled - installed_guids)))
        installed_versions = {
            declaration.guid.casefold(): declaration.version
            for record in verified.records
            for declaration in record.declarations
            if declaration.guid.casefold() in {value.casefold() for value in plan.release.guids}
        }
        if plan.release.guid_versions:
            expected_versions = {guid.casefold(): version for guid, version in plan.release.guid_versions.items()}
            if installed_versions != expected_versions:
                raise PluginVersionPlanError(
                    "post_install_version_mismatch",
                    f"actual={installed_versions} expected={expected_versions}",
                )
        elif installed_versions and plan.release.version not in set(installed_versions.values()):
            raise PluginVersionPlanError("post_install_version_mismatch", ", ".join(sorted(installed_versions.values())))
        batch.status = "completed"
    except Exception as exc:
        batch.errors.append(str(exc))
        batch.status = "rolled_back"
        _restore_batch_items(batch, bepinex, only_completed=True)
        _restore_batch_receipt(batch)
        raise
    finally:
        _write_batch(batch)
        shutil.rmtree(plan.staging_path, ignore_errors=True)
    clear_sideloader_zipmod_cache({f"{plan.game}_bepinex": str(bepinex)}, process_check=GameProcessCheck())
    return batch


def _evaluate_cloud_plan(
    plan: CloudPluginInstallPlan,
    current_scan: PluginScanResult,
    manifest_by_path: Mapping[str, PluginPackageFile],
) -> None:
    game_root = Path(plan.game_root)
    old_managed = {
        str((game_root / Path(*Path(item.path).parts)).resolve(strict=False)).casefold()
        for item in (plan.current_receipt.installed_files if plan.current_receipt else [])
    }
    adoption_paths = {str(Path(record.path).resolve(strict=False)).casefold() for record in plan.adoption_records}
    retained_target_files: list[CloudPluginTargetFile] = []
    for target_file in plan.target_files:
        target = Path(target_file.target_path).resolve(strict=False)
        unmanaged_conflict = target.exists() and str(target).casefold() not in old_managed | adoption_paths
        if not unmanaged_conflict:
            retained_target_files.append(target_file)
            continue
        if target.is_file() and target.stat().st_size == target_file.size and _sha256(target) == target_file.sha256:
            retained_target_files.append(target_file)
            continue
        manifest_file = manifest_by_path.get(target_file.receipt_path.casefold())
        if (
            target.is_file()
            and manifest_file is not None
            and manifest_file.role == "resource"
            and not manifest_file.entrypoint
            and _is_package_documentation(target)
        ):
            plan.warnings.append(f"existing_document_preserved:{target}")
            continue
        plan.blockers.append(f"path_conflict:{target}")
        retained_target_files.append(target_file)
    plan.target_files = retained_target_files
    removed_records = {str(Path(record.path).resolve(strict=False)).casefold() for record in plan.adoption_records}
    final_guids: dict[str, str] = {}
    for record in current_scan.records:
        if str(Path(record.path).resolve(strict=False)).casefold() in removed_records or not record.enabled:
            continue
        for declaration in record.declarations:
            if declaration.guid:
                final_guids[declaration.guid.casefold()] = declaration.version
    for record in plan.candidate_scan.records:
        for declaration in record.declarations:
            if declaration.guid:
                final_guids[declaration.guid.casefold()] = declaration.version
    for dependency in plan.release.dependencies:
        installed = final_guids.get(dependency.guid.casefold())
        if not installed and dependency.kind == "hard":
            plan.blockers.append(f"missing_hard_dependency:{dependency.guid}")
        if installed and dependency.minimum_version:
            comparison = compare_versions(installed, dependency.minimum_version)
            if comparison == -1 and dependency.kind == "hard":
                plan.blockers.append(f"dependency_version_too_low:{dependency.guid}:{installed}:{dependency.minimum_version}")
            elif comparison is None:
                plan.warnings.append(f"dependency_version_unknown:{dependency.guid}:{installed}:{dependency.minimum_version}")
    for conflict in plan.release.conflicts:
        if conflict.casefold() in final_guids and conflict.casefold() not in {value.casefold() for value in plan.release.guids}:
            plan.blockers.append(f"conflict_guid:{conflict}")
    candidate_versions = {
        declaration.guid.casefold(): declaration.version
        for record in plan.candidate_scan.records
        for declaration in record.declarations
        if declaration.guid
    }
    for record in current_scan.records:
        if str(Path(record.path).resolve(strict=False)).casefold() in removed_records:
            continue
        for declaration in record.declarations:
            for dependency in declaration.dependencies:
                target_version = candidate_versions.get(dependency.guid.casefold())
                if not target_version or not dependency.minimum_version:
                    continue
                if compare_versions(target_version, dependency.minimum_version) == -1:
                    marker = "reverse_dependency" if dependency.kind == "hard" else "reverse_soft_dependency"
                    plan.warnings.append(f"{marker}:{record.primary_name}:{dependency.guid}:{target_version}:{dependency.minimum_version}")
    if not plan.current_receipt and plan.adoption_records:
        plan.warnings.append("manual_adoption")


def _is_package_documentation(path: Path) -> bool:
    """Return whether an existing package resource is safe to preserve as documentation."""
    name = path.name.casefold()
    suffix = path.suffix.casefold()
    if suffix not in {"", ".txt", ".md", ".markdown", ".rst", ".rtf"}:
        return False
    return re.search(
        r"(?:^|[-_. ])(?:license|licence|readme|notice|copying|copyright|changelog|changes|authors)(?:$|[-_. ])",
        name,
    ) is not None


def _affected_paths(plan: CloudPluginInstallPlan, game_root: Path, bepinex: Path) -> list[Path]:
    values: dict[str, Path] = {}
    if plan.current_receipt:
        for item in plan.current_receipt.installed_files:
            path = (game_root / Path(*Path(item.path).parts)).resolve(strict=False)
            _require_inside(path, bepinex)
            if path.is_file() and item.sha256 and _sha256(path) != item.sha256:
                raise PluginVersionPlanError("receipt_file_changed", str(path))
            values[str(path).casefold()] = path
    for record in plan.adoption_records:
        path = Path(record.path).resolve(strict=False)
        _require_inside(path, bepinex)
        values[str(path).casefold()] = path
    for item in plan.target_files:
        path = Path(item.target_path).resolve(strict=False)
        _require_inside(path, bepinex)
        values[str(path).casefold()] = path
    return sorted(values.values(), key=lambda value: str(value).casefold())


def _write_receipt(path: Path, receipt: PluginReceipt) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    payload = asdict(receipt)
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


__all__ = [
    "CloudPluginInstallPlan", "CloudPluginTargetFile", "PluginReceipt", "PluginReceiptFile",
    "PluginVersionPlanError", "apply_cloud_plugin_install", "discard_cloud_plugin_plan",
    "list_plugin_receipts", "load_plugin_receipt", "plugin_receipt_path", "prepare_cloud_plugin_install",
]
