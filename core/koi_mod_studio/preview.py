from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Event
from typing import Callable

from core.koi_loader.asset_exporter import _safe_filename, _save_mesh_obj, _unique_path
from core.koi_loader.unity_asset_reader import _safe_obj_name, _safe_type_name

from .project import ModProject


@dataclass
class BundlePreviewResult:
    source_path: str
    output_dir: str
    object_count: int = 0
    mesh_count: int = 0
    exported_count: int = 0
    obj_paths: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cached: bool = False
    root_name: str = ""
    renderer_count: int = 0

    @property
    def ok(self) -> bool:
        return bool(self.obj_paths) and not self.errors

    def to_dict(self) -> dict:
        return asdict(self)


def _safe_imported_bundle(
    project: ModProject, bundle_path: str | Path
) -> tuple[Path, str]:
    source = Path(bundle_path).resolve()
    imported = (project.root / "Imported").resolve()
    try:
        imported_relative = source.relative_to(imported)
    except ValueError as exc:
        raise ValueError(
            "只能预览当前项目 Imported 目录中的 Bundle 安全副本。"
        ) from exc
    relative = (Path("Imported") / imported_relative).as_posix()
    checked = project.owned_path(relative)
    if not checked.is_file():
        raise FileNotFoundError(f"Bundle 不存在：{checked}")
    return checked, relative


def export_imported_bundle_preview(
    project: ModProject,
    bundle_path: str | Path,
    *,
    max_meshes: int = 64,
    status: Callable[[str], None] | None = None,
    cancel_event: Event | None = None,
    root_name: str = "",
) -> BundlePreviewResult:
    """Read an Imported Bundle and export derived OBJ files for Scene preview.

    The Bundle is loaded from bytes and never modified. All derived files stay
    under ``Build/PreviewCache`` inside the project workspace.
    """

    source, relative = _safe_imported_bundle(project, bundle_path)
    stat = source.stat()
    signature = hashlib.sha256(
        f"{relative}\0{stat.st_size}\0{stat.st_mtime_ns}\0{root_name}".encode("utf-8")
    ).hexdigest()[:20]
    output_dir = project.owned_path(f"Build/PreviewCache/{signature}")
    report_path = output_dir / "preview.json"

    if report_path.is_file():
        try:
            payload = json.loads(report_path.read_text(encoding="utf-8"))
            cached_paths = [
                str(Path(item))
                for item in payload.get("obj_paths", [])
                if Path(item).is_file()
            ]
            if cached_paths:
                return BundlePreviewResult(
                    source_path=str(source),
                    output_dir=str(output_dir),
                    object_count=int(payload.get("object_count", 0)),
                    mesh_count=int(payload.get("mesh_count", len(cached_paths))),
                    exported_count=len(cached_paths),
                    obj_paths=cached_paths,
                    warnings=[str(item) for item in payload.get("warnings", [])],
                    cached=True,
                    root_name=str(payload.get("root_name") or root_name),
                    renderer_count=int(payload.get("renderer_count", 0)),
                )
        except Exception:
            pass

    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    result = BundlePreviewResult(
        source_path=str(source),
        output_dir=str(output_dir),
        root_name=str(root_name or ""),
    )
    emit = status or (lambda _message: None)

    try:
        import UnityPy  # type: ignore
    except Exception as exc:
        result.errors.append(f"UnityPy 不可用：{exc}")
        return result

    emit(f"正在读取 Bundle：{source.name}")
    try:
        environment = UnityPy.load(source.read_bytes())
        objects = list(getattr(environment, "objects", []) or [])
        result.object_count = len(objects)
    except Exception as exc:
        result.errors.append(f"UnityPy 读取 Bundle 失败：{exc}")
        return result

    mesh_objects = [obj for obj in objects if _safe_type_name(obj) == "Mesh"]
    result.mesh_count = len(mesh_objects)
    if root_name:
        mesh_ids, renderer_count, warning = _mesh_ids_for_game_object(
            objects, root_name
        )
        result.renderer_count = renderer_count
        if warning:
            result.warnings.append(warning)
        if mesh_ids:
            mesh_objects = [
                obj
                for obj in mesh_objects
                if int(getattr(obj, "path_id", 0) or 0) in mesh_ids
            ]
    result.mesh_count = len(mesh_objects)
    if not mesh_objects:
        result.warnings.append("Bundle 中没有可直接预览的 Mesh 对象。")
        return result
    if len(mesh_objects) > max_meshes:
        result.warnings.append(
            f"Bundle 含 {len(mesh_objects)} 个 Mesh，本次只预览前 {max_meshes} 个。"
        )

    for index, obj in enumerate(mesh_objects[:max_meshes], start=1):
        if cancel_event is not None and cancel_event.is_set():
            result.warnings.append("Bundle 预览导出已取消。")
            break
        try:
            data = obj.read()
            name = (
                _safe_obj_name(data)
                or str(getattr(obj, "path_id", ""))
                or f"mesh_{index}"
            )
            emit(f"正在导出 Mesh {index}/{min(len(mesh_objects), max_meshes)}：{name}")
            target = _unique_path(output_dir, f"Mesh_{_safe_filename(name)}", ".obj")
            _save_mesh_obj(data, target)
            if target.is_file() and target.stat().st_size > 0:
                result.obj_paths.append(str(target))
        except Exception as exc:
            result.warnings.append(f"Mesh {index} 导出失败：{exc}")

    result.exported_count = len(result.obj_paths)
    if not result.obj_paths:
        result.errors.append("Bundle 中的 Mesh 均无法导出为 OBJ。")
        return result

    temporary = report_path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(report_path)
    return result


def _mesh_ids_for_game_object(
    objects: list, root_name: str
) -> tuple[set[int], int, str]:
    root_game_object = None
    for obj in objects:
        if _safe_type_name(obj) != "GameObject":
            continue
        try:
            data = obj.read()
            if str(getattr(data, "m_Name", "") or "") == root_name:
                root_game_object = data
                break
        except Exception:
            continue
    if root_game_object is None:
        return set(), 0, f"Bundle 中未找到 MainData GameObject：{root_name}"

    root_transform = None
    for pair in list(getattr(root_game_object, "m_Component", []) or []):
        pointer = getattr(pair, "component", None)
        try:
            if pointer is not None and _safe_type_name(pointer.deref()) == "Transform":
                root_transform = pointer.read()
                break
        except Exception:
            continue
    if root_transform is None:
        return set(), 0, f"MainData 没有可遍历的 Transform：{root_name}"

    mesh_ids: set[int] = set()
    renderer_count = 0
    transforms = [root_transform]
    visited: set[int] = set()
    while transforms:
        transform = transforms.pop()
        try:
            game_pointer = transform.m_GameObject
            game_id = int(getattr(game_pointer, "path_id", 0) or 0)
            if game_id in visited:
                continue
            visited.add(game_id)
            game_object = game_pointer.read()
        except Exception:
            continue
        for pair in list(getattr(game_object, "m_Component", []) or []):
            pointer = getattr(pair, "component", None)
            try:
                if pointer is None or _safe_type_name(pointer.deref()) not in {
                    "SkinnedMeshRenderer",
                    "MeshFilter",
                }:
                    continue
                component = pointer.read()
                mesh_pointer = getattr(component, "m_Mesh", None)
                mesh_id = int(getattr(mesh_pointer, "path_id", 0) or 0)
                if mesh_id:
                    mesh_ids.add(mesh_id)
                    renderer_count += 1
            except Exception:
                continue
        for child_pointer in list(getattr(transform, "m_Children", []) or []):
            try:
                transforms.append(child_pointer.read())
            except Exception:
                continue
    if not mesh_ids:
        return set(), renderer_count, f"MainData 层级没有引用可预览 Mesh：{root_name}"
    return mesh_ids, renderer_count, ""
