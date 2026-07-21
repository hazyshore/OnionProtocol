# 卡片浏览器整理操作：迁移旧管理页“整理当前文件夹”完整业务流程。
from __future__ import annotations


from app.i18n import tr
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
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.organize_current_manage_folder.text_3ada30cb2d"))
        return
    if _is_configured_game_folder(self, folder_text):
        update_manage_organize_button_state(self)
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.organize_current_manage_folder.text_42572805ef"))
        return
    report = getattr(self, "koi_manage_last_report", None)
    if report is None or not getattr(report, "items", None):
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.organize_current_manage_folder.text_225abcd447"))
        return

    source_folder = Path(folder_text)
    counts = _organize_report_item_counts(report)
    output_dir = source_folder / tr("card_browser.organize_current_manage_folder.text_898de90960", value1=datetime.now().strftime('%Y%m%d_%H%M%S'))
    fill_mods = _organize_fill_mods_enabled(self)
    move_sources = _organize_move_sources_enabled(self)
    move_action = tr("card_browser.folder_ops.finish_file_operation.text_591f3aa55f") if move_sources else tr("card_browser.folder_ops.show_folder_tree_context_menu.text_4edd1d0087")
    coordinate_links = infer_coordinate_role_links(report)
    baseline = None
    baseline_path = ""
    if fill_mods:
        baseline, baseline_path, _baseline_error = _load_manage_g_pack_baseline(self)
    confirm = [
        tr("card_browser.organize_current_manage_folder.text_ca28a40e90"),
        str(output_dir),
        "",
        tr("card_browser.organize_current_manage_folder.text_87da7ce77c", value1=counts['character']),
        tr("card_browser.organize_current_manage_folder.text_39f336413a", value1=counts['coordinate']),
        tr("card_browser.organize_current_manage_folder.text_aa67546632", value1=len(coordinate_links)),
        tr("card_browser.organize_current_manage_folder.text_debdb9c4e7", value1=counts['scene']),
        tr("card_browser.organize_current_manage_folder.text_34841a5f9b", value1=counts['other']),
        tr("card_browser.organize_current_manage_folder.text_5b2df00a0f", value1=counts['kk'], value2=counts['kks']),
        "",
        tr("card_browser.organize_current_manage_folder.text_a5e324faa7"),
        tr("card_browser.organize_current_manage_folder.text_8aa5aaf971"),
        tr("card_browser.organize_current_manage_folder.text_a82d54412e"),
        tr("card_browser.organize_current_manage_folder.text_662cb2062d"),
        tr("card_browser.organize_current_manage_folder.text_064f05b42f"),
        tr("card_browser.organize_current_manage_folder.text_078a2fb534"),
        tr("card_browser.organize_current_manage_folder.text_92baffa7ca", value1=tr("card_browser.organize_current_manage_folder.text_25d2843150") if fill_mods else tr("card_browser.organize_current_manage_folder.text_8bb38ef00c")),
        tr("card_browser.organize_current_manage_folder.text_5568e6739b", value1=tr("card_browser.organize_current_manage_folder.text_25d2843150") if fill_mods and baseline else tr("card_browser.organize_current_manage_folder.text_273ebd036f") if fill_mods else tr("card_browser.organize_current_manage_folder.text_8bb38ef00c")),
        "",
        tr("card_browser.organize_current_manage_folder.text_70ac645e85", value1=move_action),
        tr("card_browser.organize_current_manage_folder.text_2555e0590b"),
    ]
    ret = QMessageBox.question(
        self,
        tr("card_browser.organize_current_manage_folder.text_f035f437c0"),
        "\n".join(confirm),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if ret != QMessageBox.StandardButton.Yes:
        return

    progress = QProgressDialog(tr("card_browser.organize_current_manage_folder.text_9ab64edd26"), tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7"), 0, max(len(report.items), 1) + 2, self)
    progress.setWindowTitle(tr("card_browser.organize_current_manage_folder.text_bc04406f84"))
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
        QMessageBox.warning(self, tr("card_browser.organize_current_manage_folder.text_e4aae2e043"), tr("card_browser.organize_current_manage_folder.text_c302a40607", value1=exc))
        return

    summary: list[str] = [
        tr("card_browser.organize_current_manage_folder.text_84ae8a3112"),
        "=" * 42,
        tr("card_browser.organize_current_manage_folder.text_d30504cc9c", value1=source_folder),
        tr("card_browser.organize_current_manage_folder.text_4f432b2f12", value1=output_dir),
        tr("card_browser.organize_current_manage_folder.text_15596419fb", value1=datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
        tr("card_browser.organize_current_manage_folder.text_434ac30bd7", value1=tr("card_browser.log_card_path_detail.text_30160a21b9") if fill_mods else tr("card_browser.log_card_path_detail.text_8bf5c10ad9")),
        tr("card_browser.organize_current_manage_folder.text_983d258704", value1=tr("card_browser.log_card_path_detail.text_30160a21b9") if move_sources else tr("card_browser.log_card_path_detail.text_8bf5c10ad9")),
        tr("card_browser.organize_current_manage_folder.text_1cb8afdeaf", value1=tr("card_browser.organize_current_manage_folder.text_3337fd23bc") + (baseline_path or '-') if fill_mods and baseline else tr("card_browser.organize_current_manage_folder.text_1f04a2c8f7") if fill_mods else tr("card_browser.organize_current_manage_folder.text_8bb38ef00c")),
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

    progress.setLabelText(tr("card_browser.organize_current_manage_folder.text_ab765505b3"))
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
            summary.append(tr("card_browser.organize_current_manage_folder.text_f603c2b82d"))
            break
        path = Path(str(getattr(item, "path", "") or ""))
        progress.setValue(index + 1)
        progress.setLabelText(tr("card_browser.organize_current_manage_folder.text_74ea303b18", value1=index, value2=total_items, value3=path.name))
        QApplication.processEvents()
        if not path.is_file():
            copy_errors.append(tr("card_browser.organize_current_manage_folder.text_4312137d73", value1=path.name))
            continue
        file_type = str(getattr(item, "file_type", "") or "")
        game = str(getattr(item, "game", "") or "").strip().lower()
        if game not in {"kk", "kks"}:
            game = _selected_game(self, path=str(path))
        game_label = game.upper() if game in {"kk", "kks"} else ""

        if file_type == "character" and game in {"kk", "kks"}:
            role_name = _sanitize_card_filename_part(str(getattr(item, "name", "") or getattr(item, "nickname", "") or path.stem), fallback=path.stem) or path.stem
            role_dir = output_dir / game_label / tr("card_browser.organize_current_manage_folder.text_5faece5e08") / role_name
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
                    missing_roles.append(tr("card_browser.organize_current_manage_folder.text_9f927ae9cd", value1=game_label, value2=role_name, value3=len(role_missing), value4=len(role_excluded_g_pack), value5=len(role_mod_errors)))
                    lines = [
                        tr("card_browser.organize_current_manage_folder.text_e87c202fae"),
                        "=" * 42,
                        tr("card_browser.organize_current_manage_folder.text_4a814c192b", value1=path.name),
                        tr("card_browser.organize_current_manage_folder.text_7500f8aa9d", value1=game_label),
                        tr("card_browser.organize_current_manage_folder.text_dd12b9dd5e", value1=role_name),
                        tr("card_browser.organize_current_manage_folder.text_d2c106578d", value1=len(dep.required)),
                        tr("card_browser.organize_current_manage_folder.text_923454881d", value1=len(role_missing)),
                        tr("card_browser.organize_current_manage_folder.text_df1a9d3699", value1=len(role_excluded_g_pack)),
                        tr("card_browser.organize_current_manage_folder.text_a233996c84", value1=len(role_mod_errors)),
                        "",
                        tr("card_browser.organize_current_manage_folder.text_552fe72eef"),
                        "",
                    ]
                    if role_excluded_g_pack:
                        lines.append(tr("card_browser.organize_current_manage_folder.text_d75befbef6"))
                        lines.extend(f"- {guid}" for guid in role_excluded_g_pack)
                        lines.append("")
                    if role_missing:
                        lines.append(tr("card_browser.organize_current_manage_folder.text_61a1708112"))
                        lines.extend(f"- {guid}" for guid in role_missing)
                        lines.append("")
                    if role_mod_errors:
                        lines.append(tr("card_browser.organize_current_manage_folder.text_db4f6b3a4c"))
                        lines.extend(f"- {line}" for line in role_mod_errors)
                    _write_text_report(role_dir / tr("card_browser.organize_current_manage_folder.text_78ec81704a"), lines)
            except Exception as exc:
                missing_roles.append(tr("card_browser.organize_current_manage_folder.text_26450e72d3", value1=game_label, value2=role_name, value3=exc))
                _write_text_report(role_dir / tr("card_browser.organize_current_manage_folder.text_78ec81704a"), [
                    tr("card_browser.organize_current_manage_folder.text_e87c202fae"),
                    "=" * 42,
                    tr("card_browser.organize_current_manage_folder.text_4a814c192b", value1=path.name),
                    tr("card_browser.organize_current_manage_folder.text_83956d28d4", value1=exc),
                ])
        elif file_type == "coordinate" and game in {"kk", "kks"}:
            linked = coordinate_links.get(str(getattr(item, "path", "") or ""))
            if linked:
                char_item, score, reason = linked
                role_name = _sanitize_card_filename_part(
                    str(getattr(char_item, "name", "") or getattr(char_item, "nickname", "") or Path(str(getattr(char_item, "path", "") or "")).stem),
                    fallback=Path(str(getattr(char_item, "path", "") or "")).stem,
                ) or Path(str(getattr(char_item, "path", "") or "")).stem
                target_dir = output_dir / game_label / tr("card_browser.organize_current_manage_folder.text_5faece5e08") / role_name / "coordinate"
            else:
                score = 0
                reason = ""
                target_dir = output_dir / game_label / tr("card_browser.organize_current_manage_folder.text_65bef0dc74")
            ok, _dst, err = _copy_or_move_one_unique(path, target_dir, move=move_sources)
            if ok:
                copied_clothes += 1
                if linked:
                    linked_clothes += 1
                    summary.append(tr("card_browser.organize_current_manage_folder.text_79e581ca3b", value1=path.name, value2=game_label, value3=role_name, value4=score, value5=reason))
            else:
                copy_errors.append(err)
        elif file_type == "scene" and game in {"kk", "kks"}:
            ok, _dst, err = _copy_or_move_one_unique(path, output_dir / game_label / tr("card_browser.organize_current_manage_folder.text_f02fb4430f"), move=move_sources)
            if ok:
                copied_scenes += 1
            else:
                copy_errors.append(err)
        else:
            skipped_other += 1
            summary.append(tr("card_browser.organize_current_manage_folder.text_6ca847b921", value1=path.name))

    progress.setValue(total_items + 2)
    progress.setLabelText(tr("card_browser.organize_current_manage_folder.text_1272f71eab"))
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
        tr("card_browser.organize_current_manage_folder.text_17e9f5aab4", value1=move_action, value2=copied_cards),
        tr("card_browser.organize_current_manage_folder.text_6e8b768518", value1=copied_mods),
        tr("card_browser.organize_current_manage_folder.text_5fa32d5c4a", value1=copied_fill_mods),
        tr("card_browser.organize_current_manage_folder.text_df1a9d3699", value1=excluded_g_pack),
        tr("card_browser.organize_current_manage_folder.text_e2533797ab", value1=move_action, value2=copied_clothes),
        tr("card_browser.organize_current_manage_folder.text_e2616e3cd2", value1=linked_clothes),
        tr("card_browser.organize_current_manage_folder.text_190c309a38", value1=move_action, value2=copied_scenes),
        tr("card_browser.organize_current_manage_folder.text_956ced02e0", value1=skipped_other),
        tr("card_browser.organize_current_manage_folder.text_83a1cdd2e7", value1=skipped_unassigned_zipmods, value2=skipped_unassigned_gb),
        tr("card_browser.organize_current_manage_folder.text_60b758a1cc"),
        tr("card_browser.organize_current_manage_folder.text_1d0d1c2095", value1=len(missing_roles)),
        tr("card_browser.organize_current_manage_folder.text_9ed51682c0", value1=len(copy_errors)),
        "",
    ])
    if missing_roles:
        summary.append(tr("card_browser.organize_current_manage_folder.text_044e21ecb3"))
        summary.extend(f"- {line}" for line in missing_roles[:200])
        summary.append("")
    if copy_errors:
        summary.append(tr("card_browser.organize_current_manage_folder.text_8cc9996410"))
        summary.extend(f"- {line}" for line in copy_errors[:200])
    _write_text_report(output_dir / tr("card_browser.organize_current_manage_folder.text_19be26c041"), summary)

    if hasattr(self, "log"):
        self.log("\n".join(summary[:80]))
    QMessageBox.information(
        self,
        tr("card_browser.organize_current_manage_folder.text_de47f5b21a"),
        tr("card_browser.organize_current_manage_folder.text_1a88525d45", value1=output_dir, value2=copied_cards, value3=copied_mods, value4=copied_clothes, value5=linked_clothes, value6=copied_scenes, value7=len(missing_roles), value8=len(copy_errors)),
    )
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir)))
