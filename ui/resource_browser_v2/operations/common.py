# 卡片浏览器操作通用逻辑：集中游戏识别、依赖更新和元数据写入。
from __future__ import annotations

from pathlib import Path

from core.koi_loader.batch_tools import BATCH_STATUS_COMPLETE, BATCH_STATUS_MISSING, BATCH_STATUS_NO_DEPENDENCIES
from core.koi_loader.zipmod_cache import lookup_zipmod_info
from core.koi_tools import detect_card
from ui.resource_browser_v2.shared import _game_from_card_marker
from ui.resource_browser_v2.shared import (
    find_item_by_path as _find_manage_item_by_path,
    selected_card_paths as _selected_manage_card_paths,
    sync_item_to_index as _sync_manage_item_to_index,
)

# 这个函数块负责处理findbatch条目按路径，保持旧动作入口统一走 v2 operations。
def _find_batch_item_by_path(self, path: str | Path):
    return _find_manage_item_by_path(self, path)


# 这个函数块负责同步条目依赖报告状态，保持浏览器视图和索引缓存一致。 这里的选择来源必须来自 v2 浏览器路径数据。
def _sync_item_dependency_report(self, report, path: str | Path | None = None) -> None:
    item = _find_batch_item_by_path(self, path or getattr(report, "card_path", ""))
    if item is None:
        return
    item.required_count = len(report.required)
    item.installed_count = len(report.installed)
    item.missing_count = len(report.missing)
    item.available_count = len(report.available)
    item.not_found_count = len(report.not_found)
    item.installed_guids = [req.guid for req in report.installed]
    item.missing_guids = [req.guid for req in report.missing]
    item.available_guids = [req.guid for req in report.available]
    item.not_found_guids = [req.guid for req in report.not_found]
    seen_paths: set[str] = set()
    item.available_mod_paths = []
    item.available_mod_names = []
    for req in report.available:
        info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
        if not info or not info.path or info.path in seen_paths:
            continue
        seen_paths.add(info.path)
        item.available_mod_paths.append(info.path)
        item.available_mod_names.append(info.name or info.file_name or req.guid)
    item.status = BATCH_STATUS_MISSING if report.missing else (BATCH_STATUS_COMPLETE if report.required else BATCH_STATUS_NO_DEPENDENCIES)
    _sync_manage_item_to_index(self, item)


# 这个函数块负责同步已选条目依赖报告状态，保持浏览器视图和索引缓存一致。 这里的选择来源必须来自 v2 浏览器路径数据。
def _sync_selected_item_dependency_report(self, report) -> None:
    _sync_item_dependency_report(self, report, getattr(report, "card_path", ""))


# 这个函数块负责处理recalculate管理页依赖totals，保持旧动作入口统一走 v2 operations。
def _recalculate_manage_dependency_totals(self) -> None:
    report = getattr(self, "koi_manage_last_report", None)
    if not report:
        return
    report.total_required = sum(int(getattr(item, "required_count", 0) or 0) for item in report.items)
    report.total_missing = sum(int(getattr(item, "missing_count", 0) or 0) for item in report.items)
    report.total_available = sum(int(getattr(item, "available_count", 0) or 0) for item in report.items)
    report.total_not_found = sum(int(getattr(item, "not_found_count", 0) or 0) for item in report.items)


# 这个函数块负责处理管理页动作目标路径，保持旧动作入口统一走 v2 operations。
def _manage_action_target_paths(self) -> list[str]:
    return _selected_manage_card_paths(self)


# 这个函数块负责处理重命名卡片元数据，保持旧动作入口统一走 v2 operations。
def _rename_card_metadata(self, path: str | Path):
    item = _find_batch_item_by_path(self, path)
    file_type = str(getattr(item, "file_type", "") or "") if item else ""
    game = str(getattr(item, "game", "") or "").strip().lower() if item else ""
    name = str(getattr(item, "name", "") or "").strip() if item else ""

    if not file_type or not game or not name:
        try:
            card = detect_card(
                Path(path),
                use_optional_kkloader=False,
                compute_sha256=False,
                extract_dependencies=False,
            )
            if not file_type:
                if card.card_type in {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character"}:
                    file_type = "character"
                elif card.card_type == "clothes":
                    file_type = "coordinate"
                elif card.card_type == "scene":
                    file_type = "scene"
                elif card.is_png:
                    file_type = "png"
                else:
                    file_type = "unknown"
            if not game:
                game = _game_from_card_marker(path)
            if not name:
                name = str(getattr(card, "character_name", "") or "").strip()
        except Exception:
            pass

    return item, file_type, game, name
