# 卡片浏览器导入分享操作：处理导入游戏、分享中心和预览对话框。
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Qt, Slot
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from core.koi_tools import analyze_card_mod_dependencies, detect_card
from ui.dialogs import ThemedMessageBox, configure_total_progress_dialog, fix_progress_dialog_width
from ui.resource_browser_v2.operations.common import (
    _find_batch_item_by_path,
    _manage_action_target_paths,
    _rename_card_metadata,
    _sync_item_dependency_report,
)
from ui.resource_browser_v2.shared import (
    _is_configured_game_folder,
    _manage_folder_text,
    _path_contains,
    _paths_for_game,
    _selected_game,
    update_manage_organize_button_state,
)
from ui.resource_browser_v2.file_ops import _copy_one_skip_existing
from ui.resource_browser_v2.shared import _path_match_key, update_path_dependency_counts as update_row_dependency_counts_by_path


# 这个函数块负责推断卡片性别结果，在索引信息不足时补齐动作所需字段。 这里的选择来源必须来自 v2 浏览器路径数据。
def _infer_card_gender(self, path: str | Path, game: str = "", item=None) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    game = str(game or getattr(item, "game", "") or "").lower()
    p = Path(path)
    for candidate_game in ([game] if game in {"kk", "kks"} else ["kk", "kks"]):
        female = str(cfg.get(f"{candidate_game}_female", "") or "").strip()
        male = str(cfg.get(f"{candidate_game}_male", "") or "").strip()
        try:
            if female and _path_contains(Path(female), p):
                return "female"
            if male and _path_contains(Path(male), p):
                return "male"
        except Exception:
            pass
    name = p.name.lower()
    if re.search(r"(^|[_\- .])(f|female|chara_f|koikatu_f)([_\- .]|$)", name) or name.startswith("koikatu_f"):
        return "female"
    if re.search(r"(^|[_\- .])(m|male|chara_m|koikatu_m)([_\- .]|$)", name) or name.startswith("koikatu_m"):
        return "male"
    try:
        card = detect_card(p, use_optional_kkloader=False, compute_sha256=False, extract_dependencies=False)
        gender = str(getattr(card, "gender", "") or "").strip().lower()
        if gender in {"female", "male"}:
            return gender
    except Exception:
        pass
    return "female"


# 这个函数块负责处理目标目录用于游戏导入，保持旧动作入口统一走 v2 operations。
def _target_dir_for_game_import(self, path: str | Path):
    item, file_type, game, _name = _rename_card_metadata(self, path)
    game = (game or getattr(item, "game", "") or "").strip().lower()
    if game not in {"kk", "kks"}:
        game = _selected_game(self, path=str(path))
    cfg = getattr(self, "koi_paths", {}) or {}
    if file_type == "character":
        gender = _infer_card_gender(self, path, game, item)
        if gender not in {"female", "male"}:
            return None, file_type, game, "\u65e0\u6cd5\u5224\u65ad\u89d2\u8272\u5361\u6027\u522b"
        target = str(cfg.get(f"{game}_{gender}", "") or "").strip()
        if not target:
            return None, file_type, game, f"\u672a\u8bbe\u7f6e {game.upper()} {gender} \u89d2\u8272\u5361\u76ee\u5f55"
        return Path(target), file_type, game, ""
    if file_type == "coordinate":
        target = str(cfg.get(f"{game}_coordinate", "") or "").strip()
        if not target:
            return None, file_type, game, f"\u672a\u8bbe\u7f6e {game.upper()} \u670d\u88c5\u5361\u76ee\u5f55"
        return Path(target), file_type, game, ""
    if file_type == "scene":
        target = str(cfg.get(f"{game}_scene", "") or "").strip()
        if not target:
            return None, file_type, game, f"\u672a\u8bbe\u7f6e {game.upper()} \u573a\u666f\u5361\u76ee\u5f55"
        return Path(target), file_type, game, ""
    return None, file_type, game, "\u53ea\u652f\u6301\u89d2\u8272\u5361\u3001\u670d\u88c5\u5361\u3001\u573a\u666f\u5361"


# 这个函数块负责处理依赖检查用于导入，保持旧动作入口统一走 v2 operations。
def _dependency_check_for_import(self, path: str | Path, game: str):
    mods, repo = _paths_for_game(self, game)
    try:
        return analyze_card_mod_dependencies(path, mods, repo, game=game), ""
    except Exception as exc:
        return None, str(exc)


# 这个函数块负责构建游戏导入计划数据或控件，供后续渲染和操作复用。 这里的选择来源必须来自 v2 浏览器路径数据。
def _build_game_import_plan(self, paths: list[str]) -> tuple[list[tuple[Path, Path, str, str]], list[str], list[str], list[str]]:
    progress = QProgressDialog("\u6b63\u5728\u68c0\u67e5\u5bfc\u5165\u9879\u76ee...", "\u53d6\u6d88", 0, len(paths), self)
    progress.setWindowTitle("\u5bfc\u5165\u5230\u6e38\u620f")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()

    plan: list[tuple[Path, Path, str, str]] = []
    skipped_unsupported: list[str] = []
    skipped_target: list[str] = []
    skipped_error: list[str] = []
    seen: set[str] = set()

    for index, raw in enumerate(paths, 1):
        if progress.wasCanceled():
            break
        path = Path(raw)
        progress.setValue(index - 1)
        progress.setLabelText(f"\u6b63\u5728\u68c0\u67e5\uff1a{index}/{len(paths)}\n{path.name}")
        QApplication.processEvents()
        key = _path_match_key(path)
        if not key or key in seen:
            continue
        seen.add(key)
        if not path.is_file():
            skipped_error.append(f"{path.name or raw}\uff1a\u6587\u4ef6\u4e0d\u5b58\u5728")
            continue
        target_dir, file_type, game, reason = _target_dir_for_game_import(self, path)
        if target_dir is None:
            if file_type not in {"character", "coordinate", "scene"}:
                skipped_unsupported.append(f"{path.name}\uff1a{reason}")
            else:
                skipped_target.append(f"{path.name}\uff1a{reason}")
            continue
        plan.append((path, target_dir, file_type, game))

    progress.setValue(len(paths))
    progress.close()
    return plan, skipped_target, skipped_unsupported, skipped_error


# 这个函数块负责处理shownoimportable卡片消息，保持旧动作入口统一走 v2 operations。
def _show_no_importable_cards_message(
    self,
    *,
    skipped_missing: list[str] | None = None,
    skipped_target: list[str] | None = None,
    skipped_unsupported: list[str] | None = None,
    skipped_error: list[str] | None = None,
) -> None:
    skipped_missing = list(skipped_missing or [])
    skipped_target = list(skipped_target or [])
    skipped_unsupported = list(skipped_unsupported or [])
    skipped_error = list(skipped_error or [])
    message = ["\u6ca1\u6709\u53ef\u5bfc\u5165\u7684\u5361\u7247\u3002", ""]
    if skipped_missing:
        message.append(f"Mod \u7f3a\u5931\u8df3\u8fc7\uff1a{len(skipped_missing)}")
        message.extend(f"- {line}" for line in skipped_missing[:8])
    if skipped_target:
        message.append(f"\u76ee\u6807\u76ee\u5f55\u4e0d\u53ef\u7528\uff1a{len(skipped_target)}")
        message.extend(f"- {line}" for line in skipped_target[:8])
    if skipped_unsupported:
        message.append(f"\u4e0d\u652f\u6301\u7c7b\u578b\uff1a{len(skipped_unsupported)}")
    if skipped_error:
        message.append(f"\u5f02\u5e38\uff1a{len(skipped_error)}")
        message.extend(f"- {line}" for line in skipped_error[:8])
    QMessageBox.information(self, "\u5bfc\u5165\u5230\u6e38\u620f", "\n".join(message))


# 这个函数块负责处理确认and复制游戏导入计划，保持旧动作入口统一走 v2 operations。
def _confirm_and_copy_game_import_plan(
    self,
    plan: list[tuple[Path, Path, str, str]],
    *,
    skipped_missing: list[str] | None = None,
    skipped_target: list[str] | None = None,
    skipped_unsupported: list[str] | None = None,
    skipped_error: list[str] | None = None,
) -> bool:
    skipped_missing = list(skipped_missing or [])
    skipped_target = list(skipped_target or [])
    skipped_unsupported = list(skipped_unsupported or [])
    skipped_error = list(skipped_error or [])
    if not plan:
        _show_no_importable_cards_message(
            self,
            skipped_missing=skipped_missing,
            skipped_target=skipped_target,
            skipped_unsupported=skipped_unsupported,
            skipped_error=skipped_error,
        )
        return False

    preview = [
        f"\u5c06\u5bfc\u5165\u5230\u6e38\u620f\uff1a{len(plan)} \u4e2a",
        f"Mod \u7f3a\u5931\u5c06\u8df3\u8fc7\uff1a{len(skipped_missing)} \u4e2a",
        f"\u76ee\u6807\u76ee\u5f55\u4e0d\u53ef\u7528\u5c06\u8df3\u8fc7\uff1a{len(skipped_target)} \u4e2a",
        f"\u4e0d\u652f\u6301\u7c7b\u578b\u5c06\u8df3\u8fc7\uff1a{len(skipped_unsupported)} \u4e2a",
        f"\u5f02\u5e38\u5c06\u8df3\u8fc7\uff1a{len(skipped_error)} \u4e2a",
        "",
        "\u5bfc\u5165\u7b56\u7565\uff1a\u53ea\u590d\u5236\uff0c\u4e0d\u79fb\u52a8\u6e90\u6587\u4ef6\uff1b\u540c\u540d\u6587\u4ef6\u5df2\u5b58\u5728\u65f6\u8df3\u8fc7\uff0c\u4e0d\u8986\u76d6\u3002",
        "",
        "\u5bfc\u5165\u9884\u89c8\uff1a",
    ]
    for path, target_dir, _file_type, game in plan[:10]:
        preview.append(f"{path.name}  ->  {game.upper()}\uff1a{target_dir}")
    if len(plan) > 10:
        preview.append(f"... \u5176\u4f59 {len(plan) - 10} \u4e2a\u5df2\u7701\u7565")
    if skipped_missing:
        preview.extend(["", "Mod \u7f3a\u5931\u8df3\u8fc7\u793a\u4f8b\uff1a"])
        preview.extend(f"- {line}" for line in skipped_missing[:8])
    preview.extend(["", "\u662f\u5426\u7ee7\u7eed\u5bfc\u5165\uff1f"])

    ret = QMessageBox.question(
        self,
        "\u786e\u8ba4\u5bfc\u5165\u5230\u6e38\u620f",
        "\n".join(preview),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if ret != QMessageBox.StandardButton.Yes:
        return False

    copied = skipped_existing = 0
    copy_errors: list[str] = []
    for path, target_dir, _file_type, _game in plan:
        status, _dst, error = _copy_one_skip_existing(path, target_dir)
        if status == "copied":
            copied += 1
        elif status == "skipped":
            skipped_existing += 1
        else:
            copy_errors.append(error or path.name)

    if hasattr(self, "log"):
        lines = [
            f"[\u5361\u7247\u6d4f\u89c8\u5668] \u5bfc\u5165\u5230\u6e38\u620f\u5b8c\u6210\uff1a\u590d\u5236 {copied} \u4e2a\uff0c\u540c\u540d\u8df3\u8fc7 {skipped_existing} \u4e2a\uff0c\u590d\u5236\u5931\u8d25 {len(copy_errors)} \u4e2a\u3002",
            f"  Mod \u7f3a\u5931\u8df3\u8fc7\uff1a{len(skipped_missing)}\uff1b\u76ee\u6807\u76ee\u5f55\u4e0d\u53ef\u7528\uff1a{len(skipped_target)}\uff1b\u4e0d\u652f\u6301\u7c7b\u578b\uff1a{len(skipped_unsupported)}\uff1b\u68c0\u67e5\u5f02\u5e38\uff1a{len(skipped_error)}\u3002",
        ]
        if skipped_missing:
            lines.append("  Mod \u7f3a\u5931\u8df3\u8fc7\u793a\u4f8b\uff1a")
            lines.extend(f"  - {line}" for line in skipped_missing[:10])
        if copy_errors:
            lines.append("  \u590d\u5236\u5931\u8d25\u793a\u4f8b\uff1a")
            lines.extend(f"  - {line}" for line in copy_errors[:10])
        self.log("\n".join(lines))

    message = (
        f"\u590d\u5236\u6210\u529f\uff1a{copied} \u4e2a\n"
        f"\u540c\u540d\u5df2\u5b58\u5728\u8df3\u8fc7\uff1a{skipped_existing} \u4e2a\n"
        f"Mod \u7f3a\u5931\u8df3\u8fc7\uff1a{len(skipped_missing)} \u4e2a\n"
        f"\u76ee\u6807\u76ee\u5f55\u4e0d\u53ef\u7528\u8df3\u8fc7\uff1a{len(skipped_target)} \u4e2a\n"
        f"\u4e0d\u652f\u6301\u7c7b\u578b\u8df3\u8fc7\uff1a{len(skipped_unsupported)} \u4e2a\n"
        f"\u5f02\u5e38\u8df3\u8fc7\uff1a{len(skipped_error)} \u4e2a"
    )
    if copy_errors:
        message += f"\n\n\u590d\u5236\u5931\u8d25 {len(copy_errors)} \u4e2a\uff1a\n" + "\n".join(copy_errors[:8])
    QMessageBox.information(self, "\u5bfc\u5165\u5b8c\u6210", message)
    return copied > 0


# 这个函数块负责处理游戏导入Mod检查jobs，保持旧动作入口统一走 v2 operations。
def _game_import_mod_check_jobs(self, plan: list[tuple[Path, Path, str, str]]) -> list[dict[str, str]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    fallback_game = str(getattr(self, "koi_manage_current_game", "") or "kk").strip().lower() or "kk"
    if fallback_game not in {"kk", "kks"}:
        fallback_game = "kk"
    repo_sources: list[dict[str, str]] = []
    for source_key, source_label in (
        ("mod_repository", "Mod 仓库"),
        ("mod_repository_2", "Mod 仓库 2"),
    ):
        root = str(cfg.get(source_key, "") or "").strip()
        if root:
            repo_sources.append(
                {
                    "source_key": source_key,
                    "source_label": source_label,
                    "root": root,
                    "game": "repository",
                }
            )
    repo = str(repo_sources[0].get("root", "") or "") if repo_sources else ""
    kk_mods = str(cfg.get("kk_mods", "") or "")
    kks_mods = str(cfg.get("kks_mods", "") or "")
    jobs: list[dict[str, str]] = []
    for path, _target_dir, file_type, game in plan:
        game = str(game or "").strip().lower()
        file_type = str(file_type or "").strip().lower()
        if file_type not in {"character", "coordinate", "scene"}:
            file_type = ""
        jobs.append({
            "path": str(path),
            "game": game if game in {"kk", "kks"} else "",
            "file_type": file_type,
            "fallback_game": fallback_game,
            "kk_mods": kk_mods,
            "kks_mods": kks_mods,
            "mods": kk_mods if (game or fallback_game) == "kk" else kks_mods,
            "repo": repo,
            "repo_sources": list(repo_sources),
        })
    return jobs


# 这个函数块负责处理筛选游戏导入计划afterMod检查，保持旧动作入口统一走 v2 operations。
def _filter_game_import_plan_after_mod_check(
    self,
    plan: list[tuple[Path, Path, str, str]],
    payload,
    skipped_missing: list[str],
    skipped_error: list[str],
) -> list[tuple[Path, Path, str, str]]:
    data = dict(payload or {}) if isinstance(payload, dict) else {}
    reports = dict(data.get("reports") or {})
    for line in list(data.get("errors") or []):
        skipped_error.append(f"\u4f9d\u8d56\u68c0\u67e5\u5931\u8d25\uff1a{line}")
    out: list[tuple[Path, Path, str, str]] = []
    for item in plan:
        path = item[0]
        report = reports.get(_path_match_key(path))
        if report is None:
            skipped_error.append(f"{path.name}\uff1a\u4f9d\u8d56\u68c0\u67e5\u672a\u8fd4\u56de\u7ed3\u679c")
            continue
        _sync_item_dependency_report(self, report, path)
        update_row_dependency_counts_by_path(self, path, report)
        missing = list(getattr(report, "missing", []) or [])
        if missing:
            skipped_missing.append(f"{path.name}\uff1a\u7f3a\u5931 {len(missing)} \u4e2a Mod")
            continue
        out.append(item)
    return out


# 这个类块封装游戏导入Mod检查桥接，把旧管理页动作需要的状态和回调集中起来。
class _GameImportModCheckBridge(QObject):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        page,
        progress: QProgressDialog,
        thread: QThread,
        plan: list[tuple[Path, Path, str, str]],
        skipped_target: list[str],
        skipped_unsupported: list[str],
        skipped_error: list[str],
    ):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread
        self.plan = list(plan)
        self.skipped_target = list(skipped_target)
        self.skipped_unsupported = list(skipped_unsupported)
        self.skipped_error = list(skipped_error)
        self.pending_result = None
        self.pending_error = ""

    # 这个函数块负责处理进度事件或后台回调，把外部信号落到当前对象状态。 这里的选择来源必须来自 v2 浏览器路径数据。
    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, message: str):
        self.progress.setRange(0, max(1, int(total or 1)))
        self.progress.setValue(max(0, int(current or 0)))
        self.progress.setLabelText(str(message or "\u6b63\u5728\u68c0\u67e5 Mod \u7f3a\u5931..."))

    # 这个函数块负责处理完成事件或后台回调，把外部信号落到当前对象状态。 这里的选择来源必须来自 v2 浏览器路径数据。
    @Slot(object)
    def on_finished(self, payload):
        try:
            self.pending_result = payload
            self.progress.close()
        finally:
            self.thread.quit()

    # 这个函数块负责处理失败事件或后台回调，把外部信号落到当前对象状态。 这里的选择来源必须来自 v2 浏览器路径数据。
    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.pending_error = str(error or "\u5bfc\u5165\u524d Mod \u7f3a\u5931\u68c0\u67e5\u5931\u8d25\u3002")
            self.progress.close()
        finally:
            self.thread.quit()

    # 这个函数块负责处理线程完成事件或后台回调，把外部信号落到当前对象状态。 这里的选择来源必须来自 v2 浏览器路径数据。
    @Slot()
    def on_thread_finished(self):
        page = self.page
        thread = self.thread
        if getattr(page, "koi_manage_import_mod_check_thread", None) is thread:
            page.koi_manage_import_mod_check_thread = None
            page.koi_manage_import_mod_check_worker = None
            page.koi_manage_import_mod_check_bridge = None
            page.koi_manage_import_mod_check_progress = None
        try:
            thread.deleteLater()
        except RuntimeError:
            pass
        if self.pending_error:
            QMessageBox.warning(page, "\u68c0\u67e5\u5931\u8d25", self.pending_error)
            self.deleteLater()
            return
        if self.pending_result is not None:
            data = dict(self.pending_result or {}) if isinstance(self.pending_result, dict) else {}
            if bool(data.get("cancelled")):
                QMessageBox.information(page, "\u5df2\u53d6\u6d88", "\u5df2\u53d6\u6d88\u5bfc\u5165\u524d Mod \u7f3a\u5931\u68c0\u67e5\uff0c\u672a\u6267\u884c\u5bfc\u5165\u3002")
                self.deleteLater()
                return
            skipped_missing: list[str] = []
            skipped_error = list(self.skipped_error)
            filtered = _filter_game_import_plan_after_mod_check(page, self.plan, self.pending_result, skipped_missing, skipped_error)
            _confirm_and_copy_game_import_plan(
                page,
                filtered,
                skipped_missing=skipped_missing,
                skipped_target=self.skipped_target,
                skipped_unsupported=self.skipped_unsupported,
                skipped_error=skipped_error,
            )
        self.deleteLater()


# 这个函数块负责启动游戏导入Mod检查流程，准备线程、信号或临时状态。 这里的选择来源必须来自 v2 浏览器路径数据。
def _start_game_import_mod_check(
    self,
    plan: list[tuple[Path, Path, str, str]],
    skipped_target: list[str],
    skipped_unsupported: list[str],
    skipped_error: list[str],
) -> None:
    try:
        from ui.mod_repository import (
            create_mod_check_queue_worker,
            global_zipmod_index_available,
            zipmod_repository_busy,
        )
    except Exception as exc:
        QMessageBox.warning(self, "\u68c0\u67e5\u5931\u8d25", f"Mod \u68c0\u67e5\u961f\u5217\u4e0d\u53ef\u7528\uff1a{exc}")
        return
    if not global_zipmod_index_available(self):
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728 Mod \u4ed3\u5e93\u5efa\u7acb\u5168\u5c40\u7d22\u5f15\uff0c\u518d\u6267\u884c\u5bfc\u5165\u524d Mod \u7f3a\u5931\u68c0\u67e5\u3002")
        return
    if zipmod_repository_busy(self):
        QMessageBox.information(self, "\u63d0\u793a", "\u5f53\u524d Mod \u4ed3\u5e93\u8fd8\u6709\u4efb\u52a1\u6b63\u5728\u6267\u884c\uff0c\u8bf7\u7a0d\u540e\u518d\u68c0\u67e5\u3002")
        return
    if getattr(self, "koi_manage_import_mod_check_thread", None) is not None:
        QMessageBox.information(self, "\u63d0\u793a", "\u5df2\u6709\u5bfc\u5165\u524d Mod \u7f3a\u5931\u68c0\u67e5\u6b63\u5728\u8fd0\u884c\u3002")
        return

    jobs = _game_import_mod_check_jobs(self, plan)
    progress = QProgressDialog("\u6b63\u5728\u68c0\u67e5 Mod \u7f3a\u5931...", "\u53d6\u6d88", 0, len(jobs), self)
    progress.setWindowTitle("\u5bfc\u5165\u524d Mod \u7f3a\u5931\u68c0\u67e5")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()

    thread = QThread(self)
    worker = create_mod_check_queue_worker(self, jobs)
    worker.moveToThread(thread)
    bridge = _GameImportModCheckBridge(self, progress, thread, plan, skipped_target, skipped_unsupported, skipped_error)
    progress.canceled.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(bridge.on_thread_finished, Qt.ConnectionType.QueuedConnection)
    self.koi_manage_import_mod_check_thread = thread
    self.koi_manage_import_mod_check_worker = worker
    self.koi_manage_import_mod_check_bridge = bridge
    self.koi_manage_import_mod_check_progress = progress
    thread.start()


# 这个函数块负责创建导入Mod检查对话框对象，集中处理默认值和兼容参数。 这里的选择来源必须来自 v2 浏览器路径数据。
def _make_import_mod_check_dialog(self, plan_count: int) -> ThemedMessageBox:
    text = (
        "\u662f\u5426\u5728\u5bfc\u5165\u524d\u8fdb\u884c Mod \u7f3a\u5931\u68c0\u67e5\uff1f\n\n"
        f"\u5c06\u5bfc\u5165 {int(plan_count)} \u4e2a\u9879\u76ee\u3002\n"
        "\u9009\u62e9\u201c\u662f\u201d\u4f1a\u4f7f\u7528 Mod \u4ed3\u5e93\u7684\u5361\u7247 Mod \u68c0\u67e5\u961f\u5217\u903b\u8f91\uff0c\u7f3a Mod \u7684\u5361\u7247\u4f1a\u8df3\u8fc7\u3002\n"
        "\u9009\u62e9\u201c\u5426\u201d\u5c06\u4e0d\u68c0\u67e5 Mod\uff0c\u76f4\u63a5\u590d\u5236\u5361\u7247\u3002"
    )
    return ThemedMessageBox(
        self,
        icon=QMessageBox.Icon.Question,
        title="\u5bfc\u5165\u5230\u6e38\u620f",
        text=text,
        buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
        default_button=QMessageBox.StandardButton.No,
        highlight_default_button=False,
    )


# 这个函数块负责处理ask导入Mod检查，保持旧动作入口统一走 v2 operations。
def _ask_import_mod_check(self, plan_count: int):
    box = _make_import_mod_check_dialog(self, plan_count)
    box.exec()
    return box.clicked_standard_button()


# 这个函数块负责处理导入卡片路径到游戏，保持旧动作入口统一走 v2 operations。
def import_card_paths_to_game(self, paths: list[str] | tuple[str, ...]) -> bool:
    folder = _manage_folder_text(self)
    if folder and _is_configured_game_folder(self, folder):
        update_manage_organize_button_state(self)
        QMessageBox.information(self, "\u63d0\u793a", "\u5f53\u524d\u9009\u62e9\u7684\u662f\u5df2\u914d\u7f6e\u7684\u6e38\u620f\u76ee\u5f55\u6216\u5176\u5b50\u76ee\u5f55\uff0c\u4e0d\u9700\u8981\u518d\u5bfc\u5165\u5230\u6e38\u620f\u3002")
        return False

    paths = [str(path or "").strip() for path in list(paths or []) if str(path or "").strip()]
    if not paths:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5361\u7247\u6d4f\u89c8\u5668\u4e2d\u9009\u62e9\u8981\u5bfc\u5165\u6e38\u620f\u7684\u5361\u7247\u3002")
        return False
    plan, skipped_target, skipped_unsupported, skipped_error = _build_game_import_plan(self, paths)
    if not plan:
        _show_no_importable_cards_message(
            self,
            skipped_target=skipped_target,
            skipped_unsupported=skipped_unsupported,
            skipped_error=skipped_error,
        )
        return False
    check_choice = _ask_import_mod_check(self, len(plan))
    if check_choice == QMessageBox.StandardButton.Cancel:
        return False
    if check_choice == QMessageBox.StandardButton.Yes:
        _start_game_import_mod_check(self, plan, skipped_target, skipped_unsupported, skipped_error)
        return False
    return _confirm_and_copy_game_import_plan(
        self,
        plan,
        skipped_target=skipped_target,
        skipped_unsupported=skipped_unsupported,
        skipped_error=skipped_error,
    )


# 这个函数块负责处理导入已选卡片到游戏，保持旧动作入口统一走 v2 operations。
def import_selected_cards_to_game(self):
    return import_card_paths_to_game(self, _manage_action_target_paths(self))


# 这个函数块负责处理send卡片路径到分享center，保持旧动作入口统一走 v2 operations。
def send_card_paths_to_share_center(self, paths: list[str] | tuple[str, ...]) -> bool:
    paths = [str(path or "").strip() for path in list(paths or []) if str(path or "").strip()]
    if not paths:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5361\u7247\u6d4f\u89c8\u5668\u4e2d\u9009\u62e9\u8981\u52a0\u5165\u5206\u4eab\u5907\u4efd\u5bfc\u5165\u7684\u5361\u7247\u3002")
        return False
    try:
        from ui.pages.koi_share_page import add_cards_to_share_queue
    except Exception as exc:
        QMessageBox.warning(self, "\u53d1\u9001\u5931\u8d25", f"\u5206\u4eab\u5907\u4efd\u5bfc\u5165\u5165\u53e3\u4e0d\u53ef\u7528\uff1a{exc}")
        return False

    card_metadata: dict[str, dict[str, object]] = {}
    for path in paths:
        item = _find_batch_item_by_path(self, path)
        if item is None:
            continue
        metadata = {
            "game": str(getattr(item, "game", "") or "").strip().lower(),
            "file_type": str(getattr(item, "file_type", "") or "").strip().lower(),
        }
        card_metadata[str(Path(path))] = metadata
        card_metadata[str(Path(path)).lower()] = metadata
        card_metadata[Path(path).name] = metadata

    accepted, rejected = add_cards_to_share_queue(self, paths, source_label="\u5361\u7247\u6d4f\u89c8\u5668", card_metadata=card_metadata)
    if accepted:
        if hasattr(self, "switch_page"):
            self.switch_page(4)
        if hasattr(self, "log"):
            self.log(f"[\u5361\u7247\u6d4f\u89c8\u5668] \u5df2\u53d1\u9001 {len(accepted)} \u5f20\u5361\u7247\u5230\u5206\u4eab\u5907\u4efd\u5bfc\u5165\u3002")
        if rejected:
            QMessageBox.information(self, "\u5df2\u53d1\u9001", f"\u5df2\u52a0\u5165\u5206\u4eab\u5907\u4efd\u5bfc\u5165\uff1a{len(accepted)} \u5f20\u3002\n\n\u672a\u52a0\u5165\uff1a{len(rejected)} \u9879\uff0c\u8be6\u60c5\u5df2\u663e\u793a\u5728\u5206\u4eab\u5907\u4efd\u5bfc\u5165\u62a5\u544a\u533a\u3002")
        else:
            QMessageBox.information(self, "\u5df2\u53d1\u9001", f"\u5df2\u52a0\u5165\u5206\u4eab\u5907\u4efd\u5bfc\u5165\uff1a{len(accepted)} \u5f20\u3002")
        return False

    message = "\u6240\u9009\u9879\u76ee\u6ca1\u6709\u53ef\u52a0\u5165\u5206\u4eab\u961f\u5217\u7684 PNG \u89d2\u8272\u5361\u3001\u670d\u88c5\u5361\u6216\u573a\u666f\u5361\u3002"
    if rejected:
        message += "\n\n" + "\n".join(rejected[:12])
    QMessageBox.information(self, "\u672a\u53d1\u9001", message)
    return False


# 这个函数块负责处理send已选卡片到分享center，保持旧动作入口统一走 v2 operations。
def send_selected_cards_to_share_center(self):
    return send_card_paths_to_share_center(self, _manage_action_target_paths(self))
