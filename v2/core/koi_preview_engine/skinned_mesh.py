from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .unity_transform import (
    UnityDumpIndex,
    extract_indented_block,
    load_unity_dump_index,
    parse_dump_object_id,
    parse_path_ids,
    parse_vector_block,
)


@dataclass
class SkinnedMeshRendererInfo:
    path_id: int
    game_object_path_id: int = 0
    mesh_path_id: int = 0
    root_bone_path_id: int = 0
    bone_path_ids: list[int] = field(default_factory=list)
    material_path_ids: list[int] = field(default_factory=list)
    aabb_center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    aabb_extent: tuple[float, float, float] = (0.0, 0.0, 0.0)
    source_path: str = ""


@dataclass
class RendererDiagnostic:
    renderer: SkinnedMeshRendererInfo
    game_object_name: str = ""
    root_bone_name: str = ""
    bone_names: list[str] = field(default_factory=list)


def parse_skinned_mesh_renderer_file(path: str | Path) -> SkinnedMeshRendererInfo:
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8", errors="replace")
    path_ids = parse_path_ids(text)
    return SkinnedMeshRendererInfo(
        path_id=parse_dump_object_id(file_path),
        game_object_path_id=path_ids[0] if path_ids else 0,
        material_path_ids=_section_path_ids(text, "vector m_Materials"),
        mesh_path_id=_first_after_marker(text, "PPtr<Mesh> m_Mesh"),
        bone_path_ids=_section_path_ids(text, "vector m_Bones"),
        root_bone_path_id=_first_after_marker(text, "PPtr<Transform> m_RootBone"),
        aabb_center=parse_vector_block(text, "Vector3f m_Center", axes="xyz"),  # type: ignore[arg-type]
        aabb_extent=parse_vector_block(text, "Vector3f m_Extent", axes="xyz"),  # type: ignore[arg-type]
        source_path=str(file_path),
    )


def build_renderer_diagnostic(renderer: SkinnedMeshRendererInfo, index: UnityDumpIndex) -> RendererDiagnostic:
    game_object = index.game_objects.get(renderer.game_object_path_id)
    return RendererDiagnostic(
        renderer=renderer,
        game_object_name=game_object.name if game_object else "",
        root_bone_name=index.name_for_transform(renderer.root_bone_path_id),
        bone_names=[name for name in (index.name_for_transform(path_id) for path_id in renderer.bone_path_ids) if name],
    )


def scan_skinned_mesh_renderers(root: str | Path, *, name_contains: str = "", limit: int = 50) -> list[RendererDiagnostic]:
    dump_root = Path(root)
    index = load_unity_dump_index(dump_root)
    out: list[RendererDiagnostic] = []
    needle = name_contains.lower()
    for path in sorted((dump_root / "SkinnedMeshRenderer").glob("*.txt")):
        renderer = parse_skinned_mesh_renderer_file(path)
        diagnostic = build_renderer_diagnostic(renderer, index)
        hay = f"{diagnostic.game_object_name} {diagnostic.root_bone_name} {' '.join(diagnostic.bone_names[:12])}".lower()
        if needle and needle not in hay:
            continue
        out.append(diagnostic)
        if limit and len(out) >= limit:
            break
    return out


def find_renderers_by_mesh_path_id(root: str | Path, mesh_path_id: int | str, *, limit: int = 20) -> list[RendererDiagnostic]:
    dump_root = Path(root)
    target = _safe_int(mesh_path_id)
    if not target:
        return []
    index = load_unity_dump_index(dump_root)
    out: list[RendererDiagnostic] = []
    for path in sorted((dump_root / "SkinnedMeshRenderer").glob("*.txt")):
        renderer = parse_skinned_mesh_renderer_file(path)
        if renderer.mesh_path_id != target:
            continue
        out.append(build_renderer_diagnostic(renderer, index))
        if limit and len(out) >= limit:
            break
    return out


def _section_path_ids(text: str, marker: str) -> list[int]:
    return parse_path_ids(extract_indented_block(text, marker))


def _first_after_marker(text: str, marker: str) -> int:
    ids = parse_path_ids(extract_indented_block(text, marker))
    return ids[0] if ids else 0


def _safe_int(value: int | str) -> int:
    try:
        return int(str(value or "").strip())
    except Exception:
        return 0
