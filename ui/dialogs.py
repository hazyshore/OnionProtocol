from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices

class MissingToolDialog(QDialog):
    def __init__(self, parent, msg):
        super().__init__(parent)
        self.setWindowTitle("系统环境缺失提示")
        self.setMinimumWidth(450)
        
        if parent:
            self.setStyleSheet(parent.styleSheet())
            
        layout = QVBoxLayout(self)
        layout.setSpacing(15)
        layout.setContentsMargins(20, 20, 20, 20)
        
        label = QLabel(msg)
        label.setWordWrap(True)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #f38ba8;")
        layout.addWidget(label)
        
        path_warning = QLabel("⚠️ 注意：安装时请不要更改 WinRAR 与 7-Zip 的安装位置，保持默认！")
        path_warning.setWordWrap(True)
        path_warning.setStyleSheet("font-size: 13px; font-weight: bold; color: #f9e2af;") 
        layout.addWidget(path_warning)
        
        layout.addSpacing(5) 
        
        btn_layout = QHBoxLayout()
        btn_winrar = QPushButton("🌐 WinRAR 官网")
        btn_winrar.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://www.winrar.com.cn")))
        btn_7zip = QPushButton("🌐 7-Zip 官网")
        btn_7zip.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://www.7-zip.org/")))
        
        btn_ok = QPushButton("确定")
        btn_ok.clicked.connect(self.accept)
        
        btn_layout.addWidget(btn_winrar)
        btn_layout.addWidget(btn_7zip)
        btn_layout.addStretch() 
        btn_layout.addWidget(btn_ok)
        layout.addLayout(btn_layout)


def fix_progress_dialog_width(progress, width: int = 520):
    """Keep QProgressDialog from resizing horizontally for long file names."""
    try:
        width = int(width or 520)
        progress.setMinimumWidth(width)
        progress.setMaximumWidth(width)
        progress.setFixedWidth(width)
        label = progress.findChild(QLabel)
        if label is not None:
            label.setWordWrap(True)
            label.setMinimumWidth(max(260, width - 64))
            label.setMaximumWidth(max(260, width - 64))
    except Exception:
        pass
    return progress


def configure_total_progress_dialog(progress, format_text: str = "总进度 %p%"):
    """Make a QProgressDialog use the same determinate total-progress bar style as task pages."""
    try:
        if progress.minimum() == 0 and progress.maximum() == 0:
            progress.setRange(0, 1)
            progress.setValue(0)
        for bar in progress.findChildren(QProgressBar):
            bar.setObjectName("TaskProgressBar")
            bar.setTextVisible(True)
            bar.setFormat(str(format_text or "%p%"))
            bar.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            bar.setInvertedAppearance(False)
    except Exception:
        pass
    return progress
