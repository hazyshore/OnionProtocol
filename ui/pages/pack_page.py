from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QGridLayout, QLineEdit, QPushButton, QComboBox, QLabel, QSizePolicy, QProgressBar, QCheckBox, QWidget
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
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
    PACK_WORD_SIZE_OPTIONS,
)
from app.icon_resources import icon_file_path
from core.pack_options import normalize_pack_thread_count, pack_compression_level_value, pack_level_preset, pack_thread_options
from ui.elided_label import ElidedLabel
from ui.long_press_button import LongPressActionButton
from ui.queue_widgets import DropListWidget

DISABLED_COMBO_DISPLAY_TEXT = "-"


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
    self.cb_pack_export_plain_copy = QCheckBox("同时输出未加密版")
    self.cb_pack_export_plain_copy.setToolTip("启用 Onion 专属加密或填写普通压缩密码时，额外输出一份未加密 7z 压缩包，文件名会带“未加密”标记。")
    self.add_form_label(h_row1, "密钥方式:")
    self.pack_key_mode = QComboBox()
    self.pack_key_mode.setObjectName("ValueComboBox")
    self.pack_key_mode.addItems(["密码", "图片", "图片 + 密码", "无密码"])
    self.pack_key_mode.setCurrentText("密码")
    self.pack_key_mode.setMinimumWidth(110)
    self.pack_key_mode.setMaximumWidth(130)
    self.pack_key_mode.setToolTip("仅在 Onion 专属加密开启时生效；普通模式仍使用压缩密码。")
    h_row1.addWidget(self.pack_key_mode)
    self.add_form_label(h_row1, "密码:")
    self.pack_pwd = QLineEdit()
    self.pack_pwd.setObjectName("ValueLineEdit")
    self.pack_pwd.setPlaceholderText("普通模式为压缩密码；专属加密模式为 Onion 密码")
    self.pack_pwd.setMinimumWidth(160)
    h_row1.addWidget(self.pack_pwd, 1)
    lp.addLayout(h_row1)

    self.pack_image_key_row = QWidget()
    pack_image_key_layout = QHBoxLayout(self.pack_image_key_row)
    pack_image_key_layout.setContentsMargins(0, 0, 0, 0)
    pack_image_key_layout.setSpacing(8)
    pack_image_key_label = QLabel("图片密钥")
    pack_image_key_label.setObjectName("FormLabel")
    pack_image_key_label.setMinimumWidth(64)
    self.pack_image_key_preview = QLabel()
    self.pack_image_key_preview.setObjectName("ImageKeyPreview")
    self.pack_image_key_preview.setFixedSize(34, 34)
    self.pack_image_key_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.pack_image_key_preview.setPixmap(QPixmap())
    self.pack_image_key_line = QLineEdit()
    self.pack_image_key_line.setObjectName("PathLineEdit")
    self.pack_image_key_line.setReadOnly(True)
    self.pack_image_key_line.setPlaceholderText("未选择图片密钥")
    self.pack_image_key_line.setToolTip("必须使用同一个原始图片文件；重新保存、压缩或裁剪后的图片无法解密。")
    self.pack_image_key_fingerprint = QLabel("SHA256: -")
    self.pack_image_key_fingerprint.setObjectName("ToolDetailLabel")
    self.pack_image_key_fingerprint.setMinimumWidth(96)
    self.btn_pack_choose_image_key = QPushButton("选择")
    self.btn_pack_choose_image_key.setObjectName("SettingsPathButton")
    self.btn_pack_clear_image_key = QPushButton("清除")
    self.btn_pack_clear_image_key.setObjectName("SettingsPathButton")
    for button in (self.btn_pack_choose_image_key, self.btn_pack_clear_image_key):
        button.setFixedHeight(28)
    self.btn_pack_choose_image_key.clicked.connect(lambda: self.choose_image_key_file(self.pack_image_key_line, self.pack_image_key_preview, self.pack_image_key_fingerprint, "打包图片密钥"))
    self.btn_pack_clear_image_key.clicked.connect(lambda: self.clear_image_key_file(self.pack_image_key_line, self.pack_image_key_preview, self.pack_image_key_fingerprint, "打包图片密钥"))
    pack_image_key_layout.addWidget(pack_image_key_label)
    pack_image_key_layout.addWidget(self.pack_image_key_preview)
    pack_image_key_layout.addWidget(self.pack_image_key_line, 1)
    pack_image_key_layout.addWidget(self.pack_image_key_fingerprint)
    pack_image_key_layout.addWidget(self.btn_pack_choose_image_key)
    pack_image_key_layout.addWidget(self.btn_pack_clear_image_key)
    lp.addWidget(self.pack_image_key_row)

    options_grid = QGridLayout()
    options_grid.setContentsMargins(0, 0, 0, 0)
    options_grid.setHorizontalSpacing(24)
    options_grid.setVerticalSpacing(8)
    self.pack_layers = QComboBox()
    self.pack_layers.setObjectName("ValueComboBox")
    self.pack_layers.addItems(["1层 (标准)", "2层", "3层", "4层"])
    self.pack_layers.setCurrentText("1层 (标准)")
    _add_pack_combo_field(options_grid, "伪装层数", self.pack_layers, 118, 0, 0)

    self.pack_format = QComboBox()
    self.pack_format.setObjectName("ValueComboBox")
    self.pack_format.addItems(["7z"])
    self.pack_format.setCurrentText("7z")
    _add_pack_combo_field(options_grid, "压缩格式", self.pack_format, 82, 0, 1)

    self.pack_vol = QComboBox()
    self.pack_vol.setObjectName("ValueComboBox")
    self.pack_vol.addItems(["100M", "500M", "1G", "2G", "4G"])
    self.pack_vol.setCurrentText("4G") 
    _add_pack_combo_field(options_grid, "单文件分卷", self.pack_vol, 90, 0, 2)

    self.pack_dict_size = QComboBox()
    self.pack_dict_size.setObjectName("ValueComboBox")
    self.pack_dict_size.addItems(list(PACK_DICTIONARY_OPTIONS))
    self.pack_dict_size.setCurrentText(DEFAULT_PACK_DICTIONARY_SIZE)
    _add_pack_combo_field(options_grid, "压缩字典", self.pack_dict_size, 102, 0, 3)

    self.pack_method = QComboBox()
    self.pack_method.setObjectName("ValueComboBox")
    self.pack_method.addItems(list(PACK_METHOD_OPTIONS))
    self.pack_method.setCurrentText(DEFAULT_PACK_METHOD)
    _add_pack_combo_field(options_grid, "压缩方法", self.pack_method, 102, 1, 0)

    self.pack_word_size = QComboBox()
    self.pack_word_size.setObjectName("ValueComboBox")
    self.pack_word_size.addItems(list(PACK_WORD_SIZE_OPTIONS))
    self.pack_word_size.setCurrentText(DEFAULT_PACK_WORD_SIZE)
    _add_pack_combo_field(options_grid, "单词大小", self.pack_word_size, 82, 1, 1)

    self.pack_solid_block = QComboBox()
    self.pack_solid_block.setObjectName("ValueComboBox")
    self.pack_solid_block.addItems(list(PACK_SOLID_BLOCK_OPTIONS))
    self.pack_solid_block.setCurrentText(DEFAULT_PACK_SOLID_BLOCK_SIZE)
    _add_pack_combo_field(options_grid, "固实数据", self.pack_solid_block, 102, 1, 2)

    self.pack_thread_count = QComboBox()
    self.pack_thread_count.setObjectName("ValueComboBox")
    self.pack_thread_count.addItems(list(pack_thread_options(DEFAULT_PACK_METHOD)))
    self.pack_thread_count.setCurrentText(DEFAULT_PACK_THREAD_COUNT)
    _add_pack_combo_field(options_grid, "CPU 线程数", self.pack_thread_count, 82, 1, 3)

    self.pack_level = QComboBox()
    self.pack_level.setObjectName("ValueComboBox")
    self.pack_level.addItems(list(PACK_COMPRESSION_LEVEL_OPTIONS))
    self.pack_level.setCurrentText(DEFAULT_PACK_COMPRESSION_LEVEL)
    _add_pack_combo_field(options_grid, "压缩等级", self.pack_level, 148, 2, 0)

    self.cb_pack_use_media_name = QCheckBox("使用伪装媒体名字")
    self.cb_pack_use_media_name.setToolTip("开启后输出文件名使用随机选中的媒体素材名；第 1 个分卷不追加 _part1，后续分卷仍用 _part2 区分。")
    _add_pack_check_field(options_grid, self.cb_pack_use_media_name, 2, 1)
    _add_pack_check_field(options_grid, self.cb_pack_export_plain_copy, 2, 2)
    self.cb_pack_remove_used_media = QCheckBox("用后移除伪装素材")
    self.cb_pack_remove_used_media.setToolTip("开启后，成功用于伪装输出的媒体素材会从素材池删除；建议先确认素材池已有备份。")
    _add_pack_check_field(options_grid, self.cb_pack_remove_used_media, 2, 3)
    lp.addLayout(options_grid)
    self.cb_onion_encrypt.toggled.connect(lambda _checked: _sync_pack_onion_options(self))
    self.pack_key_mode.currentTextChanged.connect(lambda _text: _sync_pack_onion_options(self))
    _sync_pack_onion_options(self)
    self.pack_method.currentTextChanged.connect(lambda _text: _sync_pack_thread_options(self))
    self.pack_method.currentTextChanged.connect(lambda _text: _sync_pack_method_detail_options(self))
    self.pack_level.currentTextChanged.connect(lambda text: _apply_pack_level_preset(self, text))
    self.pack_level.activated.connect(lambda _index: _apply_pack_level_preset(self, self.pack_level.currentText()))
    _apply_pack_level_preset(self, self.pack_level.currentText())
    layout.addWidget(group_params)

    group_queue, lq = self.create_card("", "KoiShareQueuePanel")
    _apply_pack_card_layout(lq)
    group_queue.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    group_queue.setMinimumHeight(150)
    queue_header = QHBoxLayout()
    queue_header.setContentsMargins(0, 0, 0, 0)
    queue_header.setSpacing(8)
    queue_title = QLabel("待伪装文件夹队列 (拖入需要伪装的文件夹)")
    queue_title.setObjectName("CardTitle")
    self.btn_open_pack_output_dir = QPushButton("打开输出目录")
    self.btn_open_pack_output_dir.setObjectName("SettingsPathButton")
    self.btn_open_pack_output_dir.setFixedHeight(28)
    self.btn_open_pack_output_dir.clicked.connect(lambda: self.open_dir_from_line(self.out_pack_line, "伪装输出目录"))
    queue_header.addWidget(queue_title)
    queue_header.addStretch(1)
    queue_header.addWidget(self.btn_open_pack_output_dir)
    lq.addLayout(queue_header)

    self.list_widget_pack = DropListWidget(is_dir_only=True, placeholder_text="")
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


def _add_pack_combo_field(grid_layout, label_text, combo, combo_width=96, row=0, column=0):
    field = QWidget()
    field_layout = QVBoxLayout(field)
    field_layout.setContentsMargins(0, 0, 0, 0)
    field_layout.setSpacing(3)
    label = QLabel(label_text)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(combo_width)
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    field_layout.addWidget(label)
    combo.setProperty("compactPackCombo", True)
    combo.setMinimumWidth(combo_width)
    combo.setMaximumWidth(combo_width)
    combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    field_layout.addWidget(combo)
    field.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    grid_layout.addWidget(field, row, column)


def _add_pack_check_field(grid_layout, check, row=0, column=0):
    field = QWidget()
    field_layout = QVBoxLayout(field)
    field_layout.setContentsMargins(0, 0, 0, 0)
    field_layout.setSpacing(3)
    spacer_label = QLabel("")
    spacer_label.setObjectName("FormLabel")
    spacer_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    field_layout.addWidget(spacer_label)
    field_layout.addWidget(check)
    field.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    grid_layout.addWidget(field, row, column)


def _apply_pack_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(8)


def _set_combo_text(combo, value):
    if combo is None or value is None:
        return
    if combo.findText(value) >= 0:
        combo.setCurrentText(value)


def combo_actual_text(combo):
    if combo is None:
        return ""
    current = combo.currentText()
    if current != DISABLED_COMBO_DISPLAY_TEXT:
        return current
    stored = combo.property("disabledDisplayStoredText")
    return str(stored or "")


def set_combo_disabled_display(combo, disabled, placeholder=DISABLED_COMBO_DISPLAY_TEXT):
    if combo is None:
        return
    placeholder = str(placeholder)
    current = combo.currentText()
    stored = combo.property("disabledDisplayStoredText")
    actual = str(stored or "")
    if current and current != placeholder:
        actual = current

    combo.blockSignals(True)
    try:
        if disabled:
            if actual:
                combo.setProperty("disabledDisplayStoredText", actual)
            if combo.findText(placeholder) < 0:
                combo.insertItem(0, placeholder)
            combo.setCurrentText(placeholder)
            combo.setEnabled(False)
        else:
            combo.setEnabled(True)
            restore_text = str(combo.property("disabledDisplayStoredText") or actual or "")
            if restore_text and combo.findText(restore_text) >= 0:
                combo.setCurrentText(restore_text)
            placeholder_index = combo.findText(placeholder)
            if placeholder_index >= 0:
                combo.removeItem(placeholder_index)
            combo.setProperty("disabledDisplayStoredText", "")
    finally:
        combo.blockSignals(False)


def _apply_pack_level_preset(window, level_text):
    preset = pack_level_preset(level_text)
    _set_combo_text(getattr(window, "pack_method", None), preset.get("method"))
    _sync_pack_thread_options(window)
    _set_combo_text(getattr(window, "pack_dict_size", None), preset.get("dictionary"))
    _set_combo_text(getattr(window, "pack_word_size", None), preset.get("word"))
    _set_combo_text(getattr(window, "pack_solid_block", None), preset.get("solid"))
    _set_combo_text(getattr(window, "pack_thread_count", None), preset.get("threads"))
    sync_pack_compression_detail_options(window, level_text)


def _sync_pack_method_detail_options(window):
    level_combo = getattr(window, "pack_level", None)
    level_enabled = pack_compression_level_value(level_combo.currentText()) > 0 if level_combo is not None else True
    method = combo_actual_text(getattr(window, "pack_method", None))
    lzma_detail_enabled = level_enabled and method in {"LZMA", "LZMA2"}
    for name in ("pack_dict_size", "pack_word_size"):
        set_combo_disabled_display(getattr(window, name, None), not lzma_detail_enabled)
    set_combo_disabled_display(getattr(window, "pack_solid_block", None), not level_enabled)


def sync_pack_compression_detail_options(window, level_text):
    enabled = pack_compression_level_value(level_text) > 0
    set_combo_disabled_display(getattr(window, "pack_method", None), not enabled)
    _sync_pack_method_detail_options(window)


def _sync_pack_thread_options(window):
    combo = getattr(window, "pack_thread_count", None)
    method_combo = getattr(window, "pack_method", None)
    if combo is None:
        return
    method = combo_actual_text(method_combo) if method_combo is not None else DEFAULT_PACK_METHOD
    current = combo.currentText()
    normalized = normalize_pack_thread_count(current, method)
    combo.blockSignals(True)
    combo.clear()
    combo.addItems(list(pack_thread_options(method)))
    combo.setCurrentText(normalized)
    combo.blockSignals(False)


def _sync_pack_onion_options(window):
    onion_enabled = bool(getattr(window, "cb_onion_encrypt", None) and window.cb_onion_encrypt.isChecked())
    key_mode = getattr(window, "pack_key_mode", None)
    mode_text = combo_actual_text(key_mode) if key_mode is not None else "密码"
    layers = getattr(window, "pack_layers", None)
    set_combo_disabled_display(layers, onion_enabled)
    set_combo_disabled_display(key_mode, not onion_enabled)
    password = getattr(window, "pack_pwd", None)
    if password is not None:
        password_needed = (not onion_enabled) or mode_text in {"密码", "图片 + 密码"}
        password.setEnabled(password_needed)
        if onion_enabled:
            if mode_text == "图片":
                password.setPlaceholderText("图片密钥模式不使用文字密码")
            elif mode_text == "图片 + 密码":
                password.setPlaceholderText("图片密钥之外的附加 Onion 密码")
            elif mode_text == "无密码":
                password.setPlaceholderText("无用户密码，仅隐藏格式")
            else:
                password.setPlaceholderText("Onion 密码")
        else:
            password.setPlaceholderText("普通模式为压缩密码；专属加密模式为 Onion 密码")
    image_row = getattr(window, "pack_image_key_row", None)
    image_needed = onion_enabled and mode_text in {"图片", "图片 + 密码"}
    if image_row is not None:
        image_row.setVisible(image_needed)
    plain_copy = getattr(window, "cb_pack_export_plain_copy", None)
    if plain_copy is not None:
        plain_copy.setEnabled(True)
