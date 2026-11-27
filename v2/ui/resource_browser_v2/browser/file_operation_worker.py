# 卡片浏览器文件操作 worker：在线程中执行复制、移动和批量变更。
from __future__ import annotations


from app.i18n import tr
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from ui.resource_browser_v2.browser.path_utils import path_is_inside, resolved_path_key, unique_destination
from ui.resource_browser_v2.browser.operation_backend import (
    merge_storage_results,
    sync_completed_file_operation_storage,
)
from ui.resource_browser_v2.browser.operation_models import ResourceOperationSyncConfig
from ui.resource_browser_v2.browser.view_state import OperationMutation


CONFLICT_AUTO_RENAME = "auto_rename"
CONFLICT_SKIP = "skip"
CONFLICT_OVERWRITE = "overwrite"


# 这个函数块负责处理toplevelconflicts，服务浏览器网格、侧栏或详情的当前运行路径。
def top_level_conflicts(sources: list[str | Path], target_folder: str | Path) -> list[Path]:
    target_root = Path(target_folder)
    conflicts: list[Path] = []
    seen: set[str] = set()
    for raw in sources:
        source = Path(raw)
        if not source.exists():
            continue
        target = target_root / source.name
        key = resolved_path_key(target)
        if key in seen:
            continue
        seen.add(key)
        if target.exists():
            conflicts.append(target)
    return conflicts


# 这个函数块负责处理toplevelconflictpairs，服务浏览器网格、侧栏或详情的当前运行路径。
def top_level_conflict_pairs(sources: list[str | Path], target_folder: str | Path) -> list[tuple[Path, Path]]:
    target_root = Path(target_folder)
    conflicts: list[tuple[Path, Path]] = []
    seen: set[str] = set()
    for raw in sources:
        source = Path(raw)
        if not source.exists():
            continue
        target = target_root / source.name
        key = resolved_path_key(target)
        if key in seen:
            continue
        seen.add(key)
        if target.exists():
            conflicts.append((source, target))
    return conflicts


# 这个类块封装文件操作Task，集中维护浏览器 UI 核心的状态和回调。
@dataclass
class FileOperationTask:
    source: Path
    target: Path
    is_dir: bool
    units: int
    conflict_policy: str


# 这个类块封装文件操作worker，集中维护浏览器 UI 核心的状态和回调。
class FileOperationWorker(QObject):
    ready = Signal(int)
    progress = Signal(int, int, str)
    finished = Signal(object)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        *,
        sources: list[str | Path],
        target_folder: str | Path,
        mode: str,
        conflict_policy: str = CONFLICT_AUTO_RENAME,
        conflict_policy_by_source: dict[str, str] | None = None,
        sync_config: ResourceOperationSyncConfig | None = None,
    ) -> None:
        super().__init__()
        self.sources = [Path(path) for path in sources]
        self.target_folder = Path(target_folder)
        self.mode = "move" if str(mode).lower() == "move" else "copy"
        self.conflict_policy = str(conflict_policy or CONFLICT_AUTO_RENAME)
        self.conflict_policy_by_source = {
            resolved_path_key(key): str(value or self.conflict_policy)
            for key, value in dict(conflict_policy_by_source or {}).items()
            if str(key or "").strip()
        }
        self.sync_config = sync_config
        self._canceled = False

    # 这个函数块负责处理cancel，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot()
    def cancel(self) -> None:
        self._canceled = True

    # 这个函数块负责处理run，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot()
    def run(self) -> None:
        result = {
            "mode": self.mode,
            "target_folder": str(self.target_folder),
            "completed": [],
            "skipped": [],
            "errors": [],
            "failed": [],
            "canceled": False,
            "mutation": OperationMutation(),
            "storage": merge_storage_results([]),
        }
        storage_results = []
        done = 0
        try:
            tasks = self._build_tasks(result)
            total = max(1, sum(task.units for task in tasks))
            self.ready.emit(total)
            for task in tasks:
                if self._canceled:
                    result["canceled"] = True
                    break
                try:
                    if task.is_dir:
                        done = self._run_dir_task(task, done, total)
                    else:
                        done = self._run_file_task(task, done, total)
                    completed_item = {
                        "source": str(task.source),
                        "target": str(task.target),
                        "is_dir": task.is_dir,
                        "mode": self.mode,
                    }
                    result["completed"].append(completed_item)
                    if self.sync_config is not None:
                        self.progress.emit(done, total, tr("card_browser.run.text_f8a7a904b5", value1=task.target.name))
                        storage_results.append(
                            sync_completed_file_operation_storage(
                                self.sync_config,
                                task.source,
                                task.target,
                                is_dir=task.is_dir,
                                mode=self.mode,
                            )
                        )
                except Exception as exc:
                    result["errors"].append(f"{task.source.name}: {exc}")
                    result["failed"].append({
                        "source": str(task.source),
                        "target": str(task.target),
                        "is_dir": task.is_dir,
                        "mode": self.mode,
                    })
            if self._canceled:
                result["canceled"] = True
        except Exception as exc:
            result["errors"].append(str(exc))
        completed_items = [item for item in result["completed"] if isinstance(item, dict)]
        result["mutation"] = OperationMutation.from_completed_file_items(completed_items, mode=self.mode)
        result["storage"] = merge_storage_results(storage_results)
        result["errors"].extend(result["storage"].errors)
        self.finished.emit(result)

    # 这个函数块负责构建tasks数据或控件，供后续渲染和操作复用。 这里不能直接修改 Qt UI。
    def _build_tasks(self, result: dict) -> list[FileOperationTask]:
        if not self.target_folder.is_dir():
            raise ValueError(f"Target folder does not exist: {self.target_folder}")

        tasks: list[FileOperationTask] = []
        reserved: set[str] = set()
        seen_sources: set[str] = set()
        target_root = self.target_folder.resolve(strict=False)
        for source in self.sources:
            if not source.exists():
                result["skipped"].append(f"{source}: source does not exist")
                continue
            source_key = resolved_path_key(source)
            if source_key in seen_sources:
                continue
            seen_sources.add(source_key)
            source_resolved = source.resolve(strict=False)
            if source_resolved == target_root:
                result["skipped"].append(f"{source.name}: already at target")
                continue
            if source.is_dir() and path_is_inside(target_root, source_resolved):
                result["errors"].append(f"{source.name}: cannot copy or move into itself")
                continue
            if self.mode == "move":
                try:
                    if source.parent.resolve(strict=False) == target_root:
                        result["skipped"].append(f"{source.name}: already at target")
                        continue
                except Exception:
                    pass

            target = self.target_folder / source.name
            target_key = resolved_path_key(target)
            source_policy = self.conflict_policy_by_source.get(source_key, self.conflict_policy)
            if target_key == source_key and self.mode == "copy":
                if source_policy == CONFLICT_SKIP:
                    result["skipped"].append(f"{source.name}: target exists")
                    continue
                # Never let overwrite delete the source when copying inside its own folder.
                target = unique_destination(self.target_folder, source, reserved)
            elif target_key in reserved or target.exists():
                if source_policy == CONFLICT_SKIP:
                    result["skipped"].append(f"{source.name}: target exists")
                    continue
                if source_policy == CONFLICT_OVERWRITE:
                    reserved.add(target_key)
                else:
                    target = unique_destination(self.target_folder, source, reserved)
            else:
                reserved.add(target_key)

            tasks.append(
                FileOperationTask(
                    source=source,
                    target=target,
                    is_dir=source.is_dir(),
                    units=self._count_units(source),
                    conflict_policy=source_policy,
                )
            )
        return tasks

    # 这个函数块负责处理countunits，服务浏览器网格、侧栏或详情的当前运行路径。
    def _count_units(self, source: Path) -> int:
        if source.is_file():
            return 1
        if not source.is_dir():
            return 1
        count = 1
        try:
            for _root, dirs, files in os.walk(source):
                count += len(dirs) + len(files)
        except Exception:
            return 1
        return max(1, count)

    # 这个函数块负责处理prepareoverwrite目标，服务浏览器网格、侧栏或详情的当前运行路径。
    def _prepare_overwrite_target(self, target: Path, conflict_policy: str) -> None:
        if conflict_policy != CONFLICT_OVERWRITE or not target.exists():
            return
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()

    # 这个函数块负责执行文件task动作，集中处理选择来源和刷新收尾。 这里不能直接修改 Qt UI。
    def _run_file_task(self, task: FileOperationTask, done: int, total: int) -> int:
        self._prepare_overwrite_target(task.target, task.conflict_policy)
        task.target.parent.mkdir(parents=True, exist_ok=True)
        if self.mode == "move":
            shutil.move(str(task.source), str(task.target))
        else:
            shutil.copy2(str(task.source), str(task.target))
        done += 1
        self.progress.emit(done, total, task.target.name)
        return done

    # 这个函数块负责执行目录task动作，集中处理选择来源和刷新收尾。 这里不能直接修改 Qt UI。
    def _run_dir_task(self, task: FileOperationTask, done: int, total: int) -> int:
        self._prepare_overwrite_target(task.target, task.conflict_policy)
        if self.mode == "move":
            shutil.move(str(task.source), str(task.target))
            done = min(total, done + task.units)
            self.progress.emit(done, total, task.target.name)
            return done

        task.target.mkdir(parents=True, exist_ok=True)
        done += 1
        self.progress.emit(min(done, total), total, task.target.name)
        source_root = task.source.resolve(strict=False)
        for root, dirs, files in os.walk(task.source):
            if self._canceled:
                return done
            root_path = Path(root)
            rel = root_path.resolve(strict=False).relative_to(source_root)
            target_root = task.target / rel
            for dirname in dirs:
                if self._canceled:
                    return done
                (target_root / dirname).mkdir(parents=True, exist_ok=True)
                done += 1
                self.progress.emit(min(done, total), total, dirname)
            for filename in files:
                if self._canceled:
                    return done
                src_file = root_path / filename
                dst_file = target_root / filename
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                if dst_file.exists() and task.conflict_policy == CONFLICT_OVERWRITE:
                    if dst_file.is_dir():
                        shutil.rmtree(dst_file)
                    else:
                        dst_file.unlink()
                elif dst_file.exists():
                    dst_file = unique_destination(dst_file.parent, src_file, set())
                shutil.copy2(str(src_file), str(dst_file))
                done += 1
                self.progress.emit(min(done, total), total, filename)
        return done
