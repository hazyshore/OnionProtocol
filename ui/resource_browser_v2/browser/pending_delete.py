# 卡片浏览器待删除状态：记录删除中的路径并避免重复操作。
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ui.resource_browser_v2.browser.path_utils import path_key


# 这个类块封装Pending删除Scope，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class PendingDeleteScope:
    file_keys: frozenset[str] = field(default_factory=frozenset)
    folder_keys: frozenset[str] = field(default_factory=frozenset)

    # 这个函数块负责处理空结果，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def empty(self) -> bool:
        return not self.file_keys and not self.folder_keys


# 这个函数块负责处理pending删除scope用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
def pending_delete_scope_for_paths(paths: list[str | Path]) -> PendingDeleteScope:
    file_keys: set[str] = set()
    folder_keys: set[str] = set()
    for raw in list(paths or []):
        if not str(raw or "").strip():
            continue
        path = Path(raw)
        key = path_key(path)
        if not key:
            continue
        if path.is_dir():
            folder_keys.add(key)
        else:
            file_keys.add(key)
    return PendingDeleteScope(frozenset(file_keys), frozenset(folder_keys))


# 这个函数块负责处理mergepending删除scope，服务浏览器网格、侧栏或详情的当前运行路径。
def merge_pending_delete_scope(current: PendingDeleteScope, addition: PendingDeleteScope) -> PendingDeleteScope:
    return PendingDeleteScope(
        frozenset(set(current.file_keys) | set(addition.file_keys)),
        frozenset(set(current.folder_keys) | set(addition.folder_keys)),
    )


# 这个函数块负责处理subtractpending删除scope，服务浏览器网格、侧栏或详情的当前运行路径。
def subtract_pending_delete_scope(current: PendingDeleteScope, removal: PendingDeleteScope) -> PendingDeleteScope:
    return PendingDeleteScope(
        frozenset(set(current.file_keys) - set(removal.file_keys)),
        frozenset(set(current.folder_keys) - set(removal.folder_keys)),
    )


# 这个函数块负责处理路径ispending删除，服务浏览器网格、侧栏或详情的当前运行路径。
def path_is_pending_delete(path: str | Path, scope: PendingDeleteScope) -> bool:
    key = path_key(path)
    if not key:
        return False
    if key in scope.file_keys or key in scope.folder_keys:
        return True
    return any(key.startswith(folder_key + "/") for folder_key in scope.folder_keys if folder_key)
