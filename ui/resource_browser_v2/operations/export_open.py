# 卡片浏览器打开导出操作：处理打开文件夹、独立浏览器和导出入口。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QProgressDialog

from core.koi_tools import (
    detect_card,
    enrich_batch_report_details,
    save_batch_report_csv,
    save_batch_report_json,
    save_batch_report_text,
)
from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width
from ui.resource_browser_v2.shared import (
    find_item_by_path as _find_manage_item_by_path,
    selected_card_path as _selected_manage_card_path,
    selected_card_paths as _selected_manage_card_paths,
    selected_item as _selected_manage_item,
)
from ui.resource_browser_v2.embed import _refresh_manage_embedded_resource_browser
from ui.resource_browser_v2.shared import _manage_folder_text
from ui.resource_browser_v2.indexing.scan import _resource_browser_folder_key
from ui.resource_browser_v2.shared import _type_label_for_item
from ui.pages.koi_editor_page import load_edit_card
from ui.resource_browser import open_resource_browser_window


# 这个函数块负责处理enrich管理页batch报告用于导出，保持旧动作入口统一走 v2 operations。
def enrich_manage_batch_report_for_export(self, report) -> bool:
    if report is None:
        return False
    items = list(getattr(report, "items", []) or [])
    if not items:
        return True

    progress = QProgressDialog(tr("card_browser.enrich_manage_batch_report_for_export.text_58f6a35007"), tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7"), 0, len(items), self)
    progress.setWindowTitle(tr("card_browser.enrich_manage_batch_report_for_export.text_ab750553f2"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()

    # 这个函数块负责处理callback，保持旧动作入口统一走 v2 operations。
    def callback(current: int, total: int, path: str) -> bool:
        total = max(int(total), 1)
        current = min(max(int(current), 0), total)
        progress.setMaximum(total)
        progress.setValue(current)
        name = Path(path).name if path else ""
        progress.setLabelText(tr("card_browser.callback.text_d941fea564", value1=current, value2=total, value3=name))
        QApplication.processEvents()
        return not progress.wasCanceled()

    try:
        enrich_batch_report_details(report, progress_callback=callback)
    finally:
        cancelled = progress.wasCanceled()
        progress.close()
    if cancelled:
        if hasattr(self, "log"):
            self.log(tr("card_browser.enrich_manage_batch_report_for_export.text_c90e66c84c"))
        return False
    if hasattr(self, "log"):
        self.log(tr("card_browser.enrich_manage_batch_report_for_export.text_1f5ab15449"))
    return True


# 这个函数块负责处理导出管理页batch报告，保持旧动作入口统一走 v2 operations。
def export_manage_batch_report(self, kind: str):
    report = getattr(self, "koi_manage_last_report", None)
    if report is None:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.export_manage_batch_report.text_7624ccfe47"))
        return
    suffix = {"txt": ".koi_batch_report.txt", "json": ".koi_batch_report.json", "csv": ".koi_batch_report.csv"}.get(kind, ".txt")
    filter_text = {"txt": tr("card_browser.export_manage_batch_report.text_a472d26fa8"), "json": tr("card_browser.export_manage_batch_report.text_89b2c14465"), "csv": tr("card_browser.export_manage_batch_report.text_c2297f005b")}.get(kind, tr("card_browser.export_manage_batch_report.text_10236f887c"))
    default = str(Path(report.root) / (Path(report.root).name + suffix))
    target, _ = QFileDialog.getSaveFileName(self, tr("card_browser.export_manage_batch_report.text_ce6e9b49bf"), default, tr("card_browser.export_manage_batch_report.text_2688fc8a4e", value1=filter_text))
    if not target:
        return
    if not enrich_manage_batch_report_for_export(self, report):
        return
    try:
        if kind == "json":
            save_batch_report_json(target, report)
        elif kind == "csv":
            save_batch_report_csv(target, report)
        else:
            save_batch_report_text(target, report)
        if hasattr(self, "log"):
            self.log(tr("card_browser.export_manage_batch_report.text_836523cadf", value1=target))
        QMessageBox.information(self, tr("card_browser.export_manage_batch_report.text_33246f6a5e"), tr("card_browser.export_manage_batch_report.text_4a12770bfa", value1=target))
    except Exception as exc:
        QMessageBox.warning(self, tr("card_browser.folder_ops.export_history_errors.text_6753381261"), str(exc))


# 这个函数块负责处理打开已选卡片文件夹，保持旧动作入口统一走 v2 operations。
def open_selected_card_folder(self):
    path = _selected_manage_card_path(self)
    if not path:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.open_selected_card_folder.text_53eba77705"))
        return
    target = Path(path)
    if target.exists():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))


# 这个函数块负责处理打开卡片路径in编辑器，保持旧动作入口统一走 v2 operations。
def open_card_path_in_editor(self, path: str | Path):
    path = str(path or "").strip()
    if not path:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.open_card_path_in_editor.text_62c3232829"))
        return
    if not Path(path).is_file():
        QMessageBox.warning(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.open_card_path_in_editor.text_02b168e5ac"))
        return
    try:
        info = detect_card(path)
        if info.card_type not in {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character"}:
            QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.open_card_path_in_editor.text_f71fc82c87"))
            return
    except Exception:
        pass
    self.switch_page(3)
    if hasattr(self, "koi_editor_path_line"):
        self.koi_editor_path_line.setText(path)
        load_edit_card(self)


# 这个函数块负责处理打开已选卡片in编辑器，保持旧动作入口统一走 v2 operations。
def open_selected_card_in_editor(self):
    open_card_path_in_editor(self, _selected_manage_card_path(self))


# 这个函数块负责处理send卡片路径到编辑器队列，保持旧动作入口统一走 v2 operations。
def send_card_paths_to_editor_queue(self, paths: list[str] | tuple[str, ...]) -> bool:
    paths = [str(path or "").strip() for path in list(paths or []) if str(path or "").strip()]
    if not paths:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.send_card_paths_to_editor_queue.text_e6ef6fc857"))
        return False
    try:
        from ui.pages.koi_editor_page import add_cards_to_editor_queue
    except Exception as exc:
        QMessageBox.warning(self, tr("card_browser.send_card_paths_to_share_center.text_e767d34c78"), tr("card_browser.send_card_paths_to_editor_queue.text_76c894145d", value1=exc))
        return False
    card_metadata: dict[str, dict[str, object]] = {}
    for path in paths:
        item = _find_manage_item_by_path(self, path)
        if item is None:
            continue
        metadata = {
            "game": str(getattr(item, "game", "") or "").strip().lower(),
            "file_type": str(getattr(item, "file_type", "") or "").strip().lower(),
            "name": str(getattr(item, "name", "") or "").strip(),
        }
        path_text = str(Path(path))
        card_metadata[path_text] = metadata
        card_metadata[path_text.lower()] = metadata
        card_metadata[Path(path_text).name] = metadata

    accepted, rejected = add_cards_to_editor_queue(self, paths, source_label=tr("card_browser.send_card_paths_to_share_center.text_fb54b56c3a"), card_metadata=card_metadata)
    if accepted and hasattr(self, "switch_page"):
        self.switch_page(3)
    if accepted:
        message = tr("card_browser.send_card_paths_to_editor_queue.text_002a21ecec", value1=len(accepted))
        if rejected:
            message += tr("card_browser.send_card_paths_to_editor_queue.text_11b8c76b3f", value1=len(rejected))
            report = getattr(self, "koi_editor_report", None)
            if report is not None:
                try:
                    report.append(tr("card_browser.send_card_paths_to_editor_queue.text_212e5516b2") + "\n".join(rejected[:20]))
                except Exception:
                    pass
        QMessageBox.information(self, tr("card_browser.send_card_paths_to_share_center.text_afb62932a7"), message)
        return False
    message = tr("card_browser.send_card_paths_to_editor_queue.text_94bc830631")
    if rejected:
        message += "\n\n" + "\n".join(rejected[:12])
    QMessageBox.information(self, tr("card_browser.send_card_paths_to_share_center.text_1701af83bd"), message)
    return False


# 这个函数块负责处理send已选卡片到编辑器队列，保持旧动作入口统一走 v2 operations。
def send_selected_cards_to_editor_queue(self):
    return send_card_paths_to_editor_queue(self, _selected_manage_card_paths(self))


# 这个函数块负责处理打开管理页资源浏览器，保持旧动作入口统一走 v2 operations。
def open_manage_resource_browser(self):
    folder = _manage_folder_text(self)
    selected = _selected_manage_card_path(self)
    report = getattr(self, "koi_manage_last_report", None)
    if report is None or not getattr(report, "items", None):
        QMessageBox.information(self, tr("card_browser.open_manage_resource_browser.text_b452803afd"), tr("card_browser.open_manage_resource_browser.text_b3367a51f9"))
        return
    embedded = getattr(self, "koi_manage_embedded_resource_browser", None)
    if embedded is not None:
        try:
            if selected and hasattr(embedded, "_select_by_path"):
                embedded._select_by_path(selected)
            embedded.setFocus()
            return
        except RuntimeError:
            self.koi_manage_embedded_resource_browser = None
    if hasattr(self, "koi_manage_resource_browser_layout"):
        _refresh_manage_embedded_resource_browser(self, selected)
        return
    existing = getattr(self, "koi_manage_resource_browser_window", None)
    try:
        same_report = getattr(existing, "report", None) is report
        same_folder = _resource_browser_folder_key(getattr(existing, "folder", "")) == _resource_browser_folder_key(folder)
        if existing is not None and existing.isVisible() and same_report and same_folder:
            if hasattr(existing, "activate_with_selection"):
                existing.activate_with_selection(selected)
            else:
                existing.show()
                existing.raise_()
                existing.activateWindow()
            return
    except RuntimeError:
        self.koi_manage_resource_browser_window = None
    window = open_resource_browser_window(self, report=report, folder=folder, selected_path=selected)
    self.koi_manage_resource_browser_window = window


# 这个函数块负责处理log卡片路径详情，保持旧动作入口统一走 v2 operations。
def log_card_path_detail(self, path: str | Path):
    path = str(path or "").strip()
    if not path:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.log_card_path_detail.text_9ed9d932b4"))
        return
    item = _find_manage_item_by_path(self, path)
    try:
        info = detect_card(path)
        lines = [
            tr("card_browser.log_card_path_detail.text_dfb4ba15d1"),
            "=" * 42,
            tr("card_browser.log_card_path_detail.text_fdb2d62def", value1=Path(path).name),
            tr("card_browser.log_card_path_detail.text_417c47a3fd", value1=path),
            tr("card_browser.log_card_path_detail.text_e71cd1e41e", value1=info.file_size),
            f"PNG\uff1a{tr("card_browser.log_card_path_detail.text_30160a21b9") if info.is_png else tr("card_browser.log_card_path_detail.text_8bf5c10ad9")}",
            tr("card_browser.log_card_path_detail.text_fd244dc6fc", value1=getattr(info, 'png_size', 0)),
            tr("card_browser.log_card_path_detail.text_08c99dc9e5", value1=getattr(info, 'extra_size', 0)),
            tr("card_browser.log_card_path_detail.text_a0f4408787", value1=info.card_label),
            tr("card_browser.log_card_path_detail.text_2109644923", value1=info.marker or tr("card_browser.log_card_path_detail.text_72077749f7")),
            tr("card_browser.log_card_path_detail.text_36def3ea86", value1=getattr(info, 'version', '') or tr("card_browser.log_card_path_detail.text_b4b283ae59")),
            f"ProductNo\uff1a{getattr(info, 'product_no', '') or tr("card_browser.log_card_path_detail.text_b4b283ae59")}",
            f"KKEx\uff1a{tr("card_browser.log_card_path_detail.text_e8a1827511") if info.has_kkex else tr("card_browser.log_card_path_detail.text_db38c32320")}",
            tr("card_browser.log_card_path_detail.text_ad48b0b329", value1=info.character_name or tr("card_browser.log_card_path_detail.text_b4b283ae59")),
            tr("card_browser.log_card_path_detail.text_973121c630", value1=info.nickname or tr("card_browser.log_card_path_detail.text_b4b283ae59")),
            tr("card_browser.log_card_path_detail.text_ebd799a110", value1=getattr(info, 'personality', '') or getattr(info, 'personality_name', '') or tr("card_browser.log_card_path_detail.text_b4b283ae59")),
            f"SHA256\uff1a{info.sha256 or tr("card_browser.log_card_path_detail.text_0141035aff")}",
        ]
        if item:
            lines.extend([
                "",
                tr("card_browser.log_card_path_detail.text_4311fd0a6b"),
                tr("card_browser.log_card_path_detail.text_8da7d9716e", value1=_type_label_for_item(item)),
                tr("card_browser.log_card_path_detail.text_c76f4b9104", value1=item.name or '-'),
                tr("card_browser.log_card_path_detail.text_ebd799a110", value1=getattr(item, 'personality', '') or getattr(item, 'personality_name', '') or '-'),
                tr("card_browser.log_card_path_detail.text_81dd2bae20", value1=item.required_count, value2=item.missing_count, value3=item.available_count, value4=item.not_found_count),
                tr("card_browser.log_card_path_detail.text_2bf0d2b2db", value1=item.status),
            ])
            if item.warnings:
                lines.append(tr("card_browser.log_card_path_detail.text_3857afe0ca"))
                lines.extend(f"- {w}" for w in item.warnings[:10])
        if hasattr(self, "log"):
            self.log("\n".join(lines))
        QMessageBox.information(self, tr("card_browser.export_manage_batch_report.text_33246f6a5e"), tr("card_browser.log_card_path_detail.text_af60b508e1"))
    except Exception as exc:
        QMessageBox.warning(self, tr("card_browser.log_card_path_detail.text_d9f607a200"), str(exc))


# 这个函数块负责处理log已选卡片详情，保持旧动作入口统一走 v2 operations。
def log_selected_card_detail(self):
    path = _selected_manage_card_path(self)
    item = _selected_manage_item(self)
    if item is not None:
        path = str(getattr(item, "path", "") or path)
    log_card_path_detail(self, path)
