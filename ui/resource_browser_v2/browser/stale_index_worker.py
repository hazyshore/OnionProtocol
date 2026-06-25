from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.index_sync import ResourceIndexSyncRequest, sync_resource_index_request


class StaleResourceIndexRepairWorker(QObject):
    finished = Signal(object)
    progress = Signal(object)

    def __init__(
        self,
        *,
        folder: str = "",
        recursive: bool = False,
        root: str = "",
        request: ResourceIndexSyncRequest | dict[str, object] | None = None,
    ) -> None:
        super().__init__()
        if isinstance(request, ResourceIndexSyncRequest):
            self.request = request
        elif isinstance(request, dict):
            self.request = ResourceIndexSyncRequest.from_dict(request)
        else:
            self.request = ResourceIndexSyncRequest.create(
                root=root or folder,
                folder=folder or root,
                recursive=bool(recursive),
            )
        self._cancelled = False

    def request_cancel(self) -> None:
        self._cancelled = True

    def _should_cancel(self) -> bool:
        return bool(self._cancelled)

    def _emit_progress(self, payload: dict[str, object]) -> None:
        self.progress.emit(payload)

    @Slot()
    def run(self) -> None:
        folder = Path(self.request.folder)
        if not folder.is_dir():
            self.finished.emit({
                "folder": self.request.folder,
                "root": self.request.root,
                "reason": self.request.reason,
                "changed": 0,
                "stale": 0,
                "upserted": 0,
                "total": 0,
                "manifest_written": False,
                "cancelled": False,
                "metrics": {},
                "error": "folder does not exist",
            })
            return
        ctx = None
        try:
            ctx = rb_cache.connect_resource_index()
            result = sync_resource_index_request(
                ctx.conn,
                self.request,
                progress_callback=self._emit_progress,
                should_cancel=self._should_cancel,
            )
            self.finished.emit(result.to_dict())
        except Exception as exc:
            self.finished.emit({
                "folder": self.request.folder,
                "root": self.request.root,
                "reason": self.request.reason,
                "changed": 0,
                "stale": 0,
                "upserted": 0,
                "total": 0,
                "manifest_written": False,
                "cancelled": bool(self._cancelled),
                "metrics": {},
                "error": str(exc),
            })
        finally:
            if ctx is not None:
                try:
                    ctx.conn.close()
                except Exception:
                    pass
