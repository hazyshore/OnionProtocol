from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from app.i18n import tr

from .card_resource_linker import CardResourceLinkReport, build_card_resource_link_report
from .resource_reader import ZipEntrySummary, inspect_zipmod_resources
from .unity_asset_reader import UnityObjectSummary, inspect_zipmod_unity_assets, unitypy_status


COMPONENT_UNKNOWN = "unknown"
COMPONENT_BODY_SKIN = "body_skin"
COMPONENT_FACE_EYES = "face_eyes"
COMPONENT_HAIR = "hair"
COMPONENT_UPPER_CLOTHES = "upper_clothes"
COMPONENT_LOWER_CLOTHES = "lower_clothes"
COMPONENT_FOOTWEAR = "footwear"
COMPONENT_ACCESSORY = "accessory"
COMPONENT_MATERIAL = "material"
COMPONENT_TEXTURE = "texture"
COMPONENT_SCENE_OBJECT = "scene_object"


@dataclass
class CardComponentCandidate:
    """One previewable resource candidate linked to a card dependency.

    This is still a *resource locator*, not a character assembler.  It links a
    required GUID to possible Mesh/Texture/Material assets inside the resolved
    zipmod and gives the UI enough metadata to show a component list and load a
    single Mesh preview.
    """

    guid: str
    component_kind: str = COMPONENT_UNKNOWN
    confidence: int = 0
    object_type: str = ""
    object_name: str = ""
    resource_path: str = ""
    bundle_path: str = ""
    path_id: str = ""
    source_label: str = ""
    zipmod_name: str = ""
    zipmod_file_name: str = ""
    zipmod_path: str = ""
    requirement_source: str = ""
    raw_key: str = ""
    slot: str = ""
    category: str = ""
    property_name: str = ""
    width: int = 0
    height: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    mesh_count: int = 0
    texture_count: int = 0
    material_count: int = 0
    preview_ready: bool = False
    notes: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class CardComponentPreviewReport:
    card_path: str
    card_file_name: str
    game: str = "kk"
    link_report: Optional[CardResourceLinkReport] = None
    component_count: int = 0
    mesh_candidate_count: int = 0
    texture_candidate_count: int = 0
    material_candidate_count: int = 0
    preview_ready_count: int = 0
    unitypy_available: bool = False
    unitypy_status: str = ""
    analyzed_zipmod_count: int = 0
    skipped_zipmod_count: int = 0
    candidates: List[CardComponentCandidate] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        data = asdict(self)
        # Avoid dataclass recursion surprises in older tooling.
        data["link_report"] = self.link_report.to_dict() if self.link_report else None
        return data


KIND_ORDER = {
    COMPONENT_BODY_SKIN: 10,
    COMPONENT_FACE_EYES: 20,
    COMPONENT_HAIR: 30,
    COMPONENT_UPPER_CLOTHES: 40,
    COMPONENT_LOWER_CLOTHES: 50,
    COMPONENT_FOOTWEAR: 60,
    COMPONENT_ACCESSORY: 70,
    COMPONENT_MATERIAL: 80,
    COMPONENT_TEXTURE: 90,
    COMPONENT_SCENE_OBJECT: 100,
    COMPONENT_UNKNOWN: 999,
}

# Keyword map is intentionally broad.  It is used only to *classify preview
# candidates*, never to write data back or make hard compatibility claims.
# i18n: exclude-start - multilingual game asset name signatures used for classification
KIND_HINTS: list[tuple[str, tuple[str, ...]]] = [
    (COMPONENT_HAIR, ("hair", "kami", "front", "back", "side", "bang", "tail", "pony", "twin", "髪", "发")),
    (COMPONENT_UPPER_CLOTHES, ("top", "tops", "shirt", "jacket", "coat", "dress", "onepiece", "one_piece", "cloth", "clothes", "wear", "bra", "inner", "upper", "制服", "衣", "上衣", "服")),
    (COMPONENT_LOWER_CLOTHES, ("bottom", "skirt", "pants", "shorts", "panty", "lower", "legwear", "裙", "裤", "下装")),
    (COMPONENT_FOOTWEAR, ("shoe", "shoes", "boot", "boots", "socks", "sock", "stocking", "heel", "鞋", "袜")),
    (COMPONENT_ACCESSORY, ("accessory", "accessories", "acc", "acs", "ribbon", "hat", "cap", "glasses", "ear", "neck", "bracelet", "ring", "wing", "tail", "horn", "饰", "配件")),
    (COMPONENT_BODY_SKIN, ("body", "skin", "nude", "torso", "hand", "arm", "leg", "foot", "bodytex", "身体", "皮肤")),
    (COMPONENT_FACE_EYES, ("face", "head", "eye", "eyes", "eyelash", "eyebrow", "mouth", "teeth", "tongue", "makeup", "cheek", "lip", "脸", "眼", "眉")),
    (COMPONENT_MATERIAL, ("material", "mat_", "/mat", "shader", "材质")),
    (COMPONENT_TEXTURE, ("texture", "tex", "maintex", "diffuse", "albedo", "normal", "mask", "bump", "贴图")),
    (COMPONENT_SCENE_OBJECT, ("studio", "item", "prop", "map", "object", "furniture", "scene", "背景", "物件")),
]
# i18n: exclude-end

CATEGORY_HINTS = {
    # UAR CategoryNo values vary by context/plugin, so these are deliberately
    # low-confidence labels.  Keyword inference from names/paths can override.
    "100": COMPONENT_HAIR,
    "101": COMPONENT_HAIR,
    "200": COMPONENT_UPPER_CLOTHES,
    "201": COMPONENT_LOWER_CLOTHES,
    "202": COMPONENT_FOOTWEAR,
    "300": COMPONENT_ACCESSORY,
    "350": COMPONENT_ACCESSORY,
}


def _norm_text(*values: object) -> str:
    return " ".join(str(v or "") for v in values).replace("\\", "/").lower()


def infer_component_kind(*values: object, category: str = "", object_type: str = "") -> tuple[str, int]:
    text = _norm_text(*values)
    best_kind = COMPONENT_UNKNOWN
    best_score = 0
    for kind, hints in KIND_HINTS:
        score = 0
        for hint in hints:
            if hint and hint.lower() in text:
                score += 10
        if score > best_score:
            best_kind, best_score = kind, score
    cat_text = str(category or "").strip()
    if cat_text in CATEGORY_HINTS and best_score < 20:
        best_kind = CATEGORY_HINTS[cat_text]
        best_score = max(best_score, 8)
    if object_type in {"Texture2D", "Sprite"} and best_score < 10:
        best_kind, best_score = COMPONENT_TEXTURE, 8
    elif object_type == "Material" and best_score < 10:
        best_kind, best_score = COMPONENT_MATERIAL, 8
    elif object_type == "Mesh" and best_score == 0:
        best_kind, best_score = COMPONENT_UNKNOWN, 5
    return best_kind, best_score


def _candidate_from_unity_object(link, obj: UnityObjectSummary) -> CardComponentCandidate:
    kind, score = infer_component_kind(
        link.zipmod_name,
        link.zipmod_file_name,
        link.raw_key,
        link.slot,
        link.category,
        link.property_name,
        obj.bundle_path,
        obj.name,
        obj.type_name,
        category=link.category,
        object_type=obj.type_name,
    )
    return CardComponentCandidate(
        guid=link.guid,
        component_kind=kind,
        confidence=score,
        object_type=obj.type_name,
        object_name=obj.name,
        resource_path=obj.bundle_path,
        bundle_path=obj.bundle_path,
        path_id=obj.path_id,
        source_label=link.source_label,
        zipmod_name=link.zipmod_name,
        zipmod_file_name=link.zipmod_file_name,
        zipmod_path=link.zipmod_path,
        requirement_source=link.requirement_source,
        raw_key=link.raw_key,
        slot=link.slot,
        category=link.category,
        property_name=link.property_name,
        width=obj.width,
        height=obj.height,
        vertex_count=obj.vertex_count,
        triangle_count=obj.triangle_count,
        mesh_count=1 if obj.type_name == "Mesh" else 0,
        texture_count=1 if obj.type_name in {"Texture2D", "Sprite"} else 0,
        material_count=1 if obj.type_name == "Material" else 0,
        preview_ready=obj.type_name == "Mesh" and obj.readable,
        notes=tr("report.candidate_from_unity_object.text_2099f52c6c") if obj.readable else tr("report.candidate_from_unity_object.text_8fd36f7fdf", value1=obj.error),
    )


def _candidate_from_zip_entry(link, entry: ZipEntrySummary, object_type: str, notes: str) -> CardComponentCandidate:
    kind, score = infer_component_kind(
        link.zipmod_name,
        link.zipmod_file_name,
        link.raw_key,
        link.slot,
        link.category,
        link.property_name,
        entry.path,
        object_type,
        category=link.category,
        object_type=object_type,
    )
    return CardComponentCandidate(
        guid=link.guid,
        component_kind=kind,
        confidence=score,
        object_type=object_type,
        object_name=Path(entry.path).name,
        resource_path=entry.path,
        bundle_path=entry.path if object_type == "AssetBundle" else "",
        source_label=link.source_label,
        zipmod_name=link.zipmod_name,
        zipmod_file_name=link.zipmod_file_name,
        zipmod_path=link.zipmod_path,
        requirement_source=link.requirement_source,
        raw_key=link.raw_key,
        slot=link.slot,
        category=link.category,
        property_name=link.property_name,
        width=entry.image_width,
        height=entry.image_height,
        mesh_count=1 if object_type in {"MeshHint", "ModelFile"} else 0,
        texture_count=1 if object_type in {"TextureFile", "Thumbnail"} else 0,
        material_count=1 if object_type == "MaterialHint" else 0,
        preview_ready=False,
        notes=notes,
    )


def _dedupe_candidates(candidates: Iterable[CardComponentCandidate]) -> List[CardComponentCandidate]:
    seen: set[tuple[str, str, str, str, str]] = set()
    out: list[CardComponentCandidate] = []
    for cand in candidates:
        key = (cand.guid, cand.zipmod_path, cand.object_type, cand.bundle_path or cand.resource_path, cand.path_id or cand.object_name)
        if key in seen:
            continue
        seen.add(key)
        out.append(cand)
    return out


def build_card_component_preview_report(
    card_path: str | Path,
    game_mods_path: str | Path | None = None,
    repository_path: str | Path | None = None,
    *,
    game: str = "kk",
    deep_unity: bool = True,
    max_zipmods: int = 24,
    max_objects_per_bundle: int = 220,
) -> CardComponentPreviewReport:
    card = Path(card_path)
    available, unity_status_text = unitypy_status()
    link_report = build_card_resource_link_report(card, game_mods_path, repository_path, game=game)
    report = CardComponentPreviewReport(
        card_path=str(card),
        card_file_name=card.name,
        game=game,
        link_report=link_report,
        unitypy_available=available,
        unitypy_status=unity_status_text,
    )
    if not link_report.links:
        report.warnings.append(tr("report.build_card_component_preview_report.text_6e4608c4a7"))
        return report

    candidates: list[CardComponentCandidate] = []
    usable_links = [link for link in link_report.links if link.zipmod_path]
    if len(usable_links) > max_zipmods:
        report.warnings.append(tr("report.build_card_component_preview_report.text_06d6edfada", value1=max_zipmods))
        usable_links = usable_links[:max_zipmods]

    for link in usable_links:
        zip_path = Path(link.zipmod_path)
        if not zip_path.is_file():
            report.skipped_zipmod_count += 1
            continue
        try:
            shell = inspect_zipmod_resources(zip_path)
            report.analyzed_zipmod_count += 1
            for entry in shell.mesh_hints[:40]:
                candidates.append(_candidate_from_zip_entry(link, entry, "MeshHint", tr("report.build_card_component_preview_report.text_878361227a")))
            for entry in shell.model_files[:40]:
                candidates.append(_candidate_from_zip_entry(link, entry, "ModelFile", tr("report.build_card_component_preview_report.text_96ef8af264")))
            for entry in shell.material_hints[:40]:
                candidates.append(_candidate_from_zip_entry(link, entry, "MaterialHint", tr("report.build_card_component_preview_report.text_ad95089141")))
            for entry in shell.textures[:60]:
                candidates.append(_candidate_from_zip_entry(link, entry, "TextureFile", tr("report.build_card_component_preview_report.text_330a906779")))
            for entry in shell.thumbnails[:30]:
                candidates.append(_candidate_from_zip_entry(link, entry, "Thumbnail", tr("report.build_card_component_preview_report.text_3c09b5c8c9")))
            # Even if UnityPy is absent, AssetBundle candidates are useful because
            # they tell the user where previewable resources may live.
            for entry in (shell.asset_bundles + shell.bundle_candidates)[:80]:
                candidates.append(_candidate_from_zip_entry(link, entry, "AssetBundle", tr("report.build_card_component_preview_report.text_dad9787a73")))
        except Exception as exc:
            report.warnings.append(tr("report.build_card_component_preview_report.text_fcb6300656", value1=zip_path.name, value2=exc))

        if deep_unity and available:
            try:
                unity_report = inspect_zipmod_unity_assets(
                    zip_path,
                    max_objects_per_bundle=max_objects_per_bundle,
                    include_all_types=False,
                )
                for bundle in unity_report.bundles:
                    if bundle.skipped:
                        continue
                    for obj in bundle.objects:
                        if obj.type_name in {"Mesh", "Texture2D", "Sprite", "Material"}:
                            candidates.append(_candidate_from_unity_object(link, obj))
            except Exception as exc:
                report.warnings.append(tr("report.build_card_component_preview_report.text_4e580fa665", value1=zip_path.name, value2=exc))
        elif deep_unity and not available:
            # One concise warning is enough.
            pass

    candidates = _dedupe_candidates(candidates)
    candidates.sort(
        key=lambda c: (
            KIND_ORDER.get(c.component_kind, 999),
            0 if c.preview_ready else 1,
            -c.confidence,
            c.zipmod_name or c.zipmod_file_name,
            c.object_type,
            c.object_name or c.resource_path,
        )
    )
    report.candidates = candidates
    report.component_count = len(candidates)
    report.mesh_candidate_count = sum(1 for c in candidates if c.object_type in {"Mesh", "MeshHint", "ModelFile"})
    report.texture_candidate_count = sum(1 for c in candidates if c.object_type in {"Texture2D", "Sprite", "TextureFile", "Thumbnail"})
    report.material_candidate_count = sum(1 for c in candidates if c.object_type in {"Material", "MaterialHint"})
    report.preview_ready_count = sum(1 for c in candidates if c.preview_ready)
    if deep_unity and not available:
        report.warnings.append(tr("report.build_card_component_preview_report.text_c91ffd8b20"))
    return report


def component_preview_report_to_json(report: CardComponentPreviewReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_component_preview_report(path: str | Path, report: CardComponentPreviewReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(component_preview_report_to_json(report), encoding="utf-8")


def component_preview_report_to_text(report: CardComponentPreviewReport) -> str:
    lines = [
        tr("report.component_preview_report_to_text.text_d7e18d08e3"),
        tr("report.character_smart_preview_report_to_text.text_fc889159aa", value1=report.card_file_name),
        tr("report.character_smart_preview_report_to_text.text_417c47a3fd", value1=report.card_path),
        tr("report.scene_dependency_report_to_text.text_6d9e4bca24", value1=report.game.upper()),
        f"UnityPy：{tr("report.material_preview_report_to_text.text_e91365cf9e") if report.unitypy_available else tr("report.material_preview_report_to_text.text_beff4a1cd1")} | {report.unitypy_status}",
        "",
    ]
    if report.link_report:
        lr = report.link_report
        lines.extend([
            tr("report.component_preview_report_to_text.text_41b9352a69"),
            tr("report.character_auto_preview_report_to_text.text_9db74437a4", value1=lr.required_count),
            tr("report.component_preview_report_to_text.text_fb37e8940a", value1=lr.installed_count),
            tr("report.component_preview_report_to_text.text_6ab1978b71", value1=lr.repository_count),
            tr("report.character_auto_preview_report_to_text.text_4be37ae40e", value1=lr.missing_count),
            tr("report.card_resource_link_report_to_text.text_4d1ce66983", value1=lr.preview_candidate_count),
            "",
        ])
    lines.extend([
        tr("report.component_preview_report_to_text.text_24bde542c8"),
        tr("report.component_preview_report_to_text.text_cf8b419bca", value1=report.component_count),
        tr("report.component_preview_report_to_text.text_8168a37c3e", value1=report.mesh_candidate_count),
        tr("report.component_preview_report_to_text.text_24a47a8d96", value1=report.texture_candidate_count),
        tr("report.component_preview_report_to_text.text_64abbcdddf", value1=report.material_candidate_count),
        tr("report.character_auto_preview_report_to_text.text_4a960a2f27", value1=report.preview_ready_count),
        tr("report.component_preview_report_to_text.text_960b8a9721", value1=report.analyzed_zipmod_count),
        "",
    ])
    if report.candidates:
        lines.append(tr("report.component_preview_report_to_text.text_f0e8b724d9"))
        for item in report.candidates[:120]:
            extra = []
            if item.object_name:
                extra.append(item.object_name)
            if item.vertex_count:
                extra.append(f"vertices={item.vertex_count}")
            if item.triangle_count:
                extra.append(f"triangles={item.triangle_count}")
            if item.width or item.height:
                extra.append(f"{item.width}×{item.height}")
            if item.slot:
                extra.append(f"slot={item.slot}")
            if item.category:
                extra.append(f"category={item.category}")
            if item.property_name:
                extra.append(f"property={item.property_name}")
            suffix = " | " + " | ".join(extra) if extra else ""
            state = tr("report.component_preview_report_to_text.text_95cb69c63c") if item.preview_ready else tr("report.component_preview_report_to_text.text_8de0b8fb1d")
            lines.append(f"- [{component_kind_label(item.component_kind)}] {state} | {item.object_type} | {item.zipmod_name or item.zipmod_file_name} | {item.resource_path or item.bundle_path}{suffix}")
        if len(report.candidates) > 120:
            lines.append(tr("report.format_entries.text_f3fc04a534", value1=len(report.candidates) - 120))
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)

COMPONENT_LABEL_KEYS = {
    COMPONENT_UNKNOWN: "report.component.unknown",
    COMPONENT_BODY_SKIN: "report.component.body_skin",
    COMPONENT_FACE_EYES: "report.component.face_eyes",
    COMPONENT_HAIR: "report.component.hair",
    COMPONENT_UPPER_CLOTHES: "report.component.upper_clothes",
    COMPONENT_LOWER_CLOTHES: "report.component.lower_clothes",
    COMPONENT_FOOTWEAR: "report.component.footwear",
    COMPONENT_ACCESSORY: "report.component.accessory",
    COMPONENT_MATERIAL: "report.component.material",
    COMPONENT_TEXTURE: "report.component.texture",
    COMPONENT_SCENE_OBJECT: "report.component.scene_object",
}


def component_kind_label(value: object) -> str:
    code = str(value or COMPONENT_UNKNOWN)
    key = COMPONENT_LABEL_KEYS.get(code)
    return tr(key) if key else code
