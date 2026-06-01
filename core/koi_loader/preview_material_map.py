from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple


_TEXTURE_PRIORITY = {
    "_MainTex": 100,
    "_DetailMask": 92,
    "_ColorMask": 88,
    "_LineMask": 72,
    "_AlphaMask": 68,
    "_liquidmask": 55,
    "_NormalMap": 30,
    "_AnotherRamp": 20,
    "_Texture2": 15,
    "_Texture3": 14,
}

_TOKEN_STOPWORDS = {
    "a",
    "b",
    "c",
    "cm",
    "cf",
    "co",
    "d",
    "f",
    "low",
    "m",
    "n",
    "o",
    "p",
    "top",
    "bot",
    "bottom",
}

_TOKEN_ALIASES = {
    "babydoll": {"babydoll01"},
    "gymteacher": {"teachergym"},
    "heteahcer": {"heteacher"},
    "jacket01": {"jacket"},
    "jaji": {"jaji01"},
    "jaji01": {"jaji"},
    "jtank": {"jtanktop"},
    "jtanktop": {"jtank"},
    "kyuudou": {"kyuudougi"},
    "kyuudougi": {"kyuudou"},
    "kyuudoumn": {"kyuudougimn"},
    "kyuudougimn": {"kyuudoumn"},
    "onpi": {"whiteonep"},
    "pajama": {"pajama01"},
    "pajama01": {"pajama"},
    "saropeth": {"saropet"},
    "teachergym": {"gymteacher"},
    "tsyats": {"tsyatu", "tsyatu01"},
    "tsyatu": {"tsyats", "tsyatu01"},
    "tsyatu01": {"tsyatu", "tsyats"},
    "whiteonep": {"onpi"},
}

_ALIAS_NOTE = "Alias matching covers observed KK clothes naming variants such as tsyats/tsyatu, onpi/whiteOneP, and kyuudou/kyuudougi."


@dataclass
class PreviewTextureCandidate:
    property_name: str
    texture_path_id: int = 0
    texture_name: str = ""
    texture_type: str = ""
    texture_container: str = ""
    preview_role: str = ""
    score: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreviewMaterialCandidate:
    material_name: str
    material_file_name: str = ""
    score: float = 0.0
    match_method: str = ""
    shader_keywords: str = ""
    texture_candidates: List[PreviewTextureCandidate] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["texture_candidates"] = [item.to_dict() for item in self.texture_candidates]
        return data


@dataclass
class PreviewRendererMaterialEntry:
    component_file_name: str
    renderer_path_id: int
    renderer_role: str = ""
    game_object_name: str = ""
    game_object_file: str = ""
    mesh_name: str = ""
    mesh_path_id: int = 0
    mesh_container: str = ""
    color_flags: Tuple[int, int, int] = (0, 0, 0)
    default_colors: List[Dict[str, float]] = field(default_factory=list)
    material_candidates: List[PreviewMaterialCandidate] = field(default_factory=list)
    confidence: str = "low"
    note: str = ""

    def to_dict(self) -> dict:
        data = asdict(self)
        data["color_flags"] = list(self.color_flags)
        data["material_candidates"] = [item.to_dict() for item in self.material_candidates]
        return data


@dataclass
class PreviewMaterialMap:
    schema: str = "onion-koi-preview-material-map-v1"
    source_report: str = ""
    source_dir: str = ""
    dump_dir: str = ""
    entry_count: int = 0
    high_confidence_count: int = 0
    medium_confidence_count: int = 0
    low_confidence_count: int = 0
    material_candidate_count: int = 0
    texture_candidate_count: int = 0
    entries: List[PreviewRendererMaterialEntry] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["entries"] = [item.to_dict() for item in self.entries]
        return data


def build_preview_material_map(report_path: str | Path) -> PreviewMaterialMap:
    path = Path(report_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    result = PreviewMaterialMap(
        source_report=str(path),
        source_dir=str(data.get("source_dir") or ""),
        dump_dir=str(data.get("dump_dir") or ""),
        warnings=list(data.get("warnings") or []),
    )

    components = {str(item.get("file_name") or ""): item for item in data.get("components") or []}
    renderers = list(data.get("dump_skinned_renderers") or [])
    materials = list(data.get("dump_materials") or [])
    renderer_bridges = list(data.get("dump_renderer_bridges") or [])
    if not renderer_bridges:
        renderer_bridges = _fallback_renderer_bridges(renderers)
    material_by_name = {_norm_name(item.get("name")): item for item in materials if item.get("name")}

    entries: List[PreviewRendererMaterialEntry] = []
    for bridge in renderer_bridges:
        component = components.get(str(bridge.get("component_file_name") or ""), {})
        role = str(bridge.get("role") or "")
        game_object_name = str(bridge.get("game_object_name") or "")
        renderer = _best_renderer_for_game_object(game_object_name, renderers)
        material_candidates = _material_candidates_for(game_object_name, renderer, material_by_name, materials)
        confidence = _confidence(renderer, material_candidates)
        entry = PreviewRendererMaterialEntry(
            component_file_name=str(bridge.get("component_file_name") or ""),
            renderer_path_id=int(bridge.get("renderer_path_id") or 0),
            renderer_role=role,
            game_object_name=game_object_name,
            game_object_file=str(bridge.get("game_object_file") or ""),
            mesh_name=str(renderer.get("mesh_name") or "") if renderer else "",
            mesh_path_id=int(renderer.get("mesh_path_id") or 0) if renderer else 0,
            mesh_container=str(renderer.get("mesh_container") or "") if renderer else "",
            color_flags=_color_flags_for_role(component, role),
            default_colors=list(component.get("default_main_colors") or []),
            material_candidates=material_candidates,
            confidence=confidence,
            note=_entry_note(renderer, material_candidates),
        )
        entries.append(entry)

    result.entries = entries
    result.entry_count = len(entries)
    counts = Counter(entry.confidence for entry in entries)
    result.high_confidence_count = counts.get("high", 0)
    result.medium_confidence_count = counts.get("medium", 0)
    result.low_confidence_count = counts.get("low", 0)
    result.material_candidate_count = sum(len(entry.material_candidates) for entry in entries)
    result.texture_candidate_count = sum(
        len(material.texture_candidates) for entry in entries for material in entry.material_candidates
    )
    if not entries:
        result.warnings.append("No renderer entries were produced from the source report.")
    return result


def preview_material_map_to_json(material_map: PreviewMaterialMap) -> str:
    return json.dumps(material_map.to_dict(), ensure_ascii=False, indent=2)


def preview_material_map_to_text(material_map: PreviewMaterialMap) -> str:
    lines: List[str] = []
    lines.append("# Preview Material Map")
    lines.append("")
    lines.append(f"Source report: {material_map.source_report}")
    lines.append(f"Source dir: {material_map.source_dir}")
    lines.append(f"Dump dir: {material_map.dump_dir}")
    lines.append(
        f"Entries: {material_map.entry_count}, high={material_map.high_confidence_count}, "
        f"medium={material_map.medium_confidence_count}, low={material_map.low_confidence_count}"
    )
    lines.append(f"Material candidates: {material_map.material_candidate_count}, texture candidates: {material_map.texture_candidate_count}")
    lines.append(f"Alias policy: {_ALIAS_NOTE}")
    lines.append("")
    lines.append("## Entries")
    for entry in material_map.entries[:120]:
        lines.append(f"### {entry.game_object_name or entry.renderer_path_id}")
        lines.append(f"- Component: {entry.component_file_name}")
        lines.append(f"- Renderer: {entry.renderer_path_id} ({entry.renderer_role})")
        lines.append(f"- Mesh: {entry.mesh_name or '?'}")
        lines.append(f"- Color flags: {entry.color_flags}")
        lines.append(f"- Confidence: {entry.confidence}")
        for material in entry.material_candidates[:3]:
            lines.append(f"- Material: {material.material_name} | score={material.score:.1f} | {material.match_method}")
            best_textures = [tex for tex in material.texture_candidates if tex.texture_name][:5]
            if best_textures:
                lines.append(
                    "  Textures: "
                    + ", ".join(f"{tex.property_name}={tex.texture_name}" for tex in best_textures)
                )
        if entry.note:
            lines.append(f"- Note: {entry.note}")
        lines.append("")
    if len(material_map.entries) > 120:
        lines.append(f"... {len(material_map.entries) - 120} more entries omitted.")
    if material_map.warnings:
        lines.append("")
        lines.append("## Warnings")
        for warning in material_map.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines) + "\n"


def save_preview_material_map(material_map: PreviewMaterialMap, output: str | Path) -> Path:
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".json":
        path.write_text(preview_material_map_to_json(material_map), encoding="utf-8")
        path.with_suffix(".md").write_text(preview_material_map_to_text(material_map), encoding="utf-8")
    else:
        path.write_text(preview_material_map_to_text(material_map), encoding="utf-8")
        path.with_suffix(".json").write_text(preview_material_map_to_json(material_map), encoding="utf-8")
    return path


def _fallback_renderer_bridges(renderers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    bridges: List[Dict[str, Any]] = []
    for renderer in renderers:
        mesh_name = str(renderer.get("mesh_name") or "")
        if not mesh_name:
            continue
        bridges.append(
            {
                "component_file_name": "",
                "renderer_path_id": renderer.get("path_id") or renderer.get("renderer_path_id") or 0,
                "role": "renderer",
                "game_object_name": mesh_name,
                "game_object_file": str(renderer.get("file_name") or ""),
            }
        )
    return bridges


def _best_renderer_for_game_object(game_object_name: str, renderers: List[Dict[str, Any]]) -> Dict[str, Any] | None:
    if not game_object_name:
        return None
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for renderer in renderers:
        mesh_name = str(renderer.get("mesh_name") or "")
        score = _name_similarity_score(game_object_name, mesh_name)
        if score > 0:
            scored.append((score, renderer))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], str(item[1].get("mesh_name") or "")))
    return scored[0][1]


def _material_candidates_for(
    game_object_name: str,
    renderer: Dict[str, Any] | None,
    material_by_name: Dict[str, Dict[str, Any]],
    materials: List[Dict[str, Any]],
) -> List[PreviewMaterialCandidate]:
    mesh_name = str(renderer.get("mesh_name") or "") if renderer else ""
    names = [game_object_name, mesh_name]
    candidates: Dict[str, PreviewMaterialCandidate] = {}

    for material in materials:
        material_name = str(material.get("name") or "")
        score = max(_material_name_score(name, material_name) for name in names if name)
        if score <= 0:
            continue
        candidate = _build_material_candidate(material, score, "name_tokens")
        candidates[_norm_name(material_name)] = candidate

    # Add direct cf_m/cm_m material names from mesh tokens when they exist.
    for name in names:
        for key in _direct_material_keys(name):
            material = material_by_name.get(key)
            if not material:
                continue
            candidates[key] = _build_material_candidate(material, 120.0, "direct_name")
        for key in _alias_material_keys(name):
            material = material_by_name.get(key)
            if not material or key in candidates:
                continue
            candidates[key] = _build_material_candidate(material, 108.0, "alias_name")

    return sorted(candidates.values(), key=lambda item: (-item.score, item.material_name))[:5]


def _build_material_candidate(material: Dict[str, Any], score: float, method: str) -> PreviewMaterialCandidate:
    textures = [_texture_candidate(slot) for slot in material.get("texture_slots") or []]
    textures.sort(key=lambda item: (-item.score, item.property_name, item.texture_name))
    return PreviewMaterialCandidate(
        material_name=str(material.get("name") or ""),
        material_file_name=str(material.get("file_name") or ""),
        score=score,
        match_method=method,
        shader_keywords=str(material.get("shader_keywords") or ""),
        texture_candidates=textures,
    )


def _texture_candidate(slot: Dict[str, Any]) -> PreviewTextureCandidate:
    prop = str(slot.get("property_name") or "")
    return PreviewTextureCandidate(
        property_name=prop,
        texture_path_id=int(slot.get("texture_path_id") or 0),
        texture_name=str(slot.get("texture_name") or ""),
        texture_type=str(slot.get("texture_type") or ""),
        texture_container=str(slot.get("texture_container") or ""),
        preview_role=_texture_role(prop),
        score=float(_TEXTURE_PRIORITY.get(prop, 10)),
    )


def _color_flags_for_role(component: Dict[str, Any], role: str) -> Tuple[int, int, int]:
    key = "use_color_alpha" if role == "alpha" else "use_color_normal"
    values = list(component.get(key) or [])
    values = (values + [0, 0, 0])[:3]
    return int(values[0]), int(values[1]), int(values[2])


def _confidence(renderer: Dict[str, Any] | None, materials: List[PreviewMaterialCandidate]) -> str:
    if renderer and materials and materials[0].score >= 100:
        return "high"
    if renderer and materials:
        return "medium"
    return "low"


def _entry_note(renderer: Dict[str, Any] | None, materials: List[PreviewMaterialCandidate]) -> str:
    if not renderer:
        return "No mesh renderer candidate matched by name."
    if not materials:
        return "Mesh matched, but no material candidate matched by name."
    return ""


def _texture_role(property_name: str) -> str:
    if property_name in {"_MainTex", "_DetailMask", "_ColorMask"}:
        return "diffuse_candidate"
    if property_name == "_NormalMap":
        return "normal"
    if property_name == "_LineMask":
        return "line"
    if property_name == "_AlphaMask":
        return "alpha"
    if property_name == "_liquidmask":
        return "liquid_mask"
    if property_name == "_AnotherRamp":
        return "ramp"
    return "aux"


def _direct_material_keys(name: str) -> List[str]:
    norm = _norm_name(name)
    if not norm:
        return []
    stripped = re.sub(r"^(p_)?(cf_|cm_)?o_", "", norm)
    keys = [f"cf_m_{stripped}", f"cm_m_{stripped}"]
    if stripped.startswith("top_"):
        keys.append("cf_m_" + stripped)
    return [_norm_name(key) for key in keys]


def _alias_material_keys(name: str) -> List[str]:
    stripped = _strip_prefixes(_norm_name(name))
    if not stripped:
        return []
    aliases = _alias_name_variants(stripped)
    keys: List[str] = []
    for alias in aliases:
        keys.extend((f"cf_m_{alias}", f"cm_m_{alias}"))
        if alias.startswith("top_"):
            keys.append(f"cf_m_{alias}")
    return [_norm_name(key) for key in keys]


def _material_name_score(source_name: str, material_name: str) -> float:
    source_tokens = _tokens(source_name)
    material_tokens = _tokens(material_name)
    if not source_tokens or not material_tokens:
        return 0.0
    overlap = source_tokens & material_tokens
    if not overlap:
        return 0.0
    score = 45.0 + len(overlap) * 12.0
    source_norm = _norm_name(source_name)
    material_norm = _norm_name(material_name)
    if source_norm and source_norm in material_norm:
        score += 30.0
    return score


def _name_similarity_score(left: str, right: str) -> float:
    left_norm = _norm_name(left)
    right_norm = _norm_name(right)
    if not left_norm or not right_norm:
        return 0.0
    if left_norm == right_norm:
        return 120.0
    left_stripped = _strip_prefixes(left_norm)
    right_stripped = _strip_prefixes(right_norm)
    if left_stripped == right_stripped:
        return 112.0
    if left_stripped and (left_stripped in right_stripped or right_stripped in left_stripped):
        return 86.0
    overlap = _tokens(left_norm) & _tokens(right_norm)
    return 40.0 + len(overlap) * 10.0 if overlap else 0.0


def _tokens(value: str) -> set[str]:
    base_tokens = {
        part
        for part in re.split(r"[^a-z0-9]+", _strip_prefixes(_norm_name(value)))
        if len(part) > 1 and part not in _TOKEN_STOPWORDS
    }
    expanded = set(base_tokens)
    for token in base_tokens:
        expanded.update(_TOKEN_ALIASES.get(token, set()))
    return expanded


def _alias_name_variants(name: str) -> List[str]:
    variants = {name}
    parts = [part for part in name.split("_") if part]
    for index, part in enumerate(parts):
        for alias in _TOKEN_ALIASES.get(part, set()):
            copied = list(parts)
            copied[index] = alias
            variants.add("_".join(copied))
    if name.endswith("h"):
        variants.add(name[:-1])
    return sorted(variants - {name})



def _strip_prefixes(value: str) -> str:
    return re.sub(r"^(p_)?(cf_|cm_)?(o_|m_|n_)+", "", value)


def _norm_name(value: Any) -> str:
    return re.sub(r"\s+#\d+$", "", str(value or "").strip().lower())
