from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QMimeData, QTimer, QUrl, Slot
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMenu, QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_detail_helpers import _safe_detail_filename
from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_models import ResourceBrowserEntry
from ui.resource_browser_operation_dialogs import BatchRenameOptionsDialog, BulkRenamePreviewDialog


class ResourceBrowserCardFileOpsMixin:

    @Slot(list, str, bool)
    def _move_dropped_cards_to_folder(self, paths: list[str], folder_key: str, move: bool = True) -> None:
        QTimer.singleShot(
            0,
            lambda moved_paths=list(paths or []), target_key=str(folder_key or ""), move_items=bool(move): self._perform_dropped_cards_to_folder(moved_paths, target_key, move_items),
        )

    def _perform_dropped_cards_to_folder(self, paths: list[str], folder_key: str, move: bool) -> None:
        target_folder = self._folder_path_from_key(str(folder_key or ""))
        entries = self._paths_to_entries(paths)
        if not entries:
            QMessageBox.information(self, "\u65e0\u6cd5\u5904\u7406", "\u53ea\u652f\u6301\u62d6\u52a8\u5361\u7247\u6d4f\u89c8\u5668\u91cc\u7684\u5361\u7247\u5230\u6587\u4ef6\u5939\u3002")
            return
        sources = [Path(entry.path) for entry in entries if Path(entry.path).is_file()]
        self._start_file_operation_to_folder(
            sources,
            target_folder,
            mode="move" if move else "copy",
            title="\u79fb\u52a8\u5361\u7247" if move else "\u590d\u5236\u5361\u7247",
        )

    def _card_drag_paths(self, entry: ResourceBrowserEntry) -> list[str]:
        key = _path_key(entry.path)
        if key in self.selected_entry_keys and len(self.selected_entry_keys) > 1:
            return [entry.path for entry in self._selected_action_entries()]
        return [entry.path]

    def _copy_card_paths_to_clipboard(self, paths: list[str], *, cut: bool) -> None:
        files = [Path(path) for path in paths if Path(path).is_file()]
        if not files:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path.resolve(strict=False))) for path in files])
        mime.setText("\n".join(str(path.resolve(strict=False)) for path in files))
        effect = 2 if cut else 1
        mime.setData(
            'application/x-qt-windows-mime;value="Preferred DropEffect"',
            QByteArray(int(effect).to_bytes(4, "little")),
        )
        QApplication.clipboard().setMimeData(mime)

    def _delete_card_entries(self, entries: list[ResourceBrowserEntry]) -> None:
        if not entries:
            return
        ret = QMessageBox.question(
            self,
            "\u5220\u9664\u5361\u7247",
            f"\u786e\u5b9a\u8981\u5220\u9664\u9009\u4e2d\u7684 {len(entries)} \u5f20\u5361\u7247\u5417\uff1f\n\n\u4f1a\u4f18\u5148\u79fb\u5165\u56de\u6536\u7ad9\uff0c\u5e76\u4ece\u6d4f\u89c8\u5668\u7d22\u5f15\u4e2d\u79fb\u9664\u3002",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        paths = [entry.path for entry in entries if Path(entry.path).exists()]
        select_folder = Path(paths[0]).parent if paths else None
        self._start_delete_operation(paths, title="\u5220\u9664\u5361\u7247", select_folder=select_folder)

    def _rename_single_card_entry(self, entry: ResourceBrowserEntry) -> None:
        source = Path(entry.path)
        if not source.is_file():
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u6587\u4ef6\u4e0d\u5b58\u5728\uff1a\n{source}")
            return
        name, ok = QInputDialog.getText(self, "\u91cd\u547d\u540d\u5361\u7247", "\u65b0\u6587\u4ef6\u540d\uff1a", text=source.name)
        if not ok:
            return
        filename, error = _safe_detail_filename(name, source.suffix)
        if error:
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", error)
            return
        target = source.with_name(filename)
        if _path_key(source) != _path_key(target) and target.exists():
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5df2\u5b58\u5728\uff1a\n{target}")
            return
        self._start_rename_operation(
            source,
            target,
            title="\u91cd\u547d\u540d\u5361\u7247",
            is_dir=False,
            select_folder=target.parent,
        )

    def _bulk_rename_card_entries(self, entries: list[ResourceBrowserEntry]) -> None:
        entries = [entry for entry in entries if Path(entry.path).is_file()]
        if len(entries) < 2:
            return
        options_dialog = BatchRenameOptionsDialog(self)
        if options_dialog.exec() != QDialog.DialogCode.Accepted:
            return
        options = options_dialog.options()
        targets: list[tuple[Path, Path]] = []
        reserved: set[str] = set()
        for index, entry in enumerate(entries, 1):
            source = Path(entry.path)
            try:
                raw_name = self._bulk_rename_name_for_source(source, index, options)
            except Exception as exc:
                QMessageBox.warning(self, "\u6279\u91cf\u91cd\u547d\u540d\u5931\u8d25", f"\u6a21\u677f\u683c\u5f0f\u65e0\u6548\uff1a\n{exc}")
                return
            filename, error = _safe_detail_filename(raw_name, source.suffix)
            if error:
                QMessageBox.warning(self, "\u6279\u91cf\u91cd\u547d\u540d\u5931\u8d25", f"{source.name}\uff1a{error}")
                return
            target = source.with_name(filename)
            key = _path_key(target)
            if key in reserved:
                QMessageBox.warning(self, "\u6279\u91cf\u91cd\u547d\u540d\u5931\u8d25", f"\u6a21\u677f\u751f\u6210\u4e86\u91cd\u590d\u6587\u4ef6\u540d\uff1a\n{target.name}")
                return
            reserved.add(key)
            if _path_key(source) != key and target.exists():
                QMessageBox.warning(self, "\u6279\u91cf\u91cd\u547d\u540d\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5df2\u5b58\u5728\uff1a\n{target}")
                return
            if _path_key(source) != key or source.name != target.name:
                targets.append((source, target))
        if not targets:
            QMessageBox.information(self, "\u6279\u91cf\u91cd\u547d\u540d", "\u6ca1\u6709\u9700\u8981\u91cd\u547d\u540d\u7684\u5361\u7247\u3002")
            return
        preview = BulkRenamePreviewDialog(targets, self)
        if preview.exec() != QDialog.DialogCode.Accepted:
            return
        self._start_rename_operation(
            title="\u6279\u91cf\u91cd\u547d\u540d\u5361\u7247",
            select_folder=targets[0][1].parent,
            operations=[
                {"source": source, "target": target, "is_dir": False}
                for source, target in targets
            ],
        )

    def _bulk_rename_name_for_source(self, source: Path, index: int, options: dict) -> str:
        mode = str(options.get("mode") or "template")
        stem = source.stem
        if mode == "template":
            template = str(options.get("template") or "").strip()
            if not template:
                raise ValueError("文件名模板不能为空。")
            start = int(options.get("start") or 1)
            step = int(options.get("step") or 1)
            pad = int(options.get("pad") or 0)
            number = start + (index - 1) * step
            number_text = str(number).zfill(pad) if pad > 0 else str(number)
            return template.format(n=number, number=number_text, stem=stem, name=source.name)
        if mode == "replace":
            find_text = str(options.get("find") or "")
            if not find_text:
                raise ValueError("查找内容不能为空。")
            return stem.replace(find_text, str(options.get("replace") or ""))
        if mode == "affix":
            return f"{options.get('prefix') or ''}{stem}{options.get('suffix') or ''}"
        if mode == "case":
            case_mode = str(options.get("case") or "lower")
            if case_mode == "upper":
                return stem.upper()
            if case_mode == "title":
                return stem.title()
            return stem.lower()
        return stem

    @Slot(object, object)
    def _show_card_context_menu(self, entry: ResourceBrowserEntry, global_pos) -> None:
        key = _path_key(entry.path)
        if key not in self.selected_entry_keys:
            self.selection_anchor_key = key
            self._set_selected_keys({key}, current_entry=entry)
            self._show_current_selection_detail()
        entries = self._selected_action_entries()
        paths = [entry.path for entry in entries]
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        open_action = menu.addAction("\u6253\u5f00\u6240\u5728\u6587\u4ef6\u5939")
        rename_action = menu.addAction("\u91cd\u547d\u540d")
        rename_action.setEnabled(len(entries) == 1)
        bulk_rename_action = menu.addAction("\u6279\u91cf\u91cd\u547d\u540d")
        bulk_rename_action.setEnabled(len(entries) > 1)
        paste_action = menu.addAction("\u7c98\u8d34\u5230\u6240\u5728\u6587\u4ef6\u5939")
        clipboard_reader = getattr(self, "_clipboard_paths_for_paste", None)
        clipboard_paths = clipboard_reader()[0] if callable(clipboard_reader) else []
        paste_action.setEnabled(bool(clipboard_paths))
        history_action = menu.addAction("\u6700\u8fd1\u64cd\u4f5c")
        queue_action = menu.addAction("\u64cd\u4f5c\u961f\u5217")
        menu.addSeparator()
        copy_action = menu.addAction("\u590d\u5236")
        cut_action = menu.addAction("\u526a\u5207")
        delete_action = menu.addAction("\u5220\u9664")
        action = menu.exec(global_pos)
        if action is None:
            return
        if action == open_action:
            self._open_selected_folder()
        elif action == rename_action and entries:
            self._rename_single_card_entry(entries[-1])
        elif action == bulk_rename_action:
            self._bulk_rename_card_entries(entries)
        elif action == paste_action:
            paste = getattr(self, "_paste_clipboard_to_folder", None)
            if callable(paste):
                paste(Path(entry.path).parent)
        elif action == history_action:
            self._show_operation_history_dialog()
        elif action == queue_action:
            self._show_operation_monitor_dialog()
        elif action == copy_action:
            self._copy_card_paths_to_clipboard(paths, cut=False)
        elif action == cut_action:
            self._copy_card_paths_to_clipboard(paths, cut=True)
        elif action == delete_action:
            self._delete_card_entries(entries)

    def _scan_folder_from_sidebar(self, folder: str) -> None:
        QTimer.singleShot(0, lambda value=str(folder or ""): self._perform_scan_folder_from_sidebar(value))

    def _perform_scan_folder_from_sidebar(self, folder: str) -> None:
        folder = str(folder or "").strip()
        if not folder:
            return
        if not Path(folder).is_dir():
            QMessageBox.warning(self, "\u6dfb\u52a0\u6587\u4ef6\u5939\u5931\u8d25", "\u9009\u62e9\u7684\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\u3002")
            return
        if self._folder_add_thread is not None and self._folder_add_thread.isRunning():
            QMessageBox.information(self, "\u6b63\u5728\u6dfb\u52a0", "\u5f53\u524d\u5df2\u6709\u6587\u4ef6\u5939\u6b63\u5728\u626b\u63cf\uff0c\u8bf7\u7a0d\u540e\u518d\u6dfb\u52a0\u3002")
            return
        if self._try_activate_cached_folder_index(folder):
            sync = getattr(getattr(self, "owner_window", None), "_sync_card_browser_title_toolbar", None)
            if callable(sync):
                sync()
            return
        self._start_add_folder_scan(folder)

    def _try_activate_cached_folder_index(self, folder: str) -> bool:
        if self._index_cache_conn is None:
            return False
        owner = getattr(self, "owner_window", None)
        recursive_check = getattr(owner, "koi_manage_recursive_check", None)
        recursive = bool(recursive_check.isChecked()) if recursive_check is not None else True
        try:
            if not rb_cache.resource_index_manifest_is_fresh(folder, recursive=recursive):
                return False
            total = rb_cache.count_resource_index(self._index_cache_conn, root=folder)
        except Exception:
            return False
        if total <= 0:
            return False

        self._add_index_root(folder)
        self.report = None
        self._index_mode = True
        self._index_total_count = int(total)
        self._index_loaded_count = 0
        self._index_pruned_stale_paths = False
        self._load_index_sidebars()
        self._populate_categories()
        roots = self._index_query_roots()
        if len(roots) > 1:
            target_key = self._root_key(Path(folder).resolve(strict=False))
        else:
            target_key = ""
        if not self._set_current_filter(("folder", target_key)):
            self._set_current_filter(("category", "all"))
        self._apply_filters()
        self._update_folder_watcher()
        if hasattr(self, "log"):
            self.log(f"[\u8d44\u6e90\u6d4f\u89c8\u5668] \u5df2\u4f7f\u7528\u672a\u53d8\u66f4\u7684\u7f13\u5b58\u7d22\u5f15\uff1a{folder}")
        return True


