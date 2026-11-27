# 卡片浏览器场景操作：处理场景卡片相关动作入口。
from __future__ import annotations


from app.i18n import tr
from PySide6.QtWidgets import QMessageBox

from ui.resource_browser_v2.shared import find_item_by_path, selected_card_path, selected_card_paths


# 这个函数块负责设置combo到数据状态，确保相关控件和缓存同步变化。 这里的选择来源必须来自 v2 浏览器路径数据。
def _set_combo_to_data(combo, value: str) -> None:
    if combo is None:
        return
    value = str(value or "").strip().lower()
    for index in range(combo.count()):
        if str(combo.itemData(index) or "").strip().lower() == value:
            combo.setCurrentIndex(index)
            return


# 这个函数块负责处理send场景路径到场景tool，保持旧动作入口统一走 v2 operations。
def send_scene_path_to_scene_tool(owner, path: str) -> None:
    path = str(path or "").strip()
    item = find_item_by_path(owner, path) if path else None
    if not path or item is None or str(getattr(item, "file_type", "") or "").strip().lower() != "scene":
        QMessageBox.information(owner, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.send_scene_path_to_scene_tool.text_6ffc6a4620"))
        return

    owner.koi_scene_path = path
    owner.koi_scene_last_info = None
    owner.koi_scene_last_mod_report = None
    if hasattr(owner, "koi_scene_path_label"):
        owner.koi_scene_path_label.setText(path)
    if hasattr(owner, "koi_scene_result"):
        owner.koi_scene_result.setPlainText(tr("card_browser.send_scene_path_to_scene_tool.text_d0b28cddf3"))

    game = str(getattr(item, "game", "") or "").strip().lower()
    if game in {"kk", "kks"}:
        _set_combo_to_data(getattr(owner, "koi_scene_game_combo", None), game)

    if hasattr(owner, "switch_page"):
        owner.switch_page(7)
    if hasattr(owner, "log"):
        owner.log(tr("card_browser.send_scene_path_to_scene_tool.text_2683f33f1f", value1=path))


# 这个函数块负责处理send已选场景到场景tool，保持旧动作入口统一走 v2 operations。
def send_selected_scene_to_scene_tool(owner) -> None:
    send_scene_path_to_scene_tool(owner, selected_card_path(owner))


# 这个函数块负责处理已选场景可用性，保持旧动作入口统一走 v2 operations。
def selected_scene_available(owner) -> bool:
    paths = selected_card_paths(owner)
    if len(paths) != 1:
        return False
    item = find_item_by_path(owner, paths[0])
    return str(getattr(item, "file_type", "") or "").strip().lower() == "scene"
