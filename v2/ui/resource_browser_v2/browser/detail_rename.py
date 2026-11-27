# 卡片浏览器详情重命名：处理详情面板中的名称编辑和提交。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.detail_helpers import _safe_detail_filename, _safe_detail_folder_name
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.view_state import OperationViewPolicy


# 这个类块封装资源浏览器详情重命名Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserDetailRenameMixin:

    # 这个函数块负责处理详情filename文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def _detail_filename_text(self, entry: ResourceBrowserEntry) -> str:
        try:
            return Path(entry.path).stem or entry.title or "-"
        except Exception:
            return entry.title or "-"

    # 这个函数块负责设置详情name文本状态，确保相关控件和缓存同步变化。
    def _set_detail_name_text(self, text: str, *, editable: bool, folder: bool = False) -> None:
        self._updating_detail_name_edit = True
        try:
            self.detail_title.setReadOnly(not editable)
            self.detail_title.setText(str(text or "-"))
            self.detail_title.setCursorPosition(0)
            if editable and folder:
                self.detail_title.setToolTip(tr("card_browser.set_detail_name_text.text_1fd9d9041d"))
            elif editable:
                self.detail_title.setToolTip(tr("card_browser.set_detail_name_text.text_e616fd2345"))
            else:
                self.detail_title.setToolTip(str(text or "-"))
        finally:
            self._updating_detail_name_edit = False

    # 这个函数块负责处理commit详情nameedit，服务浏览器网格、侧栏或详情的当前运行路径。
    def _commit_detail_name_edit(self) -> None:
        if self._updating_detail_name_edit or self.detail_title.isReadOnly():
            return
        if self.selected_entry is None and self.selected_folder_path is not None:
            self._rename_folder_from_detail(self.detail_title.text())
            return
        entry = self.selected_entry
        if entry is None or len(self._selected_entries()) != 1:
            return
        self._rename_entry_from_detail(entry, self.detail_title.text())

    # 这个函数块负责处理重命名条目来源详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rename_entry_from_detail(self, entry: ResourceBrowserEntry, raw_name: str) -> None:
        source = Path(entry.path)
        if not source.is_file():
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), tr("card_browser.rename_single_card_entry.text_66002944d3", value1=source))
            self._set_detail_name_text(self._detail_filename_text(entry), editable=True)
            return

        filename, error = _safe_detail_filename(raw_name, source.suffix)
        if error:
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), error)
            self._set_detail_name_text(self._detail_filename_text(entry), editable=True)
            return

        target = source.with_name(filename)
        old_key = _path_key(source)
        new_key = _path_key(target)
        if old_key == new_key and source.name == target.name:
            self._set_detail_name_text(self._detail_filename_text(entry), editable=True)
            return
        if old_key != new_key and target.exists():
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), tr("card_browser.rename_single_card_entry.text_484efd9c9f", value1=target))
            self._set_detail_name_text(self._detail_filename_text(entry), editable=True)
            return

        self._start_rename_operation(
            source,
            target,
            title=tr("card_browser.rename_entry_from_detail.text_45f0de6ead"),
            is_dir=False,
            select_folder=target.parent,
            view_policy=OperationViewPolicy.preserve(),
        )

    # 这个函数块负责处理重命名文件夹来源详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rename_folder_from_detail(self, raw_name: str) -> None:
        source = self.selected_folder_path
        folder_key = self.selected_folder_key
        if source is None or folder_key is None:
            return
        is_root = False
        root_checker = getattr(self, "_folder_source_is_protected_root", None)
        if callable(root_checker):
            try:
                is_root = bool(root_checker(source, folder_key))
            except Exception:
                is_root = False
        if is_root or not folder_key:
            QMessageBox.information(self, tr("card_browser.rename_folder_from_detail.text_f9c565b337"), tr("card_browser.rename_folder_from_detail.text_6773554909"))
            self._set_detail_name_text(source.name or str(source), editable=False, folder=True)
            return
        if not source.is_dir():
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), tr("card_browser.folder_ops.open_folder_from_tree.text_ae1df07bef", value1=source))
            self._set_detail_name_text(source.name or str(source), editable=True, folder=True)
            return

        folder_name, error = _safe_detail_folder_name(raw_name)
        if error:
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), error)
            self._set_detail_name_text(source.name or str(source), editable=True, folder=True)
            return

        target = source.with_name(folder_name)
        old_key = _path_key(source)
        new_key = _path_key(target)
        if old_key == new_key and source.name == target.name:
            self._set_detail_name_text(source.name or str(source), editable=True, folder=True)
            return
        if old_key != new_key and target.exists():
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), tr("card_browser.folder_ops.create_child_folder_from_tree.text_f298133b0d", value1=target))
            self._set_detail_name_text(source.name or str(source), editable=True, folder=True)
            return

        self._start_rename_operation(
            source,
            target,
            title=tr("card_browser.folder_ops.rename_folder_from_tree.text_0ccb156d90"),
            is_dir=True,
            select_folder=target,
        )

    # 这个函数块负责处理移动memory缓存键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _move_memory_cache_key(self, cache: dict, old_key: str, new_key: str) -> None:
        for key in list(cache.keys()):
            if key == old_key:
                cache[new_key] = cache.pop(key)
            elif isinstance(key, str) and key.startswith(old_key + "|"):
                cache[new_key + key[len(old_key):]] = cache.pop(key)

    # 这个函数块负责处理移动memory缓存文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _move_memory_cache_folder(self, cache: dict, old_folder_key: str, new_folder_key: str) -> None:
        prefix = old_folder_key + "/"
        for key in list(cache.keys()):
            if not isinstance(key, str):
                continue
            if key == old_folder_key:
                cache[new_folder_key] = cache.pop(key)
            elif key.startswith(prefix):
                cache[new_folder_key + key[len(old_folder_key):]] = cache.pop(key)

    # 这个函数块负责处理renamedchild路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _renamed_child_path(self, path: str | Path, old_folder: Path, new_folder: Path) -> Path | None:
        current = Path(path)
        try:
            rel = current.resolve(strict=False).relative_to(old_folder.resolve(strict=False))
        except Exception:
            current_key = _path_key(current)
            old_key = _path_key(old_folder)
            if current_key != old_key and not current_key.startswith(old_key + "/"):
                return None
            rel_text = current_key[len(old_key):].lstrip("/")
            rel = Path(*rel_text.split("/")) if rel_text else Path()
        return new_folder / rel

    # 这个函数块负责应用renamed文件夹结果，把后台数据转换为当前 UI 状态。
    def _apply_renamed_folder(self, old_path: Path, new_path: Path, old_folder_key: str) -> None:
        old_key = old_folder_key or _path_key(old_path)
        new_path = new_path.resolve(strict=False)
        new_key = _path_key(new_path)

        for entry in self.entries:
            moved = self._renamed_child_path(entry.path, old_path, new_path)
            if moved is None:
                continue
            new_path_text = str(moved.resolve(strict=False))
            entry.path = new_path_text
            item = getattr(entry, "item", None)
            if item is not None:
                for attr, value in (("path", new_path_text), ("file_name", moved.name)):
                    try:
                        setattr(item, attr, value)
                    except Exception:
                        pass

        self._move_memory_cache_folder(self._thumb_cache, old_key, new_key)
        self._move_memory_cache_folder(self._palette_cache, old_key, new_key)
        prefix = old_key + "/"
        for key in list(self._tag_metadata.keys()):
            if key == old_key:
                self._tag_metadata[new_key] = self._tag_metadata.pop(key)
            elif key.startswith(prefix):
                self._tag_metadata[new_key + key[len(old_key):]] = self._tag_metadata.pop(key)
        if self._index_cache_conn is not None:
            try:
                rb_cache.rename_resource_user_tag_folder(self._index_cache_conn, old_path, new_path)
            except Exception:
                pass
        self._apply_tag_metadata_to_entries()
        self._save_tag_metadata()
        self._thumb_queue = [card for card in self._thumb_queue if Path(card.entry.path).is_file()]

        if self._resource_cache_conn is not None:
            try:
                rb_cache.rename_cached_resource_folder(
                    self._resource_cache_conn,
                    old_path,
                    new_path,
                    folder=self.folder,
                )
            except Exception:
                pass

        self.selected_folder_path = new_path
        self.selected_folder_key = new_key
        self._store_report_entries(self.report, self.entries)
        refresh_after_folder_op = getattr(self, "_refresh_after_folder_tree_operation", None)
        if callable(refresh_after_folder_op):
            refresh_after_folder_op(select_folder=new_path, repair_missing=False)
        else:
            self._clear_report_index_cache()
            self._rebuild_fast_indexes()
            self._populate_categories()
            if not self._set_current_filter(("folder", new_key)):
                self._apply_filters()
        self._store_persistent_browser_snapshot()

    # 这个函数块负责应用renamed条目结果，把后台数据转换为当前 UI 状态。
    def _apply_renamed_entry(self, entry: ResourceBrowserEntry, old_path: Path, new_path: Path) -> None:
        old_key = _path_key(old_path)
        new_path_text = str(new_path.resolve(strict=False))
        new_key = _path_key(new_path_text)

        entry.path = new_path_text
        entry.title = new_path.name
        item = getattr(entry, "item", None)
        if item is not None:
            for attr, value in (("path", new_path_text), ("file_name", new_path.name)):
                try:
                    setattr(item, attr, value)
                except Exception:
                    pass

        if old_key in self.selected_entry_keys:
            self.selected_entry_keys.remove(old_key)
            self.selected_entry_keys.add(new_key)
        self.selected_entry_order = [new_key if key == old_key else key for key in self.selected_entry_order]
        if self.selection_anchor_key == old_key:
            self.selection_anchor_key = new_key

        self._move_memory_cache_key(self._thumb_cache, old_key, new_key)
        self._move_memory_cache_key(self._palette_cache, old_key, new_key)
        if old_key in self._tag_metadata:
            self._tag_metadata[new_key] = self._tag_metadata.pop(old_key)
            entry.tags = list(self._tag_metadata.get(new_key, []))
            self._save_tag_metadata()
        if self._index_cache_conn is not None:
            try:
                rb_cache.rename_resource_user_tag_path(self._index_cache_conn, old_path, new_path)
                tags = rb_cache.get_resource_user_tags(self._index_cache_conn, new_path)
                if tags:
                    entry.tags = list(tags)
            except Exception:
                pass

        for card in self.cards:
            if card.entry is entry:
                card.title_label.setText(entry.title)
                card.title_label.setToolTip(entry.title)

        if self._resource_cache_conn is not None:
            try:
                rb_cache.rename_cached_resource_path(
                    self._resource_cache_conn,
                    old_path,
                    new_path,
                    folder=self.folder,
                )
            except Exception:
                pass

        self._clear_report_index_cache()
        self._store_report_entries(self.report, self.entries)
        self._store_persistent_browser_snapshot()
        self._apply_filters()
        if self.selected_entry is entry and new_key in self.selected_entry_keys:
            self._show_entry_detail(entry)
