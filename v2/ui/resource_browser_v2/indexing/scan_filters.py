# 卡片浏览器扫描过滤：过滤普通 PNG、缺失路径和扫描取消结果。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from core.koi_loader.card_item_filter import (
    item_is_ordinary_png,
    item_should_show_in_card_browser,
)
from core.koi_tools import BatchKoiItem, BatchKoiReport


_CANCELLED_MARKERS = {
    tr("card_browser.module.text_8cf287425b"),
    tr("card_browser.module.text_2bce3a70d9"),
}
_CARD_TYPE_LABELS = {
    "character": tr("card_browser.organize_current_manage_folder.text_5faece5e08"),
    "coordinate": tr("card_browser.organize_current_manage_folder.text_65bef0dc74"),
    "scene": tr("card_browser.organize_current_manage_folder.text_f02fb4430f"),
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
    report.ordinary_png = sum(1 for item in items if item_is_ordinary_png(item))
    report.unknown_png = sum(
        1
        for item in items
        if getattr(item, "is_png", False)
        and not getattr(item, "is_card", False)
        and not item_is_ordinary_png(item)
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
        warnings.append(tr("card_browser.filter_manage_report_ordinary_png.text_c4f10a31ed", value1=removed))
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
        warnings.append(tr("card_browser.filter_manage_report_non_card_resources.text_263c70d568", value1=removed))
        report.warnings = warnings
    return removed


# 这个函数块负责处理UserData筛选mode标签文本，保持旧扫描数据和 v2 索引服务一致。
def _userdata_filter_mode_label(mode: str) -> str:
    return _CARD_TYPE_LABELS.get(str(mode or "all").strip().lower(), tr("card_browser.userdata_filter_mode_label.text_46b64b21f0"))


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
        warnings.append(tr("card_browser.filter_manage_report_card_type.text_676ced1e42", value1=label, value2=removed))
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
        warnings.append(tr("card_browser.prune_missing_manage_report_items.text_ee16fdf15d", value1=removed))
        report.warnings = warnings
    return removed
