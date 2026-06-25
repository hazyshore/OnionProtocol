# 卡片浏览器打开导出操作：处理打开文件夹、独立浏览器和导出入口。
from __future__ import annotations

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
from ui.pages.koi_card_manage_browser_embed import _refresh_manage_embedded_resource_browser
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

    progress = QProgressDialog("\u6b63\u5728\u8865\u5168\u5bfc\u51fa\u4fe1\u606f...", "\u53d6\u6d88", 0, len(items), self)
    progress.setWindowTitle("\u5bfc\u51fa\u524d\u8865\u5168\u4fe1\u606f")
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
        progress.setLabelText(f"\u6b63\u5728\u8865\u5168\uff1a{current}/{total}\n{name}")
        QApplication.processEvents()
        return not progress.wasCanceled()

    try:
        enrich_batch_report_details(report, progress_callback=callback)
    finally:
        cancelled = progress.wasCanceled()
        progress.close()
    if cancelled:
        if hasattr(self, "log"):
            self.log("[\u5361\u7247\u6d4f\u89c8\u5668] \u5bfc\u51fa\u5df2\u53d6\u6d88\uff1a\u6df1\u5ea6\u4fe1\u606f\u8865\u5168\u672a\u5b8c\u6210\u3002")
        return False
    if hasattr(self, "log"):
        self.log("[\u5361\u7247\u6d4f\u89c8\u5668] \u5bfc\u51fa\u524d\u6df1\u5ea6\u4fe1\u606f\u8865\u5168\u5b8c\u6210\u3002")
    return True


# 这个函数块负责处理导出管理页batch报告，保持旧动作入口统一走 v2 operations。
def export_manage_batch_report(self, kind: str):
    report = getattr(self, "koi_manage_last_report", None)
    if report is None:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u626b\u63cf\u6587\u4ef6\u5939\u3002")
        return
    suffix = {"txt": ".koi_batch_report.txt", "json": ".koi_batch_report.json", "csv": ".koi_batch_report.csv"}.get(kind, ".txt")
    filter_text = {"txt": "\u6587\u672c\u6587\u4ef6 (*.txt)", "json": "JSON \u6587\u4ef6 (*.json)", "csv": "CSV \u6587\u4ef6 (*.csv)"}.get(kind, "\u6240\u6709\u6587\u4ef6 (*.*)")
    default = str(Path(report.root) / (Path(report.root).name + suffix))
    target, _ = QFileDialog.getSaveFileName(self, "\u5bfc\u51fa\u6279\u5904\u7406\u62a5\u544a", default, f"{filter_text};;\u6240\u6709\u6587\u4ef6 (*.*)")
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
            self.log(f"[\u5361\u7247\u6d4f\u89c8\u5668] \u5bfc\u51fa\u6279\u5904\u7406\u62a5\u544a\uff1a{target}")
        QMessageBox.information(self, "\u5b8c\u6210", f"\u5bfc\u51fa\u6210\u529f\uff1a\n{target}")
    except Exception as exc:
        QMessageBox.warning(self, "\u5bfc\u51fa\u5931\u8d25", str(exc))


# 这个函数块负责处理打开已选卡片文件夹，保持旧动作入口统一走 v2 operations。
def open_selected_card_folder(self):
    path = _selected_manage_card_path(self)
    if not path:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5217\u8868\u4e2d\u9009\u62e9\u4e00\u9879\u3002")
        return
    target = Path(path)
    if target.exists():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))


# 这个函数块负责处理打开卡片路径in编辑器，保持旧动作入口统一走 v2 operations。
def open_card_path_in_editor(self, path: str | Path):
    path = str(path or "").strip()
    if not path:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5217\u8868\u4e2d\u9009\u62e9\u4e00\u5f20\u89d2\u8272\u5361\u3002")
        return
    if not Path(path).is_file():
        QMessageBox.warning(self, "\u63d0\u793a", "\u9009\u4e2d\u7684\u6587\u4ef6\u4e0d\u5b58\u5728\u3002")
        return
    try:
        info = detect_card(path)
        if info.card_type not in {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character"}:
            QMessageBox.information(self, "\u63d0\u793a", "\u89d2\u8272\u5361\u7f16\u8f91\u76ee\u524d\u53ea\u652f\u6301\u89d2\u8272\u5361\u3002")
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
        QMessageBox.information(self, "提示", "请先选择要发送到角色卡编辑队列的角色卡。")
        return False
    try:
        from ui.pages.koi_editor_page import add_cards_to_editor_queue
    except Exception as exc:
        QMessageBox.warning(self, "发送失败", f"角色卡编辑队列不可用：{exc}")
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

    accepted, rejected = add_cards_to_editor_queue(self, paths, source_label="卡片浏览器", card_metadata=card_metadata)
    if accepted and hasattr(self, "switch_page"):
        self.switch_page(3)
    if accepted:
        message = f"已加入角色卡编辑队列：{len(accepted)} 张。"
        if rejected:
            message += f"\n\n未加入：{len(rejected)} 项，详情已写入角色卡编辑报告区。"
            report = getattr(self, "koi_editor_report", None)
            if report is not None:
                try:
                    report.append("\n未加入：\n" + "\n".join(rejected[:20]))
                except Exception:
                    pass
        QMessageBox.information(self, "已发送", message)
        return False
    message = "所选项目没有可加入角色卡编辑队列的角色卡。"
    if rejected:
        message += "\n\n" + "\n".join(rejected[:12])
    QMessageBox.information(self, "未发送", message)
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
        QMessageBox.information(self, "\u6253\u5f00\u8d44\u6e90\u6d4f\u89c8\u5668", "\u8bf7\u5148\u626b\u63cf\u4e00\u4e2a\u6587\u4ef6\u5939\uff0c\u8868\u683c\u6709\u5185\u5bb9\u540e\u518d\u6253\u5f00\u8d44\u6e90\u6d4f\u89c8\u5668\u3002")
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
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5217\u8868\u4e2d\u9009\u62e9\u4e00\u5f20\u5361\u3002")
        return
    item = _find_manage_item_by_path(self, path)
    try:
        info = detect_card(path)
        lines = [
            "\u89d2\u8272\u5361\u8be6\u7ec6\u4fe1\u606f",
            "=" * 42,
            f"\u6587\u4ef6\uff1a{Path(path).name}",
            f"\u8def\u5f84\uff1a{path}",
            f"\u5927\u5c0f\uff1a{info.file_size} \u5b57\u8282",
            f"PNG\uff1a{'\u662f' if info.is_png else '\u5426'}",
            f"PNG \u56fe\u50cf\u6bb5\uff1a{getattr(info, 'png_size', 0)} \u5b57\u8282",
            f"\u9644\u52a0\u6570\u636e\u6bb5\uff1a{getattr(info, 'extra_size', 0)} \u5b57\u8282",
            f"\u8bc6\u522b\uff1a{info.card_label}",
            f"\u6807\u8bb0\uff1a{info.marker or '\u65e0'}",
            f"\u7248\u672c\uff1a{getattr(info, 'version', '') or '\u672a\u8bfb\u53d6'}",
            f"ProductNo\uff1a{getattr(info, 'product_no', '') or '\u672a\u8bfb\u53d6'}",
            f"KKEx\uff1a{'\u68c0\u6d4b\u5230' if info.has_kkex else '\u672a\u68c0\u6d4b\u5230 / \u672a\u8bfb\u53d6'}",
            f"\u89d2\u8272\u540d\uff1a{info.character_name or '\u672a\u8bfb\u53d6'}",
            f"\u6635\u79f0\uff1a{info.nickname or '\u672a\u8bfb\u53d6'}",
            f"\u6027\u683c\uff1a{getattr(info, 'personality', '') or getattr(info, 'personality_name', '') or '\u672a\u8bfb\u53d6'}",
            f"SHA256\uff1a{info.sha256 or '\u672a\u8ba1\u7b97'}",
        ]
        if item:
            lines.extend([
                "",
                "\u6279\u5904\u7406\u6458\u8981\uff1a",
                f"\u7c7b\u578b\uff1a{_type_label_for_item(item)}",
                f"\u540d\u79f0\uff1a{item.name or '-'}",
                f"\u6027\u683c\uff1a{getattr(item, 'personality', '') or getattr(item, 'personality_name', '') or '-'}",
                f"\u4f9d\u8d56\uff1a{item.required_count} | \u7f3a\u5931\uff1a{item.missing_count} | \u53ef\u8865\uff1a{item.available_count} | \u672a\u627e\u5230\uff1a{item.not_found_count}",
                f"\u72b6\u6001\uff1a{item.status}",
            ])
            if item.warnings:
                lines.append("\u63d0\u793a\uff1a")
                lines.extend(f"- {w}" for w in item.warnings[:10])
        if hasattr(self, "log"):
            self.log("\n".join(lines))
        QMessageBox.information(self, "\u5b8c\u6210", "\u89d2\u8272\u5361\u8be6\u7ec6\u4fe1\u606f\u5df2\u5199\u5165\u8fd0\u884c\u65e5\u5fd7\u3002")
    except Exception as exc:
        QMessageBox.warning(self, "\u8bfb\u53d6\u5931\u8d25", str(exc))


# 这个函数块负责处理log已选卡片详情，保持旧动作入口统一走 v2 operations。
def log_selected_card_detail(self):
    path = _selected_manage_card_path(self)
    item = _selected_manage_item(self)
    if item is not None:
        path = str(getattr(item, "path", "") or path)
    log_card_path_detail(self, path)
