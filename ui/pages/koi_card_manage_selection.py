from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from ui.pages.koi_card_manage_context import update_manage_organize_button_state
from ui.pages.koi_card_manage_preview import update_manage_preview_from_selection
from ui.pages.koi_card_browser_action_context import (
    find_item_by_path,
    selected_card_path,
    selected_card_paths,
    selected_item,
)


def clear_manage_table_selection(self):
    table = getattr(self, "koi_manage_table", None)
    if table is None:
        return
    selection = table.selectionModel()
    if selection is not None:
        selection.clear()
    else:
        table.clearSelection()
    update_manage_preview_from_selection(self)
    update_manage_selection_state(self)


def update_manage_selection_state(self) -> None:
    count = len(selected_card_paths(self))
    label = getattr(self, "koi_manage_selection_count_label", None)
    if label is not None:
        label.setText(f"已选择 {count} 张")
    import_button = getattr(self, "koi_manage_import_game_button", None)
    for button in list(getattr(self, "koi_manage_selection_required_buttons", []) or []):
        if button is import_button:
            continue
        try:
            button.setEnabled(count > 0)
        except RuntimeError:
            pass
    for button in list(getattr(self, "koi_manage_single_selection_buttons", []) or []):
        try:
            button.setEnabled(count <= 1)
        except RuntimeError:
            pass
    update_manage_organize_button_state(self)
    update_manage_send_scene_button_state(self)


def _selected_batch_item(self):
    return selected_item(self)


def _selected_manage_item_is_scene(self) -> bool:
    item = _selected_batch_item(self)
    if item is None:
        return False
    return str(getattr(item, "file_type", "") or "").strip().lower() == "scene"


def update_manage_send_scene_button_state(self) -> None:
    button = getattr(self, "koi_manage_send_scene_button", None)
    if button is None:
        return
    enabled = len(selected_card_paths(self)) == 1 and _selected_manage_item_is_scene(self)
    button.setVisible(_selected_manage_item_is_scene(self))
    button.setEnabled(enabled)
    button.setToolTip("发送当前选中的场景卡到场景卡工具" if enabled else "请选择卡片浏览器中的单张场景卡")


def on_manage_table_selection_changed(self) -> None:
    update_manage_preview_from_selection(self)
    update_manage_selection_state(self)


def _set_combo_to_data(combo, value: str) -> None:
    if combo is None:
        return
    value = str(value or "").strip().lower()
    for i in range(combo.count()):
        if str(combo.itemData(i) or "").strip().lower() == value:
            combo.setCurrentIndex(i)
            return


def send_scene_path_to_scene_tool(self, path: str):
    path = str(path or "").strip()
    item = find_item_by_path(self, path) if path else None
    if not path or item is None or str(getattr(item, "file_type", "") or "").strip().lower() != "scene":
        QMessageBox.information(self, "提示", "请选择卡片浏览器中的单张场景卡。")
        update_manage_send_scene_button_state(self)
        return

    self.koi_scene_path = path
    self.koi_scene_last_info = None
    self.koi_scene_last_mod_report = None
    if hasattr(self, "koi_scene_path_label"):
        self.koi_scene_path_label.setText(path)
    if hasattr(self, "koi_scene_result"):
        self.koi_scene_result.setPlainText("已从卡片浏览器接收场景卡。\n\n点击“分析场景”可查看场景结构、内嵌角色和依赖线索。")

    game = str(getattr(item, "game", "") or "").strip().lower()
    if game in {"kk", "kks"}:
        _set_combo_to_data(getattr(self, "koi_scene_game_combo", None), game)

    if hasattr(self, "switch_page"):
        self.switch_page(8)
    if hasattr(self, "log"):
        self.log(f"[卡片浏览器] 已发送场景卡到场景卡工具：{path}")


def send_selected_scene_to_scene_tool(self):
    send_scene_path_to_scene_tool(self, selected_card_path(self))
