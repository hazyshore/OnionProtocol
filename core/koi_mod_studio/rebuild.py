from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections import Counter
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from .project import ModProject, RebuildTarget, ensure_within_workspace, sha256_file


def safe_split_bundle_path(bundle_path: str, target_id: str) -> str:
    path = PurePosixPath(str(bundle_path).replace("\\", "/").lstrip("/"))
    if path.parts and path.parts[0].casefold() == "abdata":
        path = PurePosixPath(*path.parts[1:])
    suffix = path.suffix or ".unity3d"
    name = f"{path.stem}__onion_{target_id}{suffix}"
    return (path.parent / name).as_posix()


def rebuild_target_fingerprint(project: ModProject, target: RebuildTarget) -> str:
    source_ids = {item.source_asset_id for item in target.operations if item.enabled}
    payload = {
        "project_id": project.project_id,
        "target_game": project.target_game,
        "target": asdict(target),
        "assets": [
            asdict(item) for item in project.assets if item.resource_id in source_ids
        ],
        # A project may rebuild several MainData entries in one run. Updating a
        # sibling entry to its safe-split MainAB must not invalidate an already
        # verified target, so only target-owned list rows participate.
        "lists": [
            asdict(item)
            for item in project.list_entries
            if item.main_data == target.main_data
        ],
    }
    payload["target"]["artifact"] = {}
    for path in [target.bundle_path, *target.dependency_paths]:
        source = ensure_within_workspace(
            project.root, f"Imported/{path.removeprefix('Imported/')}"
        )
        payload.setdefault("input_hashes", {})[path] = (
            sha256_file(source) if source.is_file() else "missing"
        )
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compare_rebuild_inventories(
    baseline: list[dict], rebuilt: list[dict], *, unresolved_external: bool = False
) -> dict:
    """Return a stable, report-friendly whole-Bundle equivalence decision."""

    def inventory(values: list[dict]) -> Counter:
        return Counter(
            (
                str(item.get("name") or "").casefold(),
                str(item.get("objectName") or "").casefold(),
                str(item.get("typeName") or "").casefold(),
            )
            for item in values
        )

    before = inventory(baseline)
    after = inventory(rebuilt)
    missing = sorted((before - after).elements())
    extra = sorted((after - before).elements())
    return {
        "all_top_level_assets": not missing and bool(before),
        "inventory_equivalent": before == after and bool(before),
        "unresolved_external_references": bool(unresolved_external),
        "baseline_count": sum(before.values()),
        "rebuilt_count": sum(after.values()),
        "missing": [list(item) for item in missing],
        "extra": [list(item) for item in extra],
    }


def validate_rebuild_target(
    project: ModProject, target: RebuildTarget, *, phase: str = "readiness"
) -> list[str]:
    errors: list[str] = []
    bundle = ensure_within_workspace(
        project.root, f"Imported/{target.bundle_path.removeprefix('Imported/')}"
    )
    if not bundle.is_file():
        errors.append(f"目标 Bundle 不存在：{target.bundle_path}")
    if not target.main_data:
        errors.append("重建目标缺少 MainData。")
    if not target.operations:
        errors.append("重建目标尚未配置 Replace/Merge 操作。")
    for operation in target.operations:
        if not operation.enabled:
            continue
        if not operation.target_renderer_path:
            errors.append(f"操作 {operation.operation_id} 缺少目标 Renderer。")
        if not operation.source_asset_id:
            errors.append(f"操作 {operation.operation_id} 缺少来源模型。")
    for decision in target.component_decisions:
        if decision.action == "block":
            errors.append(
                f"组件尚未处理：{decision.component_path} / {decision.type_name}"
            )
        if decision.action == "drop" and not decision.reason.strip():
            errors.append(
                f"删除组件必须记录原因：{decision.component_path} / {decision.type_name}"
            )
    current_fingerprint = rebuild_target_fingerprint(project, target)
    preview_path = (
        ensure_within_workspace(project.root, target.artifact.preview_report)
        if target.artifact.preview_report
        else None
    )
    if (
        not target.artifact.input_fingerprint
        or target.artifact.input_fingerprint != current_fingerprint
        or preview_path is None
        or not preview_path.is_file()
    ):
        errors.append("Replace/Merge 差异预览不存在或已因输入变化而过期。")
    if target.output_strategy == "replace_bundle":
        eligibility = project.build_options.get("full_rebuild_eligibility", {}).get(
            target.target_id, {}
        )
        if not eligibility.get("all_top_level_assets"):
            errors.append("同路径重建要求所有顶层资产均已重建。")
        if eligibility.get("unresolved_external_references"):
            errors.append("同路径重建存在未解析的外部引用。")
        if phase == "package" and not eligibility.get("inventory_equivalent"):
            errors.append("同路径重建尚未通过资产清单等价校验。")
    return errors


def snapshot_rebuild_inputs(
    project: ModProject, target: RebuildTarget
) -> dict[str, str]:
    root = project.root / "Build" / "Rebuild" / target.target_id / "Baseline"
    root.parent.mkdir(parents=True, exist_ok=True)
    pending = Path(tempfile.mkdtemp(prefix="baseline.", dir=str(root.parent)))
    hashes: dict[str, str] = {}
    try:
        for relative in [target.bundle_path, *target.dependency_paths]:
            clean = relative.removeprefix("Imported/")
            source = ensure_within_workspace(project.root, f"Imported/{clean}")
            if not source.is_file():
                raise FileNotFoundError(f"重建依赖不存在：{relative}")
            destination = pending.joinpath(
                *PurePosixPath(clean.replace("\\", "/")).parts
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            hashes[clean] = sha256_file(destination)
        if root.exists():
            shutil.rmtree(root)
        os.replace(pending, root)
    finally:
        if pending.exists():
            shutil.rmtree(pending, ignore_errors=True)
    target.dependency_hashes = hashes
    return hashes


def register_rebuild_output(
    project: ModProject, target: RebuildTarget, source: str | Path, *, verified: bool
) -> str:
    if not verified:
        raise ValueError("重建 Bundle 未通过回读校验，禁止发布。")
    source_path = ensure_within_workspace(project.root, source)
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    bundle_path = (
        target.bundle_path
        if target.output_strategy == "replace_bundle"
        else safe_split_bundle_path(target.bundle_path, target.target_id)
    )
    archive_path = f"abdata/{bundle_path.lstrip('/')}"
    generated = (
        project.root
        / "Build"
        / "Rebuild"
        / target.target_id
        / "Generated"
        / Path(bundle_path).name
    )
    generated.parent.mkdir(parents=True, exist_ok=True)
    pending = generated.with_suffix(generated.suffix + ".pending")
    shutil.copy2(source_path, pending)
    os.replace(pending, generated)
    if target.output_strategy == "safe_split":
        original = target.bundle_path.removeprefix("abdata/").casefold()
        for entry in project.list_entries:
            if (
                entry.main_ab.replace("\\", "/").lstrip("/").casefold() == original
                and entry.main_data == target.main_data
            ):
                entry.main_ab = bundle_path
    target.artifact.input_fingerprint = rebuild_target_fingerprint(project, target)
    target.artifact.output_bundle = generated.relative_to(project.root).as_posix()
    target.artifact.verified = True
    project.build_options.setdefault("bundle_outputs", {})[archive_path] = (
        target.artifact.output_bundle
    )
    return archive_path


def rebuild_artifact_is_current(project: ModProject, target: RebuildTarget) -> bool:
    return bool(
        target.artifact.verified
        and target.artifact.input_fingerprint
        and target.artifact.input_fingerprint
        == rebuild_target_fingerprint(project, target)
        and target.artifact.output_bundle
        and ensure_within_workspace(
            project.root, target.artifact.output_bundle
        ).is_file()
    )
