from __future__ import annotations

import os
from collections import deque
from concurrent.futures import CancelledError, Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from types import SimpleNamespace

from PySide6.QtCore import QObject, Signal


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


class ResourceThumbnailService(QObject):
    ready = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._queue: deque[ThumbnailDecodeRequest] = deque()
        self._queued_keys: set[str] = set()
        self._active: dict[str, Future] = {}
        self._executor: ProcessPoolExecutor | None = None
        self._paused = False

    def worker_limit(self) -> int:
        raw = str(os.environ.get("ONION_RESOURCE_BROWSER_THUMB_THREADS", "") or "").strip()
        try:
            value = int(raw) if raw else 1
        except ValueError:
            value = 1
        return max(1, min(4, value))

    def decode_enabled(self) -> bool:
        flag = str(os.environ.get("ONION_RESOURCE_BROWSER_RAW_THUMB_DECODE", "") or "").strip().lower()
        return flag not in {"0", "false", "no", "off"}

    def queue_size(self) -> int:
        return len(self._queue)

    def active_size(self) -> int:
        return len(self._active)

    def has_key(self, key: str) -> bool:
        text = str(key or "")
        return text in self._queued_keys or text in self._active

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

    def pause(self) -> None:
        self._paused = True
        self._queue.clear()
        self._queued_keys.clear()
        for future in list(self._active.values()):
            if isinstance(future, Future):
                future.cancel()
        self._active.clear()

    def shutdown(self) -> None:
        self.pause()
        executor = self._executor
        if isinstance(executor, ProcessPoolExecutor):
            executor.shutdown(wait=False, cancel_futures=True)
        self._executor = None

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
            future.add_done_callback(
                lambda done_future, queued_request=request: self._on_future_done(
                    done_future,
                    queued_request,
                )
            )

    def _executor_instance(self) -> ProcessPoolExecutor:
        if not isinstance(self._executor, ProcessPoolExecutor):
            self._executor = ProcessPoolExecutor(
                max_workers=self.worker_limit(),
                max_tasks_per_child=60,
            )
        return self._executor

    def _reset_executor(self) -> None:
        executor = self._executor
        self._executor = None
        if isinstance(executor, ProcessPoolExecutor):
            try:
                executor.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass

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

    def _on_future_done(self, future: Future, request: ThumbnailDecodeRequest) -> None:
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


def _decode_painted_thumbnail_rgba(**kwargs):
    from ui.resource_browser_v2.browser.painted_thumbnail_loader import decode_painted_thumbnail_rgba

    return decode_painted_thumbnail_rgba(**kwargs)
