from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import shutil
from pathlib import Path

from PySide6.QtCore import QByteArray, QMimeData, QTimer, QUrl, Qt
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_models import _TREE_FILTER_ROLE


class ResourceBrowserFolderOpsMixin:

    def _root_key(self, folder: str | Path) -> str:
        return _path_key(Path(folder).resolve(strict=False)) if str(folder or "").strip() else ""

    def _index_query_roots(self) -> list[str]:
        roots: list[str] = []
        seen: set[str] = set()
        for raw in [*getattr(self, "_index_roots", []), self.folder]:
            text = str(raw or "").strip()
            if not text:
                continue
            key = self._root_key(text)
            if key and key not in seen:
                seen.add(key)
                roots.append(text)
        return roots

    def _add_index_root(self, folder: str | Path) -> None:
        text = str(folder or "").strip()
        if not text:
            return
        try:
            text = str(Path(text).resolve(strict=False))
        except Exception:
            pass
        key = self._root_key(text)
        roots = [
            str(root or "").strip()
            for root in getattr(self, "_index_roots", [])
            if str(root or "").strip()
        ]
        if key and all(self._root_key(root) != key for root in roots):
            roots.append(text)
        self._index_roots = roots

    def _replace_index_root(self, old_folder: str | Path, new_folder: str | Path) -> None:
        old_key = self._root_key(old_folder)
        new_text = str(Path(new_folder).resolve(strict=False))
        roots: list[str] = []
        replaced = False
        for root in list(getattr(self, "_index_roots", []) or []):
            if old_key and self._root_key(root) == old_key:
                roots.append(new_text)
                replaced = True
            else:
                roots.append(str(root))
        if self.folder and old_key and self._root_key(self.folder) == old_key:
            self.folder = new_text
            replaced = True
        if not replaced:
            roots.append(new_text)
        self._index_roots = []
        for root in roots:
            self._add_index_root(root)

    def _remove_index_root_from_view(self, folder: str | Path) -> None:
        remove_key = self._root_key(folder)
        self._index_roots = [
            str(root)
            for root in list(getattr(self, "_index_roots", []) or [])
            if self._root_key(root) != remove_key
        ]
        if self.folder and self._root_key(self.folder) == remove_key:
            self.folder = self._index_roots[0] if self._index_roots else ""

    def _is_folder_tree_root_key(self, folder_key: str) -> bool:
        key = str(folder_key or "")
        roots = self._folder_tree_roots() if hasattr(self, "_folder_tree_roots") else []
        return any(str(root_key or "") == key for root_key, _root_path in roots)

    def _refresh_after_folder_tree_operation(self, *, select_folder: str | Path | None = None) -> None:
        self._suspend_folder_watcher()
        if self._index_mode:
            roots = self._index_query_roots()
            if not roots:
                self._index_mode = False
                self.entries = []
                self.filtered_entries = []
                self.cards = []
                self._index_total_count = 0
                self._index_loaded_count = 0
                self._category_counts = {}
                self._folder_paths_by_key = {}
                self._folder_counts_by_key = {}
                self._populate_categories()
                self._show_empty_detail()
                self._rebuild_grid()
                self._update_folder_watcher()
                return
            if select_folder is not None:
                self._repair_folder_index_from_disk(select_folder)
            self._load_index_sidebars()
            self._populate_categories()
            if select_folder is not None:
                target_key = _path_key(Path(select_folder).resolve(strict=False))
                if self._set_current_filter(("folder", target_key)):
                    self._apply_filters()
                    self._update_folder_watcher()
                    return
            self._set_current_filter(("category", "all"))
            self._apply_filters()
            self._update_folder_watcher()
            return
        self._clear_report_index_cache()
        self._rebuild_fast_indexes()
        self._merge_manual_folder_paths()
        self._populate_categories()
        if select_folder is not None:
            target_key = _path_key(Path(select_folder).resolve(strict=False))
            if self._set_current_filter(("folder", target_key)):
                self._apply_filters()
                self._update_folder_watcher()
                return
        self._apply_filters()
        self._update_folder_watcher()

    def _merge_manual_folder_paths(self) -> None:
        for raw in list(getattr(self, "_manual_folder_paths", set()) or set()):
            path = Path(raw)
            if not path.is_dir():
                self._manual_folder_paths.discard(raw)
                continue
            key = _path_key(path.resolve(strict=False))
            self._folder_paths_by_key.setdefault(key, path.resolve(strict=False))
            self._folder_counts_by_key.setdefault(key, 0)

    def _show_folder_tree_context_menu(self, pos) -> None:
        index = self.category_tree.indexAt(pos)
        if not index.isValid():
            return
        filter_data = index.data(_TREE_FILTER_ROLE)
        if not isinstance(filter_data, tuple) or len(filter_data) != 2 or filter_data[0] != "folder":
            return
        folder_key = str(filter_data[1] or "")
        folder = self._folder_path_from_key(folder_key)
        if not folder:
            return
        is_root = self._is_folder_tree_root_key(folder_key)
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        rename_action = menu.addAction("\u91cd\u547d\u540d")
        create_action = menu.addAction("\u521b\u5efa\u6587\u4ef6\u5939")
        paste_action = menu.addAction("\u7c98\u8d34\u5230\u8fd9\u91cc")
        paste_action.setEnabled(bool(self._clipboard_paths_for_paste()[0]))
        menu.addSeparator()
        copy_action = menu.addAction("\u590d\u5236")
        cut_action = menu.addAction("\u526a\u5207")
        delete_action = menu.addAction("\u5220\u9664")
        remove_action = None
        if is_root:
            menu.addSeparator()
            remove_action = menu.addAction("\u79fb\u51fa\u6d4f\u89c8\u5668")
        action = menu.exec(self.category_tree.viewport().mapToGlobal(pos))
        if action is None:
            return
        if action == rename_action:
            self._rename_folder_from_tree(folder, folder_key)
        elif action == create_action:
            self._create_child_folder_from_tree(folder)
        elif action == paste_action:
            self._paste_clipboard_to_folder(folder)
        elif action == copy_action:
            self._copy_folder_to_clipboard(folder, cut=False)
        elif action == cut_action:
            self._copy_folder_to_clipboard(folder, cut=True)
        elif action == delete_action:
            self._delete_folder_from_tree(folder, folder_key)
        elif remove_action is not None and action == remove_action:
            self._remove_root_folder_from_browser(folder)

    def _create_child_folder_from_tree(self, folder: Path) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u521b\u5efa\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        name, ok = QInputDialog.getText(self, "\u521b\u5efa\u6587\u4ef6\u5939", "\u65b0\u6587\u4ef6\u5939\u540d\uff1a")
        if not ok:
            return
        name = str(name or "").strip()
        if not name or name in {".", ".."} or any(ch in name for ch in '\\/:*?"<>|'):
            QMessageBox.warning(self, "\u521b\u5efa\u5931\u8d25", "\u6587\u4ef6\u5939\u540d\u4e3a\u7a7a\u6216\u5305\u542b\u975e\u6cd5\u5b57\u7b26\u3002")
            return
        target = folder / name
        if target.exists():
            QMessageBox.warning(self, "\u521b\u5efa\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u5df2\u5b58\u5728\uff1a\n{target}")
            return
        try:
            target.mkdir(parents=False, exist_ok=False)
            self._manual_folder_paths.add(str(target.resolve(strict=False)))
            self._refresh_after_folder_tree_operation(select_folder=target)
        except Exception as exc:
            QMessageBox.warning(self, "\u521b\u5efa\u5931\u8d25", f"\u65e0\u6cd5\u521b\u5efa\u6587\u4ef6\u5939\uff1a\n{exc}")

    def _copy_folder_to_clipboard(self, folder: Path, *, cut: bool) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(folder))])
        mime.setText(str(folder))
        effect = 2 if cut else 1
        mime.setData(
            'application/x-qt-windows-mime;value="Preferred DropEffect"',
            QByteArray(int(effect).to_bytes(4, "little")),
        )
        QApplication.clipboard().setMimeData(mime)

    def _clipboard_paths_for_paste(self) -> tuple[list[str], bool]:
        mime = QApplication.clipboard().mimeData()
        if mime is None:
            return [], False
        paths: list[str] = []
        seen: set[str] = set()
        if mime.hasUrls():
            for url in mime.urls():
                path = url.toLocalFile()
                if not path:
                    continue
                key = _path_key(path)
                if key and key not in seen:
                    seen.add(key)
                    paths.append(path)
        if not paths:
            for line in str(mime.text() or "").splitlines():
                path = line.strip().strip('"')
                if not path:
                    continue
                key = _path_key(path)
                if key and key not in seen:
                    seen.add(key)
                    paths.append(path)

        cut = False
        effect_format = 'application/x-qt-windows-mime;value="Preferred DropEffect"'
        if mime.hasFormat(effect_format):
            try:
                effect = int.from_bytes(bytes(mime.data(effect_format))[:4], "little")
                cut = effect == 2
            except Exception:
                cut = False
        return paths, cut

    def _unique_folder_target(self, folder: Path, source: Path, reserved: set[str]) -> Path:
        target = folder / source.name
        index = 1
        while _path_key(target) in reserved or target.exists():
            target = folder / f"{source.name} ({index})"
            index += 1
        reserved.add(_path_key(target))
        return target

    def _is_path_inside(self, path: Path, folder: Path) -> bool:
        try:
            path.resolve(strict=False).relative_to(folder.resolve(strict=False))
            return True
        except Exception:
            return False

    def _index_pasted_file(self, path: Path, fallback_entry=None) -> None:
        try:
            self._upsert_index_file(path, fallback_entry=fallback_entry)
        except Exception:
            pass

    def _copy_user_tags_between_paths(self, source: Path, target: Path) -> None:
        if self._index_cache_conn is None:
            return
        try:
            tags = rb_cache.get_resource_user_tags(self._index_cache_conn, source)
            if tags:
                rb_cache.set_resource_user_tags(self._index_cache_conn, target, tags)
        except Exception:
            pass

    def _copy_user_tags_between_folders(self, source: Path, target: Path) -> None:
        if self._index_cache_conn is None:
            return
        try:
            for path in source.rglob("*"):
                if not path.is_file():
                    continue
                rel = path.resolve(strict=False).relative_to(source.resolve(strict=False))
                self._copy_user_tags_between_paths(path, target / rel)
        except Exception:
            pass

    def _index_pasted_folder_files(self, folder: Path) -> None:
        if self._index_cache_conn is None or not folder.is_dir():
            return
        for path in folder.rglob("*.png"):
            if path.is_file():
                self._index_pasted_file(path)

    def _paste_clipboard_to_folder(self, target_folder: Path) -> None:
        if not target_folder.is_dir():
            QMessageBox.warning(self, "\u7c98\u8d34\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{target_folder}")
            return
        paths, cut = self._clipboard_paths_for_paste()
        sources = [Path(path) for path in paths]
        sources = [path for path in sources if path.exists()]
        if not sources:
            QMessageBox.information(self, "\u7c98\u8d34", "\u526a\u8d34\u677f\u91cc\u6ca1\u6709\u53ef\u7c98\u8d34\u7684\u6587\u4ef6\u6216\u6587\u4ef6\u5939\u3002")
            return

        files = [path for path in sources if path.is_file()]
        folders = [path for path in sources if path.is_dir()]
        moved_or_copied = 0
        errors: list[str] = []

        known_entries = []
        known_keys: set[str] = set()
        if cut and files:
            known_entries = self._paths_to_entries([str(path) for path in files])
            known_keys = {_path_key(entry.path) for entry in known_entries}
            if known_entries:
                moved_or_copied += self._move_entries_to_folder(known_entries, target_folder)

        reserved_files: set[str] = set()
        for source in files:
            if cut and _path_key(source) in known_keys:
                continue
            try:
                same_folder = source.parent.resolve(strict=False) == target_folder.resolve(strict=False)
            except Exception:
                same_folder = False
            if cut and same_folder:
                continue
            target = self._unique_file_target(target_folder, source, reserved_files)
            try:
                if cut:
                    shutil.move(str(source), str(target))
                    if self._index_cache_conn is not None:
                        try:
                            self._copy_user_tags_between_paths(source, target)
                            rb_cache.delete_resource_index_paths(self._index_cache_conn, [source])
                            rb_cache.delete_resource_user_tags_for_paths(self._index_cache_conn, [source])
                        except Exception:
                            pass
                else:
                    shutil.copy2(str(source), str(target))
                    self._copy_user_tags_between_paths(source, target)
                self._index_pasted_file(target)
                moved_or_copied += 1
            except Exception as exc:
                errors.append(f"{source.name}: {exc}")

        reserved_folders: set[str] = set()
        for source in folders:
            try:
                if self._is_path_inside(target_folder, source):
                    errors.append(f"{source.name}: \u4e0d\u80fd\u7c98\u8d34\u5230\u81ea\u5df1\u6216\u5b50\u6587\u4ef6\u5939\u91cc")
                    continue
                if cut and source.resolve(strict=False) == target_folder.resolve(strict=False):
                    continue
            except Exception:
                pass
            target = self._unique_folder_target(target_folder, source, reserved_folders)
            try:
                if cut:
                    shutil.move(str(source), str(target))
                    if self._index_cache_conn is not None:
                        try:
                            rb_cache.rename_resource_index_folder(self._index_cache_conn, source, target)
                            rb_cache.rename_resource_user_tag_folder(self._index_cache_conn, source, target)
                        except Exception:
                            pass
                    if self._resource_cache_conn is not None:
                        try:
                            rb_cache.rename_cached_resource_folder(self._resource_cache_conn, source, target, folder=self.folder)
                        except Exception:
                            pass
                    if self._is_folder_tree_root_key(_path_key(source)):
                        self._replace_index_root(source, target)
                else:
                    shutil.copytree(str(source), str(target))
                    self._copy_user_tags_between_folders(source, target)
                    self._index_pasted_folder_files(target)
                self._manual_folder_paths.add(str(target.resolve(strict=False)))
                moved_or_copied += 1
            except Exception as exc:
                errors.append(f"{source.name}: {exc}")

        if moved_or_copied:
            self._refresh_after_folder_tree_operation(select_folder=target_folder)
        if errors:
            QMessageBox.warning(self, "\u7c98\u8d34\u90e8\u5206\u5931\u8d25", "\n".join(errors[:8]))

    def _rename_folder_from_tree(self, folder: Path, folder_key: str) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        if not folder.name:
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", "\u8fd9\u4e2a\u6839\u76ee\u5f55\u4e0d\u80fd\u5728\u6d4f\u89c8\u5668\u91cc\u91cd\u547d\u540d\u3002")
            return
        new_name, ok = QInputDialog.getText(self, "\u91cd\u547d\u540d\u6587\u4ef6\u5939", "\u65b0\u6587\u4ef6\u5939\u540d\uff1a", text=folder.name)
        if not ok:
            return
        new_name = str(new_name or "").strip()
        if not new_name or new_name in {".", ".."} or any(ch in new_name for ch in '\\/:*?"<>|'):
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", "\u6587\u4ef6\u5939\u540d\u4e3a\u7a7a\u6216\u5305\u542b\u975e\u6cd5\u5b57\u7b26\u3002")
            return
        target = folder.with_name(new_name)
        if _path_key(target) != _path_key(folder) and target.exists():
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u5df2\u5b58\u5728\uff1a\n{target}")
            return
        try:
            self._rename_folder_on_disk(folder, target)
            if self._index_cache_conn is not None:
                rb_cache.rename_resource_index_folder(self._index_cache_conn, folder, target)
                rb_cache.rename_resource_user_tag_folder(self._index_cache_conn, folder, target)
            if self._resource_cache_conn is not None:
                try:
                    rb_cache.rename_cached_resource_folder(self._resource_cache_conn, folder, target, folder=self.folder)
                except Exception:
                    pass
            if self._is_folder_tree_root_key(folder_key):
                self._replace_index_root(folder, target)
            if not self._index_mode:
                self._apply_renamed_folder(folder, target, folder_key)
            else:
                self._refresh_after_folder_tree_operation(select_folder=target)
        except Exception as exc:
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u65e0\u6cd5\u91cd\u547d\u540d\u6587\u4ef6\u5939\uff1a\n{exc}")

    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.wintypes.HWND),
            ("wFunc", ctypes.wintypes.UINT),
            ("pFrom", ctypes.wintypes.LPCWSTR),
            ("pTo", ctypes.wintypes.LPCWSTR),
            ("fFlags", ctypes.wintypes.USHORT),
            ("fAnyOperationsAborted", ctypes.wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", ctypes.wintypes.LPCWSTR),
        ]

    def _move_folder_to_recycle_bin(self, folder: Path) -> bool:
        if os.name != "nt":
            return False
        op = self._SHFILEOPSTRUCTW()
        op.hwnd = int(self.winId()) if self.winId() else 0
        op.wFunc = 3  # FO_DELETE
        op.pFrom = str(folder) + "\0\0"
        op.pTo = None
        op.fFlags = 0x0040 | 0x0010  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION
        op.fAnyOperationsAborted = False
        op.hNameMappings = None
        op.lpszProgressTitle = None
        result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return result == 0 and not bool(op.fAnyOperationsAborted)

    def _delete_folder_from_tree(self, folder: Path, folder_key: str) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u5220\u9664\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        ret = QMessageBox.question(
            self,
            "\u5220\u9664\u6587\u4ef6\u5939",
            f"\u786e\u5b9a\u8981\u5220\u9664\u8fd9\u4e2a\u6587\u4ef6\u5939\u5417\uff1f\n\n{folder}\n\n\u4f1a\u4f18\u5148\u79fb\u5165\u56de\u6536\u7ad9\uff0c\u5e76\u4ece\u6d4f\u89c8\u5668\u7d22\u5f15\u4e2d\u79fb\u9664\u3002",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        try:
            if not self._move_folder_to_recycle_bin(folder):
                shutil.rmtree(folder)
            if self._index_cache_conn is not None:
                rb_cache.delete_resource_index_folder(self._index_cache_conn, folder)
                rb_cache.delete_resource_user_tags_for_folder(self._index_cache_conn, folder)
            if self._is_folder_tree_root_key(folder_key):
                self._remove_index_root_from_view(folder)
            self._manual_folder_paths = {
                raw for raw in self._manual_folder_paths
                if not (_path_key(raw) == _path_key(folder) or _path_key(raw).startswith(_path_key(folder) + "/"))
            }
            self._refresh_after_folder_tree_operation()
        except Exception as exc:
            QMessageBox.warning(self, "\u5220\u9664\u5931\u8d25", f"\u65e0\u6cd5\u5220\u9664\u6587\u4ef6\u5939\uff1a\n{exc}")

    def _remove_root_folder_from_browser(self, folder: Path) -> None:
        ret = QMessageBox.question(
            self,
            "\u79fb\u51fa\u6d4f\u89c8\u5668",
            f"\u5c06\u8fd9\u4e2a\u6839\u6587\u4ef6\u5939\u79fb\u51fa\u5361\u7247\u6d4f\u89c8\u5668\uff1a\n\n{folder}\n\n\u6587\u4ef6\u4e0d\u4f1a\u88ab\u5220\u9664\u3002",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        try:
            if self._index_cache_conn is not None:
                rb_cache.reset_resource_index(self._index_cache_conn, root=folder)
            self._remove_index_root_from_view(folder)
            self._refresh_after_folder_tree_operation()
        except Exception as exc:
            QMessageBox.warning(self, "\u79fb\u51fa\u5931\u8d25", f"\u65e0\u6cd5\u79fb\u51fa\u6587\u4ef6\u5939\uff1a\n{exc}")
