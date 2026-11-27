from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Tuple


@dataclass
class ClothesColor:
    r: float = 0.0
    g: float = 0.0
    b: float = 0.0
    a: float = 1.0

    @classmethod
    def from_dict(cls, value: Any) -> "ClothesColor":
        data = value if isinstance(value, dict) else {}
        return cls(
            r=float(data.get("r") or 0.0),
            g=float(data.get("g") or 0.0),
            b=float(data.get("b") or 0.0),
            a=float(data.get("a") if data.get("a") is not None else 1.0),
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ChaClothesComponentInfo:
    file_name: str
    path_id: int = 0
    game_object_path_id: int = 0
    normal_renderer_counts: Tuple[int, int] = (0, 0)
    alpha_renderer_counts: Tuple[int, int] = (0, 0)
    normal_renderer_path_ids: List[int] = field(default_factory=list)
    alpha_renderer_path_ids: List[int] = field(default_factory=list)
    accessory_renderer_path_id: int = 0
    emblem_renderer_path_ids: List[int] = field(default_factory=list)
    use_color_normal: Tuple[int, int, int] = (0, 0, 0)
    use_color_alpha: Tuple[int, int, int] = (0, 0, 0)
    default_main_colors: List[ClothesColor] = field(default_factory=list)
    default_accessory_color: ClothesColor = field(default_factory=ClothesColor)
    option_counts: Tuple[int, int] = (0, 0)
    use_options: Tuple[int, int] = (0, 0)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["default_main_colors"] = [color.to_dict() for color in self.default_main_colors]
        data["default_accessory_color"] = self.default_accessory_color.to_dict()
        return data


@dataclass
class DynamicBoneInfo:
    file_name: str
    path_id: int = 0
    root_path_id: int = 0
    update_rate: float = 0.0
    damping: float = 0.0
    elasticity: float = 0.0
    stiffness: float = 0.0
    inert: float = 0.0
    radius: float = 0.0
    collider_count: int = 0
    nonzero_collider_count: int = 0
    exclusion_count: int = 0
    not_roll_count: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class NormalDataInfo:
    file_name: str
    name: str = ""
    object_count: int = 0
    normal_min_total: int = 0
    normal_max_total: int = 0
    object_names: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class XmlPathIdHit:
    path_id: int
    name: str = ""
    type: str = ""
    container: str = ""
    source: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DumpTextureSlotInfo:
    property_name: str
    texture_path_id: int = 0
    texture_name: str = ""
    texture_type: str = ""
    texture_container: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DumpMaterialInfo:
    file_name: str
    name: str = ""
    shader_path_id: int = 0
    shader_keywords: str = ""
    texture_slots: List[DumpTextureSlotInfo] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["texture_slots"] = [slot.to_dict() for slot in self.texture_slots]
        return data


@dataclass
class DumpSkinnedRendererInfo:
    file_name: str
    game_object_path_id: int = 0
    mesh_path_id: int = 0
    mesh_name: str = ""
    mesh_container: str = ""
    material_path_ids: List[int] = field(default_factory=list)
    root_bone_path_id: int = 0
    bone_count: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DumpRendererBridgeInfo:
    renderer_path_id: int
    component_file_name: str = ""
    role: str = ""
    game_object_file: str = ""
    game_object_name: str = ""
    component_path_ids: List[int] = field(default_factory=list)
    mesh_candidate_names: List[str] = field(default_factory=list)
    mesh_candidate_path_ids: List[int] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ClothesComponentDirectoryReport:
    source_dir: str
    mono_behaviour_dir: str = ""
    mesh_count: int = 0
    texture_count: int = 0
    shader_count: int = 0
    mono_json_count: int = 0
    cha_clothes_count: int = 0
    dynamic_bone_count: int = 0
    normal_data_count: int = 0
    other_mono_count: int = 0
    renderer_reference_count: int = 0
    alpha_renderer_reference_count: int = 0
    emblem_renderer_reference_count: int = 0
    accessory_renderer_reference_count: int = 0
    option_object_reference_count: int = 0
    xml_index_path: str = ""
    xml_asset_count: int = 0
    xml_path_id_hit_count: int = 0
    xml_path_id_missing_count: int = 0
    xml_hit_type_counts: Dict[str, int] = field(default_factory=dict)
    xml_hits: List[XmlPathIdHit] = field(default_factory=list)
    xml_missing_path_ids: List[int] = field(default_factory=list)
    dump_dir: str = ""
    dump_material_count: int = 0
    dump_skinned_renderer_count: int = 0
    dump_renderer_bridge_count: int = 0
    dump_materials: List[DumpMaterialInfo] = field(default_factory=list)
    dump_skinned_renderers: List[DumpSkinnedRendererInfo] = field(default_factory=list)
    dump_renderer_bridges: List[DumpRendererBridgeInfo] = field(default_factory=list)
    color_flag_counts: Dict[str, int] = field(default_factory=dict)
    renderer_count_patterns: Dict[str, int] = field(default_factory=dict)
    components: List[ChaClothesComponentInfo] = field(default_factory=list)
    dynamic_bones: List[DynamicBoneInfo] = field(default_factory=list)
    normal_data: List[NormalDataInfo] = field(default_factory=list)
    other_files: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["components"] = [item.to_dict() for item in self.components]
        data["dynamic_bones"] = [item.to_dict() for item in self.dynamic_bones]
        data["normal_data"] = [item.to_dict() for item in self.normal_data]
        data["xml_hits"] = [item.to_dict() for item in self.xml_hits]
        data["dump_materials"] = [item.to_dict() for item in self.dump_materials]
        data["dump_skinned_renderers"] = [item.to_dict() for item in self.dump_skinned_renderers]
        data["dump_renderer_bridges"] = [item.to_dict() for item in self.dump_renderer_bridges]
        return data


def analyze_clothes_component_directory(
    path: str | Path,
    xml_index: str | Path | None = None,
    dump_dir: str | Path | None = None,
) -> ClothesComponentDirectoryReport:
    root = Path(path)
    mono_dir = root / "MonoBehaviour"
    report = ClothesComponentDirectoryReport(
        source_dir=str(root),
        mono_behaviour_dir=str(mono_dir),
        mesh_count=_file_count(root / "Mesh"),
        texture_count=_file_count(root / "Texture2D"),
        shader_count=_file_count(root / "Shader"),
    )
    if not root.exists():
        report.warnings.append(f"Directory does not exist: {root}")
        return report
    if not mono_dir.exists():
        report.warnings.append(f"MonoBehaviour directory does not exist: {mono_dir}")
        json_files: List[Path] = []
    else:
        json_files = sorted(mono_dir.glob("*.json"), key=lambda p: p.name.lower())
    report.mono_json_count = len(json_files)
    color_flags: Counter[str] = Counter()
    renderer_patterns: Counter[str] = Counter()

    for file_path in json_files:
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception as exc:
            report.warnings.append(f"Failed to read {file_path.name}: {exc}")
            continue
        if _is_cha_clothes_component(data):
            item = _parse_cha_clothes_component(file_path, data)
            report.components.append(item)
            color_flags[str(item.use_color_normal)] += 1
            renderer_patterns[f"N{item.normal_renderer_counts[0]}/{item.normal_renderer_counts[1]} A{item.alpha_renderer_counts[0]}/{item.alpha_renderer_counts[1]}"] += 1
            report.renderer_reference_count += len(item.normal_renderer_path_ids)
            report.alpha_renderer_reference_count += len(item.alpha_renderer_path_ids)
            report.emblem_renderer_reference_count += sum(1 for value in item.emblem_renderer_path_ids if value)
            report.accessory_renderer_reference_count += 1 if item.accessory_renderer_path_id else 0
            report.option_object_reference_count += item.option_counts[0] + item.option_counts[1]
        elif _is_dynamic_bone(data):
            report.dynamic_bones.append(_parse_dynamic_bone(file_path, data))
        elif _is_normal_data(data):
            report.normal_data.append(_parse_normal_data(file_path, data))
        else:
            report.other_files.append(file_path.name)

    report.cha_clothes_count = len(report.components)
    report.dynamic_bone_count = len(report.dynamic_bones)
    report.normal_data_count = len(report.normal_data)
    report.other_mono_count = len(report.other_files)
    report.color_flag_counts = dict(color_flags)
    report.renderer_count_patterns = dict(renderer_patterns)
    if xml_index:
        _attach_xml_path_id_hits(report, xml_index)
    if dump_dir:
        _attach_dump_bridge(report, dump_dir, xml_index)
    return report


def clothes_component_report_to_json(report: ClothesComponentDirectoryReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def clothes_component_report_to_text(report: ClothesComponentDirectoryReport) -> str:
    lines: List[str] = []
    lines.append("# Clothes Component Analysis")
    lines.append("")
    lines.append(f"Source: {report.source_dir}")
    lines.append(f"MonoBehaviour: {report.mono_behaviour_dir}")
    lines.append(
        f"Files: Mesh={report.mesh_count}, Texture2D={report.texture_count}, Shader={report.shader_count}, MonoBehaviour JSON={report.mono_json_count}"
    )
    lines.append(
        f"MonoBehaviour types: ChaClothesComponent={report.cha_clothes_count}, DynamicBone={report.dynamic_bone_count}, NormalData={report.normal_data_count}, Other={report.other_mono_count}"
    )
    lines.append(
        "References: "
        f"normal_renderers={report.renderer_reference_count}, alpha_renderers={report.alpha_renderer_reference_count}, "
        f"emblems={report.emblem_renderer_reference_count}, accessories={report.accessory_renderer_reference_count}, options={report.option_object_reference_count}"
    )
    if report.xml_index_path:
        lines.append(
            f"XML PathID bridge: index={report.xml_index_path}, assets={report.xml_asset_count}, "
            f"hits={report.xml_path_id_hit_count}, missing={report.xml_path_id_missing_count}"
        )
        if report.xml_hit_type_counts:
            lines.append("XML hit types: " + ", ".join(f"{k}={v}" for k, v in sorted(report.xml_hit_type_counts.items())))
    if report.dump_dir:
        lines.append(
            f"Dump bridge: dir={report.dump_dir}, skinned_renderers={report.dump_skinned_renderer_count}, "
            f"materials={report.dump_material_count}, component_renderer_refs={report.dump_renderer_bridge_count}"
        )
    if report.color_flag_counts:
        lines.append("Color flag patterns: " + ", ".join(f"{k}={v}" for k, v in sorted(report.color_flag_counts.items())))
    if report.renderer_count_patterns:
        lines.append("Renderer count patterns: " + ", ".join(f"{k}={v}" for k, v in sorted(report.renderer_count_patterns.items())))
    lines.append("")
    lines.append("Preview use:")
    lines.append("- ChaClothesComponent gives renderer PathIDs, color-slot flags, default colors, emblem/alpha/option references.")
    lines.append("- DynamicBone and *_Nml data are preserved as statistics for now; they are not applied to OBJ preview geometry yet.")
    lines.append("- To bind renderer PathIDs back to exact Mesh/Material names, the unpack needs Renderer/GameObject/Material object JSON or an asset list with PathID links.")
    if report.xml_index_path and report.xml_path_id_missing_count:
        lines.append("- The supplied XML was checked against component renderer PathIDs; missing entries usually mean the XML does not include Renderer/GameObject objects.")
    if report.dump_dir:
        lines.append("- Dump Material files expose shader keywords and texture slots; XML/chara.xml can translate texture PathIDs to names.")
        lines.append("- AssetStudio single-object dump files do not include each object's own PathID, so renderer-to-SkinnedMeshRenderer matching may require an additional object table export.")
    lines.append("")

    if report.xml_hits:
        lines.append("## XML PathID Hits")
        for hit in report.xml_hits[:80]:
            lines.append(f"- {hit.path_id}: {hit.type} | {hit.name} | {hit.container}")
        if len(report.xml_hits) > 80:
            lines.append(f"... {len(report.xml_hits) - 80} more XML hits omitted.")
        lines.append("")
    if report.xml_index_path and report.xml_missing_path_ids:
        lines.append("## XML Missing Referenced PathIDs")
        for pid in report.xml_missing_path_ids[:120]:
            lines.append(f"- {pid}")
        if len(report.xml_missing_path_ids) > 120:
            lines.append(f"... {len(report.xml_missing_path_ids) - 120} more missing PathIDs omitted.")
        lines.append("")

    if report.dump_materials:
        lines.append("## Dump Material Texture Slots")
        for material in report.dump_materials[:40]:
            lines.append(f"### {material.file_name}")
            lines.append(f"- Name: {material.name}")
            if material.shader_keywords:
                lines.append(f"- Shader keywords: {material.shader_keywords}")
            for slot in material.texture_slots:
                if not slot.texture_path_id:
                    continue
                label = slot.texture_name or "(unresolved)"
                lines.append(f"- {slot.property_name}: {slot.texture_path_id} | {label}")
            lines.append("")
        if len(report.dump_materials) > 40:
            lines.append(f"... {len(report.dump_materials) - 40} more Material entries omitted.")
            lines.append("")

    if report.dump_renderer_bridges:
        lines.append("## Component Renderer References")
        for bridge in report.dump_renderer_bridges[:80]:
            lines.append(f"- {bridge.component_file_name} [{bridge.role}] renderer={bridge.renderer_path_id}")
            if bridge.game_object_name or bridge.game_object_file:
                lines.append(f"  GameObject: {bridge.game_object_name or '?'} | {bridge.game_object_file}")
            if bridge.mesh_candidate_names:
                lines.append(f"  Mesh candidates: {', '.join(bridge.mesh_candidate_names[:6])}")
            elif bridge.component_path_ids:
                lines.append(f"  Component PathIDs: {bridge.component_path_ids[:8]}")
        if len(report.dump_renderer_bridges) > 80:
            lines.append(f"... {len(report.dump_renderer_bridges) - 80} more renderer references omitted.")
            lines.append("")

    if report.components:
        lines.append("## ChaClothesComponent")
        for item in report.components[:80]:
            lines.append(f"### {item.file_name}")
            lines.append(f"- GameObject PathID: {item.game_object_path_id}")
            lines.append(f"- Renderer counts: normal={item.normal_renderer_counts}, alpha={item.alpha_renderer_counts}")
            lines.append(f"- Color flags normal={item.use_color_normal}, alpha={item.use_color_alpha}")
            if item.default_main_colors:
                colors = ", ".join(_format_color(color) for color in item.default_main_colors)
                lines.append(f"- Default main colors: {colors}")
            if item.emblem_renderer_path_ids and any(item.emblem_renderer_path_ids):
                lines.append(f"- Emblem renderers: {item.emblem_renderer_path_ids}")
            if item.accessory_renderer_path_id:
                lines.append(f"- Accessory renderer: {item.accessory_renderer_path_id}")
            if item.option_counts != (0, 0) or item.use_options != (0, 0):
                lines.append(f"- Options: counts={item.option_counts}, use={item.use_options}")
            lines.append("")
        if len(report.components) > 80:
            lines.append(f"... {len(report.components) - 80} more ChaClothesComponent entries omitted.")
            lines.append("")

    if report.dynamic_bones:
        lines.append("## DynamicBone Summary")
        lines.append(
            f"- Count: {len(report.dynamic_bones)}, roots with nonzero PathID: {sum(1 for item in report.dynamic_bones if item.root_path_id)}"
        )
        avg_radius = sum(item.radius for item in report.dynamic_bones) / max(1, len(report.dynamic_bones))
        avg_stiffness = sum(item.stiffness for item in report.dynamic_bones) / max(1, len(report.dynamic_bones))
        lines.append(f"- Avg radius={avg_radius:.4f}, avg stiffness={avg_stiffness:.4f}")
        for item in report.dynamic_bones[:20]:
            lines.append(
                f"- {item.file_name}: root={item.root_path_id}, damping={item.damping:.3f}, elasticity={item.elasticity:.3f}, "
                f"stiffness={item.stiffness:.3f}, colliders={item.nonzero_collider_count}/{item.collider_count}, notRolls={item.not_roll_count}"
            )
        lines.append("")

    if report.normal_data:
        lines.append("## Normal Data")
        for item in report.normal_data:
            examples = ", ".join(item.object_names[:5])
            lines.append(
                f"- {item.file_name}: objects={item.object_count}, normalMin={item.normal_min_total}, normalMax={item.normal_max_total}"
                + (f", examples={examples}" if examples else "")
            )
        lines.append("")

    if report.other_files:
        lines.append("## Other MonoBehaviour JSON")
        for name in report.other_files[:80]:
            lines.append(f"- {name}")
        lines.append("")

    if report.warnings:
        lines.append("## Warnings")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def save_clothes_component_report(report: ClothesComponentDirectoryReport, target: str | Path) -> Path:
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".json":
        path.write_text(clothes_component_report_to_json(report), encoding="utf-8")
    else:
        path.write_text(clothes_component_report_to_text(report), encoding="utf-8")
    return path


def _parse_cha_clothes_component(path: Path, data: Dict[str, Any]) -> ChaClothesComponentInfo:
    normal1 = _path_id_list(data.get("rendNormal01"))
    normal2 = _path_id_list(data.get("rendNormal02"))
    alpha1 = _path_id_list(data.get("rendAlpha01"))
    alpha2 = _path_id_list(data.get("rendAlpha02"))
    return ChaClothesComponentInfo(
        file_name=path.name,
        path_id=_path_id_from_file_name(path.name),
        game_object_path_id=_ptr_id(data.get("m_GameObject")),
        normal_renderer_counts=(len(normal1), len(normal2)),
        alpha_renderer_counts=(len(alpha1), len(alpha2)),
        normal_renderer_path_ids=normal1 + normal2,
        alpha_renderer_path_ids=alpha1 + alpha2,
        accessory_renderer_path_id=_ptr_id(data.get("rendAccessory")),
        emblem_renderer_path_ids=[_ptr_id(data.get("rendEmblem01")), _ptr_id(data.get("rendEmblem02"))],
        use_color_normal=(int(data.get("useColorN01") or 0), int(data.get("useColorN02") or 0), int(data.get("useColorN03") or 0)),
        use_color_alpha=(int(data.get("useColorA01") or 0), int(data.get("useColorA02") or 0), int(data.get("useColorA03") or 0)),
        default_main_colors=[
            ClothesColor.from_dict(data.get("defMainColor01")),
            ClothesColor.from_dict(data.get("defMainColor02")),
            ClothesColor.from_dict(data.get("defMainColor03")),
        ],
        default_accessory_color=ClothesColor.from_dict(data.get("defAccessoryColor")),
        option_counts=(len(data.get("objOpt01") or []), len(data.get("objOpt02") or [])),
        use_options=(int(data.get("useOpt01") or 0), int(data.get("useOpt02") or 0)),
    )


def _parse_dynamic_bone(path: Path, data: Dict[str, Any]) -> DynamicBoneInfo:
    colliders = data.get("m_Colliders") if isinstance(data.get("m_Colliders"), list) else []
    return DynamicBoneInfo(
        file_name=path.name,
        path_id=_path_id_from_file_name(path.name),
        root_path_id=_ptr_id(data.get("m_Root")),
        update_rate=float(data.get("m_UpdateRate") or 0.0),
        damping=float(data.get("m_Damping") or 0.0),
        elasticity=float(data.get("m_Elasticity") or 0.0),
        stiffness=float(data.get("m_Stiffness") or 0.0),
        inert=float(data.get("m_Inert") or 0.0),
        radius=float(data.get("m_Radius") or 0.0),
        collider_count=len(colliders),
        nonzero_collider_count=sum(1 for item in colliders if _ptr_id(item)),
        exclusion_count=len(data.get("m_Exclusions") or []),
        not_roll_count=len(data.get("m_notRolls") or []),
    )


def _parse_normal_data(path: Path, data: Dict[str, Any]) -> NormalDataInfo:
    rows = data.get("data") if isinstance(data.get("data"), list) else []
    object_names: List[str] = []
    min_total = 0
    max_total = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("ObjectName") or "")
        if name:
            object_names.append(name)
        min_total += len(row.get("NormalMin") or [])
        max_total += len(row.get("NormalMax") or [])
    return NormalDataInfo(
        file_name=path.name,
        name=str(data.get("m_Name") or ""),
        object_count=len(rows),
        normal_min_total=min_total,
        normal_max_total=max_total,
        object_names=object_names,
    )


def _attach_xml_path_id_hits(report: ClothesComponentDirectoryReport, xml_index: str | Path) -> None:
    xml_path = Path(xml_index)
    report.xml_index_path = str(xml_path)
    if not xml_path.exists():
        report.warnings.append(f"XML index does not exist: {xml_path}")
        return
    refs = _component_reference_path_ids(report)
    if not refs:
        return
    hits: Dict[int, XmlPathIdHit] = {}
    asset_count = 0
    try:
        for _, elem in ET.iterparse(xml_path, events=("end",)):
            if elem.tag != "Asset":
                continue
            asset_count += 1
            pid = _safe_int(elem.findtext("PathID"))
            if pid in refs:
                hits[pid] = XmlPathIdHit(
                    path_id=pid,
                    name=elem.findtext("Name") or "",
                    type=elem.findtext("Type") or "",
                    container=elem.findtext("Container") or "",
                    source=elem.findtext("Source") or "",
                )
            elem.clear()
    except Exception as exc:
        report.warnings.append(f"Failed to read XML index {xml_path}: {exc}")
        return
    missing = sorted(refs - set(hits))
    report.xml_asset_count = asset_count
    report.xml_hits = [hits[pid] for pid in sorted(hits)]
    report.xml_path_id_hit_count = len(report.xml_hits)
    report.xml_path_id_missing_count = len(missing)
    report.xml_missing_path_ids = missing
    report.xml_hit_type_counts = dict(Counter(hit.type for hit in report.xml_hits))


def _attach_dump_bridge(report: ClothesComponentDirectoryReport, dump_dir: str | Path, xml_index: str | Path | None = None) -> None:
    root = Path(dump_dir)
    report.dump_dir = str(root)
    if not root.exists():
        report.warnings.append(f"Dump directory does not exist: {root}")
        return

    xml_assets = _load_xml_asset_map(xml_index) if xml_index else {}
    material_dir = root / "Material"
    renderer_dir = root / "SkinnedMeshRenderer"
    game_object_dir = root / "GameObject"

    if material_dir.exists():
        report.dump_materials = [_parse_dump_material(path, xml_assets) for path in sorted(material_dir.glob("*.txt"), key=lambda p: p.name.lower())]
        report.dump_material_count = len(report.dump_materials)
    if renderer_dir.exists():
        report.dump_skinned_renderers = [
            _parse_dump_skinned_renderer(path, xml_assets) for path in sorted(renderer_dir.glob("*.txt"), key=lambda p: p.name.lower())
        ]
        report.dump_skinned_renderer_count = len(report.dump_skinned_renderers)

    if game_object_dir.exists():
        component_lookup = _build_gameobject_component_lookup(game_object_dir)
        bridges: List[DumpRendererBridgeInfo] = []
        for component in report.components:
            bridges.extend(_bridge_component_renderer_refs(component, component.normal_renderer_path_ids, "normal", component_lookup, xml_assets))
            bridges.extend(_bridge_component_renderer_refs(component, component.alpha_renderer_path_ids, "alpha", component_lookup, xml_assets))
            emblem_refs = [pid for pid in component.emblem_renderer_path_ids if pid]
            bridges.extend(_bridge_component_renderer_refs(component, emblem_refs, "emblem", component_lookup, xml_assets))
            if component.accessory_renderer_path_id:
                bridges.extend(_bridge_component_renderer_refs(component, [component.accessory_renderer_path_id], "accessory", component_lookup, xml_assets))
        report.dump_renderer_bridges = bridges
        report.dump_renderer_bridge_count = len(bridges)


def _load_xml_asset_map(xml_index: str | Path | None) -> Dict[int, XmlPathIdHit]:
    if not xml_index:
        return {}
    xml_path = Path(xml_index)
    if not xml_path.exists():
        return {}
    assets: Dict[int, XmlPathIdHit] = {}
    try:
        for _, elem in ET.iterparse(xml_path, events=("end",)):
            if elem.tag != "Asset":
                continue
            pid = _safe_int(elem.findtext("PathID"))
            if pid:
                assets[pid] = XmlPathIdHit(
                    path_id=pid,
                    name=elem.findtext("Name") or "",
                    type=elem.findtext("Type") or "",
                    container=elem.findtext("Container") or "",
                    source=elem.findtext("Source") or "",
                )
            elem.clear()
    except Exception:
        return {}
    return assets


def _parse_dump_material(path: Path, xml_assets: Dict[int, XmlPathIdHit]) -> DumpMaterialInfo:
    text = path.read_text(encoding="utf-8", errors="ignore")
    material = DumpMaterialInfo(
        file_name=path.name,
        name=_dump_string_value(text, "m_Name"),
        shader_path_id=_first_path_id_after(text, "PPtr<Shader> m_Shader"),
        shader_keywords=_dump_string_value(text, "m_ShaderKeywords"),
    )
    for prop_name, pid in _parse_material_texture_slots(text):
        hit = xml_assets.get(pid)
        material.texture_slots.append(
            DumpTextureSlotInfo(
                property_name=prop_name,
                texture_path_id=pid,
                texture_name=hit.name if hit else "",
                texture_type=hit.type if hit else "",
                texture_container=hit.container if hit else "",
            )
        )
    return material


def _parse_dump_skinned_renderer(path: Path, xml_assets: Dict[int, XmlPathIdHit]) -> DumpSkinnedRendererInfo:
    text = path.read_text(encoding="utf-8", errors="ignore")
    mesh_pid = _first_path_id_after(text, "PPtr<Mesh> m_Mesh")
    mesh_hit = xml_assets.get(mesh_pid)
    return DumpSkinnedRendererInfo(
        file_name=path.name,
        game_object_path_id=_first_path_id_after(text, "PPtr<GameObject> m_GameObject"),
        mesh_path_id=mesh_pid,
        mesh_name=mesh_hit.name if mesh_hit else "",
        mesh_container=mesh_hit.container if mesh_hit else "",
        material_path_ids=_material_path_ids_from_renderer(text),
        root_bone_path_id=_first_path_id_after(text, "PPtr<Transform> m_RootBone"),
        bone_count=_array_size_after(text, "vector m_Bones"),
    )


def _build_gameobject_component_lookup(game_object_dir: Path) -> Dict[int, Tuple[Path, str, List[int]]]:
    lookup: Dict[int, Tuple[Path, str, List[int]]] = {}
    for path in sorted(game_object_dir.glob("*.txt"), key=lambda p: p.name.lower()):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        name = _dump_string_value(text, "m_Name")
        component_ids = _path_ids_in_block(text, "vector m_Component")
        for pid in component_ids:
            lookup[pid] = (path, name, component_ids)
    return lookup


def _bridge_component_renderer_refs(
    component: ChaClothesComponentInfo,
    renderer_path_ids: List[int],
    role: str,
    component_lookup: Dict[int, Tuple[Path, str, List[int]]],
    xml_assets: Dict[int, XmlPathIdHit],
) -> List[DumpRendererBridgeInfo]:
    bridges: List[DumpRendererBridgeInfo] = []
    for renderer_pid in renderer_path_ids:
        if not renderer_pid:
            continue
        game_object_file = ""
        game_object_name = ""
        component_ids: List[int] = []
        mesh_names: List[str] = []
        mesh_pids: List[int] = []
        found = component_lookup.get(renderer_pid)
        if found:
            path, game_object_name, component_ids = found
            game_object_file = path.name
            for pid in component_ids:
                hit = xml_assets.get(pid)
                if hit and hit.type == "Mesh":
                    mesh_names.append(hit.name)
                    mesh_pids.append(pid)
        bridges.append(
            DumpRendererBridgeInfo(
                renderer_path_id=renderer_pid,
                component_file_name=component.file_name,
                role=role,
                game_object_file=game_object_file,
                game_object_name=game_object_name,
                component_path_ids=component_ids,
                mesh_candidate_names=mesh_names,
                mesh_candidate_path_ids=mesh_pids,
            )
        )
    return bridges


def _component_reference_path_ids(report: ClothesComponentDirectoryReport) -> set[int]:
    refs: set[int] = set()
    for item in report.components:
        refs.update(pid for pid in item.normal_renderer_path_ids if pid)
        refs.update(pid for pid in item.alpha_renderer_path_ids if pid)
        refs.update(pid for pid in item.emblem_renderer_path_ids if pid)
        if item.accessory_renderer_path_id:
            refs.add(item.accessory_renderer_path_id)
        if item.game_object_path_id:
            refs.add(item.game_object_path_id)
    return refs


def _is_cha_clothes_component(data: Dict[str, Any]) -> bool:
    return {"rendNormal01", "defMainColor01", "objOpt01"}.issubset(data.keys())


def _is_dynamic_bone(data: Dict[str, Any]) -> bool:
    return "m_Root" in data and "m_RadiusDistrib" in data and "m_Colliders" in data


def _is_normal_data(data: Dict[str, Any]) -> bool:
    rows = data.get("data")
    return isinstance(rows, list) and any(isinstance(row, dict) and "ObjectName" in row for row in rows[:5])


def _path_id_list(value: Any) -> List[int]:
    if not isinstance(value, list):
        return []
    return [_ptr_id(item) for item in value if _ptr_id(item)]


def _ptr_id(value: Any) -> int:
    if not isinstance(value, dict):
        return 0
    try:
        return int(value.get("m_PathID") or 0)
    except Exception:
        return 0


def _safe_int(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def _path_id_from_file_name(name: str) -> int:
    if "#" not in name:
        return 0
    try:
        return int(name.rsplit("#", 1)[1].split(".", 1)[0].strip())
    except Exception:
        return 0


def _dump_string_value(text: str, field_name: str) -> str:
    match = re.search(rf'string\s+{re.escape(field_name)}\s*=\s*"([^"]*)"', text)
    return match.group(1) if match else ""


def _first_path_id_after(text: str, marker: str) -> int:
    index = text.find(marker)
    if index < 0:
        return 0
    match = re.search(r"SInt64\s+m_PathID\s*=\s*(-?\d+)", text[index:])
    return _safe_int(match.group(1)) if match else 0


def _path_ids_in_block(text: str, marker: str) -> List[int]:
    index = text.find(marker)
    if index < 0:
        return []
    next_index = _next_top_level_marker(text, index + len(marker))
    block = text[index:next_index] if next_index > index else text[index:]
    return [_safe_int(match.group(1)) for match in re.finditer(r"SInt64\s+m_PathID\s*=\s*(-?\d+)", block)]


def _array_size_after(text: str, marker: str) -> int:
    index = text.find(marker)
    if index < 0:
        return 0
    match = re.search(r"int\s+size\s*=\s*(\d+)", text[index:])
    return _safe_int(match.group(1)) if match else 0


def _parse_material_texture_slots(text: str) -> List[Tuple[str, int]]:
    slots: List[Tuple[str, int]] = []
    pattern = re.compile(
        r'string\s+first\s*=\s*"([^"]+)"(?:(?!string\s+first\s*=).)*?SInt64\s+m_PathID\s*=\s*(-?\d+)',
        re.DOTALL,
    )
    for match in pattern.finditer(text):
        slots.append((match.group(1), _safe_int(match.group(2))))
    return slots


def _material_path_ids_from_renderer(text: str) -> List[int]:
    start = text.find("vector m_Materials")
    if start < 0:
        return []
    end = text.find("StaticBatchInfo", start)
    block = text[start:end if end > start else len(text)]
    return [_safe_int(match.group(1)) for match in re.finditer(r"SInt64\s+m_PathID\s*=\s*(-?\d+)", block)]


def _next_top_level_marker(text: str, start: int) -> int:
    marker_re = re.compile(r"\n[^\t\n][^\n]*")
    match = marker_re.search(text, start)
    return match.start() if match else len(text)


def _file_count(path: Path) -> int:
    return len([item for item in path.glob("*") if item.is_file()]) if path.exists() else 0


def _format_color(color: ClothesColor) -> str:
    return f"({color.r:.3f}, {color.g:.3f}, {color.b:.3f}, {color.a:.3f})"
