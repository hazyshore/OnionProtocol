from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QItemSelectionModel, Qt

from ui.resource_browser_image_utils import _path_key


def _dedupe_action_paths(paths: list[str] | tuple[str, ...]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in list(paths or []):
        path = str(raw or "").strip()
        key = _path_key(path)
        if path and key not in seen:
            seen.add(key)
            out.append(path)
    return out


class ResourceBrowserActionHost:
    """Adapter between the resource browser and its optional owning page.

    The browser should not need to know whether it was opened from the old card
    manager, embedded in it, or launched standalone.  This object centralizes
    those legacy integration points so the browser core can call stable methods.
    """

    def __init__(self, owner_window=None):
        self.owner_window = owner_window

    @property
    def available(self) -> bool:
        return self.owner_window is not None

    def configured_userdata_folder(self, game: str) -> str:
        owner = self.owner_window
        cfg = getattr(owner, "koi_paths", {}) if owner is not None else {}
        if not isinstance(cfg, dict):
            return ""
        game_key = str(game or "").strip().lower()
        if not game_key:
            return ""
        root_raw = str(cfg.get(f"{game_key}_root", "") or "").strip()
        if root_raw:
            userdata = Path(root_raw) / "UserData"
            if userdata.is_dir():
                return str(userdata)
        for key in ("female", "male", "coordinate", "scene"):
            raw = str(cfg.get(f"{game_key}_{key}", "") or "").strip()
            if not raw:
                continue
            path = Path(raw)
            for candidate in (path, *path.parents):
                if candidate.name.lower() == "userdata" and candidate.is_dir():
                    return str(candidate)
        return ""

    def request_userdata_scan(self, game: str) -> bool:
        owner = self.owner_window
        callback = getattr(owner, "koi_manage_choose_userdata_folder", None)
        if not callable(callback):
            return False
        callback(str(game or "").strip().lower())
        return True

    def recent_folders(self, limit: int = 10) -> list[str]:
        owner = self.owner_window
        combo = getattr(owner, "koi_manage_folder_line", None)
        values: list[str] = []
        if combo is not None:
            for index in range(int(getattr(combo, "count", lambda: 0)())):
                try:
                    values.append(str(combo.itemText(index) or "").strip())
                except Exception:
                    pass

        out: list[str] = []
        seen: set[str] = set()
        for value in values:
            path = str(value or "").strip()
            if not path:
                continue
            try:
                key = str(Path(path).resolve(strict=False)).replace("\\", "/").rstrip("/").lower()
            except Exception:
                key = path.replace("\\", "/").rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(path)
            if len(out) >= max(1, int(limit or 10)):
                break
        return out

    def forget_recent_folder(self, folder: str) -> bool:
        owner = self.owner_window
        callback = getattr(owner, "koi_manage_forget_recent_folder", None)
        if not callable(callback):
            return False
        callback(str(folder or ""))
        return True

    def sync_owner_selection(self, paths: list[str] | tuple[str, ...]) -> None:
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

    def run_action(self, callback_name: str, paths: list[str] | tuple[str, ...], *args) -> bool:
        owner = self.owner_window
        if owner is None:
            raise RuntimeError("未找到卡片浏览器入口。请从主窗口重新打开资源浏览器。")
        clean_paths = _dedupe_action_paths(paths)
        self.sync_owner_selection(clean_paths)
        callback = self._callback_for_name(callback_name)
        result = callback(owner, clean_paths, *args)
        return True if result is None else bool(result)

    def _callback_for_name(self, callback_name: str) -> Callable:
        name = str(callback_name or "").strip()
        if name == "import_selected_cards_to_game":
            from ui.pages.koi_card_manage_action_import_share import import_card_paths_to_game

            return import_card_paths_to_game
        if name == "send_selected_cards_to_share_center":
            from ui.pages.koi_card_manage_action_import_share import send_card_paths_to_share_center

            return send_card_paths_to_share_center
        if name == "send_selected_cards_to_editor_queue":
            from ui.pages.koi_card_manage_action_export_open import send_card_paths_to_editor_queue

            return send_card_paths_to_editor_queue
        if name == "open_selected_card_in_editor":
            from ui.pages.koi_card_manage_action_export_open import open_card_path_in_editor

            return lambda owner, paths, *args: open_card_path_in_editor(owner, paths[-1] if paths else "")
        if name == "log_selected_card_detail":
            from ui.pages.koi_card_manage_action_export_open import log_card_path_detail

            return lambda owner, paths, *args: log_card_path_detail(owner, paths[-1] if paths else "")
        if name == "send_selected_scene_to_scene_tool":
            from ui.pages.koi_card_manage_selection import send_scene_path_to_scene_tool

            return lambda owner, paths, *args: send_scene_path_to_scene_tool(owner, paths[-1] if paths else "")
        raise RuntimeError(f"未找到操作：{name}")
