# 卡片浏览器侧栏 mixin：管理目录树、标签筛选和计数刷新。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QModelIndex, QSignalBlocker
from PySide6.QtGui import QIcon, QStandardItem, QStandardItemModel

from ui.qt_lifecycle import qt_is_valid
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.auto_tags import (
    BUILTIN_PERSONALITY_GROUP_NAME,
    builtin_auto_tag_label,
)
from ui.resource_browser_v2.browser.models import (
    ResourceBrowserEntry,
    _TREE_BG_COLOR_ROLE,
    _TREE_COUNT_ROLE,
    _TREE_FAVORITE_ROLE,
    _TREE_FILTER_ROLE,
    _TREE_KIND_ROLE,
    _TREE_TEXT_COLOR_ROLE,
)


# 这个类块封装资源浏览器侧栏Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserSidebarMixin:
    # 这个函数块负责处理populatecategories，服务浏览器网格、侧栏或详情的当前运行路径。
    def _populate_categories(self) -> None:
        self._populate_categories_rebuilt()

    # 这个函数块负责处理populatecategoriesrebuilt，服务浏览器网格、侧栏或详情的当前运行路径。
    def _populate_categories_rebuilt(self) -> None:
        if not self._category_view_is_available():
            return
        current_filter = self._current_category_filter()
        expanded_filters = self._category_expanded_filters()
        blockers = self._prepare_category_model_reset()
        if blockers is None:
            return
        self._category_rebuild_in_progress = True
        try:
            root_item = self._replace_category_model()
            self._append_category_roots(root_item)
            self._append_folder_roots(root_item)
            self._restore_category_expanded_filters(expanded_filters)
            self._restore_category_filter(current_filter)
        except RuntimeError:
            return
        finally:
            self._category_rebuild_in_progress = False
            blockers.clear()

    # 这个函数块负责处理category视图is可用性，服务浏览器网格、侧栏或详情的当前运行路径。
    def _category_view_is_available(self) -> bool:
        if bool(getattr(self, "_managed_embed_removing", False)):
            return False
        try:
            return bool(qt_is_valid(self.category_tree) and qt_is_valid(self.category_model))
        except RuntimeError:
            return False

    # 这个函数块负责处理当前category筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _current_category_filter(self):
        try:
            current_index = self.category_tree.currentIndex() if hasattr(self, "category_tree") else QModelIndex()
            return current_index.data(_TREE_FILTER_ROLE) if current_index.isValid() else None
        except RuntimeError:
            return None

    # 这个函数块负责处理categoryexpanded筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _category_expanded_filters(self) -> set[tuple[str, str]]:
        expanded: set[tuple[str, str]] = set()
        try:
            model = self.category_model
            tree = self.category_tree
            root = model.invisibleRootItem()
            for row in range(root.rowCount()):
                self._collect_category_expanded_filters(root.child(row), tree, expanded)
        except RuntimeError:
            return expanded
        return expanded

    # 这个函数块负责处理collectcategoryexpanded筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _collect_category_expanded_filters(self, item: QStandardItem | None, tree, expanded: set[tuple[str, str]]) -> None:
        if item is None:
            return
        index = item.index()
        data = item.data(_TREE_FILTER_ROLE)
        if index.isValid() and tree.isExpanded(index) and isinstance(data, tuple) and len(data) == 2:
            expanded.add((str(data[0] or ""), str(data[1] or "")))
        for row in range(item.rowCount()):
            self._collect_category_expanded_filters(item.child(row), tree, expanded)

    # 这个函数块负责处理恢复categoryexpanded筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _restore_category_expanded_filters(self, expanded_filters: set[tuple[str, str]]) -> None:
        if not expanded_filters:
            return
        finder = getattr(self, "_find_tree_item", None)
        if not callable(finder):
            return
        try:
            for filter_data in expanded_filters:
                item = finder(filter_data)
                if item is not None:
                    self.category_tree.expand(item.index())
        except RuntimeError:
            return

    # 这个函数块负责处理preparecategorymodelreset，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责处理replacecategorymodel，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责处理appendcategoryroots，服务浏览器网格、侧栏或详情的当前运行路径。
    def _append_category_roots(self, root_item: QStandardItem) -> None:
        categories = [
            ("all", tr("card_browser.make_tag_manager_tree.text_778fc8f994")),
            ("kk", "KK"),
            ("kks", "KKS"),
            ("character", tr("card_browser.organize_current_manage_folder.text_5faece5e08")),
            ("coordinate", tr("card_browser.organize_current_manage_folder.text_65bef0dc74")),
            ("scene", tr("card_browser.organize_current_manage_folder.text_f02fb4430f")),
        ]
        for key, label in categories:
            root_item.appendRow(self._make_tree_item(label, self._count_for_category(key), ("category", key)))

        tag_item = self._make_tree_item(tr("card_browser.append_category_roots.text_4e02a991e1"), len(self._all_tags()), ("tags", "manage"))
        self._populate_tag_management_tree(tag_item)
        root_item.appendRow(tag_item)

        folder_section = self._make_tree_item(
            tr("card_browser.append_category_roots.text_1a841d6301", value1=len(self._folder_paths_by_key)),
            0,
            ("section", "folders"),
            selectable=False,
        )
        root_item.appendRow(folder_section)

    # 这个函数块负责处理append文件夹roots，服务浏览器网格、侧栏或详情的当前运行路径。
    def _append_folder_roots(self, root_item: QStandardItem) -> None:
        folder_roots = self._folder_tree_roots()
        if not folder_roots:
            folder_roots = [("", Path(self.folder) if self.folder else Path(tr("card_browser.show_folder_detail.text_46ecac2910")))]
        for folder_key, folder_path in folder_roots:
            folder_label = folder_path.name if str(folder_path) else tr("card_browser.show_folder_detail.text_46ecac2910")
            folder_root = self._make_tree_item(
                folder_label or tr("card_browser.show_folder_detail.text_46ecac2910"),
                self._folder_counts_by_key.get(folder_key, len(self.entries) if not folder_key else 0),
                ("folder", folder_key),
                icon=self._folder_icon,
            )
            root_item.appendRow(folder_root)
            self._populate_folder_tree(folder_root, folder_key)
            self.category_tree.expand(folder_root.index())

    # 这个函数块负责处理populate标签management树，服务浏览器网格、侧栏或详情的当前运行路径。
    def _populate_tag_management_tree(self, tag_item: QStandardItem) -> None:
        ensure_groups = getattr(self, "_ensure_builtin_tag_groups", None)
        if callable(ensure_groups):
            ensure_groups()
        all_tags = [
            str(tag or "").strip()
            for tag in list(self._all_tags() or [])
            if str(tag or "").strip()
        ]
        counts = self._tag_counts() if hasattr(self, "_tag_counts") else {}
        grouped_tags: set[str] = set()
        groups = self._normalized_tag_groups() if hasattr(self, "_normalized_tag_groups") else []
        for group in groups:
            name = str(group.get("name", "") or "").strip() if isinstance(group, dict) else ""
            if not name:
                continue
            visible_group_tags = [
                str(tag or "").strip()
                for tag in list(group.get("tags") or [])
                if str(tag or "").strip()
                and not self._tag_is_hidden_auto_noise(str(tag or "").strip())
            ]
            grouped_tags.update(visible_group_tags)
            display_name = (
                tr("card_browser.ensure_builtin_tag_groups.text_492e0da986")
                if name == BUILTIN_PERSONALITY_GROUP_NAME
                else name
            )
            group_item = self._make_tree_item(
                display_name,
                len(visible_group_tags),
                ("tag_group_manage", name),
            )
            group_item.setData("tag_group", _TREE_KIND_ROLE)
            for tag in visible_group_tags:
                group_item.appendRow(self._make_tag_tree_item(tag, int(counts.get(tag, 0) or 0)))
            tag_item.appendRow(group_item)

        for tag in all_tags:
            if tag in grouped_tags:
                continue
            tag_item.appendRow(self._make_tag_tree_item(tag, int(counts.get(tag, 0) or 0)))

    # 这个函数块负责创建标签树条目对象，集中处理默认值和兼容参数。
    def _make_tag_tree_item(self, tag: str, count: int) -> QStandardItem:
        item = self._make_tree_item(
            builtin_auto_tag_label(tag), int(count), ("tag", str(tag or ""))
        )
        item.setData("tag", _TREE_KIND_ROLE)
        return item

    # 这个函数块负责处理恢复category筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _restore_category_filter(self, current_filter) -> None:
        if isinstance(current_filter, tuple) and self._set_current_filter(current_filter):
            return
        first = self.category_model.index(0, 0)
        if first.isValid():
            self.category_tree.setCurrentIndex(first)

    # 这个函数块负责创建树条目对象，集中处理默认值和兼容参数。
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

    # 这个函数块负责应用文件夹mark到条目结果，把后台数据转换为当前 UI 状态。
    def _apply_folder_mark_to_item(self, item: QStandardItem, folder_key: str) -> None:
        try:
            folder = self._folder_path_from_key(folder_key)
        except Exception:
            folder = Path(folder_key)
        mark = self._folder_mark_for_path(folder)
        item.setData(bool(mark.get("favorite")), _TREE_FAVORITE_ROLE)
        item.setData(str(mark.get("text_color") or ""), _TREE_TEXT_COLOR_ROLE)
        item.setData(str(mark.get("bg_color") or ""), _TREE_BG_COLOR_ROLE)

    # 这个函数块负责处理文件夹筛选键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_filter_key(self, path: str | Path) -> str:
        return _path_key(path) if path else ""

    # 这个函数块负责处理文件夹标签文本用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责处理文件夹路径来源键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_path_from_key(self, folder_key: str) -> Path:
        if folder_key in self._folder_paths_by_key:
            return self._folder_paths_by_key[folder_key]
        return Path(self.folder) if not folder_key and self.folder else Path(folder_key)

    # 这个函数块负责处理文件夹树roots，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_tree_roots(self) -> list[tuple[str, Path]]:
        sync_roots = getattr(self, "_sync_index_root_order", None)
        if callable(sync_roots):
            sync_roots()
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

    # 这个函数块负责处理文件夹parent键，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责处理populate文件夹树，服务浏览器网格、侧栏或详情的当前运行路径。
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
            items_by_key[key] = item

    # 这个函数块负责处理find树条目，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责设置当前筛选状态，确保相关控件和缓存同步变化。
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

    # 这个函数块负责处理count用于category，服务浏览器网格、侧栏或详情的当前运行路径。
    def _count_for_category(self, key: str) -> int:
        return self._category_counts.get(key, 0)

    # 这个函数块负责处理条目incategory，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责处理条目in文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_in_folder(self, entry: ResourceBrowserEntry, folder_key: str) -> bool:
        if not folder_key:
            return True
        if bool(getattr(self, "_folder_filter_recursive", False)):
            try:
                folder = self._folder_path_from_key(folder_key).resolve(strict=False)
                parent = Path(entry.path).parent.resolve(strict=False)
                return parent == folder or folder in parent.parents
            except Exception:
                pass
        parent_key = _path_key(Path(entry.path).parent)
        return parent_key == folder_key

    # 这个函数块负责应用筛选结果，把后台数据转换为当前 UI 状态。
    def _apply_filters(self) -> None:
        if bool(getattr(self, "_managed_embed_removing", False)) or bool(getattr(self, "_category_rebuild_in_progress", False)):
            return
        if bool(getattr(self, "_duplicate_view_active", False)):
            apply_duplicate = getattr(self, "_apply_duplicate_view_filter", None)
            if callable(apply_duplicate):
                apply_duplicate()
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
            self._tag_manager_current_mode = "all"
            self._tag_manager_selected_group = ""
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
        if filter_kind == "tag_group_manage":
            self._tag_manager_current_mode = "group"
            self._tag_manager_selected_group = str(filter_value or "")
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
            self.library_label.setText(str(filter_value or tr("card_browser.setup_ui.text_ae0a7afece")))
        elif filter_kind == "tag_group":
            self.library_label.setText(tr("card_browser.make_tag_manager_group_header.text_1cd262d131"))
        elif filter_kind == "untagged":
            self.library_label.setText(tr("card_browser.apply_filters.text_b28f13ea3e"))
        elif getattr(self, "_index_mode", False) and len(getattr(self, "_index_roots", []) or []) > 1:
            self.library_label.setText(tr("card_browser.apply_filters.text_aa2f26d736"))
        else:
            self.library_label.setText(Path(self.folder).name if self.folder else tr("card_browser.setup_ui.text_d0389885b0"))
        if getattr(self, "_index_mode", False) and not getattr(self, "_stream_scan_active", False):
            if self._load_index_entries(reset_selection=True):
                if getattr(self, "_index_pruned_stale_paths", False):
                    self._index_pruned_stale_paths = False
                    self._load_index_sidebars()
                    self._populate_categories()
                self._sync_selection_to_filtered()
                index_count = max(0, int(getattr(self, "_index_total_count", 0) or 0))
                self.count_label.setText(tr("card_browser.folder_ops.refresh_optimistic_delete_view.text_ef89d81cfd", value1=index_count, value2=index_count))
                restore_anchor = getattr(self, "_filter_restore_anchor", None)
                if restore_anchor is not None:
                    self._filter_restore_anchor = None
                    self._rebuild_grid_preserving_anchor(restore_anchor)
                else:
                    self._reset_grid_scroll_on_rebuild = True
                    self._rebuild_grid()
                if filter_kind == "folder":
                    self._show_folder_detail(str(filter_value or ""), [])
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
            if hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(entry.path):
                continue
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
                item = getattr(entry, "item", None)
                haystack = " ".join([
                    entry.title,
                    entry.subtitle,
                    entry.path,
                    str(getattr(item, "name", "") or ""),
                    str(getattr(item, "nickname", "") or ""),
                    str(getattr(item, "personality", "") or ""),
                    str(getattr(item, "personality_name", "") or ""),
                    " ".join(tags),
                ]).lower()
                if search not in haystack:
                    continue
            out.append(entry)
        sorter = getattr(self, "_sort_entries", None)
        if callable(sorter):
            out = sorter(out)
        self.filtered_entries = out
        self._sync_selection_to_filtered()
        total_entries = len([
            entry for entry in self.entries
            if not (hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(entry.path))
        ])
        self.count_label.setText(tr("card_browser.folder_ops.refresh_optimistic_delete_view.text_ef89d81cfd", value1=len(out), value2=total_entries))
        restore_anchor = getattr(self, "_filter_restore_anchor", None)
        if restore_anchor is not None:
            self._filter_restore_anchor = None
            self._rebuild_grid_preserving_anchor(restore_anchor)
        else:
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
