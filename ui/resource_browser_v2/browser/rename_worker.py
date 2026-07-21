# 卡片浏览器重命名 worker：后台执行磁盘重命名并同步索引结果。
from __future__ import annotations


from app.i18n import tr
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from ui.resource_browser_v2.browser.path_utils import rename_path_on_disk, resolved_path_key
from ui.resource_browser_v2.browser.operation_backend import (
    merge_storage_results,
    sync_completed_file_operation_storage,
)
from ui.resource_browser_v2.browser.operation_models import ResourceOperationSyncConfig
from ui.resource_browser_v2.browser.view_state import OperationMutation


# 这个类块封装重命名操作Task，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class RenameOperationTask:
    source: Path
    target: Path
    is_dir: bool


# 这个类块封装重命名操作worker，集中维护浏览器 UI 核心的状态和回调。
class RenameOperationWorker(QObject):
    ready = Signal(int)
    progress = Signal(int, int, str)
    finished = Signal(object)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        *,
        source: str | Path | None = None,
        target: str | Path | None = None,
        is_dir: bool = False,
        operations: list[dict] | None = None,
        sync_config: ResourceOperationSyncConfig | None = None,
    ) -> None:
        super().__init__()
        self.tasks = self._build_tasks(
            source=source,
            target=target,
            is_dir=is_dir,
            operations=operations,
        )
        self.sync_config = sync_config
        self._canceled = False

    # 这个函数块负责构建tasks数据或控件，供后续渲染和操作复用。 这里不能直接修改 Qt UI。
    def _build_tasks(
        self,
        *,
        source: str | Path | None,
        target: str | Path | None,
        is_dir: bool,
        operations: list[dict] | None,
    ) -> list[RenameOperationTask]:
        raw_operations = list(operations or [])
        if not raw_operations and source is not None and target is not None:
            raw_operations = [{"source": source, "target": target, "is_dir": is_dir}]

        tasks: list[RenameOperationTask] = []
        seen_sources: set[str] = set()
        for item in raw_operations:
            if not isinstance(item, dict):
                continue
            raw_source = item.get("source")
            raw_target = item.get("target")
            if raw_source is None or raw_target is None:
                continue
            source_path = Path(raw_source)
            target_path = Path(raw_target)
            source_key = resolved_path_key(source_path)
            if not source_key or source_key in seen_sources:
                continue
            seen_sources.add(source_key)
            tasks.append(
                RenameOperationTask(
                    source=source_path,
                    target=target_path,
                    is_dir=bool(item.get("is_dir")),
                )
            )
        return tasks

    # 这个函数块负责处理cancel，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot()
    def cancel(self) -> None:
        self._canceled = True

    # 这个函数块负责处理run，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot()
    def run(self) -> None:
        result = {
            "completed": [],
            "skipped": [],
            "errors": [],
            "failed": [],
            "canceled": False,
            "mutation": OperationMutation(),
            "storage": merge_storage_results([]),
        }
        storage_results = []
        total = max(1, len(self.tasks))
        self.ready.emit(total)
        done = 0
        for task in self.tasks:
            if self._canceled:
                result["canceled"] = True
                break
            if not task.source.exists():
                result["errors"].append(f"{task.source.name}: source does not exist")
                result["failed"].append({
                    "source": str(task.source),
                    "target": str(task.target),
                    "is_dir": task.is_dir,
                })
                done += 1
                self.progress.emit(done, total, task.source.name)
                continue
            if resolved_path_key(task.source) == resolved_path_key(task.target) and task.source.name == task.target.name:
                result["skipped"].append(f"{task.source.name}: unchanged")
                done += 1
                self.progress.emit(done, total, task.source.name)
                continue
            if task.target.exists() and resolved_path_key(task.source) != resolved_path_key(task.target):
                result["errors"].append(f"{task.source.name}: target already exists")
                result["failed"].append({
                    "source": str(task.source),
                    "target": str(task.target),
                    "is_dir": task.is_dir,
                })
                done += 1
                self.progress.emit(done, total, task.target.name)
                continue
            try:
                rename_path_on_disk(
                    task.source,
                    task.target,
                    temp_prefix=".onion_rename_folder" if task.is_dir else ".onion_rename",
                )
                result["completed"].append({
                    "source": str(task.source),
                    "target": str(task.target),
                    "is_dir": task.is_dir,
                })
                if self.sync_config is not None:
                    self.progress.emit(done, total, tr("card_browser.run.text_f8a7a904b5", value1=task.target.name))
                    storage_results.append(
                        sync_completed_file_operation_storage(
                            self.sync_config,
                            task.source,
                            task.target,
                            is_dir=task.is_dir,
                            mode="move",
                        )
                    )
                done += 1
                self.progress.emit(done, total, task.target.name)
            except Exception as exc:
                result["errors"].append(f"{task.source.name}: {exc}")
                result["failed"].append({
                    "source": str(task.source),
                    "target": str(task.target),
                    "is_dir": task.is_dir,
                })
                done += 1
                self.progress.emit(done, total, task.source.name)
        if self._canceled:
            result["canceled"] = True
        completed = [item for item in result["completed"] if isinstance(item, dict)]
        result["mutation"] = OperationMutation.from_completed_rename_items(completed)
        result["storage"] = merge_storage_results(storage_results)
        result["errors"].extend(result["storage"].errors)
        self.finished.emit(result)
