from PySide6.QtWidgets import QVBoxLayout, QTextEdit, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QLineEdit, QFileDialog, QMessageBox
from PySide6.QtCore import Qt, QSize
from app.icon_resources import icon_exists
from app.i18n import tr


def _clean_log_icon(self):
    """优先使用 clean-log.svg，兼容用户误写的 clean-log.avg。"""
    for icon_name in ("clean-log.svg", "clean-log.avg"):
        icon_path = self.sidebar_icon_path(icon_name)
        if icon_path and icon_exists(icon_path):
            return self.tinted_svg_icon(icon_name, "#D9B9FF", 18)
    return None


def setup_log_page(window):
    self = window
    self.tab_log.setObjectName("LogPage")
    layout = QVBoxLayout(self.tab_log)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_log, layout_log = self.create_card("", "KoiShareQueuePanel")
    layout_log.setContentsMargins(18, 14, 18, 16)
    layout_log.setSpacing(8)
    group_log.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    header_layout = QHBoxLayout()
    header_layout.setContentsMargins(0, 0, 0, 0)
    header_layout.setSpacing(8)

    title_label = QLabel(tr("log.title"))
    title_label.setObjectName("CardTitle")
    title_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    header_layout.addWidget(title_label, 1)

    self.btn_clear_log = QPushButton()
    self.btn_clear_log.setObjectName("CleanLogButton")
    self.btn_clear_log.setFixedSize(30, 30)
    self.btn_clear_log.setToolTip(tr("log.clear_tooltip"))
    clean_icon = _clean_log_icon(self)
    if clean_icon is not None and not clean_icon.isNull():
        self.btn_clear_log.setIcon(clean_icon)
        self.btn_clear_log.setIconSize(QSize(18, 18))
    else:
        self.btn_clear_log.setText(tr("log.clear_fallback"))
    self.btn_clear_log.clicked.connect(self.clear_log_text)
    header_layout.addWidget(self.btn_clear_log, 0, Qt.AlignmentFlag.AlignVCenter)

    self.log_search_line = QLineEdit()
    self.log_search_line.setObjectName("PathLineEdit")
    self.log_search_line.setPlaceholderText(tr("log.search"))
    self.log_search_line.setFixedWidth(180)
    self.log_search_line.returnPressed.connect(lambda: find_log_text(self))
    header_layout.addWidget(self.log_search_line)

    self.btn_export_log = QPushButton(tr("log.export"))
    self.btn_export_log.setObjectName("LogActionButton")
    self.btn_export_log.setFixedHeight(30)
    self.btn_export_log.clicked.connect(lambda: export_log_text(self))
    header_layout.addWidget(self.btn_export_log)

    layout_log.addLayout(header_layout)

    self.log_text = QTextEdit()
    self.log_text.setObjectName("LogConsole")
    self.log_text.setReadOnly(True)
    self.log_text.setMinimumHeight(120)
    self.log_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    layout_log.addWidget(self.log_text)
    layout.addWidget(group_log, 1)


def export_log_text(self):
    text = self.log_text.toPlainText() if hasattr(self, "log_text") else ""
    if not text.strip():
        QMessageBox.information(self, tr("log.empty.title"), tr("log.empty.message"))
        return
    path, _ = QFileDialog.getSaveFileName(self, tr("log.export.title"), "OnionProtocol_log.txt", tr("log.export.filter"))
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        QMessageBox.information(self, tr("log.export.completed_title"), tr("log.export.completed", path=path))
    except Exception as exc:
        QMessageBox.warning(self, tr("log.export.failed"), str(exc))


def find_log_text(self):
    keyword = self.log_search_line.text().strip() if hasattr(self, "log_search_line") else ""
    if not keyword or not hasattr(self, "log_text"):
        return
    if not self.log_text.find(keyword):
        cursor = self.log_text.textCursor()
        cursor.movePosition(cursor.MoveOperation.Start)
        self.log_text.setTextCursor(cursor)
        self.log_text.find(keyword)
