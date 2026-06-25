# 卡片浏览器操作视图策略：决定文件操作后哪些可见条目需要刷新。
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ui.resource_browser_v2.browser.path_utils import path_key
from ui.resource_browser_v2.browser.virtual_grid import GridScrollAnchor
from ui.resource_browser_v2.browser.view_state import OperationViewPolicy, ResourceBrowserViewState


# 这个类块封装资源操作视图Transaction，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceOperationViewTransaction:
    operation_type: str
    view_state: ResourceBrowserViewState
    view_policy: OperationViewPolicy
    anchor: GridScrollAnchor
    affected_keys: frozenset[str] = field(default_factory=frozenset)
    affected_folder_keys: frozenset[str] = field(default_factory=frozenset)

    # 这个函数块负责处理preserve视图，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def preserve_view(self) -> bool:
        return self.view_policy.mode == "preserve"


# 这个函数块负责处理affected键用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
def affected_keys_for_paths(
    paths: list[str | Path],
    *,
    folder_paths: list[str | Path] | tuple[str | Path, ...] | None = None,
) -> tuple[frozenset[str], frozenset[str]]:
    file_keys: set[str] = set()
    folder_keys: set[str] = {
        key
        for key in (path_key(raw) for raw in list(folder_paths or []))
        if key
    }
    for raw in list(paths or []):
        if not str(raw or "").strip():
            continue
        path = Path(raw)
        key = path_key(path)
        if not key:
            continue
        if key in folder_keys or path.is_dir():
            folder_keys.add(key)
        else:
            file_keys.add(key)
    return frozenset(file_keys), frozenset(folder_keys)


# 这个函数块负责处理键isaffected，服务浏览器网格、侧栏或详情的当前运行路径。
def key_is_affected(key: str, affected_keys: set[str] | frozenset[str], affected_folder_keys: set[str] | frozenset[str]) -> bool:
    value = str(key or "")
    if not value:
        return False
    if value in affected_keys or value in affected_folder_keys:
        return True
    return any(value.startswith(folder_key + "/") for folder_key in affected_folder_keys if folder_key)
