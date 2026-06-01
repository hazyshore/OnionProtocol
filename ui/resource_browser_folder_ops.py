from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import shutil
from pathlib import Path

from PySide6.QtCore import QByteArray, QMimeData, QThread, QUrl
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QMessageBox, QProgressDialog

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_detail_helpers import _open_path_parent_in_explorer
from ui.resource_browser_file_operation_worker import (
    CONFLICT_AUTO_RENAME,
    CONFLICT_OVERWRITE,
    CONFLICT_SKIP,
    FileOperationWorker,
    top_level_conflicts,
)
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

    def _folder_selection_key_for_path(self, folder: str | Path) -> str:
        try:
            target = Path(folder).resolve(strict=False)
            for root_key, root_path in self._folder_tree_roots():
                if target == root_path.resolve(strict=False):
                    return str(root_key or "")
            return _path_key(target)
        except Exception:
            return _path_key(folder)

    def _folder_tree_root_key_for_path(self, folder: str | Path) -> str:
        try:
            target = Path(folder).resolve(strict=False)
            best_key = ""
            best_len = -1
            for root_key, root_path in self._folder_tree_roots():
                root = root_path.resolve(strict=False)
                try:
                    if target == root or root in target.parents:
                        root_len = len(str(root))
                        if root_len > best_len:
                            best_key = str(root_key or "")
                            best_len = root_len
                except Exception:
                    continue
            return best_key
        except Exception:
            return ""

    def _refresh_after_folder_tree_operation(
        self,
        *,
        select_folder: str | Path | None = None,
        repair_missing: bool = True,
    ) -> None:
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
            if select_folder is not None and repair_missing:
                self._repair_folder_index_from_disk(select_folder)
            self._load_index_sidebars()
            self._populate_categories()
            if select_folder is not None:
                target_key = self._folder_selection_key_for_path(select_folder)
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
            target_key = self._folder_selection_key_for_path(select_folder)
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
        open_action = menu.addAction("\u6253\u5f00\u6587\u4ef6\u5939")
        copy_path_action = menu.addAction("\u590d\u5236\u8def\u5f84")
        refresh_action = menu.addAction("\u5237\u65b0\u6b64\u6587\u4ef6\u5939")
        menu.addSeparator()
        rename_action = menu.addAction("\u91cd\u547d\u540d")
        create_action = menu.addAction("\u521b\u5efa\u6587\u4ef6\u5939")
        create_sibling_action = menu.addAction("\u521b\u5efa\u540c\u7ea7\u6587\u4ef6\u5939")
        paste_action = menu.addAction("\u7c98\u8d34\u5230\u8fd9\u91cc")
        paste_action.setEnabled(bool(self._clipboard_paths_for_paste()[0]))
        create_sibling_action.setEnabled(bool(folder.parent) and not is_root)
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
        if action == open_action:
            self._open_folder_from_tree(folder)
        elif action == copy_path_action:
            self._copy_folder_path_to_clipboard(folder)
        elif action == refresh_action:
            self._refresh_after_folder_tree_operation(select_folder=folder, repair_missing=True)
        elif action == rename_action:
            self._rename_folder_from_tree(folder, folder_key)
        elif action == create_action:
            self._create_child_folder_from_tree(folder)
        elif action == create_sibling_action:
            self._create_child_folder_from_tree(folder.parent)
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

    def _open_folder_from_tree(self, folder: Path) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u6253\u5f00\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        if not _open_path_parent_in_explorer(folder):
            QMessageBox.warning(self, "\u6253\u5f00\u5931\u8d25", f"\u65e0\u6cd5\u6253\u5f00\u6587\u4ef6\u5939\uff1a\n{folder}")

    def _copy_folder_path_to_clipboard(self, folder: Path) -> None:
        try:
            text = str(folder.resolve(strict=False))
        except Exception:
            text = str(folder)
        QApplication.clipboard().setText(text)
        self._show_folder_operation_status("\u5df2\u590d\u5236\u8def\u5f84")

    def _show_folder_operation_status(self, text: str) -> None:
        status = getattr(self, "_set_browser_title_status", None)
        if callable(status):
            try:
                status(str(text or ""), "ready", source="browser", priority=55, min_visible_ms=1200)
            except Exception:
                pass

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
            self._refresh_after_folder_tree_operation(select_folder=target, repair_missing=False)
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
        self._show_folder_operation_status("\u5df2\u526a\u5207\u6587\u4ef6\u5939" if cut else "\u5df2\u590d\u5236\u6587\u4ef6\u5939")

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

    def _index_pasted_file(self, path: Path, fallback_entry=None) -> bool:
        try:
            return bool(self._upsert_index_file(path, fallback_entry=fallback_entry))
        except Exception:
            return False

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

    def _move_manual_folder_paths(self, source: Path, target: Path) -> None:
        old_key = _path_key(source)
        moved_paths: set[str] = set()
        for raw in list(getattr(self, "_manual_folder_paths", set()) or set()):
            raw_key = _path_key(raw)
            if raw_key != old_key and not raw_key.startswith(old_key + "/"):
                moved_paths.add(raw)
                continue
            try:
                rel = Path(raw).resolve(strict=False).relative_to(source.resolve(strict=False))
            except Exception:
                rel_text = raw_key[len(old_key):].lstrip("/")
                rel = Path(*rel_text.split("/")) if rel_text else Path()
            moved_paths.add(str((target / rel).resolve(strict=False)))
        self._manual_folder_paths = moved_paths

    def _remove_folder_watch_paths(self, folder: Path) -> None:
        watcher = getattr(self, "_folder_watcher", None)
        if watcher is None:
            return
        folder_key = _path_key(folder)
        if not folder_key:
            return
        try:
            watched = [
                path
                for path in list(watcher.directories())
                if _path_key(path) == folder_key or _path_key(path).startswith(folder_key + "/")
            ]
            if watched:
                watcher.removePaths(watched)
                QApplication.processEvents()
        except Exception:
            pass

    def _index_pasted_folder_files(self, folder: Path) -> None:
        if self._index_cache_conn is None or not folder.is_dir():
            return
        for path in folder.rglob("*.png"):
            if path.is_file():
                self._index_pasted_file(path)

    def _move_folder_to_folder_from_tree(self, source_key: str, target_key: str) -> None:
        if not str(source_key or ""):
            return
        source = self._folder_path_from_key(str(source_key or ""))
        target_folder = self._folder_path_from_key(str(target_key or ""))
        if not source.is_dir() or not target_folder.is_dir():
            QMessageBox.warning(self, "\u79fb\u52a8\u5931\u8d25", "\u6e90\u6587\u4ef6\u5939\u6216\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\u3002")
            return
        try:
            source_resolved = source.resolve(strict=False)
            target_folder_resolved = target_folder.resolve(strict=False)
            if source_resolved == target_folder_resolved or source_resolved.parent == target_folder_resolved:
                self._show_folder_operation_status("\u5df2\u5728\u76ee\u6807\u4f4d\u7f6e")
                return
            if self._is_path_inside(target_folder_resolved, source_resolved):
                QMessageBox.warning(self, "\u79fb\u52a8\u5931\u8d25", "\u4e0d\u80fd\u628a\u6587\u4ef6\u5939\u79fb\u5230\u81ea\u5df1\u6216\u5b50\u6587\u4ef6\u5939\u91cc\u3002")
                return
            if (
                len(self._folder_tree_roots()) > 1
                and self._folder_tree_root_key_for_path(source_resolved) != self._folder_tree_root_key_for_path(target_folder_resolved)
            ):
                QMessageBox.warning(self, "\u79fb\u52a8\u5931\u8d25", "\u6682\u4e0d\u652f\u6301\u5728\u591a\u4e2a\u6839\u76ee\u5f55\u4e4b\u95f4\u62d6\u52a8\u6587\u4ef6\u5939\u3002")
                return
        except Exception:
            pass
        self._start_file_operation_to_folder(
            [source],
            target_folder,
            mode="move",
            title="\u79fb\u52a8\u6587\u4ef6\u5939",
        )

    def _copy_folder_to_folder_from_tree(self, source_key: str, target_key: str) -> None:
        if not str(source_key or ""):
            return
        source = self._folder_path_from_key(str(source_key or ""))
        target_folder = self._folder_path_from_key(str(target_key or ""))
        if not source.is_dir() or not target_folder.is_dir():
            QMessageBox.warning(self, "\u590d\u5236\u5931\u8d25", "\u6e90\u6587\u4ef6\u5939\u6216\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\u3002")
            return
        try:
            source_resolved = source.resolve(strict=False)
            target_folder_resolved = target_folder.resolve(strict=False)
            if source_resolved == target_folder_resolved or self._is_path_inside(target_folder_resolved, source_resolved):
                QMessageBox.warning(self, "\u590d\u5236\u5931\u8d25", "\u4e0d\u80fd\u628a\u6587\u4ef6\u5939\u590d\u5236\u5230\u81ea\u5df1\u6216\u5b50\u6587\u4ef6\u5939\u91cc\u3002")
                return
        except Exception:
            pass
        self._start_file_operation_to_folder(
            [source],
            target_folder,
            mode="copy",
            title="\u590d\u5236\u6587\u4ef6\u5939",
        )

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

        self._paste_sources_to_folder(sources, target_folder, cut=cut, clear_clipboard=cut)

    def _paste_external_paths_to_folder(self, paths: list[str], folder_key: str, cut: bool = False) -> None:
        target_folder = self._folder_path_from_key(str(folder_key or ""))
        if not target_folder.is_dir():
            QMessageBox.warning(self, "\u62d6\u653e\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{target_folder}")
            return
        sources = [Path(path) for path in list(paths or [])]
        sources = [path for path in sources if path.exists()]
        if not sources:
            QMessageBox.information(self, "\u62d6\u653e", "\u6ca1\u6709\u53ef\u5904\u7406\u7684\u6587\u4ef6\u6216\u6587\u4ef6\u5939\u3002")
            return
        self._paste_sources_to_folder(sources, target_folder, cut=bool(cut), clear_clipboard=False)

    def _paste_sources_to_folder(
        self,
        sources: list[Path],
        target_folder: Path,
        *,
        cut: bool,
        clear_clipboard: bool = False,
    ) -> None:
        self._start_file_operation_to_folder(
            sources,
            target_folder,
            mode="move" if cut else "copy",
            title="\u79fb\u52a8\u9879\u76ee" if cut else "\u590d\u5236\u9879\u76ee",
            clear_clipboard_on_finish=clear_clipboard,
        )

    def _file_operation_conflict_policy(self, sources: list[Path], target_folder: Path) -> str:
        conflicts = top_level_conflicts(sources, target_folder)
        if not conflicts:
            return CONFLICT_AUTO_RENAME
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("\u76ee\u6807\u5df2\u5b58\u5728")
        preview = "\n".join(str(path.name) for path in conflicts[:8])
        if len(conflicts) > 8:
            preview += f"\n... \u5171 {len(conflicts)} \u9879"
        box.setText("\u76ee\u6807\u6587\u4ef6\u5939\u4e2d\u5df2\u6709\u540c\u540d\u9879\uff0c\u8981\u600e\u4e48\u5904\u7406\uff1f")
        box.setInformativeText(preview)
        rename_button = box.addButton("\u81ea\u52a8\u91cd\u547d\u540d", QMessageBox.ButtonRole.AcceptRole)
        skip_button = box.addButton("\u8df3\u8fc7\u540c\u540d", QMessageBox.ButtonRole.DestructiveRole)
        overwrite_button = box.addButton("\u8986\u76d6", QMessageBox.ButtonRole.DestructiveRole)
        cancel_button = box.addButton("\u53d6\u6d88", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(rename_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked == cancel_button:
            return ""
        if clicked == skip_button:
            return CONFLICT_SKIP
        if clicked == overwrite_button:
            confirm = QMessageBox.question(
                self,
                "\u786e\u8ba4\u8986\u76d6",
                "\u8986\u76d6\u4f1a\u5148\u5220\u9664\u76ee\u6807\u4f4d\u7f6e\u7684\u540c\u540d\u9879\uff0c\u518d\u6267\u884c\u590d\u5236\u6216\u79fb\u52a8\u3002\u786e\u5b9a\u8981\u8986\u76d6\u5417\uff1f",
            )
            return CONFLICT_OVERWRITE if confirm == QMessageBox.StandardButton.Yes else ""
        return CONFLICT_AUTO_RENAME

    def _start_file_operation_to_folder(
        self,
        sources: list[str | Path],
        target_folder: str | Path,
        *,
        mode: str,
        title: str,
        clear_clipboard_on_finish: bool = False,
    ) -> None:
        existing_thread = getattr(self, "_file_operation_thread", None)
        if existing_thread is not None and existing_thread.isRunning():
            QMessageBox.information(self, "\u6b63\u5728\u5904\u7406", "\u5df2\u6709\u6587\u4ef6\u64cd\u4f5c\u6b63\u5728\u8fdb\u884c\uff0c\u8bf7\u7a0d\u540e\u518d\u8bd5\u3002")
            return
        target = Path(target_folder)
        if not target.is_dir():
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{target}")
            return
        source_paths = [Path(path) for path in list(sources or []) if Path(path).exists()]
        if not source_paths:
            QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u53ef\u5904\u7406\u7684\u6587\u4ef6\u6216\u6587\u4ef6\u5939\u3002")
            return
        conflict_policy = self._file_operation_conflict_policy(source_paths, target)
        if not conflict_policy:
            return

        self._suspend_folder_watcher(30.0)
        for source in source_paths:
            if source.is_dir():
                self._remove_folder_watch_paths(source)

        progress = QProgressDialog(f"{title}...", "\u53d6\u6d88", 0, 0, self)
        progress.setWindowTitle(title)
        progress.setMinimumDuration(300)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)

        thread = QThread(self)
        worker = FileOperationWorker(
            sources=source_paths,
            target_folder=target,
            mode=mode,
            conflict_policy=conflict_policy,
        )
        worker.moveToThread(thread)
        self._file_operation_thread = thread
        self._file_operation_worker = worker
        self._file_operation_progress = progress
        self._file_operation_context = {
            "target_folder": target,
            "mode": "move" if str(mode).lower() == "move" else "copy",
            "clear_clipboard": bool(clear_clipboard_on_finish),
        }

        thread.started.connect(worker.run)
        progress.canceled.connect(worker.cancel)
        worker.ready.connect(lambda total: self._on_file_operation_ready(progress, total))
        worker.progress.connect(lambda done, total, text: self._on_file_operation_progress(progress, done, total, text))
        worker.finished.connect(lambda result: self._finish_file_operation(result, thread, worker, progress))
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.start()
        progress.show()

    def _on_file_operation_ready(self, progress: QProgressDialog, total: int) -> None:
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(0)
        except RuntimeError:
            pass

    def _on_file_operation_progress(self, progress: QProgressDialog, done: int, total: int, text: str) -> None:
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(max(0, min(int(done or 0), progress.maximum())))
            progress.setLabelText(f"\u6b63\u5728\u5904\u7406\uff1a{text}")
        except RuntimeError:
            pass

    def _finish_file_operation(self, result: object, thread: QThread, worker: FileOperationWorker, progress: QProgressDialog) -> None:
        try:
            progress.close()
        except RuntimeError:
            pass
        context = getattr(self, "_file_operation_context", {}) or {}
        target_folder = Path(context.get("target_folder") or "")
        mode = str(context.get("mode") or "copy")
        clear_clipboard = bool(context.get("clear_clipboard"))
        data = dict(result or {}) if isinstance(result, dict) else {}
        completed = list(data.get("completed") or [])
        skipped = list(data.get("skipped") or [])
        errors = list(data.get("errors") or [])
        canceled = bool(data.get("canceled"))

        for item in completed:
            if not isinstance(item, dict):
                continue
            source = Path(str(item.get("source") or ""))
            target = Path(str(item.get("target") or ""))
            is_dir = bool(item.get("is_dir"))
            if not str(source) or not str(target):
                continue
            self._sync_completed_file_operation(source, target, is_dir=is_dir, mode=mode)

        if completed:
            self._refresh_after_folder_tree_operation(select_folder=target_folder, repair_missing=False)
            if clear_clipboard and mode == "move":
                QApplication.clipboard().clear()
        if canceled:
            self._show_folder_operation_status("\u5df2\u53d6\u6d88")
        elif completed:
            self._show_folder_operation_status("\u5df2\u79fb\u52a8" if mode == "move" else "\u5df2\u590d\u5236")
        elif not errors:
            QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u9700\u8981\u79fb\u52a8\u6216\u590d\u5236\u7684\u9879\u76ee\u3002")
        if errors:
            QMessageBox.warning(self, "\u64cd\u4f5c\u90e8\u5206\u5931\u8d25", "\n".join(str(error) for error in errors[:10]))
        elif skipped and not completed:
            QMessageBox.information(self, "\u5df2\u8df3\u8fc7", "\n".join(str(item) for item in skipped[:10]))

        if getattr(self, "_file_operation_thread", None) is thread:
            self._file_operation_thread = None
            self._file_operation_worker = None
            self._file_operation_progress = None
            self._file_operation_context = {}

    def _sync_completed_file_operation(self, source: Path, target: Path, *, is_dir: bool, mode: str) -> None:
        if is_dir:
            if mode == "move":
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
                old_key = self._folder_selection_key_for_path(source)
                if self._is_folder_tree_root_key(old_key):
                    self._replace_index_root(source, target)
                self._move_manual_folder_paths(source, target)
                if not self._index_mode:
                    self._apply_renamed_folder(source, target, old_key)
            else:
                self._copy_user_tags_between_folders(source, target)
                self._index_pasted_folder_files(target)
                self._manual_folder_paths.add(str(target.resolve(strict=False)))
            return

        if mode == "move":
            entries = self._paths_to_entries([source])
            if entries:
                entry = entries[0]
                self._sync_moved_entry_to_index(entry, source, target)
                self._update_entry_after_path_change(entry, source, target)
            else:
                if self._resource_cache_conn is not None:
                    try:
                        rb_cache.rename_cached_resource_path(self._resource_cache_conn, source, target, folder=self.folder)
                    except Exception:
                        pass
                if self._index_cache_conn is not None:
                    try:
                        self._copy_user_tags_between_paths(source, target)
                        rb_cache.delete_resource_index_paths(self._index_cache_conn, [source])
                        rb_cache.delete_resource_user_tags_for_paths(self._index_cache_conn, [source])
                    except Exception:
                        pass
                self._index_pasted_file(target)
        else:
            self._copy_user_tags_between_paths(source, target)
            self._index_pasted_file(target)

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
            self._suspend_folder_watcher(8.0)
            self._remove_folder_watch_paths(folder)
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
                self._refresh_after_folder_tree_operation(select_folder=target, repair_missing=False)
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
            self._suspend_folder_watcher(8.0)
            self._remove_folder_watch_paths(folder)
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
