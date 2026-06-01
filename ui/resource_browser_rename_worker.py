from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from ui.resource_browser_path_utils import rename_path_on_disk, resolved_path_key


@dataclass(frozen=True)
class RenameOperationTask:
    source: Path
    target: Path
    is_dir: bool


class RenameOperationWorker(QObject):
    ready = Signal(int)
    progress = Signal(int, int, str)
    finished = Signal(object)

    def __init__(
        self,
        *,
        source: str | Path | None = None,
        target: str | Path | None = None,
        is_dir: bool = False,
        operations: list[dict] | None = None,
    ) -> None:
        super().__init__()
        self.tasks = self._build_tasks(
            source=source,
            target=target,
            is_dir=is_dir,
            operations=operations,
        )
        self._canceled = False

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

    @Slot()
    def cancel(self) -> None:
        self._canceled = True

    @Slot()
    def run(self) -> None:
        result = {
            "completed": [],
            "skipped": [],
            "errors": [],
            "failed": [],
            "canceled": False,
        }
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
        self.finished.emit(result)
