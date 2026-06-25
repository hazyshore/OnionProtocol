from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ui.resource_browser_v2.browser.view_state import OperationMutation


@dataclass(frozen=True)
class ResourceOperationSyncConfig:
    folder: str = ""
    cache_base: str = ""
    index_roots: tuple[str, ...] = ()

    def root_for_path(self, path: str | Path) -> tuple[str, bool]:
        target = Path(path).resolve(strict=False)
        best = ""
        for raw in self.index_roots:
            if not str(raw or "").strip():
                continue
            root = Path(raw).resolve(strict=False)
            try:
                if target == root or root in target.parents:
                    if not best or len(str(root)) > len(best):
                        best = str(root)
            except Exception:
                continue
        if best:
            return best, True
        if self.folder:
            folder = Path(self.folder).resolve(strict=False)
            try:
                if target == folder or folder in target.parents:
                    return str(folder), True
            except Exception:
                pass
        return str(target.parent), True


@dataclass(frozen=True)
class ResourceOperationStorageResult:
    changed_index: int = 0
    dirty_roots: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResourceOperationResult:
    operation_type: str
    raw: dict = field(default_factory=dict)
    mutation: OperationMutation = field(default_factory=OperationMutation)
    storage: ResourceOperationStorageResult = field(default_factory=ResourceOperationStorageResult)

    def to_dict(self) -> dict:
        data = dict(self.raw or {})
        data["operation_type"] = self.operation_type
        data["mutation"] = self.mutation
        data["storage"] = self.storage
        return data
