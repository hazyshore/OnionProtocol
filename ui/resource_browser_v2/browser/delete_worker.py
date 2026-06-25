from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import shutil
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from ui.resource_browser_v2.browser.path_utils import resolved_path_key
from ui.resource_browser_v2.browser.operation_backend import sync_deleted_paths_storage
from ui.resource_browser_v2.browser.operation_models import ResourceOperationStorageResult, ResourceOperationSyncConfig
from ui.resource_browser_v2.browser.view_state import OperationMutation


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.wintypes.HWND),
        ("wFunc", ctypes.wintypes.UINT),
        ("pFrom", ctypes.wintypes.LPCWSTR),
        ("pTo", ctypes.wintypes.LPCWSTR),
        ("fFlags", ctypes.wintypes.USHORT),
        ("fAnyOperationsAborted", ctypes.wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.wintypes.LPCWSTR),
    ]


def move_path_to_recycle_bin(path: str | Path) -> bool:
    if os.name != "nt":
        return False
    target = Path(path)
    if not target.exists():
        return True
    op = _SHFILEOPSTRUCTW()
    op.hwnd = 0
    op.wFunc = 3  # FO_DELETE
    op.pFrom = str(target) + "\0\0"
    op.pTo = None
    op.fFlags = 0x0040 | 0x0010 | 0x0400  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return result == 0 and not bool(op.fAnyOperationsAborted)


def delete_path(path: str | Path, *, recycle: bool = True) -> None:
    target = Path(path)
    if not target.exists():
        return
    if recycle and move_path_to_recycle_bin(target):
        if not target.exists():
            return
        raise OSError("system reported recycle-bin deletion success, but the path still exists")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    if target.exists():
        raise OSError("delete operation finished, but the path still exists")


class DeleteOperationWorker(QObject):
    ready = Signal(int)
    progress = Signal(int, int, str)
    finished = Signal(object)

    def __init__(
        self,
        *,
        paths: list[str | Path],
        recycle: bool = True,
        sync_config: ResourceOperationSyncConfig | None = None,
    ) -> None:
        super().__init__()
        self.paths = [Path(path) for path in paths]
        self.recycle = bool(recycle)
        self.sync_config = sync_config
        self._canceled = False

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
            "mutation": OperationMutation(),
            "storage": ResourceOperationStorageResult(),
        }
        seen: set[str] = set()
        paths: list[Path] = []
        for path in self.paths:
            key = resolved_path_key(path)
            if not key or key in seen:
                continue
            seen.add(key)
            paths.append(path)

        total = max(1, len(paths))
        self.ready.emit(total)
        done = 0
        for path in paths:
            if self._canceled:
                result["canceled"] = True
                break
            if not path.exists():
                result["skipped"].append(f"{path}: does not exist")
                done += 1
                self.progress.emit(done, total, path.name)
                continue
            is_dir = path.is_dir()
            try:
                delete_path(path, recycle=self.recycle)
                result["completed"].append(
                    {
                        "source": str(path),
                        "is_dir": is_dir,
                    }
                )
            except Exception as exc:
                result["errors"].append(f"{path.name}: {exc}")
                result["failed"].append({
                    "source": str(path),
                    "is_dir": is_dir,
                })
            done += 1
            self.progress.emit(done, total, path.name)
        if self._canceled:
            result["canceled"] = True
        completed = [item for item in result["completed"] if isinstance(item, dict)]
        deleted_paths = [str(item.get("source") or "") for item in completed if str(item.get("source") or "").strip()]
        deleted_folders = [
            str(item.get("source") or "")
            for item in completed
            if bool(item.get("is_dir")) and str(item.get("source") or "").strip()
        ]
        result["mutation"] = OperationMutation.from_deleted(deleted_paths, deleted_folders)
        if self.sync_config is not None and deleted_paths:
            self.progress.emit(done, total, "同步索引")
            result["storage"] = sync_deleted_paths_storage(self.sync_config, deleted_paths, folders=deleted_folders)
            result["errors"].extend(result["storage"].errors)
        self.finished.emit(result)
