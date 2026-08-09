from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from core.koi_loader.unused_mod_archive import (
    UNUSED_CARD_TYPES,
    normalize_unused_mod_protected_paths,
)
from ui.dialogs import ThemedDialog
from ui.tab_utils import make_tool_tabs_transparent


PROTECTED_PATHS_CONFIG_KEY = "unused_mod_archive_protected_paths"
PROTECT_SIDELOADER_CONFIG_KEY = "unused_mod_archive_protect_sideloader_modpack"


def load_unused_archive_rules(config: dict | None) -> tuple[list[dict[str, str]], bool]:
    cfg = config if isinstance(config, dict) else {}
    try:
        paths = normalize_unused_mod_protected_paths(
            cfg.get(PROTECTED_PATHS_CONFIG_KEY) or ()
        )
    except (TypeError, ValueError):
        paths = []
    protect_sideloader = cfg.get(PROTECT_SIDELOADER_CONFIG_KEY, True) is not False
    return paths, protect_sideloader


class UnusedModArchiveRulesDialog(ThemedDialog):
    def __init__(
        self,
        parent,
        *,
        sources: list[dict[str, object]],
        protected_paths: list[dict[str, str]],
        protect_sideloader_modpack: bool,
        selected_card_types: list[str],
    ) -> None:
        super().__init__(parent, title=tr("modrepo.unused_rules.title"))
        self.resize(720, 520)
        self.setMinimumSize(620, 460)
        self.sources = list(sources)
        self.protected_paths = normalize_unused_mod_protected_paths(protected_paths)
        self.protect_sideloader_modpack = bool(protect_sideloader_modpack)
        self.selected_card_types = [
            item for item in UNUSED_CARD_TYPES if item in set(selected_card_types)
        ]
        self._build_ui()

    def _build_ui(self) -> None:
        intro = QLabel(tr("modrepo.unused_rules.intro"), self)
        intro.setObjectName("ToolDetailLabel")
        intro.setWordWrap(True)
        self.content_layout.addWidget(intro)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("KoiEditorTabs")
        make_tool_tabs_transparent(self.tabs)
        self.tabs.addTab(
            self._build_path_page(), tr("modrepo.unused_rules.paths_tab")
        )
        self.tabs.addTab(
            self._build_card_page(), tr("modrepo.unused_rules.cards_tab")
        )
        self.content_layout.addWidget(self.tabs, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(tr("modrepo.unused_rules.cancel"), self)
        save = QPushButton(tr("modrepo.unused_rules.save"), self)
        cancel.setProperty("koiOutlinedButton", True)
        save.setObjectName("PrimaryActionButton")
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self._accept_rules)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        self.content_layout.addLayout(buttons)

    def _build_path_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 12, 0, 0)

        self.protect_sideloader_check = QCheckBox(
            tr("modrepo.unused_rules.protect_sideloader"), page
        )
        self.protect_sideloader_check.setChecked(self.protect_sideloader_modpack)
        self.protect_sideloader_check.setToolTip(
            tr("modrepo.unused_rules.protect_sideloader_tooltip")
        )
        layout.addWidget(self.protect_sideloader_check)

        hint = QLabel(tr("modrepo.unused_rules.paths_hint"), page)
        hint.setObjectName("ToolDetailLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        editor = QHBoxLayout()
        self.game_combo = QComboBox(page)
        self.game_combo.setObjectName("UnusedModArchiveComboBox")
        self.game_combo.addItem(tr("modrepo.unused_rules.scope_both"), "both")
        self.game_combo.addItem("KK", "kk")
        self.game_combo.addItem("KKS", "kks")
        self.path_edit = QLineEdit(page)
        self.path_edit.setPlaceholderText(
            tr("modrepo.unused_rules.path_placeholder")
        )
        browse = QPushButton(tr("modrepo.unused_rules.browse"), page)
        add = QPushButton(tr("modrepo.unused_rules.add_or_update"), page)
        browse.setProperty("koiOutlinedButton", True)
        add.setProperty("koiOutlinedButton", True)
        browse.clicked.connect(self._browse_path)
        add.clicked.connect(self._add_or_update_path)
        editor.addWidget(self.game_combo)
        editor.addWidget(self.path_edit, 1)
        editor.addWidget(browse)
        editor.addWidget(add)
        layout.addLayout(editor)

        self.path_list = QListWidget(page)
        # Plain QListWidget items are transparent because queue widgets paint their own rows.
        self.path_list.setObjectName("FastPlainQueue")
        self.path_list.setAlternatingRowColors(True)
        self.path_list.currentItemChanged.connect(self._load_selected_path)
        layout.addWidget(self.path_list, 1)
        for rule in self.protected_paths:
            self._append_rule(rule)

        remove_row = QHBoxLayout()
        remove_row.addStretch(1)
        remove = QPushButton(tr("modrepo.unused_rules.remove"), page)
        remove.setProperty("koiOutlinedButton", True)
        remove.clicked.connect(self._remove_paths)
        remove_row.addWidget(remove)
        layout.addLayout(remove_row)
        return page

    def _build_card_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 12, 0, 0)
        hint = QLabel(tr("modrepo.unused_rules.cards_hint"), page)
        hint.setObjectName("ToolDetailLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        selected = set(self.selected_card_types)
        self.card_checks: dict[str, QCheckBox] = {}
        labels = {
            "character": tr("modrepo.card_type.character"),
            "coordinate": tr("modrepo.card_type.coordinate"),
            "scene": tr("modrepo.card_type.scene"),
        }
        for card_type in UNUSED_CARD_TYPES:
            check = QCheckBox(labels[card_type], page)
            check.setChecked(card_type in selected)
            self.card_checks[card_type] = check
            layout.addWidget(check)
        warning = QLabel(tr("modrepo.unused_rules.cards_warning"), page)
        warning.setObjectName("ToolDetailLabel")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        layout.addStretch(1)
        return page

    def _scope_label(self, game: str) -> str:
        if game == "both":
            return tr("modrepo.unused_rules.scope_both")
        return game.upper()

    def _append_rule(self, rule: dict[str, str]) -> None:
        item = QListWidgetItem(
            f"{self._scope_label(rule['game'])} | {rule['path']}"
        )
        item.setData(Qt.ItemDataRole.UserRole, dict(rule))
        self.path_list.addItem(item)

    def _load_selected_path(self, current, _previous) -> None:
        if current is None:
            return
        rule = dict(current.data(Qt.ItemDataRole.UserRole) or {})
        index = self.game_combo.findData(rule.get("game"))
        self.game_combo.setCurrentIndex(max(0, index))
        self.path_edit.setText(str(rule.get("path") or ""))

    def _roots_for_scope(self, game: str) -> list[Path]:
        roots = []
        for source in self.sources:
            source_game = str(source.get("game") or "").lower()
            raw_root = str(source.get("mods_root") or "").strip()
            if raw_root and (game == "both" or source_game == game):
                roots.append(Path(raw_root))
        return roots

    def _browse_path(self) -> None:
        game = str(self.game_combo.currentData() or "both")
        roots = self._roots_for_scope(game)
        initial = str(next((root for root in roots if root.is_dir()), Path.home()))
        chosen = QFileDialog.getExistingDirectory(
            self, tr("modrepo.unused_rules.choose_directory"), initial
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
            tr("modrepo.unused_rules.invalid_path_title"),
            tr("modrepo.unused_rules.path_outside_roots"),
        )

    def _add_or_update_path(self) -> None:
        raw = {
            "game": str(self.game_combo.currentData() or "both"),
            "path": self.path_edit.text(),
        }
        try:
            rule = normalize_unused_mod_protected_paths([raw])[0]
        except (IndexError, TypeError, ValueError) as exc:
            QMessageBox.warning(
                self,
                tr("modrepo.unused_rules.invalid_path_title"),
                str(exc),
            )
            return
        selected_row = self.path_list.currentRow()
        rules = self._current_path_rules()
        duplicate = next(
            (
                index
                for index, item in enumerate(rules)
                if index != selected_row
                and item["game"] == rule["game"]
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
            item.setText(f"{self._scope_label(rule['game'])} | {rule['path']}")
        self.path_list.clearSelection()
        self.path_list.setCurrentItem(None)
        self.path_edit.clear()

    def _remove_paths(self) -> None:
        for item in self.path_list.selectedItems():
            self.path_list.takeItem(self.path_list.row(item))
        self.path_edit.clear()

    def _current_path_rules(self) -> list[dict[str, str]]:
        return [
            dict(self.path_list.item(row).data(Qt.ItemDataRole.UserRole) or {})
            for row in range(self.path_list.count())
        ]

    def _accept_rules(self) -> None:
        selected_types = [
            card_type
            for card_type in UNUSED_CARD_TYPES
            if self.card_checks[card_type].isChecked()
        ]
        if not selected_types:
            QMessageBox.warning(
                self,
                tr("modrepo.unused_rules.card_type_required_title"),
                tr("modrepo.unused_rules.card_type_required"),
            )
            self.tabs.setCurrentIndex(1)
            return
        if len(selected_types) != len(UNUSED_CARD_TYPES):
            reply = QMessageBox.question(
                self,
                tr("modrepo.unused_rules.reduced_scope_title"),
                tr("modrepo.unused_rules.reduced_scope_warning"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.tabs.setCurrentIndex(1)
                return
        protect_sideloader = self.protect_sideloader_check.isChecked()
        if not protect_sideloader:
            reply = QMessageBox.question(
                self,
                tr("modrepo.unused_rules.disable_sideloader_title"),
                tr("modrepo.unused_rules.disable_sideloader_warning"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.protect_sideloader_check.setChecked(True)
                self.tabs.setCurrentIndex(0)
                return
            protect_sideloader = False
        self.protected_paths = normalize_unused_mod_protected_paths(
            self._current_path_rules()
        )
        self.protect_sideloader_modpack = protect_sideloader
        self.selected_card_types = selected_types
        self.accept()
