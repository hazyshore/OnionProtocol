# 卡片浏览器扫描 worker：后台解析卡片、依赖和缩略图写入。
from __future__ import annotations


from app.i18n import tr
import os
import queue
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal, Slot
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.card_item_filter import item_should_show_in_card_browser
from core.koi_tools import BatchKoiItem, build_batch_koi_report
from ui.resource_browser_v2.indexing.scan_filters import _manage_item_is_ordinary_png
from ui.resource_browser_v2.browser.image_utils import MAX_PREVIEW_FALLBACK_BYTES, MAX_PREVIEW_SOURCE_PIXELS
from ui.resource_browser_v2.settings import (
    RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT,
    normalize_resource_browser_scan_workers,
)


_MANAGE_SCAN_MAX_FILES = 0
_MANAGE_STREAM_INDEX_BATCH_SIZE = 500
_MANAGE_INDEX_QUEUE_MAX_SIZE = 2000
_MANAGE_REPORT_ITEM_LIMIT = 2000
_MANAGE_SCAN_WORKERS = RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT
_MANAGE_THUMB_BASE_HEIGHT = 168
_MANAGE_THUMB_PAGE_SIZE = 500
_MANAGE_THUMB_BACKGROUND_PAUSE = 0.025
_MANAGE_THUMB_AUTO_PREWARM_LIMIT = 1200

ThumbnailStatusCallback = Callable[[str, str, int, int], None]
ThumbnailWriteStatus = str


# 这个函数块负责处理emit缩略图状态，保持旧扫描数据和 v2 索引服务一致。
def _emit_thumbnail_status(
    callback: ThumbnailStatusCallback | None,
    text: str,
    state: str,
    current: int = 0,
    total: int = 0,
) -> None:
    if callback is None:
        return
    try:
        callback(str(text or ""), str(state or "thumbnail"), int(current), int(total))
    except Exception:
        pass


# 这个函数块负责处理safe图片尺寸，保持旧扫描数据和 v2 索引服务一致。
def _safe_image_size(size: QSize) -> bool:
    if not size.isValid() or size.width() <= 0 or size.height() <= 0:
        return True
    return int(size.width()) * int(size.height()) <= MAX_PREVIEW_SOURCE_PIXELS


# 这个函数块负责读取small图片数据，隐藏底层格式差异。 这里兼容旧卡片管理扫描入口。
def _read_small_image(path: str | Path) -> QImage:
    try:
        if int(Path(path).stat().st_size) > MAX_PREVIEW_FALLBACK_BYTES:
            return QImage()
        return QImage.fromData(Path(path).read_bytes())
    except Exception:
        return QImage()


# 这个函数块负责保存图片atomic数据，统一落盘格式和异常边界。 这里兼容旧卡片管理扫描入口。
def _save_image_atomic(image: QImage, thumb_path: str | Path) -> bool:
    target = Path(thumb_path)
    tmp = target.with_name(f"{target.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not image.save(str(tmp), "PNG"):
            return False
        os.replace(str(tmp), str(target))
        return True
    except Exception:
        return False
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass


# 这个函数块负责处理缩略图目标尺寸，保持旧扫描数据和 v2 索引服务一致。
def _thumbnail_target_size(path: str | Path) -> tuple[QSize, tuple[int, int]]:
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid():
        image = _read_small_image(path)
        if not image.isNull():
            size = image.size()
    width = int(size.width()) if size.isValid() else 252
    height = int(size.height()) if size.isValid() else 352
    width = max(1, width)
    height = max(1, height)
    aspect = max(0.18, min(4.8, width / height))
    target_height = _MANAGE_THUMB_BASE_HEIGHT
    target_width = max(48, min(680, int(round(target_height * aspect))))
    return QSize(target_width, target_height), (width, height)


# 这个函数块负责写入缩略图缓存数据，集中控制落盘时机。 这里兼容旧卡片管理扫描入口。
def _write_thumbnail_cache(
    conn,
    path: str | Path,
    thumbnail_dir: str | Path | None = None,
    *,
    png_size: int | None = None,
    extra_size: int | None = None,
) -> ThumbnailWriteStatus:
    file_path = Path(path)
    if not file_path.is_file():
        return "skipped"
    try:
        target, original_size = _thumbnail_target_size(file_path)
        cached_path = rb_cache.get_thumbnail_path(
            conn, file_path, target.width(), target.height(),
            png_size=png_size, extra_size=extra_size,
        )
        if cached_path:
            if not QImageReader(str(cached_path)).read().isNull():
                return "exists"
            try:
                rb_cache.delete_thumbnail_path(conn, file_path, target.width(), target.height())
            except Exception:
                pass
        reader = QImageReader(str(file_path))
        reader.setAutoTransform(True)
        source_size = reader.size()
        if source_size.isValid():
            if not _safe_image_size(source_size):
                return "skipped"
            scaled_size = QSize(source_size)
            scaled_size.scale(target, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            reader.setScaledSize(scaled_size)
        image = reader.read()
        if image.isNull():
            image = _read_small_image(file_path)
        if image.isNull():
            return "failed"
        if not _safe_image_size(image.size()):
            return "skipped"
        scaled = image.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        out = QImage(target, QImage.Format.Format_ARGB32)
        out.fill(QColor("#1f2029"))
        painter = QPainter(out)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(0, 0, target.width(), target.height()), 8, 8)
            painter.setClipPath(clip)
            x = (target.width() - scaled.width()) // 2
            y = (target.height() - scaled.height()) // 2
            painter.drawImage(x, y, scaled)
        finally:
            painter.end()
        thumb_path = rb_cache.new_thumbnail_path(
            file_path, target.width(), target.height(), thumbnail_dir,
            png_size=png_size, extra_size=extra_size,
        )
        if not _save_image_atomic(out, thumb_path):
            return "failed"
        rb_cache.put_thumbnail_path(
            conn, file_path, target.width(), target.height(), thumb_path,
            png_size=png_size, extra_size=extra_size,
        )
        rb_cache.put_file_record(
            conn,
            file_path,
            width=original_size[0],
            height=original_size[1],
            image_size=f"{original_size[0]} x {original_size[1]}",
            resource_type="",
        )
        return "generated"
    except Exception:
        return "failed"


# 这个函数块负责处理prewarm缩略图缓存background，保持旧扫描数据和 v2 索引服务一致。
def _prewarm_thumbnail_cache_background(
    folder: str,
    index_count: int,
    cache_base: str = "",
    status_callback: ThumbnailStatusCallback | None = None,
    recursive: bool = True,
    index_signature: str = "",
) -> None:
    if int(index_count or 0) <= 0:
        return
    index_ctx = None
    cache_ctx = None
    total = 0
    done = 0
    generated = 0
    failed = 0
    skipped = 0
    signature = str(index_signature or "")
    try:
        if not signature:
            try:
                signature = rb_cache.resource_index_signature(folder, recursive=bool(recursive))
            except Exception:
                signature = ""
        if signature and rb_cache.thumbnail_prewarm_manifest_is_fresh(
            folder,
            recursive=bool(recursive),
            signature=signature,
            index_count=int(index_count or 0),
            thumb_base_height=_MANAGE_THUMB_BASE_HEIGHT,
            cache_base=cache_base or None,
        ):
            return
        index_ctx = rb_cache.connect_resource_index()
        cache_ctx = rb_cache.connect_for_folder(folder, cache_base=cache_base or None)
        total = rb_cache.count_resource_index(index_ctx.conn, root=folder)
        if total <= 0:
            return
        _emit_thumbnail_status(status_callback, tr("card_browser.prewarm_thumbnail_cache_background.text_6c47f2df55"), "thumbnail", 0, total)
        while done < total:
            page = rb_cache.query_resource_index_page(
                index_ctx.conn,
                root=folder,
                limit=_MANAGE_THUMB_PAGE_SIZE,
                offset=done,
                include_total=False,
            )
            items = list(page.get("items") or [])
            if not items:
                break
            for raw in items:
                done += 1
                path = str(raw.get("path", "") or "") if isinstance(raw, dict) else ""
                if not path:
                    continue
                raw_png = raw.get("png_size") if isinstance(raw, dict) else None
                raw_extra = raw.get("extra_size") if isinstance(raw, dict) else None
                png_size = int(raw_png) if isinstance(raw_png, (int, float)) and int(raw_png) > 0 else None
                extra_size = int(raw_extra) if isinstance(raw_extra, (int, float)) and int(raw_extra) >= 0 else None
                write_status = _write_thumbnail_cache(
                    cache_ctx.conn, path, cache_ctx.thumbnail_dir,
                    png_size=png_size, extra_size=extra_size,
                )
                if write_status == "generated":
                    generated += 1
                    _emit_thumbnail_status(
                        status_callback,
                        tr("card_browser.prewarm_thumbnail_cache_background.text_6c47f2df55"),
                        "thumbnail",
                        done,
                        total,
                    )
                elif write_status == "failed":
                    failed += 1
                elif write_status == "skipped":
                    skipped += 1
                if generated > 0 and (done == total or done % 25 == 0):
                    _emit_thumbnail_status(
                        status_callback,
                        tr("card_browser.prewarm_thumbnail_cache_background.text_6c47f2df55"),
                        "thumbnail",
                        done,
                        total,
                    )
                time.sleep(_MANAGE_THUMB_BACKGROUND_PAUSE)
        if signature and failed <= 0:
            rb_cache.write_thumbnail_prewarm_manifest(
                folder,
                recursive=bool(recursive),
                signature=signature,
                index_count=int(index_count or total or 0),
                thumb_base_height=_MANAGE_THUMB_BASE_HEIGHT,
                cache_base=cache_base or None,
            )
    except Exception:
        _emit_thumbnail_status(status_callback, tr("card_browser.prewarm_thumbnail_cache_background.text_578c0fa408"), "warning", done, total)
        return
    finally:
        for ctx in (cache_ctx, index_ctx):
            if ctx is not None:
                try:
                    ctx.conn.close()
                except Exception:
                    pass
        if total > 0:
            if failed > 0:
                _emit_thumbnail_status(status_callback, tr("card_browser.prewarm_thumbnail_cache_background.text_30a07f39fe", value1=failed), "warning", done, total)
            else:
                text = tr("card_browser.prewarm_thumbnail_cache_background.text_a6554b7bd6") if generated else tr("card_browser.prewarm_thumbnail_cache_background.text_4d63bc12a9")
                _emit_thumbnail_status(status_callback, text, "normal", done, total)


# 这个类块封装Batch扫描worker，承接旧卡片管理扫描与 v2 索引服务之间的状态。
class _BatchScanWorker(QObject):
    progress = Signal(int, int, str)
    itemScanned = Signal(object, int, int)
    finished = Signal(object)
    failed = Signal(str)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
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
        cache_base: str = "",
        thumbnail_status_callback: ThumbnailStatusCallback | None = None,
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
        self.scan_workers = normalize_resource_browser_scan_workers(
            _MANAGE_SCAN_WORKERS if scan_workers is None else scan_workers
        )
        self.cache_base = str(cache_base or "").strip()
        self.thumbnail_status_callback = thumbnail_status_callback
        self._cancelled = False
        self._index_count = 0
        self._index_signature = ""
        self._index_queue: queue.Queue[BatchKoiItem | None] | None = None
        self._index_writer_thread: threading.Thread | None = None
        self._thumbnail_prewarm_thread: threading.Thread | None = None
        self._index_writer_ready = threading.Event()
        self._index_writer_error = ""

    # 这个函数块负责处理cancel，保持旧扫描数据和 v2 索引服务一致。
    @Slot()
    def cancel(self):
        self._cancelled = True

    # 这个函数块负责请求cancel动作，把 UI 入口转换为宿主或后台调用。 这里兼容旧卡片管理扫描入口。
    def request_cancel(self) -> None:
        self._cancelled = True

    # 这个函数块负责处理条目should索引，保持旧扫描数据和 v2 索引服务一致。
    def _item_should_index(self, item: BatchKoiItem) -> bool:
        if not item_should_show_in_card_browser(item):
            return False
        if self.filter_ordinary_png and _manage_item_is_ordinary_png(item):
            return False
        if self.card_type_filter in {"character", "coordinate", "scene"}:
            return str(getattr(item, "file_type", "") or "") == self.card_type_filter
        return True

    # 这个函数块负责写入索引batch数据，集中控制落盘时机。 这里兼容旧卡片管理扫描入口。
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

    # 这个函数块负责处理索引writerloop，保持旧扫描数据和 v2 索引服务一致。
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

    # 这个函数块负责启动索引writer流程，准备线程、信号或临时状态。 这里兼容旧卡片管理扫描入口。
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

    # 这个函数块负责停止索引writer流程，确保后续刷新不会继续使用旧状态。 这里兼容旧卡片管理扫描入口。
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
                self._index_writer_error = self._index_writer_error or tr("card_browser.stop_index_writer.text_7efbd99859")
        self._index_queue = None
        self._index_writer_thread = None
        if self._index_writer_error:
            raise RuntimeError(self._index_writer_error)

    # 这个函数块负责处理缩略图目标尺寸，保持旧扫描数据和 v2 索引服务一致。
    def _thumbnail_target_size(self, path: str | Path) -> tuple[QSize, tuple[int, int]]:
        return _thumbnail_target_size(path)

    # 这个函数块负责写入缩略图缓存数据，集中控制落盘时机。 这里兼容旧卡片管理扫描入口。
    def _write_thumbnail_cache(self, conn, path: str | Path, thumbnail_dir: str | Path | None = None) -> ThumbnailWriteStatus:
        return _write_thumbnail_cache(conn, path, thumbnail_dir)

    # 这个函数块负责处理prewarm缩略图缓存，保持旧扫描数据和 v2 索引服务一致。
    def _prewarm_thumbnail_cache(self) -> None:
        _prewarm_thumbnail_cache_background(
            self.folder,
            self._index_count,
            cache_base=self.cache_base,
            status_callback=self.thumbnail_status_callback,
            recursive=self.recursive,
            index_signature=self._index_signature,
        )

    # 这个函数块负责启动缩略图prewarmbackground流程，准备线程、信号或临时状态。 这里兼容旧卡片管理扫描入口。
    def _start_thumbnail_prewarm_background(self) -> None:
        if self._index_count <= 0:
            return
        if self._index_count > _MANAGE_THUMB_AUTO_PREWARM_LIMIT:
            _emit_thumbnail_status(
                self.thumbnail_status_callback,
                tr("card_browser.start_thumbnail_prewarm_background.text_422fbb57ab"),
                "normal",
                0,
                self._index_count,
            )
            return
        if self._thumbnail_prewarm_thread is not None and self._thumbnail_prewarm_thread.is_alive():
            return
        self._thumbnail_prewarm_thread = threading.Thread(
            target=_prewarm_thumbnail_cache_background,
            args=(
                self.folder,
                self._index_count,
                self.cache_base,
                self.thumbnail_status_callback,
                self.recursive,
                self._index_signature,
            ),
            name="koi-card-thumbnail-prewarm",
            daemon=True,
        )
        self._thumbnail_prewarm_thread.start()

    # 这个函数块负责处理已扫描条目事件或后台回调，把外部信号落到当前对象状态。 这里兼容旧卡片管理扫描入口。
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

    # 这个函数块负责处理run，保持旧扫描数据和 v2 索引服务一致。
    @Slot()
    def run(self):
        # 这个函数块负责处理callback，保持旧扫描数据和 v2 索引服务一致。
        def callback(current: int, total: int, path: str) -> bool:
            self.progress.emit(int(current), int(total), str(path))
            return not self._cancelled

        try:
            self.progress.emit(0, 1, tr("card_browser.run.text_9985ebea53"))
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
                tr("card_browser.run.text_f81c46233e"),
            )
            self._stop_index_writer()
            if not self._cancelled:
                try:
                    signature = rb_cache.resource_index_signature(self.folder, recursive=self.recursive)
                    self._index_signature = str(signature or "")
                    rb_cache.write_resource_index_manifest(
                        self.folder,
                        recursive=self.recursive,
                        signature=signature,
                        index_count=self._index_count,
                    )
                except Exception:
                    pass
                self._start_thumbnail_prewarm_background()
            self.progress.emit(
                int(getattr(report, "scanned_files", 0) or 0),
                max(int(getattr(report, "scanned_files", 0) or 0), 1),
                tr("card_browser.run.text_086ac952c7"),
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
