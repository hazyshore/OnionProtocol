# 卡片浏览器 manifest worker：后台刷新目录索引 manifest。
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader import resource_browser_cache as rb_cache


# 这个类块封装资源索引manifest刷新worker，集中维护浏览器 UI 核心的状态和回调。
class ResourceIndexManifestRefreshWorker(QObject):
    """Recompute manifest signatures off the GUI thread after precise ops.

    Precise in-app file operations already update the index rows correctly, so
    this worker only re-stamps each affected root's manifest (a stat-only tree
    walk via ``resource_index_signature`` + an SQL count) so the next
    folder-open is a genuine clean hit instead of a parse-heavy full diff.
    """

    finished = Signal(object)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, roots: list[str]) -> None:
        super().__init__()
        seen: set[str] = set()
        self._roots: list[str] = []
        for root in roots:
            text = str(root or "").strip()
            if text and text not in seen:
                seen.add(text)
                self._roots.append(text)

    # 这个函数块负责处理run，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot()
    def run(self) -> None:
        refreshed: list[str] = []
        ctx = None
        try:
            ctx = rb_cache.connect_resource_index()
            for root in self._roots:
                if not Path(root).is_dir():
                    continue
                try:
                    if rb_cache.refresh_resource_index_manifest(root, recursive=None, conn=ctx.conn):
                        refreshed.append(root)
                except Exception:
                    continue
        except Exception:
            pass
        finally:
            if ctx is not None:
                try:
                    ctx.conn.close()
                except Exception:
                    pass
        self.finished.emit({"refreshed": refreshed})
