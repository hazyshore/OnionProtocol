# 卡片浏览器操作模型：定义文件操作同步结果和配置对象。
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ui.resource_browser_v2.browser.view_state import OperationMutation


# 这个类块封装资源操作同步配置，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceOperationSyncConfig:
    folder: str = ""
    cache_base: str = ""
    index_roots: tuple[str, ...] = ()

    # 这个函数块负责处理根目录用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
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


# 这个类块封装资源操作Storage结果，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceOperationStorageResult:
    changed_index: int = 0
    dirty_roots: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


# 这个类块封装资源操作结果，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceOperationResult:
    operation_type: str
    raw: dict = field(default_factory=dict)
    mutation: OperationMutation = field(default_factory=OperationMutation)
    storage: ResourceOperationStorageResult = field(default_factory=ResourceOperationStorageResult)

    # 这个函数块负责处理到dict，服务浏览器网格、侧栏或详情的当前运行路径。
    def to_dict(self) -> dict:
        data = dict(self.raw or {})
        data["operation_type"] = self.operation_type
        data["mutation"] = self.mutation
        data["storage"] = self.storage
        return data
