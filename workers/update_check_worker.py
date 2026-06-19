from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from core.update_checker import check_for_updates


class UpdateCheckWorker(QThread):
    finished_result = Signal(object, bool)

    def __init__(self, config: dict, *, silent: bool = True, parent=None):
        super().__init__(parent)
        self.config = dict(config or {})
        self.silent = bool(silent)

    def run(self):
        result = check_for_updates(self.config)
        self.finished_result.emit(result, self.silent)
