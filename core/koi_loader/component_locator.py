from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .card_resource_linker import CardResourceLinkReport, build_card_resource_link_report
from .resource_reader import ZipEntrySummary, inspect_zipmod_resources
from .unity_asset_reader import UnityObjectSummary, inspect_zipmod_unity_assets, unitypy_status


@dataclass
class CardComponentCandidate:
    """One previewable resource candidate linked to a card dependency.

    This is still a *resource locator*, not a character assembler.  It links a
    required GUID to possible Mesh/Texture/Material assets inside the resolved
    zipmod and gives the UI enough metadata to show a component list and load a
    single Mesh preview.
    """

    guid: str
    component_kind: str = "未知"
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
    "身体/皮肤": 10,
    "脸部/眼睛": 20,
    "头发": 30,
    "上衣/服装": 40,
    "下装/裙裤": 50,
    "鞋袜": 60,
    "饰品": 70,
    "材质": 80,
    "贴图": 90,
    "场景/物件": 100,
    "未知": 999,
}

# Keyword map is intentionally broad.  It is used only to *classify preview
# candidates*, never to write data back or make hard compatibility claims.
KIND_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("头发", ("hair", "kami", "front", "back", "side", "bang", "tail", "pony", "twin", "髪", "发")),
    ("上衣/服装", ("top", "tops", "shirt", "jacket", "coat", "dress", "onepiece", "one_piece", "cloth", "clothes", "wear", "bra", "inner", "upper", "制服", "衣", "上衣", "服")),
    ("下装/裙裤", ("bottom", "skirt", "pants", "shorts", "panty", "lower", "legwear", "裙", "裤", "下装")),
    ("鞋袜", ("shoe", "shoes", "boot", "boots", "socks", "sock", "stocking", "heel", "鞋", "袜")),
    ("饰品", ("accessory", "accessories", "acc", "acs", "ribbon", "hat", "cap", "glasses", "ear", "neck", "bracelet", "ring", "wing", "tail", "horn", "饰", "配件")),
    ("身体/皮肤", ("body", "skin", "nude", "torso", "hand", "arm", "leg", "foot", "bodytex", "身体", "皮肤")),
    ("脸部/眼睛", ("face", "head", "eye", "eyes", "eyelash", "eyebrow", "mouth", "teeth", "tongue", "makeup", "cheek", "lip", "脸", "眼", "眉")),
    ("材质", ("material", "mat_", "/mat", "shader", "材质")),
    ("贴图", ("texture", "tex", "maintex", "diffuse", "albedo", "normal", "mask", "bump", "贴图")),
    ("场景/物件", ("studio", "item", "prop", "map", "object", "furniture", "scene", "背景", "物件")),
]

CATEGORY_HINTS = {
    # UAR CategoryNo values vary by context/plugin, so these are deliberately
    # low-confidence labels.  Keyword inference from names/paths can override.
    "100": "头发",
    "101": "头发",
    "200": "上衣/服装",
    "201": "下装/裙裤",
    "202": "鞋袜",
    "300": "饰品",
    "350": "饰品",
}


def _norm_text(*values: object) -> str:
    return " ".join(str(v or "") for v in values).replace("\\", "/").lower()


def infer_component_kind(*values: object, category: str = "", object_type: str = "") -> tuple[str, int]:
    text = _norm_text(*values)
    best_kind = "未知"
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
        best_kind, best_score = "贴图", 8
    elif object_type == "Material" and best_score < 10:
        best_kind, best_score = "材质", 8
    elif object_type == "Mesh" and best_score == 0:
        best_kind, best_score = "未知", 5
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
        notes="UnityPy 对象" if obj.readable else f"UnityPy 对象读取失败：{obj.error}",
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
        report.warnings.append("没有可关联的 Mod 依赖，无法定位角色部件资源。")
        return report

    candidates: list[CardComponentCandidate] = []
    usable_links = [link for link in link_report.links if link.zipmod_path]
    if len(usable_links) > max_zipmods:
        report.warnings.append(f"关联 zipmod 较多，本次只分析前 {max_zipmods} 个预览候选。")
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
                candidates.append(_candidate_from_zip_entry(link, entry, "MeshHint", "外层路径网格线索"))
            for entry in shell.model_files[:40]:
                candidates.append(_candidate_from_zip_entry(link, entry, "ModelFile", "外层模型文件"))
            for entry in shell.material_hints[:40]:
                candidates.append(_candidate_from_zip_entry(link, entry, "MaterialHint", "外层路径材质线索"))
            for entry in shell.textures[:60]:
                candidates.append(_candidate_from_zip_entry(link, entry, "TextureFile", "外层贴图文件"))
            for entry in shell.thumbnails[:30]:
                candidates.append(_candidate_from_zip_entry(link, entry, "Thumbnail", "外层缩略图候选"))
            # Even if UnityPy is absent, AssetBundle candidates are useful because
            # they tell the user where previewable resources may live.
            for entry in (shell.asset_bundles + shell.bundle_candidates)[:80]:
                candidates.append(_candidate_from_zip_entry(link, entry, "AssetBundle", "AssetBundle 候选"))
        except Exception as exc:
            report.warnings.append(f"读取 zipmod 外层资源失败：{zip_path.name} | {exc}")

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
                report.warnings.append(f"UnityPy 深度读取失败：{zip_path.name} | {exc}")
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
        report.warnings.append("UnityPy 未安装，当前只显示外层路径线索；安装 UnityPy 后可列出真实 Mesh/Texture/Material 对象。")
    return report


def component_preview_report_to_json(report: CardComponentPreviewReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_component_preview_report(path: str | Path, report: CardComponentPreviewReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(component_preview_report_to_json(report), encoding="utf-8")


def component_preview_report_to_text(report: CardComponentPreviewReport) -> str:
    lines = [
        "角色卡部件级资源定位报告",
        f"卡片：{report.card_file_name}",
        f"路径：{report.card_path}",
        f"目标游戏：{report.game.upper()}",
        f"UnityPy：{'可用' if report.unitypy_available else '不可用'} | {report.unitypy_status}",
        "",
    ]
    if report.link_report:
        lr = report.link_report
        lines.extend([
            "依赖关联：",
            f"- 需求 GUID：{lr.required_count}",
            f"- 游戏已安装：{lr.installed_count}",
            f"- 仓库可用：{lr.repository_count}",
            f"- 未找到：{lr.missing_count}",
            f"- 预览候选 zipmod：{lr.preview_candidate_count}",
            "",
        ])
    lines.extend([
        "部件候选：",
        f"- 总数：{report.component_count}",
        f"- Mesh 候选：{report.mesh_candidate_count}",
        f"- 贴图候选：{report.texture_candidate_count}",
        f"- 材质候选：{report.material_candidate_count}",
        f"- 可直接预览 Mesh：{report.preview_ready_count}",
        f"- 已分析 zipmod：{report.analyzed_zipmod_count}",
        "",
    ])
    if report.candidates:
        lines.append("候选明细：")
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
            state = "可预览" if item.preview_ready else "线索"
            lines.append(f"- [{item.component_kind}] {state} | {item.object_type} | {item.zipmod_name or item.zipmod_file_name} | {item.resource_path or item.bundle_path}{suffix}")
        if len(report.candidates) > 120:
            lines.append(f"... 还有 {len(report.candidates) - 120} 项未显示")
        lines.append("")
    if report.warnings:
        lines.append("提示：")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)
