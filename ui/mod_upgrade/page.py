from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QAbstractItemModel, QThread, QUrl, Qt, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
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
        layout.setSpacing(10)

        target, target_layout = self.window.create_card(tr("modupgrade.target"), "KoiSharePanel")
        target.setObjectName("ModUpgradeTargetCard")
        target_layout.setContentsMargins(18, 12, 18, 12)
        target_layout.setSpacing(10)

        target_row = QHBoxLayout()
        target_row.setSpacing(18)

        game_block = QFrame()
        game_block.setObjectName("ModUpgradeGameBlock")
        game_layout = QVBoxLayout(game_block)
        game_layout.setContentsMargins(0, 0, 0, 0)
        game_layout.setSpacing(4)
        game_caption = QLabel(tr("modupgrade.game"))
        game_caption.setObjectName("ModUpgradeFieldCaption")
        self.game_combo = QComboBox()
        self.game_combo.setObjectName("ValueComboBox")
        self.game_combo.addItem("KK", "kk")
        self.game_combo.addItem("KKS", "kks")
        self.game_combo.currentIndexChanged.connect(lambda _index: self._refresh_paths())
        self.game_combo.setMinimumWidth(94)
        game_layout.addWidget(game_caption)
        game_layout.addWidget(self.game_combo)

        paths = QFrame()
        paths.setObjectName("ModUpgradePaths")
        paths_layout = QGridLayout(paths)
        paths_layout.setContentsMargins(0, 0, 0, 0)
        paths_layout.setHorizontalSpacing(10)
        paths_layout.setVerticalSpacing(5)
        root_caption = QLabel(tr("modupgrade.game_root"))
        root_caption.setObjectName("ModUpgradeFieldCaption")
        mods_caption = QLabel(tr("modupgrade.mods_root"))
        mods_caption.setObjectName("ModUpgradeFieldCaption")
        self.root_label = QLabel()
        self.root_label.setObjectName("ModUpgradePath")
        self.root_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.root_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.mods_label = QLabel()
        self.mods_label.setObjectName("ModUpgradePath")
        self.mods_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.mods_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        paths_layout.addWidget(root_caption, 0, 0)
        paths_layout.addWidget(self.root_label, 0, 1)
        paths_layout.addWidget(mods_caption, 1, 0)
        paths_layout.addWidget(self.mods_label, 1, 1)
        paths_layout.setColumnStretch(1, 1)

        target_actions = QHBoxLayout()
        target_actions.setSpacing(8)
        self.history_button = QPushButton(tr("modupgrade.simple.history"))
        self.history_button.setObjectName("SecondaryActionButton")
        self.history_button.clicked.connect(self.show_history)
        self.force_button = QPushButton(tr("modupgrade.simple.force"))
        self.force_button.setObjectName("SecondaryActionButton")
        self.force_button.clicked.connect(lambda: self.start_check(True))
        self.check_button = QPushButton(tr("modupgrade.simple.check"))
        self.check_button.setObjectName("PrimaryActionButton")
        self.check_button.clicked.connect(lambda: self.start_check(False))
        self.check_button.setMinimumWidth(128)
        target_actions.addWidget(self.history_button)
        target_actions.addWidget(self.force_button)
        target_actions.addWidget(self.check_button)

        target_row.addWidget(game_block)
        target_row.addWidget(paths, 1)
        target_row.addLayout(target_actions)
        target_layout.addLayout(target_row)

        status_bar = QFrame()
        status_bar.setObjectName("ModUpgradeStatusBar")
        status_layout = QHBoxLayout(status_bar)
        status_layout.setContentsMargins(10, 6, 10, 6)
        status_layout.setSpacing(8)
        self.status_dot = QLabel("●")
        self.status_dot.setObjectName("ModUpgradeStatusDot")
        self.status_dot.setProperty("statusTone", "idle")
        self.status_label = QLabel(tr("modupgrade.simple.ready"))
        self.status_label.setObjectName("ModUpgradeStatusText")
        self.status_label.setWordWrap(True)
        self.cancel_button = QPushButton(tr("modupgrade.cancel"))
        self.cancel_button.setObjectName("SecondaryActionButton")
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.setVisible(False)
        self.source_summary = QLabel()
        self.source_summary.setObjectName("ModUpgradeSourceBadge")
        self.source_summary.setText(tr("modupgrade.simple.source_waiting"))
        self.source_summary.setProperty("sourceTone", "idle")
        status_layout.addWidget(self.status_dot)
        status_layout.addWidget(self.status_label, 1)
        status_layout.addWidget(self.source_summary)
        status_layout.addWidget(self.cancel_button)
        target_layout.addWidget(status_bar)
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("TaskProgressBar")
        self.progress_bar.setFixedHeight(18)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setVisible(False)
        target_layout.addWidget(self.progress_bar)
        layout.addWidget(target)

        summary_rail = QFrame()
        summary_rail.setObjectName("ModUpgradeSummaryRail")
        summary_layout = QHBoxLayout(summary_rail)
        summary_layout.setContentsMargins(8, 8, 8, 8)
        summary_layout.setSpacing(8)
        self.summary_scanned = self._add_metric(summary_layout, tr("modupgrade.simple.summary_scanned"), "default")
        self.summary_changed = self._add_metric(summary_layout, tr("modupgrade.simple.summary_changed"), "accent")
        self.summary_files = self._add_metric(summary_layout, tr("modupgrade.simple.summary_files"), "default")
        self.summary_download = self._add_metric(summary_layout, tr("modupgrade.simple.summary_download"), "accent")
        self.summary_attention = self._add_metric(summary_layout, tr("modupgrade.simple.summary_attention"), "warning")
        layout.addWidget(summary_rail)

        workbench, workbench_layout = self.window.create_card("", "ModUpgradeWorkbench")
        workbench.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        workbench_layout.setContentsMargins(14, 12, 14, 12)
        workbench_layout.setSpacing(10)

        self.task_model = ModUpdateTaskModel(self.window)
        self.file_model = ModUpdateFileModel(self.window)
        self.task_model.dataChanged.connect(lambda *_args: self._update_selection_summary())
        self.file_model.dataChanged.connect(lambda *_args: self._update_selection_summary())

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setObjectName("ModUpgradeWorkbenchSplitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(8)

        tasks_panel = QFrame()
        tasks_panel.setObjectName("ModUpgradePane")
        tasks_layout = QVBoxLayout(tasks_panel)
        tasks_layout.setContentsMargins(0, 0, 0, 4)
        tasks_layout.setSpacing(8)
        tasks_heading = QHBoxLayout()
        tasks_title = QLabel(tr("modupgrade.simple.tasks"))
        tasks_title.setObjectName("ModUpgradePaneTitle")
        self.task_count_badge = QLabel("0")
        self.task_count_badge.setObjectName("ModUpgradeCountBadge")
        self.changed_button = QCheckBox(tr("modupgrade.simple.only_changed"))
        self.changed_button.setObjectName("ModUpgradeFilterCheck")
        self.changed_button.setChecked(True)
        self.task_model.only_changed = True
        self.changed_button.toggled.connect(self._toggle_changed)
        tasks_heading.addWidget(tasks_title)
        tasks_heading.addWidget(self.task_count_badge)
        tasks_heading.addStretch(1)
        tasks_heading.addWidget(self.changed_button)
        tasks_layout.addLayout(tasks_heading)

        task_actions = QHBoxLayout()
        task_actions.setSpacing(8)
        self.select_button = QPushButton(tr("modupgrade.simple.select_safe"))
        self.select_button.setObjectName("SecondaryActionButton")
        self.select_button.clicked.connect(self.select_safe)
        self.clear_button = QPushButton(tr("modupgrade.simple.clear_selection"))
        self.clear_button.setObjectName("SecondaryActionButton")
        self.clear_button.clicked.connect(self.clear_selection)
        task_actions.addWidget(self.select_button)
        task_actions.addWidget(self.clear_button)
        task_actions.addStretch(1)
        tasks_layout.addLayout(task_actions)

        self.task_table = QTableView()
        self.task_table.setObjectName("ModUpgradeTaskTable")
        self.task_table.setModel(self.task_model)
        self._configure_table(self.task_table, self.task_model)
        self.task_table.selectionModel().currentChanged.connect(self._task_changed)
        self.task_table.setMinimumHeight(240)
        self.task_empty, self.task_empty_title, self.task_empty_body = self._empty_state(
            tr("modupgrade.simple.empty_tasks_title"),
            tr("modupgrade.simple.empty_tasks_body"),
        )
        self.task_stack = QStackedWidget()
        self.task_stack.setObjectName("ModUpgradeStack")
        self.task_stack.addWidget(self.task_empty)
        self.task_stack.addWidget(self.task_table)
        tasks_layout.addWidget(self.task_stack, 1)
        self.task_scrollbars = FloatingScrollBars(self.task_table)

        files_panel = QFrame()
        files_panel.setObjectName("ModUpgradePane")
        files_panel.setProperty("detailPane", True)
        files_layout = QVBoxLayout(files_panel)
        files_layout.setContentsMargins(0, 4, 0, 0)
        files_layout.setSpacing(8)
        files_heading = QHBoxLayout()
        files_title = QLabel(tr("modupgrade.simple.files"))
        files_title.setObjectName("ModUpgradePaneTitle")
        self.file_count_badge = QLabel("0")
        self.file_count_badge.setObjectName("ModUpgradeCountBadge")
        files_heading.addWidget(files_title)
        files_heading.addWidget(self.file_count_badge)
        files_heading.addStretch(1)
        files_layout.addLayout(files_heading)
        self.file_hint = QLabel(tr("modupgrade.simple.ready"))
        self.file_hint.setObjectName("ModUpgradeDetailHint")
        self.file_hint.setWordWrap(True)
        files_layout.addWidget(self.file_hint)
        self.file_table = QTableView()
        self.file_table.setObjectName("ModUpgradeFileTable")
        self.file_table.setModel(self.file_model)
        self._configure_table(self.file_table, self.file_model)
        self.file_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_table.customContextMenuRequested.connect(self._file_context_menu)
        self.file_empty, self.file_empty_title, self.file_empty_body = self._empty_state(
            tr("modupgrade.simple.empty_files_title"),
            tr("modupgrade.simple.empty_files_body"),
        )
        self.file_stack = QStackedWidget()
        self.file_stack.setObjectName("ModUpgradeStack")
        self.file_stack.addWidget(self.file_empty)
        self.file_stack.addWidget(self.file_table)
        files_layout.addWidget(self.file_stack, 1)
        files_panel.setMinimumHeight(180)
        self.file_scrollbars = FloatingScrollBars(self.file_table)

        splitter.addWidget(tasks_panel)
        splitter.addWidget(files_panel)
        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([560, 240])
        workbench_layout.addWidget(splitter, 1)

        action_bar = QFrame()
        action_bar.setObjectName("ModUpgradeActionBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(10, 8, 10, 8)
        action_layout.setSpacing(10)
        self.extra_check = QCheckBox(tr("modupgrade.simple.backup_extra"))
        self.extra_check.setObjectName("ModUpgradeExtraCheck")
        self.extra_check.toggled.connect(self._toggle_extra_selection)
        self.selection_summary = QLabel(tr("modupgrade.simple.selection_none"))
        self.selection_summary.setObjectName("ModUpgradeSelectionSummary")
        self.apply_button = QPushButton(tr("modupgrade.simple.apply"))
        self.apply_button.setObjectName("PrimaryActionButton")
        self.apply_button.clicked.connect(self.apply)
        self.apply_button.setMinimumWidth(146)
        self.apply_button.setEnabled(False)
        action_layout.addWidget(self.extra_check)
        action_layout.addStretch(1)
        action_layout.addWidget(self.selection_summary)
        action_layout.addWidget(self.apply_button)
        workbench_layout.addWidget(action_bar)
        layout.addWidget(workbench, 1)

        self._busy = False
        self._refresh_paths()
        self._update_summary(None)
        self._sync_task_stack()
        self._sync_file_stack(None)
        self._restart_after_apply = False

    @staticmethod
    def _add_metric(layout: QHBoxLayout, caption: str, tone: str) -> QLabel:
        tile = QFrame()
        tile.setObjectName("ModUpgradeMetric")
        tile.setProperty("metricTone", tone)
        tile_layout = QVBoxLayout(tile)
        tile_layout.setContentsMargins(12, 7, 12, 7)
        tile_layout.setSpacing(1)
        value = QLabel("—")
        value.setObjectName("ModUpgradeMetricValue")
        value.setProperty("metricTone", tone)
        caption_label = QLabel(caption)
        caption_label.setObjectName("ModUpgradeMetricCaption")
        tile_layout.addWidget(value)
        tile_layout.addWidget(caption_label)
        layout.addWidget(tile, 1)
        return value

    @staticmethod
    def _empty_state(title: str, body: str) -> tuple[QFrame, QLabel, QLabel]:
        frame = QFrame()
        frame.setObjectName("ModUpgradeEmptyState")
        empty_layout = QVBoxLayout(frame)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(5)
        empty_layout.addStretch(1)
        marker = QLabel("◇")
        marker.setObjectName("ModUpgradeEmptyMarker")
        marker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label = QLabel(title)
        title_label.setObjectName("ModUpgradeEmptyTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body_label = QLabel(body)
        body_label.setObjectName("ModUpgradeEmptyBody")
        body_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body_label.setWordWrap(True)
        empty_layout.addWidget(marker)
        empty_layout.addWidget(title_label)
        empty_layout.addWidget(body_label)
        empty_layout.addStretch(1)
        return frame, title_label, body_label

    @staticmethod
    def _configure_table(table: QTableView, model: QAbstractItemModel):
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(False)
        table.setWordWrap(False)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.verticalHeader().setDefaultSectionSize(34)
        table.verticalHeader().hide()
        header = table.horizontalHeader()
        header.setFixedHeight(34)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(54)
        for column in range(model.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        if table.objectName() == "ModUpgradeTaskTable":
            widths = (54, 260, 280, 104, 78, 78, 108, 100, 120)
            table.setColumnHidden(2, False)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        else:
            widths = (54, 420, 100, 100, 145, 145, 110, 160)
            table.setColumnHidden(4, False)
            table.setColumnHidden(5, False)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate(widths):
            if column < model.columnCount() and width:
                table.setColumnWidth(column, width)

    def _refresh_paths(self):
        root, mods = _configured_game(self.window, self.game_combo.currentData() or "kk")
        self.root_label.setText(root or tr("modupgrade.not_configured"))
        self.mods_label.setText(mods or tr("modupgrade.not_configured"))
        self.root_label.setToolTip(root)
        self.mods_label.setToolTip(mods)

    @staticmethod
    def _repolish(widget: QWidget):
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()

    def _set_status_tone(self, tone: str):
        self.status_dot.setProperty("statusTone", tone)
        self._repolish(self.status_dot)

    def _set_source_tone(self, tone: str):
        self.source_summary.setProperty("sourceTone", tone)
        self._repolish(self.source_summary)

    def _update_summary(self, plan: ModUpdatePlan | None, *, busy: bool = False):
        if busy:
            values = ("…", "—", "—", "—", "—")
        elif plan is None:
            values = ("—", "—", "—", "—", "—")
        else:
            changed_tasks = [task for task in plan.tasks if task.changed_items]
            changed_files = [
                item
                for task in changed_tasks
                for item in task.items
                if item.action in {"new", "update"}
            ]
            total_size = sum(item.remote_size for item in changed_files)
            attention = len(plan.errors) + len(plan.warnings) + sum(task.status == "error" for task in plan.tasks)
            values = (
                str(len(plan.tasks)),
                str(len(changed_tasks)),
                str(len(changed_files)),
                _display_size(total_size),
                str(attention),
            )
        for label, value in zip(
            (self.summary_scanned, self.summary_changed, self.summary_files, self.summary_download, self.summary_attention),
            values,
        ):
            label.setText(value)
        attention_tone = "warning" if plan is not None and values[-1] not in {"0", "—"} else "default"
        self.summary_attention.setProperty("metricTone", attention_tone)
        self._repolish(self.summary_attention)

    def _sync_task_stack(self):
        count = len(self.task_model.visible_tasks())
        self.task_count_badge.setText(str(count))
        self.task_stack.setCurrentIndex(1 if count else 0)
        if self.plan is not None and not count:
            self.task_empty_title.setText(tr("modupgrade.simple.empty_tasks_current"))
            self.task_empty_body.setText(tr("modupgrade.simple.no_changes"))
        elif self.plan is None:
            self.task_empty_title.setText(tr("modupgrade.simple.empty_tasks_title"))
            self.task_empty_body.setText(tr("modupgrade.simple.empty_tasks_body"))

    def _sync_file_stack(self, task):
        count = len(task.items) if task is not None else 0
        self.file_count_badge.setText(str(count))
        self.file_stack.setCurrentIndex(1 if count else 0)
        if task is None:
            self.file_empty_title.setText(tr("modupgrade.simple.empty_files_title"))
            self.file_empty_body.setText(tr("modupgrade.simple.empty_files_body"))
        elif not count:
            self.file_empty_title.setText(tr("modupgrade.simple.empty_files_current"))
            self.file_empty_body.setText(tr("modupgrade.simple.no_changes"))

    def _update_selection_summary(self):
        if self.plan is None:
            self.selection_summary.setText(tr("modupgrade.simple.selection_none"))
            self.apply_button.setEnabled(False)
            return
        downloads = [
            item
            for task in self.plan.tasks
            if task.selected
            for item in task.items
            if item.selected and item.is_download
        ]
        extras = [item for task in self.plan.tasks for item in task.items if item.action == "extra" and item.selected]
        selected_tasks = sum(
            any(item.selected and (item.is_download or item.action == "extra") for item in task.items)
            for task in self.plan.tasks
        )
        if downloads or extras:
            self.selection_summary.setText(
                tr(
                    "modupgrade.simple.selection_summary",
                    value1=selected_tasks,
                    value2=len(downloads) + len(extras),
                    value3=_display_size(sum(item.remote_size for item in downloads)),
                )
            )
        else:
            self.selection_summary.setText(tr("modupgrade.simple.selection_none"))
        self.apply_button.setEnabled(not self._busy and bool(downloads or extras))

    def _toggle_changed(self, value):
        self.task_model.only_changed = bool(value)
        self.task_model.layoutChanged.emit()
        self.file_model.set_task(None)
        self.file_hint.setText(tr("modupgrade.simple.empty_files_body"))
        self._sync_task_stack()
        self._sync_file_stack(None)

    def _toggle_extra_selection(self, value):
        for task in self.task_model.tasks:
            if value and any(item.action == "extra" for item in task.items):
                task.selected = True
            for item in task.items:
                if item.action == "extra":
                    item.selected = bool(value)
        self.file_model.layoutChanged.emit()
        self.task_model.layoutChanged.emit()
        self._update_selection_summary()

    def _selected_game_root(self) -> str:
        root, _mods = _configured_game(self.window, self.game_combo.currentData() or "kk")
        return root

    def _set_busy(self, busy: bool, message: str = ""):
        self._busy = bool(busy)
        for button in (self.check_button, self.force_button, self.history_button, self.select_button, self.clear_button, self.changed_button, self.extra_check):
            button.setEnabled(not busy)
        self.cancel_button.setVisible(busy)
        self.progress_bar.setVisible(busy)
        if not busy:
            self.progress_bar.setValue(0)
        self.status_label.setText(message or (tr("modupgrade.simple.checking", value1="...") if busy else tr("modupgrade.simple.ready")))
        if busy:
            self._set_status_tone("busy")
        self._update_selection_summary()

    def start_check(self, force: bool):
        if self.thread is not None:
            return
        root = self._selected_game_root()
        if not root or not Path(root).is_dir():
            QMessageBox.warning(self.window, tr("modupgrade.simple.check"), tr("modupgrade.not_configured"))
            return
        self.plan = None
        self.task_model.set_tasks([])
        self.file_model.set_task(None)
        self._sync_task_stack()
        self._sync_file_stack(None)
        self._update_summary(None, busy=True)
        self.source_summary.setText(tr("modupgrade.simple.source_checking"))
        self._set_source_tone("busy")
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
        self.source_summary.setText(" · ".join(source_lines) or tr("modupgrade.simple.no_changes"))
        self._set_source_tone("ready" if not plan.errors else "warning")
        changed = sum(bool(task.changed_items) for task in plan.tasks)
        self.status_label.setText(tr("modupgrade.simple.finished", value1=changed) if changed else tr("modupgrade.simple.no_changes"))
        if plan.errors:
            self.status_label.setText(self.status_label.text() + "\n" + "\n".join(plan.errors[:3]))
        self._update_summary(plan)
        self._sync_task_stack()
        visible = self.task_model.visible_tasks()
        if visible:
            first = self.task_model.index(0, 1)
            self.task_table.setCurrentIndex(first)
            self.task_table.selectRow(0)
        self._set_status_tone("warning" if plan.errors else "ready")
        self._finish_thread()

    def _on_failed(self, error):
        self.status_label.setText(tr("modupgrade.check_failed", value1=error))
        self.source_summary.setText(tr("modupgrade.status.error"))
        self._set_source_tone("warning")
        self._set_status_tone("warning")
        self._update_summary(None)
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
        self.file_hint.setText(
            f"{task.manifest.name}  ·  {task.manifest.client_path}"
            if task
            else tr("modupgrade.simple.empty_files_body")
        )
        self._sync_file_stack(task)

    def select_safe(self):
        for task in self.task_model.tasks:
            if task.status != "error":
                task.selected = bool(task.changed_items)
                for item in task.items:
                    if item.is_download:
                        item.selected = task.selected
        self.task_model.layoutChanged.emit()
        self.file_model.layoutChanged.emit()
        self._update_selection_summary()

    def clear_selection(self):
        for task in self.task_model.tasks:
            task.selected = False
            for item in task.items:
                if item.is_download or item.action == "extra":
                    item.selected = False
        self.task_model.layoutChanged.emit()
        self.file_model.layoutChanged.emit()
        self._update_selection_summary()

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
        self._set_status_tone("ready")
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
        self._set_status_tone("ready")
        self._finish_thread()


def setup_mod_upgrade_page(window):
    controller = ModUpgradePage(window)
    window.mod_upgrade_controller = controller
