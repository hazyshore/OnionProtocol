from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ui.resource_browser_v2.browser.path_utils import path_key


@dataclass(frozen=True)
class PendingDeleteScope:
    file_keys: frozenset[str] = field(default_factory=frozenset)
    folder_keys: frozenset[str] = field(default_factory=frozenset)

    @property
    def empty(self) -> bool:
        return not self.file_keys and not self.folder_keys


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


def merge_pending_delete_scope(current: PendingDeleteScope, addition: PendingDeleteScope) -> PendingDeleteScope:
    return PendingDeleteScope(
        frozenset(set(current.file_keys) | set(addition.file_keys)),
        frozenset(set(current.folder_keys) | set(addition.folder_keys)),
    )


def subtract_pending_delete_scope(current: PendingDeleteScope, removal: PendingDeleteScope) -> PendingDeleteScope:
    return PendingDeleteScope(
        frozenset(set(current.file_keys) - set(removal.file_keys)),
        frozenset(set(current.folder_keys) - set(removal.folder_keys)),
    )


def path_is_pending_delete(path: str | Path, scope: PendingDeleteScope) -> bool:
    key = path_key(path)
    if not key:
        return False
    if key in scope.file_keys or key in scope.folder_keys:
        return True
    return any(key.startswith(folder_key + "/") for folder_key in scope.folder_keys if folder_key)
