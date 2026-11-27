# 卡片浏览器动作 mixin：维护选择文件后的右键菜单和用户命令入口。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.index_window import ResourceIndexWindow
from ui.resource_browser_v2.browser.loading import _REPORT_ENTRIES_CACHE
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


# 这个类块封装资源浏览器动作Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserActionsMixin:

    # 这个函数块负责处理已选动作条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _selected_action_entries(self) -> list[ResourceBrowserEntry]:
        entries = self._selected_entries()
        if not entries and self.selected_entry is not None:
            entries = [self.selected_entry]
        return entries

    # 这个函数块负责处理已选动作路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _selected_action_paths(self) -> list[str]:
        paths: list[str] = []
        seen: set[str] = set()
        for entry in self._selected_action_entries():
            path = str(getattr(entry, "path", "") or "")
            key = _path_key(path)
            if path and key not in seen:
                seen.add(key)
                paths.append(path)
        return paths

    # 这个函数块负责处理已选索引路径元数据，服务浏览器网格、侧栏或详情的当前运行路径。
    def _selected_index_path_metadata(self) -> tuple[list[str], dict[str, dict[str, object]]]:
        window = getattr(self, "_resource_index_window", None)
        if not getattr(self, "_index_mode", False) or not isinstance(window, ResourceIndexWindow):
            return [], {}
        selected = {_path_key(key) for key in getattr(self, "selected_entry_keys", set()) if str(key or "").strip()}
        if not selected and self.selected_entry is not None:
            selected = {_path_key(getattr(self.selected_entry, "path", ""))}
        selected.discard("")
        if not selected:
            return [], {}
        ordered = [
            _path_key(key)
            for key in list(getattr(self, "selected_entry_order", []) or [])
            if _path_key(key) in selected
        ]
        rows = window.path_metadata_for_keys(selected, ordered_keys=ordered)
        paths: list[str] = []
        metadata_by_path: dict[str, dict[str, object]] = {}
        seen_paths: set[str] = set()
        for row in rows:
            path = str(row.get("path") or "")
            key = _path_key(path)
            if not path or key in seen_paths:
                continue
            seen_paths.add(key)
            paths.append(path)
            metadata = {
                "game": str(row.get("game") or "").strip().lower(),
                "file_type": str(row.get("file_type") or "").strip().lower(),
            }
            path_text = str(Path(path))
            metadata_by_path[path_text] = metadata
            metadata_by_path[path_text.lower()] = metadata
            metadata_by_path[Path(path_text).name] = metadata
        return paths, metadata_by_path

    # 这个函数块负责处理已选动作路径元数据，服务浏览器网格、侧栏或详情的当前运行路径。
    def _selected_action_path_metadata(self) -> tuple[list[str], dict[str, dict[str, object]], bool]:
        if getattr(self, "_index_mode", False) and not bool(getattr(self, "_duplicate_view_active", False)):
            paths, metadata = self._selected_index_path_metadata()
            if paths:
                return paths, metadata, True
        entries = self._selected_action_entries()
        if not entries:
            return [], {}, False
        paths = [entry.path for entry in entries]
        card_metadata: dict[str, dict[str, object]] = {}
        for entry in entries:
            metadata = {
                "game": str(getattr(entry, "game", "") or "").strip().lower(),
                "file_type": str(getattr(entry, "file_type", "") or "").strip().lower(),
            }
            path = str(Path(entry.path))
            card_metadata[path] = metadata
            card_metadata[path.lower()] = metadata
            card_metadata[Path(path).name] = metadata
        return paths, card_metadata, False

    # 这个函数块负责更新动作工具栏状态状态，避免调用方直接改多个控件。
    def _update_action_toolbar_state(self) -> None:
        if getattr(self, "_index_mode", False):
            count = len(getattr(self, "selected_entry_keys", set()) or set())
            if count <= 0 and self.selected_entry is not None:
                count = 1
            selected_entries = self._selected_action_entries() if count <= 200 else []
        else:
            selected_entries = self._selected_action_entries()
            count = len([
                entry for entry in selected_entries
                if str(getattr(entry, "path", "") or "").strip()
            ])
        all_character_selection = bool(selected_entries) and all(
            str(getattr(entry, "file_type", "") or "").strip().lower() == "character"
            for entry in selected_entries
        )
        for button in (
            getattr(self, "resource_btn_clear", None),
            getattr(self, "resource_btn_import", None),
        ):
            if button is not None:
                button.setEnabled(count > 0)
        single = count == 1 and self.selected_entry is not None
        file_type = str(getattr(self.selected_entry, "file_type", "") or "").strip().lower() if single else ""
        is_scene = file_type == "scene"
        is_character = file_type == "character"
        share_button = getattr(self, "detail_btn_share", None)
        scene_button = getattr(self, "detail_btn_scene", None)
        mod_queue_button = getattr(self, "detail_btn_mod_queue", None)
        plugin_queue_button = getattr(self, "detail_btn_plugin_queue", None)
        editor_queue_button = getattr(self, "detail_btn_editor_queue", None)
        selection_panel = getattr(self, "detail_selection_actions", None)
        selection_layout = getattr(self, "detail_selection_action_layout", None)
        if selection_panel is not None:
            selection_panel.setVisible(count > 0)
        if share_button is not None:
            share_button.setVisible(count > 0)
            share_button.setEnabled(count > 0)
        if editor_queue_button is not None:
            editor_queue_button.setVisible(all_character_selection)
            editor_queue_button.setEnabled(all_character_selection)
        if mod_queue_button is not None:
            mod_queue_button.setVisible(count > 0)
            mod_queue_button.setEnabled(count > 0)
        if plugin_queue_button is not None:
            plugin_queue_button.setVisible(count > 0)
            plugin_queue_button.setEnabled(count > 0)
        single_panel = getattr(self, "detail_single_actions", None)
        if single_panel is not None:
            single_panel.setVisible(single and not is_scene)
        for button_name in ("detail_btn_info",):
            button = getattr(self, button_name, None)
            if button is not None:
                button.setVisible(single and not is_scene)
        edit_button = getattr(self, "detail_btn_edit", None)
        if edit_button is not None:
            edit_button.setVisible(single and is_character)
            edit_button.setEnabled(single and is_character)
        if scene_button is not None:
            scene_button.setVisible(single and is_scene)
            scene_button.setEnabled(single and is_scene)
        if selection_layout is not None:
            if is_scene:
                self._arrange_detail_action_buttons(selection_layout, [scene_button, share_button, mod_queue_button, plugin_queue_button])
            elif single and not is_character:
                self._arrange_detail_action_buttons(selection_layout, [mod_queue_button, plugin_queue_button, share_button, editor_queue_button])
            else:
                self._arrange_detail_action_buttons(selection_layout, [share_button, editor_queue_button, mod_queue_button, plugin_queue_button])
        single_layout = getattr(self, "detail_single_action_layout", None)
        if single_layout is not None:
            self._arrange_detail_action_buttons(
                single_layout,
                [
                    getattr(self, "detail_btn_info", None),
                    edit_button,
                ],
            )
        single_grid = getattr(self, "detail_single_action_grid", None)
        if single_grid is not None:
            self._arrange_single_detail_action_buttons(
                single_grid,
                [
                    getattr(self, "detail_btn_info", None),
                    edit_button,
                ],
            )

    # 这个函数块负责处理arrange详情动作按钮，服务浏览器网格、侧栏或详情的当前运行路径。
    def _arrange_detail_action_buttons(self, layout, buttons: list[object]) -> None:
        for button in buttons:
            if button is None:
                continue
            layout.removeWidget(button)
        for button in buttons:
            if button is not None:
                layout.addWidget(button)
        layout.invalidate()

    # 这个函数块负责处理arrangesingle详情动作按钮，服务浏览器网格、侧栏或详情的当前运行路径。
    def _arrange_single_detail_action_buttons(self, grid, buttons: list[object]) -> None:
        visible_buttons = [
            button for button in buttons
            if button is not None and button.isVisible()
        ]
        for button in buttons:
            if button is not None:
                grid.removeWidget(button)
        for index, button in enumerate(visible_buttons):
            row = index // 2
            column = index % 2
            is_last_wide = column == 0 and index == len(visible_buttons) - 1 and len(visible_buttons) > 1
            if is_last_wide:
                grid.addWidget(button, row, 0, 1, 2)
            else:
                grid.addWidget(button, row, column)
        grid.invalidate()

    # 这个函数块负责清理资源选择状态，避免旧数据影响下一次渲染。
    def _clear_resource_selection(self) -> None:
        self.selected_entry = None
        self.selected_entry_keys.clear()
        self.selected_entry_order = []
        self.selection_anchor_key = ""
        self._update_visible_card_selection()
        self._show_empty_detail()

    # 这个函数块负责执行owner卡片动作动作，集中处理选择来源和刷新收尾。
    def _run_owner_card_action(self, callback_name: str) -> None:
        paths = self._selected_action_paths()
        if not paths:
            QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.run_owner_card_action.text_558e478480"))
            return
        try:
            should_refresh = self._action_host.run_action(callback_name, paths)
        except Exception as exc:
            QMessageBox.warning(self, tr("card_browser.folder_ops.copy_folder_to_clipboard.text_09e424b5e8"), str(exc))
            return
        if should_refresh:
            self._refresh_after_owner_action(paths)

    # 这个函数块负责执行ownersingle卡片动作动作，集中处理选择来源和刷新收尾。
    def _run_owner_single_card_action(self, callback_name: str, *args) -> None:
        paths = self._selected_action_paths()
        if len(paths) != 1:
            QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.run_owner_single_card_action.text_4e151ee06e"))
            return
        try:
            self._action_host.run_action(callback_name, paths, *args)
        except Exception as exc:
            QMessageBox.warning(self, tr("card_browser.folder_ops.copy_folder_to_clipboard.text_09e424b5e8"), str(exc))
            return

    # 这个函数块负责刷新afterowner动作视图或缓存，保持当前筛选和选择语义。
    def _refresh_after_owner_action(self, previous_paths: list[str]) -> None:
        owner = self.owner_window
        if getattr(self, "_index_mode", False):
            selected_keys = {_path_key(path) for path in previous_paths if path and Path(path).is_file()}
            self._load_index_sidebars()
            self._populate_categories()
            self._apply_filters()
            if selected_keys:
                current_entry = self._entry_by_key(next(iter(selected_keys), ""))
                self._set_selected_keys(selected_keys, current_entry=current_entry)
                self._show_current_selection_detail()
            return
        report = getattr(owner, "koi_manage_last_report", None) if owner is not None else self.report
        if report is None:
            return
        selected_keys = {_path_key(path) for path in previous_paths if path and Path(path).is_file()}
        self._clear_report_index_cache()
        try:
            setattr(report, _REPORT_ENTRIES_CACHE, None)
        except Exception:
            pass
        self.entries = self._build_entries(report)
        self._apply_tag_metadata_to_entries()
        self._rebuild_fast_indexes()
        self._populate_categories()
        if selected_keys:
            current_entry = next((entry for entry in self.entries if _path_key(entry.path) in selected_keys), None)
            self._set_selected_keys(selected_keys, current_entry=current_entry)
        self._apply_filters()
        self._store_persistent_browser_snapshot()

    # 这个函数块负责执行导入已选到游戏动作，集中处理选择来源和刷新收尾。
    def _run_import_selected_to_game(self) -> None:
        self._run_owner_card_action("import_selected_cards_to_game")

    # 这个函数块负责执行send已选到Mod检查队列动作，集中处理选择来源和刷新收尾。
    def _run_send_selected_to_mod_check_queue(self) -> None:
        paths, card_metadata, trusted_existing = self._selected_action_path_metadata()
        if not paths:
            QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.run_send_selected_to_mod_check_queue.text_145b1908e9"))
            return
        owner = self.owner_window
        if owner is None:
            QMessageBox.warning(self, tr("card_browser.send_card_paths_to_share_center.text_e767d34c78"), tr("card_browser.run_send_selected_to_mod_check_queue.text_84a939ac71"))
            return
        try:
            from ui.mod_completion import (
                add_cards_to_mod_check_queue,
                open_mod_completion_page,
            )
        except Exception as exc:
            QMessageBox.warning(self, tr("card_browser.send_card_paths_to_share_center.text_e767d34c78"), tr("card_browser.start_game_import_mod_check.text_a2fab3f9ed", value1=exc))
            return

        accepted, rejected = add_cards_to_mod_check_queue(
            owner,
            paths,
            source_label=tr("card_browser.send_card_paths_to_share_center.text_fb54b56c3a"),
            card_metadata=card_metadata,
            trusted_existing=trusted_existing,
        )
        if accepted:
            open_mod_completion_page(owner)
        if accepted:
            message = tr("card_browser.run_send_selected_to_mod_check_queue.text_96a10a7e1e", value1=len(accepted))
            if rejected:
                message += tr("card_browser.run_send_selected_to_mod_check_queue.text_bd4e504584", value1=len(rejected))
            QMessageBox.information(self, tr("card_browser.send_card_paths_to_share_center.text_afb62932a7"), message)
            return
        message = tr("card_browser.run_send_selected_to_mod_check_queue.text_93779e5fe3")
        if rejected:
            message += "\n\n" + "\n".join(rejected[:12])
        QMessageBox.information(self, tr("card_browser.send_card_paths_to_share_center.text_1701af83bd"), message)

    def _run_send_selected_to_plugin_check_queue(self) -> None:
        paths, card_metadata, _trusted_existing = self._selected_action_path_metadata()
        if not paths:
            QMessageBox.information(self, tr("card_browser.plugin_check.title"), tr("card_browser.plugin_check.empty"))
            return
        owner = self.owner_window
        if owner is None:
            QMessageBox.warning(self, tr("card_browser.plugin_check.title"), tr("card_browser.plugin_check.unavailable"))
            return
        try:
            from ui.plugin_manager import add_cards_to_plugin_check_queue

            accepted, rejected = add_cards_to_plugin_check_queue(owner, paths, card_metadata=card_metadata)
        except Exception as exc:
            QMessageBox.warning(self, tr("card_browser.plugin_check.title"), str(exc))
            return
        if accepted:
            if hasattr(owner, "switch_page"):
                owner.switch_page(13)
            tabs = getattr(owner, "plugin_tabs", None)
            if tabs is not None:
                tabs.setCurrentIndex(1)
            QMessageBox.information(
                self,
                tr("card_browser.plugin_check.title"),
                tr("card_browser.plugin_check.added", value1=len(accepted), value2=len(rejected)),
            )
            return
        QMessageBox.information(self, tr("card_browser.plugin_check.title"), tr("card_browser.plugin_check.none_added"))

    # 这个函数块负责执行send已选到分享center动作，集中处理选择来源和刷新收尾。
    def _run_send_selected_to_share_center(self) -> None:
        self._run_owner_card_action("send_selected_cards_to_share_center")

    # 这个函数块负责执行send已选到编辑器队列动作，集中处理选择来源和刷新收尾。
    def _run_send_selected_to_editor_queue(self) -> None:
        self._run_owner_card_action("send_selected_cards_to_editor_queue")
