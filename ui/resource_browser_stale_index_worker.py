from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_index_sync import sync_resource_index_scope


class StaleResourceIndexRepairWorker(QObject):
    finished = Signal(object)

    def __init__(self, *, folder: str, recursive: bool, root: str = "") -> None:
        super().__init__()
        self.folder = str(folder or "")
        self.root = str(root or folder or "")
        self.recursive = bool(recursive)

    @Slot()
    def run(self) -> None:
        folder = Path(self.folder)
        root = Path(self.root or self.folder)
        if not folder.is_dir():
            self.finished.emit({
                "folder": self.folder,
                "root": self.root,
                "changed": 0,
                "stale": 0,
                "upserted": 0,
                "total": 0,
                "manifest_written": False,
                "error": "folder does not exist",
            })
            return
        ctx = None
        try:
            ctx = rb_cache.connect_resource_index()
            result = sync_resource_index_scope(
                ctx.conn,
                root=root,
                folder=folder,
                recursive=self.recursive,
            )
            self.finished.emit(result.to_dict())
        except Exception as exc:
            self.finished.emit({
                "folder": self.folder,
                "root": self.root,
                "changed": 0,
                "stale": 0,
                "upserted": 0,
                "total": 0,
                "manifest_written": False,
                "error": str(exc),
            })
        finally:
            if ctx is not None:
                try:
                    ctx.conn.close()
                except Exception:
                    pass
