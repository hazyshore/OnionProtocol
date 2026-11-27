from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.koi_loader.zipmod_reader import iter_zipmod_files, read_zipmod_manifest


@dataclass
class ModRow:
    guid: str
    file_name: str
    name: str
    version: str
    author: str
    relative_path: str
    path: str
    file_size: int
    manifest_path: str
    migration_guids: list[str]
    migration_pairs: list[dict[str, str]]


class ScanWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(list, list)
    failed = Signal(str)

    def __init__(self, folder: str):
        super().__init__()
        self.folder = folder
        self._cancelled = False

    @Slot()
    def run(self):
        try:
            root = Path(self.folder)
            files = list(iter_zipmod_files(root))
            rows: list[ModRow] = []
            bad_files: list[str] = []
            total = len(files)
            for index, path in enumerate(files, 1):
                if self._cancelled:
                    break
                rel = str(path.relative_to(root)) if _is_relative_to(path, root) else path.name
                self.progress.emit(index, total, rel)
                manifest = read_zipmod_manifest(path)
                if not manifest or not str(manifest.get("guid", "")).strip():
                    bad_files.append(rel)
                    continue
                rows.append(
                    ModRow(
                        guid=str(manifest.get("guid", "") or "").strip().lower(),
                        file_name=path.name,
                        name=str(manifest.get("name", "") or ""),
                        version=str(manifest.get("version", "") or ""),
                        author=str(manifest.get("author", "") or ""),
                        relative_path=rel,
                        path=str(path),
                        file_size=path.stat().st_size if path.exists() else 0,
                        manifest_path=str(manifest.get("manifest_path", "") or ""),
                        migration_guids=list(manifest.get("migration_guids") or []),
                        migration_pairs=list(manifest.get("migration_pairs") or []),
                    )
                )
            rows.sort(key=lambda item: (item.guid, item.relative_path.lower()))
            self.finished.emit(rows, bad_files)
        except Exception as exc:
            self.failed.emit(str(exc))

    @Slot()
    def cancel(self):
        self._cancelled = True


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except Exception:
        return False


class GPackGuidScannerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("G大整合 GUID JSON 生成器")
        self.resize(1080, 680)
        self.rows: list[ModRow] = []
        self.bad_files: list[str] = []
        self.scan_thread: QThread | None = None
        self.scan_worker: ScanWorker | None = None

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        row_folder = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("选择包含 zipmod 的文件夹")
        btn_choose = QPushButton("选择文件夹")
        btn_choose.clicked.connect(self.choose_folder)
        self.btn_scan = QPushButton("开始扫描")
        self.btn_scan.clicked.connect(self.start_scan)
        self.btn_save = QPushButton("保存 JSON")
        self.btn_save.clicked.connect(self.save_json)
        self.btn_save.setEnabled(False)
        row_folder.addWidget(QLabel("Mod 文件夹："))
        row_folder.addWidget(self.folder_edit, 1)
        row_folder.addWidget(btn_choose)
        row_folder.addWidget(self.btn_scan)
        row_folder.addWidget(self.btn_save)
        layout.addLayout(row_folder)

        row_meta = QHBoxLayout()
        self.name_edit = QLineEdit("G大整合")
        self.version_edit = QLineEdit(datetime.now().strftime("%Y.%m.%d"))
        row_meta.addWidget(QLabel("JSON 名称："))
        row_meta.addWidget(self.name_edit)
        row_meta.addWidget(QLabel("版本："))
        row_meta.addWidget(self.version_edit)
        layout.addLayout(row_meta)

        self.status_label = QLabel("尚未扫描。")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        layout.addWidget(self.status_label)
        layout.addWidget(self.progress)

        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(["GUID", "文件名", "Mod 名称", "版本", "作者", "相对路径", "迁移旧 GUID"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择 Mod 文件夹", self.folder_edit.text().strip() or str(Path.home()))
        if folder:
            self.folder_edit.setText(folder)

    def start_scan(self):
        folder = self.folder_edit.text().strip()
        if not folder:
            QMessageBox.information(self, "提示", "请先选择要扫描的 Mod 文件夹。")
            return
        if not Path(folder).is_dir():
            QMessageBox.warning(self, "路径不可用", "选择的文件夹不存在。")
            return

        self.rows = []
        self.bad_files = []
        self.btn_scan.setEnabled(False)
        self.btn_save.setEnabled(False)
        self.table.setRowCount(0)
        self.status_label.setText("正在收集并读取 zipmod manifest...")
        self.progress.setRange(0, 0)

        thread = QThread(self)
        worker = ScanWorker(folder)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self.on_scan_progress)
        worker.finished.connect(self.on_scan_finished)
        worker.failed.connect(self.on_scan_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self.on_thread_finished)
        self.scan_thread = thread
        self.scan_worker = worker
        thread.start()

    def on_scan_progress(self, current: int, total: int, rel: str):
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(current)
            self.status_label.setText(f"正在扫描：{current}/{total}  {rel}")
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
            self.status_label.setText("没有找到 zipmod 文件。")

    def on_scan_finished(self, rows: list[ModRow], bad_files: list[str]):
        self.rows = rows
        self.bad_files = bad_files
        self.render_table()
        self.btn_save.setEnabled(bool(rows))
        self.status_label.setText(f"扫描完成：有效 {len(rows)} 个，无法读取 manifest {len(bad_files)} 个。")
        self.progress.setRange(0, max(len(rows) + len(bad_files), 1))
        self.progress.setValue(len(rows) + len(bad_files))

    def on_scan_failed(self, message: str):
        QMessageBox.warning(self, "扫描失败", message)
        self.status_label.setText(f"扫描失败：{message}")

    def on_thread_finished(self):
        self.btn_scan.setEnabled(True)
        self.scan_thread = None
        self.scan_worker = None

    def render_table(self):
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.rows))
        for row_index, item in enumerate(self.rows):
            values = [
                item.guid,
                item.file_name,
                item.name,
                item.version,
                item.author,
                item.relative_path,
                ", ".join(item.migration_guids),
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(str(value or ""))
                cell.setToolTip(str(value or ""))
                if col in {0, 1, 3, 6}:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row_index, col, cell)
        self.table.setSortingEnabled(True)

    def save_json(self):
        if not self.rows:
            QMessageBox.information(self, "提示", "还没有可保存的扫描结果。")
            return
        default_name = f"{_safe_file_name(self.name_edit.text() or 'G大整合')}_guid_baseline.json"
        target, _ = QFileDialog.getSaveFileName(self, "保存 GUID JSON", str(Path.home() / default_name), "JSON 文件 (*.json);;所有文件 (*.*)")
        if not target:
            return
        data = self.build_json()
        try:
            Path(target).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        QMessageBox.information(self, "完成", f"已保存 JSON：\n{target}")

    def build_json(self) -> dict[str, object]:
        aliases: list[dict[str, str]] = []
        seen_aliases: set[tuple[str, str]] = set()
        for row in self.rows:
            for old_guid in row.migration_guids:
                key = (str(old_guid).lower(), row.guid)
                if key in seen_aliases:
                    continue
                seen_aliases.add(key)
                aliases.append({"old_guid": key[0], "new_guid": key[1], "file_name": row.file_name})
            for pair in row.migration_pairs:
                old_guid = str(pair.get("guidOld", "") or "").strip().lower()
                new_guid = str(pair.get("guidNew", "") or row.guid).strip().lower()
                if not old_guid:
                    continue
                key = (old_guid, new_guid)
                if key in seen_aliases:
                    continue
                seen_aliases.add(key)
                aliases.append(
                    {
                        "old_guid": old_guid,
                        "new_guid": new_guid,
                        "file_name": row.file_name,
                        "migration_type": str(pair.get("migrationType", "") or ""),
                    }
                )

        return {
            "schema": "onion.g_pack_baseline.v1",
            "name": self.name_edit.text().strip() or "G大整合",
            "version": self.version_edit.text().strip(),
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "source_folder": self.folder_edit.text().strip(),
            "total_mods": len(self.rows),
            "bad_file_count": len(self.bad_files),
            "guids": [
                {
                    "guid": row.guid,
                    "file_name": row.file_name,
                    "name": row.name,
                    "version": row.version,
                    "author": row.author,
                    "relative_path": row.relative_path,
                    "file_size": row.file_size,
                    "manifest_path": row.manifest_path,
                    "migration_guids": row.migration_guids,
                }
                for row in self.rows
            ],
            "aliases": aliases,
            "bad_files": self.bad_files,
        }


def _safe_file_name(text: str) -> str:
    bad = '<>:"/\\|?*\0'
    out = "".join("_" if ch in bad else ch for ch in str(text or "")).strip()
    return out or "g_pack"


def main():
    app = QApplication(sys.argv)
    window = GPackGuidScannerWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
