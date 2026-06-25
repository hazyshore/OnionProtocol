# 卡片浏览器 Mod 操作：处理依赖检查队列和复制可补 Mod。
from __future__ import annotations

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
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5361\u7247\u6d4f\u89c8\u5668\u4e2d\u9009\u62e9\u8981\u68c0\u67e5\u7684\u5361\u3002")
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
        QMessageBox.information(self, "\u63d0\u793a", "\u9009\u4e2d\u7684\u9879\u76ee\u91cc\u6ca1\u6709\u53ef\u68c0\u67e5\u7684\u5361\u7247\u6587\u4ef6\u3002")
        return

    progress = None
    if len(valid_paths) > 1:
        progress = QProgressDialog("\u51c6\u5907\u68c0\u67e5 Mod \u7f3a\u5931...", "\u53d6\u6d88", 0, len(valid_paths), self)
        progress.setWindowTitle("Mod \u7f3a\u5931\u68c0\u67e5")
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
            progress.setLabelText(f"\u6b63\u5728\u68c0\u67e5\uff1a{index}/{len(valid_paths)}\n{Path(path).name}")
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
            QMessageBox.information(self, "\u5b8c\u6210", f"\u6240\u9700 {len(report.required)}\uff0c\u7f3a\u5931 {len(report.missing)}\uff0c\u4ed3\u5e93\u53ef\u8865 {len(report.available)}\u3002\u62a5\u544a\u5df2\u5199\u5165\u8fd0\u884c\u65e5\u5fd7\u3002")
        else:
            message = (
                f"\u5df2\u68c0\u67e5 {len(reports)} \u5f20\u5361\u3002\n"
                f"\u6240\u9700 {total_required}\uff0c\u7f3a\u5931 {total_missing}\uff0c\u4ed3\u5e93\u53ef\u8865 {total_available}\uff0c\u4ed3\u5e93\u672a\u627e\u5230 {total_not_found}\u3002\n"
                "\u62a5\u544a\u5df2\u5199\u5165\u8fd0\u884c\u65e5\u5fd7\u3002"
            )
            if errors:
                message += f"\n\n\u5931\u8d25 {len(errors)} \u9879\uff1a\n" + "\n".join(errors[:8])
            QMessageBox.information(self, "\u5b8c\u6210", message)
    elif errors:
        QMessageBox.warning(self, "\u68c0\u67e5\u5931\u8d25", "\n".join(errors[:12]))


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
            return Path(mods), f"{game.upper()} \u6e38\u620f Mods \u76ee\u5f55", ""
        return card.parent, "\u5361\u7247\u6240\u5728\u6587\u4ef6\u5939", f"\u672a\u8bbe\u7f6e {game.upper()} Mods \u76ee\u5f55\uff0c\u5df2\u6539\u4e3a\u590d\u5236\u5230\u5361\u7247\u6240\u5728\u6587\u4ef6\u5939"
    return card.parent, "\u5361\u7247\u6240\u5728\u6587\u4ef6\u5939", ""


# 这个函数块负责处理确认复制可用性group计划，保持旧动作入口统一走 v2 operations。
def _confirm_copy_available_group_plan(self, groups: dict[str, dict], skipped: list[str], warnings: list[str]) -> bool:
    total_sources = 0
    conflict_count = 0
    lines = [
        "\u5c06\u590d\u5236\u6240\u9009\u5361\u7247\u7684\u4ed3\u5e93\u53ef\u8865 Mod\u3002",
        "",
        "\u76ee\u6807\u89c4\u5219\uff1a",
        "- \u9009\u4e2d\u6e38\u620f\u76ee\u5f55\u5185\u7684\u89d2\u8272\u5361\uff1a\u590d\u5236\u5230\u5bf9\u5e94\u6e38\u620f Mods \u76ee\u5f55\u3002",
        "- \u9009\u4e2d\u975e\u6e38\u620f\u76ee\u5f55\u5185\u7684\u89d2\u8272\u5361\uff1a\u590d\u5236\u5230\u8be5\u89d2\u8272\u5361\u6240\u5728\u6587\u4ef6\u5939\u3002",
        "- \u53ea\u590d\u5236\uff0c\u4e0d\u79fb\u52a8\u6e90\u6587\u4ef6\uff1b\u540c\u540d\u6587\u4ef6\u5df2\u5b58\u5728\u65f6\u8df3\u8fc7\uff0c\u4e0d\u8986\u76d6\u3002",
        "",
        "\u590d\u5236\u8ba1\u5212\uff1a",
    ]
    for group in groups.values():
        sources = list(group.get("sources", []) or [])
        target = Path(group["target"])
        total_sources += len(sources)
        conflicts = [Path(src).name for src in sources if (target / Path(src).name).exists()]
        conflict_count += len(conflicts)
        lines.append(f"- {group.get('label', '\u76ee\u6807\u76ee\u5f55')}\uff1a{len(sources)} \u4e2a -> {target}")
    lines.extend([
        "",
        f"\u5f85\u590d\u5236 Mod\uff1a{total_sources} \u4e2a",
        f"\u540c\u540d\u5df2\u5b58\u5728\u5c06\u8df3\u8fc7\uff1a{conflict_count} \u4e2a",
    ])
    if warnings:
        lines.extend(["", "\u63d0\u793a\uff1a"])
        lines.extend(f"- {line}" for line in warnings[:10])
    if skipped:
        lines.extend(["", f"\u65e0\u53ef\u8865 Mod / \u5df2\u8df3\u8fc7\uff1a{len(skipped)} \u9879"])
        lines.extend(f"- {line}" for line in skipped[:10])
    lines.extend(["", "\u662f\u5426\u7ee7\u7eed\uff1f"])
    return QMessageBox.question(
        self,
        "\u786e\u8ba4\u590d\u5236\u53ef\u8865 Mod",
        "\n".join(lines),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    ) == QMessageBox.StandardButton.Yes


# 这个函数块负责处理复制可用性Mod来源管理页，保持旧动作入口统一走 v2 operations。
def copy_available_mods_from_manage(self):
    targets = _manage_action_target_paths(self)
    if not targets:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5361\u7247\u6d4f\u89c8\u5668\u4e2d\u9009\u62e9\u8981\u590d\u5236\u53ef\u8865 Mod \u7684\u89d2\u8272\u5361\u3002")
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
            skipped.append(f"{card_path.name or raw}\uff1a\u6587\u4ef6\u4e0d\u5b58\u5728")
            continue
        item = _find_batch_item_by_path(self, card_path)
        file_type = str(getattr(item, "file_type", "") or "") if item else ""
        if file_type and file_type != "character":
            skipped.append(f"{card_path.name}\uff1a\u53ea\u5904\u7406\u89d2\u8272\u5361\u7684\u53ef\u8865 Mod")
            continue
        available_paths = _available_mod_paths_for_card(self, card_path)
        if not available_paths:
            skipped.append(f"{card_path.name}\uff1a\u6ca1\u6709\u53ef\u8865 Mod\u3002\u8bf7\u5148\u6267\u884c Mod \u7f3a\u5931\u68c0\u67e5\u3002")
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
        message = "\u6240\u9009\u5361\u7247\u6ca1\u6709\u53ef\u590d\u5236\u7684\u4ed3\u5e93\u53ef\u8865 Mod\u3002"
        if skipped:
            message += "\n\n" + "\n".join(skipped[:12])
        QMessageBox.information(self, "\u63d0\u793a", message)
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
            f"[\u5361\u7247\u6d4f\u89c8\u5668] \u590d\u5236\u53ef\u8865 Mod \u5b8c\u6210\uff1a\u590d\u5236 {copied} \u4e2a\uff0c\u540c\u540d\u8df3\u8fc7 {skipped_existing} \u4e2a\uff0c\u5f02\u5e38 {len(errors)} \u4e2a\u3002",
            "  \u76ee\u6807\u89c4\u5219\uff1a\u6e38\u620f\u76ee\u5f55\u5185\u5361\u7247 -> \u6e38\u620f Mods\uff1b\u975e\u6e38\u620f\u76ee\u5f55\u5361\u7247 -> \u5361\u7247\u6240\u5728\u6587\u4ef6\u5939\u3002",
        ]
        for group in groups.values():
            lines.append(f"  - {group.get('label', '\u76ee\u6807\u76ee\u5f55')}\uff1a{len(group.get('sources', []))} \u4e2a -> {group['target']}")
        if skipped:
            lines.append("  \u8df3\u8fc7\uff1a")
            lines.extend(f"  - {line}" for line in skipped[:10])
        if errors:
            lines.append("  \u5f02\u5e38\uff1a")
            lines.extend(f"  - {line}" for line in errors[:10])
        self.log("\n".join(lines))

    message = f"\u5df2\u590d\u5236 {copied} \u4e2a Mod\uff0c\u8df3\u8fc7\u540c\u540d {skipped_existing} \u4e2a\u3002"
    if skipped:
        message += f"\n\u65e0\u53ef\u8865 / \u8df3\u8fc7\uff1a{len(skipped)} \u9879\u3002"
    if errors:
        message += f"\n\u5f02\u5e38 {len(errors)} \u4e2a\uff1a\n" + "\n".join(errors[:8])
    QMessageBox.information(self, "\u5b8c\u6210", message)
