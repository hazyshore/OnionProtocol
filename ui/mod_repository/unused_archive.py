from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QSortFilterProxyModel,
    QThread,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtCore import QTimer
from PySide6.QtGui import QDesktopServices, QPainterPath, QRegion
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core.koi_loader.unused_mod_archive import (
    UnusedModAnalysisResult,
    UnusedModArchiveBatch,
    UnusedModCandidate,
    analyze_unused_zipmods,
    archive_selected_zipmods,
    list_unused_archive_batches,
    restore_unused_archive_batch,
)
from ui.dialogs import ThemedDialog
from ui.floating_scrollbars import FloatingScrollBars
from ui.mod_repository.settings import (
    unused_mod_archive_parse_worker_options,
    unused_mod_archive_parse_workers,
)
from ui.mod_repository.state import (
    _configured_mod_repositories,
    _zipmod_repository_busy,
)


STATUS_ORDER = ("未发现引用", "已发现引用", "受保护", "无法判断", "索引异常")


def _scaled_corner_radius(widget, base_radius: int = 10) -> int:
    font_height = max(1, int(widget.fontMetrics().height()))
    return max(8, min(24, int(round(base_radius * font_height / 18.0))))


def _apply_rounded_widget_mask(widget, *, radius: int | None = None) -> None:
    rect = widget.rect()
    if rect.isEmpty():
        return
    corner_radius = max(
        0, int(radius if radius is not None else _scaled_corner_radius(widget))
    )
    path = QPainterPath()
    path.addRoundedRect(rect, corner_radius, corner_radius)
    widget.setMask(QRegion(path.toFillPolygon().toPolygon()))


class _RoundedListWidget(QListWidget):
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _apply_rounded_widget_mask(self)


class _RoundedTableView(QTableView):
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _apply_rounded_widget_mask(self)


class _RoundedTableFrame(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("UnusedModArchiveTableFrame")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _apply_rounded_widget_mask(self)


def _format_size(value: int) -> str:
    size = float(max(0, int(value or 0)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} TB"


class UnusedModTableModel(QAbstractTableModel):
    COLUMNS = (
        "状态",
        "判定理由",
        "Mod 名称",
        "GUID",
        "作者",
        "内容类型",
        "来源",
        "大小",
        "相对路径",
        "完整路径",
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows: list[UnusedModCandidate] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
        ):
            return self.COLUMNS[section]
        return super().headerData(section, orientation, role)

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled
        if self.rows[index.row()].selectable:
            flags |= Qt.ItemFlag.ItemIsSelectable
        return flags

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        item = self.rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return item
        if role == Qt.ItemDataRole.ToolTipRole:
            evidence = "\n".join(item.content_evidence[:10])
            return f"{item.reason}\n{item.path}" + (
                f"\n\n判定证据：\n{evidence}" if evidence else ""
            )
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        values = (
            item.status,
            item.reason,
            item.name or item.file_name,
            item.guid,
            item.author or "-",
            "、".join(item.content_flags) or "unknown",
            item.source_label,
            _format_size(item.file_size),
            item.relative_path,
            item.path,
        )
        return values[index.column()]

    def set_rows(self, rows: list[UnusedModCandidate]) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def remove_paths(self, paths: set[str]) -> None:
        self.set_rows([item for item in self.rows if item.path not in paths])


class UnusedModFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.status = "全部状态"
        self.needle = ""
        self.setDynamicSortFilter(True)

    def set_status(self, status: str) -> None:
        self.status = str(status or "全部状态")
        self.invalidateFilter()

    def set_needle(self, needle: str) -> None:
        self.needle = str(needle or "").strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if not isinstance(model, UnusedModTableModel) or not (
            0 <= source_row < len(model.rows)
        ):
            return False
        item = model.rows[source_row]
        if self.status != "全部状态" and item.status != self.status:
            return False
        if not self.needle:
            return True
        haystack = " ".join(
            (
                item.guid,
                item.name,
                item.author,
                item.file_name,
                item.relative_path,
                item.path,
            )
        ).lower()
        return self.needle in haystack

    def visible_selectable_rows(self) -> list[int]:
        model = self.sourceModel()
        if not isinstance(model, UnusedModTableModel):
            return []
        rows: list[int] = []
        for proxy_row in range(self.rowCount()):
            source_index = self.mapToSource(self.index(proxy_row, 0))
            if not source_index.isValid():
                continue
            item = model.rows[source_index.row()]
            if item.selectable:
                rows.append(proxy_row)
        return rows


class _UnusedModTaskWorker(QObject):
    progress = Signal(str, int, int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, mode: str, payload: dict) -> None:
        super().__init__()
        self.mode = mode
        self.payload = payload
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self) -> None:
        def callback(
            stage: str, current: int, total: int, cache_hits: int, detail: str
        ) -> bool:
            self.progress.emit(stage, current, total, cache_hits, detail)
            return not self.cancelled

        try:
            if self.mode == "scan":
                value = analyze_unused_zipmods(
                    progress_callback=callback, **self.payload
                )
            elif self.mode == "archive":
                value = archive_selected_zipmods(
                    progress_callback=callback, **self.payload
                )
            elif self.mode == "restore":
                value = restore_unused_archive_batch(
                    progress_callback=callback, **self.payload
                )
            else:
                raise ValueError(f"未知任务：{self.mode}")
            self.finished.emit(value)
        except Exception as exc:
            self.failed.emit(str(exc))


class UnusedModArchiveDialog(ThemedDialog):
    def __init__(
        self,
        parent,
        *,
        sources: list[dict[str, object]],
        repository_path: str,
        workers: int,
    ) -> None:
        super().__init__(parent, title="扫描未引用 Mod")
        self.resize(1180, 760)
        self.setMinimumSize(880, 620)
        self.sources = list(sources)
        self.repository_path = str(repository_path)
        self.analysis: UnusedModAnalysisResult | None = None
        self.task_thread: QThread | None = None
        self.task_worker: _UnusedModTaskWorker | None = None
        self.task_mode = ""
        self.close_after_task = False
        self.rescan_after_task = False
        self._build_ui(workers)

    def _build_ui(self, workers: int) -> None:
        scope = QLabel(self)
        scope.setObjectName("ToolDetailLabel")
        source_lines = [
            f"{item.get('source_label')}: {item.get('mods_root') or '未配置'}"
            for item in self.sources
        ]
        scope.setText(
            "扫描来源\n"
            + "\n".join(source_lines)
            + f"\n\n归档目标：{self.repository_path}"
        )
        scope.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(scope)

        extra_row = QHBoxLayout()
        self.extra_game = QComboBox(self)
        self.extra_game.setObjectName("UnusedModArchiveComboBox")
        self.extra_game.setFixedHeight(28)
        self.extra_game.addItem("KK", "kk")
        self.extra_game.addItem("KKS", "kks")
        self.add_extra_button = QPushButton("添加附加卡片目录", self)
        self.remove_extra_button = QPushButton("移除选中目录", self)
        self.add_extra_button.clicked.connect(self._add_extra_root)
        self.remove_extra_button.clicked.connect(self._remove_extra_root)
        extra_row.addWidget(QLabel("附加目录归属", self))
        extra_row.addWidget(self.extra_game)
        extra_row.addWidget(self.add_extra_button)
        extra_row.addWidget(self.remove_extra_button)
        extra_row.addStretch(1)
        extra_row.addWidget(QLabel("扫描线程数", self))
        self.workers_combo = QComboBox(self)
        self.workers_combo.setObjectName("UnusedModArchiveComboBox")
        self.workers_combo.setFixedHeight(28)
        for value in unused_mod_archive_parse_worker_options():
            self.workers_combo.addItem(str(value), value)
        index = self.workers_combo.findData(int(workers))
        self.workers_combo.setCurrentIndex(max(0, index))
        extra_row.addWidget(self.workers_combo)
        self.content_layout.addLayout(extra_row)

        self.extra_roots = _RoundedListWidget(self)
        self.extra_roots.setMaximumHeight(90)
        self.extra_roots.setAlternatingRowColors(True)
        self.content_layout.addWidget(self.extra_roots)

        protection = QLabel(
            "自动保护：姿势、动画、Uncensor、Shader、地图、Studio、基础修复及无法分类的 Mod。只有明确的角色/服装资源可进入候选。",
            self,
        )
        protection.setObjectName("ToolDetailLabel")
        protection.setWordWrap(True)
        self.content_layout.addWidget(protection)

        filter_row = QHBoxLayout()
        self.status_filter = QComboBox(self)
        self.status_filter.setObjectName("UnusedModArchiveComboBox")
        self.status_filter.setFixedHeight(28)
        self.status_filter.addItems(["全部状态", *STATUS_ORDER])
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("GUID/名称/作者/路径搜索")
        self.scan_button = QPushButton("开始扫描", self)
        self.scan_button.setObjectName("PrimaryActionButton")
        self.select_all_button = QPushButton("全选当前结果", self)
        self.select_all_button.setToolTip(
            "勾选当前状态筛选和搜索结果中的全部可归档 Mod"
        )
        self.clear_button = QPushButton("取消全部选择", self)
        self.clear_button.setToolTip("取消所有已勾选的 Mod")
        self.reveal_button = QPushButton("打开文件位置", self)
        self.history_button = QPushButton("归档历史", self)
        filter_row.addWidget(self.status_filter)
        filter_row.addWidget(self.search, 1)
        filter_row.addWidget(self.scan_button)
        self.content_layout.addLayout(filter_row)

        action_row = QHBoxLayout()
        action_row.addStretch(1)
        action_row.addWidget(self.select_all_button)
        action_row.addWidget(self.clear_button)
        action_row.addWidget(self.reveal_button)
        action_row.addWidget(self.history_button)
        self.content_layout.addLayout(action_row)

        self.model = UnusedModTableModel(self)
        self.proxy = UnusedModFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = _RoundedTableView(self)
        self.table.setObjectName("UnusedModArchiveTable")
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().hide()
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 94)
        self.table.setColumnWidth(1, 260)
        self.table.setColumnWidth(2, 190)
        self.table.setColumnWidth(3, 190)
        self.table.setColumnWidth(4, 130)
        self.table.setColumnWidth(5, 170)
        self.table.setColumnWidth(6, 90)
        self.table.setColumnWidth(7, 85)
        self.table.setColumnWidth(8, 360)
        self.table.setColumnHidden(9, True)
        self.table_frame = _RoundedTableFrame(self)
        table_frame_layout = QVBoxLayout(self.table_frame)
        table_frame_layout.setContentsMargins(1, 1, 1, 1)
        table_frame_layout.setSpacing(0)
        table_frame_layout.addWidget(self.table)
        self.content_layout.addWidget(self.table_frame, 1)
        self.table_scrollbars = FloatingScrollBars(self.table)

        self.summary = QLabel("尚未扫描。", self)
        self.summary.setObjectName("ToolDetailLabel")
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.hide()
        self.content_layout.addWidget(self.summary)
        self.content_layout.addWidget(self.progress)

        bottom = QHBoxLayout()
        self.cancel_task_button = QPushButton("取消任务", self)
        self.cancel_task_button.hide()
        self.archive_button = QPushButton("归档选中 Mod", self)
        self.archive_button.setObjectName("PrimaryActionButton")
        self.archive_button.setEnabled(False)
        self.close_button = QPushButton("关闭", self)
        bottom.addWidget(self.cancel_task_button)
        bottom.addStretch(1)
        bottom.addWidget(self.archive_button)
        bottom.addWidget(self.close_button)
        self.content_layout.addLayout(bottom)

        self.status_filter.currentTextChanged.connect(self.proxy.set_status)
        self.search.textChanged.connect(self.proxy.set_needle)
        self.scan_button.clicked.connect(self._start_scan)
        self.select_all_button.clicked.connect(lambda: self._set_all(True))
        self.clear_button.clicked.connect(lambda: self._set_all(False))
        self.reveal_button.clicked.connect(self._reveal_selected)
        self.history_button.clicked.connect(self._show_history)
        self.archive_button.clicked.connect(self._start_archive)
        self.cancel_task_button.clicked.connect(self._cancel_task)
        self.close_button.clicked.connect(self.reject)
        self.table.selectionModel().selectionChanged.connect(
            lambda *_args: self._update_archive_button()
        )
        self._apply_outlined_button_roles()

    def _apply_outlined_button_roles(self) -> None:
        for button in (
            self.add_extra_button,
            self.remove_extra_button,
            self.select_all_button,
            self.clear_button,
            self.reveal_button,
            self.history_button,
            self.cancel_task_button,
            self.close_button,
        ):
            button.setProperty("koiOutlinedButton", True)

    def _add_extra_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择附加卡片目录")
        if not path:
            return
        game = str(self.extra_game.currentData() or "kk")
        for row in range(self.extra_roots.count()):
            item = self.extra_roots.item(row)
            payload = item.data(Qt.ItemDataRole.UserRole) or {}
            if (
                str(payload.get("path", "")).lower() == path.lower()
                and payload.get("game") == game
            ):
                return
        item = QListWidgetItem(f"{game.upper()} | {path}")
        item.setData(Qt.ItemDataRole.UserRole, {"game": game, "path": path})
        self.extra_roots.addItem(item)

    def _remove_extra_root(self) -> None:
        for item in self.extra_roots.selectedItems():
            self.extra_roots.takeItem(self.extra_roots.row(item))

    def _extra_root_payloads(self) -> list[dict[str, str]]:
        return [
            dict(self.extra_roots.item(row).data(Qt.ItemDataRole.UserRole) or {})
            for row in range(self.extra_roots.count())
        ]

    def _set_busy(self, busy: bool) -> None:
        for widget in (
            self.scan_button,
            self.add_extra_button,
            self.remove_extra_button,
            self.extra_game,
            self.workers_combo,
            self.select_all_button,
            self.clear_button,
            self.history_button,
        ):
            widget.setEnabled(not busy)
        self.cancel_task_button.setVisible(busy)
        self.progress.setVisible(busy)
        if not busy:
            self.progress.setValue(100)
        self._update_archive_button()

    def _run_task(self, mode: str, payload: dict) -> None:
        if self.task_thread is not None:
            return
        self.task_mode = mode
        self._set_busy(True)
        thread = QThread(self)
        worker = _UnusedModTaskWorker(mode, payload)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_task_finished)
        worker.failed.connect(self._on_task_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_task_refs)
        self.task_thread = thread
        self.task_worker = worker
        thread.start()

    def _start_scan(self) -> None:
        self.summary.setText("正在准备扫描范围...")
        self._run_task(
            "scan",
            {
                "sources": self.sources,
                "repository_path": self.repository_path,
                "extra_card_roots": self._extra_root_payloads(),
                "workers": int(self.workers_combo.currentData() or 3),
            },
        )

    def _start_archive(self) -> None:
        selected = self._selected_items()
        if not selected:
            QMessageBox.information(self, "提示", "请先选择要归档的高置信候选。")
            return
        total_size = sum(item.file_size for item in selected)
        reply = QMessageBox.question(
            self,
            "确认归档选中 Mod",
            f"将把 {len(selected)} 个 Mod（{_format_size(total_size)}）移动到：\n{self.repository_path}\n\n"
            "每个文件都会记录原路径和 SHA256，可从“归档历史”恢复。继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._run_task(
            "archive", {"selected": selected, "repository_path": self.repository_path}
        )

    def _cancel_task(self) -> None:
        if self.task_worker is not None:
            self.task_worker.cancel()
            self.summary.setText("正在取消；已完成的依赖缓存和归档记录会保留...")

    @Slot(str, int, int, int, str)
    def _on_progress(
        self, stage: str, current: int, total: int, cache_hits: int, detail: str
    ) -> None:
        labels = {
            "index": "更新 Mods 索引",
            "cache": "读取卡片依赖缓存",
            "parse": "解析变化卡片",
            "classify": "分类 Mod",
            "archive": "归档选中 Mod",
            "restore": "恢复归档批次",
        }
        percent = int(current * 100 / total) if total else 0
        self.progress.setValue(max(0, min(100, percent)))
        name = Path(detail.splitlines()[-1]).name if detail else "准备中"
        cache_text = f" · 缓存命中 {cache_hits}" if cache_hits else ""
        self.summary.setText(
            f"{labels.get(stage, stage)}：{current}/{total}{cache_text} · {name}"
        )

    @Slot(object)
    def _on_task_finished(self, value) -> None:
        mode = self.task_mode
        self._set_busy(False)
        if mode == "scan" and isinstance(value, UnusedModAnalysisResult):
            self.analysis = value
            self.model.set_rows(value.candidates)
            counts = {status: value.status_count(status) for status in STATUS_ORDER}
            cache_hits = sum(source.cache_hits for source in value.sources)
            parsed = sum(source.parsed_cards for source in value.sources)
            self.summary.setText(
                f"扫描完成：未发现引用 {counts['未发现引用']} · 已引用 {counts['已发现引用']} · "
                f"受保护 {counts['受保护']} · 无法判断 {counts['无法判断']} · 索引异常 {counts['索引异常']} · "
                f"缓存命中 {cache_hits} · 本次解析 {parsed}"
            )
            if value.cancelled:
                QMessageBox.information(
                    self, "扫描已取消", "扫描未完整完成；已完成的依赖缓存已保留。"
                )
            incomplete = [source for source in value.sources if not source.complete]
            if incomplete and not value.cancelled:
                details = []
                for source in incomplete:
                    reason = (source.errors or source.warnings or ["扫描未完整完成"])[0]
                    details.append(f"{source.source_label}：{reason}")
                QMessageBox.warning(
                    self,
                    "部分来源无法判断",
                    "以下来源不会生成可归档候选：\n" + "\n".join(details[:8]),
                )
            logger = getattr(self.parent(), "log", None)
            if callable(logger):
                logger(
                    f"[未引用 Mod 审核] 扫描完成：候选 {counts['未发现引用']}，已引用 {counts['已发现引用']}，"
                    f"受保护 {counts['受保护']}，无法判断 {counts['无法判断']}，缓存命中 {cache_hits}，本次解析 {parsed}。"
                )
        elif mode == "archive" and isinstance(value, UnusedModArchiveBatch):
            archived_paths = {
                item.source_path for item in value.items if item.status == "archived"
            }
            self.model.remove_paths(archived_paths)
            self.summary.setText(
                f"归档批次 {value.batch_id}：成功 {value.archived_count}/{len(value.items)}"
            )
            QMessageBox.information(
                self,
                "归档完成",
                f"批次：{value.batch_id}\n成功归档：{value.archived_count}/{len(value.items)}\n"
                f"批次清单：\n{value.manifest_path}",
            )
            logger = getattr(self.parent(), "log", None)
            if callable(logger):
                logger(
                    f"[未引用 Mod 审核] 归档批次 {value.batch_id}：成功 {value.archived_count}/{len(value.items)}，"
                    f"告警 {len(value.warnings)}。"
                )
        elif mode == "restore" and isinstance(value, UnusedModArchiveBatch):
            QMessageBox.information(
                self,
                "恢复完成",
                f"批次：{value.batch_id}\n已恢复：{value.restored_count}/{len(value.items)}\n状态：{value.status}",
            )
            logger = getattr(self.parent(), "log", None)
            if callable(logger):
                logger(
                    f"[未引用 Mod 审核] 恢复批次 {value.batch_id}：已恢复 {value.restored_count}/{len(value.items)}，"
                    f"状态 {value.status}。"
                )
            self.rescan_after_task = True
        if self.close_after_task:
            self.close_after_task = False
            self.rescan_after_task = False
            super().reject()

    @Slot(str)
    def _on_task_failed(self, error: str) -> None:
        self._set_busy(False)
        QMessageBox.critical(self, "操作失败", error)
        self.summary.setText(f"操作失败：{error}")

    @Slot()
    def _clear_task_refs(self) -> None:
        self.task_thread = None
        self.task_worker = None
        self.task_mode = ""
        self._update_archive_button()
        if self.rescan_after_task and not self.close_after_task:
            self.rescan_after_task = False
            QTimer.singleShot(0, self._start_scan)

    def _set_all(self, checked: bool) -> None:
        selection_model = self.table.selectionModel()
        if selection_model is None:
            return
        if not checked:
            selection_model.clearSelection()
            self._update_archive_button()
            return

        rows = self.proxy.visible_selectable_rows()
        selection = QItemSelection()
        last_column = max(0, self.proxy.columnCount() - 1)
        if rows:
            range_start = previous = rows[0]
            for proxy_row in rows[1:]:
                if proxy_row == previous + 1:
                    previous = proxy_row
                    continue
                selection.select(
                    self.proxy.index(range_start, 0),
                    self.proxy.index(previous, last_column),
                )
                range_start = previous = proxy_row
            selection.select(
                self.proxy.index(range_start, 0),
                self.proxy.index(previous, last_column),
            )
        selection_model.select(
            selection,
            QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        self._update_archive_button()

    def _update_archive_button(self) -> None:
        busy = self.task_thread is not None
        selection_model = self.table.selectionModel()
        has_selection = selection_model is not None and selection_model.hasSelection()
        self.archive_button.setEnabled(not busy and has_selection)

    def _selected_items(self) -> list[UnusedModCandidate]:
        selection_model = self.table.selectionModel()
        if selection_model is None:
            return []
        selected: list[UnusedModCandidate] = []
        for proxy_index in selection_model.selectedRows(0):
            source_index = self.proxy.mapToSource(proxy_index)
            if not source_index.isValid() or not (
                0 <= source_index.row() < len(self.model.rows)
            ):
                continue
            item = self.model.rows[source_index.row()]
            if item.selectable:
                selected.append(item)
        return selected

    def _selected_candidate(self) -> UnusedModCandidate | None:
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        source_index = self.proxy.mapToSource(index)
        if 0 <= source_index.row() < len(self.model.rows):
            return self.model.rows[source_index.row()]
        return None

    def _reveal_selected(self) -> None:
        item = self._selected_candidate()
        if item is None:
            return
        path = Path(item.path)
        if not path.exists():
            QMessageBox.warning(self, "文件不存在", str(path))
            return
        try:
            subprocess.Popen(["explorer", "/select,", str(path)])
        except Exception:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def _show_history(self) -> None:
        batches = list_unused_archive_batches(self.repository_path)
        dialog = ThemedDialog(self, title="未引用 Mod 归档历史")
        dialog.resize(820, 480)
        table = QTableWidget(dialog)
        table.setObjectName("ZipmodPreviewTable")
        table.setColumnCount(5)
        table.setHorizontalHeaderLabels(["批次", "状态", "文件数", "已归档", "已恢复"])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setRowCount(len(batches))
        for row, batch in enumerate(batches):
            values = (
                batch.batch_id,
                batch.status,
                len(batch.items),
                batch.archived_count,
                batch.restored_count,
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                cell.setData(Qt.ItemDataRole.UserRole, batch.manifest_path)
                table.setItem(row, column, cell)
        table.resizeColumnsToContents()
        dialog.content_layout.addWidget(table)
        buttons = QHBoxLayout()
        restore_button = QPushButton("恢复选中批次", dialog)
        close_button = QPushButton("关闭", dialog)
        restore_button.setProperty("koiOutlinedButton", True)
        close_button.setProperty("koiOutlinedButton", True)
        buttons.addStretch(1)
        buttons.addWidget(restore_button)
        buttons.addWidget(close_button)
        dialog.content_layout.addLayout(buttons)

        def restore_selected() -> None:
            row = table.currentRow()
            if row < 0:
                return
            batch = batches[row]
            reply = QMessageBox.question(
                dialog,
                "确认恢复归档批次",
                f"将恢复批次 {batch.batch_id} 中所有可恢复文件。\n已有文件不会被覆盖。继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            allowed = {
                str(item.get("source_key") or ""): str(item.get("mods_root") or "")
                for item in self.sources
            }
            dialog.accept()
            self._run_task(
                "restore",
                {"batch_or_path": batch.manifest_path, "allowed_sources": allowed},
            )

        restore_button.clicked.connect(restore_selected)
        close_button.clicked.connect(dialog.reject)
        restore_button.setEnabled(bool(batches))
        dialog.exec()

    def reject(self) -> None:
        if self.task_worker is not None:
            self.close_after_task = True
            self._cancel_task()
            return
        super().reject()


def _zipmod_unused_move_card_roots(self, game: str, label: str) -> list[dict[str, str]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    roots: list[dict[str, str]] = []
    for key, kind, name in (
        ("female", "character", "女性角色卡"),
        ("male", "character", "男性角色卡"),
        ("coordinate", "coordinate", "服装卡"),
        ("scene", "scene", "场景卡"),
    ):
        raw = str(cfg.get(f"{game}_{key}", "") or "").strip()
        if raw:
            roots.append({"path": raw, "kind": kind, "label": f"{label} {name}"})
    return roots


def _zipmod_unused_move_sources(self) -> list[dict[str, object]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    sources: list[dict[str, object]] = []
    for game, label, source_key in (
        ("kk", "KK", "kk_mods"),
        ("kks", "KKS", "kks_mods"),
    ):
        mods_root = str(cfg.get(f"{game}_mods", "") or "").strip()
        card_roots = _zipmod_unused_move_card_roots(self, game, label)
        if mods_root or card_roots:
            sources.append(
                {
                    "source_key": source_key,
                    "source_label": f"{label} Mods",
                    "game": game,
                    "mods_root": mods_root,
                    "card_roots": card_roots,
                }
            )
    return sources


def move_unused_zipmods_to_repository_ui(self):
    from ui.mod_repository.preview import _refresh_zipmod_preview_from_global_cache

    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    repositories = _configured_mod_repositories(cfg)
    repository_path = next(
        (
            str(item.get("root") or "")
            for item in repositories
            if Path(str(item.get("root") or "")).is_dir()
        ),
        "",
    )
    if not repository_path:
        QMessageBox.information(self, "提示", "请先到软件设置里配置 Mod 仓库目录。")
        return
    if not Path(repository_path).is_dir():
        QMessageBox.warning(
            self, "Mod 仓库不可用", f"Mod 仓库目录不存在：\n{repository_path}"
        )
        return
    sources = _zipmod_unused_move_sources(self)
    usable = [item for item in sources if str(item.get("mods_root") or "").strip()]
    if not usable:
        QMessageBox.information(
            self, "提示", "请先在设置里配置至少一个 KK/KKS Mods 目录。"
        )
        return
    dialog = UnusedModArchiveDialog(
        self,
        sources=usable,
        repository_path=repository_path,
        workers=unused_mod_archive_parse_workers(self),
    )
    dialog.exec()
    _refresh_zipmod_preview_from_global_cache(self)
