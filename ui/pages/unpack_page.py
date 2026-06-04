import os
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QTextEdit, QLineEdit, QPushButton, QCheckBox, QLabel, QSizePolicy, QProgressBar
from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from app.icon_resources import icon_file_path
from ui.long_press_button import LongPressActionButton
from ui.queue_widgets import DropListWidget

def setup_unpack_page(window):
    self = window
    layout = QVBoxLayout(self.tab_unpack)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_pw, pw_layout = self.create_card("密码列表 (一行一个)", "KoiSharePanel")
    _apply_unpack_card_layout(pw_layout)
    self.pw_text = QTextEdit()
    self.pw_text.setObjectName("PasswordBook")
    self.pw_text.setFixedHeight(48)
    self.pw_text.setAcceptDrops(False)
    pw_layout.addWidget(self.pw_text)
    layout.addWidget(group_pw)

    group_out, out_layout = self.create_card("解包输出目录", "KoiSharePanel")
    _apply_unpack_card_layout(out_layout)
    lo = QHBoxLayout()
    lo.setContentsMargins(0, 0, 0, 0)
    lo.setSpacing(10)
    self.out_line = QLineEdit(str(self.default_unpack_dir))
    self.out_line.setObjectName("PathLineEdit")
    self.out_line.setReadOnly(True)
    self.out_line.textChanged.connect(lambda *args: self.update_unpack_space_preview())
    self.btn_unpack_choose_dir = QPushButton("更改目录")
    self.btn_unpack_choose_dir.clicked.connect(lambda: self.choose_dir(self.out_line, "解包输出目录"))
    self.btn_unpack_open_dir = QPushButton("打开目录")
    self.btn_unpack_open_dir.clicked.connect(lambda: self.open_dir_from_line(self.out_line, "解包输出目录"))
    for button in (self.btn_unpack_choose_dir, self.btn_unpack_open_dir):
        button.setFixedHeight(30)
    lo.addWidget(self.out_line)
    lo.addWidget(self.btn_unpack_choose_dir)
    lo.addWidget(self.btn_unpack_open_dir)
    out_layout.addLayout(lo)
    layout.addWidget(group_out)

    group_queue, lq = self.create_card("待解包文件队列 (拖入需要解包的文件)", "KoiShareQueuePanel")
    _apply_unpack_card_layout(lq)
    group_queue.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    group_queue.setMinimumHeight(150)
    self.list_widget_unpack = DropListWidget(is_dir_only=False, placeholder_text="⬇️ 请将需要解包的文件拖拽到此处...")
    self.list_widget_unpack.setObjectName("TaskQueue")
    self.list_widget_unpack.set_remove_icon_path(icon_file_path("cancel.svg", self.icons_dir))
    self.list_widget_unpack.set_compact_queue_items()
    self.list_widget_unpack.setMinimumHeight(78)
    self.list_widget_unpack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.list_widget_unpack.model().rowsInserted.connect(lambda *args: self.update_unpack_space_preview())
    self.list_widget_unpack.model().rowsRemoved.connect(lambda *args: self.update_unpack_space_preview())
    self.list_widget_unpack.queueChanged.connect(self.update_unpack_space_preview)
    lq.addWidget(self.list_widget_unpack)
    self.unpack_space_label = QLabel("📊 解包时空间预估：等待添加文件")
    self.unpack_space_label.setWordWrap(True)
    self.apply_space_label_style(self.unpack_space_label, "idle")
    lq.addWidget(self.unpack_space_label)
    self.btn_clear_unpack_queue = QPushButton("清空列表")
    self.btn_clear_unpack_queue.setFixedHeight(30)
    self.btn_clear_unpack_queue.clicked.connect(self.clear_unpack_queue)
    lq.addWidget(self.btn_clear_unpack_queue)
    layout.addWidget(group_queue, 1)

    group_opt, lo_opt = self.create_card("操作选项", "KoiSharePanel")
    _apply_unpack_card_layout(lo_opt)
    lo_opt.setSpacing(5)
    self.cb_delete = QCheckBox("完全解包成功后，自动删除源文件")
    self.cb_delete.setChecked(False)  # 高风险选项默认关闭，且不从配置自动恢复开启状态
    self.cb_delete.setToolTip("高风险操作：建议确认输出完整后再手动清理源文件。")
    self.cb_keep = QCheckBox("保留中间解包产生的临时文件")
    lo_opt.addWidget(self.cb_delete)
    lo_opt.addWidget(self.cb_keep)
    layout.addWidget(group_opt)

    self.unpack_progress_label = QLabel("解包进度：等待任务")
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
