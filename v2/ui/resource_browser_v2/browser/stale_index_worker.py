# 卡片浏览器过期索引 worker：后台检测目录缓存是否需要刷新。
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.index_sync import ResourceIndexSyncRequest, sync_resource_index_request


# 这个类块封装过期资源索引Repairworker，集中维护浏览器 UI 核心的状态和回调。
class StaleResourceIndexRepairWorker(QObject):
    finished = Signal(object)
    progress = Signal(object)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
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

    # 这个函数块负责请求cancel动作，把 UI 入口转换为宿主或后台调用。 这里不能直接修改 Qt UI。
    def request_cancel(self) -> None:
        self._cancelled = True

    # 这个函数块负责判断cancel是否需要执行，集中保留策略条件。 这里不能直接修改 Qt UI。
    def _should_cancel(self) -> bool:
        return bool(self._cancelled)

    # 这个函数块负责处理emit进度，服务浏览器网格、侧栏或详情的当前运行路径。
    def _emit_progress(self, payload: dict[str, object]) -> None:
        self.progress.emit(payload)

    # 这个函数块负责处理run，服务浏览器网格、侧栏或详情的当前运行路径。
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
