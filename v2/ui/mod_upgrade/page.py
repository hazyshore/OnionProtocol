from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QAbstractItemModel, QObject, QThread, QUrl, Qt, QTimer, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLineEdit,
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
from core.koi_loader.mod_updater import ModUpdatePlan, cleanup_mod_update_staging, delete_mod_update_batch, list_mod_update_batches
from core.koi_loader.mod_update_sources import write_mega_credential
from ui.dialogs import ThemedDialog
from ui.floating_scrollbars import FloatingScrollBars
from ui.rounded_tables import wrap_table

from .models import ModUpdateFileModel, ModUpdateTaskModel
from .worker import ModUpgradeWorker
from .help_dialog import show_mod_upgrade_help


_TASK_TABLE_COLUMN_WIDTHS = (106, 488, 263, 108, 106, 107, 108, 147)
_FILE_TABLE_COLUMN_WIDTHS = (106, 658, 107, 126, 147, 149, 149)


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


class ModUpgradePage(QObject):
    def __init__(self, window):
        super().__init__(window)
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

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.check_button = QPushButton(tr("modupgrade.simple.check"))
        self.check_button.setObjectName("PrimaryActionButton")
        self.check_button.clicked.connect(lambda: self.start_check(False))
        self.force_button = QPushButton(tr("modupgrade.simple.force"))
        self.force_button.setObjectName("SecondaryActionButton")
        self.force_button.clicked.connect(lambda: self.start_check(True))
        self.history_button = QPushButton(tr("modupgrade.simple.history"))
        self.history_button.setObjectName("SecondaryActionButton")
        self.history_button.clicked.connect(self.show_history)
        self.sources_button = QPushButton(tr("modupgrade.simple.sources"))
        self.sources_button.setObjectName("SecondaryActionButton")
        self.sources_button.clicked.connect(self.show_sources)
        self.help_button = QPushButton("?")
        self.help_button.setObjectName("SecondaryActionButton")
        self.help_button.setProperty("modUpgradeHelpButton", True)
        self.help_button.setProperty("koiOutlinedButton", True)
        self.help_button.setFixedSize(30, 30)
        self.help_button.setToolTip(tr("modupgrade.help.tooltip"))
        self.help_button.setAccessibleName(tr("modupgrade.help.tooltip"))
        self.help_button.clicked.connect(lambda: show_mod_upgrade_help(self.window))
        paths_config = getattr(self.window, "koi_paths", None)
        if not isinstance(paths_config, dict):
            paths_config = {}
            self.window.koi_paths = paths_config
        settings = paths_config.setdefault("mod_upgrade", {})
        if not isinstance(settings, dict):
            settings = {}
            paths_config["mod_upgrade"] = settings
        for key, value in {
            "auto_check": False,
            "p2p_enabled": False,
            "download_limit": 0,
            "direct_concurrency": 3,
            "staging_retention_days": 7,
            "use_aria2": True,
            "p2p_port": 0,
            "p2p_port_forward": False,
            "p2p_upload_limit": 0,
            "p2p_seed_after_complete": True,
            # Official KKManager metadata remains authoritative.  This only
            # selects the file download node (the mirror is HTTPS fallback in
            # automatic mode).
            "download_source": "auto",
            "betterrepack_mirror_url": "https://mod.xrmpc.com/betterrepack_crawl.ndjson",
        }.items():
            settings.setdefault(key, value)
        self.p2p_button = QPushButton(tr("modupgrade.simple.p2p"))
        self.p2p_button.setObjectName("SecondaryActionButton")
        self.p2p_button.setCheckable(True)
        self.p2p_button.setChecked(bool(settings.get("p2p_enabled", False)))
        self.p2p_button.setToolTip(tr("modupgrade.simple.p2p_tooltip"))
        self.p2p_button.toggled.connect(lambda value: self._set_setting(settings, "p2p_enabled", bool(value)))
        self.download_source_combo = QComboBox()
        self.download_source_combo.setObjectName("ValueComboBox")
        self.download_source_combo.setMinimumWidth(175)
        self.download_source_combo.addItem("自动（官方优先，镜像备用）", "auto")
        self.download_source_combo.addItem("官方 FTP", "official")
        self.download_source_combo.addItem("BetterRepack HTTPS 镜像", "betterrepack")
        current_source = str(settings.get("download_source") or "auto").casefold()
        source_index = max(0, self.download_source_combo.findData(current_source))
        self.download_source_combo.setCurrentIndex(source_index)
        self.download_source_combo.setToolTip("清单始终使用 KKManager 官方清单；此项只决定文件下载节点")
        self.download_source_combo.currentIndexChanged.connect(
            lambda _index: self._set_setting(settings, "download_source", self.download_source_combo.currentData() or "auto")
        )
        self.pause_button = QPushButton(tr("modupgrade.simple.pause"))
        self.pause_button.setObjectName("SecondaryActionButton")
        self.pause_button.clicked.connect(self.toggle_pause)
        self.pause_button.setVisible(False)
        self.retry_button = QPushButton(tr("modupgrade.simple.retry"))
        self.retry_button.setObjectName("SecondaryActionButton")
        self.retry_button.clicked.connect(self.apply)
        action_row.addWidget(QLabel("下载节点"))
        action_row.addWidget(self.download_source_combo)
        self.retry_button.setVisible(False)
        self.cancel_button = QPushButton(tr("modupgrade.cancel"))
        self.cancel_button.setObjectName("SecondaryActionButton")
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.setVisible(False)
        self.source_summary = QLabel()
        self.source_summary.setObjectName("ToolHintLabel")
        self.source_summary.setWordWrap(True)
        action_row.addWidget(self.check_button)
        action_row.addWidget(self.force_button)
        action_row.addWidget(self.history_button)
        action_row.addWidget(self.sources_button)
        action_row.addWidget(self.p2p_button)
        action_row.addWidget(self.help_button)
        action_row.addWidget(self.pause_button)
        action_row.addWidget(self.retry_button)
        action_row.addWidget(self.cancel_button)
        action_row.addWidget(self.source_summary, 1)
        target_layout.addLayout(action_row)
        target_layout.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("TaskProgressBar")
        self.progress_bar.setFixedHeight(22)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setVisible(False)
        target_layout.addWidget(self.progress_bar)
        layout.addWidget(target)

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
        self.apply_button.setEnabled(False)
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
        self.task_table_frame = wrap_table(self.task_table)
        tasks_layout.addWidget(self.task_table_frame, 1)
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
        self.file_model.dataChanged.connect(self._file_selection_changed)
        self.file_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_table.customContextMenuRequested.connect(self._file_context_menu)
        self.file_table_frame = wrap_table(self.file_table)
        files_layout.addWidget(self.file_table_frame, 1)
        self.file_scrollbars = FloatingScrollBars(self.file_table)
        layout.addWidget(files_card, 2)
        self._refresh_paths()
        self._restart_after_apply = False
        self._paused = False
        self._silent_check = False

    def _set_setting(self, settings, key, value):
        settings[key] = value
        save = getattr(self.window, "save_config", None)
        if callable(save):
            save()

    @staticmethod
    def _configure_table(table: QTableView, model: QAbstractItemModel):
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(False)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.verticalHeader().setDefaultSectionSize(28)
        header = table.horizontalHeader()
        header.setFixedHeight(28)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(72)
        for column in range(model.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        if table.objectName() == "ModUpgradeTaskTable":
            widths = _TASK_TABLE_COLUMN_WIDTHS
        else:
            widths = _FILE_TABLE_COLUMN_WIDTHS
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
        for button in (self.check_button, self.force_button, self.history_button, self.sources_button, self.p2p_button, self.download_source_combo, self.select_button, self.clear_button, self.changed_button, self.extra_check):
            button.setEnabled(not busy)
        self.apply_button.setEnabled(not busy and self.plan is not None)
        self.cancel_button.setVisible(busy)
        applying = bool(busy and self.worker is not None and self.worker.mode == "apply")
        self.pause_button.setVisible(applying)
        self.pause_button.setEnabled(applying)
        self.progress_bar.setVisible(busy)
        if not busy:
            self.progress_bar.setValue(0)
        self.status_label.setText(message or (tr("modupgrade.simple.checking", value1="...") if busy else tr("modupgrade.simple.ready")))

    def start_check(self, force: bool, *, silent: bool = False):
        if self.thread is not None:
            return
        self.retry_button.setVisible(False)
        root = self._selected_game_root()
        if not root or not Path(root).is_dir():
            if not silent:
                QMessageBox.warning(self.window, tr("modupgrade.simple.check"), tr("modupgrade.not_configured"))
            return
        self.plan = None
        self._silent_check = bool(silent)
        self._set_busy(True, tr("modupgrade.simple.checking", value1="..."))
        self.thread = QThread(self.window)
        self.worker = ModUpgradeWorker("check", self.game_combo.currentData() or "kk", root, force=force, config=getattr(self.window, "koi_paths", {}))
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._on_check_finished, Qt.ConnectionType.QueuedConnection)
        self.worker.failed.connect(self._on_failed, Qt.ConnectionType.QueuedConnection)
        self.thread.finished.connect(self._clear_thread, Qt.ConnectionType.QueuedConnection)
        self.thread.start()

    def auto_check_startup(self):
        """Automatic startup checks are intentionally disabled."""
        return

    @Slot(str, int, int, str)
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
        elif stage == "download":
            text = tr(
                "modupgrade.simple.downloading",
                value1=f"{current}/{total} · {message}",
            )
        elif stage == "download-bytes":
            # aria2/direct HTTP reports byte progress while a large file is
            # still downloading; do not leave the file-level bar at 0%.
            text = tr(
                "modupgrade.simple.downloading",
                value1=f"{_display_size(current)} / {_display_size(total)} · {message}",
            )
        elif stage == "apply":
            text = tr(
                "modupgrade.simple.committing",
                value1=f"{current}/{total} · {message}",
            )
        else:
            text = tr("modupgrade.simple.checking", value1="...")
        self.status_label.setText(text)

    @Slot(object)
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
        navigation = getattr(self.window, "btn_nav_mod_upgrade", None)
        if navigation is not None:
            navigation.setProperty("updateCount", changed)
            navigation.setToolTip(tr("modupgrade.simple.finished", value1=changed) if changed else "")
        self.status_label.setText(tr("modupgrade.simple.finished", value1=changed) if changed else tr("modupgrade.simple.no_changes"))
        if plan.errors:
            self.status_label.setText(self.status_label.text() + "\n" + "\n".join(plan.errors[:3]))
        self._finish_thread()

    @Slot(str)
    def _on_failed(self, error):
        self.status_label.setText(tr("modupgrade.check_failed", value1=error))
        if not self._silent_check:
            QMessageBox.warning(self.window, tr("modupgrade.check"), error)
        self._finish_thread()

    def _finish_thread(self):
        self._set_busy(False, self.status_label.text())
        if self.thread is not None:
            if self.worker is not None:
                self.worker.deleteLater()
            self.thread.quit()

    @Slot()
    def _clear_thread(self):
        if self.thread is not None:
            self.thread.deleteLater()
        self.thread = None
        self.worker = None
        if self._restart_after_apply:
            self._restart_after_apply = False
            QTimer.singleShot(0, lambda: self.start_check(False))

    def cancel(self):
        worker = self.worker
        if worker is None:
            return
        worker.cancel()
        self.cancel_button.setEnabled(False)
        self.status_label.setText(tr("modupgrade.cancel"))

    def toggle_pause(self):
        if self.worker is None or self.worker.mode != "apply":
            return
        self._paused = not self._paused
        if self._paused:
            self.worker.pause()
            self.pause_button.setText(tr("modupgrade.simple.resume"))
        else:
            self.worker.resume()
            self.pause_button.setText(tr("modupgrade.simple.pause"))

    def _task_changed(self, current, _previous):
        vertical = self.task_table.verticalScrollBar().value()
        horizontal = self.task_table.horizontalScrollBar().value()
        visible_tasks = self.task_model.visible_tasks()
        task = visible_tasks[current.row()] if current.isValid() and current.row() < len(visible_tasks) else None
        self.file_model.set_task(task)
        self.file_hint.setText(task.manifest.name if task else tr("modupgrade.simple.ready"))
        # Resetting the detail model may make Qt recalculate both views while a
        # mouse press is still being handled. Restore the Modpack list anchor
        # after the event so selecting a row never nudges the list vertically.
        QTimer.singleShot(
            0,
            lambda: self._restore_table_scroll_position(
                self.task_table,
                vertical,
                horizontal,
            ),
        )

    def _file_selection_changed(self, top_left, bottom_right, _roles=()):
        """Promote an individually selected file to its parent Modpack.

        The parent checkbox is a summary of the pack's selected files.  A
        checked child must therefore make the parent visibly checked even when
        the user did not first select the Modpack row.
        """
        if self.plan is None or not top_left.isValid():
            return
        current = self.task_table.selectionModel().currentIndex()
        visible_tasks = self.task_model.visible_tasks()
        if not current.isValid() or current.row() >= len(visible_tasks):
            return
        task = visible_tasks[current.row()]
        has_selected = any(
            item.selected
            and (item.action == "extra" or (item.is_download and item.safe))
            for item in task.items
        )
        if task.selected != has_selected:
            task.selected = has_selected
            task_index = self.task_model.index(current.row(), 0)
            self.task_model.dataChanged.emit(
                task_index,
                task_index,
                [Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.DisplayRole],
            )

    @staticmethod
    def _restore_table_scroll_position(table, vertical: int, horizontal: int):
        table.verticalScrollBar().setValue(int(vertical))
        table.horizontalScrollBar().setValue(int(horizontal))

    def show_sources(self):
        settings = (getattr(self.window, "koi_paths", {}) or {}).setdefault("mod_upgrade", {})
        dialog = ThemedDialog(self.window, title=tr("modupgrade.simple.sources"))
        dialog.setFixedSize(680, 360)
        layout = QVBoxLayout(dialog.content_frame)
        listing = QListWidget()
        source_values = list(settings.get("sources") or settings.get("custom_sources") or [])
        for value in source_values:
            listing.addItem(str(value.get("url") if isinstance(value, dict) else value))
        layout.addWidget(listing, 1)
        line = QLineEdit()
        line.setPlaceholderText("https://, ftp://, csb://, mega:// or file:// archive")
        layout.addWidget(line)
        row = QHBoxLayout()
        add = QPushButton(tr("modupgrade.simple.add_source"))
        remove = QPushButton(tr("modupgrade.simple.remove_source"))
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout.addLayout(row)
        mega_row = QHBoxLayout()
        mega_account = QLineEdit()
        mega_account.setPlaceholderText("MEGA account")
        mega_password = QLineEdit()
        mega_password.setPlaceholderText("MEGA password (Credential Manager only)")
        mega_password.setEchoMode(QLineEdit.EchoMode.Password)
        save_mega = QPushButton(tr("modupgrade.simple.save_mega_login"))
        mega_row.addWidget(mega_account)
        mega_row.addWidget(mega_password)
        mega_row.addWidget(save_mega)
        layout.addLayout(mega_row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        add.clicked.connect(lambda: self._add_source_row(listing, line))
        remove.clicked.connect(lambda: listing.takeItem(listing.currentRow()) if listing.currentRow() >= 0 else None)
        save_mega.clicked.connect(lambda: self._save_mega_login(mega_account.text(), mega_password.text(), dialog))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() == int(QDialog.DialogCode.Accepted):
            settings["sources"] = [listing.item(i).text().strip() for i in range(listing.count()) if listing.item(i).text().strip()]
            save = getattr(self.window, "save_config", None)
            if callable(save):
                save()

    @staticmethod
    def _save_mega_login(account, password, parent):
        if not str(account or "").strip() or not str(password or ""):
            return
        try:
            write_mega_credential(str(account).strip(), str(password))
            QMessageBox.information(parent, "MEGA", "MEGA credential saved in Windows Credential Manager.")
        except Exception as exc:
            QMessageBox.warning(parent, "MEGA", str(exc))

    @staticmethod
    def _add_source_row(listing, line):
        value = line.text().strip()
        if not value:
            return
        parsed = QUrl(value)
        if (parsed.userName() or parsed.password()) and parsed.scheme().casefold() != "mega":
            QMessageBox.warning(listing, "Source credentials", "Credentials are not stored in the Mod upgrade configuration.")
            return
        if not any(listing.item(i).text() == value for i in range(listing.count())):
            listing.addItem(value)
        line.clear()

    def select_safe(self):
        for task in self.task_model.tasks:
            if task.status != "error":
                task.selected = bool(any(item.is_download and item.safe for item in task.changed_items))
                for item in task.items:
                    if item.is_download:
                        item.selected = bool(task.selected and item.safe)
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
        if self.thread is not None:
            return
        if self.plan is None:
            QMessageBox.information(
                self.window,
                tr("modupgrade.simple.apply"),
                tr("modupgrade.simple.check_first"),
            )
            return
        downloads = sum(item.is_download for item in self.plan.selected_items)
        size = sum(item.remote_size for item in self.plan.selected_items if item.is_download)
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
        self.worker.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._on_apply_finished, Qt.ConnectionType.QueuedConnection)
        self.worker.failed.connect(self._on_failed, Qt.ConnectionType.QueuedConnection)
        self.thread.finished.connect(self._clear_thread, Qt.ConnectionType.QueuedConnection)
        self.thread.start()

    @Slot(object)
    def _on_apply_finished(self, batch):
        self.status_label.setText(tr("modupgrade.apply_finished", value1=batch.status))
        if getattr(batch, "errors", None):
            self.status_label.setText(self.status_label.text() + "\n" + "\n".join(str(item) for item in batch.errors[:5]))
            if str(batch.status).casefold() in {"blocked", "failed", "partial"}:
                QMessageBox.warning(self.window, tr("modupgrade.apply"), "\n".join(str(item) for item in batch.errors[:8]))
        failed = str(batch.status).casefold() in {"blocked", "failed", "partial", "cancelled"}
        self.retry_button.setVisible(failed)
        self._restart_after_apply = not failed
        self._paused = False
        self.pause_button.setText(tr("modupgrade.simple.pause"))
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
        if root:
            settings = (getattr(self.window, "koi_paths", {}) or {}).get("mod_upgrade") or {}
            cleanup_mod_update_staging(root, int(settings.get("staging_retention_days", 7) or 7) if isinstance(settings, dict) else 7)
            batches = list_mod_update_batches(root)
        for batch in batches:
            listing.addItem(f"{batch.get('batch_id', '')}  |  {batch.get('game', '').upper()}  |  {batch.get('status', '')}  |  {len(batch.get('items') or [])}")
        if not batches:
            listing.addItem(tr("modupgrade.no_history"))
        layout.addWidget(listing, 1)
        detail = QLabel(tr("modupgrade.simple.history_detail"))
        detail.setObjectName("ToolHintLabel")
        detail.setWordWrap(True)
        layout.addWidget(detail)
        listing.currentRowChanged.connect(lambda row: self._history_detail(detail, batches, row))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        restore = QPushButton(tr("modupgrade.restore"))
        resume = QPushButton(tr("modupgrade.simple.continue"))
        cleanup = QPushButton(tr("modupgrade.simple.cleanup_backups"))
        buttons.addButton(restore, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(resume, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(cleanup, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(dialog.reject)
        restore.clicked.connect(lambda: self.restore_batch(dialog, listing, batches))
        resume.clicked.connect(lambda: self.resume_batch(dialog, listing, batches))
        cleanup.clicked.connect(lambda: self.cleanup_batch(dialog, listing, batches))
        layout.addWidget(buttons)
        dialog.exec()

    @staticmethod
    def _history_detail(label, batches, row):
        if row < 0 or row >= len(batches):
            label.setText(tr("modupgrade.simple.history_detail"))
            return
        batch = batches[row]
        errors = batch.get("errors") or []
        items = batch.get("items") or []
        backup_bytes = sum(int(item.get("old_size") or 0) for item in items if item.get("backup_path"))
        conflicts = [str(item.get("relative_path") or "") for item in items if "conflict" in str(item.get("status") or "").casefold()]
        label.setText(
            f"{batch.get('batch_id', '')} | {batch.get('status', '')}\n"
            f"{tr('modupgrade.column.name')}: {len(batch.get('manifest_guids') or [])}\n"
            f"{tr('modupgrade.column.status')}: {len(items)} | backups: {_display_size(backup_bytes)}"
            + (("\nconflicts: " + ", ".join(conflicts[:8])) if conflicts else "")
            + (("\n" + "\n".join(str(item) for item in errors[:3])) if errors else "")
        )

    def cleanup_batch(self, dialog, listing, batches):
        row = listing.currentRow()
        if row < 0 or row >= len(batches):
            return
        if QMessageBox.question(
            dialog,
            tr("modupgrade.simple.cleanup_backups"),
            tr("modupgrade.simple.cleanup_confirm"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            delete_mod_update_batch(batches[row].get("manifest_path", ""), self._selected_game_root())
        except Exception as exc:
            QMessageBox.warning(dialog, tr("modupgrade.simple.cleanup_backups"), str(exc))
            return
        listing.takeItem(row)
        batches.pop(row)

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
        self.worker.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._on_restore_finished, Qt.ConnectionType.QueuedConnection)
        self.worker.failed.connect(self._on_failed, Qt.ConnectionType.QueuedConnection)
        self.thread.finished.connect(self._clear_thread, Qt.ConnectionType.QueuedConnection)
        self.thread.start()

    def resume_batch(self, dialog, listing, batches):
        row = listing.currentRow()
        if row < 0 or row >= len(batches) or not batches[row].get("recoverable"):
            return
        dialog.close()
        self._set_busy(True, tr("modupgrade.simple.applying", value1="resume"))
        self.thread = QThread(self.window)
        self.worker = ModUpgradeWorker("resume", batches[row].get("game", "kk"), batches[row].get("game_root", ""), batch_path=batches[row].get("manifest_path", ""))
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._on_restore_finished, Qt.ConnectionType.QueuedConnection)
        self.worker.failed.connect(self._on_failed, Qt.ConnectionType.QueuedConnection)
        self.thread.finished.connect(self._clear_thread, Qt.ConnectionType.QueuedConnection)
        self.thread.start()

    @Slot(object)
    def _on_restore_finished(self, batch):
        self.status_label.setText(tr("modupgrade.restore_finished", value1=batch.status))
        if getattr(batch, "errors", None):
            self.status_label.setText(self.status_label.text() + "\n" + "\n".join(str(item) for item in batch.errors[:5]))
            if str(batch.status).casefold() in {"blocked", "failed", "partial"}:
                QMessageBox.warning(self.window, tr("modupgrade.restore"), "\n".join(str(item) for item in batch.errors[:8]))
        self._finish_thread()


def setup_mod_upgrade_page(window):
    controller = ModUpgradePage(window)
    window.mod_upgrade_controller = controller
