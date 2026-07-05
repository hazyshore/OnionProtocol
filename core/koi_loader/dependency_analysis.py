from __future__ import annotations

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
    scan.warnings.append("未找到匹配的全局 Zipmod 索引，已回退为实时目录扫描。")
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
            f"检测到 PluginListTool/BepInEx 插件记录 {len(plugin_records)} 项，已从 zipmod 缺失统计中排除。"
        )
    for shader_req in shader_required:
        shader_key = str(shader_req.shader_name or "").strip().lower()
        game_shader = shader_resolver.resolve(game_scan, shader_req, source="game", confirmed_status="installed")
        if game_shader.status == "installed":
            shader_resolutions[shader_key] = game_shader
            continue
        repo_shader = shader_resolver.resolve(repo_scan, shader_req, source="repository", confirmed_status="available")
        if repo_shader.status == "not_found" and "重建全局索引" in str(getattr(game_shader, "diagnostic", "") or ""):
            shader_resolutions[shader_key] = game_shader
        else:
            shader_resolutions[shader_key] = repo_shader
    if shader_required:
        missing_shader_count = sum(1 for item in shader_resolutions.values() if item.status == "not_found")
        warnings.append(
            f"检测到 MaterialEditor Shader 记录 {len(shader_required)} 项，缺失 {missing_shader_count} 项；"
            "shader 依赖不会参与 zipmod GUID 自动复制。"
        )
    if not required:
        if plugin_records:
            warnings.append(
                "未检测到可用于 zipmod 检查的 Universal Auto Resolver / ModID 依赖；"
                "本次只发现插件列表记录，因此不会判定为 zipmod 缺失。"
            )
        else:
            warnings.append("未提取到 Mod GUID。可能是卡片未记录 Universal Auto Resolver 数据，或当前解析器暂不支持该插件数据格式。")
    if not raw_game_mods_path:
        warnings.append("未设置游戏 Mods 目录，无法判断该游戏已安装 Mod。")
    if repo is None or not str(repo).strip():
        warnings.append("未设置 Mod 仓库目录，只能判断游戏 Mods 是否已安装。")
    for item in getattr(game_scan, "warnings", []) or []:
        warnings.append(f"游戏 Mods：{item}")
    if repo_scan:
        for item in getattr(repo_scan, "warnings", []) or []:
            warnings.append(f"Mod 仓库：{item}")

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
    "exact": "原始 GUID 命中",
    "strip_known_marker": "去掉前导 !/& 后命中",
    "trim_first": "去掉首位后命中",
    "trim_first_after_marker": "去掉标记后再去掉首位命中",
    "migration_info": "migrationInfo 迁移命中",
    "strip_known_marker+migration_info": "去掉前导 !/& + migrationInfo 命中",
    "trim_first+migration_info": "去掉首位 + migrationInfo 命中",
    "trim_first_after_marker+migration_info": "去掉标记/首位 + migrationInfo 命中",
}


def dependency_resolution_label(method: str) -> str:
    method = str(method or "").strip()
    return _MATCH_METHOD_LABELS.get(method, method or "-")

_SOURCE_LABELS = {
    "uar_modid": "UAR ModID 正式记录",
    "uar_modid_binary": "UAR ModID 二进制兜底",
    "uar_binary": "UAR 二进制兜底",
    "clothes_modid": "坐标卡 ModID",
    "png_extra_modid": "PNG 附加数据 ModID",
    "coordinate_modid": "坐标卡 ModID",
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
        parts.append(f"依赖来源：{source_label}")
    if getattr(req, "local_slot", ""):
        parts.append(f"LocalSlot：{getattr(req, 'local_slot', '')}")
    if resolution.matched_guid and resolution.matched_guid != resolution.guid:
        parts.append(f"匹配 GUID：{resolution.matched_guid}")
    if resolution.primary_guid and resolution.primary_guid not in {resolution.guid, resolution.matched_guid}:
        parts.append(f"实际 zipmod：{resolution.primary_guid}")
    method_label = dependency_resolution_label(resolution.match_method)
    if method_label and method_label != "原始 GUID 命中":
        parts.append(f"命中方式：{method_label}")
    if getattr(resolution, "candidate_count", 0):
        parts.append(f"候选：{getattr(resolution, 'candidate_count', 0)}")
    if getattr(resolution, "validation_status", "") == "confirmed":
        confirmed = []
        if getattr(resolution, "confirmed_category", ""):
            confirmed.append(f"Category={getattr(resolution, 'confirmed_category', '')}")
        if getattr(resolution, "confirmed_slot", ""):
            confirmed.append(f"Slot={getattr(resolution, 'confirmed_slot', '')}")
        if confirmed:
            parts.append("已确认 " + " ".join(confirmed))
    diagnostic = str(getattr(resolution, "diagnostic", "") or "").strip()
    if diagnostic:
        parts.append(diagnostic)
    return " | ".join(parts)
