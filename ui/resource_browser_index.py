from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_loading import _INDEX_PAGE_SIZE, _resource_browser_dict_item, _resource_browser_entry_from_item
from ui.resource_browser_models import ResourceBrowserEntry, _TREE_FILTER_ROLE


class ResourceBrowserIndexMixin:
    def _load_index_sidebars(self) -> None:
        if self._index_cache_conn is None:
            return
        roots = self._index_query_roots()
        if not roots:
            return
        try:
            self._category_counts = {
                "all": rb_cache.count_resource_index(self._index_cache_conn, roots=roots),
                "kk": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, game="kk"),
                "kks": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, game="kks"),
                "character": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, file_type="character"),
                "coordinate": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, file_type="coordinate"),
                "scene": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, file_type="scene"),
                "missing": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, missing_only=True),
                "available": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, available_only=True),
                "not_found": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, not_found_only=True),
            }
        except Exception:
            self._category_counts = {"all": self._index_total_count}
        try:
            if len(roots) <= 1:
                folder_paths, folder_counts = rb_cache.resource_index_folder_counts(self._index_cache_conn, root=roots[0])
                self._folder_paths_by_key = {str(key): Path(str(value)) for key, value in dict(folder_paths).items()}
                self._folder_counts_by_key = {str(key): int(value or 0) for key, value in dict(folder_counts).items()}
            else:
                paths_by_key: dict[str, Path] = {}
                counts_by_key: dict[str, int] = {}
                for root in roots:
                    root_path = Path(root).resolve(strict=False)
                    root_key = self._root_key(root_path)
                    folder_paths, folder_counts = rb_cache.resource_index_folder_counts(self._index_cache_conn, root=root_path)
                    for key, value in dict(folder_paths).items():
                        out_key = root_key if str(key) == "" else str(key)
                        paths_by_key[out_key] = Path(str(value))
                    for key, value in dict(folder_counts).items():
                        out_key = root_key if str(key) == "" else str(key)
                        counts_by_key[out_key] = int(value or 0)
                self._folder_paths_by_key = paths_by_key
                self._folder_counts_by_key = counts_by_key
        except Exception:
            first_root = roots[0] if roots else self.folder
            self._folder_paths_by_key = {"": Path(first_root)}
            self._folder_counts_by_key = {"": self._index_total_count}
        self._merge_manual_folder_paths()

    def _current_filter_data(self) -> tuple[str, object]:
        manual_filter = getattr(self, "_tag_entry_filter", None)
        if isinstance(manual_filter, tuple) and len(manual_filter) == 2:
            return str(manual_filter[0]), manual_filter[1]
        current = self.category_tree.currentIndex()
        filter_data = current.data(_TREE_FILTER_ROLE) if current.isValid() else ("category", "all")
        if not isinstance(filter_data, tuple) or len(filter_data) != 2:
            filter_data = ("category", "all")
        return str(filter_data[0]), str(filter_data[1] or "")

    def _index_query_for_current_filter(self) -> dict[str, object] | None:
        if not self._index_mode:
            return None
        filter_kind, filter_value = self._current_filter_data()
        if filter_kind == "tags":
            return None
        roots = self._index_query_roots()
        if not roots:
            return None
        query: dict[str, object] = {
            "search": self.search_line.text().strip() if hasattr(self, "search_line") else "",
            "limit": _INDEX_PAGE_SIZE,
            "offset": 0,
            "sort_key": str(getattr(self, "_sort_key", "name") or "name"),
            "sort_descending": bool(getattr(self, "_sort_descending", False)),
        }
        if len(roots) > 1:
            query["roots"] = roots
        elif roots:
            query["root"] = roots[0]
        if filter_kind == "category":
            key = str(filter_value or "all")
            if key in {"kk", "kks"}:
                query["game"] = key
            elif key in {"character", "coordinate", "scene"}:
                query["file_type"] = key
            elif key == "missing":
                query["missing_only"] = True
            elif key == "available":
                query["available_only"] = True
            elif key == "not_found":
                query["not_found_only"] = True
        elif filter_kind == "folder":
            query["folder"] = self._folder_path_from_key(str(filter_value or ""))
            query["folder_recursive"] = bool(getattr(self, "_folder_filter_recursive", False))
        elif filter_kind == "tag":
            query["tag"] = str(filter_value or "")
        elif filter_kind == "tag_group":
            query["tags_any"] = [
                str(tag or "").strip()
                for tag in list(filter_value or [])
                if str(tag or "").strip()
            ]
        elif filter_kind == "untagged":
            query["manual_untagged"] = True
        return query

    def _load_index_page(self, *, append: bool = False) -> bool:
        if not self._index_mode or self._index_cache_conn is None:
            return False
        query = self._index_query_for_current_filter()
        if query is None:
            return False
        if append:
            query["offset"] = self._index_loaded_count
        self._index_current_query = dict(query)
        try:
            page = rb_cache.query_resource_index_page(self._index_cache_conn, **query)
        except Exception:
            return False
        raw_items = list(page.get("items") or [])
        entries: list[ResourceBrowserEntry] = []
        stale_paths: list[str] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            entry = _resource_browser_entry_from_item(_resource_browser_dict_item(raw), self._resource_cache_conn)
            if entry is not None:
                entries.append(entry)
            else:
                path = str(raw.get("path", "") or "")
                if path:
                    stale_paths.append(path)
        if stale_paths:
            try:
                rb_cache.delete_resource_index_paths(self._index_cache_conn, stale_paths)
                self._index_pruned_stale_paths = True
                for root in self._index_query_roots():
                    try:
                        rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=root)
                    except Exception:
                        pass
                page = rb_cache.query_resource_index_page(self._index_cache_conn, **query)
                raw_items = list(page.get("items") or [])
                entries = []
                for raw in raw_items:
                    if not isinstance(raw, dict):
                        continue
                    entry = _resource_browser_entry_from_item(_resource_browser_dict_item(raw), self._resource_cache_conn)
                    if entry is not None:
                        entries.append(entry)
            except Exception:
                pass
        self._index_total_count = int(page.get("total", 0) or 0)
        if append:
            known = {_path_key(entry.path) for entry in self.filtered_entries}
            entries = [entry for entry in entries if _path_key(entry.path) not in known]
            self.filtered_entries.extend(entries)
            self.entries = list(self.filtered_entries)
        else:
            self.filtered_entries = entries
            self.entries = list(entries)
            self.selected_entry_keys.clear()
            self.selected_entry_order = []
            self.selection_anchor_key = ""
            self.selected_entry = None
        self._apply_tag_metadata_to_entries()
        self._index_loaded_count = len(self.filtered_entries)
        return True

    def _load_all_index_entries_for_selection(self) -> bool:
        if not self._index_mode or self._index_cache_conn is None:
            return False
        if self._index_loaded_count >= self._index_total_count:
            return False
        if self._index_loading_more:
            return False
        self._index_loading_more = True
        loaded_any = False
        try:
            try:
                previous_value = int(self.scroll.verticalScrollBar().value())
            except RuntimeError:
                previous_value = 0
            while self._index_loaded_count < self._index_total_count:
                previous_count = self._index_loaded_count
                if not self._load_index_page(append=True):
                    break
                if self._index_loaded_count <= previous_count:
                    break
                loaded_any = True
            if loaded_any:
                self.count_label.setText(f"\u663e\u793a {self._index_loaded_count} / {self._index_total_count} \u9879")
                self._rebuild_grid()
                if previous_value > 0:
                    QTimer.singleShot(0, lambda value=previous_value: self._restore_grid_scroll_value(value))
                    QTimer.singleShot(80, lambda value=previous_value: self._restore_grid_scroll_value(value))
        finally:
            self._index_loading_more = False
        return loaded_any

    def _maybe_load_more_index_entries(self) -> None:
        if not self._index_mode or self._index_loading_more:
            return
        if self._index_loaded_count >= self._index_total_count:
            return
        bar = self.scroll.verticalScrollBar()
        if bar.maximum() <= 0:
            return
        if bar.value() < max(0, bar.maximum() - self._grid_row_height * 8):
            return
        self._index_loading_more = True
        try:
            if self._load_index_page(append=True):
                previous_value = int(bar.value())
                self.count_label.setText(f"\u663e\u793a {self._index_loaded_count} / {self._index_total_count} \u9879")
                self._rebuild_grid()
                if previous_value > 0:
                    QTimer.singleShot(0, lambda value=previous_value: self._restore_grid_scroll_value(value))
        finally:
            self._index_loading_more = False


