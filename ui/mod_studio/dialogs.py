from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core.koi_mod_studio import CATEGORY_PROFILES, ModListEntry

from .dark_style import MOD_STUDIO_FILE_DIALOG_OPTIONS, apply_mod_studio_dark_style


class NewModProjectDialog(QDialog):
    def __init__(self, parent=None, *, default_root: str = ""):
        super().__init__(parent)
        apply_mod_studio_dark_style(self)
        self.setWindowTitle("新建 Onion Mod 项目")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.root_edit = QLineEdit(default_root)
        root_row = QHBoxLayout()
        root_row.addWidget(self.root_edit, 1)
        browse = QPushButton("浏览...")
        browse.clicked.connect(self._browse_root)
        root_row.addWidget(browse)
        form.addRow("项目目录", root_row)
        self.name_edit = QLineEdit("New Mod")
        self.author_edit = QLineEdit()
        self.guid_edit = QLineEdit()
        self.game_combo = QComboBox()
        self.game_combo.addItem("Koikatu / KK", "kk")
        self.game_combo.addItem("Koikatsu Sunshine / KKS（实验）", "kks")
        self.type_combo = QComboBox()
        self.type_combo.addItem("饰品", "accessory")
        self.type_combo.addItem("服装 / 鞋袜", "clothing")
        self.type_combo.addItem("发型", "hair")
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("使用模板换芯（推荐）", "template_retarget")
        self.mode_combo.addItem("从零 Unity 构建（高级）", "new_build")
        form.addRow("名称", self.name_edit)
        form.addRow("作者", self.author_edit)
        form.addRow("GUID（可留空自动生成）", self.guid_edit)
        form.addRow("目标游戏", self.game_combo)
        form.addRow("Mod 类型", self.type_combo)
        form.addRow("制作路线", self.mode_combo)
        layout.addLayout(form)
        hint = QLabel("项目始终在独立工作区构建，不会修改游戏或来源 zipmod。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept_checked)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse_root(self):
        directory = QFileDialog.getExistingDirectory(
            self,
            "选择项目目录的上级目录",
            self.root_edit.text(),
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if directory:
            name = self.name_edit.text().strip() or "New Mod"
            safe = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in name)
            self.root_edit.setText(str(Path(directory) / safe))

    def _accept_checked(self):
        if not self.root_edit.text().strip() or not self.name_edit.text().strip():
            QMessageBox.warning(self, "信息不完整", "项目目录和名称不能为空。")
            return
        self.accept()

    def values(self) -> dict:
        return {
            "root": self.root_edit.text().strip(),
            "name": self.name_edit.text().strip(),
            "author": self.author_edit.text().strip(),
            "guid": self.guid_edit.text().strip(),
            "target_game": str(self.game_combo.currentData()),
            "mod_type": str(self.type_combo.currentData()),
            "workflow_mode": str(self.mode_combo.currentData()),
        }


class ThumbnailEditorDialog(QDialog):
    def __init__(self, image_path: str | Path, parent=None):
        super().__init__(parent)
        apply_mod_studio_dark_style(self)
        self.setWindowTitle("缩略图裁切预览")
        self.resize(520, 570)
        self.source = QImage(str(image_path))
        layout = QVBoxLayout(self)
        self.mode = QComboBox()
        self.mode.addItem("保持原始比例", "original")
        self.mode.addItem("居中裁切为正方形", "square")
        self.mode.currentIndexChanged.connect(self._refresh_preview)
        layout.addWidget(self.mode)
        self.preview = QLabel()
        self.preview.setMinimumSize(420, 420)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview, 1)
        self.info = QLabel()
        self.info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.info)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh_preview()

    def processed_image(self) -> QImage:
        if self.source.isNull() or self.mode.currentData() != "square":
            return self.source.copy()
        side = min(self.source.width(), self.source.height())
        x = (self.source.width() - side) // 2
        y = (self.source.height() - side) // 2
        return self.source.copy(x, y, side, side)

    def _refresh_preview(self):
        image = self.processed_image()
        self.info.setText(f"输出尺寸：{image.width()} × {image.height()}")
        pixmap = QPixmap.fromImage(image)
        self.preview.setPixmap(
            pixmap.scaled(
                420,
                420,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class ModListEditorDialog(QDialog):
    COLUMNS = ("类别", "ID", "名称", "MainAB", "MainData", "ThumbAB", "ThumbTex")

    def __init__(self, entries: list[ModListEntry], parent=None, *, mod_type: str = ""):
        super().__init__(parent)
        apply_mod_studio_dark_style(self)
        self.setWindowTitle("ChaListData 条目")
        self.resize(1050, 560)
        self.entries = [ModListEntry.from_dict(entry.__dict__) for entry in entries]
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.itemSelectionChanged.connect(self._load_selection)
        layout.addWidget(self.table, 1)
        form = QFormLayout()
        self.category_combo = QComboBox()
        for key, profile in CATEGORY_PROFILES.items():
            if mod_type == "accessory" and not key.startswith("accessory_"):
                continue
            if mod_type == "hair" and not key.startswith("hair_"):
                continue
            if mod_type == "clothing" and (
                key.startswith("accessory_") or key.startswith("hair_")
            ):
                continue
            self.category_combo.addItem(f"{profile.category_no} · {profile.label}", key)
        self.id_edit = QLineEdit()
        self.name_edit = QLineEdit()
        self.main_ab_edit = QLineEdit()
        self.main_data_edit = QLineEdit()
        self.thumb_ab_edit = QLineEdit()
        self.thumb_tex_edit = QLineEdit()
        self.parent_edit = QLineEdit()
        self.parent_edit.setPlaceholderText("饰品挂点；留空使用类别默认值")
        form.addRow("类别", self.category_combo)
        form.addRow("ID", self.id_edit)
        form.addRow("名称", self.name_edit)
        form.addRow("MainAB", self.main_ab_edit)
        form.addRow("MainData", self.main_data_edit)
        form.addRow("ThumbAB", self.thumb_ab_edit)
        form.addRow("ThumbTex", self.thumb_tex_edit)
        form.addRow("Parent / 挂点", self.parent_edit)
        layout.addLayout(form)
        actions = QHBoxLayout()
        add_button = QPushButton("新增")
        add_button.clicked.connect(self._add)
        update_button = QPushButton("更新选中")
        update_button.clicked.connect(self._update)
        remove_button = QPushButton("删除选中")
        remove_button.clicked.connect(self._remove)
        actions.addWidget(add_button)
        actions.addWidget(update_button)
        actions.addWidget(remove_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()

    def _entry_from_form(self) -> ModListEntry | None:
        try:
            item_id = int(self.id_edit.text().strip())
        except ValueError:
            QMessageBox.warning(self, "ID 无效", "ID 必须是正整数。")
            return None
        return ModListEntry(
            category=str(self.category_combo.currentData()),
            item_id=item_id,
            name=self.name_edit.text().strip(),
            main_ab=self.main_ab_edit.text().strip().replace("\\", "/"),
            main_data=self.main_data_edit.text().strip(),
            thumb_ab=self.thumb_ab_edit.text().strip().replace("\\", "/"),
            thumb_tex=self.thumb_tex_edit.text().strip(),
            extra={"Parent": self.parent_edit.text().strip()}
            if self.parent_edit.text().strip()
            else {},
        )

    def _add(self):
        entry = self._entry_from_form()
        if entry is not None:
            self.entries.append(entry)
            self._refresh()

    def _update(self):
        row = self.table.currentRow()
        entry = self._entry_from_form()
        if row >= 0 and entry is not None:
            self.entries[row] = entry
            self._refresh()
            self.table.selectRow(row)

    def _remove(self):
        row = self.table.currentRow()
        if row >= 0:
            self.entries.pop(row)
            self._refresh()

    def _load_selection(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self.entries):
            return
        entry = self.entries[row]
        index = self.category_combo.findData(entry.category)
        if index >= 0:
            self.category_combo.setCurrentIndex(index)
        self.id_edit.setText(str(entry.item_id))
        self.name_edit.setText(entry.name)
        self.main_ab_edit.setText(entry.main_ab)
        self.main_data_edit.setText(entry.main_data)
        self.thumb_ab_edit.setText(entry.thumb_ab)
        self.thumb_tex_edit.setText(entry.thumb_tex)
        self.parent_edit.setText(entry.extra.get("Parent", ""))

    def _refresh(self):
        self.table.setRowCount(len(self.entries))
        for row, entry in enumerate(self.entries):
            profile = CATEGORY_PROFILES.get(entry.category)
            values = (
                profile.label if profile else entry.category,
                str(entry.item_id),
                entry.name,
                entry.main_ab,
                entry.main_data,
                entry.thumb_ab,
                entry.thumb_tex,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
