# 卡片浏览器 Mod 操作：处理依赖检查队列和复制可补 Mod。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from core.koi_loader.zipmod_cache import lookup_zipmod_info
from core.koi_tools import analyze_card_mod_dependencies
from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width
from ui.resource_browser_v2.shared import selected_card_paths as _selected_manage_card_paths
from ui.resource_browser_v2.operations.common import (
    _find_batch_item_by_path,
    _manage_action_target_paths,
    _recalculate_manage_dependency_totals,
    _sync_item_dependency_report,
)
from ui.resource_browser_v2.shared import _path_contains, _paths_for_game, _selected_game
from ui.resource_browser_v2.dependency_report import dependency_report_to_text
from ui.resource_browser_v2.file_ops import _copy_files_skip_existing
from ui.resource_browser_v2.shared import _path_match_key, selected_card_paths as _mod_check_target_paths, update_path_dependency_counts as update_row_dependency_counts_by_path


# 这个函数块负责处理检查已选卡片Mod，保持旧动作入口统一走 v2 operations。
def check_selected_card_mods(self):
    paths = _selected_manage_card_paths(self) or _mod_check_target_paths(self)
    if not paths:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.check_selected_card_mods.text_7cba167087"))
        return

    valid_paths: list[str] = []
    seen: set[str] = set()
    for path in paths:
        key = _path_match_key(path)
        if not path or key in seen:
            continue
        seen.add(key)
        if Path(path).is_file():
            valid_paths.append(path)
    if not valid_paths:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.check_selected_card_mods.text_92d4dfa829"))
        return

    progress = None
    if len(valid_paths) > 1:
        progress = QProgressDialog(tr("card_browser.check_selected_card_mods.text_52e841b538"), tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7"), 0, len(valid_paths), self)
        progress.setWindowTitle(tr("card_browser.check_selected_card_mods.text_c3bc1794d2"))
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        fix_progress_dialog_width(progress)
        configure_total_progress_dialog(progress)
        progress.show()

    reports = []
    errors: list[str] = []
    total_required = 0
    total_missing = 0
    total_available = 0
    total_not_found = 0

    for index, path in enumerate(valid_paths, 1):
        if progress is not None:
            if progress.wasCanceled():
                break
            progress.setValue(index - 1)
            progress.setLabelText(tr("card_browser.build_game_import_plan.text_0cd2b250e1", value1=index, value2=len(valid_paths), value3=Path(path).name))
            QApplication.processEvents()
        game = _selected_game(self, path=path)
        mods, repo = _paths_for_game(self, game)
        try:
            report = analyze_card_mod_dependencies(path, mods, repo, game=game)
            reports.append(report)
            total_required += len(report.required)
            total_missing += len(report.missing)
            total_available += len(report.available)
            total_not_found += len(report.not_found)
            _sync_item_dependency_report(self, report, path)
            update_row_dependency_counts_by_path(self, path, report)
            if hasattr(self, "log"):
                self.log(dependency_report_to_text(report))
        except Exception as exc:
            errors.append(f"{Path(path).name}\uff1a{exc}")

    if progress is not None:
        progress.setValue(len(valid_paths))
        progress.close()

    if reports:
        self.koi_manage_selected_dependency_report = reports[0] if len(reports) == 1 else None
        _recalculate_manage_dependency_totals(self)
        if len(reports) == 1:
            report = reports[0]
            QMessageBox.information(self, tr("card_browser.export_manage_batch_report.text_33246f6a5e"), tr("card_browser.check_selected_card_mods.text_a00248b4e9", value1=len(report.required), value2=len(report.missing), value3=len(report.available)))
        else:
            message = (
                tr("card_browser.check_selected_card_mods.text_08990964c3", value1=len(reports), value2=total_required, value3=total_missing, value4=total_available, value5=total_not_found)
            )
            if errors:
                message += tr("card_browser.check_selected_card_mods.text_cc6d3af182", value1=len(errors)) + "\n".join(errors[:8])
            QMessageBox.information(self, tr("card_browser.export_manage_batch_report.text_33246f6a5e"), message)
    elif errors:
        QMessageBox.warning(self, tr("card_browser.on_thread_finished.text_9fe494e79c"), "\n".join(errors[:12]))


# 这个函数块负责处理配置卡片路径用于游戏，保持旧动作入口统一走 v2 operations。
def _configured_card_paths_for_game(self, game: str) -> list[Path]:
    cfg = getattr(self, "koi_paths", {}) or {}
    roots: list[Path] = []
    for key in (f"{game}_female", f"{game}_male", f"{game}_coordinate", f"{game}_scene"):
        raw = str(cfg.get(key, "") or "").strip()
        if not raw:
            continue
        p = Path(raw)
        roots.append(p)
        if key.endswith(("_female", "_male")):
            parent = p.parent
            if parent.name.lower() == "chara":
                roots.append(parent)
    return roots


# 这个函数块负责处理卡片isinside配置游戏文件夹，保持旧动作入口统一走 v2 operations。
def _card_is_inside_configured_game_folder(self, card_path: str | Path, game: str) -> bool:
    if game not in {"kk", "kks"}:
        return False
    path = Path(card_path)
    for root in _configured_card_paths_for_game(self, game):
        if _path_contains(root, path):
            return True
    return False


# 这个函数块负责处理游戏用于可用性Mod复制，保持旧动作入口统一走 v2 operations。
def _game_for_available_mod_copy(self, card_path: str | Path, item=None, dep_report=None) -> str:
    game = str(getattr(item, "game", "") or "").strip().lower() if item else ""
    if not game and dep_report is not None:
        game = str(getattr(dep_report, "game", "") or "").strip().lower()
    if game not in {"kk", "kks"}:
        game = _selected_game(self, path=str(card_path))
    return game if game in {"kk", "kks"} else ""


# 这个函数块负责处理可用性Mod路径来源依赖报告，保持旧动作入口统一走 v2 operations。
def _available_mod_paths_from_dependency_report(dep_report) -> list[Path]:
    paths: list[Path] = []
    seen: set[str] = set()
    if dep_report is None:
        return paths
    for req in getattr(dep_report, "available", []) or []:
        resolution = dep_report.resolution_for(getattr(req, "guid", "")) if hasattr(dep_report, "resolution_for") else None
        raw = str(getattr(resolution, "path", "") or "") if resolution is not None else ""
        if not raw:
            info, _matched_guid = lookup_zipmod_info(getattr(dep_report, "repo_index", {}), getattr(req, "guid", ""))
            raw = str(getattr(info, "path", "") or "") if info else ""
        if not raw:
            continue
        p = Path(raw)
        key = _path_match_key(p)
        if p.is_file() and key not in seen:
            seen.add(key)
            paths.append(p)
    return paths


# 这个函数块负责处理可用性Mod路径用于卡片，保持旧动作入口统一走 v2 operations。
def _available_mod_paths_for_card(self, card_path: str | Path) -> list[Path]:
    target_key = _path_match_key(card_path)
    selected_report = getattr(self, "koi_manage_selected_dependency_report", None)
    if selected_report is not None and _path_match_key(getattr(selected_report, "card_path", "")) == target_key:
        paths = _available_mod_paths_from_dependency_report(selected_report)
        if paths:
            return paths

    item = _find_batch_item_by_path(self, card_path)
    paths: list[Path] = []
    seen: set[str] = set()
    for raw in getattr(item, "available_mod_paths", []) or []:
        p = Path(str(raw))
        key = _path_match_key(p)
        if p.is_file() and key not in seen:
            seen.add(key)
            paths.append(p)
    return paths


# 这个函数块负责处理可用性Mod复制目标用于卡片，保持旧动作入口统一走 v2 operations。
def _available_mod_copy_target_for_card(self, card_path: str | Path, game: str) -> tuple[Path, str, str]:
    card = Path(card_path)
    if game in {"kk", "kks"} and _card_is_inside_configured_game_folder(self, card, game):
        mods, _repo = _paths_for_game(self, game)
        if mods:
            return Path(mods), tr("card_browser.available_mod_copy_target_for_card.text_7de4b7a2a9", value1=game.upper()), ""
        return card.parent, tr("card_browser.available_mod_copy_target_for_card.text_e5458d1018"), tr("card_browser.available_mod_copy_target_for_card.text_0126aaf701", value1=game.upper())
    return card.parent, tr("card_browser.available_mod_copy_target_for_card.text_e5458d1018"), ""


# 这个函数块负责处理确认复制可用性group计划，保持旧动作入口统一走 v2 operations。
def _confirm_copy_available_group_plan(self, groups: dict[str, dict], skipped: list[str], warnings: list[str]) -> bool:
    total_sources = 0
    conflict_count = 0
    lines = [
        tr("card_browser.confirm_copy_available_group_plan.text_10244668da"),
        "",
        tr("card_browser.confirm_copy_available_group_plan.text_9acd3b96f6"),
        tr("card_browser.confirm_copy_available_group_plan.text_84bc7d615a"),
        tr("card_browser.confirm_copy_available_group_plan.text_a75a9c724b"),
        tr("card_browser.confirm_copy_available_group_plan.text_cd1179491c"),
        "",
        tr("card_browser.confirm_copy_available_group_plan.text_87fb3c12b5"),
    ]
    for group in groups.values():
        sources = list(group.get("sources", []) or [])
        target = Path(group["target"])
        total_sources += len(sources)
        conflicts = [Path(src).name for src in sources if (target / Path(src).name).exists()]
        conflict_count += len(conflicts)
        lines.append(tr("card_browser.confirm_copy_available_group_plan.text_5dc8b5be59", value1=group.get('label', tr("card_browser.confirm_copy_available_group_plan.text_4b86a8d309")), value2=len(sources), value3=target))
    lines.extend([
        "",
        tr("card_browser.confirm_copy_available_group_plan.text_81ee4e1894", value1=total_sources),
        tr("card_browser.confirm_copy_available_group_plan.text_8839c9e675", value1=conflict_count),
    ])
    if warnings:
        lines.extend(["", tr("card_browser.log_card_path_detail.text_3857afe0ca")])
        lines.extend(f"- {line}" for line in warnings[:10])
    if skipped:
        lines.extend(["", tr("card_browser.confirm_copy_available_group_plan.text_aa9d865660", value1=len(skipped))])
        lines.extend(f"- {line}" for line in skipped[:10])
    lines.extend(["", tr("card_browser.confirm_copy_available_group_plan.text_9bc048ac21")])
    return QMessageBox.question(
        self,
        tr("card_browser.confirm_copy_available_group_plan.text_3c897659a0"),
        "\n".join(lines),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    ) == QMessageBox.StandardButton.Yes


# 这个函数块负责处理复制可用性Mod来源管理页，保持旧动作入口统一走 v2 operations。
def copy_available_mods_from_manage(self):
    targets = _manage_action_target_paths(self)
    if not targets:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.copy_available_mods_from_manage.text_57cc0c747b"))
        return

    groups: dict[str, dict] = {}
    skipped: list[str] = []
    warnings: list[str] = []
    seen_cards: set[str] = set()

    for raw in targets:
        card_path = Path(str(raw))
        card_key = _path_match_key(card_path)
        if not card_key or card_key in seen_cards:
            continue
        seen_cards.add(card_key)
        if not card_path.is_file():
            skipped.append(tr("card_browser.organize_current_manage_folder.text_4312137d73", value1=card_path.name or raw))
            continue
        item = _find_batch_item_by_path(self, card_path)
        file_type = str(getattr(item, "file_type", "") or "") if item else ""
        if file_type and file_type != "character":
            skipped.append(tr("card_browser.copy_available_mods_from_manage.text_a0451557d1", value1=card_path.name))
            continue
        available_paths = _available_mod_paths_for_card(self, card_path)
        if not available_paths:
            skipped.append(tr("card_browser.copy_available_mods_from_manage.text_577ec68c26", value1=card_path.name))
            continue
        game = _game_for_available_mod_copy(self, card_path, item)
        target_dir, label, warning = _available_mod_copy_target_for_card(self, card_path, game)
        if warning:
            warnings.append(f"{card_path.name}\uff1a{warning}")
        group_key = _path_match_key(target_dir)
        group = groups.setdefault(group_key, {"target": target_dir, "label": label, "sources": [], "source_keys": set()})
        for src in available_paths:
            src_key = _path_match_key(src)
            if src_key and src_key not in group["source_keys"]:
                group["source_keys"].add(src_key)
                group["sources"].append(Path(src))

    if not groups:
        message = tr("card_browser.copy_available_mods_from_manage.text_df09776af4")
        if skipped:
            message += "\n\n" + "\n".join(skipped[:12])
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), message)
        return

    if not _confirm_copy_available_group_plan(self, groups, skipped, warnings):
        return

    copied = 0
    skipped_existing = 0
    errors: list[str] = []
    for group in groups.values():
        group_copied, group_skipped, group_errors = _copy_files_skip_existing(group["sources"], group["target"])
        copied += group_copied
        skipped_existing += len(group_skipped)
        errors.extend(group_errors)

    if hasattr(self, "log"):
        lines = [
            tr("card_browser.copy_available_mods_from_manage.text_f24848b717", value1=copied, value2=skipped_existing, value3=len(errors)),
            tr("card_browser.copy_available_mods_from_manage.text_afcdab0a4a"),
        ]
        for group in groups.values():
            lines.append(tr("card_browser.copy_available_mods_from_manage.text_fb9ae451ce", value1=group.get('label', tr("card_browser.confirm_copy_available_group_plan.text_4b86a8d309")), value2=len(group.get('sources', [])), value3=group['target']))
        if skipped:
            lines.append(tr("card_browser.copy_available_mods_from_manage.text_f070935111"))
            lines.extend(f"  - {line}" for line in skipped[:10])
        if errors:
            lines.append(tr("card_browser.copy_available_mods_from_manage.text_d5674c44eb"))
            lines.extend(f"  - {line}" for line in errors[:10])
        self.log("\n".join(lines))

    message = tr("card_browser.copy_available_mods_from_manage.text_a23e83818d", value1=copied, value2=skipped_existing)
    if skipped:
        message += tr("card_browser.copy_available_mods_from_manage.text_a57a207fbc", value1=len(skipped))
    if errors:
        message += tr("card_browser.copy_available_mods_from_manage.text_9034771c37", value1=len(errors)) + "\n".join(errors[:8])
    QMessageBox.information(self, tr("card_browser.export_manage_batch_report.text_33246f6a5e"), message)
