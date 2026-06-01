from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QByteArray, QMimeData, QTimer, QUrl, Slot
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_models import ResourceBrowserEntry


class ResourceBrowserCardFileOpsMixin:

    def _move_entries_to_folder(self, entries: list[ResourceBrowserEntry], target_folder: Path) -> int:
        if not target_folder.is_dir():
            QMessageBox.warning(self, "\u79fb\u52a8\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{target_folder}")
            return 0
        reserved: set[str] = set()
        moved = 0
        errors: list[str] = []
        for entry in entries:
            source = Path(entry.path)
            if not source.is_file():
                continue
            try:
                if source.parent.resolve(strict=False) == target_folder.resolve(strict=False):
                    continue
            except Exception:
                pass
            target = self._unique_file_target(target_folder, source, reserved)
            try:
                shutil.move(str(source), str(target))
                if self._resource_cache_conn is not None:
                    try:
                        rb_cache.rename_cached_resource_path(self._resource_cache_conn, source, target, folder=self.folder)
                    except Exception:
                        pass
                self._sync_moved_entry_to_index(entry, source, target)
                self._update_entry_after_path_change(entry, source, target)
                moved += 1
            except Exception as exc:
                errors.append(f"{source.name}: {exc}")
        if errors:
            QMessageBox.warning(self, "\u79fb\u52a8\u90e8\u5206\u5931\u8d25", "\n".join(errors[:8]))
        if moved:
            self._refresh_after_folder_tree_operation(select_folder=target_folder, repair_missing=False)
        return moved

    @Slot(list, str)
    def _move_dropped_cards_to_folder(self, paths: list[str], folder_key: str) -> None:
        QTimer.singleShot(
            0,
            lambda moved_paths=list(paths or []), target_key=str(folder_key or ""): self._perform_move_dropped_cards_to_folder(moved_paths, target_key),
        )

    def _perform_move_dropped_cards_to_folder(self, paths: list[str], folder_key: str) -> None:
        target_folder = self._folder_path_from_key(str(folder_key or ""))
        entries = self._paths_to_entries(paths)
        if not entries:
            QMessageBox.information(self, "\u65e0\u6cd5\u79fb\u52a8", "\u53ea\u652f\u6301\u62d6\u52a8\u5361\u7247\u6d4f\u89c8\u5668\u91cc\u7684\u5361\u7247\u5230\u6587\u4ef6\u5939\u3002")
            return
        self._move_entries_to_folder(entries, target_folder)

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
        deleted_paths: list[str] = []
        errors: list[str] = []
        for entry in entries:
            path = Path(entry.path)
            try:
                if path.exists():
                    if not self._move_folder_to_recycle_bin(path):
                        path.unlink()
                deleted_paths.append(str(path))
            except Exception as exc:
                errors.append(f"{path.name}: {exc}")
        if deleted_paths:
            keys = {_path_key(path) for path in deleted_paths}
            self.entries = [entry for entry in self.entries if _path_key(entry.path) not in keys]
            self.filtered_entries = [entry for entry in self.filtered_entries if _path_key(entry.path) not in keys]
            self.selected_entry_keys.difference_update(keys)
            self.selected_entry_order = [key for key in self.selected_entry_order if key not in keys]
            if self.selected_entry is not None and _path_key(self.selected_entry.path) in keys:
                self.selected_entry = None
            if self._index_cache_conn is not None:
                try:
                    rb_cache.delete_resource_index_paths(self._index_cache_conn, deleted_paths)
                    rb_cache.delete_resource_user_tags_for_paths(self._index_cache_conn, deleted_paths)
                except Exception:
                    pass
            self._refresh_after_folder_tree_operation()
        if errors:
            QMessageBox.warning(self, "\u5220\u9664\u90e8\u5206\u5931\u8d25", "\n".join(errors[:8]))

    def _rename_single_card_entry(self, entry: ResourceBrowserEntry) -> None:
        source = Path(entry.path)
        if not source.is_file():
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u6587\u4ef6\u4e0d\u5b58\u5728\uff1a\n{source}")
            return
        name, ok = QInputDialog.getText(self, "\u91cd\u547d\u540d\u5361\u7247", "\u65b0\u6587\u4ef6\u540d\uff1a", text=source.name)
        if not ok:
            return
        name = str(name or "").strip()
        if not name or name in {".", ".."} or any(ch in name for ch in '\\/:*?"<>|'):
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", "\u6587\u4ef6\u540d\u4e3a\u7a7a\u6216\u5305\u542b\u975e\u6cd5\u5b57\u7b26\u3002")
            return
        target = source.with_name(name)
        if not target.suffix:
            target = target.with_suffix(source.suffix)
        if _path_key(source) != _path_key(target) and target.exists():
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5df2\u5b58\u5728\uff1a\n{target}")
            return
        try:
            self._rename_file_on_disk(source, target)
            if self._resource_cache_conn is not None:
                try:
                    rb_cache.rename_cached_resource_path(self._resource_cache_conn, source, target, folder=self.folder)
                except Exception:
                    pass
            self._sync_moved_entry_to_index(entry, source, target)
            self._update_entry_after_path_change(entry, source, target)
            self._refresh_after_folder_tree_operation(select_folder=target.parent, repair_missing=False)
        except Exception as exc:
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u65e0\u6cd5\u91cd\u547d\u540d\u5361\u7247\uff1a\n{exc}")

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
        paste_action = menu.addAction("\u7c98\u8d34\u5230\u6240\u5728\u6587\u4ef6\u5939")
        clipboard_reader = getattr(self, "_clipboard_paths_for_paste", None)
        clipboard_paths = clipboard_reader()[0] if callable(clipboard_reader) else []
        paste_action.setEnabled(bool(clipboard_paths))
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
        elif action == paste_action:
            paste = getattr(self, "_paste_clipboard_to_folder", None)
            if callable(paste):
                paste(Path(entry.path).parent)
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


