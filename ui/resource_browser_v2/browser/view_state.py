from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ui.resource_browser_v2.browser.path_utils import path_key


RestoreMode = Literal["preserve", "select_folder", "category_all"]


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


@dataclass(frozen=True)
class OperationPathChange:
    source: str
    target: str

    @property
    def source_key(self) -> str:
        return path_key(self.source)

    @property
    def target_key(self) -> str:
        return path_key(self.target)


@dataclass(frozen=True)
class OperationMutation:
    deleted_paths: tuple[str, ...] = ()
    deleted_folders: tuple[str, ...] = ()
    moved_paths: tuple[OperationPathChange, ...] = ()
    copied_paths: tuple[OperationPathChange, ...] = ()
    renamed_paths: tuple[OperationPathChange, ...] = ()

    @classmethod
    def from_deleted(cls, paths: list[str], folders: list[str] | None = None) -> "OperationMutation":
        return cls(
            deleted_paths=tuple(str(path) for path in paths if str(path or "").strip()),
            deleted_folders=tuple(str(path) for path in list(folders or []) if str(path or "").strip()),
        )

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

    def deleted_keys(self) -> set[str]:
        keys: set[str] = set()
        for path in (*self.deleted_paths, *self.deleted_folders):
            key = path_key(path)
            if key:
                keys.add(key)
        return keys

    def copied_keys(self) -> set[str]:
        return {change.target_key for change in self.copied_paths if change.target_key}


@dataclass(frozen=True)
class OperationViewPolicy:
    mode: RestoreMode = "preserve"
    folder: str = ""
    repair_missing: bool = False
    select_new_items: bool = False
    clear_selection_if_missing: bool = True

    @classmethod
    def preserve(cls) -> "OperationViewPolicy":
        return cls(mode="preserve")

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

    @classmethod
    def category_all(cls) -> "OperationViewPolicy":
        return cls(mode="category_all")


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
