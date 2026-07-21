# 卡片浏览器选择 mixin：处理单选、Ctrl 多选、Shift 范围和全选。
from __future__ import annotations


from app.i18n import tr
from PySide6.QtCore import Qt

from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


# 这个类块封装资源浏览器选择Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserSelectionMixin:
    # 这个函数块负责判断选择逻辑是否可使用索引窗口，避免流式扫描临时内存网格误走索引行格式。
    def _selection_uses_index_grid(self) -> bool:
        index_grid_enabled = getattr(self, "_index_virtual_grid_enabled", None)
        if callable(index_grid_enabled):
            try:
                return bool(index_grid_enabled())
            except Exception:
                return False
        return bool(getattr(self, "_index_mode", False)) and not bool(getattr(self, "_duplicate_view_active", False))

    # 这个函数块负责处理toggle文件夹筛选recursive，服务浏览器网格、侧栏或详情的当前运行路径。
    def _toggle_folder_filter_recursive(self, checked: bool | None = None) -> None:
        self._folder_filter_recursive = bool(checked) if checked is not None else not bool(getattr(self, "_folder_filter_recursive", False))
        self._update_folder_filter_recursive_button()
        self._apply_filters()

    # 这个函数块负责更新文件夹筛选recursive按钮状态，避免调用方直接改多个控件。
    def _update_folder_filter_recursive_button(self) -> None:
        button = getattr(self, "resource_btn_folder_recursive", None)
        if button is None:
            return
        enabled = bool(getattr(self, "_folder_filter_recursive", False))
        button.setChecked(enabled)
        button.setToolTip(
            tr("card_browser.update_folder_filter_recursive_button.text_a93495fef3")
            if enabled
            else tr("card_browser.update_folder_filter_recursive_button.text_2c701c4908")
        )

    # 这个函数块负责处理togglemultiselectmode，服务浏览器网格、侧栏或详情的当前运行路径。
    def _toggle_multi_select_mode(self, checked: bool | None = None) -> None:
        self._multi_select_mode = bool(checked) if checked is not None else not bool(getattr(self, "_multi_select_mode", False))
        self._update_multi_select_button()

    # 这个函数块负责更新multiselect按钮状态，避免调用方直接改多个控件。
    def _update_multi_select_button(self) -> None:
        button = getattr(self, "resource_btn_multi_select", None)
        if button is None:
            return
        enabled = bool(getattr(self, "_multi_select_mode", False))
        button.setChecked(enabled)
        button.setText(tr("card_browser.update_multi_select_button.text_c194fdd677") if enabled else tr("card_browser.setup_ui.text_83c68005f4"))
        button.setToolTip(tr("card_browser.update_multi_select_button.text_add644d55e") if enabled else tr("card_browser.update_multi_select_button.text_fb5dc2fb0a"))

    # 这个函数块负责选择按路径目标，统一维护选择集合和视觉状态。
    def _select_by_path(self, path: str) -> None:
        key = _path_key(path)
        if self._selection_uses_index_grid():
            entry = self._index_window_entry_by_key(key)
            if entry is not None:
                self._select_entry(entry)
                self._scroll_to_entry(entry)
                return
        source_entries = self.filtered_entries if bool(getattr(self, "_duplicate_view_active", False)) else self.entries
        for entry in source_entries:
            if _path_key(entry.path) == key:
                self._select_entry(entry)
                self._scroll_to_entry(entry)
                return

    # 这个函数块负责处理滚动到条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _scroll_to_entry(self, entry: ResourceBrowserEntry) -> None:
        uses_index_grid = self._selection_uses_index_grid()
        if uses_index_grid:
            scroll_for_key = getattr(self, "_index_grid_scroll_value_for_key", None)
            if callable(scroll_for_key):
                value = scroll_for_key(_path_key(entry.path))
                if value is not None:
                    self.scroll.verticalScrollBar().setValue(max(0, int(value)))
                    self._render_visible_grid(force=True)
                    return
        row_index = self._grid_row_by_key.get(_path_key(entry.path))
        if row_index is None and uses_index_grid:
            row_for_key = getattr(self, "_index_grid_row_for_key", None)
            if callable(row_for_key):
                row_index = row_for_key(_path_key(entry.path))
            if row_index is None:
                index = self._index_window_index_for_key(_path_key(entry.path))
                columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
                if index is not None:
                    row_index = int(index) // columns
        if row_index is None or self._grid_row_height <= 0:
            return
        self.scroll.verticalScrollBar().setValue(max(0, row_index * self._grid_row_height))
        self._render_visible_grid(force=True)

    # 这个函数块负责处理条目按键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_by_key(self, key: str) -> ResourceBrowserEntry | None:
        if self._selection_uses_index_grid():
            return self._index_window_entry_by_key(key)
        source_entries = self.filtered_entries if bool(getattr(self, "_duplicate_view_active", False)) else self.entries
        for entry in source_entries:
            if _path_key(entry.path) == key:
                return entry
        return None

    # 这个函数块负责处理filtered键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _filtered_keys(self) -> list[str]:
        if self._selection_uses_index_grid():
            return self._index_window_keys()
        return [_path_key(entry.path) for entry in self.filtered_entries]

    # 这个函数块负责处理visualorder键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _visual_order_keys(self) -> list[str]:
        if self._selection_uses_index_grid():
            visible_keys = getattr(self, "_index_grid_visible_keys", None)
            if callable(visible_keys):
                keys = visible_keys()
                if keys:
                    return keys
            columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
            start = max(0, int(getattr(self, "_grid_visible_start", 0) or 0) * columns)
            count = max(0, int(getattr(self, "_grid_visible_end", 0) or 0) * columns - start)
            keys = self._index_window_key_range(start, count)
            return keys or self._filtered_keys()
        keys: list[str] = []
        for row, _spacing in self._grid_rows:
            for entry, _thumb_size in row:
                key = _path_key(entry.path)
                if key:
                    keys.append(key)
        return keys or self._filtered_keys()

    # 这个函数块负责处理已选条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _selected_entries(self) -> list[ResourceBrowserEntry]:
        selected = set(self.selected_entry_keys)
        if self._selection_uses_index_grid():
            ordered = [key for key in self.selected_entry_order if key in selected]
            missing = [key for key in selected if key not in set(ordered)]
            return self._index_window_entries_by_keys([*ordered, *missing])
        visible_by_key = {_path_key(entry.path): entry for entry in self.filtered_entries}
        entries: list[ResourceBrowserEntry] = []
        seen: set[str] = set()
        for key in self.selected_entry_order:
            entry = visible_by_key.get(key)
            if key in selected and entry is not None:
                entries.append(entry)
                seen.add(key)
        for entry in self.filtered_entries:
            key = _path_key(entry.path)
            if key in selected and key not in seen:
                entries.append(entry)
        return entries

    # 这个函数块负责同步选择到filtered状态，保持浏览器视图和索引缓存一致。
    def _sync_selection_to_filtered(self) -> None:
        if getattr(self, "_index_mode", False) and not self.selected_entry_keys:
            self.selected_entry_order = []
            self.selection_anchor_key = ""
            self.selected_entry = None
            return
        visible_keys = set(self._filtered_keys())
        if visible_keys:
            self.selected_entry_keys.intersection_update(visible_keys)
            self.selected_entry_order = [key for key in self.selected_entry_order if key in visible_keys]
        else:
            self.selected_entry_keys.clear()
            self.selected_entry_order = []
        if self.selection_anchor_key not in self.selected_entry_keys:
            self.selection_anchor_key = next(iter(self.selected_entry_keys), "")
        if self.selected_entry is not None and _path_key(self.selected_entry.path) not in self.selected_entry_keys:
            entries = self._selected_entries()
            self.selected_entry = entries[-1] if entries else None

    # 这个函数块负责更新可见卡片选择状态，避免调用方直接改多个控件。
    def _update_visible_card_selection(self) -> None:
        selected = set(self.selected_entry_keys)
        for card in self.cards:
            card.set_selected(_path_key(card.entry.path) in selected)
        host = getattr(self, "grid_host", None)
        if callable(getattr(host, "update", None)):
            host.update()

    # 这个函数块负责设置已选键状态，确保相关控件和缓存同步变化。
    def _set_selected_keys(
        self,
        keys: set[str],
        *,
        current_entry: ResourceBrowserEntry | None = None,
        order_hint: list[str] | tuple[str, ...] | None = None,
        preserve_existing_order: bool = True,
    ) -> None:
        previous_order = [key for key in self.selected_entry_order if key in keys] if preserve_existing_order else []
        previous_known = set(previous_order)
        visual_order = list(order_hint) if order_hint is not None else self._visual_order_keys()
        for key in visual_order:
            if key in keys and key not in previous_known:
                previous_order.append(key)
                previous_known.add(key)
        if current_entry is not None:
            current_key = _path_key(current_entry.path)
            if current_key in keys:
                previous_order = [key for key in previous_order if key != current_key]
                previous_order.append(current_key)
        self.selected_entry_keys = set(keys)
        self.selected_entry_order = previous_order
        if current_entry is not None:
            self.selected_entry = current_entry
        elif self.selected_entry is not None and _path_key(self.selected_entry.path) not in self.selected_entry_keys:
            entries = self._selected_entries()
            self.selected_entry = entries[-1] if entries else None
        self._update_visible_card_selection()

    # 这个函数块负责处理range选择键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _range_selection_keys(self, anchor_key: str, current_key: str) -> list[str]:
        if self._selection_uses_index_grid():
            index_for_key = getattr(self, "_index_window_index_for_key", None)
            key_range = getattr(self, "_index_window_key_range", None)
            if callable(index_for_key) and callable(key_range):
                anchor_index = index_for_key(anchor_key)
                current_index = index_for_key(current_key)
                if anchor_index is not None and current_index is not None:
                    lo, hi = sorted((int(anchor_index), int(current_index)))
                    keys = [
                        _path_key(key)
                        for key in key_range(lo, hi - lo + 1)
                        if str(key or "").strip()
                    ]
                    if current_key in keys:
                        return keys

        keys = self._visual_order_keys()
        anchor = anchor_key if anchor_key in keys else current_key
        try:
            start = keys.index(anchor)
            end = keys.index(current_key)
        except ValueError:
            return [current_key]
        lo, hi = sorted((start, end))
        return keys[lo:hi + 1]

    # 这个函数块负责处理handle卡片clicked，服务浏览器网格、侧栏或详情的当前运行路径。
    def _handle_card_clicked(self, entry: ResourceBrowserEntry, modifiers) -> None:
        key = _path_key(entry.path)
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        multi_select_click = bool(getattr(self, "_multi_select_mode", False)) and not ctrl and not shift

        if shift:
            range_keys = self._range_selection_keys(self.selection_anchor_key or key, key)
            selected = set(range_keys)
            if ctrl:
                selected |= self.selected_entry_keys
            self._set_selected_keys(
                selected,
                current_entry=entry,
                order_hint=range_keys,
                preserve_existing_order=ctrl,
            )
        elif ctrl or multi_select_click:
            selected = set(self.selected_entry_keys)
            if key in selected:
                selected.remove(key)
                self.selected_entry_order = [item for item in self.selected_entry_order if item != key]
            else:
                selected.add(key)
            self._set_selected_keys(selected, current_entry=entry if key in selected else None)
            if key in selected:
                self.selection_anchor_key = key
        else:
            self.selection_anchor_key = key
            self._set_selected_keys({key}, current_entry=entry)

        schedule_detail = getattr(self, "_schedule_current_selection_detail", None)
        if callable(schedule_detail):
            schedule_detail()
        else:
            self._show_current_selection_detail()

    # 这个函数块负责选择allfiltered条目目标，统一维护选择集合和视觉状态。
    def _select_all_filtered_entries(self) -> None:
        load_all = getattr(self, "_load_all_index_entries_for_selection", None)
        if self._selection_uses_index_grid() and callable(load_all):
            load_all()
        if self._selection_uses_index_grid():
            keys = set(self._filtered_keys())
            if not keys:
                self._set_selected_keys(set())
                self._show_empty_detail()
                return
            current = self.selected_entry if self.selected_entry is not None and _path_key(self.selected_entry.path) in keys else None
            if current is None:
                current_key = next(iter(keys), "")
                current = self._entry_by_key(current_key)
            if current is not None:
                self.selection_anchor_key = _path_key(current.path)
            self._set_selected_keys(keys, current_entry=current)
            self._show_current_selection_detail()
            return
        if not self.filtered_entries:
            self._set_selected_keys(set())
            self._show_empty_detail()
            return
        keys = set(self._filtered_keys())
        current = self.selected_entry if self.selected_entry is not None and _path_key(self.selected_entry.path) in keys else self.filtered_entries[0]
        self.selection_anchor_key = _path_key(current.path)
        self._set_selected_keys(keys, current_entry=current)
        self._show_current_selection_detail()
