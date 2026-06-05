from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class ObjFace:
    indices: Tuple[int, ...]
    texcoord_indices: Tuple[Optional[int], ...] = ()


@dataclass
class ObjMesh:
    path: str
    name: str = ""
    vertices: List[Tuple[float, float, float]] = field(default_factory=list)
    texcoords: List[Tuple[float, float]] = field(default_factory=list)
    faces: List[ObjFace] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    mtllib: str = ""
    material_name: str = ""
    material_texture: str = ""
    material_texture_path: str = ""
    diffuse_color: Optional[Tuple[float, float, float]] = None
    shader_info: dict[str, Any] = field(default_factory=dict)

    @property
    def vertex_count(self) -> int:
        return len(self.vertices)

    @property
    def face_count(self) -> int:
        return len(self.faces)

    @property
    def is_empty(self) -> bool:
        return not self.vertices

    def bounds(self) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
        if not self.vertices:
            return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        xs = [v[0] for v in self.vertices]
        ys = [v[1] for v in self.vertices]
        zs = [v[2] for v in self.vertices]
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def center(self) -> Tuple[float, float, float]:
        lo, hi = self.bounds()
        return ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0)

    def radius(self) -> float:
        if not self.vertices:
            return 1.0
        cx, cy, cz = self.center()
        max_dist = 0.0
        for x, y, z in self.vertices:
            dx = x - cx
            dy = y - cy
            dz = z - cz
            dist = (dx * dx + dy * dy + dz * dz) ** 0.5
            if dist > max_dist:
                max_dist = dist
        return max(max_dist, 1e-6)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "name": self.name,
            "vertex_count": self.vertex_count,
            "face_count": self.face_count,
            "texcoord_count": len(self.texcoords),
            "bounds": self.bounds(),
            "mtllib": self.mtllib,
            "material_name": self.material_name,
            "material_texture": self.material_texture,
            "material_texture_path": self.material_texture_path,
            "diffuse_color": self.diffuse_color,
            "shader_info": dict(self.shader_info),
            "warnings": list(self.warnings),
        }


def _parse_float_triplet(parts: list[str]) -> Optional[Tuple[float, float, float]]:
    if len(parts) < 4:
        return None
    try:
        return (
            max(0.0, min(1.0, float(parts[1]))),
            max(0.0, min(1.0, float(parts[2]))),
            max(0.0, min(1.0, float(parts[3]))),
        )
    except Exception:
        return None


def _resolve_texture_path(obj_path: Path, mtllib: str, texture: str) -> str:
    texture = str(texture or "").strip().strip('"')
    if not texture:
        return ""
    texture_path = Path(texture)
    if texture_path.is_absolute():
        return str(texture_path.resolve()) if texture_path.exists() else ""
    candidates = []
    if mtllib:
        candidates.append((obj_path.parent / mtllib).parent / texture_path)
    candidates.append(obj_path.parent / texture_path)
    for candidate in candidates:
        try:
            if candidate.exists():
                return str(candidate.resolve())
        except Exception:
            continue
    return ""


def _load_first_material(obj_path: Path, mtllib: str, material_name: str = "") -> tuple[Optional[Tuple[float, float, float]], str, str]:
    """Read a tiny subset of MTL: Kd and map_Kd for the active material."""
    if not mtllib:
        return None, "", ""
    mtl_path = (obj_path.parent / mtllib).resolve()
    if not mtl_path.exists():
        return None, "", ""

    current = ""
    chosen_color: Optional[Tuple[float, float, float]] = None
    chosen_texture = ""
    first_color: Optional[Tuple[float, float, float]] = None
    first_texture = ""
    try:
        with mtl_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("newmtl "):
                    current = line.split(None, 1)[1].strip()
                    continue
                parts = line.split()
                if not parts:
                    continue
                if parts[0] == "Kd":
                    color = _parse_float_triplet(parts)
                    if color and first_color is None:
                        first_color = color
                    if color and material_name and current == material_name:
                        chosen_color = color
                elif parts[0] == "map_Kd" and len(parts) >= 2:
                    texture = parts[-1].strip().strip('"')
                    if texture and not first_texture:
                        first_texture = texture
                    if texture and material_name and current == material_name:
                        chosen_texture = texture
    except Exception:
        return None, "", ""

    texture = chosen_texture or first_texture
    return chosen_color or first_color, texture, _resolve_texture_path(obj_path, mtllib, texture)


def _load_kk_shader_sidecar(obj_path: Path, mtllib: str) -> dict[str, Any]:
    candidates = [obj_path.with_suffix(".kkshader.json")]
    if mtllib:
        candidates.append(((obj_path.parent / mtllib).resolve()).with_suffix(".kkshader.json"))
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if candidate.exists() and candidate.is_file():
                data = json.loads(candidate.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
        except Exception:
            continue
    return {}


def _parse_obj_index(token: str, item_count: int) -> int | None:
    if not token:
        return None
    try:
        raw = int(token)
    except ValueError:
        return None
    if raw > 0:
        idx = raw - 1
    else:
        idx = item_count + raw
    if idx < 0 or idx >= item_count:
        return None
    return idx


def _parse_face_token(token: str, vertex_count: int, texcoord_count: int) -> tuple[int | None, int | None]:
    parts = token.split("/")
    vertex_index = _parse_obj_index(parts[0].strip(), vertex_count) if parts else None
    texcoord_index = None
    if len(parts) >= 2 and parts[1].strip():
        texcoord_index = _parse_obj_index(parts[1].strip(), texcoord_count)
    return vertex_index, texcoord_index


def load_obj_mesh(path: str | Path, max_faces: int = 120_000, max_vertices: int = 250_000) -> ObjMesh:
    """Load a Wavefront OBJ mesh for the built-in previewer."""

    obj_path = Path(path)
    mesh = ObjMesh(path=str(obj_path), name=obj_path.stem)
    if not obj_path.exists():
        mesh.warnings.append(f"OBJ does not exist: {obj_path}")
        return mesh

    try:
        with obj_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line_no, line in enumerate(fh, start=1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("mtllib "):
                    mesh.mtllib = line.split(None, 1)[1].strip()
                    continue
                if line.startswith("usemtl "):
                    if not mesh.material_name:
                        mesh.material_name = line.split(None, 1)[1].strip()
                    continue
                if line.startswith("o ") or line.startswith("g "):
                    name = line[2:].strip()
                    if name and not mesh.name:
                        mesh.name = name
                    continue
                if line.startswith("v "):
                    if len(mesh.vertices) >= max_vertices:
                        if not any("Vertex limit reached" in item for item in mesh.warnings):
                            mesh.warnings.append(f"Vertex limit reached: {max_vertices}; remaining vertices skipped.")
                        continue
                    parts = line.split()
                    if len(parts) < 4:
                        mesh.warnings.append(f"Line {line_no}: incomplete vertex row.")
                        continue
                    try:
                        mesh.vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
                    except ValueError:
                        mesh.warnings.append(f"Line {line_no}: invalid vertex coordinates.")
                    continue
                if line.startswith("vt "):
                    parts = line.split()
                    if len(parts) >= 3:
                        try:
                            mesh.texcoords.append((float(parts[1]), float(parts[2])))
                        except ValueError:
                            mesh.warnings.append(f"Line {line_no}: invalid UV coordinates.")
                    continue
                if line.startswith("f "):
                    if len(mesh.faces) >= max_faces:
                        if not any("Face limit reached" in item for item in mesh.warnings):
                            mesh.warnings.append(f"Face limit reached: {max_faces}; remaining faces skipped.")
                        continue
                    tokens = line.split()[1:]
                    indices = []
                    texcoord_indices = []
                    for token in tokens:
                        vertex_index, texcoord_index = _parse_face_token(token, len(mesh.vertices), len(mesh.texcoords))
                        if vertex_index is not None:
                            indices.append(vertex_index)
                            texcoord_indices.append(texcoord_index)
                    if len(indices) >= 3:
                        mesh.faces.append(ObjFace(indices=tuple(indices), texcoord_indices=tuple(texcoord_indices)))
                    continue
    except Exception as exc:
        mesh.warnings.append(f"Failed to read OBJ: {exc}")

    if mesh.mtllib:
        color, texture, texture_path = _load_first_material(obj_path, mesh.mtllib, mesh.material_name)
        if color:
            mesh.diffuse_color = color
        if texture:
            mesh.material_texture = texture
        if texture_path:
            mesh.material_texture_path = texture_path
        mesh.shader_info = _load_kk_shader_sidecar(obj_path, mesh.mtllib)
    if not mesh.vertices:
        mesh.warnings.append("OBJ contains no readable vertices.")
    if not mesh.faces:
        mesh.warnings.append("OBJ contains no readable faces; preview may only show a point outline.")
    return mesh


def obj_mesh_summary_text(mesh: ObjMesh) -> str:
    lo, hi = mesh.bounds()
    lines = [
        "OBJ preview mesh",
        f"File: {mesh.path}",
        f"Name: {mesh.name or '-'}",
        f"Vertices: {mesh.vertex_count}",
        f"Faces: {mesh.face_count}",
        f"UV: {len(mesh.texcoords)}",
        f"Bounds: X {lo[0]:.4f} ~ {hi[0]:.4f} | Y {lo[1]:.4f} ~ {hi[1]:.4f} | Z {lo[2]:.4f} ~ {hi[2]:.4f}",
    ]
    if mesh.material_name or mesh.mtllib:
        lines.extend(
            [
                f"Material: {mesh.material_name or '-'}",
                f"MTL: {mesh.mtllib or '-'}",
                f"Texture: {mesh.material_texture or '-'}",
                f"Texture path: {mesh.material_texture_path or '-'}",
            ]
        )
    if mesh.shader_info:
        lines.append(f"Shader: {mesh.shader_info.get('shader_name') or '-'}")
    if mesh.warnings:
        lines.append("")
        lines.append("Warnings:")
        lines.extend(f"- {item}" for item in mesh.warnings[:20])
    return "\n".join(lines)
