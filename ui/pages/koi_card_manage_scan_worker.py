from __future__ import annotations

import queue
import threading

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_tools import BatchKoiItem, build_batch_koi_report
from ui.pages.koi_card_manage_scan_filters import _manage_item_is_ordinary_png


_MANAGE_SCAN_MAX_FILES = 0
_MANAGE_STREAM_INDEX_BATCH_SIZE = 500
_MANAGE_INDEX_QUEUE_MAX_SIZE = 2000
_MANAGE_REPORT_ITEM_LIMIT = 2000
_MANAGE_SCAN_WORKERS = 6


class _BatchScanWorker(QObject):
    progress = Signal(int, int, str)
    itemScanned = Signal(object, int, int)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        folder: str,
        recursive: bool,
        game: str,
        mods: str,
        repo: str,
        check_dependencies: bool,
        mods_by_game: dict[str, str] | None = None,
        reusable_items: dict[str, BatchKoiItem] | None = None,
        filter_ordinary_png: bool = True,
        card_type_filter: str = "all",
        scan_workers: int | None = None,
    ):
        super().__init__()
        self.folder = folder
        self.recursive = recursive
        self.game = game
        self.mods = mods
        self.repo = repo
        self.check_dependencies = check_dependencies
        self.mods_by_game = dict(mods_by_game or {})
        self.reusable_items = dict(reusable_items or {})
        self.filter_ordinary_png = bool(filter_ordinary_png)
        self.card_type_filter = str(card_type_filter or "all").strip().lower()
        self.scan_workers = int(scan_workers or _MANAGE_SCAN_WORKERS)
        self._cancelled = False
        self._index_count = 0
        self._index_queue: queue.Queue[BatchKoiItem | None] | None = None
        self._index_writer_thread: threading.Thread | None = None
        self._index_writer_ready = threading.Event()
        self._index_writer_error = ""

    @Slot()
    def cancel(self):
        self._cancelled = True

    def request_cancel(self) -> None:
        self._cancelled = True

    def _item_should_index(self, item: BatchKoiItem) -> bool:
        if self.filter_ordinary_png and _manage_item_is_ordinary_png(item):
            return False
        if self.card_type_filter in {"character", "coordinate", "scene"}:
            return str(getattr(item, "file_type", "") or "") == self.card_type_filter
        return True

    def _write_index_batch(self, conn, batch: list[BatchKoiItem]) -> None:
        if not batch:
            return
        self._index_count += rb_cache.put_resource_index_items(
            conn,
            root=self.folder,
            recursive=self.recursive,
            items=[item.to_dict() for item in batch],
            replace_root=False,
        )

    def _index_writer_loop(self) -> None:
        ctx = None
        buffer: list[BatchKoiItem] = []
        try:
            ctx = rb_cache.connect_resource_index()
            rb_cache.reset_resource_index(ctx.conn, root=self.folder)
            self._index_writer_ready.set()
            while True:
                item = self._index_queue.get() if self._index_queue is not None else None
                try:
                    if item is None:
                        break
                    if self._item_should_index(item):
                        buffer.append(item)
                    if len(buffer) >= _MANAGE_STREAM_INDEX_BATCH_SIZE:
                        self._write_index_batch(ctx.conn, buffer)
                        buffer = []
                finally:
                    if self._index_queue is not None:
                        self._index_queue.task_done()
            self._write_index_batch(ctx.conn, buffer)
            self._index_count = rb_cache.refresh_resource_index_root_count(ctx.conn, root=self.folder)
        except Exception as exc:
            self._index_writer_error = str(exc)
            self._index_writer_ready.set()
        finally:
            if ctx is not None:
                try:
                    ctx.conn.close()
                except Exception:
                    pass

    def _start_index_writer(self) -> None:
        self._index_count = 0
        self._index_writer_error = ""
        self._index_writer_ready.clear()
        self._index_queue = queue.Queue(maxsize=_MANAGE_INDEX_QUEUE_MAX_SIZE)
        self._index_writer_thread = threading.Thread(
            target=self._index_writer_loop,
            name="koi-card-index-writer",
            daemon=True,
        )
        self._index_writer_thread.start()
        self._index_writer_ready.wait()
        if self._index_writer_error:
            raise RuntimeError(self._index_writer_error)

    def _stop_index_writer(self) -> None:
        q = self._index_queue
        thread = self._index_writer_thread
        if q is not None:
            while True:
                try:
                    q.put(None, timeout=0.2)
                    break
                except queue.Full:
                    if self._index_writer_error:
                        break
                    continue
        if thread is not None:
            thread.join(timeout=30)
            if thread.is_alive():
                self._index_writer_error = self._index_writer_error or "\u8d44\u6e90\u7d22\u5f15\u5199\u5165\u7ebf\u7a0b\u672a\u80fd\u53ca\u65f6\u7ed3\u675f\u3002"
        self._index_queue = None
        self._index_writer_thread = None
        if self._index_writer_error:
            raise RuntimeError(self._index_writer_error)

    def _on_scanned_item(self, item: BatchKoiItem, _current: int, _total: int) -> None:
        if self._item_should_index(item):
            self.itemScanned.emit(item, int(_current), int(_total))
        if self._index_writer_error or self._index_queue is None:
            return
        while not self._cancelled:
            try:
                self._index_queue.put(item, timeout=0.2)
                return
            except queue.Full:
                if self._index_writer_error:
                    return

    @Slot()
    def run(self):
        def callback(current: int, total: int, path: str) -> bool:
            self.progress.emit(int(current), int(total), str(path))
            return not self._cancelled

        try:
            self.progress.emit(0, 1, "\u6b63\u5728\u5efa\u7acb\u8d44\u6e90\u7d22\u5f15...")
            self._start_index_writer()
            report = build_batch_koi_report(
                self.folder,
                recursive=self.recursive,
                game=self.game,
                game_mods_path=self.mods,
                game_mods_paths_by_game=self.mods_by_game,
                repository_path=self.repo,
                check_dependencies=self.check_dependencies,
                max_files=_MANAGE_SCAN_MAX_FILES,
                reusable_items=self.reusable_items,
                progress_callback=callback,
                item_callback=self._on_scanned_item,
                report_item_limit=_MANAGE_REPORT_ITEM_LIMIT,
                scan_workers=self.scan_workers,
            )
            self.progress.emit(
                int(getattr(report, "scanned_files", 0) or 0),
                max(int(getattr(report, "scanned_files", 0) or 0), 1),
                "\u6b63\u5728\u5199\u5165\u8d44\u6e90\u7d22\u5f15...",
            )
            self._stop_index_writer()
            if not self._cancelled:
                try:
                    signature = rb_cache.resource_index_signature(self.folder, recursive=self.recursive)
                    rb_cache.write_resource_index_manifest(
                        self.folder,
                        recursive=self.recursive,
                        signature=signature,
                        index_count=self._index_count,
                    )
                except Exception:
                    pass
            self.progress.emit(
                int(getattr(report, "scanned_files", 0) or 0),
                max(int(getattr(report, "scanned_files", 0) or 0), 1),
                "\u6b63\u5728\u5b8c\u6210\u626b\u63cf...",
            )
            setattr(report, "_manage_stream_index_count", self._index_count)
            self.finished.emit(report)
        except Exception as exc:  # pragma: no cover - UI safety net
            self.failed.emit(str(exc))
        finally:
            if self._index_writer_thread is not None:
                try:
                    self._stop_index_writer()
                except Exception:
                    pass
