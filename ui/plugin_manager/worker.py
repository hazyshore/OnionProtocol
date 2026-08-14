from __future__ import annotations

from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path
import time

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader.dependency_reader import extract_card_plugin_dependency_guids_job
from core.koi_loader.plugin_manager import scan_plugins, set_plugins_enabled


PLUGIN_REQUIREMENT_PROCESS_THRESHOLD = 12
PLUGIN_REQUIREMENT_PROCESS_WORKERS = 1
PLUGIN_REQUIREMENT_PROGRESS_INTERVAL = 0.075


class PluginScanWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str, str)

    def __init__(self, game: str, config: dict) -> None:
        super().__init__()
        self.game = game
        self.config = dict(config or {})
        self.cancelled = False

    @Slot()
    def run(self) -> None:
        try:
            result = scan_plugins(
                self.game,
                self.config,
                progress_callback=lambda current, total, path: self.progress.emit(current, total, path),
                cancel_check=lambda: self.cancelled,
            )
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(getattr(exc, "code", "scan_failed")), str(exc))

    @Slot()
    def cancel(self) -> None:
        self.cancelled = True


class PluginRequirementWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        queue: list[dict[str, str]],
        cache: dict[tuple[str, int, int], dict[str, tuple[str, ...]]] | None = None,
    ) -> None:
        super().__init__()
        self.queue = [dict(item) for item in queue]
        self.cache = dict(cache or {})
        self.cancelled = False

    @Slot()
    def run(self) -> None:
        grouped: dict[tuple[str, str], set[str]] = defaultdict(set)
        cache_updates: dict[tuple[str, int, int], dict[str, tuple[str, ...]]] = {}
        try:
            total = len(self.queue)
            processed = 0
            last_progress = 0.0
            pending_jobs: list[tuple[int, str, str, tuple[str, int, int]]] = []

            def add_result(path: str, explicit: tuple[str, ...], inferred: tuple[str, ...]) -> None:
                explicit_lower = {str(value).strip().casefold() for value in explicit if str(value).strip()}
                for guid in explicit_lower:
                    grouped[(guid, "explicit")].add(str(path))
                for guid in inferred:
                    lower = str(guid).strip().casefold()
                    if lower and lower not in explicit_lower:
                        grouped[(lower, "inferred")].add(str(path))

            def report_progress(path: str, *, force: bool = False) -> None:
                nonlocal processed, last_progress
                processed += 1
                now = time.monotonic()
                if force or processed == total or now - last_progress >= PLUGIN_REQUIREMENT_PROGRESS_INTERVAL:
                    last_progress = now
                    self.progress.emit(processed, total, str(path))

            for index, item in enumerate(self.queue, start=1):
                path = Path(item["path"])
                try:
                    stat = path.stat()
                    cache_key = (str(path.resolve(strict=False)).casefold(), int(stat.st_size), int(stat.st_mtime_ns))
                except OSError:
                    cache_key = (str(path.resolve(strict=False)).casefold(), -1, -1)
                cached = self.cache.get(cache_key)
                if cached is not None:
                    add_result(str(path), tuple(cached.get("explicit") or ()), tuple(cached.get("inferred") or ()))
                    report_progress(str(path))
                    continue
                pending_jobs.append((index, str(path), str(item.get("file_type") or ""), cache_key))

            def consume(result) -> None:
                _index, path, explicit, inferred, cache_key, error = result
                if not error:
                    summary = {"explicit": tuple(explicit), "inferred": tuple(inferred)}
                    cache_updates[cache_key] = summary
                    add_result(path, summary["explicit"], summary["inferred"])
                report_progress(path, force=bool(error))

            if pending_jobs and len(pending_jobs) >= PLUGIN_REQUIREMENT_PROCESS_THRESHOLD:
                executor = ProcessPoolExecutor(max_workers=PLUGIN_REQUIREMENT_PROCESS_WORKERS)
                try:
                    futures = {
                        executor.submit(extract_card_plugin_dependency_guids_job, job)
                        for job in pending_jobs
                    }
                    while futures:
                        if self.cancelled:
                            for future in futures:
                                future.cancel()
                            self.failed.emit("cancelled")
                            return
                        completed, _pending = wait(futures, timeout=0.1, return_when=FIRST_COMPLETED)
                        for future in completed:
                            futures.remove(future)
                            consume(future.result())
                finally:
                    executor.shutdown(wait=not self.cancelled, cancel_futures=True)
            else:
                for job in pending_jobs:
                    if self.cancelled:
                        self.failed.emit("cancelled")
                        return
                    consume(extract_card_plugin_dependency_guids_job(job))
            rows = [
                {"guid": guid, "kind": kind, "cards": sorted(cards), "status": "unscanned"}
                for (guid, kind), cards in sorted(grouped.items())
            ]
            self.finished.emit({"rows": rows, "cache_updates": cache_updates})
        except Exception as exc:
            self.failed.emit(str(exc))

    @Slot()
    def cancel(self) -> None:
        self.cancelled = True


class PluginToggleWorker(QObject):
    finished = Signal(object, bool, object, object, str, str)
    failed = Signal(object, bool, str, str)

    def __init__(self, record, enabled: bool, game: str, config: dict) -> None:
        super().__init__()
        self.record = record
        self.enabled = bool(enabled)
        self.game = str(game)
        self.config = dict(config or {})

    @Slot()
    def run(self) -> None:
        try:
            batch = set_plugins_enabled(
                [self.record],
                self.enabled,
                game=self.game,
                config=self.config,
            )
        except Exception as exc:
            self.failed.emit(
                self.record,
                self.enabled,
                str(getattr(exc, "code", "operation_failed")),
                str(exc),
            )
            return

        try:
            result = scan_plugins(self.game, self.config)
            self.finished.emit(self.record, self.enabled, batch, result, "", "")
        except Exception as exc:
            self.finished.emit(
                self.record,
                self.enabled,
                batch,
                None,
                str(getattr(exc, "code", "scan_failed")),
                str(exc),
            )
