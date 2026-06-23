from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QComboBox, QLabel, QSizePolicy, QProgressBar, QCheckBox
from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from app.constants import (
    DEFAULT_PACK_COMPRESSION_LEVEL,
    DEFAULT_PACK_DICTIONARY_SIZE,
    DEFAULT_PACK_METHOD,
    DEFAULT_PACK_SOLID_BLOCK_SIZE,
    DEFAULT_PACK_THREAD_COUNT,
    DEFAULT_PACK_WORD_SIZE,
    PACK_COMPRESSION_LEVEL_OPTIONS,
    PACK_DICTIONARY_OPTIONS,
    PACK_METHOD_OPTIONS,
    PACK_SOLID_BLOCK_OPTIONS,
    PACK_THREAD_OPTIONS,
    PACK_WORD_SIZE_OPTIONS,
)
from app.icon_resources import icon_file_path
from core.utils import pack_compression_level_value, pack_level_preset
from ui.elided_label import ElidedLabel
from ui.long_press_button import LongPressActionButton
from ui.queue_widgets import DropListWidget

def setup_pack_page(window):
    self = window
    layout = QVBoxLayout(self.tab_pack)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_params, lp = self.create_card("伪装打包规则设置", "KoiSharePanel")
    _apply_pack_card_layout(lp)

    h_row1 = QHBoxLayout()
    h_row1.setContentsMargins(0, 0, 0, 0)
    h_row1.setSpacing(10)
    self.cb_onion_encrypt = QCheckBox("启用 Onion 专属加密")
    self.cb_onion_encrypt.setToolTip("启用后压缩包结构会被 Onion 层加密隐藏，压缩软件无法直接识别或修复。")
    h_row1.addWidget(self.cb_onion_encrypt)
    h_row1.addSpacing(20)
    self.add_form_label(h_row1, "密码:")
    self.pack_pwd = QLineEdit()
    self.pack_pwd.setObjectName("ValueLineEdit")
    self.pack_pwd.setPlaceholderText("普通模式为压缩密码；专属加密模式为 Onion 密码")
    h_row1.addWidget(self.pack_pwd)
    h_row1.addSpacing(20)
    self.add_form_label(h_row1, "压缩等级:")
    self.pack_level = QComboBox()
    self.pack_level.setObjectName("ValueComboBox")
    self.pack_level.addItems(list(PACK_COMPRESSION_LEVEL_OPTIONS))
    self.pack_level.setCurrentText(DEFAULT_PACK_COMPRESSION_LEVEL)
    h_row1.addWidget(self.pack_level)
    lp.addLayout(h_row1)

    h_row2 = QHBoxLayout()
    h_row2.setContentsMargins(0, 0, 0, 0)
    h_row2.setSpacing(10)
    self.add_form_label(h_row2, "压缩格式:")
    self.pack_format = QComboBox()
    self.pack_format.setObjectName("ValueComboBox")
    self.pack_format.addItems(["7z"])
    self.pack_format.setCurrentText("7z")
    h_row2.addWidget(self.pack_format)
    h_row2.addSpacing(20)
    self.add_form_label(h_row2, "单文件分卷大小:")
    self.pack_vol = QComboBox()
    self.pack_vol.setObjectName("ValueComboBox")
    self.pack_vol.addItems(["100M", "500M", "1G", "2G", "4G"])
    self.pack_vol.setCurrentText("4G") 
    h_row2.addWidget(self.pack_vol)
    h_row2.addSpacing(20)
    self.add_form_label(h_row2, "压缩字典大小:")
    self.pack_dict_size = QComboBox()
    self.pack_dict_size.setObjectName("ValueComboBox")
    self.pack_dict_size.addItems(list(PACK_DICTIONARY_OPTIONS))
    self.pack_dict_size.setCurrentText(DEFAULT_PACK_DICTIONARY_SIZE)
    h_row2.addWidget(self.pack_dict_size)
    lp.addLayout(h_row2)

    h_row3 = QHBoxLayout()
    h_row3.setContentsMargins(0, 0, 0, 0)
    h_row3.setSpacing(10)
    self.add_form_label(h_row3, "压缩方法:")
    self.pack_method = QComboBox()
    self.pack_method.setObjectName("ValueComboBox")
    self.pack_method.addItems(list(PACK_METHOD_OPTIONS))
    self.pack_method.setCurrentText(DEFAULT_PACK_METHOD)
    h_row3.addWidget(self.pack_method)
    h_row3.addSpacing(20)
    self.add_form_label(h_row3, "单词大小:")
    self.pack_word_size = QComboBox()
    self.pack_word_size.setObjectName("ValueComboBox")
    self.pack_word_size.addItems(list(PACK_WORD_SIZE_OPTIONS))
    self.pack_word_size.setCurrentText(DEFAULT_PACK_WORD_SIZE)
    h_row3.addWidget(self.pack_word_size)
    h_row3.addSpacing(20)
    self.add_form_label(h_row3, "固实数据大小:")
    self.pack_solid_block = QComboBox()
    self.pack_solid_block.setObjectName("ValueComboBox")
    self.pack_solid_block.addItems(list(PACK_SOLID_BLOCK_OPTIONS))
    self.pack_solid_block.setCurrentText(DEFAULT_PACK_SOLID_BLOCK_SIZE)
    h_row3.addWidget(self.pack_solid_block)
    lp.addLayout(h_row3)

    h_row4 = QHBoxLayout()
    h_row4.setContentsMargins(0, 0, 0, 0)
    h_row4.setSpacing(10)
    self.add_form_label(h_row4, "CPU 线程数:")
    self.pack_thread_count = QComboBox()
    self.pack_thread_count.setObjectName("ValueComboBox")
    self.pack_thread_count.addItems(list(PACK_THREAD_OPTIONS))
    self.pack_thread_count.setCurrentText(DEFAULT_PACK_THREAD_COUNT)
    h_row4.addWidget(self.pack_thread_count)
    h_row4.addSpacing(20)
    self.add_form_label(h_row4, "伪装层数:")
    self.pack_layers = QComboBox()
    self.pack_layers.setObjectName("ValueComboBox")
    self.pack_layers.addItems(["1层 (标准)", "2层", "3层", "4层"])
    self.pack_layers.setCurrentText("1层 (标准)")
    h_row4.addWidget(self.pack_layers)
    h_row4.addSpacing(20)
    self.cb_pack_use_media_name = QCheckBox("使用伪装媒体名字")
    self.cb_pack_use_media_name.setToolTip("开启后输出文件名使用随机选中的媒体素材名，例如 素材名_part1.jpg；关闭时使用待伪装文件夹名。")
    h_row4.addWidget(self.cb_pack_use_media_name)
    h_row4.addStretch(1)
    lp.addLayout(h_row4)
    self.cb_onion_encrypt.toggled.connect(lambda checked: self.pack_layers.setEnabled(not checked))
    self.pack_level.currentTextChanged.connect(lambda text: _apply_pack_level_preset(self, text))
    _apply_pack_level_preset(self, self.pack_level.currentText())
    layout.addWidget(group_params)

    group_media, lm_outer = self.create_card("伪装素材池 (存放正常图片/视频的文件夹)", "KoiSharePanel")
    _apply_pack_card_layout(lm_outer)
    lm = QHBoxLayout()
    lm.setContentsMargins(0, 0, 0, 0)
    lm.setSpacing(10)
    self.media_line = QLineEdit()
    self.media_line.setObjectName("PathLineEdit")
    self.media_line.setPlaceholderText("请选择包含素材的文件夹...")
    self.media_line.setReadOnly(True)
    self.btn_pack_choose_media = QPushButton("更改目录")
    self.btn_pack_choose_media.clicked.connect(lambda: self.choose_dir(self.media_line, "伪装素材池目录"))
    self.btn_pack_open_media = QPushButton("打开目录")
    self.btn_pack_open_media.clicked.connect(lambda: self.open_dir_from_line(self.media_line, "伪装素材池目录"))
    for button in (self.btn_pack_choose_media, self.btn_pack_open_media):
        button.setFixedHeight(30)
    lm.addWidget(self.media_line)
    lm.addWidget(self.btn_pack_choose_media)
    lm.addWidget(self.btn_pack_open_media)
    lm_outer.addLayout(lm)
    layout.addWidget(group_media)

    group_queue, lq = self.create_card("待伪装文件夹队列 (拖入需要伪装的文件夹)", "KoiShareQueuePanel")
    _apply_pack_card_layout(lq)
    group_queue.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    group_queue.setMinimumHeight(150)
    self.list_widget_pack = DropListWidget(is_dir_only=True, placeholder_text="⬇️ 请将需要伪装的【文件夹】拖拽到此处...")
    self.list_widget_pack.setObjectName("TaskQueue")
    self.list_widget_pack.set_remove_icon_path(icon_file_path("cancel.svg", self.icons_dir))
    self.list_widget_pack.set_compact_queue_items()
    self.list_widget_pack.setMinimumHeight(78)
    self.list_widget_pack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    lq.addWidget(self.list_widget_pack)
    self.btn_clear_pack_queue = QPushButton("清空列表")
    self.btn_clear_pack_queue.setFixedHeight(30)
    self.btn_clear_pack_queue.clicked.connect(self.clear_pack_queue)
    lq.addWidget(self.btn_clear_pack_queue)
    layout.addWidget(group_queue, 1)

    group_out, out_layout = self.create_card("伪装输出目录", "KoiSharePanel")
    _apply_pack_card_layout(out_layout)
    lo = QHBoxLayout()
    lo.setContentsMargins(0, 0, 0, 0)
    lo.setSpacing(10)
    self.out_pack_line = QLineEdit(str(self.default_pack_dir))
    self.out_pack_line.setObjectName("PathLineEdit")
    self.out_pack_line.setReadOnly(True)
    self.btn_pack_choose_out = QPushButton("更改目录")
    self.btn_pack_choose_out.clicked.connect(lambda: self.choose_dir(self.out_pack_line, "伪装输出目录"))
    self.btn_pack_open_out = QPushButton("打开目录")
    self.btn_pack_open_out.clicked.connect(lambda: self.open_dir_from_line(self.out_pack_line, "伪装输出目录"))
    for button in (self.btn_pack_choose_out, self.btn_pack_open_out):
        button.setFixedHeight(30)
    lo.addWidget(self.out_pack_line)
    lo.addWidget(self.btn_pack_choose_out)
    lo.addWidget(self.btn_pack_open_out)
    out_layout.addLayout(lo)
    layout.addWidget(group_out)

    self.pack_progress_label = ElidedLabel("伪装进度：等待任务")
    self.pack_progress_label.setObjectName("TaskProgressLabel")
    self.pack_progress_bar = QProgressBar()
    self.pack_progress_bar.setObjectName("TaskProgressBar")
    self.pack_progress_bar.setRange(0, 100)
    self.pack_progress_bar.setValue(0)
    self.pack_progress_bar.setFormat("%p%")
    layout.addWidget(self.pack_progress_label)
    layout.addWidget(self.pack_progress_bar)

    self.btn_start_pack = LongPressActionButton("开始伪装")
    self.btn_start_pack.setObjectName("PrimaryActionButton")
    self.btn_start_pack.setHintText("按住确认启动伪装任务")
    icon_pack_path = icon_file_path("package-closed.svg", self.icons_dir)
    self.pack_start_icon = QIcon(icon_pack_path)
    self.btn_start_pack.setIcon(self.pack_start_icon)
    self.btn_start_pack.setIconSize(QSize(20, 20))
    self.btn_start_pack.setFixedHeight(48) 
    self.btn_start_pack.longPressed.connect(self.start_packing)
    layout.addWidget(self.btn_start_pack)


def _apply_pack_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(8)


def _set_combo_text(combo, value):
    if combo is None or value is None:
        return
    if combo.findText(value) >= 0:
        combo.setCurrentText(value)


def _apply_pack_level_preset(window, level_text):
    preset = pack_level_preset(level_text)
    _set_combo_text(getattr(window, "pack_method", None), preset.get("method"))
    _set_combo_text(getattr(window, "pack_dict_size", None), preset.get("dictionary"))
    _set_combo_text(getattr(window, "pack_word_size", None), preset.get("word"))
    _set_combo_text(getattr(window, "pack_solid_block", None), preset.get("solid"))
    _set_combo_text(getattr(window, "pack_thread_count", None), preset.get("threads"))
    enabled = pack_compression_level_value(level_text) > 0
    for name in ("pack_method", "pack_dict_size", "pack_word_size", "pack_solid_block"):
        widget = getattr(window, name, None)
        if widget is not None:
            widget.setEnabled(enabled)
