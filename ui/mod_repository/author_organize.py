from __future__ import annotations

import os
from pathlib import Path

from app.i18n import tr
from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QThread,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
)

from core.koi_loader.zipmod_cache import (
    AUTHOR_ORGANIZE_SOURCE_KEYS,
    ZipmodAuthorOrganizePlanItem,
    ZipmodAuthorOrganizePreview,
    analyze_zipmods_by_author_organization,
    normalize_author_organize_protected_paths,
)
from ui.dialogs import ThemedDialog
from ui.floating_scrollbars import FloatingScrollBars


AUTHOR_RULES_CONFIG_KEY = "author_organize_protected_paths"
AUTHOR_SIDELOADER_CONFIG_KEY = "author_organize_protect_sideloader_modpack"
AUTHOR_COMPATIBILITY_CONFIG_KEY = "author_organize_protect_compatibility_directories"


_ACTION_LABELS = {
    "move": "modrepo.author_organize.action_move",
    "duplicate": "modrepo.author_organize.action_duplicate",
    "existing": "modrepo.author_organize.action_existing",
    "hard_protected": "modrepo.author_organize.action_hard_protected",
    "sideloader_protected": "modrepo.author_organize.action_sideloader",
    "compatibility_protected": "modrepo.author_organize.action_compatibility",
    "user_protected": "modrepo.author_organize.action_user",
    "content_protected": "modrepo.author_organize.action_content",
    "mixed": "modrepo.author_organize.action_mixed",
    "unknown": "modrepo.author_organize.action_unknown",
    "unhandled": "modrepo.author_organize.action_unhandled",
    "missing": "modrepo.author_organize.action_missing",
    "outside_root": "modrepo.author_organize.action_outside",
}


def load_author_organize_rules(config: dict | None) -> tuple[list[dict[str, str]], bool, bool]:
    cfg = config if isinstance(config, dict) else {}
    try:
        paths = normalize_author_organize_protected_paths(
            cfg.get(AUTHOR_RULES_CONFIG_KEY) or ()
        )
    except (TypeError, ValueError):
        paths = []
    return (
        paths,
        cfg.get(AUTHOR_SIDELOADER_CONFIG_KEY, True) is not False,
        cfg.get(AUTHOR_COMPATIBILITY_CONFIG_KEY, True) is not False,
    )


class _AuthorOrganizePreviewModel(QAbstractTableModel):
    COLUMNS = (
        "modrepo.author_organize.column_action",
        "modrepo.author_organize.column_source",
        "modrepo.author_organize.column_name",
        "modrepo.author_organize.column_author",
        "modrepo.author_organize.column_current",
        "modrepo.author_organize.column_target",
        "modrepo.author_organize.column_reason",
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows: list[ZipmodAuthorOrganizePlanItem] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(self.COLUMNS[section])
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        item = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            values = (
                tr(_ACTION_LABELS.get(item.action, "modrepo.author_organize.action_unknown")),
                item.source_label,
                item.file_name,
                item.author or tr("modrepo.author_organize.unknown_author"),
                item.path,
                item.destination_path,
                item.reason,
            )
            return values[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return "\n".join(
                value
                for value in (item.path, item.destination_path, item.reason)
                if value
            )
        return None

    def set_preview(self, preview: ZipmodAuthorOrganizePreview) -> None:
        self.beginResetModel()
        self.rows = list(preview.items)
        self.endResetModel()


class _AuthorOrganizePreviewWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, options: dict[str, object]) -> None:
        super().__init__()
        self.options = dict(options)
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self) -> None:
        def callback(current: int, total: int, detail: str) -> bool:
            self.progress.emit(int(current), int(total), str(detail))
            return not self.cancelled

        try:
            preview = analyze_zipmods_by_author_organization(
                progress_callback=callback,
                **self.options,
            )
            self.finished.emit(preview)
        except Exception as exc:
            self.failed.emit(str(exc))


class AuthorOrganizeDialog(ThemedDialog):
    def __init__(
        self,
        parent,
        *,
        sources: list[dict[str, object]],
        protected_paths: list[dict[str, str]],
        protect_sideloader_modpack: bool,
        protect_compatibility_directories: bool,
        archive_protected_paths: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(parent, title=tr("modrepo.author_organize.title"))
        self.resize(1320, 820)
        self.setMinimumSize(980, 660)
        self.sources = list(sources)
        self.source_keys = tuple(
            str(source.get("source_key") or "")
            for source in self.sources
            if str(source.get("source_key") or "")
        ) or AUTHOR_ORGANIZE_SOURCE_KEYS
        self.protected_paths = normalize_author_organize_protected_paths(protected_paths)
        self.archive_protected_paths = list(archive_protected_paths or [])
        self.protect_sideloader_modpack = bool(protect_sideloader_modpack)
        self.protect_compatibility_directories = bool(protect_compatibility_directories)
        self.preview: ZipmodAuthorOrganizePreview | None = None
        self.preview_thread: QThread | None = None
        self.preview_worker: _AuthorOrganizePreviewWorker | None = None
        self.close_after_preview = False
        self._build_ui()
        self._start_preview()

    def _build_ui(self) -> None:
        scope = QLabel(self)
        scope.setObjectName("ToolDetailLabel")
        scope.setWordWrap(True)
        source_text = "\n".join(
            f"{source.get('source_label') or source.get('source_key')}: {source.get('root') or tr('modrepo.author_organize.unconfigured')}"
            for source in self.sources
        )
        scope.setText(
            tr("modrepo.author_organize.sources")
            + source_text
            + "\n\n"
            + tr("modrepo.author_organize.destination")
        )
        scope.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(scope)

        options = QHBoxLayout()
        self.sideloader_check = QCheckBox(
            tr("modrepo.author_organize.protect_sideloader"), self
        )
        self.sideloader_check.setChecked(self.protect_sideloader_modpack)
        self.compatibility_check = QCheckBox(
            tr("modrepo.author_organize.protect_compatibility"), self
        )
        self.compatibility_check.setChecked(self.protect_compatibility_directories)
        self.sideloader_check.setToolTip(tr("modrepo.author_organize.sideloader_tooltip"))
        self.compatibility_check.setToolTip(tr("modrepo.author_organize.compatibility_tooltip"))
        self.sideloader_check.stateChanged.connect(lambda _state: self._invalidate_preview())
        self.compatibility_check.stateChanged.connect(lambda _state: self._invalidate_preview())
        options.addWidget(self.sideloader_check)
        options.addWidget(self.compatibility_check)
        options.addStretch(1)
        self.content_layout.addLayout(options)

        protection_label = QLabel(tr("modrepo.author_organize.protection_hint"), self)
        protection_label.setObjectName("ToolDetailLabel")
        protection_label.setWordWrap(True)
        self.content_layout.addWidget(protection_label)

        editor = QHBoxLayout()
        self.source_combo = QComboBox(self)
        self.source_combo.setObjectName("UnusedModArchiveComboBox")
        self.source_combo.addItem(tr("modrepo.author_organize.all_sources"), "all")
        for source in self.sources:
            key = str(source.get("source_key") or "")
            if key:
                self.source_combo.addItem(str(source.get("source_label") or key), key)
        self.path_edit = QLineEdit(self)
        self.path_edit.setPlaceholderText(tr("modrepo.author_organize.path_placeholder"))
        browse = QPushButton(tr("modrepo.author_organize.browse"), self)
        add = QPushButton(tr("modrepo.author_organize.add_or_update"), self)
        import_archive = QPushButton(tr("modrepo.author_organize.import_archive"), self)
        for button in (browse, add, import_archive):
            button.setProperty("koiOutlinedButton", True)
        browse.clicked.connect(self._browse_path)
        add.clicked.connect(self._add_or_update_path)
        import_archive.clicked.connect(self._import_archive_paths)
        editor.addWidget(self.source_combo)
        editor.addWidget(self.path_edit, 1)
        editor.addWidget(browse)
        editor.addWidget(add)
        editor.addWidget(import_archive)
        self.content_layout.addLayout(editor)

        self.path_list = QListWidget(self)
        self.path_list.setObjectName("FastPlainQueue")
        self.path_list.setMaximumHeight(96)
        self.path_list.setAlternatingRowColors(True)
        self.path_list.currentItemChanged.connect(self._load_selected_path)
        self.content_layout.addWidget(self.path_list)
        for rule in self.protected_paths:
            self._append_rule(rule)
        path_buttons = QHBoxLayout()
        path_buttons.addStretch(1)
        remove = QPushButton(tr("modrepo.author_organize.remove_rule"), self)
        remove.setProperty("koiOutlinedButton", True)
        remove.clicked.connect(self._remove_paths)
        path_buttons.addWidget(remove)
        self.content_layout.addLayout(path_buttons)

        self.summary = QLabel(tr("modrepo.author_organize.preview_pending"), self)
        self.summary.setObjectName("ToolDetailLabel")
        self.summary.setWordWrap(True)
        self.content_layout.addWidget(self.summary)
        self.table_frame = QFrame(self)
        self.table_frame.setObjectName("UnusedModArchiveTableFrame")
        table_layout = QVBoxLayout(self.table_frame)
        table_layout.setContentsMargins(1, 1, 1, 1)
        table_layout.setSpacing(0)
        self.model = _AuthorOrganizePreviewModel(self)
        self.table = QTableView(self.table_frame)
        self.table.setObjectName("UnusedModArchiveTable")
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((110, 130, 210, 150, 310, 310, 180)):
            self.table.setColumnWidth(column, width)
        table_layout.addWidget(self.table)
        self.content_layout.addWidget(self.table_frame, 1)
        self.table_scrollbars = FloatingScrollBars(self.table)

        buttons = QHBoxLayout()
        self.cancel_preview_button = QPushButton(tr("modrepo.author_organize.cancel_preview"), self)
        self.refresh_button = QPushButton(tr("modrepo.author_organize.refresh_preview"), self)
        self.start_button = QPushButton(tr("modrepo.author_organize.start"), self)
        close = QPushButton(tr("modrepo.author_organize.close"), self)
        for button in (self.cancel_preview_button, self.refresh_button, close):
            button.setProperty("koiOutlinedButton", True)
        self.start_button.setObjectName("PrimaryActionButton")
        self.cancel_preview_button.hide()
        self.refresh_button.clicked.connect(self._start_preview)
        self.start_button.clicked.connect(self._accept_options)
        close.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_preview_button)
        buttons.addStretch(1)
        buttons.addWidget(self.refresh_button)
        buttons.addWidget(self.start_button)
        buttons.addWidget(close)
        self.content_layout.addLayout(buttons)

    def _options(self) -> dict[str, object]:
        return {
            "source_keys": self.source_keys,
            "protected_paths": self.protected_paths,
            "protect_sideloader_modpack": self.sideloader_check.isChecked(),
            "protect_compatibility_directories": self.compatibility_check.isChecked(),
        }

    def _set_busy(self, busy: bool) -> None:
        for widget in (
            self.source_combo,
            self.path_edit,
            self.sideloader_check,
            self.compatibility_check,
            self.refresh_button,
            self.start_button,
        ):
            widget.setEnabled(not busy)
        self.cancel_preview_button.setVisible(busy)
        if busy:
            self.start_button.setEnabled(False)

    def _start_preview(self) -> None:
        if self.preview_thread is not None:
            return
        self.preview = None
        self.model.set_preview(ZipmodAuthorOrganizePreview())
        self.summary.setText(tr("modrepo.author_organize.preview_scanning"))
        self._set_busy(True)
        thread = QThread(self)
        worker = _AuthorOrganizePreviewWorker(self._options())
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_preview_progress)
        worker.finished.connect(self._on_preview_finished)
        worker.failed.connect(self._on_preview_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_preview_refs)
        self.preview_thread = thread
        self.preview_worker = worker
        thread.start()

    def _on_preview_progress(self, current: int, total: int, detail: str) -> None:
        file_name = Path(detail.splitlines()[-1]).name if detail else ""
        if total <= 0:
            self.summary.setText(
                tr("modrepo.author_organize.preview_collecting", value1=file_name)
            )
            return
        self.summary.setText(
            tr(
                "modrepo.author_organize.preview_progress",
                value1=current,
                value2=total,
                value3=file_name,
            )
        )

    def _on_preview_finished(self, preview: ZipmodAuthorOrganizePreview) -> None:
        self._set_busy(False)
        self.preview = preview
        self.model.set_preview(preview)
        if preview.cancelled:
            self.summary.setText(tr("modrepo.author_organize.preview_cancelled"))
        else:
            self.summary.setText(self._summary_text(preview))
        self.start_button.setEnabled(not preview.cancelled)
        if self.close_after_preview:
            super().reject()

    def _on_preview_failed(self, error: str) -> None:
        self._set_busy(False)
        self.preview = None
        self.summary.setText(tr("modrepo.author_organize.preview_failed", value1=error))
        QMessageBox.warning(self, tr("modrepo.author_organize.preview_failed_title"), error)
        if self.close_after_preview:
            super().reject()

    def _clear_preview_refs(self) -> None:
        self.preview_thread = None
        self.preview_worker = None

    def _summary_text(self, preview: ZipmodAuthorOrganizePreview) -> str:
        return tr(
            "modrepo.author_organize.preview_summary",
            value1=preview.scanned,
            value2=preview.action_count("move"),
            value3=preview.action_count("duplicate"),
            value4=preview.action_count("existing"),
            value5=preview.action_count("user_protected"),
            value6=preview.action_count("sideloader_protected"),
            value7=preview.action_count("compatibility_protected")
            + preview.action_count("hard_protected"),
            value8=preview.action_count("content_protected")
            + preview.action_count("mixed")
            + preview.action_count("unknown")
            + preview.action_count("unhandled"),
        )

    def _source_for_key(self, key: str) -> dict[str, object] | None:
        return next(
            (source for source in self.sources if str(source.get("source_key") or "") == key),
            None,
        )

    def _append_rule(self, rule: dict[str, str]) -> None:
        item = QListWidgetItem(f"{rule['source']} | {rule['path']}")
        item.setData(Qt.ItemDataRole.UserRole, dict(rule))
        self.path_list.addItem(item)

    def _current_rules(self) -> list[dict[str, str]]:
        return [
            dict(self.path_list.item(row).data(Qt.ItemDataRole.UserRole) or {})
            for row in range(self.path_list.count())
        ]

    def _load_selected_path(self, current, _previous) -> None:
        if current is None:
            return
        rule = dict(current.data(Qt.ItemDataRole.UserRole) or {})
        index = self.source_combo.findData(rule.get("source"))
        self.source_combo.setCurrentIndex(max(0, index))
        self.path_edit.setText(str(rule.get("path") or ""))

    def _add_or_update_path(self) -> None:
        raw = {
            "source": str(self.source_combo.currentData() or "all"),
            "path": self.path_edit.text(),
        }
        try:
            rule = normalize_author_organize_protected_paths([raw])[0]
        except (IndexError, TypeError, ValueError) as exc:
            QMessageBox.warning(self, tr("modrepo.author_organize.invalid_rule_title"), str(exc))
            return
        selected_row = self.path_list.currentRow()
        rules = self._current_rules()
        duplicate = next(
            (
                index for index, item in enumerate(rules)
                if index != selected_row
                and item["source"] == rule["source"]
                and item["path"].casefold() == rule["path"].casefold()
            ),
            -1,
        )
        if duplicate >= 0:
            self.path_list.setCurrentRow(duplicate)
            return
        item = self.path_list.currentItem()
        if item is None:
            self._append_rule(rule)
            self.path_list.setCurrentRow(self.path_list.count() - 1)
        else:
            item.setData(Qt.ItemDataRole.UserRole, rule)
            item.setText(f"{rule['source']} | {rule['path']}")
        self.path_list.clearSelection()
        self.path_list.setCurrentItem(None)
        self.path_edit.clear()
        self._invalidate_preview()

    def _remove_paths(self) -> None:
        for item in self.path_list.selectedItems():
            self.path_list.takeItem(self.path_list.row(item))
        self.path_edit.clear()
        self._invalidate_preview()

    def _invalidate_preview(self) -> None:
        self.preview = None
        self.start_button.setEnabled(False)
        self.summary.setText(tr("modrepo.author_organize.preview_stale"))

    def _browse_path(self) -> None:
        source_key = str(self.source_combo.currentData() or "all")
        sources = self.sources if source_key == "all" else [self._source_for_key(source_key)]
        roots = [
            Path(str(source.get("root") or ""))
            for source in sources
            if source and str(source.get("root") or "").strip()
        ]
        initial = str(next((root for root in roots if root.is_dir()), Path.home()))
        chosen = QFileDialog.getExistingDirectory(
            self, tr("modrepo.author_organize.choose_directory"), initial
        )
        if not chosen:
            return
        chosen_abs = os.path.normcase(os.path.abspath(chosen))
        for root in roots:
            root_abs = os.path.normcase(os.path.abspath(root))
            try:
                if os.path.commonpath((root_abs, chosen_abs)) != root_abs:
                    continue
            except ValueError:
                continue
            relative = os.path.relpath(chosen_abs, root_abs).replace("\\", "/")
            if relative != ".":
                self.path_edit.setText(relative)
                return
        QMessageBox.warning(
            self,
            tr("modrepo.author_organize.invalid_rule_title"),
            tr("modrepo.author_organize.path_outside_sources"),
        )

    def _import_archive_paths(self) -> None:
        mapping = {"kk": "kk_mods", "kks": "kks_mods"}
        imported = 0
        existing = self._current_rules()
        for raw in self.archive_protected_paths:
            game = str(raw.get("game") or "").lower()
            path = str(raw.get("path") or "").strip()
            targets = ("kk_mods", "kks_mods") if game == "both" else (mapping.get(game, ""),)
            for source in targets:
                if not source or source not in self.source_keys:
                    continue
                if any(item["source"] == source and item["path"].casefold() == path.casefold() for item in existing):
                    continue
                rule = {"source": source, "path": path}
                existing.append(rule)
                self._append_rule(rule)
                imported += 1
        if imported:
            self._invalidate_preview()

    def _accept_options(self) -> None:
        if self.preview is None:
            self._start_preview()
            return
        if not self.sideloader_check.isChecked() or not self.compatibility_check.isChecked():
            reply = QMessageBox.question(
                self,
                tr("modrepo.author_organize.disable_protection_title"),
                tr("modrepo.author_organize.disable_protection_warning"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.sideloader_check.setChecked(True)
                self.compatibility_check.setChecked(True)
                self._invalidate_preview()
                return
        self.protected_paths = normalize_author_organize_protected_paths(self._current_rules())
        self.protect_sideloader_modpack = self.sideloader_check.isChecked()
        self.protect_compatibility_directories = self.compatibility_check.isChecked()
        self.accept()

    def options(self) -> dict[str, object]:
        return {
            "source_keys": self.source_keys,
            "protected_paths": self.protected_paths,
            "protect_sideloader_modpack": self.protect_sideloader_modpack,
            "protect_compatibility_directories": self.protect_compatibility_directories,
            "plan": self.preview,
        }

    def reject(self) -> None:
        if self.preview_worker is not None:
            self.close_after_preview = True
            self.preview_worker.cancel()
            self.summary.setText(tr("modrepo.author_organize.cancelling"))
            return
        super().reject()
