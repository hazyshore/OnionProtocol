from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QModelIndex, QSignalBlocker
from PySide6.QtGui import QIcon, QStandardItem, QStandardItemModel

from ui.qt_lifecycle import qt_is_valid
from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_models import (
    ResourceBrowserEntry,
    _TREE_BG_COLOR_ROLE,
    _TREE_COUNT_ROLE,
    _TREE_FAVORITE_ROLE,
    _TREE_FILTER_ROLE,
    _TREE_KIND_ROLE,
    _TREE_TEXT_COLOR_ROLE,
)


class ResourceBrowserSidebarMixin:
    def _populate_categories(self) -> None:
        self._populate_categories_rebuilt()

    def _populate_categories_rebuilt(self) -> None:
        if not self._category_view_is_available():
            return
        current_filter = self._current_category_filter()
        blockers = self._prepare_category_model_reset()
        if blockers is None:
            return
        self._category_rebuild_in_progress = True
        try:
            root_item = self._replace_category_model()
            self._append_category_roots(root_item)
            self._append_folder_roots(root_item)
            self._restore_category_filter(current_filter)
        except RuntimeError:
            return
        finally:
            self._category_rebuild_in_progress = False
            blockers.clear()

    def _category_view_is_available(self) -> bool:
        if bool(getattr(self, "_managed_embed_removing", False)):
            return False
        try:
            return bool(qt_is_valid(self.category_tree) and qt_is_valid(self.category_model))
        except RuntimeError:
            return False

    def _current_category_filter(self):
        try:
            current_index = self.category_tree.currentIndex() if hasattr(self, "category_tree") else QModelIndex()
            return current_index.data(_TREE_FILTER_ROLE) if current_index.isValid() else None
        except RuntimeError:
            return None

    def _prepare_category_model_reset(self) -> list[QSignalBlocker] | None:
        blockers: list[QSignalBlocker] = []
        try:
            blockers.append(QSignalBlocker(self.category_tree))
            selection_model = self.category_tree.selectionModel()
            if selection_model is not None and qt_is_valid(selection_model):
                selection_blocker = QSignalBlocker(selection_model)
                selection_model.clear()
                del selection_blocker
            self.category_tree.setCurrentIndex(QModelIndex())
            return blockers
        except RuntimeError:
            blockers.clear()
            return None

    def _replace_category_model(self) -> QStandardItem:
        old_model = self.category_model
        self.category_model = QStandardItemModel(self)
        self.category_tree.setModel(self.category_model)
        selection_model = self.category_tree.selectionModel()
        if selection_model is not None:
            selection_model.currentChanged.connect(lambda *_: self._apply_filters())
        if old_model is not None and qt_is_valid(old_model):
            old_model.deleteLater()
        return self.category_model.invisibleRootItem()

    def _append_category_roots(self, root_item: QStandardItem) -> None:
        categories = [
            ("all", "\u5168\u90e8"),
            ("kk", "KK"),
            ("kks", "KKS"),
            ("character", "\u89d2\u8272\u5361"),
            ("coordinate", "\u670d\u88c5\u5361"),
            ("scene", "\u573a\u666f\u5361"),
            ("missing", "\u6709\u7f3a\u5931 Mod"),
            ("available", "\u4ed3\u5e93\u53ef\u8865 Mod"),
            ("not_found", "\u4ed3\u5e93\u672a\u627e\u5230 Mod"),
        ]
        for key, label in categories:
            root_item.appendRow(self._make_tree_item(label, self._count_for_category(key), ("category", key)))

        tag_item = self._make_tree_item("\u6807\u7b7e\u7ba1\u7406", len(self._all_tags()), ("tags", "manage"))
        root_item.appendRow(tag_item)

        folder_section = self._make_tree_item(
            f"\u6587\u4ef6\u5939 ({len(self._folder_paths_by_key)})",
            0,
            ("section", "folders"),
            selectable=False,
        )
        root_item.appendRow(folder_section)

    def _append_folder_roots(self, root_item: QStandardItem) -> None:
        folder_roots = self._folder_tree_roots()
        if not folder_roots:
            folder_roots = [("", Path(self.folder) if self.folder else Path("\u6587\u4ef6\u5939"))]
        for folder_key, folder_path in folder_roots:
            folder_label = folder_path.name if str(folder_path) else "\u6587\u4ef6\u5939"
            folder_root = self._make_tree_item(
                folder_label or "\u6587\u4ef6\u5939",
                self._folder_counts_by_key.get(folder_key, len(self.entries) if not folder_key else 0),
                ("folder", folder_key),
                icon=self._folder_icon,
            )
            root_item.appendRow(folder_root)
            self._populate_folder_tree(folder_root, folder_key)
            self.category_tree.expand(folder_root.index())

    def _restore_category_filter(self, current_filter) -> None:
        if isinstance(current_filter, tuple) and self._set_current_filter(current_filter):
            return
        first = self.category_model.index(0, 0)
        if first.isValid():
            self.category_tree.setCurrentIndex(first)

    def _make_tree_item(
        self,
        label: str,
        count: int,
        filter_data: tuple[str, str],
        *,
        icon: QIcon | None = None,
        selectable: bool = True,
    ) -> QStandardItem:
        item = QStandardItem(label)
        item.setEditable(False)
        item.setData(filter_data, _TREE_FILTER_ROLE)
        item.setData(int(count), _TREE_COUNT_ROLE)
        item.setData(filter_data[0], _TREE_KIND_ROLE)
        if not selectable:
            item.setSelectable(False)
            item.setEnabled(False)
            item.setData(None, _TREE_COUNT_ROLE)
        if icon is not None:
            item.setIcon(icon)
        if filter_data[0] == "folder":
            self._apply_folder_mark_to_item(item, str(filter_data[1] or ""))
        return item

    def _apply_folder_mark_to_item(self, item: QStandardItem, folder_key: str) -> None:
        try:
            folder = self._folder_path_from_key(folder_key)
        except Exception:
            folder = Path(folder_key)
        mark = self._folder_mark_for_path(folder)
        item.setData(bool(mark.get("favorite")), _TREE_FAVORITE_ROLE)
        item.setData(str(mark.get("text_color") or ""), _TREE_TEXT_COLOR_ROLE)
        item.setData(str(mark.get("bg_color") or ""), _TREE_BG_COLOR_ROLE)

    def _folder_filter_key(self, path: str | Path) -> str:
        return _path_key(path) if path else ""

    def _folder_label_for_path(self, path: Path) -> str:
        if self.folder:
            try:
                rel = path.resolve(strict=False).relative_to(Path(self.folder).resolve(strict=False))
                if str(rel) in {"", "."}:
                    return Path(self.folder).name or str(path)
                return rel.name
            except Exception:
                pass
        return path.name or str(path)

    def _folder_path_from_key(self, folder_key: str) -> Path:
        if folder_key in self._folder_paths_by_key:
            return self._folder_paths_by_key[folder_key]
        return Path(self.folder) if not folder_key and self.folder else Path(folder_key)

    def _folder_tree_roots(self) -> list[tuple[str, Path]]:
        roots: list[tuple[str, Path]] = []
        index_roots = [
            str(root or "").strip()
            for root in list(getattr(self, "_index_roots", []) or [])
            if str(root or "").strip()
        ]
        if len(index_roots) > 1:
            seen: set[str] = set()
            for root in index_roots:
                path = Path(root)
                key = self._folder_filter_key(path)
                if key and key not in seen:
                    seen.add(key)
                    roots.append((key, path))
            return roots
        if "" in self._folder_paths_by_key:
            return [("", self._folder_paths_by_key[""])]
        if self.folder:
            return [("", Path(self.folder))]
        return []

    def _folder_parent_key(self, path: Path) -> str:
        for root_key, root_path in self._folder_tree_roots():
            root = root_path.resolve(strict=False)
            current = path.resolve(strict=False)
            if current == root:
                return root_key
            try:
                if root in current.parents:
                    parent = current.parent
                    return root_key if parent == root else self._folder_filter_key(parent)
            except Exception:
                pass
        return self._folder_filter_key(path.parent)

    def _populate_folder_tree(self, root_item: QStandardItem, root_key: str = "") -> None:
        root_path = self._folder_path_from_key(root_key) if root_key else self._folder_path_from_key("")
        items_by_key: dict[str, QStandardItem] = {root_key: root_item}
        folder_items = [
            (key, folder)
            for key, folder in self._folder_paths_by_key.items()
            if key and key != root_key
        ]
        for key, folder in sorted(folder_items, key=lambda pair: str(pair[1]).lower()):
            try:
                resolved = folder.resolve(strict=False)
                resolved_root = root_path.resolve(strict=False)
                if resolved != resolved_root and resolved_root not in resolved.parents:
                    continue
            except Exception:
                pass
            count = self._folder_counts_by_key.get(key, 0)
            parent_key = self._folder_parent_key(folder)
            parent_item = items_by_key.get(parent_key, root_item)
            item = self._make_tree_item(
                self._folder_label_for_path(folder),
                count,
                ("folder", key),
                icon=self._folder_icon,
            )
            parent_item.appendRow(item)
            if parent_item is root_item:
                self.category_tree.expand(item.index())
            items_by_key[key] = item

    def _find_tree_item(self, filter_data: tuple[str, str], parent: QStandardItem | None = None) -> QStandardItem | None:
        parent = parent or self.category_model.invisibleRootItem()
        for row in range(parent.rowCount()):
            item = parent.child(row)
            if item is None:
                continue
            if item.data(_TREE_FILTER_ROLE) == filter_data:
                return item
            child = self._find_tree_item(filter_data, item)
            if child is not None:
                return child
        return None

    def _set_current_filter(self, filter_data: tuple[str, str]) -> bool:
        if bool(getattr(self, "_managed_embed_removing", False)):
            return False
        item = self._find_tree_item(filter_data)
        if item is None:
            return False
        try:
            self.category_tree.setCurrentIndex(item.index())
            self.category_tree.scrollTo(item.index())
        except RuntimeError:
            return False
        return True

    def _count_for_category(self, key: str) -> int:
        return self._category_counts.get(key, 0)

    def _entry_in_category(self, entry: ResourceBrowserEntry, key: str) -> bool:
        if key == "all":
            return True
        if key in {"kk", "kks"}:
            return entry.game == key
        if key in {"character", "coordinate", "scene"}:
            return entry.file_type == key
        if key == "missing":
            return entry.missing_count > 0
        if key == "available":
            return entry.available_count > 0
        if key == "not_found":
            return entry.not_found_count > 0
        return True

    def _entry_in_folder(self, entry: ResourceBrowserEntry, folder_key: str) -> bool:
        if not folder_key:
            return True
        parent_key = _path_key(Path(entry.path).parent)
        return parent_key == folder_key or parent_key.startswith(folder_key + "/")

    def _apply_filters(self) -> None:
        if bool(getattr(self, "_managed_embed_removing", False)) or bool(getattr(self, "_category_rebuild_in_progress", False)):
            return
        try:
            current = self.category_tree.currentIndex()
        except RuntimeError:
            return
        manual_filter = getattr(self, "_tag_entry_filter", None)
        if manual_filter is not None and current.isValid():
            self._tag_entry_filter = None
            manual_filter = None
        if isinstance(manual_filter, tuple) and len(manual_filter) == 2:
            filter_kind, filter_value = manual_filter
        else:
            filter_data = current.data(_TREE_FILTER_ROLE) if current.isValid() else ("category", "all")
            if not isinstance(filter_data, tuple) or len(filter_data) != 2:
                filter_data = ("category", "all")
            filter_kind, filter_value = filter_data
        if bool(getattr(self, "_stream_scan_view_dirty", False)) and filter_kind in {"category", "folder"}:
            refresh_stream_sidebar = getattr(self, "_refresh_stream_scan_sidebar_passive", None)
            if callable(refresh_stream_sidebar):
                refresh_stream_sidebar((str(filter_kind), str(filter_value or "")))
                try:
                    current = self.category_tree.currentIndex()
                except RuntimeError:
                    return
        if filter_kind == "tags":
            self.filtered_entries = []
            self.selected_entry = None
            self.selected_entry_keys.clear()
            self.selected_entry_order = []
            self.selection_anchor_key = ""
            if hasattr(self, "_update_action_toolbar_state"):
                self._update_action_toolbar_state()
            self._show_tag_management()
            owner = getattr(self, "owner_window", None)
            sync = getattr(owner, "_sync_card_browser_title_toolbar", None)
            if callable(sync):
                sync()
            update_watcher = getattr(self, "_update_folder_watcher", None)
            if callable(update_watcher):
                update_watcher()
            return
        self._set_tag_management_visible(False)
        if filter_kind == "tag":
            self.library_label.setText(str(filter_value or "\u6807\u7b7e"))
        elif filter_kind == "tag_group":
            self.library_label.setText("\u6807\u7b7e\u7fa4\u7ec4")
        elif filter_kind == "untagged":
            self.library_label.setText("\u672a\u5206\u7c7b")
        elif getattr(self, "_index_mode", False) and len(getattr(self, "_index_roots", []) or []) > 1:
            self.library_label.setText("\u591a\u4e2a\u6587\u4ef6\u5939")
        else:
            self.library_label.setText(Path(self.folder).name if self.folder else "\u5f53\u524d\u626b\u63cf\u7ed3\u679c")
        if getattr(self, "_index_mode", False) and not getattr(self, "_stream_scan_active", False):
            if self._load_index_page(append=False):
                if getattr(self, "_index_pruned_stale_paths", False):
                    self._index_pruned_stale_paths = False
                    self._load_index_sidebars()
                    self._populate_categories()
                self._sync_selection_to_filtered()
                self.count_label.setText(f"\u663e\u793a {len(self.filtered_entries)} / {getattr(self, '_index_total_count', len(self.filtered_entries))} \u9879")
                self._reset_grid_scroll_on_rebuild = True
                self._rebuild_grid()
                if filter_kind == "folder":
                    self._show_folder_detail(str(filter_value or ""), self.filtered_entries)
                elif self.selected_entry is None:
                    self._show_empty_detail()
                owner = getattr(self, "owner_window", None)
                sync = getattr(owner, "_sync_card_browser_title_toolbar", None)
                if callable(sync):
                    sync()
                update_watcher = getattr(self, "_update_folder_watcher", None)
                if callable(update_watcher):
                    update_watcher()
                return
        search = self.search_line.text().strip().lower() if hasattr(self, "search_line") else ""
        out: list[ResourceBrowserEntry] = []
        for entry in self.entries:
            if filter_kind == "category":
                if not self._entry_in_category(entry, str(filter_value)):
                    continue
            elif filter_kind == "folder":
                if not self._entry_in_folder(entry, str(filter_value or "")):
                    continue
            elif filter_kind == "tag":
                tags = self._entry_all_tags(entry) if hasattr(self, "_entry_all_tags") else list(entry.tags or [])
                if str(filter_value or "") not in tags:
                    continue
            elif filter_kind == "tag_group":
                tags = self._entry_all_tags(entry) if hasattr(self, "_entry_all_tags") else list(entry.tags or [])
                group_tags = {
                    str(tag or "").strip()
                    for tag in list(filter_value or [])
                    if str(tag or "").strip()
                }
                if not group_tags or not group_tags.intersection(tags):
                    continue
            elif filter_kind == "untagged":
                tags = self._entry_manual_tags(entry) if hasattr(self, "_entry_manual_tags") else list(entry.tags or [])
                if tags:
                    continue
            if search:
                tags = self._entry_all_tags(entry) if hasattr(self, "_entry_all_tags") else list(entry.tags or [])
                haystack = " ".join([
                    entry.title,
                    entry.subtitle,
                    entry.path,
                    " ".join(tags),
                ]).lower()
                if search not in haystack:
                    continue
            out.append(entry)
        self.filtered_entries = out
        self._sync_selection_to_filtered()
        self.count_label.setText(f"\u663e\u793a {len(out)} / {len(self.entries)} \u9879")
        self._reset_grid_scroll_on_rebuild = True
        self._rebuild_grid()
        if filter_kind == "folder":
            self._show_folder_detail(str(filter_value or ""), out)
        elif self.selected_entry is None:
            self._show_empty_detail()
        owner = getattr(self, "owner_window", None)
        sync = getattr(owner, "_sync_card_browser_title_toolbar", None)
        if callable(sync):
            sync()
        update_watcher = getattr(self, "_update_folder_watcher", None)
        if callable(update_watcher):
            update_watcher()
