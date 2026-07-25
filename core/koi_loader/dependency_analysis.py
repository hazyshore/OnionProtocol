from __future__ import annotations


from app.i18n import tr
from pathlib import Path
from typing import Dict, Iterable, List

from .dependency_reader import extract_plugin_records_from_card, extract_requirements_from_card
from .models import DependencyCheckResult, DependencyResolution, ModRequirement, ZipmodInfo, ZipmodScanResult
from .material_shader_resolver import MaterialShaderResolver, extract_material_shader_requirements_from_card
from .zipmod_cache import load_global_zipmod_scan, scan_zipmods_result_cached
from .zipmod_dependency_resolver import ZipmodDependencyResolver


def _dedupe_requirements(requirements: Iterable[ModRequirement]) -> List[ModRequirement]:
    by_guid: Dict[str, ModRequirement] = {}
    for req in requirements:
        guid = req.guid.strip().lower()
        if not guid:
            continue
        by_guid.setdefault(guid, req)
    return [by_guid[g] for g in sorted(by_guid)]


def _scan_with_global_index(root: str | Path | None, source_key: str | None):
    if not root or not str(root).strip():
        return None
    path = Path(root)
    if not path.is_dir():
        return scan_zipmods_result_cached(path)
    if source_key:
        scan = load_global_zipmod_scan(source_key, path)
        if scan is not None:
            return scan
    scan = scan_zipmods_result_cached(path)
    scan.warnings.append(tr("report.scan_index.text_26e3b0f467"))
    return scan


def analyze_card_mod_dependencies(
    card_path: str | Path,
    game_mods_path: str | Path,
    repository_path: str | Path | None = None,
    *,
    game: str = "kk",
    game_scan: ZipmodScanResult | None = None,
    repo_scan: ZipmodScanResult | None = None,
    collect_plugin_records: bool = True,
) -> DependencyCheckResult:
    card = Path(card_path)
    raw_game_mods_path = str(game_mods_path or "").strip()
    game_mods = Path(raw_game_mods_path) if raw_game_mods_path else None
    repo = Path(repository_path) if repository_path and str(repository_path).strip() else None

    required = _dedupe_requirements(extract_requirements_from_card(card))
    shader_required = extract_material_shader_requirements_from_card(card)
    plugin_records = _dedupe_requirements(extract_plugin_records_from_card(card)) if collect_plugin_records else []
    game_key = f"{(game or 'kk').lower()}_mods"
    game_scan = game_scan or _scan_with_global_index(game_mods, game_key)
    if game_scan is None:
        game_scan = ZipmodScanResult(root=raw_game_mods_path)
    repo_scan = repo_scan or (_scan_with_global_index(repo, "mod_repository") if repo and str(repo).strip() else None)
    repo_index: Dict[str, ZipmodInfo] = repo_scan.index if repo_scan else {}

    installed: list[ModRequirement] = []
    missing: list[ModRequirement] = []
    available: list[ModRequirement] = []
    not_found: list[ModRequirement] = []
    resolutions: dict[str, DependencyResolution] = {}
    resolver = ZipmodDependencyResolver()
    shader_resolver = MaterialShaderResolver()
    shader_resolutions = {}

    for req in required:
        req_key = str(req.guid or "").strip().lower()
        game_resolution = resolver.resolve(
            game_scan,
            req,
            source="game",
            confirmed_status="installed",
            allow_guid_only_installed=True,
            skip_structured_validation=True,
        )
        if game_resolution.status == "installed":
            installed.append(req)
            resolutions[req_key] = game_resolution
            continue
        missing.append(req)
        repo_resolution = resolver.resolve(
            repo_scan,
            req,
            source="repository",
            confirmed_status="available",
            allow_guid_only_installed=False,
        )
        if repo_resolution.status == "available":
            available.append(req)
            resolutions[req_key] = repo_resolution
        elif repo_resolution.status == "not_found":
            not_found.append(req)
            resolutions[req_key] = repo_resolution
        else:
            not_found.append(req)
            resolutions[req_key] = repo_resolution

    warnings: list[str] = []
    if plugin_records:
        warnings.append(
            tr("report.analyze_card_mod_dependencies.text_58947a37f8", value1=len(plugin_records))
        )
    for shader_req in shader_required:
        shader_key = str(shader_req.shader_name or "").strip().lower()
        game_shader = shader_resolver.resolve(game_scan, shader_req, source="game", confirmed_status="installed")
        if game_shader.status in {"builtin", "installed"}:
            shader_resolutions[shader_key] = game_shader
            continue
        repo_shader = shader_resolver.resolve(repo_scan, shader_req, source="repository", confirmed_status="available")
        if (
            repo_shader.status == "not_found"
            and str(getattr(game_shader, "diagnostic_code", "") or "")
            == "index_metadata_missing"
        ):
            shader_resolutions[shader_key] = game_shader
        else:
            shader_resolutions[shader_key] = repo_shader
    if shader_required:
        unmatched_shader_count = sum(1 for item in shader_resolutions.values() if item.status == "not_found")
        warnings.append(
            tr("report.analyze_card_mod_dependencies.text_86f7b2cacd", value1=len(shader_required), value2=unmatched_shader_count)
        )
    if not required:
        if plugin_records:
            warnings.append(
                tr("report.analyze_card_mod_dependencies.text_bc939c320d")
            )
        else:
            warnings.append(tr("report.analyze_card_mod_dependencies.text_f8127f646d"))
    if not raw_game_mods_path:
        warnings.append(tr("report.analyze_card_mod_dependencies.text_4f8e4d1b39"))
    if repo is None or not str(repo).strip():
        warnings.append(tr("report.analyze_scene_mod_dependencies.text_1e2033d529"))
    for item in getattr(game_scan, "warnings", []) or []:
        warnings.append(tr("report.scene_dependency_report_to_text.text_cc91c48e01", value1=item))
    if repo_scan:
        for item in getattr(repo_scan, "warnings", []) or []:
            warnings.append(tr("report.batch_report_to_text.text_e4b5ffb6e5", value1=item))

    return DependencyCheckResult(
        card_path=str(card),
        game=game,
        game_mods_path=raw_game_mods_path,
        repository_path=str(repo) if repo else "",
        card_type="character",
        required=required,
        installed=installed,
        missing=missing,
        available=available,
        not_found=not_found,
        game_duplicates=game_scan.duplicates,
        repo_duplicates=repo_scan.duplicates if repo_scan else [],
        game_bad_files=game_scan.bad_files,
        repo_bad_files=repo_scan.bad_files if repo_scan else [],
        repo_index=repo_index,
        game_index=game_scan.index,
        warnings=warnings,
        resolutions=resolutions,
        shader_required=shader_required,
        shader_resolutions=shader_resolutions,
    )


_MATCH_METHOD_LABELS = {
    "exact": tr("report.module.text_0a3c2fb2a4"),
    "strip_known_marker": tr("report.module.text_eedbe5f262"),
    "trim_first": tr("report.module.text_25a0d27a1d"),
    "trim_first_after_marker": tr("report.module.text_4a04a23bcd"),
    "migration_info": tr("report.module.text_5fcf22a1fa"),
    "strip_known_marker+migration_info": tr("report.module.text_480d8d3cf3"),
    "trim_first+migration_info": tr("report.module.text_4a5d3aa542"),
    "trim_first_after_marker+migration_info": tr("report.module.text_b1d96e1b23"),
}


def dependency_resolution_label(method: str) -> str:
    method = str(method or "").strip()
    return _MATCH_METHOD_LABELS.get(method, method or "-")

_SOURCE_LABELS = {
    "uar_modid": tr("report.module.text_d9f40b7c95"),
    "uar_modid_binary": tr("report.module.text_d5762068b9"),
    "uar_binary": tr("report.module.text_ba53304d5f"),
    "clothes_modid": tr("report.module.text_4fb319e713"),
    "png_extra_modid": tr("report.module.text_2728ec1918"),
    "coordinate_modid": tr("report.module.text_4fb319e713"),
}


def dependency_source_label(source: str) -> str:
    source = str(source or "").strip()
    return _SOURCE_LABELS.get(source.lower(), source or "-")


def dependency_resolution_note(report: DependencyCheckResult, req: ModRequirement) -> str:
    resolution = report.resolution_for(getattr(req, "guid", ""))
    if resolution is None or resolution.status == "not_found":
        return ""
    parts: list[str] = []
    source_label = dependency_source_label(getattr(req, "source", ""))
    if source_label and source_label != "-":
        parts.append(tr("report.dependency_resolution_note.text_4996693a9b", value1=source_label))
    if getattr(req, "local_slot", ""):
        parts.append(f"LocalSlot：{getattr(req, 'local_slot', '')}")
    if resolution.matched_guid and resolution.matched_guid != resolution.guid:
        parts.append(tr("report.add_section.text_bf154f552f", value1=resolution.matched_guid))
    if resolution.primary_guid and resolution.primary_guid not in {resolution.guid, resolution.matched_guid}:
        parts.append(tr("report.add_section.text_975e7460ac", value1=resolution.primary_guid))
    method_label = dependency_resolution_label(resolution.match_method)
    if method_label and method_label != tr("report.module.text_0a3c2fb2a4"):
        parts.append(tr("report.add_section.text_0d3dd76e2b", value1=method_label))
    if getattr(resolution, "candidate_count", 0):
        parts.append(tr("report.dependency_resolution_note.text_7a2f7d02c4", value1=getattr(resolution, 'candidate_count', 0)))
    if getattr(resolution, "validation_status", "") == "confirmed":
        confirmed = []
        if getattr(resolution, "confirmed_category", ""):
            confirmed.append(f"Category={getattr(resolution, 'confirmed_category', '')}")
        if getattr(resolution, "confirmed_slot", ""):
            confirmed.append(f"Slot={getattr(resolution, 'confirmed_slot', '')}")
        if confirmed:
            parts.append(tr("report.dependency_resolution_note.text_027da70b02") + " ".join(confirmed))
    diagnostic = str(getattr(resolution, "diagnostic", "") or "").strip()
    if diagnostic:
        parts.append(diagnostic)
    return " | ".join(parts)
