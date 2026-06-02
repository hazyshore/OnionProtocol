from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import shutil
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from ui.resource_browser_path_utils import resolved_path_key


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

    def __init__(self, *, paths: list[str | Path], recycle: bool = True) -> None:
        super().__init__()
        self.paths = [Path(path) for path in paths]
        self.recycle = bool(recycle)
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
        self.finished.emit(result)
