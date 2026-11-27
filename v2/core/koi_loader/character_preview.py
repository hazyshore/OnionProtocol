from __future__ import annotations


from app.i18n import tr
import json
import hashlib
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

from .card_resource_linker import CardResourceLinkReport
from .character_assembly import ApproximateAssemblyReport, build_approximate_assembly, scan_game_base_resources
from .character_data import load_character_edit_info
from .component_locator import CardComponentPreviewReport, build_card_component_preview_report, component_kind_label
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
    status_label: str = tr("report.characterautopreviewreport.text_3e3c8068bb")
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
    route_label: str = tr("report.charactersmartpreviewreport.text_acd4540f2a")
    route_reason: str = ""
    preview_level: str = tr("report.characterautopreviewreport.text_3e3c8068bb")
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
        return tr("report.status_from_score.text_afe0a1752c")
    if score >= 45 and (loaded_components >= 2 or body):
        return tr("report.status_from_score.text_a4bc4a40be")
    if loaded_components > 0 or body:
        return tr("report.status_from_score.text_5bd04801bb")
    return tr("report.characterautopreviewreport.text_3e3c8068bb")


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
        report.warnings.append(tr("report.build_character_auto_preview.text_8f7a3bdedc", value1=exc))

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
                    tr("report.build_character_auto_preview.text_c692f056b5", value1=base_library.candidate_count, value2=base_library.mesh_object_count, value3=cache_path)
                )
            else:
                report.warnings.append(tr("report.build_character_auto_preview.text_023f4127ff"))
        except Exception as exc:
            report.warnings.append(tr("report.build_character_auto_preview.text_9e1cb26e70", value1=exc))
            try:
                base_index = scan_game_base_resources(game_root, game=game)
                if base_index.candidate_count:
                    report.warnings.append(tr("report.build_character_auto_preview.text_396836b501", value1=base_index.candidate_count))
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
                report.warnings.append(tr("report.build_character_auto_preview.text_8c2a9cb18f", value1=len(base_objs)))
            report.warnings.extend(base_export.warnings[:20])
        except Exception as exc:
            report.warnings.append(tr("report.build_character_auto_preview.text_115666c29c", value1=exc))

    kinds = []
    for cand in component_report.candidates:
        if cand.preview_ready and cand.component_kind:
            kinds.append(component_kind_label(cand.component_kind))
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
            report.warnings.append(tr("report.build_character_auto_preview.text_8e364173fa", value1=exc))
    if not report.obj_paths:
        report.warnings.append(tr("report.build_character_auto_preview.text_9b3db06188"))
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
    label = tr("report.route_for_report.text_d285886c5b")
    reason = tr("report.route_for_report.text_15d70d7bcf")
    next_action = tr("report.route_for_report.text_4d3514a968")

    if report.linked_required_count > 0:
        fallback.append(tr("report.route_for_report.text_dbba1b8ddb"))
        if report.linked_resolved_count > 0:
            route = "zipmod_mixed"
            label = tr("report.route_for_report.text_fb77b5d94b")
            reason = tr("report.route_for_report.text_850251b209")
            next_action = tr("report.route_for_report.text_a20e37d247")
        else:
            route = "zipmod_missing_fallback"
            label = tr("report.route_for_report.text_d6697ea820")
            reason = tr("report.route_for_report.text_9377c534b1")
            next_action = tr("report.route_for_report.text_aadf7fc63c")
            missing_notes.append(tr("report.route_for_report.text_e23c44802f"))
    else:
        fallback.append(tr("report.route_for_report.text_119f9f6207"))
        if report.base_resource_mesh_count > 0 or report.base_resource_candidate_count > 0:
            route = "game_base"
            label = tr("report.route_for_report.text_d3c4caf051")
            reason = tr("report.route_for_report.text_a5b1e8ea78")
            next_action = tr("report.route_for_report.text_1f08d9e3c7")
        elif report.body_available:
            route = "body_placeholder"
            label = tr("report.route_for_report.text_7fbcf17f26")
            reason = tr("report.route_for_report.text_bcfb8719a8")
            next_action = tr("report.route_for_report.text_d5798819d8")
            missing_notes.append(tr("report.route_for_report.text_9983dd9819"))
        else:
            route = "image_only_or_failed"
            label = tr("report.route_for_report.text_bed7c6bb4c")
            reason = tr("report.route_for_report.text_a2d549ec51")
            next_action = tr("report.route_for_report.text_0151c4760d")

    if report.missing_guid_count > 0:
        missing_notes.append(tr("report.route_for_report.text_2f10d92359", value1=report.missing_guid_count))
    if not report.glb_path:
        fallback.append(tr("report.route_for_report.text_3759b90069"))
    else:
        fallback.append(tr("report.route_for_report.text_33bf70965d"))
    if report.obj_paths:
        fallback.append(tr("report.route_for_report.text_9d1fe1a9cc", value1=len(report.obj_paths)))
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
        tr("report.character_smart_preview_report_to_text.text_10c4193ccb"),
        tr("report.character_smart_preview_report_to_text.text_fc889159aa", value1=auto.card_file_name),
        tr("report.character_smart_preview_report_to_text.text_417c47a3fd", value1=auto.card_path),
        tr("report.character_smart_preview_report_to_text.text_7500f8aa9d", value1=auto.game.upper()),
        tr("report.character_smart_preview_report_to_text.text_ad48b0b329", value1=auto.character_name or '-'),
        tr("report.character_smart_preview_report_to_text.text_973121c630", value1=auto.nickname or '-'),
        tr("report.character_smart_preview_report_to_text.text_446a527e1c", value1=report.route_label),
        tr("report.character_smart_preview_report_to_text.text_3247b82611", value1=report.route_reason),
        tr("report.character_smart_preview_report_to_text.text_7a6e0972f4", value1=auto.status_label),
        tr("report.character_smart_preview_report_to_text.text_429c3b558a", value1=auto.completeness_percent),
        tr("report.character_smart_preview_report_to_text.text_3c144baf8c", value1=tr("report.scene_info_to_text.text_30160a21b9") if report.can_open_3d else tr("report.scene_info_to_text.text_8bf5c10ad9")),
        tr("report.character_smart_preview_report_to_text.text_aada11637c", value1=tr("report.material_preview_report_to_text.text_e91365cf9e") if report.can_use_enhanced_viewer else tr("report.material_preview_report_to_text.text_beff4a1cd1")),
        tr("report.character_smart_preview_report_to_text.text_aaf5141240", value1=auto.output_dir),
        tr("report.character_smart_preview_report_to_text.text_799a25ce70", value1=report.cache_key),
        f"Manifest：{report.cache_manifest_path or '-'}",
        tr("report.character_smart_preview_report_to_text.text_c264595ee1", value1=report.preview_summary_path or '-'),
        "",
        tr("report.character_smart_preview_report_to_text.text_d39f00f26c"),
    ]
    for item in report.fallback_chain:
        lines.append(f"- {item}")
    lines.extend([
        "",
        tr("report.character_auto_preview_report_to_text.text_9cdc5bc086"),
        tr("report.character_auto_preview_report_to_text.text_9db74437a4", value1=auto.linked_required_count),
        tr("report.character_auto_preview_report_to_text.text_fbbf4edfd5", value1=auto.linked_resolved_count),
        tr("report.character_auto_preview_report_to_text.text_4be37ae40e", value1=auto.missing_guid_count),
        tr("report.character_auto_preview_report_to_text.text_4a960a2f27", value1=auto.preview_ready_count),
        tr("report.character_auto_preview_report_to_text.text_1977a99cbd", value1=auto.loaded_component_count),
        tr("report.character_auto_preview_report_to_text.text_34f9fe472e", value1=auto.base_resource_candidate_count),
        tr("report.character_auto_preview_report_to_text.text_dfcad57fed", value1=auto.base_resource_mesh_count),
        tr("report.character_auto_preview_report_to_text.text_233788793e", value1=tr("report.character_auto_preview_report_to_text.text_79c74f41ca") if auto.body_available else tr("report.character_auto_preview_report_to_text.text_3c04f9eb8b")),
        f"- GLB：{auto.glb_path or '-'}",
        "",
    ])
    if auto.loaded_part_kinds:
        lines.append(tr("report.character_smart_preview_report_to_text.text_d4595943e4"))
        lines.extend(f"- {kind}" for kind in auto.loaded_part_kinds)
        lines.append("")
    if auto.missing_guids:
        lines.append(tr("report.character_smart_preview_report_to_text.text_61a1708112"))
        for guid in auto.missing_guids[:80]:
            lines.append(f"- {guid}")
        if len(auto.missing_guids) > 80:
            lines.append(tr("report.character_smart_preview_report_to_text.text_d018e8db19", value1=len(auto.missing_guids) - 80))
        lines.append("")
    if report.missing_resource_notes:
        lines.append(tr("report.character_smart_preview_report_to_text.text_50f94b470f"))
        for note in report.missing_resource_notes:
            lines.append(f"- {note}")
        lines.append("")
    if auto.obj_paths:
        lines.append(tr("report.character_smart_preview_report_to_text.text_510a3f31b7"))
        for path in auto.obj_paths[:80]:
            lines.append(f"- {path}")
        if len(auto.obj_paths) > 80:
            lines.append(tr("report.character_smart_preview_report_to_text.text_d018e8db19", value1=len(auto.obj_paths) - 80))
        lines.append("")
    lines.append(tr("report.character_smart_preview_report_to_text.text_025837508a"))
    lines.append(f"- {report.recommended_next_action}")
    if auto.warnings:
        lines.append("")
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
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
        tr("report.character_auto_preview_report_to_text.text_ad7031f9f6"),
        tr("report.character_smart_preview_report_to_text.text_fc889159aa", value1=report.card_file_name),
        tr("report.character_smart_preview_report_to_text.text_417c47a3fd", value1=report.card_path),
        tr("report.character_smart_preview_report_to_text.text_7500f8aa9d", value1=report.game.upper()),
        tr("report.character_smart_preview_report_to_text.text_ad48b0b329", value1=report.character_name or '-'),
        tr("report.character_smart_preview_report_to_text.text_973121c630", value1=report.nickname or '-'),
        tr("report.character_smart_preview_report_to_text.text_7a6e0972f4", value1=report.status_label),
        tr("report.character_smart_preview_report_to_text.text_429c3b558a", value1=report.completeness_percent),
        tr("report.character_auto_preview_report_to_text.text_4f432b2f12", value1=report.output_dir),
        "",
        tr("report.character_auto_preview_report_to_text.text_9cdc5bc086"),
        tr("report.character_auto_preview_report_to_text.text_9db74437a4", value1=report.linked_required_count),
        tr("report.character_auto_preview_report_to_text.text_fbbf4edfd5", value1=report.linked_resolved_count),
        tr("report.character_auto_preview_report_to_text.text_4be37ae40e", value1=report.missing_guid_count),
        tr("report.character_auto_preview_report_to_text.text_4a960a2f27", value1=report.preview_ready_count),
        tr("report.character_auto_preview_report_to_text.text_1977a99cbd", value1=report.loaded_component_count),
        tr("report.character_auto_preview_report_to_text.text_34f9fe472e", value1=report.base_resource_candidate_count),
        tr("report.character_auto_preview_report_to_text.text_dfcad57fed", value1=report.base_resource_mesh_count),
        tr("report.character_auto_preview_report_to_text.text_3126999ae4", value1=report.base_resource_index_path or '-'),
        tr("report.character_auto_preview_report_to_text.text_233788793e", value1=tr("report.character_auto_preview_report_to_text.text_79c74f41ca") if report.body_available else tr("report.character_auto_preview_report_to_text.text_3c04f9eb8b")),
        f"- GLB：{report.glb_path or '-'}",
        "",
    ]
    if report.loaded_part_kinds:
        lines.append(tr("report.character_smart_preview_report_to_text.text_d4595943e4"))
        lines.extend(f"- {kind}" for kind in report.loaded_part_kinds)
        lines.append("")
    if report.missing_guids:
        lines.append(tr("report.character_smart_preview_report_to_text.text_61a1708112"))
        for guid in report.missing_guids[:80]:
            lines.append(f"- {guid}")
        if len(report.missing_guids) > 80:
            lines.append(tr("report.character_smart_preview_report_to_text.text_d018e8db19", value1=len(report.missing_guids) - 80))
        lines.append("")
    if report.obj_paths:
        lines.append(tr("report.character_smart_preview_report_to_text.text_510a3f31b7"))
        for path in report.obj_paths[:80]:
            lines.append(f"- {path}")
        if len(report.obj_paths) > 80:
            lines.append(tr("report.character_smart_preview_report_to_text.text_d018e8db19", value1=len(report.obj_paths) - 80))
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        for warning in _unique(report.warnings)[:120]:
            lines.append(f"- {warning}")
    return "\n".join(lines)
