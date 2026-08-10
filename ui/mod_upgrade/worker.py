from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader.mod_updater import (
    ModUpdatePlan,
    apply_mod_update,
    discover_mod_updates,
    restore_mod_update_batch,
)
from core.koi_loader.mod_update_mirror import (
    DEFAULT_MOD_UPDATE_MIRROR_URL,
    discover_mod_updates_from_mirror,
)


class ModUpgradeWorker(QObject):
    progress = Signal(str, int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, mode: str, game: str, game_root: str, *, force=False, plan=None, config=None, batch_path="", extra_paths=()):
        super().__init__()
        self.mode = mode
        self.game = game
        self.game_root = game_root
        self.force = force
        self.plan = plan
        self.config = dict(config or {})
        self.batch_path = batch_path
        self.extra_paths = tuple(extra_paths or ())
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    @Slot()
    def run(self):
        try:
            if self.mode == "check":
                cache_path = self.config.get("zipmod_index_dir") or None
                mirror_url = str(
                    self.config.get("mod_update_mirror_index_url")
                    or DEFAULT_MOD_UPDATE_MIRROR_URL
                ).strip()
                try:
                    result = discover_mod_updates_from_mirror(
                        self.game,
                        self.game_root,
                        index_url=mirror_url,
                        cache_path=cache_path,
                        force_refresh=self.force,
                        progress_callback=self._progress,
                        cancel_callback=lambda: self.cancelled,
                    )
                except Exception as mirror_error:
                    if self.cancelled:
                        result = ModUpdatePlan(
                            self.game,
                            self.game_root,
                            cancelled=True,
                            source_mode="mirror",
                        )
                        self.finished.emit(result)
                        return
                    self._progress("mirror-fallback", 0, 0, str(mirror_error))
                    result = discover_mod_updates(
                        self.game,
                        self.game_root,
                        cache_path=cache_path,
                        force_refresh=self.force,
                        progress_callback=self._progress,
                        cancel_callback=lambda: self.cancelled,
                    )
                    result.source_mode = "official-fallback"
                    result.source_error = str(mirror_error)
            elif self.mode == "apply":
                result = apply_mod_update(self.plan, selected_extra_paths=self.extra_paths, config=self.config, progress_callback=self._progress, cancel_callback=lambda: self.cancelled)
            elif self.mode == "restore":
                result = restore_mod_update_batch(self.batch_path, cancel_callback=lambda: self.cancelled)
            else:
                raise ValueError(f"Unknown update mode: {self.mode}")
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))

    def _progress(self, stage: str, current: int, total: int, message: str):
        self.progress.emit(str(stage), int(current), int(total), str(message))
        return not self.cancelled
