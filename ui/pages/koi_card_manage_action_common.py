from __future__ import annotations

from pathlib import Path

from core.koi_loader.zipmod_cache import lookup_zipmod_info
from core.koi_tools import detect_card
from ui.pages.koi_card_manage_context import _game_from_card_marker
from ui.pages.koi_card_browser_action_context import (
    find_item_by_path as _find_manage_item_by_path,
    selected_card_paths as _selected_manage_card_paths,
    sync_item_to_index as _sync_manage_item_to_index,
)

def _find_batch_item_by_path(self, path: str | Path):
    return _find_manage_item_by_path(self, path)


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
    item.status = "\u7f3a\u5931" if report.missing else ("\u4f9d\u8d56\u5b8c\u6574" if report.required else "\u65e0\u4f9d\u8d56\u7ebf\u7d22")
    _sync_manage_item_to_index(self, item)


def _sync_selected_item_dependency_report(self, report) -> None:
    _sync_item_dependency_report(self, report, getattr(report, "card_path", ""))


def _recalculate_manage_dependency_totals(self) -> None:
    report = getattr(self, "koi_manage_last_report", None)
    if not report:
        return
    report.total_required = sum(int(getattr(item, "required_count", 0) or 0) for item in report.items)
    report.total_missing = sum(int(getattr(item, "missing_count", 0) or 0) for item in report.items)
    report.total_available = sum(int(getattr(item, "available_count", 0) or 0) for item in report.items)
    report.total_not_found = sum(int(getattr(item, "not_found_count", 0) or 0) for item in report.items)


def _manage_action_target_paths(self) -> list[str]:
    return _selected_manage_card_paths(self)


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



