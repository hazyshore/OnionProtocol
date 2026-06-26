# 卡片浏览器整理操作：迁移旧管理页“整理当前文件夹”完整业务流程。
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from core.koi_tools import analyze_card_mod_dependencies
from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width
from ui.resource_browser_v2.shared import (
    _is_configured_game_folder,
    _manage_folder_text,
    _paths_for_game,
    _selected_game,
    update_manage_organize_button_state,
)
from ui.resource_browser_v2.file_ops import (
    _path_match_key,
    _copy_or_move_one_unique,
    _copy_one_unique,
    _sanitize_card_filename_part,
)
from ui.resource_browser_v2.operations.organize_helpers import (
    infer_coordinate_role_links,
    _load_manage_g_pack_baseline,
    _organize_fill_mods_enabled,
    _organize_lookup_mod_info,
    _organize_move_sources_enabled,
    _organize_report_item_counts,
    _write_text_report,
)


def organize_current_manage_folder(self):
    folder_text = _manage_folder_text(self)
    if not folder_text or not Path(folder_text).is_dir():
        QMessageBox.information(self, "提示", "请先选择并扫描一个文件夹。")
        return
    if _is_configured_game_folder(self, folder_text):
        update_manage_organize_button_state(self)
        QMessageBox.information(self, "提示", "整理当前文件夹只对非游戏文件夹可用。当前选择的是已配置的游戏目录或其子目录。")
        return
    report = getattr(self, "koi_manage_last_report", None)
    if report is None or not getattr(report, "items", None):
        QMessageBox.information(self, "提示", "请先扫描当前文件夹，表格有内容后再整理。")
        return

    source_folder = Path(folder_text)
    counts = _organize_report_item_counts(report)
    output_dir = source_folder / f"_OnionProtocol_自动整理_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    fill_mods = _organize_fill_mods_enabled(self)
    move_sources = _organize_move_sources_enabled(self)
    move_action = "移动" if move_sources else "复制"
    coordinate_links = infer_coordinate_role_links(report)
    baseline = None
    baseline_path = ""
    if fill_mods:
        baseline, baseline_path, _baseline_error = _load_manage_g_pack_baseline(self)
    confirm = [
        "将整理当前扫描文件夹，并在当前文件夹内新建整理输出目录：",
        str(output_dir),
        "",
        f"角色卡：{counts['character']} 张",
        f"服装卡：{counts['coordinate']} 张",
        f"高置信关联到角色的服装卡：{len(coordinate_links)} 张",
        f"场景卡：{counts['scene']} 张",
        f"普通/未知/错误文件：{counts['other']} 项（整理时跳过）",
        f"KK 项目：{counts['kk']} 项，KKS 项目：{counts['kks']} 项",
        "",
        "整理规则：",
        "- 角色卡：KK/KKS -> 角色卡 -> 角色名，不再区分男女。",
        "- 服装卡：高置信关联时放入对应角色文件夹的 coordinate/，否则放入 KK/KKS -> 服装卡。",
        "- 场景卡：KK/KKS -> 场景卡。",
        "- 当前文件夹内能匹配到的依赖 zipmod 会复制到角色名文件夹。",
        "- 未知或错误文件会跳过。",
        f"- 整理时补齐 Mod：{'已启用' if fill_mods else '未启用'}",
        f"- G大整合排除：{'已启用' if fill_mods and baseline else ('未找到 JSON，无法排除' if fill_mods else '未启用')}",
        "",
        f"文件处理：角色卡/服装卡/场景卡将会{move_action}；zipmod 仍复制不移动。",
        "不覆盖同名文件。是否继续？",
    ]
    ret = QMessageBox.question(
        self,
        "确认整理当前文件夹",
        "\n".join(confirm),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if ret != QMessageBox.StandardButton.Yes:
        return

    progress = QProgressDialog("正在准备整理...", "取消", 0, max(len(report.items), 1) + 2, self)
    progress.setWindowTitle("整理当前文件夹")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()

    try:
        from core.koi_loader.zipmod_cache import scan_zipmods_result_cached
    except Exception as exc:
        progress.close()
        QMessageBox.warning(self, "整理失败", f"zipmod 扫描模块不可用：{exc}")
        return

    summary: list[str] = [
        "OnionProtocol 自动整理总报告",
        "=" * 42,
        f"来源文件夹：{source_folder}",
        f"输出目录：{output_dir}",
        f"整理时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"整理时补齐 Mod：{'是' if fill_mods else '否'}",
        f"整理时移动源文件：{'是' if move_sources else '否'}",
        f"G大整合排除：{('是 - ' + (baseline_path or '-')) if fill_mods and baseline else ('否（未找到或读取失败）' if fill_mods else '未启用')}",
        "",
    ]
    copied_cards = copied_mods = copied_clothes = copied_scenes = 0
    linked_clothes = 0
    copied_fill_mods = 0
    excluded_g_pack = 0
    skipped_other = 0
    skipped_unassigned_zipmods = 0
    skipped_unassigned_zipmods_size = 0
    copy_errors: list[str] = []
    missing_roles: list[str] = []
    used_zipmod_paths: set[str] = set()

    progress.setLabelText("正在扫描当前文件夹中的 zipmod...")
    QApplication.processEvents()
    try:
        source_zipmods = scan_zipmods_result_cached(source_folder)
    except Exception:
        source_zipmods = None
    source_zipmod_index = getattr(source_zipmods, "index", {}) if source_zipmods else {}
    progress.setValue(1)

    total_items = len(report.items)
    for index, item in enumerate(list(report.items), 1):
        if progress.wasCanceled():
            summary.append("用户取消了整理。")
            break
        path = Path(str(getattr(item, "path", "") or ""))
        progress.setValue(index + 1)
        progress.setLabelText(f"正在整理：{index}/{total_items}\n{path.name}")
        QApplication.processEvents()
        if not path.is_file():
            copy_errors.append(f"{path.name}：文件不存在")
            continue
        file_type = str(getattr(item, "file_type", "") or "")
        game = str(getattr(item, "game", "") or "").strip().lower()
        if game not in {"kk", "kks"}:
            game = _selected_game(self, path=str(path))
        game_label = game.upper() if game in {"kk", "kks"} else ""

        if file_type == "character" and game in {"kk", "kks"}:
            role_name = _sanitize_card_filename_part(str(getattr(item, "name", "") or getattr(item, "nickname", "") or path.stem), fallback=path.stem) or path.stem
            role_dir = output_dir / game_label / "角色卡" / role_name
            ok, dst_path, err = _copy_or_move_one_unique(path, role_dir, move=move_sources)
            analysis_path = Path(dst_path) if ok and dst_path else path
            if ok:
                copied_cards += 1
            else:
                copy_errors.append(err)
            role_missing: list[str] = []
            role_mod_errors: list[str] = []
            role_excluded_g_pack: list[str] = []
            try:
                mods, repo = _paths_for_game(self, game) if fill_mods else ("", "")
                dep = analyze_card_mod_dependencies(analysis_path, mods, repo, game=game)
                for req in dep.required:
                    guid = str(getattr(req, "guid", "") or "").strip().lower()
                    if not guid:
                        continue
                    info, mod_source, baseline_hit = _organize_lookup_mod_info(guid, source_zipmod_index, dep, fill_mods, baseline)
                    if mod_source == "g_pack":
                        excluded_g_pack += 1
                        matched = str(getattr(baseline_hit, "primary_guid", "") or getattr(baseline_hit, "matched_guid", "") or guid)
                        role_excluded_g_pack.append(matched)
                        continue
                    mod_path = str(getattr(info, "path", "") or "") if info else ""
                    if mod_path and Path(mod_path).is_file():
                        ok_mod, _dst_mod, err_mod = _copy_one_unique(mod_path, role_dir)
                        if ok_mod:
                            copied_mods += 1
                            if mod_source != "current_folder":
                                copied_fill_mods += 1
                            used_zipmod_paths.add(_path_match_key(mod_path))
                        elif err_mod:
                            role_mod_errors.append(err_mod)
                    else:
                        role_missing.append(guid)
                if role_missing or role_mod_errors or role_excluded_g_pack:
                    missing_roles.append(f"{game_label}/{role_name}：未找到 {len(role_missing)}，G大整合排除 {len(role_excluded_g_pack)}，复制失败 {len(role_mod_errors)}")
                    lines = [
                        "Mod 缺失报告",
                        "=" * 42,
                        f"角色卡：{path.name}",
                        f"游戏：{game_label}",
                        f"角色：{role_name}",
                        f"识别 GUID：{len(dep.required)}",
                        f"未找到 GUID：{len(role_missing)}",
                        f"G大整合已排除：{len(role_excluded_g_pack)}",
                        f"复制失败：{len(role_mod_errors)}",
                        "",
                        "说明：未勾选整理时补齐 Mod 时只使用当前文件夹；勾选后会从游戏 Mods / Mod 仓库补齐，并默认排除 G大整合中已有的 Mod。",
                        "",
                    ]
                    if role_excluded_g_pack:
                        lines.append("G大整合已排除 GUID：")
                        lines.extend(f"- {guid}" for guid in role_excluded_g_pack)
                        lines.append("")
                    if role_missing:
                        lines.append("未找到 GUID：")
                        lines.extend(f"- {guid}" for guid in role_missing)
                        lines.append("")
                    if role_mod_errors:
                        lines.append("复制失败：")
                        lines.extend(f"- {line}" for line in role_mod_errors)
                    _write_text_report(role_dir / "mod缺失报告.txt", lines)
            except Exception as exc:
                missing_roles.append(f"{game_label}/{role_name}：依赖分析失败 {exc}")
                _write_text_report(role_dir / "mod缺失报告.txt", [
                    "Mod 缺失报告",
                    "=" * 42,
                    f"角色卡：{path.name}",
                    f"依赖分析失败：{exc}",
                ])
        elif file_type == "coordinate" and game in {"kk", "kks"}:
            linked = coordinate_links.get(str(getattr(item, "path", "") or ""))
            if linked:
                char_item, score, reason = linked
                role_name = _sanitize_card_filename_part(
                    str(getattr(char_item, "name", "") or getattr(char_item, "nickname", "") or Path(str(getattr(char_item, "path", "") or "")).stem),
                    fallback=Path(str(getattr(char_item, "path", "") or "")).stem,
                ) or Path(str(getattr(char_item, "path", "") or "")).stem
                target_dir = output_dir / game_label / "角色卡" / role_name / "coordinate"
            else:
                score = 0
                reason = ""
                target_dir = output_dir / game_label / "服装卡"
            ok, _dst, err = _copy_or_move_one_unique(path, target_dir, move=move_sources)
            if ok:
                copied_clothes += 1
                if linked:
                    linked_clothes += 1
                    summary.append(f"关联服装卡：{path.name} -> {game_label}/{role_name}/coordinate（{score}，{reason}）")
            else:
                copy_errors.append(err)
        elif file_type == "scene" and game in {"kk", "kks"}:
            ok, _dst, err = _copy_or_move_one_unique(path, output_dir / game_label / "场景卡", move=move_sources)
            if ok:
                copied_scenes += 1
            else:
                copy_errors.append(err)
        else:
            skipped_other += 1
            summary.append(f"跳过未分类文件：{path.name}")

    progress.setValue(total_items + 2)
    progress.setLabelText("正在统计未引用 zipmod...")
    QApplication.processEvents()
    seen_zipmods: set[str] = set()
    for info in (source_zipmod_index or {}).values():
        raw_path = str(getattr(info, "path", "") or "")
        key = _path_match_key(raw_path)
        if not key or key in seen_zipmods:
            continue
        seen_zipmods.add(key)
        if key in used_zipmod_paths:
            continue
        skipped_unassigned_zipmods += 1
        try:
            skipped_unassigned_zipmods_size += Path(raw_path).stat().st_size
        except Exception:
            pass
    progress.close()

    skipped_unassigned_gb = skipped_unassigned_zipmods_size / (1024 ** 3) if skipped_unassigned_zipmods_size else 0
    summary.extend([
        f"角色卡{move_action}：{copied_cards}",
        f"角色依赖 Mod 复制：{copied_mods}",
        f"其中从游戏 Mods / Mod 仓库补齐：{copied_fill_mods}",
        f"G大整合已排除：{excluded_g_pack}",
        f"服装卡{move_action}：{copied_clothes}",
        f"其中关联到角色 coordinate/：{linked_clothes}",
        f"场景卡{move_action}：{copied_scenes}",
        f"普通/未知/错误文件跳过：{skipped_other}",
        f"未被角色引用的散装 zipmod 跳过：{skipped_unassigned_zipmods} 个（约 {skipped_unassigned_gb:.2f} GB）",
        "未勾选整理时补齐 Mod 时不会从游戏 Mods 或 Mod 仓库补充 zipmod；勾选后会默认排除 G大整合中已有的 Mod。",
        f"存在缺失/异常的角色：{len(missing_roles)}",
        f"复制异常：{len(copy_errors)}",
        "",
    ])
    if missing_roles:
        summary.append("存在缺失/异常的角色：")
        summary.extend(f"- {line}" for line in missing_roles[:200])
        summary.append("")
    if copy_errors:
        summary.append("复制异常：")
        summary.extend(f"- {line}" for line in copy_errors[:200])
    _write_text_report(output_dir / "自动整理总报告.txt", summary)

    if hasattr(self, "log"):
        self.log("\n".join(summary[:80]))
    QMessageBox.information(
        self,
        "整理完成",
        f"整理完成。\n\n输出目录：\n{output_dir}\n\n"
        f"角色卡 {copied_cards}，角色所需 Mod {copied_mods}，服装卡 {copied_clothes}（关联 {linked_clothes}），场景卡 {copied_scenes}。\n"
        f"存在缺失/异常的角色：{len(missing_roles)} 个。\n复制异常：{len(copy_errors)} 个。\n\n"
        "总报告已写入：自动整理总报告.txt\n\n点击确定后将打开整理完成的文件夹。",
    )
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir)))
