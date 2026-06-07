from __future__ import annotations

import csv
import json
import os
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from .card_detector import detect_card
from .character_data import load_character_edit_info, load_character_edit_info_fast
from .coordinate_data import load_coordinate_info
from .dependency_reader import extract_requirements_from_card
from .models import ModRequirement, ZipmodInfo
from .safe_writer import copy_files_preserve_names
from .scene_data import inspect_scene_card
from .zipmod_cache import load_global_zipmod_scan, lookup_zipmod_hit, lookup_zipmod_info, scan_zipmods_result_cached


_SCAN_EXCLUDED_DIR_NAMES = {".onion_resource_cache"}
_DEFAULT_BATCH_SCAN_WORKERS = min(8, max(2, (os.cpu_count() or 4)))
_BATCH_PARSE_STALL_SECONDS = 30.0


def _batch_item_cache_key(path: str | Path) -> str:
    try:
        return str(Path(path).resolve(strict=False)).replace("\\", "/").rstrip("/").lower()
    except Exception:
        return str(path or "").replace("\\", "/").rstrip("/").lower()


@dataclass
class BatchKoiItem:
    path: str
    file_name: str
    game: str = ""
    game_mods_path: str = ""
    file_type: str = "unknown"  # character / coordinate / scene / png / unknown / error
    label: str = "未知"
    marker: str = ""
    is_card: bool = False
    is_png: bool = False
    file_size: int = 0
    png_size: int = 0
    extra_size: int = 0
    sha256: str = ""
    name: str = ""
    nickname: str = ""
    personality: str = ""
    personality_id: Optional[int] = None
    personality_name: str = ""
    version: str = ""
    product_no: str = ""
    has_kkex: bool = False
    has_about: bool = False
    scene_object_count: int = -1
    scene_embedded_character_count: int = 0
    required_count: int = 0
    installed_count: int = 0
    missing_count: int = 0
    available_count: int = 0
    not_found_count: int = 0
    installed_guids: List[str] = field(default_factory=list)
    missing_guids: List[str] = field(default_factory=list)
    available_guids: List[str] = field(default_factory=list)
    not_found_guids: List[str] = field(default_factory=list)
    available_mod_paths: List[str] = field(default_factory=list)
    available_mod_names: List[str] = field(default_factory=list)
    dependency_match_notes: List[str] = field(default_factory=list)
    status: str = "未检查"
    warnings: List[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class BatchKoiReport:
    root: str
    recursive: bool = True
    game: str = "kk"
    game_mods_path: str = ""
    repository_path: str = ""
    scanned_files: int = 0
    png_files: int = 0
    card_files: int = 0
    character_cards: int = 0
    coordinate_cards: int = 0
    scene_cards: int = 0
    ordinary_png: int = 0
    unknown_png: int = 0
    error_files: int = 0
    total_required: int = 0
    total_missing: int = 0
    total_available: int = 0
    total_not_found: int = 0
    game_zipmod_count: int = 0
    repo_zipmod_count: int = 0
    game_duplicate_count: int = 0
    repo_duplicate_count: int = 0
    game_bad_file_count: int = 0
    repo_bad_file_count: int = 0
    items: List[BatchKoiItem] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["items"] = [item.to_dict() for item in self.items]
        return data


def iter_batch_png_files(root: str | Path, recursive: bool = True) -> Iterable[Path]:
    folder = Path(root)
    if not folder.is_dir():
        return []
    pattern = "**/*.png" if recursive else "*.png"
    return sorted(
        (
            p for p in folder.glob(pattern)
            if p.is_file() and not any(part.lower() in _SCAN_EXCLUDED_DIR_NAMES for part in p.parts)
        ),
        key=lambda p: str(p).lower(),
    )


def _collect_batch_png_files(
    folder: Path,
    *,
    recursive: bool,
    max_files: int | None,
    report: BatchKoiReport,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> list[Path]:
    pattern = "*.png"
    iterator = folder.rglob(pattern) if recursive else folder.glob(pattern)
    files: list[Path] = []
    limit = int(max_files or 0)
    for seen, path in enumerate(iterator, 1):
        if progress_callback and (seen == 1 or seen % 100 == 0):
            try:
                if progress_callback(0, max(seen, 1), f"正在收集 PNG 文件... {seen}") is False:
                    report.warnings.append("用户取消了批量扫描。")
                    break
            except Exception:
                pass
        try:
            if not path.is_file() or any(part.lower() in _SCAN_EXCLUDED_DIR_NAMES for part in path.parts):
                continue
            files.append(path)
        except Exception:
            continue
        if limit > 0 and len(files) >= limit:
            report.warnings.append(f"检测到超过 {limit} 个 PNG，只处理前 {limit} 个，避免界面长时间卡顿。")
            break
    files.sort(key=lambda p: str(p).lower())
    return files


def _scan_index(root: str | Path | None, source_key: str | None = None):
    if not root:
        return None
    p = Path(str(root))
    if not p.is_dir():
        return None
    if source_key:
        scan = load_global_zipmod_scan(source_key, p)
        if scan is not None:
            return scan
    scan = scan_zipmods_result_cached(p)
    scan.warnings.append("未找到匹配的全局 Zipmod 索引，已回退为实时目录扫描。")
    return scan


def _dedupe_requirements(requirements: Iterable[ModRequirement]) -> List[ModRequirement]:
    by_guid: Dict[str, ModRequirement] = {}
    for req in requirements:
        guid = (req.guid or "").strip().lower()
        if guid and guid not in by_guid:
            by_guid[guid] = req
    return [by_guid[g] for g in sorted(by_guid)]


def _guid_match_note(guid: str, matched_guid: str, primary_guid: str, method: str) -> str:
    method = str(method or "").strip()
    matched_guid = str(matched_guid or "").strip().lower()
    primary_guid = str(primary_guid or "").strip().lower()
    guid = str(guid or "").strip().lower()
    parts: list[str] = []
    if matched_guid and matched_guid != guid:
        parts.append(f"{guid} → {matched_guid}")
    if primary_guid and primary_guid not in {guid, matched_guid}:
        parts.append(f"实际 {primary_guid}")
    if method and method != "exact":
        parts.append(f"{method}")
    return " | ".join(parts)


def _dependency_counts(path: Path, game_index: Dict[str, ZipmodInfo], repo_index: Dict[str, ZipmodInfo]) -> tuple[int, int, int, int, int, list[str], dict[str, list[str]]]:
    warnings: list[str] = []
    details: dict[str, list[str]] = {
        "installed_guids": [],
        "missing_guids": [],
        "available_guids": [],
        "not_found_guids": [],
        "available_mod_paths": [],
        "available_mod_names": [],
        "dependency_match_notes": [],
    }
    try:
        requirements = _dedupe_requirements(extract_requirements_from_card(path))
    except Exception as exc:
        return 0, 0, 0, 0, 0, [f"依赖提取失败：{exc}"], details
    required = len(requirements)
    installed = missing = available = not_found = 0
    seen_paths: set[str] = set()
    for req in requirements:
        guid = req.guid
        game_hit = lookup_zipmod_hit(game_index, guid)
        if game_hit is not None:
            installed += 1
            details["installed_guids"].append(guid)
            note = _guid_match_note(guid, game_hit.matched_guid, game_hit.primary_guid, game_hit.match_method)
            if note:
                details["dependency_match_notes"].append(note)
        else:
            missing += 1
            details["missing_guids"].append(guid)
            repo_hit = lookup_zipmod_hit(repo_index, guid)
            info = repo_hit.info if repo_hit else None
            if info:
                available += 1
                details["available_guids"].append(guid)
                note = _guid_match_note(guid, repo_hit.matched_guid, repo_hit.primary_guid, repo_hit.match_method) if repo_hit else ""
                if note:
                    details["dependency_match_notes"].append(note)
                if info.path and info.path not in seen_paths:
                    seen_paths.add(info.path)
                    details["available_mod_paths"].append(info.path)
                    details["available_mod_names"].append(info.name or info.file_name or guid)
            else:
                not_found += 1
                details["not_found_guids"].append(guid)
    if required == 0:
        warnings.append("未提取到 Mod GUID。")
    return required, installed, missing, available, not_found, warnings, details

def _enrich_item(
    item: BatchKoiItem,
    path: Path,
    *,
    deep: bool = False,
    update_dependency_summary: bool = False,
) -> None:
    """Fill best-effort human-readable fields without raising to caller."""
    try:
        if item.file_type == "character":
            edit = load_character_edit_info(path) if deep else load_character_edit_info_fast(path)
            item.name = edit.display_name
            item.nickname = edit.nickname
            item.personality = edit.personality_name or edit.personality
            item.personality_id = edit.personality_id
            item.personality_name = edit.personality_name
            if deep:
                item.version = edit.version
                item.product_no = str(edit.product_no)
                item.has_kkex = item.has_kkex or bool(edit.has_kkex)
                item.has_about = item.has_about or bool(edit.has_about)
        elif item.file_type == "coordinate":
            info = load_coordinate_info(path, compute_sha256=deep, extract_dependencies=deep)
            item.name = info.coordinate_name
            if deep:
                item.product_no = info.product_no_guess
                item.has_kkex = item.has_kkex or bool(info.has_kkex)
                if update_dependency_summary:
                    item.required_count = info.required_mod_count
        elif item.file_type == "scene" and deep:
            scene = inspect_scene_card(path)
            item.version = scene.version
            item.scene_object_count = scene.object_count
            item.scene_embedded_character_count = scene.embedded_character_count
            if update_dependency_summary:
                item.required_count = scene.required_mod_count
    except Exception as exc:
        item.warnings.append(f"深度摘要读取失败：{exc}")


def _item_missing_personality(item: BatchKoiItem) -> bool:
    return (
        item.file_type == "character"
        and (not (item.personality_name or item.personality) or item.personality_id is None)
    )


def _type_from_card_type(card_type: str) -> str:
    if card_type in {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character"}:
        return "character"
    if card_type == "clothes":
        return "coordinate"
    if card_type == "scene":
        return "scene"
    return "png"


def _game_from_card_type(card_type: str, fallback: str = "kk") -> str:
    """Return the game family encoded by card markers when the format exposes it."""
    if card_type == "kks_character":
        return "kks"
    if card_type in {"kk_character", "kk_character_sp", "kk_character_steam"}:
        return "kk"
    return (fallback or "kk").lower()


def _normalize_game_mods_paths(
    game: str,
    game_mods_path: str | Path | None,
    game_mods_paths_by_game: Optional[dict[str, str | Path | None]],
) -> dict[str, str]:
    paths: dict[str, str] = {}
    fallback_game = (game or "kk").lower()
    if game_mods_path:
        paths[fallback_game] = str(game_mods_path)
    for key, value in (game_mods_paths_by_game or {}).items():
        normalized = str(key or "").strip().lower()
        if normalized in {"kk", "kks"} and value:
            paths[normalized] = str(value)
    return paths


def build_batch_koi_report(
    root: str | Path,
    *,
    recursive: bool = True,
    game: str = "kk",
    game_mods_path: str | Path | None = None,
    game_mods_paths_by_game: Optional[dict[str, str | Path | None]] = None,
    repository_path: str | Path | None = None,
    check_dependencies: bool = True,
    max_files: int | None = 5000,
    reusable_items: Optional[dict[str, BatchKoiItem]] = None,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
    item_callback: Optional[Callable[[BatchKoiItem, int, int], None]] = None,
    report_item_limit: int | None = None,
    scan_workers: int | None = 1,
) -> BatchKoiReport:
    folder = Path(root)
    game = (game or "kk").lower()
    game_mods_paths = _normalize_game_mods_paths(game, game_mods_path, game_mods_paths_by_game)
    report = BatchKoiReport(
        root=str(folder),
        recursive=recursive,
        game=game,
        game_mods_path=str(game_mods_paths.get(game, game_mods_path or "")),
        repository_path=str(repository_path or ""),
    )
    if not folder.is_dir():
        report.warnings.append(f"输入目录不存在：{folder}")
        return report

    files = _collect_batch_png_files(
        folder,
        recursive=recursive,
        max_files=max_files,
        report=report,
        progress_callback=progress_callback,
    )
    report.scanned_files = len(files)

    if any("用户取消了批量扫描" in str(item) for item in report.warnings):
        return report

    if progress_callback:
        try:
            if progress_callback(0, len(files), "正在建立 Mod 索引...") is False:
                report.warnings.append("用户取消了批量扫描。")
                return report
        except Exception:
            pass

    game_scans: dict[str, object] = {}
    repo_scan = _scan_index(repository_path, "mod_repository") if check_dependencies else None
    repo_index = repo_scan.index if repo_scan else {}
    if check_dependencies:
        for scan_game, mods_path in game_mods_paths.items():
            scan = _scan_index(mods_path, f"{scan_game}_mods")
            if scan is None:
                report.warnings.append(f"{scan_game.upper()} 游戏 Mods 目录不可用：{mods_path}")
            else:
                game_scans[scan_game] = scan
        if repository_path and repo_scan is None:
            report.warnings.append(f"Mod 仓库目录不可用：{repository_path}")
        if not game_mods_paths:
            report.warnings.append("未设置 KK/KKS 游戏 Mods 目录，依赖检查只能提取 GUID，无法判断已安装。")
        report.game_zipmod_count = sum(len(scan.index) for scan in game_scans.values())
        report.repo_zipmod_count = len(repo_index)
        report.game_duplicate_count = sum(len(scan.duplicates) for scan in game_scans.values())
        report.repo_duplicate_count = len(repo_scan.duplicates) if repo_scan else 0
        report.game_bad_file_count = sum(len(scan.bad_files) for scan in game_scans.values())
        report.repo_bad_file_count = len(repo_scan.bad_files) if repo_scan else 0
        for scan_game, scan in game_scans.items():
            for item in getattr(scan, "warnings", []) or []:
                report.warnings.append(f"{scan_game.upper()} Mods：{item}")
        if repo_scan:
            for item in getattr(repo_scan, "warnings", []) or []:
                report.warnings.append(f"Mod 仓库：{item}")

    reused_count = 0
    reusable_items = dict(reusable_items or {})
    limited_report_items = report_item_limit is not None
    report_item_limit_value = max(0, int(report_item_limit or 0)) if limited_report_items else 0
    scan_counts = {
        "png_files": 0,
        "card_files": 0,
        "character_cards": 0,
        "coordinate_cards": 0,
        "scene_cards": 0,
        "ordinary_png": 0,
        "unknown_png": 0,
        "error_files": 0,
        "total_required": 0,
        "total_missing": 0,
        "total_available": 0,
        "total_not_found": 0,
    }
    detected_games: set[str] = set()
    total_files = len(files)
    max_workers = int(scan_workers or 1)
    if max_workers <= 0:
        max_workers = _DEFAULT_BATCH_SCAN_WORKERS
    max_workers = max(1, min(32, max_workers))

    def finish_item(item: BatchKoiItem, current: int) -> None:
        if limited_report_items:
            if len(report.items) < report_item_limit_value:
                report.items.append(item)
        else:
            report.items.append(item)
        if item.is_png:
            scan_counts["png_files"] += 1
        if item.is_card:
            scan_counts["card_files"] += 1
            if str(item.game or "").lower() in {"kk", "kks"}:
                detected_games.add(str(item.game or "").lower())
        if item.file_type == "character":
            scan_counts["character_cards"] += 1
        elif item.file_type == "coordinate":
            scan_counts["coordinate_cards"] += 1
        elif item.file_type == "scene":
            scan_counts["scene_cards"] += 1
        elif item.file_type == "error":
            scan_counts["error_files"] += 1
        if item.is_png and not item.is_card:
            if str(item.status or item.label) == "普通 PNG":
                scan_counts["ordinary_png"] += 1
            else:
                scan_counts["unknown_png"] += 1
        scan_counts["total_required"] += int(item.required_count or 0)
        scan_counts["total_missing"] += int(item.missing_count or 0)
        scan_counts["total_available"] += int(item.available_count or 0)
        scan_counts["total_not_found"] += int(item.not_found_count or 0)
        if item_callback is not None:
            try:
                item_callback(item, current, total_files)
            except Exception as exc:
                report.warnings.append(f"扫描条目回调失败：{exc}")

    def parse_one(index: int, path: Path) -> tuple[int, Path, BatchKoiItem, bool]:
        try:
            reusable = reusable_items.get(_batch_item_cache_key(path))
            if reusable is not None:
                item = BatchKoiItem(**reusable.to_dict())
                item.path = str(path)
                item.file_name = path.name
                if _item_missing_personality(item):
                    _enrich_item(item, path, deep=False, update_dependency_summary=False)
                return index, path, item, True
            card = detect_card(
                path,
                use_optional_kkloader=False,
                compute_sha256=False,
                extract_dependencies=False,
            )
            item_game = _game_from_card_type(card.card_type, game)
            item_mods_path = game_mods_paths.get(item_game, game_mods_paths.get(game, ""))
            item = BatchKoiItem(
                path=str(path),
                file_name=path.name,
                game=item_game,
                game_mods_path=str(item_mods_path or ""),
                file_type=_type_from_card_type(card.card_type),
                label=card.card_label,
                marker=card.marker,
                is_card=card.is_card,
                is_png=card.is_png,
                file_size=card.file_size,
                png_size=card.png_size,
                extra_size=card.extra_size,
                sha256=card.sha256,
                name=card.character_name,
                nickname=card.nickname,
                personality=getattr(card, "personality", ""),
                personality_id=getattr(card, "personality_id", None),
                personality_name=getattr(card, "personality_name", ""),
                version=card.version,
                product_no=card.product_no,
                has_kkex=card.has_kkex,
                has_about=card.has_about,
            )
            if not card.is_png:
                item.file_type = "error"
                item.status = "不是 PNG"
                item.error = card.note
            elif not card.is_card:
                if card.card_label == "普通 PNG":
                    item.status = "普通 PNG"
                else:
                    item.status = "未知附加数据"
            else:
                _enrich_item(item, path, deep=check_dependencies, update_dependency_summary=False)
                if check_dependencies:
                    game_scan = game_scans.get(item_game)
                    game_index = game_scan.index if game_scan else {}
                    required, installed, missing, available, not_found, warnings, dep_details = _dependency_counts(path, game_index, repo_index)
                    if not item_mods_path:
                        warnings.append(f"未设置 {item_game.upper()} 游戏 Mods 目录，无法判断该游戏已安装 Mod。")
                    # Scene deep reader may have counted requirements already; prefer actual dependency count from extractor.
                    item.required_count = required
                    item.installed_count = installed
                    item.missing_count = missing
                    item.available_count = available
                    item.not_found_count = not_found
                    item.installed_guids = dep_details.get("installed_guids", [])
                    item.missing_guids = dep_details.get("missing_guids", [])
                    item.available_guids = dep_details.get("available_guids", [])
                    item.not_found_guids = dep_details.get("not_found_guids", [])
                    item.available_mod_paths = dep_details.get("available_mod_paths", [])
                    item.available_mod_names = dep_details.get("available_mod_names", [])
                    item.dependency_match_notes = dep_details.get("dependency_match_notes", [])
                    item.warnings.extend(warnings)
                    item.status = "缺失" if missing else ("依赖完整" if required else "无依赖线索")
                else:
                    item.status = "已识别"

            return index, path, item, False
        except Exception as exc:
            return index, path, BatchKoiItem(
                path=str(path),
                file_name=path.name,
                file_type="error",
                label="错误",
                status="错误",
                error=str(exc),
            ), False

    def progress(current: int, path: str | Path) -> bool:
        if progress_callback:
            try:
                return progress_callback(current, total_files, str(path)) is not False
            except Exception:
                return True
        return True

    def finish_parsed(index: int, path: Path, item: BatchKoiItem, reused: bool) -> None:
        nonlocal reused_count
        if reused:
            reused_count += 1
        finish_item(item, index)

    if max_workers <= 1 or total_files <= 1:
        for index, path in enumerate(files, 1):
            if not progress(index, path):
                report.warnings.append("用户取消了批量扫描。")
                break
            parsed_index, parsed_path, item, reused = parse_one(index, path)
            finish_parsed(parsed_index, parsed_path, item, reused)
    else:
        next_index = 1
        completed = 0
        cancelled = False
        max_in_flight = max_workers * 3
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="koi-card-scan") as executor:
            pending = {}

            def submit_more() -> None:
                nonlocal next_index
                while next_index <= total_files and len(pending) < max_in_flight:
                    path = files[next_index - 1]
                    future = executor.submit(parse_one, next_index, path)
                    pending[future] = (next_index, path, time.monotonic())
                    next_index += 1

            submit_more()
            while pending:
                done, _pending = wait(tuple(pending.keys()), timeout=0.5, return_when=FIRST_COMPLETED)
                if not done:
                    now = time.monotonic()
                    stalled = [
                        (future, index, path)
                        for future, (index, path, started_at) in list(pending.items())
                        if now - started_at >= _BATCH_PARSE_STALL_SECONDS
                    ]
                    if stalled:
                        skipped_any = False
                        for future, fallback_index, fallback_path in stalled:
                            if not future.cancel():
                                pending[future] = (fallback_index, fallback_path, now)
                                continue
                            skipped_any = True
                            pending.pop(future, None)
                            completed += 1
                            item = BatchKoiItem(
                                path=str(fallback_path),
                                file_name=fallback_path.name,
                                file_type="error",
                                label="错误",
                                status="解析超时",
                                error="单个文件解析超过 30 秒，已跳过。",
                            )
                            if not progress(completed, fallback_path):
                                report.warnings.append("用户取消了批量扫描。")
                                cancelled = True
                                break
                            finish_parsed(fallback_index, fallback_path, item, False)
                        if cancelled:
                            for future in pending:
                                future.cancel()
                            break
                        if skipped_any:
                            submit_more()
                            continue
                    slow_path = next(iter(pending.values()))[1]
                    if not progress(completed, f"正在等待较慢文件... {slow_path.name}"):
                        report.warnings.append("用户取消了批量扫描。")
                        cancelled = True
                        for future in pending:
                            future.cancel()
                        break
                    continue
                for future in done:
                    fallback_index, fallback_path, _started_at = pending.pop(future)
                    try:
                        parsed_index, parsed_path, item, reused = future.result()
                    except Exception as exc:
                        parsed_index = fallback_index
                        parsed_path = fallback_path
                        item = BatchKoiItem(
                            path=str(fallback_path),
                            file_name=fallback_path.name,
                            file_type="error",
                            label="错误",
                            status="错误",
                            error=str(exc),
                        )
                        reused = False
                    completed += 1
                    if not progress(completed, parsed_path):
                        report.warnings.append("用户取消了批量扫描。")
                        cancelled = True
                        break
                    finish_parsed(parsed_index, parsed_path, item, reused)
                if cancelled:
                    for future in pending:
                        future.cancel()
                    break
                submit_more()
            if cancelled:
                executor.shutdown(wait=False, cancel_futures=True)

    if reused_count:
        report.warnings.append(f"增量扫描复用缓存条目：{reused_count} 个。")
    report.png_files = scan_counts["png_files"]
    report.card_files = scan_counts["card_files"]
    report.character_cards = scan_counts["character_cards"]
    report.coordinate_cards = scan_counts["coordinate_cards"]
    report.scene_cards = scan_counts["scene_cards"]
    report.ordinary_png = scan_counts["ordinary_png"]
    report.unknown_png = scan_counts["unknown_png"]
    report.error_files = scan_counts["error_files"]
    report.total_required = scan_counts["total_required"]
    report.total_missing = scan_counts["total_missing"]
    report.total_available = scan_counts["total_available"]
    report.total_not_found = scan_counts["total_not_found"]
    if limited_report_items and len(report.items) < report.scanned_files:
        setattr(report, "_report_items_limited", True)
        report.warnings.append(
            f"为降低内存占用，扫描报告只保留前 {len(report.items)} / {report.scanned_files} 个条目；完整列表已写入资源索引。"
        )
    if check_dependencies:
        for scan_game in sorted(detected_games):
            if scan_game not in game_mods_paths:
                report.warnings.append(f"未设置 {scan_game.upper()} 游戏 Mods 目录；识别为 {scan_game.upper()} 的卡片无法判断已安装。")
    return report


def enrich_batch_report_details(
    report: BatchKoiReport,
    *,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> BatchKoiReport:
    """按需补全批处理报告的深度字段。

    文件夹浏览时保持轻量扫描；用户点击导出 JSON/CSV/TXT 时再补 SHA256、
    PNG 附加段、版本、ProductNo、KKEx、场景摘要等详细信息。依赖缺失统计仍由
    “Mod 缺失检查 / 批量 Mod 缺失检查”负责，避免导出动作暗中扫描 Mods 索引。
    """

    items = list(report.items or [])
    total = len(items)
    for index, item in enumerate(items, 1):
        path_text = str(getattr(item, "path", "") or "")
        if progress_callback:
            try:
                if progress_callback(index, total, path_text) is False:
                    report.warnings.append("用户取消了导出前的深度信息补全。")
                    return report
            except Exception:
                pass
        path = Path(path_text)
        if not path.is_file():
            continue
        try:
            card = detect_card(
                path,
                use_optional_kkloader=False,
                compute_sha256=True,
                extract_dependencies=False,
            )
            item.file_size = card.file_size
            item.png_size = card.png_size
            item.extra_size = card.extra_size
            item.sha256 = card.sha256
            item.marker = card.marker or item.marker
            item.label = card.card_label or item.label
            item.is_png = card.is_png
            item.is_card = card.is_card
            item.has_kkex = item.has_kkex or bool(card.has_kkex)
            item.has_about = item.has_about or bool(card.has_about)
            if getattr(card, "personality", ""):
                item.personality = getattr(card, "personality", "")
            if getattr(card, "personality_id", None) is not None:
                item.personality_id = getattr(card, "personality_id", None)
            if getattr(card, "personality_name", ""):
                item.personality_name = getattr(card, "personality_name", "")
            if card.card_type:
                item.file_type = _type_from_card_type(card.card_type)
                item.game = _game_from_card_type(card.card_type, report.game)
            if item.is_card:
                _enrich_item(item, path, deep=True, update_dependency_summary=False)
        except Exception as exc:
            item.warnings.append(f"导出前深度信息补全失败：{exc}")
    return report



def batch_available_mod_paths(report: BatchKoiReport) -> list[str]:
    """Return unique repository zipmod paths that can补齐 current batch report."""
    seen: set[str] = set()
    paths: list[str] = []
    for item in report.items:
        for raw in item.available_mod_paths:
            if raw and raw not in seen:
                seen.add(raw)
                paths.append(raw)
    return paths


def copy_batch_available_mods(report: BatchKoiReport, target_dir: str | Path) -> tuple[int, list[str]]:
    paths = [Path(p) for p in batch_available_mod_paths(report) if Path(p).is_file()]
    return copy_files_preserve_names(paths, Path(target_dir))

def batch_report_to_json(report: BatchKoiReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def batch_report_to_text(report: BatchKoiReport) -> str:
    lines: list[str] = []
    lines.append("恋活批处理报告")
    lines.append("=" * 42)
    lines.append(f"目录：{report.root}")
    lines.append(f"递归扫描：{'是' if report.recursive else '否'}")
    lines.append(f"目标游戏：{report.game.upper()}（批量检查会优先按每张卡自动识别 KK/KKS）")
    lines.append(f"默认游戏 Mods：{report.game_mods_path or '-'}")
    lines.append(f"Mod 仓库：{report.repository_path or '-'}")
    lines.append("")
    lines.append("汇总：")
    lines.append(f"- 扫描 PNG：{report.scanned_files}")
    lines.append(f"- 识别卡片：{report.card_files}")
    lines.append(f"- 人物卡：{report.character_cards}")
    lines.append(f"- 坐标/服装卡：{report.coordinate_cards}")
    lines.append(f"- 场景卡：{report.scene_cards}")
    lines.append(f"- 普通 PNG：{report.ordinary_png}")
    lines.append(f"- 未知附加数据 PNG：{report.unknown_png}")
    lines.append(f"- 错误文件：{report.error_files}")
    lines.append(f"- 所需 Mod：{report.total_required}")
    lines.append(f"- 缺失 Mod：{report.total_missing}")
    lines.append(f"- 仓库可补齐：{report.total_available}")
    lines.append(f"- 仓库未找到：{report.total_not_found}")
    lines.append("")
    if report.warnings:
        lines.append("警告：")
        for warning in report.warnings:
            lines.append(f"- {warning}")
        lines.append("")
    lines.append("明细：")
    for item in report.items:
        display_name = item.name or item.nickname or "-"
        personality = item.personality_name or item.personality or "-"
        game_text = item.game.upper() if item.game else report.game.upper()
        lines.append(f"[{item.file_type}/{game_text}] {item.file_name} | {item.label} | {display_name} | 性格 {personality} | 所需 {item.required_count} / 缺失 {item.missing_count} / 可补 {item.available_count} / 未找到 {item.not_found_count} | {item.status}")
        if item.error:
            lines.append(f"  错误：{item.error}")
        for warning in item.warnings[:3]:
            lines.append(f"  提示：{warning}")
        for note in getattr(item, "dependency_match_notes", [])[:3]:
            lines.append(f"  匹配：{note}")
    return "\n".join(lines)


def save_batch_report_json(path: str | Path, report: BatchKoiReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(batch_report_to_json(report), encoding="utf-8")


def save_batch_report_text(path: str | Path, report: BatchKoiReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(batch_report_to_text(report), encoding="utf-8")


def save_batch_report_csv(path: str | Path, report: BatchKoiReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "file_name",
        "path",
        "game",
        "game_mods_path",
        "file_type",
        "label",
        "marker",
        "name",
        "nickname",
        "personality",
        "personality_id",
        "personality_name",
        "version",
        "product_no",
        "has_kkex",
        "has_about",
        "scene_object_count",
        "scene_embedded_character_count",
        "required_count",
        "installed_count",
        "missing_count",
        "available_count",
        "not_found_count",
        "installed_guids",
        "missing_guids",
        "available_guids",
        "not_found_guids",
        "available_mod_paths",
        "available_mod_names",
        "dependency_match_notes",
        "status",
        "error",
        "sha256",
    ]
    with target.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for item in report.items:
            data = item.to_dict()
            writer.writerow({field: data.get(field, "") for field in fields})
