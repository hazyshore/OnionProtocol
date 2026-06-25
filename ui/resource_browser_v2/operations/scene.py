from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from ui.resource_browser_v2.shared import find_item_by_path, selected_card_path, selected_card_paths


def _set_combo_to_data(combo, value: str) -> None:
    if combo is None:
        return
    value = str(value or "").strip().lower()
    for index in range(combo.count()):
        if str(combo.itemData(index) or "").strip().lower() == value:
            combo.setCurrentIndex(index)
            return


def send_scene_path_to_scene_tool(owner, path: str) -> None:
    path = str(path or "").strip()
    item = find_item_by_path(owner, path) if path else None
    if not path or item is None or str(getattr(item, "file_type", "") or "").strip().lower() != "scene":
        QMessageBox.information(owner, "提示", "请选择卡片浏览器中的单张场景卡。")
        return

    owner.koi_scene_path = path
    owner.koi_scene_last_info = None
    owner.koi_scene_last_mod_report = None
    if hasattr(owner, "koi_scene_path_label"):
        owner.koi_scene_path_label.setText(path)
    if hasattr(owner, "koi_scene_result"):
        owner.koi_scene_result.setPlainText("已从卡片浏览器接收场景卡。\n\n点击“分析场景”可查看场景结构、内嵌角色和依赖线索。")

    game = str(getattr(item, "game", "") or "").strip().lower()
    if game in {"kk", "kks"}:
        _set_combo_to_data(getattr(owner, "koi_scene_game_combo", None), game)

    if hasattr(owner, "switch_page"):
        owner.switch_page(8)
    if hasattr(owner, "log"):
        owner.log(f"[卡片浏览器] 已发送场景卡到场景卡工具：{path}")


def send_selected_scene_to_scene_tool(owner) -> None:
    send_scene_path_to_scene_tool(owner, selected_card_path(owner))


def selected_scene_available(owner) -> bool:
    paths = selected_card_paths(owner)
    if len(paths) != 1:
        return False
    item = find_item_by_path(owner, paths[0])
    return str(getattr(item, "file_type", "") or "").strip().lower() == "scene"
