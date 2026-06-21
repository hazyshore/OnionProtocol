from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QMessageBox

from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_loading import _REPORT_ENTRIES_CACHE
from ui.resource_browser_models import ResourceBrowserEntry


class ResourceBrowserActionsMixin:

    def _selected_action_entries(self) -> list[ResourceBrowserEntry]:
        entries = self._selected_entries()
        if not entries and self.selected_entry is not None:
            entries = [self.selected_entry]
        return entries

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
        toolbar_editor_queue_button = getattr(self, "resource_btn_editor_queue", None)
        if toolbar_editor_queue_button is not None:
            toolbar_editor_queue_button.setEnabled(all_character_selection)
        single = count == 1 and self.selected_entry is not None
        file_type = str(getattr(self.selected_entry, "file_type", "") or "").strip().lower() if single else ""
        is_scene = file_type == "scene"
        is_character = file_type == "character"
        share_button = getattr(self, "detail_btn_share", None)
        scene_button = getattr(self, "detail_btn_scene", None)
        mod_queue_button = getattr(self, "detail_btn_mod_queue", None)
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
        single_panel = getattr(self, "detail_single_actions", None)
        if single_panel is not None:
            single_panel.setVisible(single and not is_scene)
        for button_name in ("detail_btn_json", "detail_btn_csv", "detail_btn_info"):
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
                self._arrange_detail_action_buttons(selection_layout, [scene_button, share_button, mod_queue_button])
            elif single and not is_character:
                self._arrange_detail_action_buttons(selection_layout, [mod_queue_button, share_button, editor_queue_button])
            else:
                self._arrange_detail_action_buttons(selection_layout, [share_button, editor_queue_button, mod_queue_button])
        single_layout = getattr(self, "detail_single_action_layout", None)
        if single_layout is not None:
            self._arrange_detail_action_buttons(
                single_layout,
                [
                    getattr(self, "detail_btn_json", None),
                    getattr(self, "detail_btn_csv", None),
                    getattr(self, "detail_btn_info", None),
                    edit_button,
                ],
            )
        single_grid = getattr(self, "detail_single_action_grid", None)
        if single_grid is not None:
            self._arrange_single_detail_action_buttons(
                single_grid,
                [
                    getattr(self, "detail_btn_json", None),
                    getattr(self, "detail_btn_csv", None),
                    getattr(self, "detail_btn_info", None),
                    edit_button,
                ],
            )

    def _arrange_detail_action_buttons(self, layout, buttons: list[object]) -> None:
        for button in buttons:
            if button is None:
                continue
            layout.removeWidget(button)
        for button in buttons:
            if button is not None:
                layout.addWidget(button)
        layout.invalidate()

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

    def _clear_resource_selection(self) -> None:
        self.selected_entry = None
        self.selected_entry_keys.clear()
        self.selected_entry_order = []
        self.selection_anchor_key = ""
        self._update_visible_card_selection()
        self._show_empty_detail()

    def _sync_owner_table_selection(self, paths: list[str]) -> None:
        owner = self.owner_window
        table = getattr(owner, "koi_manage_table", None)
        if owner is None or table is None:
            return
        target_keys = {_path_key(path) for path in paths if path}
        if not target_keys:
            return
        selection = table.selectionModel()
        if selection is not None:
            selection.clearSelection()
        else:
            table.clearSelection()
        matched_rows: list[int] = []
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            path = str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""
            if _path_key(path) in target_keys:
                matched_rows.append(row)
        if selection is not None:
            flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
            for row in matched_rows:
                selection.select(table.model().index(row, 0), flags)
        elif matched_rows:
            table.selectRow(matched_rows[0])
        if matched_rows:
            table.setCurrentCell(matched_rows[-1], 0)

    def _run_owner_card_action(self, callback_name: str) -> None:
        paths = self._selected_action_paths()
        if not paths:
            QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u9009\u62e9\u8d44\u6e90\u3002")
            return
        owner = self.owner_window
        if owner is None:
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", "\u672a\u627e\u5230\u5361\u7247\u6d4f\u89c8\u5668\u5165\u53e3\u3002\u8bf7\u4ece\u4e3b\u7a97\u53e3\u91cd\u65b0\u6253\u5f00\u8d44\u6e90\u6d4f\u89c8\u5668\u3002")
            return
        try:
            from ui.pages import koi_card_manage_page as manage_page
        except Exception as exc:
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", f"\u5361\u7247\u6d4f\u89c8\u5668\u6a21\u5757\u4e0d\u53ef\u7528\uff1a{exc}")
            return
        callback = getattr(manage_page, callback_name, None)
        if callback is None:
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", f"\u672a\u627e\u5230\u64cd\u4f5c\uff1a{callback_name}")
            return
        sentinel = object()
        previous = getattr(owner, "_koi_manage_external_selected_paths", sentinel)
        owner._koi_manage_external_selected_paths = list(paths)
        try:
            self._sync_owner_table_selection(paths)
            callback(owner)
        finally:
            if previous is sentinel:
                try:
                    delattr(owner, "_koi_manage_external_selected_paths")
                except AttributeError:
                    pass
            else:
                owner._koi_manage_external_selected_paths = previous
        self._refresh_after_owner_action(paths)

    def _run_owner_single_card_action(self, callback_name: str, *args) -> None:
        paths = self._selected_action_paths()
        if len(paths) != 1:
            QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u9009\u62e9\u5355\u4e2a\u8d44\u6e90\u3002")
            return
        owner = self.owner_window
        if owner is None:
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", "\u672a\u627e\u5230\u5361\u7247\u6d4f\u89c8\u5668\u5165\u53e3\u3002\u8bf7\u4ece\u4e3b\u7a97\u53e3\u91cd\u65b0\u6253\u5f00\u8d44\u6e90\u6d4f\u89c8\u5668\u3002")
            return
        try:
            from ui.pages import koi_card_manage_page as manage_page
        except Exception as exc:
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", f"\u5361\u7247\u6d4f\u89c8\u5668\u6a21\u5757\u4e0d\u53ef\u7528\uff1a{exc}")
            return
        callback = getattr(manage_page, callback_name, None)
        if callback is None:
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", f"\u672a\u627e\u5230\u64cd\u4f5c\uff1a{callback_name}")
            return
        sentinel = object()
        previous = getattr(owner, "_koi_manage_external_selected_paths", sentinel)
        owner._koi_manage_external_selected_paths = list(paths)
        try:
            self._sync_owner_table_selection(paths)
            callback(owner, *args)
        finally:
            if previous is sentinel:
                try:
                    delattr(owner, "_koi_manage_external_selected_paths")
                except AttributeError:
                    pass
            else:
                owner._koi_manage_external_selected_paths = previous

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

    def _run_import_selected_to_game(self) -> None:
        self._run_owner_card_action("import_selected_cards_to_game")

    def _run_send_selected_to_mod_check_queue(self) -> None:
        entries = self._selected_action_entries()
        if not entries:
            QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u9009\u62e9\u8981\u53d1\u9001\u5230 Mod \u68c0\u67e5\u961f\u5217\u7684\u5361\u7247\u3002")
            return
        owner = self.owner_window
        if owner is None:
            QMessageBox.warning(self, "\u53d1\u9001\u5931\u8d25", "\u672a\u627e\u5230 Mod \u68c0\u67e5\u961f\u5217\u5165\u53e3\u3002")
            return
        try:
            from ui.pages.koi_zipmod_page import add_cards_to_mod_check_queue
        except Exception as exc:
            QMessageBox.warning(self, "\u53d1\u9001\u5931\u8d25", f"Mod \u68c0\u67e5\u961f\u5217\u4e0d\u53ef\u7528\uff1a{exc}")
            return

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

        accepted, rejected = add_cards_to_mod_check_queue(
            owner,
            paths,
            source_label="\u5361\u7247\u6d4f\u89c8\u5668",
            card_metadata=card_metadata,
        )
        if accepted and hasattr(owner, "switch_page"):
            owner.switch_page(6)
        if accepted:
            message = f"\u5df2\u52a0\u5165 Mod \u68c0\u67e5\u961f\u5217\uff1a{len(accepted)} \u5f20\u3002"
            if rejected:
                message += f"\n\n\u672a\u52a0\u5165\uff1a{len(rejected)} \u9879\uff0c\u8be6\u60c5\u5df2\u5199\u5165 Mod \u4ed3\u5e93\u7ed3\u679c\u533a\u3002"
            QMessageBox.information(self, "\u5df2\u53d1\u9001", message)
            return
        message = "\u6240\u9009\u9879\u76ee\u6ca1\u6709\u53ef\u52a0\u5165 Mod \u68c0\u67e5\u961f\u5217\u7684 PNG \u5361\u7247\u3002"
        if rejected:
            message += "\n\n" + "\n".join(rejected[:12])
        QMessageBox.information(self, "\u672a\u53d1\u9001", message)

    def _run_send_selected_to_share_center(self) -> None:
        self._run_owner_card_action("send_selected_cards_to_share_center")

    def _run_send_selected_to_editor_queue(self) -> None:
        self._run_owner_card_action("send_selected_cards_to_editor_queue")
