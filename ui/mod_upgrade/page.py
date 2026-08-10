from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QAbstractItemModel, QThread, QUrl, Qt, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QTableView,
    QVBoxLayout,
)

from app.i18n import tr
from core.koi_loader.mod_updater import ModUpdatePlan, list_mod_update_batches
from ui.dialogs import ThemedDialog
from ui.floating_scrollbars import FloatingScrollBars

from .models import ModUpdateFileModel, ModUpdateTaskModel
from .worker import ModUpgradeWorker


def _configured_game(window, game: str) -> tuple[str, str]:
    cfg = getattr(window, "koi_paths", {}) or {}
    return str(cfg.get(f"{game}_root", "") or ""), str(cfg.get(f"{game}_mods", "") or "")


def _display_size(value: int) -> str:
    value = max(0, int(value or 0))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{value} B"
        value /= 1024
    return "0 B"


class ModUpgradePage:
    def __init__(self, window):
        self.window = window
        self.plan: ModUpdatePlan | None = None
        self.thread: QThread | None = None
        self.worker: ModUpgradeWorker | None = None
        self._build()

    def _build(self):
        page = self.window.tab_mod_upgrade
        page.setObjectName("ModUpgradePage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        target, target_layout = self.window.create_card(tr("modupgrade.target"), "KoiSharePanel")
        target_layout.setContentsMargins(18, 14, 18, 14)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.game_combo = QComboBox()
        self.game_combo.setObjectName("ValueComboBox")
        self.game_combo.addItem("KK", "kk")
        self.game_combo.addItem("KKS", "kks")
        self.game_combo.currentIndexChanged.connect(lambda _index: self._refresh_paths())
        self.root_label = QLabel()
        self.root_label.setObjectName("ToolDetailLabel")
        self.mods_label = QLabel()
        self.mods_label.setObjectName("ToolDetailLabel")
        self.status_label = QLabel(tr("modupgrade.simple.ready"))
        self.status_label.setObjectName("ToolHintLabel")
        self.status_label.setWordWrap(True)
        row.addWidget(QLabel(tr("modupgrade.game")))
        row.addWidget(self.game_combo, 0)
        row.addWidget(QLabel(tr("modupgrade.game_root")))
        row.addWidget(self.root_label, 1)
        row.addWidget(QLabel(tr("modupgrade.mods_root")))
        row.addWidget(self.mods_label, 1)
        target_layout.addLayout(row)
        target_layout.addWidget(self.status_label)
        layout.addWidget(target)

        actions, actions_layout = self.window.create_card(tr("modupgrade.simple.sources"), "KoiSharePanel")
        actions_layout.setContentsMargins(18, 14, 18, 14)
        action_row = QHBoxLayout()
        self.check_button = QPushButton(tr("modupgrade.simple.check"))
        self.check_button.setObjectName("PrimaryActionButton")
        self.check_button.clicked.connect(lambda: self.start_check(False))
        self.force_button = QPushButton(tr("modupgrade.simple.force"))
        self.force_button.setObjectName("SecondaryActionButton")
        self.force_button.clicked.connect(lambda: self.start_check(True))
        self.history_button = QPushButton(tr("modupgrade.simple.history"))
        self.history_button.setObjectName("SecondaryActionButton")
        self.history_button.clicked.connect(self.show_history)
        self.cancel_button = QPushButton(tr("modupgrade.cancel"))
        self.cancel_button.setObjectName("SecondaryActionButton")
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.setVisible(False)
        self.source_summary = QLabel(tr("modupgrade.simple.ready"))
        self.source_summary.setObjectName("ToolHintLabel")
        self.source_summary.setWordWrap(True)
        action_row.addWidget(self.check_button)
        action_row.addWidget(self.force_button)
        action_row.addWidget(self.history_button)
        action_row.addWidget(self.cancel_button)
        action_row.addWidget(self.source_summary, 1)
        actions_layout.addLayout(action_row)
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("TaskProgressBar")
        self.progress_bar.setFixedHeight(22)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setVisible(False)
        actions_layout.addWidget(self.progress_bar)
        layout.addWidget(actions)

        tasks_card, tasks_layout = self.window.create_card(tr("modupgrade.simple.tasks"), "KoiSharePanel")
        tasks_layout.setContentsMargins(18, 14, 18, 14)
        task_actions = QHBoxLayout()
        self.select_button = QPushButton(tr("modupgrade.simple.select_safe"))
        self.select_button.setObjectName("SecondaryActionButton")
        self.select_button.clicked.connect(self.select_safe)
        self.clear_button = QPushButton(tr("modupgrade.simple.clear_selection"))
        self.clear_button.setObjectName("SecondaryActionButton")
        self.clear_button.clicked.connect(self.clear_selection)
        self.changed_button = QPushButton(tr("modupgrade.simple.only_changed"))
        self.changed_button.setObjectName("SecondaryActionButton")
        self.changed_button.setCheckable(True)
        self.changed_button.toggled.connect(self._toggle_changed)
        self.apply_button = QPushButton(tr("modupgrade.simple.apply"))
        self.apply_button.setObjectName("PrimaryActionButton")
        self.apply_button.clicked.connect(self.apply)
        self.extra_check = QPushButton(tr("modupgrade.simple.backup_extra"))
        self.extra_check.setObjectName("SecondaryActionButton")
        self.extra_check.setCheckable(True)
        self.extra_check.toggled.connect(self._toggle_extra_selection)
        task_actions.addWidget(self.select_button)
        task_actions.addWidget(self.clear_button)
        task_actions.addWidget(self.changed_button)
        task_actions.addStretch(1)
        task_actions.addWidget(self.extra_check)
        task_actions.addWidget(self.apply_button)
        tasks_layout.addLayout(task_actions)
        self.task_model = ModUpdateTaskModel(self.window)
        self.task_table = QTableView()
        self.task_table.setObjectName("ModUpgradeTaskTable")
        self._configure_table(self.task_table, self.task_model)
        self.task_table.setModel(self.task_model)
        self.task_table.selectionModel().currentChanged.connect(self._task_changed)
        self.task_table.setMinimumHeight(180)
        tasks_layout.addWidget(self.task_table, 1)
        self.task_scrollbars = FloatingScrollBars(self.task_table)
        layout.addWidget(tasks_card, 2)

        files_card, files_layout = self.window.create_card(tr("modupgrade.simple.files"), "KoiSharePanel")
        files_layout.setContentsMargins(18, 14, 18, 14)
        self.file_hint = QLabel(tr("modupgrade.simple.ready"))
        self.file_hint.setObjectName("ToolHintLabel")
        self.file_hint.setWordWrap(True)
        files_layout.addWidget(self.file_hint)
        self.file_model = ModUpdateFileModel(self.window)
        self.file_table = QTableView()
        self.file_table.setObjectName("ModUpgradeFileTable")
        self._configure_table(self.file_table, self.file_model)
        self.file_table.setModel(self.file_model)
        self.file_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_table.customContextMenuRequested.connect(self._file_context_menu)
        files_layout.addWidget(self.file_table, 1)
        self.file_scrollbars = FloatingScrollBars(self.file_table)
        layout.addWidget(files_card, 2)
        self._refresh_paths()
        self._restart_after_apply = False

    @staticmethod
    def _configure_table(table: QTableView, model: QAbstractItemModel):
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(False)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.verticalHeader().setDefaultSectionSize(28)
        header = table.horizontalHeader()
        header.setFixedHeight(28)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(72)
        for column in range(model.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        if table.objectName() == "ModUpgradeTaskTable":
            # Keep the two descriptive columns wide while leaving compact
            # counters readable at the default window size.
            widths = (106, 400, 390, 108, 108, 108, 108, 108)
        else:
            # The file path needs room; the remaining detail columns are
            # intentionally uniform so the table is easy to scan.
            widths = (148, 148, 148, 148, 148, 148, 148)
        for column, width in enumerate(widths):
            if column < model.columnCount() - 1:
                table.setColumnWidth(column, width)

    def _refresh_paths(self):
        root, mods = _configured_game(self.window, self.game_combo.currentData() or "kk")
        self.root_label.setText(root or tr("modupgrade.not_configured"))
        self.mods_label.setText(mods or tr("modupgrade.not_configured"))

    def _toggle_changed(self, value):
        self.task_model.only_changed = bool(value)
        self.task_model.layoutChanged.emit()

    def _toggle_extra_selection(self, value):
        for task in self.task_model.tasks:
            if value and any(item.action == "extra" for item in task.items):
                task.selected = True
            for item in task.items:
                if item.action == "extra":
                    item.selected = bool(value)
        self.file_model.layoutChanged.emit()

    def _selected_game_root(self) -> str:
        root, _mods = _configured_game(self.window, self.game_combo.currentData() or "kk")
        return root

    def _set_busy(self, busy: bool, message: str = ""):
        for button in (self.check_button, self.force_button, self.history_button, self.select_button, self.clear_button, self.changed_button, self.apply_button, self.extra_check):
            button.setEnabled(not busy)
        self.cancel_button.setVisible(busy)
        self.progress_bar.setVisible(busy)
        if not busy:
            self.progress_bar.setValue(0)
        self.status_label.setText(message or (tr("modupgrade.simple.checking", value1="...") if busy else tr("modupgrade.simple.ready")))

    def start_check(self, force: bool):
        if self.thread is not None:
            return
        root = self._selected_game_root()
        if not root or not Path(root).is_dir():
            QMessageBox.warning(self.window, tr("modupgrade.simple.check"), tr("modupgrade.not_configured"))
            return
        self.plan = None
        self._set_busy(True, tr("modupgrade.simple.checking", value1="..."))
        self.thread = QThread(self.window)
        self.worker = ModUpgradeWorker("check", self.game_combo.currentData() or "kk", root, force=force, config=getattr(self.window, "koi_paths", {}))
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_check_finished)
        self.worker.failed.connect(self._on_failed)
        self.thread.finished.connect(self._clear_thread)
        self.thread.start()

    def _on_progress(self, stage, current, total, message):
        if int(total or 0) > 0:
            self.progress_bar.setRange(0, max(1, int(total)))
            self.progress_bar.setValue(min(max(0, int(current)), max(1, int(total))))
        else:
            self.progress_bar.setRange(0, 0)
        if str(stage).startswith("mirror-fallback"):
            text = tr("modupgrade.simple.checking", value1=tr("modupgrade.source_official"))
        elif str(stage).startswith("mirror"):
            text = tr("modupgrade.simple.checking", value1=tr("modupgrade.source_mirror"))
        elif stage == "compare":
            text = tr("modupgrade.simple.comparing", value1=message)
        elif stage == "apply":
            text = tr("modupgrade.simple.applying", value1=message)
        else:
            text = tr("modupgrade.simple.checking", value1="...")
        self.status_label.setText(text)

    def _on_check_finished(self, plan):
        self.plan = plan
        self.task_model.set_tasks(plan.tasks)
        self.file_model.set_task(None)
        source_statuses = {
            "available": "available",
            "error": "error",
            "unsupported": "unsupported",
            "cancelled": "error",
        }
        source_lines = []
        for source in plan.sources:
            status_key = source_statuses.get(str(source.status or "").casefold(), "error")
            source_name = (
                tr("modupgrade.source_mirror")
                if plan.source_mode == "mirror"
                else tr("modupgrade.source_official")
            )
            source_lines.append(f"{tr(f'modupgrade.status.{status_key}')}: {source_name}")
        if plan.source_mode == "official-fallback":
            source_lines = [
                f"{tr('modupgrade.status.available')}: {tr('modupgrade.source_official')}",
                tr("modupgrade.source_fallback"),
            ]
        self.source_summary.setText("\n".join(source_lines) or tr("modupgrade.simple.no_changes"))
        changed = sum(bool(task.changed_items) for task in plan.tasks)
        self.status_label.setText(tr("modupgrade.simple.finished", value1=changed) if changed else tr("modupgrade.simple.no_changes"))
        if plan.errors:
            self.status_label.setText(self.status_label.text() + "\n" + "\n".join(plan.errors[:3]))
        self._finish_thread()

    def _on_failed(self, error):
        self.status_label.setText(tr("modupgrade.check_failed", value1=error))
        QMessageBox.warning(self.window, tr("modupgrade.check"), error)
        self._finish_thread()

    def _finish_thread(self):
        self._set_busy(False, self.status_label.text())
        if self.thread is not None:
            self.thread.quit()

    def _clear_thread(self):
        if self.thread is not None:
            self.thread.deleteLater()
        self.thread = None
        self.worker = None
        if self._restart_after_apply:
            self._restart_after_apply = False
            QTimer.singleShot(0, lambda: self.start_check(False))

    def cancel(self):
        if self.worker is not None:
            self.worker.cancel()
        self.status_label.setText(tr("modupgrade.cancel"))

    def _task_changed(self, current, _previous):
        task = self.task_model.visible_tasks()[current.row()] if current.isValid() and current.row() < len(self.task_model.visible_tasks()) else None
        self.file_model.set_task(task)
        self.file_hint.setText(task.manifest.name if task else tr("modupgrade.simple.ready"))

    def select_safe(self):
        for task in self.task_model.tasks:
            if task.status != "error":
                task.selected = bool(task.changed_items)
                for item in task.items:
                    if item.is_download:
                        item.selected = task.selected
        self.task_model.layoutChanged.emit()

    def clear_selection(self):
        for task in self.task_model.tasks:
            task.selected = False
            for item in task.items:
                if item.is_download or item.action == "extra":
                    item.selected = False
        self.task_model.layoutChanged.emit()
        self.file_model.layoutChanged.emit()

    def apply(self):
        if self.thread is not None or self.plan is None:
            return
        downloads = len(self.plan.selected_items)
        size = sum(item.remote_size for item in self.plan.selected_items)
        extras = [item.target_path for task in self.plan.tasks for item in task.items if item.action == "extra" and item.selected]
        if not downloads and not extras:
            QMessageBox.information(self.window, tr("modupgrade.simple.apply"), tr("modupgrade.simple.no_changes"))
            return
        if extras:
            text = tr("modupgrade.simple.confirm_extra", value1=len(extras))
        else:
            text = tr("modupgrade.simple.confirm_text", value1=downloads, value2=_display_size(size))
        if QMessageBox.question(self.window, tr("modupgrade.confirm"), text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        root = self._selected_game_root()
        self._set_busy(True, tr("modupgrade.simple.applying", value1="Modpack"))
        self.thread = QThread(self.window)
        self.worker = ModUpgradeWorker("apply", self.game_combo.currentData() or "kk", root, plan=self.plan, config=getattr(self.window, "koi_paths", {}), extra_paths=extras)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_apply_finished)
        self.worker.failed.connect(self._on_failed)
        self.thread.finished.connect(self._clear_thread)
        self.thread.start()

    def _on_apply_finished(self, batch):
        self.status_label.setText(tr("modupgrade.apply_finished", value1=batch.status))
        self._restart_after_apply = True
        self._finish_thread()

    def _file_context_menu(self, position):
        index = self.file_table.indexAt(position)
        if not index.isValid():
            return
        item = self.file_model.items[index.row()]
        path = Path(item.target_path)
        if not path.exists():
            return
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(path)])
        elif hasattr(self.window, "open_path_in_explorer"):
            self.window.open_path_in_explorer(str(path.parent), tr("modupgrade.files"))
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def show_history(self):
        root = self._selected_game_root()
        dialog = ThemedDialog(self.window, title=tr("modupgrade.history"))
        dialog.setFixedSize(760, 440)
        layout = QVBoxLayout(dialog.content_frame)
        listing = QListWidget()
        batches = list_mod_update_batches(root) if root else []
        for batch in batches:
            listing.addItem(f"{batch.get('batch_id', '')}  |  {batch.get('game', '').upper()}  |  {batch.get('status', '')}  |  {len(batch.get('items') or [])}")
        if not batches:
            listing.addItem(tr("modupgrade.no_history"))
        layout.addWidget(listing, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        restore = QPushButton(tr("modupgrade.restore"))
        buttons.addButton(restore, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(dialog.reject)
        restore.clicked.connect(lambda: self.restore_batch(dialog, listing, batches))
        layout.addWidget(buttons)
        dialog.exec()

    def restore_batch(self, dialog, listing, batches):
        row = listing.currentRow()
        if row < 0 or row >= len(batches):
            return
        dialog.close()
        self._set_busy(True, tr("modupgrade.applying", value1="restore"))
        self.thread = QThread(self.window)
        self.worker = ModUpgradeWorker("restore", batches[row].get("game", "kk"), batches[row].get("game_root", ""), batch_path=batches[row].get("manifest_path", ""))
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(lambda batch: self._on_restore_finished(batch))
        self.worker.failed.connect(self._on_failed)
        self.thread.finished.connect(self._clear_thread)
        self.thread.start()

    def _on_restore_finished(self, batch):
        self.status_label.setText(tr("modupgrade.restore_finished", value1=batch.status))
        self._finish_thread()


def setup_mod_upgrade_page(window):
    controller = ModUpgradePage(window)
    window.mod_upgrade_controller = controller
