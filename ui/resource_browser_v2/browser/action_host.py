# 卡片浏览器动作宿主：把右键菜单和快捷动作派发到 v2 operations。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path
from typing import Callable

from ui.resource_browser_v2.browser.image_utils import _path_key


# 这个函数块负责去重动作路径集合，保留用户原始顺序并避免重复操作。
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


# 这个类块封装资源浏览器动作宿主，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserActionHost:
    """Adapter between the resource browser and its optional owning page.

    The browser should not need to know whether it was opened from the old card
    manager, embedded in it, or launched standalone.  This object centralizes
    those legacy integration points so the browser core can call stable methods.
    """

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, owner_window=None):
        self.owner_window = owner_window

    # 这个函数块负责处理可用性，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def available(self) -> bool:
        return self.owner_window is not None

    # 这个函数块负责处理配置UserData文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责请求UserData扫描动作，把 UI 入口转换为宿主或后台调用。
    def request_userdata_scan(self, game: str) -> bool:
        owner = self.owner_window
        callback = getattr(owner, "koi_manage_choose_userdata_folder", None)
        if not callable(callback):
            return False
        callback(str(game or "").strip().lower())
        return True

    # 这个函数块负责处理最近路径文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责忘记最近路径文件夹状态，把用户移除动作同步到缓存。
    def forget_recent_folder(self, folder: str) -> bool:
        owner = self.owner_window
        callback = getattr(owner, "koi_manage_forget_recent_folder", None)
        if not callable(callback):
            return False
        callback(str(folder or ""))
        return True

    # 这个函数块负责同步owner选择状态，保持浏览器视图和索引缓存一致。
    def sync_owner_selection(self, paths: list[str] | tuple[str, ...]) -> None:
        del paths
        return

    # 这个函数块负责执行动作动作，集中处理选择来源和刷新收尾。
    def run_action(self, callback_name: str, paths: list[str] | tuple[str, ...], *args) -> bool:
        owner = self.owner_window
        if owner is None:
            raise RuntimeError(tr("card_browser.run_action.text_8ae08ac65a"))
        clean_paths = _dedupe_action_paths(paths)
        self.sync_owner_selection(clean_paths)
        callback = self._callback_for_name(callback_name)
        result = callback(owner, clean_paths, *args)
        return True if result is None else bool(result)

    # 这个函数块负责处理callback用于name，服务浏览器网格、侧栏或详情的当前运行路径。
    def _callback_for_name(self, callback_name: str) -> Callable:
        name = str(callback_name or "").strip()
        if name == "import_selected_cards_to_game":
            from ui.resource_browser_v2.operations.import_share import import_card_paths_to_game

            return import_card_paths_to_game
        if name == "send_selected_cards_to_share_center":
            from ui.resource_browser_v2.operations.import_share import send_card_paths_to_share_center

            return send_card_paths_to_share_center
        if name == "send_selected_cards_to_editor_queue":
            from ui.resource_browser_v2.operations.export_open import send_card_paths_to_editor_queue

            return send_card_paths_to_editor_queue
        if name == "open_selected_card_in_editor":
            from ui.resource_browser_v2.operations.export_open import open_card_path_in_editor

            return lambda owner, paths, *args: open_card_path_in_editor(owner, paths[-1] if paths else "")
        if name == "log_selected_card_detail":
            from ui.resource_browser_v2.operations.export_open import log_card_path_detail

            return lambda owner, paths, *args: log_card_path_detail(owner, paths[-1] if paths else "")
        if name == "send_selected_scene_to_scene_tool":
            from ui.resource_browser_v2.operations.scene import send_scene_path_to_scene_tool

            return lambda owner, paths, *args: send_scene_path_to_scene_tool(owner, paths[-1] if paths else "")
        raise RuntimeError(tr("card_browser.callback_for_name.text_effa325159", value1=name))
