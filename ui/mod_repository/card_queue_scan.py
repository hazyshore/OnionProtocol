"""Background collection of card files dropped from large folders."""

from __future__ import annotations

import os
import pickle
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable, Iterable

from app.i18n import tr
from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QProgressBar

from ui.dialogs import ThemedDialog
from ui.elided_label import ElidedLabel


CardValidator = Callable[[str], tuple[bool, str, dict[str, str]]]

CARD_FOLDER_VALIDATION_WORKERS = 4
CARD_FOLDER_VALIDATION_QUEUE_LIMIT = CARD_FOLDER_VALIDATION_WORKERS * 8
CARD_FOLDER_VALIDATION_STALL_TIMEOUT_SECONDS = 15.0


def _run_card_validator_job(payload: tuple[CardValidator, str]):
    """Run one card validator outside the GUI process when possible."""
    validator, path = payload
    return validator(path)


class CardFolderScanWorker(QObject):
    """Enumerate folders and validate PNG cards without blocking the GUI thread."""

    progress = Signal(int, int, int, int, str)
    finished = Signal(object, object, object, object, bool)
    failed = Signal(str)

    def __init__(self, folders: Iterable[str], validator: CardValidator):
        super().__init__()
        self.folders = [os.path.abspath(str(folder)) for folder in folders if str(folder or "").strip()]
        self.validator = validator
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def _can_use_process_validation(self) -> bool:
        """Only send importable validators to spawned workers."""
        try:
            pickle.dumps(self.validator)
        except Exception:
            return False
        return True

    def _validation_executor(self):
        if not self._can_use_process_validation():
            return None
        try:
            return ProcessPoolExecutor(max_workers=CARD_FOLDER_VALIDATION_WORKERS)
        except Exception:
            return None

    def _collect_validations(
        self,
        pending: dict[Future, str],
        completed: set[Future],
        accepted: list[str],
        metadata: dict[str, dict[str, str]],
        rejected: list[str],
        errors: list[str],
    ) -> int:
        """Collect completed validations without head-of-line blocking."""
        collected = 0
        for future in completed:
            path = pending.pop(future, "")
            if not path:
                continue
            if self._cancel_event.is_set():
                future.cancel()
                continue
            self._collect_validation_result(
                path,
                future,
                accepted,
                metadata,
                rejected,
                errors,
            )
            collected += 1
        return collected

    def _discard_stalled_validations(
        self,
        pending: dict[Future, str],
        rejected: list[str],
    ) -> None:
        reason = tr("modrepo.card_folder_scan.validation_timeout")
        for future, path in list(pending.items()):
            future.cancel()
            rejected.append(f"{Path(path).name}: {reason}")
        pending.clear()

    @staticmethod
    def _collect_validation_result(
        path: str,
        future: Future,
        accepted: list[str],
        metadata: dict[str, dict[str, str]],
        rejected: list[str],
        errors: list[str],
    ) -> None:
        try:
            ok, reason, card_metadata = future.result()
        except Exception as exc:
            errors.append(f"{path}: {exc}")
            return
        if ok:
            accepted.append(path)
            metadata[path] = dict(card_metadata or {})
        else:
            rejected.append(f"{Path(path).name}: {str(reason or '').strip()}")

    @Slot()
    def run(self) -> None:
        accepted: list[str] = []
        metadata: dict[str, dict[str, str]] = {}
        rejected: list[str] = []
        errors: list[str] = []
        scanned_files = 0
        png_files = 0
        last_emit = 0.0
        process_executor = self._validation_executor()
        executor = process_executor or ThreadPoolExecutor(
            max_workers=CARD_FOLDER_VALIDATION_WORKERS,
            thread_name_prefix="card-folder-validate",
        )
        pending_validations: dict[Future, str] = {}
        last_validation_completion = time.monotonic()
        abandon_executor = False
        validation_disabled = False
        try:
            pending = list(reversed(self.folders))
            while pending and not self._cancel_event.is_set():
                current = pending.pop()
                try:
                    with os.scandir(current) as entries:
                        for entry in entries:
                            if self._cancel_event.is_set():
                                break
                            try:
                                if entry.is_dir(follow_symlinks=False):
                                    pending.append(entry.path)
                                    continue
                                if not entry.is_file(follow_symlinks=False):
                                    continue
                                scanned_files += 1
                                path = os.path.normpath(entry.path)
                                if Path(path).suffix.lower() != ".png":
                                    now = time.monotonic()
                                    if scanned_files == 1 or scanned_files % 256 == 0 or now - last_emit >= 0.12:
                                        self.progress.emit(
                                            scanned_files,
                                            png_files,
                                            len(accepted),
                                            len(rejected),
                                            path,
                                        )
                                        last_emit = now
                                    continue
                                png_files += 1
                                if validation_disabled:
                                    rejected.append(
                                        f"{Path(path).name}: "
                                        f"{tr('modrepo.card_folder_scan.validation_timeout')}"
                                    )
                                    continue
                                future = executor.submit(
                                    _run_card_validator_job,
                                    (self.validator, path),
                                )
                                pending_validations[future] = path
                                now = time.monotonic()
                                if scanned_files == 1 or scanned_files % 256 == 0 or now - last_emit >= 0.12:
                                    self.progress.emit(
                                        scanned_files,
                                        png_files,
                                        len(accepted),
                                        len(rejected),
                                        path,
                                    )
                                    last_emit = now
                                while (
                                    len(pending_validations) >= CARD_FOLDER_VALIDATION_QUEUE_LIMIT
                                    and not self._cancel_event.is_set()
                                ):
                                    completed, _pending = wait(
                                        set(pending_validations),
                                        timeout=0.1,
                                        return_when=FIRST_COMPLETED,
                                    )
                                    if completed:
                                        collected = self._collect_validations(
                                            pending_validations,
                                            completed,
                                            accepted,
                                            metadata,
                                            rejected,
                                            errors,
                                        )
                                        if collected:
                                            last_validation_completion = time.monotonic()
                                    else:
                                        self.progress.emit(
                                            scanned_files,
                                            png_files,
                                            len(accepted),
                                            len(rejected),
                                            path,
                                        )
                                        if (
                                            time.monotonic() - last_validation_completion
                                            >= CARD_FOLDER_VALIDATION_STALL_TIMEOUT_SECONDS
                                        ):
                                            self._discard_stalled_validations(
                                                pending_validations,
                                                rejected,
                                            )
                                            abandon_executor = True
                                            validation_disabled = True
                                            break
                            except OSError as exc:
                                errors.append(f"{entry.path}: {exc}")
                except OSError as exc:
                    errors.append(f"{current}: {exc}")

            while pending_validations and not self._cancel_event.is_set():
                completed, _pending = wait(
                    set(pending_validations),
                    timeout=0.1,
                    return_when=FIRST_COMPLETED,
                )
                if completed:
                    collected = self._collect_validations(
                        pending_validations,
                        completed,
                        accepted,
                        metadata,
                        rejected,
                        errors,
                    )
                    if collected:
                        last_validation_completion = time.monotonic()
                else:
                    self.progress.emit(
                        scanned_files,
                        png_files,
                        len(accepted),
                        len(rejected),
                        "",
                    )
                    if (
                        time.monotonic() - last_validation_completion
                        >= CARD_FOLDER_VALIDATION_STALL_TIMEOUT_SECONDS
                    ):
                        self._discard_stalled_validations(
                            pending_validations,
                            rejected,
                        )
                        abandon_executor = True
                        validation_disabled = True
                        break
            if self._cancel_event.is_set():
                for future in pending_validations:
                    future.cancel()

            cancelled = self._cancel_event.is_set()
            self.progress.emit(
                scanned_files,
                png_files,
                len(accepted),
                len(rejected),
                "",
            )
            self.finished.emit(accepted, metadata, rejected, errors, cancelled)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            executor.shutdown(
                wait=not self._cancel_event.is_set() and not abandon_executor,
                cancel_futures=True,
            )


class CardFolderScanBridge(QObject):
    """Marshal worker outcomes onto the GUI thread through QObject affinity."""

    scanFinished = Signal(object, object, object, object, bool)
    scanFailed = Signal(str)
    scanThreadFinished = Signal()

    @Slot(object, object, object, object, bool)
    def receive_finished(
        self,
        accepted,
        metadata,
        rejected,
        errors,
        cancelled: bool,
    ) -> None:
        self.scanFinished.emit(
            accepted,
            metadata,
            rejected,
            errors,
            bool(cancelled),
        )

    @Slot(str)
    def receive_failed(self, error: str) -> None:
        self.scanFailed.emit(str(error or ""))

    @Slot()
    def receive_thread_finished(self) -> None:
        self.scanThreadFinished.emit()


class CardFolderScanDialog(ThemedDialog):
    """Small fixed-size themed dialog used while a folder is being collected."""

    cancelRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(
            parent,
            title=tr("modrepo.card_folder_scan.title"),
        )
        self.setObjectName("ModCardFolderScanDialog")
        self.setFixedSize(560, 218)
        self.setWindowModality(Qt.WindowModality.WindowModal)

        self.status_label = QLabel(tr("modrepo.card_folder_scan.scanning"), self)
        self.status_label.setObjectName("ModCardFolderScanStatus")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(False)
        self.status_label.setToolTip(self.status_label.text())
        self.content_layout.addWidget(self.status_label)

        self.current_path_label = ElidedLabel("", self, Qt.TextElideMode.ElideMiddle)
        self.current_path_label.setObjectName("ModCardFolderScanPath")
        self.current_path_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.current_path_label.setToolTip("")
        self.content_layout.addWidget(self.current_path_label)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("TaskProgressBar")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setTextVisible(False)
        self.content_layout.addWidget(self.progress_bar)

        self.count_label = QLabel("", self)
        self.count_label.setObjectName("ModCardFolderScanCount")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.content_layout.addWidget(self.count_label)

        button_row = QHBoxLayout()
        button_row.setContentsMargins(0, 0, 0, 0)
        button_row.addStretch(1)
        self.cancel_button = QPushButton(tr("dialog.progress.cancel"), self)
        self.cancel_button.setObjectName("SecondaryActionButton")
        self.cancel_button.setProperty("koiOutlinedButton", True)
        self.cancel_button.clicked.connect(self._request_cancel)
        button_row.addWidget(self.cancel_button)
        self.content_layout.addLayout(button_row)

    def _request_cancel(self) -> None:
        if not self.cancel_button.isEnabled():
            return
        self.cancel_button.setEnabled(False)
        self.status_label.setText(tr("modrepo.card_folder_scan.cancelling"))
        self.cancelRequested.emit()
        self.hide()

    def _titlebar_close(self) -> None:
        self._request_cancel()

    @Slot(int, int, int, int, str)
    def update_progress(
        self,
        scanned_files: int,
        png_files: int,
        accepted: int,
        rejected: int,
        current_path: str,
    ) -> None:
        self.status_label.setText(tr("modrepo.card_folder_scan.scanning"))
        self.count_label.setText(
            tr(
                "modrepo.card_folder_scan.count",
                value1=scanned_files,
                value2=png_files,
                value3=accepted,
                value4=rejected,
            )
        )
        self.current_path_label.setText(str(current_path or ""))
        self.current_path_label.setToolTip(str(current_path or ""))

    def mark_finished(self) -> None:
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self.cancel_button.setEnabled(False)

    def begin_queue_add(self, total: int) -> None:
        total_value = max(0, int(total))
        self.status_label.setText(tr("modrepo.card_folder_scan.adding"))
        self.current_path_label.clear()
        self.current_path_label.setToolTip("")
        self.progress_bar.setRange(0, max(1, total_value))
        self.progress_bar.setValue(0)
        self.count_label.setText(
            tr(
                "modrepo.card_folder_scan.adding_count",
                value1=0,
                value2=total_value,
            )
        )
        self.cancel_button.setEnabled(False)

    @Slot(int, int)
    def update_queue_add(self, current: int, total: int) -> None:
        total_value = max(0, int(total))
        current_value = max(0, min(int(current), total_value))
        self.status_label.setText(tr("modrepo.card_folder_scan.adding"))
        self.progress_bar.setRange(0, max(1, total_value))
        self.progress_bar.setValue(current_value)
        self.count_label.setText(
            tr(
                "modrepo.card_folder_scan.adding_count",
                value1=current_value,
                value2=total_value,
            )
        )
