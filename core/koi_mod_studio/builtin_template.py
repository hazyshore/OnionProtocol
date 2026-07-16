from __future__ import annotations

import json
import os
import shutil
import sys
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .project import (
    BuiltinTemplateRef,
    ModProject,
    create_mod_project,
    load_mod_project,
    save_mod_project,
    sha256_file,
)
from .template_retarget import import_template_source, infer_template_contract


BUILTIN_TEMPLATE_ID = "kk.generic.moban"
BUILTIN_TEMPLATE_RELATIVE = Path("resources/mod_templates/kk/generic_template.json")


@dataclass(frozen=True)
class BuiltinTemplateDescriptor:
    template_id: str
    version: int
    archive_path: Path
    archive_sha256: str
    game: str
    unity_version: str
    main_ab: str
    main_data: str
    merge_parent: str
    renderer: str
    supported_mod_types: tuple[str, ...]
    component_donor_required_for: tuple[str, ...]
    expected_archive_entries: int
    expected_bundle_sha256: str


def _runtime_roots() -> list[Path]:
    roots: list[Path] = []
    frozen = getattr(sys, "_MEIPASS", "")
    if frozen:
        roots.append(Path(frozen))
    roots.append(Path(__file__).resolve().parents[2])
    executable = Path(sys.executable).resolve().parent
    if executable not in roots:
        roots.append(executable)
    return roots


def resolve_builtin_template(
    template_id: str = BUILTIN_TEMPLATE_ID,
    *,
    resource_root: str | Path | None = None,
) -> BuiltinTemplateDescriptor:
    roots = [Path(resource_root).resolve()] if resource_root else _runtime_roots()
    descriptor_path = next(
        (root / BUILTIN_TEMPLATE_RELATIVE for root in roots if (root / BUILTIN_TEMPLATE_RELATIVE).is_file()),
        None,
    )
    if descriptor_path is None:
        raise FileNotFoundError("内置 KK Mod 模板描述文件不存在，请重新安装程序。")
    raw = json.loads(descriptor_path.read_text(encoding="utf-8"))
    if str(raw.get("template_id") or "") != template_id:
        raise ValueError(f"内置模板 ID 不匹配：{raw.get('template_id')} / {template_id}")
    archive = descriptor_path.parent / str(raw.get("archive") or "")
    if not archive.is_file():
        raise FileNotFoundError(f"内置模板压缩包不存在：{archive}")
    expected_hash = str(raw.get("sha256") or "").upper()
    actual_hash = sha256_file(archive).upper()
    if actual_hash != expected_hash:
        raise RuntimeError(f"内置模板哈希不匹配：{actual_hash}")
    with zipfile.ZipFile(archive, "r") as handle:
        entries = handle.infolist()
        expected_entries = int(raw.get("expected_archive_entries", 0) or 0)
        if expected_entries and len(entries) != expected_entries:
            raise RuntimeError(
                f"内置模板文件数量异常：{len(entries)} / {expected_entries}"
            )
        names = set()
        for info in entries:
            name = info.filename.replace("\\", "/")
            folded = name.casefold()
            if folded in names:
                raise RuntimeError(f"内置模板包含重复路径：{name}")
            names.add(folded)
            if name.startswith("/") or ".." in Path(name).parts:
                raise RuntimeError(f"内置模板包含不安全路径：{name}")
    return BuiltinTemplateDescriptor(
        template_id=template_id,
        version=int(raw.get("version", 0) or 0),
        archive_path=archive,
        archive_sha256=actual_hash,
        game=str(raw.get("game") or "kk"),
        unity_version=str(raw.get("unity_version") or ""),
        main_ab=str(raw.get("main_ab") or ""),
        main_data=str(raw.get("main_data") or ""),
        merge_parent=str(raw.get("merge_parent") or ""),
        renderer=str(raw.get("renderer") or ""),
        supported_mod_types=tuple(str(item) for item in raw.get("supported_mod_types", [])),
        component_donor_required_for=tuple(
            str(item) for item in raw.get("component_donor_required_for", [])
        ),
        expected_archive_entries=int(raw.get("expected_archive_entries", 0) or 0),
        expected_bundle_sha256=str(raw.get("expected_bundle_sha256") or "").upper(),
    )


def builtin_template_status() -> dict[str, object]:
    try:
        descriptor = resolve_builtin_template()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "template_id": descriptor.template_id,
        "version": descriptor.version,
        "sha256": descriptor.archive_sha256,
        "unity_version": descriptor.unity_version,
        "path": str(descriptor.archive_path),
    }


def _safe_slug(value: str) -> str:
    text = "".join(ch.lower() if ch.isalnum() else "_" for ch in value).strip("_")
    return text or "mod"


def create_builtin_mod_project(
    root: str | Path,
    *,
    name: str,
    mod_type: str = "accessory",
    blender_path: str = "",
    resource_root: str | Path | None = None,
    status: Callable[[str], None] | None = None,
) -> ModProject:
    descriptor = resolve_builtin_template(resource_root=resource_root)
    if mod_type not in descriptor.supported_mod_types:
        raise ValueError(f"内置模板不支持 Mod 类型：{mod_type}")
    final_root = Path(root).resolve()
    if final_root.exists() and any(final_root.iterdir()):
        raise FileExistsError(f"项目目录不是空目录：{final_root}")
    final_root.parent.mkdir(parents=True, exist_ok=True)
    pending = final_root.parent / f".{final_root.name}.{uuid.uuid4().hex}.pending"
    shutil.rmtree(pending, ignore_errors=True)
    try:
        if status:
            status("正在创建隔离项目工作区...")
        project = create_mod_project(
            pending,
            target_game="kk",
            mod_type=mod_type,
            name=name,
            author="",
            guid=f"onion.pending.{uuid.uuid4().hex[:8]}",
            workflow_mode="bundle_retarget",
        )
        project.manifest.guid = ""
        project.manifest.author = ""
        project.manifest.version = "1.0.0"
        project.blender_path = blender_path
        archive_rel = "Imported/TemplateArchive/template.zip"
        archive_copy = pending / Path(archive_rel)
        archive_copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(descriptor.archive_path, archive_copy)
        if sha256_file(archive_copy).upper() != descriptor.archive_sha256:
            raise RuntimeError("项目内置模板副本哈希不一致。")
        if status:
            status("正在解包并分析内置 Bundle...")
        inspection = import_template_source(project, archive_copy, status=status)
        target = infer_template_contract(
            project,
            bundle_path=inspection.selected_bundle,
            main_data=descriptor.main_data,
        )
        bundle = project.root / Path(project.template_source.bundle_path)
        bundle_hash = sha256_file(bundle).upper()
        if descriptor.expected_bundle_sha256 and bundle_hash != descriptor.expected_bundle_sha256:
            raise RuntimeError(f"内置 Bundle 哈希不匹配：{bundle_hash}")
        project.template_source.source_path = str(
            final_root / Path(archive_rel)
        )
        project.builtin_template = BuiltinTemplateRef(
            template_id=descriptor.template_id,
            version=descriptor.version,
            archive_sha256=descriptor.archive_sha256,
            project_archive=archive_rel,
            imported_root=project.template_source.imported_root,
            bundle_path=project.template_source.bundle_path,
            bundle_sha256=bundle_hash,
            unity_version=descriptor.unity_version,
            main_ab=descriptor.main_ab,
            main_data=target.main_data or descriptor.main_data,
            merge_parent=target.merge_parent or descriptor.merge_parent,
            renderer_path=descriptor.renderer,
        )
        slug = _safe_slug(name)
        output_main_ab = f"chara/onion/{slug}_{project.project_id[:8]}.unity3d"
        project.build_options["bundle_retarget_output_main_ab"] = output_main_ab
        project.build_options["component_donor_required"] = (
            mod_type in descriptor.component_donor_required_for
        )
        project.workflow.current_step = (
            "component_donor"
            if project.build_options["component_donor_required"]
            else "model_import"
        )
        save_mod_project(project)
        if final_root.exists():
            final_root.rmdir()
        os.replace(pending, final_root)
        return load_mod_project(final_root)
    except Exception:
        shutil.rmtree(pending, ignore_errors=True)
        raise


def builtin_project_sources_unchanged(project: ModProject) -> None:
    ref = project.builtin_template
    if not ref.template_id:
        raise ValueError("项目没有内置模板记录。")
    archive = project.owned_path(ref.project_archive)
    bundle = project.owned_path(ref.bundle_path)
    if sha256_file(archive).upper() != ref.archive_sha256.upper():
        raise RuntimeError("项目内置模板压缩包已发生变化。")
    if sha256_file(bundle).upper() != ref.bundle_sha256.upper():
        raise RuntimeError("项目内置模板 Bundle 已发生变化。")
