# 卡片浏览器 v2 选择状态：刷新旧管理页按钮状态并桥接浏览器选择集合。
from __future__ import annotations


from app.i18n import tr
from ui.resource_browser_v2.operations.scene import send_scene_path_to_scene_tool as _send_scene_path_to_scene_tool
from ui.resource_browser_v2.shared import update_manage_organize_button_state
from ui.resource_browser_v2.shared import (
    selected_card_path,
    selected_card_paths,
    selected_item,
)


# 这个函数块负责清理管理页选择状态，实际选择来源只来自 embedded v2 浏览器。
def clear_manage_table_selection(self):
    browser = getattr(self, "koi_manage_embedded_resource_browser", None)
    clear = getattr(browser, "_clear_resource_selection", None)
    if callable(clear):
        clear()
    update_manage_selection_state(self)


# 这个函数块负责更新管理页选择相关按钮状态，避免旧隐藏表格参与判断。
def update_manage_selection_state(self) -> None:
    count = len(selected_card_paths(self))
    label = getattr(self, "koi_manage_selection_count_label", None)
    if label is not None:
        label.setText(tr("card_browser.update_manage_selection_state.text_5e02f05fa2", value1=count))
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


# 这个函数块负责取得当前选中条目，统一委托 v2 shared selection provider。
def _selected_batch_item(self):
    return selected_item(self)


# 这个函数块负责判断当前选中条目是否为场景卡，用于场景按钮显隐。
def _selected_manage_item_is_scene(self) -> bool:
    item = _selected_batch_item(self)
    if item is None:
        return False
    return str(getattr(item, "file_type", "") or "").strip().lower() == "scene"


# 这个函数块负责刷新发送场景卡按钮状态，保持旧页面按钮行为不变。
def update_manage_send_scene_button_state(self) -> None:
    button = getattr(self, "koi_manage_send_scene_button", None)
    if button is None:
        return
    enabled = len(selected_card_paths(self)) == 1 and _selected_manage_item_is_scene(self)
    button.setVisible(_selected_manage_item_is_scene(self))
    button.setEnabled(enabled)
    button.setToolTip(tr("card_browser.update_manage_send_scene_button_state.text_c823c44cf8") if enabled else tr("card_browser.update_manage_send_scene_button_state.text_c8c3fa30be"))


# 这个函数块保留旧选择变更入口，内部转到 v2 选择状态刷新。
def on_manage_table_selection_changed(self) -> None:
    update_manage_selection_state(self)


# 这个函数块负责桥接旧入口到 v2 场景操作，并在完成后刷新按钮状态。
def send_scene_path_to_scene_tool(self, path: str):
    _send_scene_path_to_scene_tool(self, path)
    update_manage_send_scene_button_state(self)


# 这个函数块负责把当前 v2 选中路径发送到场景工具。
def send_selected_scene_to_scene_tool(self):
    send_scene_path_to_scene_tool(self, selected_card_path(self))
