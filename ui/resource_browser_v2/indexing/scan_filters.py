# 卡片浏览器扫描过滤：过滤普通 PNG、缺失路径和扫描取消结果。
from __future__ import annotations

from pathlib import Path

from core.koi_loader.card_item_filter import (
    ORDINARY_PNG_LABELS,
    item_is_ordinary_png,
    item_should_show_in_card_browser,
    item_status_text,
)
from core.koi_tools import BatchKoiItem, BatchKoiReport


_CANCELLED_MARKERS = {
    "用户取消了批量扫描",
    "\u9422\u3126\u57db\u9359\u6828\u79f7\u6d5c\u55d8\u58d2\u95b2\u5fd4\u58c2\u93bb?",
}
_CARD_TYPE_LABELS = {
    "character": "\u89d2\u8272\u5361",
    "coordinate": "\u670d\u88c5\u5361",
    "scene": "\u573a\u666f\u5361",
}


# 这个函数块负责刷新管理页报告counts视图或缓存，保持当前筛选和选择语义。 这里兼容旧卡片管理扫描入口。
def _refresh_manage_report_counts(report: BatchKoiReport) -> None:
    items = list(getattr(report, "items", []) or [])
    report.items = items
    report.scanned_files = len(items)
    report.png_files = sum(1 for item in items if getattr(item, "is_png", False))
    report.card_files = sum(1 for item in items if getattr(item, "is_card", False))
    report.character_cards = sum(1 for item in items if getattr(item, "file_type", "") == "character")
    report.coordinate_cards = sum(1 for item in items if getattr(item, "file_type", "") == "coordinate")
    report.scene_cards = sum(1 for item in items if getattr(item, "file_type", "") == "scene")
    report.ordinary_png = sum(
        1
        for item in items
        if getattr(item, "is_png", False)
        and not getattr(item, "is_card", False)
        and item_status_text(item) in _ORDINARY_PNG_LABELS
    )
    report.unknown_png = sum(
        1
        for item in items
        if getattr(item, "is_png", False)
        and not getattr(item, "is_card", False)
        and item_status_text(item) not in _ORDINARY_PNG_LABELS
    )
    report.error_files = sum(1 for item in items if getattr(item, "file_type", "") == "error")
    report.total_required = sum(int(getattr(item, "required_count", 0) or 0) for item in items)
    report.total_missing = sum(int(getattr(item, "missing_count", 0) or 0) for item in items)
    report.total_available = sum(int(getattr(item, "available_count", 0) or 0) for item in items)
    report.total_not_found = sum(int(getattr(item, "not_found_count", 0) or 0) for item in items)


# 这个函数块负责处理管理页条目isordinarypng，保持旧扫描数据和 v2 索引服务一致。
def _manage_item_is_ordinary_png(item: BatchKoiItem) -> bool:
    return item_is_ordinary_png(item)


# 这个函数块负责处理筛选管理页报告ordinarypng，保持旧扫描数据和 v2 索引服务一致。
def _filter_manage_report_ordinary_png(report: BatchKoiReport) -> int:
    items = list(getattr(report, "items", []) or [])
    kept = [item for item in items if not _manage_item_is_ordinary_png(item)]
    removed = len(items) - len(kept)
    if removed:
        report.items = kept
        if not bool(getattr(report, "_report_items_limited", False)):
            _refresh_manage_report_counts(report)
        warnings = list(getattr(report, "warnings", []) or [])
        warnings.append(f"\u5df2\u8fc7\u6ee4\u666e\u901a PNG\uff1a{removed} \u4e2a")
        report.warnings = warnings
    return removed


# 这个函数块负责处理筛选管理页报告non卡片resources，保持旧扫描数据和 v2 索引服务一致。
def _filter_manage_report_non_card_resources(report: BatchKoiReport) -> int:
    items = list(getattr(report, "items", []) or [])
    kept = [item for item in items if item_should_show_in_card_browser(item)]
    removed = len(items) - len(kept)
    if removed:
        report.items = kept
        if not bool(getattr(report, "_report_items_limited", False)):
            _refresh_manage_report_counts(report)
        warnings = list(getattr(report, "warnings", []) or [])
        warnings.append(f"已过滤非卡片 PNG：{removed} 个")
        report.warnings = warnings
    return removed


# 这个函数块负责处理UserData筛选mode标签文本，保持旧扫描数据和 v2 索引服务一致。
def _userdata_filter_mode_label(mode: str) -> str:
    return _CARD_TYPE_LABELS.get(str(mode or "all").strip().lower(), "\u5361\u7247")


# 这个函数块负责处理筛选管理页报告卡片type，保持旧扫描数据和 v2 索引服务一致。
def _filter_manage_report_card_type(report: BatchKoiReport, mode: str) -> int:
    mode = str(mode or "all").strip().lower()
    if mode not in {"character", "coordinate", "scene"}:
        return 0
    items = list(getattr(report, "items", []) or [])
    kept = [item for item in items if str(getattr(item, "file_type", "") or "") == mode]
    removed = len(items) - len(kept)
    if removed:
        label = _CARD_TYPE_LABELS.get(mode, mode)
        report.items = kept
        if not bool(getattr(report, "_report_items_limited", False)):
            _refresh_manage_report_counts(report)
        warnings = list(getattr(report, "warnings", []) or [])
        warnings.append(f"UserData \u626b\u63cf\u4ec5\u663e\u793a{label}\uff0c\u5df2\u8fc7\u6ee4\u5176\u4ed6\u6761\u76ee\uff1a{removed} \u4e2a")
        report.warnings = warnings
    return removed


# 这个函数块负责应用管理页报告筛选结果，把后台数据转换为当前 UI 状态。 这里兼容旧卡片管理扫描入口。
def _apply_manage_report_filters(report: BatchKoiReport, options: dict | None = None) -> None:
    if not options:
        return
    if options.get("filter_ordinary_png"):
        try:
            raw_items = list(getattr(report, "items", []) or [])
            setattr(report, "_manage_raw_png_files", sum(1 for item in raw_items if getattr(item, "is_png", False)))
            setattr(report, "_manage_raw_card_files", sum(1 for item in raw_items if getattr(item, "is_card", False)))
            setattr(report, "_manage_userdata_card_files", sum(1 for item in raw_items if getattr(item, "is_card", False)))
        except Exception:
            pass
        _filter_manage_report_ordinary_png(report)
        _filter_manage_report_non_card_resources(report)
    _filter_manage_report_card_type(report, str(options.get("card_type_filter", "all") or "all"))


# 这个函数块负责处理管理页报告wascancelled，保持旧扫描数据和 v2 索引服务一致。
def _manage_report_was_cancelled(report: BatchKoiReport) -> bool:
    warnings = [str(item) for item in list(getattr(report, "warnings", []) or [])]
    return any(any(marker in warning for marker in _CANCELLED_MARKERS) for warning in warnings)


# 这个函数块负责处理prune缺失管理页报告条目，保持旧扫描数据和 v2 索引服务一致。
def _prune_missing_manage_report_items(report: BatchKoiReport) -> int:
    items = list(getattr(report, "items", []) or [])
    kept: list[BatchKoiItem] = []
    removed = 0
    for item in items:
        path = str(getattr(item, "path", "") or "")
        try:
            exists = bool(path) and Path(path).is_file()
        except Exception:
            exists = False
        if exists:
            kept.append(item)
        else:
            removed += 1
    if removed:
        report.items = kept
        if not bool(getattr(report, "_report_items_limited", False)):
            _refresh_manage_report_counts(report)
        warnings = list(getattr(report, "warnings", []) or [])
        warnings.append(f"\u5df2\u79fb\u9664\u4e0d\u5b58\u5728\u7684\u7f13\u5b58\u6761\u76ee\uff1a{removed} \u4e2a")
        report.warnings = warnings
    return removed
