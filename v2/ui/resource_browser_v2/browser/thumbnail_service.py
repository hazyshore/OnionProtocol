# 卡片浏览器缩略图服务：隔离缩略图解码 worker 和请求队列。
from __future__ import annotations

import os
import sys
from collections import deque
from concurrent.futures import CancelledError, Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from types import SimpleNamespace

from PySide6.QtCore import QObject, Qt, Signal, Slot


# 这个类块封装缩略图Decode请求，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ThumbnailDecodeRequest:
    path: str
    key: str
    width: int
    height: int
    generation: int
    session: int
    background_color: str
    priority: int = 0


# 这个类块封装资源缩略图Service，集中维护浏览器 UI 核心的状态和回调。
class ResourceThumbnailService(QObject):
    ready = Signal(object)
    _future_done = Signal(object, object)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._queue: deque[ThumbnailDecodeRequest] = deque()
        self._queued_keys: set[str] = set()
        self._active: dict[str, Future] = {}
        self._executor: ProcessPoolExecutor | None = None
        self._paused = False
        self._future_done.connect(self._handle_future_done, Qt.ConnectionType.QueuedConnection)

    # 这个函数块负责处理worker限制，服务浏览器网格、侧栏或详情的当前运行路径。
    def worker_limit(self) -> int:
        raw = str(os.environ.get("ONION_RESOURCE_BROWSER_THUMB_THREADS", "") or "").strip()
        try:
            value = int(raw) if raw else 1
        except ValueError:
            value = 1
        return max(1, min(4, value))

    # 这个函数块负责处理decodeenabled，服务浏览器网格、侧栏或详情的当前运行路径。
    def decode_enabled(self) -> bool:
        flag = str(os.environ.get("ONION_RESOURCE_BROWSER_RAW_THUMB_DECODE", "") or "").strip().lower()
        return flag not in {"0", "false", "no", "off"}

    # 这个函数块负责加入尺寸队列，延后处理以避免阻塞滚动和渲染。
    def queue_size(self) -> int:
        return len(self._queue)

    # 这个函数块负责处理active尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
    def active_size(self) -> int:
        return len(self._active)

    # 这个函数块负责判断键是否存在，避免调用方重复写空值检查。
    def has_key(self, key: str) -> bool:
        text = str(key or "")
        return text in self._queued_keys or text in self._active

    # 这个函数块负责处理请求，服务浏览器网格、侧栏或详情的当前运行路径。
    def request(self, request: ThumbnailDecodeRequest) -> bool:
        if not self.decode_enabled():
            return False
        key = str(request.key or "")
        if not key or self.has_key(key):
            return False
        if self._paused:
            self._paused = False
        if int(request.priority or 0) > 0:
            self._queue.appendleft(request)
        else:
            self._queue.append(request)
        self._queued_keys.add(key)
        self.start()
        return True

    # 这个函数块负责处理pause，服务浏览器网格、侧栏或详情的当前运行路径。
    def pause(self) -> None:
        self._paused = True
        self._queue.clear()
        self._queued_keys.clear()
        for future in list(self._active.values()):
            if isinstance(future, Future):
                future.cancel()
        self._active.clear()

    # 这个函数块负责处理关闭，服务浏览器网格、侧栏或详情的当前运行路径。
    def shutdown(self) -> None:
        self.pause()
        executor = self._executor
        if isinstance(executor, ProcessPoolExecutor):
            executor.shutdown(wait=False, cancel_futures=True)
        self._executor = None

    # 这个函数块负责处理启动，服务浏览器网格、侧栏或详情的当前运行路径。
    def start(self) -> None:
        if self._paused:
            return
        limit = self.worker_limit()
        while self._queue and len(self._active) < limit:
            request = self._queue.popleft()
            self._queued_keys.discard(request.key)
            if request.key in self._active:
                continue
            future = self._executor_instance().submit(
                _decode_painted_thumbnail_rgba,
                path=request.path,
                key=request.key,
                width=request.width,
                height=request.height,
                generation=request.generation,
                session=request.session,
                background_color=request.background_color,
            )
            self._active[request.key] = future
            future.add_done_callback(lambda done_future, queued_request=request: self._post_future_done(done_future, queued_request))

    # 这个函数块负责处理executorinstance，服务浏览器网格、侧栏或详情的当前运行路径。
    def _executor_instance(self) -> ProcessPoolExecutor:
        if not isinstance(self._executor, ProcessPoolExecutor):
            self._executor = ProcessPoolExecutor(
                max_workers=self.worker_limit(),
                max_tasks_per_child=60,
                initializer=_init_thumbnail_worker_process,
            )
        return self._executor

    # 这个函数块负责处理resetexecutor，服务浏览器网格、侧栏或详情的当前运行路径。
    def _reset_executor(self) -> None:
        executor = self._executor
        self._executor = None
        if isinstance(executor, ProcessPoolExecutor):
            try:
                executor.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass

    # 这个函数块负责处理error结果，服务浏览器网格、侧栏或详情的当前运行路径。
    def _error_result(self, request: ThumbnailDecodeRequest, error: str) -> object:
        return SimpleNamespace(
            path=request.path,
            key=request.key,
            width=max(1, int(request.width)),
            height=max(1, int(request.height)),
            generation=int(request.generation),
            session=int(request.session),
            data=b"",
            bytes_per_line=0,
            image_width=0,
            image_height=0,
            error=str(error or "failed"),
            ok=False,
        )

    # 这个函数块负责从Future回调线程投递完成事件，不直接操作Qt对象状态。
    def _post_future_done(self, future: Future, request: ThumbnailDecodeRequest) -> None:
        try:
            self._future_done.emit(future, request)
        except RuntimeError:
            pass

    # 这个函数块负责处理futuredone事件；Future线程只投递信号，状态变更必须回到Qt所属线程。
    @Slot(object, object)
    def _handle_future_done(self, future: Future, request: ThumbnailDecodeRequest) -> None:
        if self._active.get(request.key) is not future:
            return
        self._active.pop(request.key, None)
        try:
            result = future.result()
        except CancelledError:
            result = self._error_result(request, "cancelled")
        except BrokenProcessPool:
            self._reset_executor()
            result = self._error_result(request, "process-crashed")
        except Exception as exc:
            result = self._error_result(request, type(exc).__name__)
        try:
            self.ready.emit(result)
        except RuntimeError:
            pass
        self.start()


# 这个函数块负责处理decode绘制模式缩略图rgba，服务浏览器网格、侧栏或详情的当前运行路径。
def _decode_painted_thumbnail_rgba(**kwargs):
    from ui.resource_browser_v2.browser.painted_thumbnail_loader import decode_painted_thumbnail_rgba

    return decode_painted_thumbnail_rgba(**kwargs)


# 这个函数块负责初始化缩略图worker进程优先级，避免后台解码和主界面抢CPU。
def _init_thumbnail_worker_process() -> None:
    if not sys.platform.startswith("win"):
        return
    priority = str(os.environ.get("ONION_RESOURCE_BROWSER_THUMB_PROCESS_PRIORITY", "below_normal") or "").strip().lower()
    classes = {
        "idle": 0x00000040,
        "below_normal": 0x00004000,
        "normal": 0x00000020,
    }
    priority_class = classes.get(priority)
    if priority_class is None or priority == "normal":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), priority_class)
    except Exception:
        pass
