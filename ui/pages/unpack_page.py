import os
import re
from pathlib import Path
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QTextEdit, QPushButton, QCheckBox, QLabel, QSizePolicy, QProgressBar, QLineEdit
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from app.icon_resources import icon_file_path
from ui.elided_label import ElidedLabel
from ui.long_press_button import LongPressActionButton
from ui.queue_widgets import DropListWidget

try:
    from core.koi_loader.zipmod_reader import read_zipmod_manifest
except Exception:
    read_zipmod_manifest = None

def setup_unpack_page(window):
    self = window
    layout = QVBoxLayout(self.tab_unpack)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_pw, pw_layout = self.create_card("解包密钥", "KoiSharePanel")
    _apply_unpack_card_layout(pw_layout)
    self.pw_text = QTextEdit()
    self.pw_text.setObjectName("PasswordBook")
    self.pw_text.setFixedHeight(48)
    self.pw_text.setAcceptDrops(False)
    pw_layout.addWidget(self.pw_text)

    image_key_header = QHBoxLayout()
    image_key_header.setContentsMargins(0, 0, 0, 0)
    image_key_header.setSpacing(8)
    image_key_label = QLabel("图片密钥")
    image_key_label.setObjectName("FormLabel")
    self.unpack_image_key_fingerprint = QLabel("SHA256: -")
    self.unpack_image_key_fingerprint.setObjectName("ToolDetailLabel")
    self.unpack_image_key_fingerprint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    image_key_header.addWidget(image_key_label)
    image_key_header.addStretch(1)
    image_key_header.addWidget(self.unpack_image_key_fingerprint)
    pw_layout.addLayout(image_key_header)

    image_key_row = QHBoxLayout()
    image_key_row.setContentsMargins(0, 0, 0, 0)
    image_key_row.setSpacing(8)
    self.unpack_image_key_preview = QLabel()
    self.unpack_image_key_preview.setObjectName("ImageKeyPreview")
    self.unpack_image_key_preview.setFixedSize(34, 34)
    self.unpack_image_key_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.unpack_image_key_preview.setPixmap(QPixmap())
    self.unpack_image_key_line = QLineEdit()
    self.unpack_image_key_line.setObjectName("PathLineEdit")
    self.unpack_image_key_line.setReadOnly(True)
    self.unpack_image_key_line.setPlaceholderText("未选择图片密钥")
    self.unpack_image_key_line.setToolTip("必须使用同一个原始图片文件；重新保存、压缩或裁剪后的图片无法解密。")
    self.btn_unpack_choose_image_key = QPushButton("选择")
    self.btn_unpack_choose_image_key.setObjectName("SettingsPathButton")
    self.btn_unpack_clear_image_key = QPushButton("清除")
    self.btn_unpack_clear_image_key.setObjectName("SettingsPathButton")
    for button in (self.btn_unpack_choose_image_key, self.btn_unpack_clear_image_key):
        button.setFixedHeight(28)
    self.btn_unpack_choose_image_key.clicked.connect(lambda: self.choose_image_key_file(self.unpack_image_key_line, self.unpack_image_key_preview, self.unpack_image_key_fingerprint, "解包图片密钥"))
    self.btn_unpack_clear_image_key.clicked.connect(lambda: self.clear_image_key_file(self.unpack_image_key_line, self.unpack_image_key_preview, self.unpack_image_key_fingerprint, "解包图片密钥"))
    image_key_row.addWidget(self.unpack_image_key_preview)
    image_key_row.addWidget(self.unpack_image_key_line, 1)
    image_key_row.addWidget(self.btn_unpack_choose_image_key)
    image_key_row.addWidget(self.btn_unpack_clear_image_key)
    pw_layout.addLayout(image_key_row)
    layout.addWidget(group_pw)

    group_queue, lq = self.create_card("", "KoiShareQueuePanel")
    _apply_unpack_card_layout(lq)
    group_queue.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    group_queue.setMinimumHeight(150)
    queue_header = QHBoxLayout()
    queue_header.setContentsMargins(0, 0, 0, 0)
    queue_header.setSpacing(8)
    queue_title = QLabel("待解包文件队列 (拖入需要解包的文件或文件夹)")
    queue_title.setObjectName("CardTitle")
    self.unpack_queue_count_label = QLabel("当前：0 个")
    self.unpack_queue_count_label.setObjectName("QueueCountBadge")
    self.unpack_queue_count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    queue_header.addWidget(queue_title)
    queue_header.addStretch(1)
    queue_header.addWidget(self.unpack_queue_count_label)
    lq.addLayout(queue_header)

    self.list_widget_unpack = DropListWidget(is_dir_only=False, placeholder_text="")
    self.list_widget_unpack.setObjectName("TaskQueue")
    self.list_widget_unpack.set_remove_icon_path(icon_file_path("cancel.svg", self.icons_dir))
    self.list_widget_unpack.set_compact_queue_items()
    self.list_widget_unpack.set_folder_drop_scan(
        True,
        recursive=True,
        file_filter=_is_unpack_folder_candidate,
        filter_direct_files=False,
    )
    self.list_widget_unpack.setMinimumHeight(78)
    self.list_widget_unpack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.list_widget_unpack.model().rowsInserted.connect(lambda *args: _refresh_unpack_queue_count(self))
    self.list_widget_unpack.model().rowsRemoved.connect(lambda *args: _refresh_unpack_queue_count(self))
    self.list_widget_unpack.queueChanged.connect(lambda: _refresh_unpack_queue_state(self))
    self.list_widget_unpack.folderScanFinished.connect(lambda added, scanned, folder: self.log(f"[队列] 已扫描拖入文件夹，识别候选 {scanned} 个，新增 {added} 个。"))
    lq.addWidget(self.list_widget_unpack)
    self.btn_clear_unpack_queue = QPushButton("清空列表")
    self.btn_clear_unpack_queue.setFixedHeight(30)
    self.btn_clear_unpack_queue.clicked.connect(self.clear_unpack_queue)
    lq.addWidget(self.btn_clear_unpack_queue)
    layout.addWidget(group_queue, 1)
    _refresh_unpack_queue_state(self)

    group_opt, lo_opt = self.create_card("操作选项", "KoiSharePanel")
    _apply_unpack_card_layout(lo_opt)
    lo_opt.setSpacing(5)
    self.cb_delete = QCheckBox("完全解包成功后，自动删除源文件")
    self.cb_delete.setChecked(False)  # 高风险选项默认关闭，且不从配置自动恢复开启状态
    self.cb_delete.setToolTip("高风险操作：建议确认输出完整后再手动清理源文件。")
    self.cb_keep = QCheckBox("保留中间解包产生的临时文件")
    self.cb_clear_unpack_queue_done = QCheckBox("解压完清空队列")
    self.cb_clear_unpack_queue_done.setToolTip("解包成功或部分完成后，自动清空待解包文件队列。失败时保留队列，方便重试。")
    opt_row = QHBoxLayout()
    opt_row.setContentsMargins(0, 0, 0, 0)
    opt_row.setSpacing(18)
    opt_row.addWidget(self.cb_delete)
    opt_row.addWidget(self.cb_keep)
    opt_row.addWidget(self.cb_clear_unpack_queue_done)
    opt_row.addStretch(1)
    lo_opt.addLayout(opt_row)
    layout.addWidget(group_opt)

    self.unpack_progress_label = ElidedLabel("解包进度：等待任务")
    self.unpack_progress_label.setObjectName("TaskProgressLabel")
    self.unpack_progress_bar = QProgressBar()
    self.unpack_progress_bar.setObjectName("TaskProgressBar")
    self.unpack_progress_bar.setRange(0, 100)
    self.unpack_progress_bar.setValue(0)
    self.unpack_progress_bar.setFormat("%p%")
    layout.addWidget(self.unpack_progress_label)
    layout.addWidget(self.unpack_progress_bar)

    self.btn_start_unpack = LongPressActionButton("开始解包")
    self.btn_start_unpack.setObjectName("PrimaryActionButton")
    self.btn_start_unpack.setHintText("按住确认启动解包任务")
    icon_unpack_path = icon_file_path("package-open.svg", self.icons_dir)
    self.unpack_start_icon = QIcon(icon_unpack_path)
    self.btn_start_unpack.setIcon(self.unpack_start_icon)
    self.btn_start_unpack.setIconSize(QSize(20, 20)) 
    self.btn_start_unpack.setFixedHeight(48) 
    self.btn_start_unpack.longPressed.connect(self.start_unpacking)
    layout.addWidget(self.btn_start_unpack)


def _apply_unpack_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(8)


def _refresh_unpack_queue_state(window):
    _refresh_unpack_queue_count(window)


def _refresh_unpack_queue_count(window):
    label = getattr(window, "unpack_queue_count_label", None)
    queue = getattr(window, "list_widget_unpack", None)
    if label is not None and queue is not None:
        label.setText(f"当前：{queue.real_count()} 个")


def _is_unpack_folder_candidate(path):
    path = Path(path)
    lower_name = path.name.lower()
    archive_exts = (".zip", ".rar", ".7z")
    media_exts = (".jpg", ".jpeg", ".png", ".gif", ".mp4", ".mp3", ".wav", ".bmp", ".avi")
    if lower_name.endswith(".zip") and _is_koi_zipmod_archive(path):
        return False
    if lower_name.endswith(archive_exts):
        return True
    if lower_name.endswith(media_exts):
        return True
    if (
        ".part" in lower_name and lower_name.endswith(".rar")
        or bool(re.search(r"\.\d{3}$", lower_name))
        or bool(re.search(r"\.(r|z)\d{2,3}$", lower_name))
        or bool(re.search(r"\.7z\.\d{3}$", lower_name))
    ):
        return True
    return False


def _is_koi_zipmod_archive(path):
    if read_zipmod_manifest is None:
        return False
    try:
        return bool(read_zipmod_manifest(Path(path)))
    except Exception:
        return False
