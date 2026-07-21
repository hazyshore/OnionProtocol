# 卡片浏览器维护任务：清理过期索引、缩略图和后台刷新状态。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.indexing.scan_worker import _MANAGE_THUMB_BASE_HEIGHT, _write_thumbnail_cache


# 这个类块封装资源浏览器Maintenanceworker，集中维护浏览器 UI 核心的状态和回调。
class _ResourceBrowserMaintenanceWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(str, object)
    failed = Signal(str)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        *,
        mode: str,
        roots: list[str],
        cache_base: str = "",
        thumbnail_dir: str = "",
    ) -> None:
        super().__init__()
        self.mode = str(mode or "")
        self.roots = [str(root or "") for root in roots if str(root or "").strip()]
        self.cache_base = str(cache_base or "")
        self.thumbnail_dir = str(thumbnail_dir or "")
        self._cancelled = False

    # 这个函数块负责请求cancel动作，把 UI 入口转换为宿主或后台调用。
    def request_cancel(self) -> None:
        self._cancelled = True

    # 这个函数块负责处理run，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot()
    def run(self) -> None:
        try:
            if self.mode == "prewarm_thumbnails":
                self._run_thumbnail_prewarm()
            elif self.mode == "cleanup_thumbnails":
                self._run_thumbnail_cleanup()
            elif self.mode == "backfill_personality":
                self._run_personality_backfill()
            else:
                self.failed.emit("Unknown maintenance task")
        except Exception as exc:
            self.failed.emit(str(exc))

    # 这个函数块负责执行缩略图prewarm动作，集中处理选择来源和刷新收尾。
    def _run_thumbnail_prewarm(self) -> None:
        index_ctx = None
        cache_ctx = None
        generated = 0
        skipped = 0
        failed = 0
        try:
            index_ctx = rb_cache.connect_resource_index()
            cache_ctx = rb_cache.connect_for_folder(self.roots[0] if self.roots else "", cache_base=self.cache_base or None)
            total = rb_cache.count_resource_index(index_ctx.conn, roots=self.roots)
            done = 0
            self.progress.emit(0, max(total, 1), tr("card_browser.run_thumbnail_prewarm.text_2ff68e0a93"))
            for root in self.roots:
                offset = 0
                while not self._cancelled:
                    page = rb_cache.query_resource_index_page(
                        index_ctx.conn,
                        root=root,
                        limit=500,
                        offset=offset,
                        include_total=False,
                    )
                    items = list(page.get("items") or [])
                    if not items:
                        break
                    offset += len(items)
                    for raw in items:
                        if self._cancelled:
                            break
                        done += 1
                        path = str(raw.get("path", "") or "") if isinstance(raw, dict) else ""
                        if not path:
                            skipped += 1
                            continue
                        status = _write_thumbnail_cache(cache_ctx.conn, path, cache_ctx.thumbnail_dir)
                        if status == "generated":
                            generated += 1
                        elif status == "failed":
                            failed += 1
                        else:
                            skipped += 1
                        if done == total or done % 25 == 0:
                            self.progress.emit(done, max(total, 1), tr("card_browser.run_thumbnail_prewarm.text_68027e905f", value1=done, value2=total))
                if self._cancelled:
                    break
            result = {
                "generated": generated,
                "skipped": skipped,
                "failed": failed,
                "cancelled": self._cancelled,
            }
            self.finished.emit("prewarm_thumbnails", result)
        finally:
            for ctx in (cache_ctx, index_ctx):
                if ctx is not None:
                    try:
                        ctx.conn.close()
                    except Exception:
                        pass

    # 这个函数块负责执行缩略图cleanup动作，集中处理选择来源和刷新收尾。
    def _run_thumbnail_cleanup(self) -> None:
        cache_ctx = None
        try:
            cache_ctx = rb_cache.connect_for_folder(self.roots[0] if self.roots else "", cache_base=self.cache_base or None)
            self.progress.emit(0, 1, tr("card_browser.run_thumbnail_cleanup.text_e6d7bce787"))
            result = rb_cache.cleanup_thumbnail_cache(
                cache_ctx.conn,
                thumbnail_dir=self.thumbnail_dir or cache_ctx.thumbnail_dir,
                keep_heights={_MANAGE_THUMB_BASE_HEIGHT},
            )
            result["cancelled"] = False
            self.progress.emit(1, 1, tr("card_browser.run_thumbnail_cleanup.text_63a8542577"))
            self.finished.emit("cleanup_thumbnails", result)
        finally:
            if cache_ctx is not None:
                try:
                    cache_ctx.conn.close()
                except Exception:
                    pass

    # 这个函数块负责执行personalitybackfill动作，集中处理选择来源和刷新收尾。
    def _run_personality_backfill(self) -> None:
        index_ctx = None
        try:
            index_ctx = rb_cache.connect_resource_index()
            total = rb_cache.resource_index_missing_personality_count(index_ctx.conn, roots=self.roots)
            if total <= 0:
                self.finished.emit("backfill_personality", {"total": 0, "updated": 0, "cancelled": False})
                return
            self.progress.emit(0, max(total, 1), tr("card_browser.run_personality_backfill.text_63c499a87c"))

            # 这个函数块负责处理进度，服务浏览器网格、侧栏或详情的当前运行路径。
            def progress(current: int, count: int, path: str) -> None:
                self.progress.emit(
                    int(current),
                    max(int(count or total), 1),
                    tr("card_browser.progress.text_5ae4af72b4", value1=int(current), value2=max(int(count or total), 1)),
                )

            result = rb_cache.backfill_resource_index_personality(
                index_ctx.conn,
                roots=self.roots,
                progress_callback=progress,
                cancel_callback=lambda: self._cancelled,
            )
            self.finished.emit("backfill_personality", result)
        finally:
            if index_ctx is not None:
                try:
                    index_ctx.conn.close()
                except Exception:
                    pass


# 这个类块封装资源浏览器MaintenanceUi桥接，集中维护浏览器 UI 核心的状态和回调。
class _ResourceBrowserMaintenanceUiBridge(QObject):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, page):
        super().__init__(page)
        self.page = page

    # 这个函数块负责处理进度事件或后台回调，把外部信号落到当前对象状态。
    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, text: str) -> None:
        self.page._on_maintenance_progress(current, total, text)

    # 这个函数块负责处理完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str, object)
    def on_finished(self, mode: str, result) -> None:
        self.page._on_maintenance_finished(mode, result)

    # 这个函数块负责处理失败事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str)
    def on_failed(self, error: str) -> None:
        self.page._on_maintenance_failed(error)


# 这个类块封装资源浏览器MaintenanceMixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserMaintenanceMixin:
    # 这个函数块负责处理缓存base路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _cache_base_path(self) -> str:
        owner = getattr(self, "owner_window", None)
        paths = getattr(owner, "koi_paths", {}) if owner is not None else {}
        if isinstance(paths, dict):
            return str(paths.get("resource_browser_cache_dir", "") or "")
        return ""

    # 这个函数块负责处理maintenanceroots，服务浏览器网格、侧栏或详情的当前运行路径。
    def _maintenance_roots(self) -> list[str]:
        roots = [str(root or "") for root in self._index_query_roots() if str(root or "").strip()]
        if roots:
            return roots
        if self.folder:
            return [str(Path(self.folder).resolve(strict=False))]
        return []

    # 这个函数块负责启动缩略图prewarmtask流程，准备线程、信号或临时状态。
    def _start_thumbnail_prewarm_task(self, _checked: bool = False) -> None:
        if self._maintenance_thread is not None and self._maintenance_thread.isRunning():
            QMessageBox.information(self, tr("card_browser.start_thumbnail_prewarm_task.text_cb15bbd1ef"), tr("card_browser.start_thumbnail_prewarm_task.text_ada9b98832"))
            return
        roots = self._maintenance_roots()
        if not roots or self._index_cache_conn is None:
            QMessageBox.information(self, tr("card_browser.start_thumbnail_prewarm_task.text_fbed2dd921"), tr("card_browser.start_thumbnail_prewarm_task.text_4be0cc35ab"))
            return
        total = rb_cache.count_resource_index(self._index_cache_conn, roots=roots)
        if total <= 0:
            QMessageBox.information(self, tr("card_browser.start_thumbnail_prewarm_task.text_fbed2dd921"), tr("card_browser.start_thumbnail_prewarm_task.text_28d58ef73a"))
            return
        reply = QMessageBox.question(
            self,
            tr("card_browser.start_thumbnail_prewarm_task.text_a1e93dc1fe"),
            tr("card_browser.start_thumbnail_prewarm_task.text_81613d0477", value1=total),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._start_maintenance_worker("prewarm_thumbnails", roots)

    # 这个函数块负责启动缩略图cleanuptask流程，准备线程、信号或临时状态。
    def _start_thumbnail_cleanup_task(self, _checked: bool = False) -> None:
        if self._maintenance_thread is not None and self._maintenance_thread.isRunning():
            QMessageBox.information(self, tr("card_browser.start_thumbnail_prewarm_task.text_cb15bbd1ef"), tr("card_browser.start_thumbnail_prewarm_task.text_ada9b98832"))
            return
        roots = self._maintenance_roots()
        reply = QMessageBox.question(
            self,
            tr("card_browser.start_thumbnail_cleanup_task.text_abe65bd473"),
            tr("card_browser.start_thumbnail_cleanup_task.text_26f659d0a2"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._start_maintenance_worker("cleanup_thumbnails", roots)

    # 这个函数块负责安排personalitybackfill延迟任务，合并短时间内的重复刷新。
    def _schedule_personality_backfill(self) -> None:
        roots = self._maintenance_roots()
        if not roots or self._index_cache_conn is None:
            return
        root_key = "\n".join(sorted(str(root) for root in roots))
        seen = getattr(self, "_personality_backfill_roots", None)
        if not isinstance(seen, set):
            seen = set()
            self._personality_backfill_roots = seen
        if root_key in seen:
            return
        thread = getattr(self, "_maintenance_thread", None)
        if thread is not None and thread.isRunning():
            QTimer.singleShot(1500, self._schedule_personality_backfill)
            return
        try:
            total = rb_cache.resource_index_missing_personality_count(self._index_cache_conn, roots=roots)
        except Exception:
            return
        if total <= 0:
            seen.add(root_key)
            return
        seen.add(root_key)
        self._start_maintenance_worker("backfill_personality", roots)

    # 这个函数块负责启动maintenanceworker流程，准备线程、信号或临时状态。
    def _start_maintenance_worker(self, mode: str, roots: list[str]) -> None:
        thread = QThread(self)
        worker = _ResourceBrowserMaintenanceWorker(
            mode=mode,
            roots=roots,
            cache_base=self._cache_base_path(),
            thumbnail_dir=str(getattr(self, "_resource_thumbnail_dir", "") or ""),
        )
        worker.moveToThread(thread)
        bridge = _ResourceBrowserMaintenanceUiBridge(self)
        thread.started.connect(worker.run)
        worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(bridge.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._maintenance_thread = thread
        self._maintenance_worker = worker
        self._maintenance_bridge = bridge
        thread.start()

    # 这个函数块负责处理maintenance进度事件或后台回调，把外部信号落到当前对象状态。
    def _on_maintenance_progress(self, current: int, total: int, text: str) -> None:
        self._show_scan_progress(current, total, text)
        mode = str(getattr(getattr(self, "_maintenance_worker", None), "mode", "") or "")
        state = "thumbnail" if mode in {"prewarm_thumbnails", "cleanup_thumbnails"} else "cache"
        self._set_browser_title_status(str(text or tr("card_browser.on_maintenance_progress.text_26f56f64b8")), state, source="maintenance", priority=70)

    # 这个函数块负责处理maintenance完成事件或后台回调，把外部信号落到当前对象状态。
    def _on_maintenance_finished(self, mode: str, result) -> None:
        try:
            self._hide_scan_progress()
            data = dict(result or {}) if isinstance(result, dict) else {}
            if mode == "prewarm_thumbnails":
                text = tr("card_browser.on_maintenance_finished.text_a3b7154c64", value1=int(data.get('generated', 0) or 0), value2=int(data.get('skipped', 0) or 0), value3=int(data.get('failed', 0) or 0))
            elif mode == "backfill_personality":
                text = tr("card_browser.on_maintenance_finished.text_fb6bcfe81e", value1=int(data.get('updated', 0) or 0), value2=int(data.get('skipped', 0) or 0), value3=int(data.get('failed', 0) or 0))
                try:
                    self._load_index_sidebars()
                    self._populate_categories()
                    self._apply_filters()
                except Exception:
                    pass
            else:
                text = tr("card_browser.on_maintenance_finished.text_0ca285e9b3", value1=int(data.get('removed_records', 0) or 0), value2=int(data.get('removed_files', 0) or 0))
            if data.get("cancelled"):
                text = tr("card_browser.on_maintenance_finished.text_a56438c7d8") + text
            self._set_browser_title_status(text, "normal", source="maintenance", priority=60, min_visible_ms=2200)
        finally:
            self._finish_maintenance_thread()

    # 这个函数块负责处理maintenance失败事件或后台回调，把外部信号落到当前对象状态。
    def _on_maintenance_failed(self, error: str) -> None:
        try:
            self._show_scan_progress_error(tr("card_browser.on_maintenance_failed.text_93d492b201", value1=str(error or '').strip()[:180]))
        finally:
            self._finish_maintenance_thread()

    # 这个函数块负责收尾maintenance线程流程，释放临时状态并触发后续刷新。
    def _finish_maintenance_thread(self) -> None:
        thread = self._maintenance_thread

        # 这个函数块负责清理refs状态，避免旧数据影响下一次渲染。
        def clear_refs() -> None:
            if getattr(self, "_maintenance_thread", None) is thread:
                self._maintenance_thread = None
            self._maintenance_worker = None
            self._maintenance_bridge = None

        if thread is not None:
            try:
                if thread.isRunning():
                    thread.finished.connect(clear_refs)
                    thread.quit()
                else:
                    clear_refs()
            except RuntimeError:
                clear_refs()
        else:
            clear_refs()

    # 这个函数块负责处理cancelmaintenancetask，服务浏览器网格、侧栏或详情的当前运行路径。
    def _cancel_maintenance_task(self) -> bool:
        worker = getattr(self, "_maintenance_worker", None)
        thread = getattr(self, "_maintenance_thread", None)
        if worker is None or thread is None or not thread.isRunning():
            return False
        try:
            worker.request_cancel()
            self.scan_progress_bar.setFormat(tr("card_browser.cancel_stream_scan.text_aa2cf26319"))
            self.scan_progress_label.setText(tr("card_browser.cancel_stream_scan.text_767b8412e9"))
        except RuntimeError:
            pass
        return True
