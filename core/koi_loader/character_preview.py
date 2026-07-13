from __future__ import annotations

import json
import hashlib
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

from .card_resource_linker import CardResourceLinkReport
from .character_assembly import ApproximateAssemblyReport, build_approximate_assembly, scan_game_base_resources
from .character_data import load_character_edit_info
from .component_locator import CardComponentPreviewReport, build_card_component_preview_report
from .gltf_preview import export_obj_paths_to_glb
from .game_resource_index import (
    scan_game_resource_library,
    export_game_base_preview_meshes,
    save_game_resource_library,
    default_game_resource_cache_path,
)


@dataclass
class CharacterPreviewPart:
    kind: str
    name: str
    obj_path: str
    source: str = ""
    guid: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CharacterAutoPreviewReport:
    """Stage-6 role-card driven approximate preview report.

    This is deliberately a *preview generator* report, not a promise of exact
    in-game rendering.  It links card requirements to local resources, generates
    a safe procedural body placeholder, exports previewable component Mesh OBJ
    files and optionally writes a simple GLB bridge for the enhanced viewer.
    """

    card_path: str
    card_file_name: str
    game: str = "kk"
    output_dir: str = ""
    status_label: str = "失败"
    completeness_percent: int = 0
    character_name: str = ""
    nickname: str = ""
    body_available: bool = False
    linked_required_count: int = 0
    linked_resolved_count: int = 0
    missing_guid_count: int = 0
    preview_ready_count: int = 0
    loaded_component_count: int = 0
    loaded_part_kinds: List[str] = field(default_factory=list)
    base_resource_index_path: str = ""
    base_resource_mesh_count: int = 0
    base_resource_candidate_count: int = 0
    missing_guids: List[str] = field(default_factory=list)
    obj_paths: List[str] = field(default_factory=list)
    glb_path: str = ""
    component_report: CardComponentPreviewReport | None = None
    link_report: CardResourceLinkReport | None = None
    assembly_report: ApproximateAssemblyReport | None = None
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["component_report"] = self.component_report.to_dict() if self.component_report else None
        data["link_report"] = self.link_report.to_dict() if self.link_report else None
        data["assembly_report"] = self.assembly_report.to_dict() if self.assembly_report else None
        return data


@dataclass
class CharacterSmartPreviewReport:
    """Step-3 intelligent one-click preview report.

    This wraps the existing approximate preview report with route selection,
    cache metadata and a user-facing fallback chain.  It is still read-only and
    intentionally describes an approximate preview rather than exact in-game
    rendering.
    """

    auto_report: CharacterAutoPreviewReport
    chosen_route: str = "unknown"
    route_label: str = "未知路线"
    route_reason: str = ""
    preview_level: str = "失败"
    can_open_3d: bool = False
    can_use_enhanced_viewer: bool = False
    cache_key: str = ""
    cache_manifest_path: str = ""
    preview_summary_path: str = ""
    recommended_next_action: str = ""
    fallback_chain: List[str] = field(default_factory=list)
    missing_resource_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "chosen_route": self.chosen_route,
            "route_label": self.route_label,
            "route_reason": self.route_reason,
            "preview_level": self.preview_level,
            "can_open_3d": self.can_open_3d,
            "can_use_enhanced_viewer": self.can_use_enhanced_viewer,
            "cache_key": self.cache_key,
            "cache_manifest_path": self.cache_manifest_path,
            "preview_summary_path": self.preview_summary_path,
            "recommended_next_action": self.recommended_next_action,
            "fallback_chain": list(self.fallback_chain),
            "missing_resource_notes": list(self.missing_resource_notes),
            "auto_report": self.auto_report.to_dict(),
        }


def _safe_percent(value: float) -> int:
    return max(0, min(100, int(round(value))))


def _unique(values) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _status_from_score(score: int, loaded_components: int, missing_count: int, body: bool) -> str:
    if score >= 75 and loaded_components >= 5 and missing_count == 0 and body:
        return "完整预览"
    if score >= 45 and (loaded_components >= 2 or body):
        return "部分预览"
    if loaded_components > 0 or body:
        return "部件预览"
    return "失败"


def build_character_auto_preview(
    card_path: str | Path,
    game_mods_path: str | Path | None = None,
    repository_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    *,
    game_root: str | Path = "",
    game: str = "kk",
    max_components: int = 18,
    export_glb: bool = True,
) -> CharacterAutoPreviewReport:
    """Build a stage-6 card-driven approximate preview.

    Pipeline:
    card -> requirements -> local zipmods -> component candidates -> procedural
    body + component OBJ cache -> optional GLB.  It is read-only with respect to
    the original card and zipmods.
    """
    card = Path(card_path)
    out = Path(output_dir) if output_dir else card.parent / f"{card.stem}_koi_auto_preview"
    out.mkdir(parents=True, exist_ok=True)
    report = CharacterAutoPreviewReport(
        card_path=str(card),
        card_file_name=card.name,
        game=game,
        output_dir=str(out),
    )
    try:
        info = load_character_edit_info(card)
        report.character_name = info.display_name or ""
        report.nickname = info.nickname or ""
    except Exception as exc:
        report.warnings.append(f"角色基础信息读取失败，仍继续尝试预览资源：{exc}")

    component_report = build_card_component_preview_report(
        card,
        game_mods_path,
        repository_path,
        game=game,
        deep_unity=True,
        max_zipmods=36,
        max_objects_per_bundle=260,
    )
    report.component_report = component_report
    report.link_report = component_report.link_report
    if component_report.link_report:
        link = component_report.link_report
        report.linked_required_count = link.required_count
        report.linked_resolved_count = link.installed_count + link.repository_count
        report.missing_guid_count = link.missing_count
        report.missing_guids = [item.guid for item in link.links if item.status == "missing"][:300]
    report.preview_ready_count = component_report.preview_ready_count

    base_library = None
    if game_root:
        try:
            base_library = scan_game_resource_library(game_root, game=game, deep_unity=True, max_files=30000, max_bundles=90, max_objects_per_bundle=180)
            report.base_resource_candidate_count = base_library.candidate_count
            cache_path = default_game_resource_cache_path(game)
            save_game_resource_library(cache_path, base_library)
            report.base_resource_index_path = str(cache_path)
            if base_library.candidate_count:
                report.warnings.append(
                    f"已建立游戏本体资源索引：候选 {base_library.candidate_count} 项，Mesh {base_library.mesh_object_count}，缓存 {cache_path}。"
                )
            else:
                report.warnings.append("未找到明显的游戏本体资源候选，仍使用程序化基础人体占位。")
        except Exception as exc:
            report.warnings.append(f"游戏本体资源索引建立失败：{exc}")
            try:
                base_index = scan_game_base_resources(game_root, game=game)
                if base_index.candidate_count:
                    report.warnings.append(f"已回退到路径级基础资源候选扫描：{base_index.candidate_count} 项。")
            except Exception:
                pass

    assembly = build_approximate_assembly(
        component_report,
        out,
        game_root=game_root,
        game=game,
        include_body=True,
        max_components=max_components,
    )
    report.assembly_report = assembly
    report.obj_paths = [path for path in assembly.all_obj_paths if Path(path).exists()]
    report.body_available = bool(assembly.base_body_paths)
    report.loaded_component_count = len([path for path in assembly.component_obj_paths if Path(path).exists()])

    # Step-2 game-base resource fallback: if no zipmod Mesh was loaded, try to export
    # a small set of body/head/eye/clothing candidates from the game resource index.
    # This is still a candidate preview, not automatic accurate character assembly.
    if base_library is not None and report.loaded_component_count == 0:
        try:
            base_export = export_game_base_preview_meshes(base_library, out / "game_base_preview", max_meshes=8)
            base_objs = [item.output_path for item in base_export.items if item.ok and item.output_path and Path(item.output_path).exists()]
            if base_objs:
                report.obj_paths.extend(base_objs)
                report.base_resource_mesh_count = len(base_objs)
                report.loaded_component_count += len(base_objs)
                report.warnings.append(f"未找到 zipmod 可预览部件，已使用游戏本体资源候选 Mesh {len(base_objs)} 个生成预览。")
            report.warnings.extend(base_export.warnings[:20])
        except Exception as exc:
            report.warnings.append(f"游戏本体资源候选 Mesh 导出失败：{exc}")

    kinds = []
    for cand in component_report.candidates:
        if cand.preview_ready and cand.component_kind:
            kinds.append(cand.component_kind)
    report.loaded_part_kinds = _unique(kinds)[:24]

    # Completeness is a practical preview score, not a truth claim.  It weighs
    # dependency resolution, previewable components, generated parts and the
    # existence of a body placeholder.
    deps_score = 0.0
    if report.linked_required_count:
        deps_score = 35.0 * min(1.0, report.linked_resolved_count / max(report.linked_required_count, 1))
    elif component_report.candidates:
        deps_score = 12.0
    mesh_score = 30.0 * min(1.0, report.loaded_component_count / max(6, min(max_components, 12)))
    body_score = 20.0 if report.body_available else 0.0
    variety_score = 15.0 * min(1.0, len(report.loaded_part_kinds) / 5.0)
    report.completeness_percent = _safe_percent(deps_score + mesh_score + body_score + variety_score)
    report.status_label = _status_from_score(
        report.completeness_percent,
        report.loaded_component_count,
        report.missing_guid_count,
        report.body_available,
    )
    report.warnings.extend(component_report.warnings[:40])
    report.warnings.extend(assembly.warnings[:40])

    if export_glb and report.obj_paths:
        try:
            glb_path = out / f"{card.stem}_approx_preview.glb"
            export_obj_paths_to_glb(report.obj_paths[:64], glb_path, title=f"OnionKoi {card.stem} Approx Preview")
            report.glb_path = str(glb_path)
        except Exception as exc:
            report.warnings.append(f"自动 GLB 导出失败：{exc}")
    if not report.obj_paths:
        report.warnings.append("没有生成可预览 OBJ。请确认 UnityPy 可用，且相关 zipmod 中存在可读取 Mesh。")
    return report


def _card_cache_key(card: Path, game: str) -> str:
    try:
        stat = card.stat()
        payload = f"{card.resolve()}|{stat.st_size}|{int(stat.st_mtime)}|{game}".encode("utf-8", "replace")
    except Exception:
        payload = f"{card}|{game}|{time.time()}".encode("utf-8", "replace")
    return hashlib.sha1(payload).hexdigest()[:16]


def _default_smart_preview_output_dir(card: Path, game: str) -> Path:
    key = _card_cache_key(card, game)
    return card.parent / f"{card.stem}_koi_smart_preview_{key}"


def _route_for_report(report: CharacterAutoPreviewReport) -> tuple[str, str, str, list[str], list[str], str]:
    """Choose a user-facing preview route from the generated assets."""
    fallback: list[str] = []
    missing_notes: list[str] = []
    route = "failed"
    label = "预览失败"
    reason = "没有生成可用预览资源。"
    next_action = "请检查 UnityPy、游戏路径、Mods 目录、Mod 仓库配置，以及当前系统是否支持 PySide6 QOpenGLWidget。"

    if report.linked_required_count > 0:
        fallback.append("检测到 zipmod 依赖，优先使用 zipmod 资源路线。")
        if report.linked_resolved_count > 0:
            route = "zipmod_mixed"
            label = "zipmod + 本体混合预览"
            reason = "角色卡存在 zipmod 依赖，并且本地已找到部分或全部依赖资源。"
            next_action = "可在诊断输出目录查看部件列表、缺失 GUID 和生成的 OBJ/GLB。"
        else:
            route = "zipmod_missing_fallback"
            label = "zipmod 缺失回退预览"
            reason = "角色卡存在 zipmod 依赖，但本地没有找到可关联 zipmod。已回退到基础人体/本体候选。"
            next_action = "建议先在卡片浏览器中检查并补齐缺失 zipmod。"
            missing_notes.append("zipmod 依赖未解析到本地资源，预览完整度会较低。")
    else:
        fallback.append("未检测到 zipmod 依赖，切换到游戏本体资源路线。")
        if report.base_resource_mesh_count > 0 or report.base_resource_candidate_count > 0:
            route = "game_base"
            label = "游戏本体资源预览"
            reason = "该卡未检测到 zipmod 依赖，已尝试使用 KK/KKS 游戏本体资源候选生成预览。"
            next_action = "如果预览不完整，可重建本体资源索引或确认游戏根目录设置。"
        elif report.body_available:
            route = "body_placeholder"
            label = "基础人体占位预览"
            reason = "该卡未检测到 zipmod 依赖，也没有找到可导出的本体 Mesh，已生成程序化基础人体占位。"
            next_action = "需要建立游戏本体资源索引，才能进一步支持无 zipmod 角色卡。"
            missing_notes.append("未找到可用本体 Mesh，当前只显示基础人体占位。")
        else:
            route = "image_only_or_failed"
            label = "图片/报告回退"
            reason = "未生成 3D 资源，只能查看角色卡图片和预览报告。"
            next_action = "请确认 UnityPy 已安装，并检查游戏路径与资源索引。"

    if report.missing_guid_count > 0:
        missing_notes.append(f"仍有 {report.missing_guid_count} 个 GUID 未找到。")
    if not report.glb_path:
        fallback.append("未生成 GLB 时，会回退到 OBJ 组合或轻量预览。")
    else:
        fallback.append("已生成 GLB，优先使用增强 3D 预览。")
    if report.obj_paths:
        fallback.append(f"已生成 {len(report.obj_paths)} 个 OBJ，可用于轻量/组合预览。")
    return route, label, reason, fallback, missing_notes, next_action


def build_character_smart_preview(
    card_path: str | Path,
    game_mods_path: str | Path | None = None,
    repository_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    *,
    game_root: str | Path = "",
    game: str = "kk",
    max_components: int = 24,
    export_glb: bool = True,
) -> CharacterSmartPreviewReport:
    """Build the step-3 intelligent one-click approximate preview.

    It automatically chooses the best available route among zipmod resources,
    game-base resources, body placeholder and report-only fallback.  The result
    contains the original auto-preview report plus route/fallback metadata.
    """
    card = Path(card_path)
    out = Path(output_dir) if output_dir else _default_smart_preview_output_dir(card, game)
    out.mkdir(parents=True, exist_ok=True)
    auto = build_character_auto_preview(
        card,
        game_mods_path,
        repository_path,
        out,
        game_root=game_root,
        game=game,
        max_components=max_components,
        export_glb=export_glb,
    )
    route, label, reason, fallback, missing_notes, next_action = _route_for_report(auto)
    preview_level = auto.status_label
    smart = CharacterSmartPreviewReport(
        auto_report=auto,
        chosen_route=route,
        route_label=label,
        route_reason=reason,
        preview_level=preview_level,
        can_open_3d=bool(auto.obj_paths or auto.glb_path),
        can_use_enhanced_viewer=bool(auto.obj_paths or auto.glb_path),
        cache_key=_card_cache_key(card, game),
        recommended_next_action=next_action,
        fallback_chain=fallback,
        missing_resource_notes=missing_notes,
    )
    manifest = out / "smart_preview_manifest.json"
    summary = out / "smart_preview_summary.txt"
    smart.cache_manifest_path = str(manifest)
    smart.preview_summary_path = str(summary)
    manifest.write_text(character_smart_preview_report_to_json(smart), encoding="utf-8")
    summary.write_text(character_smart_preview_report_to_text(smart), encoding="utf-8")
    return smart


def character_smart_preview_report_to_json(report: CharacterSmartPreviewReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_character_smart_preview_report(path: str | Path, report: CharacterSmartPreviewReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(character_smart_preview_report_to_json(report), encoding="utf-8")


def character_smart_preview_report_to_text(report: CharacterSmartPreviewReport) -> str:
    auto = report.auto_report
    lines = [
        "智能一键完整近似预览报告",
        f"卡片：{auto.card_file_name}",
        f"路径：{auto.card_path}",
        f"游戏：{auto.game.upper()}",
        f"角色名：{auto.character_name or '-'}",
        f"昵称：{auto.nickname or '-'}",
        f"预览路线：{report.route_label}",
        f"路线说明：{report.route_reason}",
        f"预览状态：{auto.status_label}",
        f"完整度：{auto.completeness_percent}%",
        f"可打开 3D：{'是' if report.can_open_3d else '否'}",
        f"增强预览 GLB：{'可用' if report.can_use_enhanced_viewer else '不可用'}",
        f"缓存目录：{auto.output_dir}",
        f"缓存标识：{report.cache_key}",
        f"Manifest：{report.cache_manifest_path or '-'}",
        f"摘要：{report.preview_summary_path or '-'}",
        "",
        "自动路线：",
    ]
    for item in report.fallback_chain:
        lines.append(f"- {item}")
    lines.extend([
        "",
        "资源概况：",
        f"- 需求 GUID：{auto.linked_required_count}",
        f"- 已解析/可关联：{auto.linked_resolved_count}",
        f"- 未找到：{auto.missing_guid_count}",
        f"- 可直接预览 Mesh：{auto.preview_ready_count}",
        f"- 已加入部件 OBJ：{auto.loaded_component_count}",
        f"- 游戏本体资源候选：{auto.base_resource_candidate_count}",
        f"- 已加入本体候选 Mesh：{auto.base_resource_mesh_count}",
        f"- 基础人体：{'已生成' if auto.body_available else '未生成'}",
        f"- GLB：{auto.glb_path or '-'}",
        "",
    ])
    if auto.loaded_part_kinds:
        lines.append("已识别部件类型：")
        lines.extend(f"- {kind}" for kind in auto.loaded_part_kinds)
        lines.append("")
    if auto.missing_guids:
        lines.append("未找到 GUID：")
        for guid in auto.missing_guids[:80]:
            lines.append(f"- {guid}")
        if len(auto.missing_guids) > 80:
            lines.append(f"... 还有 {len(auto.missing_guids) - 80} 项")
        lines.append("")
    if report.missing_resource_notes:
        lines.append("缺失/回退说明：")
        for note in report.missing_resource_notes:
            lines.append(f"- {note}")
        lines.append("")
    if auto.obj_paths:
        lines.append("预览 OBJ：")
        for path in auto.obj_paths[:80]:
            lines.append(f"- {path}")
        if len(auto.obj_paths) > 80:
            lines.append(f"... 还有 {len(auto.obj_paths) - 80} 项")
        lines.append("")
    lines.append("建议：")
    lines.append(f"- {report.recommended_next_action}")
    if auto.warnings:
        lines.append("")
        lines.append("提示：")
        for warning in _unique(auto.warnings)[:120]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def character_auto_preview_report_to_json(report: CharacterAutoPreviewReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_character_auto_preview_report(path: str | Path, report: CharacterAutoPreviewReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(character_auto_preview_report_to_json(report), encoding="utf-8")


def character_auto_preview_report_to_text(report: CharacterAutoPreviewReport) -> str:
    lines = [
        "角色卡驱动完整近似预览报告",
        f"卡片：{report.card_file_name}",
        f"路径：{report.card_path}",
        f"游戏：{report.game.upper()}",
        f"角色名：{report.character_name or '-'}",
        f"昵称：{report.nickname or '-'}",
        f"预览状态：{report.status_label}",
        f"完整度：{report.completeness_percent}%",
        f"输出目录：{report.output_dir}",
        "",
        "资源概况：",
        f"- 需求 GUID：{report.linked_required_count}",
        f"- 已解析/可关联：{report.linked_resolved_count}",
        f"- 未找到：{report.missing_guid_count}",
        f"- 可直接预览 Mesh：{report.preview_ready_count}",
        f"- 已加入部件 OBJ：{report.loaded_component_count}",
        f"- 游戏本体资源候选：{report.base_resource_candidate_count}",
        f"- 已加入本体候选 Mesh：{report.base_resource_mesh_count}",
        f"- 本体资源索引缓存：{report.base_resource_index_path or '-'}",
        f"- 基础人体：{'已生成' if report.body_available else '未生成'}",
        f"- GLB：{report.glb_path or '-'}",
        "",
    ]
    if report.loaded_part_kinds:
        lines.append("已识别部件类型：")
        lines.extend(f"- {kind}" for kind in report.loaded_part_kinds)
        lines.append("")
    if report.missing_guids:
        lines.append("未找到 GUID：")
        for guid in report.missing_guids[:80]:
            lines.append(f"- {guid}")
        if len(report.missing_guids) > 80:
            lines.append(f"... 还有 {len(report.missing_guids) - 80} 项")
        lines.append("")
    if report.obj_paths:
        lines.append("预览 OBJ：")
        for path in report.obj_paths[:80]:
            lines.append(f"- {path}")
        if len(report.obj_paths) > 80:
            lines.append(f"... 还有 {len(report.obj_paths) - 80} 项")
        lines.append("")
    if report.warnings:
        lines.append("提示：")
        for warning in _unique(report.warnings)[:120]:
            lines.append(f"- {warning}")
    return "\n".join(lines)
