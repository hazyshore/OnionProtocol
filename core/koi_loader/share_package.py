from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, List, Mapping, Tuple

from .dependency_analysis import _scan_with_global_index, analyze_card_mod_dependencies, dependency_resolution_note
from .g_pack_baseline import GuidBaseline, GuidBaselineHit, load_guid_baseline, normalize_guid
from .models import DependencyCheckResult, ModRequirement, ZipmodInfo
from .zipmod_cache import lookup_zipmod_info


@dataclass
class SharePackageResult:
    package_path: str
    card_path: str
    game: str
    card_paths: List[str] = field(default_factory=list)
    included_mods: List[str] = field(default_factory=list)
    excluded_baseline_guids: List[str] = field(default_factory=list)
    excluded_reconcile_guids: List[str] = field(default_factory=list)
    skipped_mods: List[str] = field(default_factory=list)
    missing_guids: List[str] = field(default_factory=list)
    collision_renamed: int = 0
    collision_skipped_same_size: int = 0
    collision_skipped_same_hash: int = 0
    collision_hash_errors: int = 0
    report_text: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _safe_name(name: str) -> str:
    bad = '<>:"/\\|?*\0'
    out = ''.join('_' if ch in bad else ch for ch in name).strip()
    return out or 'card'


def _file_match_key(path: str | Path) -> str:
    try:
        return str(Path(path).resolve()).lower()
    except Exception:
        return str(path or "").strip().lower()


def _unique_arcname(base: str, used: set[str]) -> str:
    base_path = Path(base)
    stem, suffix = base_path.stem, base_path.suffix
    candidate = base
    index = 1
    while candidate.lower() in used:
        candidate = str(base_path.with_name(f"{stem}_{index}{suffix}"))
        index += 1
    used.add(candidate.lower())
    return candidate


def _normalize_package_layout(package_layout: str) -> str:
    value = str(package_layout or "").strip().lower()
    if value in {"centralized", "organized_categories"}:
        return value
    return "grouped"


def _organized_card_type(meta: Mapping[str, object] | None) -> str:
    raw = str((meta or {}).get("organize_file_type") or (meta or {}).get("file_type") or "").strip().lower()
    if raw == "scene":
        return "scene"
    if raw in {"coordinate", "clothes"}:
        return "coordinate"
    return "character"


def _organized_card_subdir(meta: Mapping[str, object] | None) -> str:
    card_type = _organized_card_type(meta)
    if card_type == "scene":
        author = _safe_name(str((meta or {}).get("scene_author") or "未知作者")).strip() or "未知作者"
        return f"场景卡/{author}"
    if card_type == "coordinate":
        return "服装卡"
    return "角色卡"


def _card_archive_path(card: Path, card_folder: str, package_layout: str, meta: Mapping[str, object] | None = None) -> str:
    if package_layout == "centralized":
        return f"cards/{card.name}"
    if package_layout == "organized_categories":
        return f"{_organized_card_subdir(meta)}/{card.name}"
    return f"{card_folder}/card/{card.name}"


def _mod_archive_path(src: Path, card_folder: str, package_layout: str) -> str:
    if package_layout == "centralized":
        return f"mods/{src.name}"
    if package_layout == "organized_categories":
        return f"Mods/{src.name}"
    return f"{card_folder}/mods/{src.name}"


class _ShareOutputWriter:
    def __init__(self, output: Path, *, as_folder: bool, strict_duplicate_check: bool = False):
        self.output = Path(output)
        self.as_folder = bool(as_folder)
        self.strict_duplicate_check = bool(strict_duplicate_check)
        self._zip: zipfile.ZipFile | None = None
        self.collision_stats = {
            "renamed": 0,
            "skipped_same_size": 0,
            "skipped_same_hash": 0,
            "hash_errors": 0,
        }

    def __enter__(self):
        if self.as_folder:
            self.output.mkdir(parents=True, exist_ok=True)
        else:
            self._zip = zipfile.ZipFile(self.output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._zip is not None:
            self._zip.close()
        return False

    def _file_sha256(self, path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(chunk_size), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _unique_collision_target(self, target: Path) -> Path:
        index = 2
        candidate = target
        while candidate.exists():
            candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
            index += 1
        return candidate

    def _resolve_folder_target(self, source: Path, target: Path) -> tuple[Path | None, str]:
        if not target.exists():
            return target, "new"
        try:
            source_size = source.stat().st_size
            target_size = target.stat().st_size
        except Exception:
            return self._unique_collision_target(target), "renamed_stat_error"
        if source_size != target_size:
            return self._unique_collision_target(target), "renamed_size"
        if not self.strict_duplicate_check:
            return None, "skipped_same_size"
        try:
            if self._file_sha256(source) == self._file_sha256(target):
                return None, "skipped_same_hash"
        except Exception:
            return self._unique_collision_target(target), "renamed_hash_error"
        return self._unique_collision_target(target), "renamed_hash"

    def _record_collision(self, status: str) -> None:
        if status.startswith("renamed_"):
            self.collision_stats["renamed"] += 1
        elif status == "skipped_same_hash":
            self.collision_stats["skipped_same_hash"] += 1
        elif status == "skipped_same_size":
            self.collision_stats["skipped_same_size"] += 1
        if status == "renamed_hash_error":
            self.collision_stats["hash_errors"] += 1

    def write_file(self, source: str | Path, archive_path: str) -> str:
        if self.as_folder:
            source_path = Path(source)
            requested_target = self.output / Path(str(archive_path).replace("\\", "/"))
            requested_target.parent.mkdir(parents=True, exist_ok=True)
            target, status = self._resolve_folder_target(source_path, requested_target)
            self._record_collision(status)
            if target is None:
                return Path(str(archive_path).replace("\\", "/")).as_posix()
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            return str(target.relative_to(self.output).as_posix())
        assert self._zip is not None
        self._zip.write(source, archive_path)
        return archive_path

    def write_text(self, archive_path: str, text: str) -> None:
        if self.as_folder:
            target = self.output / Path(str(archive_path).replace("\\", "/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            return
        assert self._zip is not None
        self._zip.writestr(archive_path, text)


def _apply_collision_stats(package: SharePackageResult, writer: _ShareOutputWriter) -> None:
    package.collision_renamed = int(writer.collision_stats.get("renamed", 0) or 0)
    package.collision_skipped_same_size = int(writer.collision_stats.get("skipped_same_size", 0) or 0)
    package.collision_skipped_same_hash = int(writer.collision_stats.get("skipped_same_hash", 0) or 0)
    package.collision_hash_errors = int(writer.collision_stats.get("hash_errors", 0) or 0)


def _collision_report_lines(package: SharePackageResult) -> list[str]:
    if not any((
        package.collision_renamed,
        package.collision_skipped_same_size,
        package.collision_skipped_same_hash,
        package.collision_hash_errors,
    )):
        return []
    lines = [
        "同名文件处理：",
        f"- 同名不同内容/大小改名保留：{package.collision_renamed}",
        f"- 同名同大小跳过：{package.collision_skipped_same_size}",
        f"- 同名同哈希跳过：{package.collision_skipped_same_hash}",
    ]
    if package.collision_hash_errors:
        lines.append(f"- 哈希校验失败后改名保留：{package.collision_hash_errors}")
    return lines


ProgressCallback = Callable[[int, int, str], bool]


def _emit_progress(callback: ProgressCallback | None, current: int, total: int, message: str) -> None:
    if callback is not None and callback(current, total, message) is False:
        raise RuntimeError("用户取消生成分享包。")


def _zipmod_path_for_req(req: ModRequirement, report: DependencyCheckResult, include_installed: bool, include_repository: bool) -> Tuple[Path | None, str]:
    resolution = report.resolution_for(req.guid)
    if resolution is not None:
        if include_installed and resolution.status == "installed" and resolution.path:
            return Path(resolution.path), "installed"
        if include_repository and resolution.status == "available" and resolution.path:
            return Path(resolution.path), "repository"
    if include_installed:
        info, _matched_guid = lookup_zipmod_info(report.game_index, req.guid)
        if info is not None:
            return Path(info.path), "installed"
    if include_repository:
        info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
        if info is not None:
            return Path(info.path), "repository"
    return None, "missing"


def _baseline_hit_manifest(req: ModRequirement, hit: GuidBaselineHit) -> dict[str, object]:
    return {
        "guid": req.guid,
        "status": "excluded_g_pack",
        "baseline": "G大整合",
        "matched_guid": hit.matched_guid,
        "primary_guid": hit.primary_guid,
        "match_method": hit.match_method,
        "file_name": hit.file_name,
        "name": hit.name,
        "version": hit.version,
        "relative_path": hit.relative_path,
    }


def _baseline_report_text(baseline: GuidBaseline | None, hits: list[tuple[ModRequirement, GuidBaselineHit]]) -> str:
    if not baseline or not hits:
        return ""
    lines = [
        "",
        "G大整合已排除：",
        f"- 基准：{baseline.name}{(' ' + baseline.version) if baseline.version else ''}",
        f"- 排除数量：{len(hits)}",
    ]
    for req, hit in hits:
        detail = hit.file_name or hit.name or "-"
        if hit.primary_guid and hit.primary_guid != hit.matched_guid:
            lines.append(f"- {req.guid} | 命中 {hit.matched_guid} -> {hit.primary_guid} | {detail}")
        elif hit.matched_guid and hit.matched_guid != normalize_guid(req.guid):
            lines.append(f"- {req.guid} | 命中 {hit.matched_guid} | {detail}")
        else:
            lines.append(f"- {req.guid} | {detail}")
    return "\n".join(lines)


def _share_readme_text(
    *,
    baseline: GuidBaseline | None,
    card_count: int,
    included_mod_count: int,
    excluded_count: int,
    missing_count: int,
) -> str:
    lines = [
        "OnionProtocol 卡片分享包",
        "=" * 32,
        "",
        "目录结构：",
        "- 每张卡片一个独立文件夹。",
        "- card/：卡片 PNG。",
        "- mods/：本次实际打包的 zipmod。",
        "",
        f"卡片数量：{card_count}",
        f"已打包 zipmod：{included_mod_count}",
        f"未找到 GUID：{missing_count}",
    ]
    if baseline:
        name = baseline.name or "G大整合"
        version = f" {baseline.version}" if baseline.version else ""
        lines.extend([
            f"G大整合已排除：{excluded_count}",
            "",
            f"已启用【排除 G大整合中已有的 Mod】：{name}{version}",
            "命中 G大整合 JSON 的依赖不会放入 mods/ 文件夹。",
            "接收方需要已经拥有对应的 G大整合资源；如果没有，请进行下载补全后重试。",
        ])
    else:
        lines.append("G大整合排除：未启用")
    lines.extend([
        "",
        "详细依赖检查结果已显示在 OnionProtocol 运行日志中。",
        "请自行确认资源来源与分享许可。",
        "",
    ])
    return "\n".join(lines)


def _share_readme_text_for_output(
    *,
    baseline: GuidBaseline | None,
    package_layout: str,
    output_as_folder: bool,
    card_count: int,
    included_mod_count: int,
    excluded_count: int,
    missing_count: int,
) -> str:
    lines = [
        "OnionProtocol 卡片分享包",
        "=" * 32,
        "",
        "目录结构：",
    ]
    if package_layout == "centralized":
        lines.extend([
            "- cards/：全部卡片 PNG。",
            "- mods/：本次实际打包的 zipmod。",
        ])
    elif package_layout == "organized_categories":
        lines.extend([
            "- Mods/：本次实际打包的 zipmod。",
            "- 角色卡/：角色卡 PNG。",
            "- 场景卡/作者名/：场景卡 PNG。",
            "- 服装卡/：服装卡 PNG。",
        ])
    else:
        lines.extend([
            "- 每张卡片一个独立文件夹。",
            "- card/：卡片 PNG。",
            "- mods/：本次实际打包的 zipmod。",
        ])
    lines.extend([
        "",
        f"输出方式：{'仅分类文件夹' if output_as_folder else 'Zip 压缩包'}",
        f"卡片数量：{card_count}",
        f"已打包 zipmod：{included_mod_count}",
        f"未找到 GUID：{missing_count}",
    ])
    if baseline:
        name = baseline.name or "G大整合"
        version = f" {baseline.version}" if baseline.version else ""
        lines.extend([
            f"G大整合已排除：{excluded_count}",
            "",
            f"已启用【排除 G大整合中已有的 Mod】：{name}{version}",
            f"命中 G大整合 JSON 的依赖不会放入 {'Mods/' if package_layout == 'organized_categories' else 'mods/'} 文件夹。",
            "接收方需要已经拥有对应的 G大整合资源；如果没有，请进行下载补全后重试。",
        ])
    else:
        lines.append("G大整合排除：未启用")
    lines.extend([
        "",
        "详细依赖检查结果已显示在 OnionProtocol 运行日志中。",
        "请自行确认资源来源与分享许可。",
        "",
    ])
    return "\n".join(lines)


def _card_metadata_lookup(card_metadata: Mapping[str, Mapping[str, object]] | None, card: Path) -> dict[str, object]:
    if not card_metadata:
        return {}
    key = _file_match_key(card)
    for candidate in (str(card), key, card.name):
        value = card_metadata.get(candidate) if hasattr(card_metadata, "get") else None
        if isinstance(value, Mapping):
            return dict(value)
    return {}


def dependency_report_text(report: DependencyCheckResult) -> str:
    lines: list[str] = [
        "卡片分享包依赖报告",
        "=" * 48,
        f"卡片：{report.card_path}",
        f"目标游戏：{report.game.upper()}",
        f"游戏 Mods：{report.game_mods_path or '-'}",
        f"Mod 仓库：{report.repository_path or '-'}",
        "",
        f"所需 GUID：{len(report.required)}",
        f"游戏已安装：{len(report.installed)}",
        f"游戏缺失：{len(report.missing)}",
        f"仓库可补齐：{len(report.available)}",
        f"仓库未找到：{len(report.not_found)}",
        "",
    ]
    if report.required:
        lines.append("依赖列表：")
        for req in report.required:
            status = "未找到"
            name = ""
            rel = ""
            info, _matched_guid = lookup_zipmod_info(report.game_index, req.guid)
            if info is not None:
                status = "游戏已安装"
                name, rel = info.name, info.relative_path
            else:
                info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
                if info is not None:
                    status = "仓库可补"
                    name, rel = info.name, info.relative_path
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {req.guid} | {status} | {name or '-'} | {rel or '-'}{note_text}")
        lines.append("")
    if report.game_duplicates or report.repo_duplicates or report.game_bad_files or report.repo_bad_files or report.warnings:
        lines.append("扫描提示：")
        if report.game_duplicates:
            lines.append(f"- 游戏 Mods 重复 GUID：{len(report.game_duplicates)}")
        if report.repo_duplicates:
            lines.append(f"- Mod 仓库重复 GUID：{len(report.repo_duplicates)}")
        if report.game_bad_files:
            lines.append(f"- 游戏 Mods 无法读取 manifest：{len(report.game_bad_files)}")
        if report.repo_bad_files:
            lines.append(f"- Mod 仓库无法读取 manifest：{len(report.repo_bad_files)}")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def build_share_package(
    card_path: str | Path,
    output_path: str | Path,
    game_mods_path: str | Path,
    repository_path: str | Path = "",
    *,
    game: str = "kk",
    include_installed: bool = True,
    include_repository: bool = True,
    exclude_guid_baseline: bool = False,
    guid_baseline_path: str | Path = "",
    package_layout: str = "grouped",
    output_as_folder: bool = False,
    card_metadata: Mapping[str, Mapping[str, object]] | None = None,
    strict_duplicate_check: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> SharePackageResult:
    card = Path(card_path)
    if not card.is_file():
        raise FileNotFoundError(f"卡片不存在：{card}")
    output = Path(output_path)
    package_layout = _normalize_package_layout(package_layout)
    if output_as_folder:
        output = output.with_suffix("") if output.suffix.lower() == ".zip" else output
    elif output.suffix.lower() != ".zip":
        output = output.with_suffix(".zip")
    output.parent.mkdir(parents=True, exist_ok=True)

    _emit_progress(progress_callback, 0, 3, "正在准备分享包...")
    baseline = load_guid_baseline(guid_baseline_path) if exclude_guid_baseline and str(guid_baseline_path or "").strip() else None
    _emit_progress(progress_callback, 1, 3, f"正在分析卡片：{card.name}")
    dep_report = analyze_card_mod_dependencies(
        card,
        game_mods_path if include_installed else "",
        repository_path if include_repository else "",
        game=game,
        collect_plugin_records=False,
    )
    baseline_hits: list[tuple[ModRequirement, GuidBaselineHit]] = []
    report_text = dependency_report_text(dep_report)
    package = SharePackageResult(
        package_path=str(output),
        card_path=str(card),
        game=game,
        report_text=report_text,
    )

    used: set[str] = set()
    meta = _card_metadata_lookup(card_metadata, card)
    manifest = {
        "format": "OnionProtocol Koi Share Package",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "game": game,
        "card_file": card.name,
        "include_installed": include_installed,
        "include_repository": include_repository,
        "exclude_guid_baseline": bool(baseline),
        "guid_baseline": {
            "name": baseline.name,
            "version": baseline.version,
            "path": baseline.path,
            "total_guids": baseline.total_guids,
            "total_aliases": baseline.total_aliases,
        } if baseline else None,
        "required_guids": [req.guid for req in dep_report.required],
        "missing_guids": [],
        "excluded_g_pack_guids": [],
        "mods": [],
    }

    with _ShareOutputWriter(output, as_folder=output_as_folder, strict_duplicate_check=strict_duplicate_check) as zf:
        _emit_progress(progress_callback, 2, 3, f"正在写入分享包：{card.name}")
        card_folder = _unique_arcname(_safe_name(card.stem), used)
        card_arc = _unique_arcname(_card_archive_path(card, card_folder, package_layout, meta), used)
        card_arc = zf.write_file(card, card_arc)
        manifest["card_folder"] = card_folder
        manifest["card_archive_path"] = card_arc
        share_info = {
            "schema": "onion.share_info.v1",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "layout": package_layout,
            "cards": [{
                "file_name": card.name,
                "archive_path": card_arc,
                "folder": card_folder,
                "game": str(meta.get("game") or game or ""),
                "gender": str(meta.get("gender") or ""),
            }],
        }
        for req in dep_report.required:
            hit = baseline.lookup(req.guid) if baseline else None
            if hit is not None:
                baseline_hits.append((req, hit))
                package.excluded_baseline_guids.append(req.guid)
                manifest["excluded_g_pack_guids"].append(req.guid)
                manifest["mods"].append(_baseline_hit_manifest(req, hit))
                continue
            src, source_label = _zipmod_path_for_req(req, dep_report, include_installed, include_repository)
            if src is None or not src.is_file():
                package.missing_guids.append(req.guid)
                manifest["missing_guids"].append(req.guid)
                manifest["mods"].append({"guid": req.guid, "status": "missing"})
                continue
            arc = _unique_arcname(_mod_archive_path(src, card_folder, package_layout), used)
            try:
                arc = zf.write_file(src, arc)
                package.included_mods.append(str(src))
                resolution = dep_report.resolution_for(req.guid)
                info = lookup_zipmod_info(dep_report.game_index, req.guid)[0] or lookup_zipmod_info(dep_report.repo_index, req.guid)[0]
                manifest["mods"].append({
                    "guid": req.guid,
                    "source": source_label,
                    "archive_path": arc,
                    "file_name": src.name,
                    "name": getattr(info, "name", "") if info else "",
                    "version": getattr(info, "version", "") if info else "",
                    "relative_path": getattr(info, "relative_path", "") if info else "",
                    "matched_guid": getattr(resolution, "matched_guid", "") if resolution else "",
                    "primary_guid": getattr(resolution, "primary_guid", "") if resolution else "",
                    "match_method": getattr(resolution, "match_method", "") if resolution else "",
                })
            except Exception as exc:
                package.skipped_mods.append(f"{src} | {exc}")
                manifest["mods"].append({"guid": req.guid, "status": "copy_failed", "error": str(exc)})
        if baseline_hits:
            report_text = f"{report_text}{_baseline_report_text(baseline, baseline_hits)}"
            package.report_text = report_text
        _apply_collision_stats(package, zf)
        collision_lines = _collision_report_lines(package)
        if collision_lines:
            package.report_text = f"{package.report_text}\n\n" + "\n".join(collision_lines)
        zf.write_text(
            "onion_share_info.json",
            json.dumps(share_info, ensure_ascii=False, indent=2),
        )
        zf.write_text(
            "README.txt",
            _share_readme_text_for_output(
                baseline=baseline,
                package_layout=package_layout,
                output_as_folder=output_as_folder,
                card_count=1,
                included_mod_count=len(package.included_mods),
                excluded_count=len(package.excluded_baseline_guids),
                missing_count=len(package.missing_guids),
            ),
        )
    _emit_progress(progress_callback, 3, 3, "分享包生成完成")
    return package



def build_multi_card_share_package(
    card_paths: Iterable[str | Path],
    output_path: str | Path,
    game_mods_paths: Mapping[str, str | Path] | None = None,
    repository_path: str | Path = "",
    *,
    card_games: Mapping[str, str] | None = None,
    include_installed: bool = True,
    include_repository: bool = True,
    exclude_guid_baseline: bool = False,
    guid_baseline_path: str | Path = "",
    package_layout: str = "grouped",
    output_as_folder: bool = False,
    card_metadata: Mapping[str, Mapping[str, object]] | None = None,
    include_only_guids: Iterable[str] | None = None,
    exclude_guids: Iterable[str] | None = None,
    strict_duplicate_check: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> SharePackageResult:
    cards: list[Path] = []
    seen_cards: set[str] = set()
    for raw in card_paths or []:
        card = Path(raw)
        key = _file_match_key(card)
        if not card.is_file():
            raise FileNotFoundError(f"卡片不存在：{card}")
        if key in seen_cards:
            continue
        seen_cards.add(key)
        cards.append(card)
    if not cards:
        raise ValueError("分享队列为空。")

    output = Path(output_path)
    package_layout = _normalize_package_layout(package_layout)
    if output_as_folder:
        output = output.with_suffix("") if output.suffix.lower() == ".zip" else output
    elif output.suffix.lower() != ".zip":
        output = output.with_suffix(".zip")
    output.parent.mkdir(parents=True, exist_ok=True)

    game_mods_paths = game_mods_paths or {}
    card_games = card_games or {}
    include_only_guid_set = (
        {str(guid or "").strip().lower() for guid in include_only_guids if str(guid or "").strip()}
        if include_only_guids is not None else None
    )
    exclude_guid_set = {str(guid or "").strip().lower() for guid in exclude_guids or [] if str(guid or "").strip()}
    total_progress = max(len(cards), 1) + 2
    _emit_progress(progress_callback, 0, total_progress, "正在准备分享包...")
    baseline = load_guid_baseline(guid_baseline_path) if exclude_guid_baseline and str(guid_baseline_path or "").strip() else None

    package = SharePackageResult(
        package_path=str(output),
        card_path=str(cards[0]) if len(cards) == 1 else f"{len(cards)} 张卡片",
        card_paths=[str(card) for card in cards],
        game="mixed" if len({str(card_games.get(str(card), card_games.get(_file_match_key(card), "kk"))).lower() for card in cards}) > 1 else str(card_games.get(str(cards[0]), card_games.get(_file_match_key(cards[0]), "kk"))).lower(),
    )

    used_archive_names: set[str] = set()
    written_mods: dict[str, dict[str, object]] = {}
    missing_seen: set[str] = set()
    excluded_seen: set[str] = set()
    skipped_seen: set[str] = set()
    card_entries: list[dict[str, object]] = []
    per_card_reports: list[tuple[str, str]] = []
    share_info_cards: list[dict[str, object]] = []

    manifest: dict[str, object] = {
        "format": "OnionProtocol Koi Multi-Card Share Package",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "include_installed": include_installed,
        "include_repository": include_repository,
        "exclude_guid_baseline": bool(baseline),
        "guid_baseline": {
            "name": baseline.name,
            "version": baseline.version,
            "path": baseline.path,
            "total_guids": baseline.total_guids,
            "total_aliases": baseline.total_aliases,
        } if baseline else None,
        "repository_path": str(repository_path or ""),
        "cards": card_entries,
        "mods": [],
        "excluded_g_pack_guids": [],
        "excluded_reconcile_guids": [],
    }

    with _ShareOutputWriter(output, as_folder=output_as_folder, strict_duplicate_check=strict_duplicate_check) as zf:
        _emit_progress(progress_callback, 1, total_progress, "正在加载 Mod 索引...")
        game_scan_cache = {}
        repo_scan = None
        if include_installed:
            games_to_index = {
                str(card_games.get(str(card), card_games.get(_file_match_key(card), "kk")) or "kk").lower()
                for card in cards
            }
            for game in sorted(g for g in games_to_index if g in {"kk", "kks"}):
                game_mods = str(game_mods_paths.get(game, "") or "")
                game_scan_cache[game] = _scan_with_global_index(game_mods, f"{game}_mods") if game_mods else None
        if include_repository and repository_path and str(repository_path).strip():
            repo_scan = _scan_with_global_index(repository_path, "mod_repository")

        for index, card in enumerate(cards, 1):
            _emit_progress(progress_callback, index + 1, total_progress, f"正在处理：{index}/{len(cards)}\n{card.name}")
            card_key = _file_match_key(card)
            game = str(card_games.get(str(card), card_games.get(card_key, "kk")) or "kk").lower()
            if game not in {"kk", "kks"}:
                game = "kk"
            game_mods = str(game_mods_paths.get(game, "") or "") if include_installed else ""
            card_folder = _unique_arcname(_safe_name(card.stem), used_archive_names)
            meta = _card_metadata_lookup(card_metadata, card)
            card_arc = _unique_arcname(_card_archive_path(card, card_folder, package_layout, meta), used_archive_names)
            card_arc = zf.write_file(card, card_arc)
            share_info_cards.append({
                "file_name": card.name,
                "archive_path": card_arc,
                "folder": card_folder,
                "game": str(meta.get("game") or game or ""),
                "gender": str(meta.get("gender") or ""),
                "file_type": str(meta.get("file_type") or ""),
            })
            per_card_written_mods: dict[str, dict[str, object]] = {}

            dep_report = analyze_card_mod_dependencies(
                card,
                game_mods,
                repository_path if include_repository else "",
                game=game,
                game_scan=game_scan_cache.get(game),
                repo_scan=repo_scan,
                collect_plugin_records=False,
            )
            baseline_hits: list[tuple[ModRequirement, GuidBaselineHit]] = []
            report_text = dependency_report_text(dep_report)

            card_entry: dict[str, object] = {
                "file_name": card.name,
                "source_path": str(card),
                "folder": card_folder,
                "archive_path": card_arc,
                "game": game,
                "required_guids": [req.guid for req in dep_report.required],
                "missing_guids": [],
                "excluded_g_pack_guids": [],
                "mods": [],
            }
            card_entries.append(card_entry)

            for req in dep_report.required:
                guid = str(getattr(req, "guid", "") or "").strip().lower()
                if include_only_guid_set is not None and guid not in include_only_guid_set:
                    card_entry["mods"].append({"guid": req.guid, "status": "excluded_by_guid_filter"})
                    continue
                if guid and guid in exclude_guid_set:
                    card_entry["mods"].append({"guid": req.guid, "status": "excluded_by_reconcile_ledger"})
                    if guid not in excluded_seen:
                        excluded_seen.add(guid)
                        package.excluded_reconcile_guids.append(guid)
                        manifest["excluded_reconcile_guids"].append(guid)
                    continue
                hit = baseline.lookup(req.guid) if baseline else None
                if hit is not None:
                    baseline_hits.append((req, hit))
                    card_entry["mods"].append(_baseline_hit_manifest(req, hit))
                    card_entry["excluded_g_pack_guids"].append(req.guid)
                    if guid and guid not in excluded_seen:
                        excluded_seen.add(guid)
                        package.excluded_baseline_guids.append(guid)
                    continue
                src, source_label = _zipmod_path_for_req(req, dep_report, include_installed, include_repository)
                resolution = dep_report.resolution_for(req.guid)
                if src is None or not src.is_file():
                    if guid and guid not in missing_seen:
                        missing_seen.add(guid)
                        package.missing_guids.append(guid)
                    card_entry["missing_guids"].append(req.guid)
                    card_entry["mods"].append({"guid": req.guid, "status": "missing"})
                    continue

                mod_key = _file_match_key(src)
                dedupe_mods = written_mods if package_layout in {"centralized", "organized_categories"} else per_card_written_mods
                if mod_key in dedupe_mods:
                    mod_entry = dedupe_mods[mod_key]
                    arc = str(mod_entry.get("archive_path", ""))
                    if req.guid not in mod_entry.setdefault("guids", []):
                        mod_entry["guids"].append(req.guid)
                    mod_entry.setdefault("used_by", []).append(card.name)
                    card_entry["mods"].append({
                        "guid": req.guid,
                        "status": "included_deduped",
                        "archive_path": arc,
                        "source": source_label,
                        "matched_guid": getattr(resolution, "matched_guid", "") if resolution else "",
                        "primary_guid": getattr(resolution, "primary_guid", "") if resolution else "",
                        "match_method": getattr(resolution, "match_method", "") if resolution else "",
                    })
                    continue

                arc = _unique_arcname(_mod_archive_path(src, card_folder, package_layout), used_archive_names)
                try:
                    arc = zf.write_file(src, arc)
                    package.included_mods.append(str(src))
                    info = lookup_zipmod_info(dep_report.game_index, req.guid)[0] or lookup_zipmod_info(dep_report.repo_index, req.guid)[0]
                    mod_entry = {
                        "file_name": src.name,
                        "source_path": str(src),
                        "archive_path": arc,
                        "source": source_label,
                        "guids": [req.guid],
                        "used_by": [card.name],
                        "name": getattr(info, "name", "") if info else "",
                        "version": getattr(info, "version", "") if info else "",
                        "relative_path": getattr(info, "relative_path", "") if info else "",
                    }
                    dedupe_mods[mod_key] = mod_entry
                    if package_layout == "grouped":
                        written_mods[f"{card_folder}|{mod_key}"] = mod_entry
                    card_entry["mods"].append({
                        "guid": req.guid,
                        "status": "included",
                        "archive_path": arc,
                        "source": source_label,
                        "matched_guid": getattr(resolution, "matched_guid", "") if resolution else "",
                        "primary_guid": getattr(resolution, "primary_guid", "") if resolution else "",
                        "match_method": getattr(resolution, "match_method", "") if resolution else "",
                    })
                except Exception as exc:
                    err = f"{src} | {exc}"
                    if err not in skipped_seen:
                        skipped_seen.add(err)
                        package.skipped_mods.append(err)
                    card_entry["mods"].append({"guid": req.guid, "status": "copy_failed", "error": str(exc)})

            if baseline_hits:
                report_text = f"{report_text}{_baseline_report_text(baseline, baseline_hits)}"
            per_card_reports.append((card.name, report_text))

        manifest["mods"] = list(written_mods.values())
        manifest["excluded_g_pack_guids"] = list(package.excluded_baseline_guids)
        manifest["excluded_reconcile_guids"] = list(package.excluded_reconcile_guids)
        aggregate_lines = [
            "OnionProtocol 卡片+Mod 分享包报告",
            "=" * 48,
            f"卡片数量：{len(cards)}",
            f"已包含 zipmod：{len(package.included_mods)}",
            f"未找到 GUID：{len(package.missing_guids)}",
            f"复制失败：{len(package.skipped_mods)}",
            "",
            "说明：分享包只复制队列卡片实际依赖且本地可找到的 zipmod；多个卡片共用同一 zipmod 时只打包一份。",
            "",
        ]
        if len(aggregate_lines) > 7:
            if package_layout == "centralized":
                aggregate_lines[7] = "说明：分享包使用集中分类结构，cards/ 放卡片，mods/ 放 zipmod。"
            elif package_layout == "organized_categories":
                aggregate_lines[7] = "说明：整理输出使用分类结构，Mods/ 放 zipmod，角色卡/、场景卡/作者名/、服装卡/ 分别放卡片。"
            else:
                aggregate_lines[7] = "说明：分享包按卡片名创建文件夹；每个卡片文件夹内包含 card/ 和 mods/。"
        aggregate_lines.insert(5, f"G大整合已排除：{len(package.excluded_baseline_guids)}")
        aggregate_lines.insert(6, f"对账账本已排除：{len(package.excluded_reconcile_guids)}")
        if baseline:
            aggregate_lines.extend([
                f"G大整合基准：{baseline.name}{(' ' + baseline.version) if baseline.version else ''}",
                f"G大整合 JSON：{baseline.path}",
                "",
            ])
        _apply_collision_stats(package, zf)
        collision_lines = _collision_report_lines(package)
        if collision_lines:
            aggregate_lines.extend(["", *collision_lines, ""])
        for name, text in per_card_reports:
            aggregate_lines.append(f"--- {name} ---")
            aggregate_lines.append(text)
            aggregate_lines.append("")
        package.report_text = "\n".join(aggregate_lines).rstrip()
        zf.write_text(
            "onion_share_info.json",
            json.dumps(
                {
                    "schema": "onion.share_info.v1",
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "layout": package_layout,
                    "cards": share_info_cards,
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        zf.write_text(
            "README.txt",
            _share_readme_text_for_output(
                baseline=baseline,
                package_layout=package_layout,
                output_as_folder=output_as_folder,
                card_count=len(cards),
                included_mod_count=len(package.included_mods),
                excluded_count=len(package.excluded_baseline_guids),
                missing_count=len(package.missing_guids),
            ),
        )
    _emit_progress(progress_callback, total_progress, total_progress, "分享包生成完成")
    return package

def share_package_summary(result: SharePackageResult) -> str:
    lines = [
        "卡片分享包已生成",
        "=" * 42,
        f"输出：{result.package_path}",
        f"卡片：{len(result.card_paths) if result.card_paths else 1} 张" if result.card_paths else f"卡片：{result.card_path}",
        f"目标游戏：{result.game.upper()}",
        f"已包含 zipmod：{len(result.included_mods)}",
        f"未找到 GUID：{len(result.missing_guids)}",
        f"复制失败：{len(result.skipped_mods)}",
    ]
    lines.insert(6, f"G大整合已排除：{len(result.excluded_baseline_guids)}")
    lines.insert(7, f"对账账本已排除：{len(result.excluded_reconcile_guids)}")
    if result.missing_guids:
        lines.append("")
        lines.append("未找到 GUID：")
        lines.extend(f"- {guid}" for guid in result.missing_guids[:80])
    if result.skipped_mods:
        lines.append("")
        lines.append("复制失败：")
        lines.extend(f"- {item}" for item in result.skipped_mods[:30])
    return "\n".join(lines)
