from __future__ import annotations

import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import Callable

from .analysis import analyze_imported_bundle
from .project import ComponentDonorRef, ModProject, save_mod_project, sha256_file
from .template_retarget import (
    _copy_folder_checked,
    _extract_rar_checked,
    _extract_zip_checked,
    _source_digest,
    _validate_directory_tree,
    inspect_template_source,
)


DONOR_ROOT = "Imported/ComponentDonor"


def import_component_donor(
    project: ModProject,
    source_path: str | Path,
    *,
    main_data: str = "",
    seven_zip: str | Path | None = None,
    status: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> ComponentDonorRef:
    if project.workflow.mode != "bundle_retarget":
        raise ValueError("组件供体仅用于无 Unity Bundle 换芯项目。")
    if project.mod_type == "accessory":
        raise ValueError("饰品项目已经包含内置组件，不需要组件供体。")
    inspection = inspect_template_source(source_path, seven_zip=seven_zip)
    if not inspection.selected_bundle:
        raise ValueError("组件供体中没有可唯一定位的 Bundle。")
    source = Path(inspection.path)
    imported_parent = project.root / "Imported"
    target = project.root / Path(DONOR_ROOT)
    pending = imported_parent / f".ComponentDonor.{uuid.uuid4().hex}.pending"
    previous = imported_parent / f".ComponentDonor.{uuid.uuid4().hex}.previous"
    try:
        pending.mkdir(parents=True, exist_ok=False)
        if status:
            status("正在复制组件供体只读副本...")
        if inspection.source_kind == "folder":
            _copy_folder_checked(source, pending, cancel_event)
        elif inspection.source_kind in {"zip", "zipmod"}:
            _extract_zip_checked(source, pending, cancel_event)
        elif inspection.source_kind == "rar":
            _extract_rar_checked(source, pending, seven_zip, cancel_event)
        else:
            shutil.copy2(source, pending / source.name)
        _validate_directory_tree(pending)
        if _source_digest(source, inspection.source_kind) != inspection.sha256:
            raise RuntimeError("组件供体在导入期间发生变化。")
        if target.exists():
            os.replace(target, previous)
        try:
            os.replace(pending, target)
        except Exception:
            if previous.exists() and not target.exists():
                os.replace(previous, target)
            raise
    except Exception:
        shutil.rmtree(pending, ignore_errors=True)
        raise
    relative_bundle = f"{DONOR_ROOT}/{inspection.selected_bundle}"
    bundle = project.root / Path(relative_bundle)
    def rollback() -> None:
        shutil.rmtree(target, ignore_errors=True)
        if previous.exists():
            os.replace(previous, target)

    try:
        analysis = analyze_imported_bundle(project, relative_bundle)
    except Exception:
        rollback()
        raise
    if not analysis.ok:
        rollback()
        raise ValueError("组件供体 Bundle 无法分析：" + "；".join(analysis.errors))
    components = sorted(
        {
            str(item.details.get("component_type") or "MonoBehaviour")
            for item in analysis.objects
            if item.type_name == "MonoBehaviour"
        },
        key=str.casefold,
    )
    required_component = {
        "clothing": "ChaClothesComponent",
        "hair": "ChaCustomHairComponent",
    }.get(project.mod_type, "")
    if required_component and required_component not in components:
        rollback()
        raise ValueError(
            f"所选供体不包含 {required_component}，不能作为 {project.mod_type} 组件供体。"
        )
    selected_main_data = main_data
    if not selected_main_data and inspection.list_entries:
        selected_main_data = inspection.list_entries[0].main_data
    project.component_donor = ComponentDonorRef(
        source_kind=inspection.source_kind,
        source_path=str(source),
        source_sha256=inspection.sha256,
        imported_root=DONOR_ROOT,
        bundle_path=relative_bundle,
        bundle_sha256=sha256_file(bundle),
        main_data=selected_main_data,
        component_types=components,
        compatible_mod_type=project.mod_type,
    )
    project.bundle_patch_artifact.stale = True
    project.build_options.pop("bundle_outputs", None)
    save_mod_project(project)
    shutil.rmtree(previous, ignore_errors=True)
    return project.component_donor


def component_donor_unchanged(project: ModProject) -> None:
    donor = project.component_donor
    if not donor.bundle_path:
        raise ValueError("项目尚未选择组件供体。")
    bundle = project.owned_path(donor.bundle_path)
    if sha256_file(bundle) != donor.bundle_sha256:
        raise RuntimeError("组件供体 Bundle 已发生变化。")
