from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


@dataclass(frozen=True)
class PreviewMaterialCandidate:
    material_name: str = ""
    material_file_name: str = ""
    score: float = 0.0
    match_method: str = ""
    shader_keywords: str = ""
    texture_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class PreviewMaterialMapEntry:
    source_path: str = ""
    game_object_name: str = ""
    game_object_file: str = ""
    mesh_name: str = ""
    mesh_path_id: int = 0
    mesh_container: str = ""
    confidence: str = ""
    root_bone_path_id: int = 0
    bone_count: int = 0
    material_candidates: tuple[PreviewMaterialCandidate, ...] = ()


@dataclass
class PreviewMaterialMapIndex:
    entries_by_mesh_path_id: dict[int, list[PreviewMaterialMapEntry]] = field(default_factory=dict)
    entries_by_mesh_name: dict[str, list[PreviewMaterialMapEntry]] = field(default_factory=dict)

    def find(self, *, mesh_path_id: int | str | None = None, mesh_name: str = "") -> PreviewMaterialMapEntry | None:
        path_id = _safe_int(mesh_path_id)
        if path_id:
            rows = self.entries_by_mesh_path_id.get(path_id) or []
            if rows:
                return _merged_entry(rows)
        key = _norm(mesh_name)
        if key:
            rows = self.entries_by_mesh_name.get(key) or []
            if rows:
                return _merged_entry(rows)
        return None


def load_preview_material_map_index(paths: Iterable[str | Path]) -> PreviewMaterialMapIndex:
    index = PreviewMaterialMapIndex()
    for path in paths:
        file_path = Path(path)
        if not file_path.exists() or not file_path.is_file():
            continue
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for raw in data.get("entries") or []:
            if not isinstance(raw, dict):
                continue
            entry = _entry_from_dict(raw, file_path)
            if entry.mesh_path_id:
                index.entries_by_mesh_path_id.setdefault(entry.mesh_path_id, []).append(entry)
            if entry.mesh_name:
                index.entries_by_mesh_name.setdefault(_norm(entry.mesh_name), []).append(entry)
    return index


def describe_material_entry(entry: PreviewMaterialMapEntry | None) -> str:
    if entry is None:
        return ""
    chunks = []
    if entry.game_object_name:
        chunks.append(f"renderer={entry.game_object_name}")
    if entry.game_object_file:
        chunks.append(f"file={Path(entry.game_object_file).name}")
    if entry.confidence:
        chunks.append(f"confidence={entry.confidence}")
    if entry.bone_count:
        chunks.append(f"bones={entry.bone_count}")
    if entry.root_bone_path_id:
        chunks.append(f"root={entry.root_bone_path_id}")
    materials = [item.material_name for item in entry.material_candidates if item.material_name]
    if materials:
        chunks.append("materials=" + ",".join(materials[:3]))
    textures = []
    for material in entry.material_candidates:
        textures.extend(name for name in material.texture_names if name)
    if textures:
        chunks.append("textures=" + ",".join(textures[:5]))
    return " | ".join(chunks)


def _entry_from_dict(data: dict[str, Any], source_path: Path) -> PreviewMaterialMapEntry:
    return PreviewMaterialMapEntry(
        source_path=str(source_path),
        game_object_name=str(data.get("game_object_name") or ""),
        game_object_file=str(data.get("game_object_file") or ""),
        mesh_name=str(data.get("mesh_name") or ""),
        mesh_path_id=_safe_int(data.get("mesh_path_id")),
        mesh_container=str(data.get("mesh_container") or ""),
        confidence=str(data.get("confidence") or ""),
        root_bone_path_id=_safe_int(data.get("root_bone_path_id")),
        bone_count=_safe_int(data.get("bone_count")),
        material_candidates=tuple(_material_from_dict(item) for item in data.get("material_candidates") or [] if isinstance(item, dict)),
    )


def load_renderer_report_index(paths: Iterable[str | Path]) -> PreviewMaterialMapIndex:
    index = PreviewMaterialMapIndex()
    for path in paths:
        file_path = Path(path)
        if not file_path.exists() or not file_path.is_file():
            continue
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for raw in data.get("dump_skinned_renderers") or []:
            if not isinstance(raw, dict):
                continue
            entry = PreviewMaterialMapEntry(
                source_path=str(file_path),
                game_object_file=str(raw.get("file_name") or ""),
                mesh_name=str(raw.get("mesh_name") or ""),
                mesh_path_id=_safe_int(raw.get("mesh_path_id")),
                mesh_container=str(raw.get("mesh_container") or ""),
                root_bone_path_id=_safe_int(raw.get("root_bone_path_id")),
                bone_count=_safe_int(raw.get("bone_count")),
            )
            if entry.mesh_path_id:
                index.entries_by_mesh_path_id.setdefault(entry.mesh_path_id, []).append(entry)
            if entry.mesh_name:
                index.entries_by_mesh_name.setdefault(_norm(entry.mesh_name), []).append(entry)
    return index


def merge_material_map_indexes(*indexes: PreviewMaterialMapIndex) -> PreviewMaterialMapIndex:
    merged = PreviewMaterialMapIndex()
    for index in indexes:
        for key, rows in index.entries_by_mesh_path_id.items():
            merged.entries_by_mesh_path_id.setdefault(key, []).extend(rows)
        for key, rows in index.entries_by_mesh_name.items():
            merged.entries_by_mesh_name.setdefault(key, []).extend(rows)
    return merged


def _material_from_dict(data: dict[str, Any]) -> PreviewMaterialCandidate:
    texture_names = []
    for item in data.get("texture_candidates") or []:
        if isinstance(item, dict) and item.get("texture_name"):
            texture_names.append(str(item.get("texture_name")))
    return PreviewMaterialCandidate(
        material_name=str(data.get("material_name") or ""),
        material_file_name=str(data.get("material_file_name") or ""),
        score=float(data.get("score") or 0.0),
        match_method=str(data.get("match_method") or ""),
        shader_keywords=str(data.get("shader_keywords") or ""),
        texture_names=tuple(texture_names),
    )


def _best_entry(rows: list[PreviewMaterialMapEntry]) -> PreviewMaterialMapEntry:
    confidence_rank = {"high": 3, "medium": 2, "low": 1}
    return sorted(
        rows,
        key=lambda item: (
            confidence_rank.get(item.confidence, 0),
            len(item.material_candidates),
            item.mesh_name,
        ),
        reverse=True,
    )[0]


def _merged_entry(rows: list[PreviewMaterialMapEntry]) -> PreviewMaterialMapEntry:
    best = _best_entry(rows)
    root_bone_path_id = best.root_bone_path_id or next((item.root_bone_path_id for item in rows if item.root_bone_path_id), 0)
    bone_count = best.bone_count or next((item.bone_count for item in rows if item.bone_count), 0)
    material_candidates = list(best.material_candidates)
    seen_materials = {item.material_name for item in material_candidates}
    for item in rows:
        for material in item.material_candidates:
            if material.material_name in seen_materials:
                continue
            material_candidates.append(material)
            seen_materials.add(material.material_name)
    return PreviewMaterialMapEntry(
        source_path=best.source_path,
        game_object_name=best.game_object_name,
        game_object_file=best.game_object_file,
        mesh_name=best.mesh_name,
        mesh_path_id=best.mesh_path_id,
        mesh_container=best.mesh_container,
        confidence=best.confidence,
        root_bone_path_id=root_bone_path_id,
        bone_count=bone_count,
        material_candidates=tuple(material_candidates),
    )


def _safe_int(value: Any) -> int:
    try:
        return int(str(value or "").strip())
    except Exception:
        return 0


def _norm(value: str) -> str:
    return "".join(ch.lower() for ch in str(value or "") if ch.isalnum())
