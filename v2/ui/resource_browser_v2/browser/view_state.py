# 卡片浏览器视图状态：保存筛选、滚动锚点和操作后的局部变更。
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ui.resource_browser_v2.browser.path_utils import path_key


RestoreMode = Literal["preserve", "select_folder", "category_all"]


# 这个类块封装资源浏览器视图状态，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceBrowserViewState:
    filter_data: tuple[str, object] = ("category", "all")
    search_text: str = ""
    sort_key: str = "name"
    sort_descending: bool = False
    scroll_value: int = 0
    index_loaded_count: int = 0
    selected_keys: tuple[str, ...] = ()
    current_key: str = ""
    selected_folder_key: str = ""


# 这个类块封装操作路径Change，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class OperationPathChange:
    source: str
    target: str

    # 这个函数块负责处理数据源键，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def source_key(self) -> str:
        return path_key(self.source)

    # 这个函数块负责处理目标键，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def target_key(self) -> str:
        return path_key(self.target)


# 这个类块封装操作Mutation，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class OperationMutation:
    deleted_paths: tuple[str, ...] = ()
    deleted_folders: tuple[str, ...] = ()
    moved_paths: tuple[OperationPathChange, ...] = ()
    copied_paths: tuple[OperationPathChange, ...] = ()
    renamed_paths: tuple[OperationPathChange, ...] = ()

    # 这个函数块负责处理来源deleted，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def from_deleted(cls, paths: list[str], folders: list[str] | None = None) -> "OperationMutation":
        return cls(
            deleted_paths=tuple(str(path) for path in paths if str(path or "").strip()),
            deleted_folders=tuple(str(path) for path in list(folders or []) if str(path or "").strip()),
        )

    # 这个函数块负责处理来源completed文件条目，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def from_completed_file_items(cls, items: list[dict], *, mode: str) -> "OperationMutation":
        changes = tuple(
            OperationPathChange(str(item.get("source") or ""), str(item.get("target") or ""))
            for item in items
            if isinstance(item, dict)
            and str(item.get("source") or "").strip()
            and str(item.get("target") or "").strip()
        )
        if str(mode or "").lower() == "move":
            return cls(moved_paths=changes)
        return cls(copied_paths=changes)

    # 这个函数块负责处理来源completed重命名条目，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def from_completed_rename_items(cls, items: list[dict]) -> "OperationMutation":
        return cls(
            renamed_paths=tuple(
                OperationPathChange(str(item.get("source") or ""), str(item.get("target") or ""))
                for item in items
                if isinstance(item, dict)
                and str(item.get("source") or "").strip()
                and str(item.get("target") or "").strip()
            )
        )

    # 这个函数块负责处理remap键，服务浏览器网格、侧栏或详情的当前运行路径。
    def remap_key(self, key: str) -> str:
        value = str(key or "")
        if not value:
            return ""
        for change in (*self.renamed_paths, *self.moved_paths):
            source_key = change.source_key
            target_key = change.target_key
            if source_key and target_key and value == source_key:
                return target_key
        return value

    # 这个函数块负责处理deleted键，服务浏览器网格、侧栏或详情的当前运行路径。
    def deleted_keys(self) -> set[str]:
        keys: set[str] = set()
        for path in (*self.deleted_paths, *self.deleted_folders):
            key = path_key(path)
            if key:
                keys.add(key)
        return keys

    # 这个函数块负责处理copied键，服务浏览器网格、侧栏或详情的当前运行路径。
    def copied_keys(self) -> set[str]:
        return {change.target_key for change in self.copied_paths if change.target_key}


# 这个类块封装操作视图Policy，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class OperationViewPolicy:
    mode: RestoreMode = "preserve"
    folder: str = ""
    repair_missing: bool = False
    select_new_items: bool = False
    clear_selection_if_missing: bool = True

    # 这个函数块负责处理preserve，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def preserve(cls) -> "OperationViewPolicy":
        return cls(mode="preserve")

    # 这个函数块负责选择文件夹目标，统一维护选择集合和视觉状态。
    @classmethod
    def select_folder(
        cls,
        folder: str | Path | None,
        *,
        repair_missing: bool = False,
        select_new_items: bool = False,
    ) -> "OperationViewPolicy":
        return cls(
            mode="select_folder",
            folder=str(folder or ""),
            repair_missing=bool(repair_missing),
            select_new_items=bool(select_new_items),
        )

    # 这个函数块负责处理categoryall，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def category_all(cls) -> "OperationViewPolicy":
        return cls(mode="category_all")


# 这个函数块负责处理选择aftermutation，服务浏览器网格、侧栏或详情的当前运行路径。
def selection_after_mutation(
    state: ResourceBrowserViewState,
    mutation: OperationMutation,
    *,
    select_new_items: bool = False,
) -> tuple[set[str], str]:
    deleted = mutation.deleted_keys()
    selected: list[str] = []
    seen: set[str] = set()
    for key in state.selected_keys:
        mapped = mutation.remap_key(key)
        if not mapped or mapped in deleted or mapped in seen:
            continue
        selected.append(mapped)
        seen.add(mapped)
    current = mutation.remap_key(state.current_key)
    if current in deleted:
        current = ""
    if select_new_items:
        for key in mutation.copied_keys():
            if key and key not in seen:
                selected.append(key)
                seen.add(key)
        if selected:
            current = selected[-1]
    if current and current not in seen:
        current = ""
    return set(selected), current
