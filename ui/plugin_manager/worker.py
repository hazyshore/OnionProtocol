from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader.character_data import read_card_block_from_path
from core.koi_loader.dependency_reader import extract_plugin_records_from_card
from core.koi_loader.plugin_manager import scan_plugins, set_plugins_enabled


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

    def __init__(self, queue: list[dict[str, str]]) -> None:
        super().__init__()
        self.queue = [dict(item) for item in queue]
        self.cancelled = False

    @Slot()
    def run(self) -> None:
        grouped: dict[tuple[str, str], set[str]] = defaultdict(set)
        try:
            total = len(self.queue)
            for index, item in enumerate(self.queue, start=1):
                if self.cancelled:
                    self.failed.emit("cancelled")
                    return
                path = Path(item["path"])
                self.progress.emit(index, total, str(path))
                try:
                    explicit = extract_plugin_records_from_card(path)
                except Exception:
                    explicit = []
                explicit_guids = {str(req.guid).strip() for req in explicit if str(req.guid).strip()}
                explicit_lower = {value.casefold() for value in explicit_guids}
                for guid in explicit_guids:
                    grouped[(guid.casefold(), "explicit")].add(str(path))
                try:
                    kkex, _raw, _offset = read_card_block_from_path(path, "KKEx")
                    if isinstance(kkex, dict):
                        for key in kkex:
                            guid = str(key).strip()
                            lower = guid.casefold()
                            if guid and lower not in explicit_lower and "universalautoresolver" not in lower and "pluginlist" not in lower:
                                grouped[(lower, "inferred")].add(str(path))
                except Exception:
                    pass
            rows = [
                {"guid": guid, "kind": kind, "cards": sorted(cards), "status": "unscanned"}
                for (guid, kind), cards in sorted(grouped.items())
            ]
            self.finished.emit(rows)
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
