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
from app.i18n import tr
from core.pack_options import normalize_pack_thread_count, pack_compression_level_value, pack_level_preset, pack_thread_options
from ui.elided_label import ElidedLabel
from ui.long_press_button import LongPressActionButton
from ui.queue_widgets import DropListWidget
from ui.pages.unpack_pack_help import create_unpack_pack_help_button

DISABLED_COMBO_DISPLAY_TEXT = "-"


def setup_pack_page(window):
    self = window
    layout = QVBoxLayout(self.tab_pack)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_params, lp = self.create_card(tr("pack.card.rules"), "KoiSharePanel")
    _apply_pack_card_layout(lp)

    h_row1 = QHBoxLayout()
    h_row1.setContentsMargins(0, 0, 0, 0)
    h_row1.setSpacing(10)
    self.cb_onion_encrypt = QCheckBox(tr("pack.onion.enable"), group_params)
    self.cb_onion_encrypt.setToolTip(tr("pack.onion.enable_tooltip"))
    h_row1.addWidget(self.cb_onion_encrypt)
    h_row1.addSpacing(20)
    self.cb_pack_export_plain_copy = QCheckBox(tr("pack.plain_copy"), group_params)
    self.cb_pack_export_plain_copy.setToolTip(tr("pack.plain_copy_tooltip"))
    self.add_form_label(h_row1, tr("pack.key_mode.label"))
    self.pack_key_mode = QComboBox(group_params)
    self.pack_key_mode.setObjectName("ValueComboBox")
    _add_combo_options(self.pack_key_mode, (
        ("password", tr("pack.key_mode.password")),
        ("image", tr("pack.key_mode.image")),
        ("image+password", tr("pack.key_mode.image_password")),
        ("builtin", tr("pack.key_mode.builtin")),
    ))
    _set_combo_text(self.pack_key_mode, "password")
    self.pack_key_mode.setMinimumWidth(110)
    self.pack_key_mode.setMaximumWidth(180)
    self.pack_key_mode.setToolTip(tr("pack.key_mode.tooltip"))
    h_row1.addWidget(self.pack_key_mode)
    self.add_form_label(h_row1, tr("pack.password.label"))
    self.pack_pwd = QLineEdit(self.tab_pack)
    self.pack_pwd.setObjectName("ValueLineEdit")
    self.pack_pwd.setPlaceholderText(tr("pack.password.placeholder"))
    # This row also contains the Onion toggle and key-mode selector.  A
    # 160px minimum forces the password field past the right card edge at the
    # designed 1340x840 window size; let it shrink and keep the full guidance
    # available through the tooltip instead.
    self.pack_pwd.setMinimumWidth(80)
    self.pack_pwd.setToolTip(tr("pack.password.placeholder"))
    h_row1.addWidget(self.pack_pwd, 1)
    lp.addLayout(h_row1)

    self.pack_image_key_row = QWidget(self.tab_pack)
    pack_image_key_layout = QHBoxLayout(self.pack_image_key_row)
    pack_image_key_layout.setContentsMargins(0, 0, 0, 0)
    pack_image_key_layout.setSpacing(8)
    pack_image_key_label = QLabel(tr("pack.image_key.label"), self.pack_image_key_row)
    pack_image_key_label.setObjectName("FormLabel")
    pack_image_key_label.setMinimumWidth(64)
    self.pack_image_key_preview = QLabel(self.pack_image_key_row)
    self.pack_image_key_preview.setObjectName("ImageKeyPreview")
    self.pack_image_key_preview.setFixedSize(34, 34)
    self.pack_image_key_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.pack_image_key_preview.setPixmap(QPixmap())
    self.pack_image_key_line = QLineEdit(self.pack_image_key_row)
    self.pack_image_key_line.setObjectName("PathLineEdit")
    self.pack_image_key_line.setReadOnly(True)
    self.pack_image_key_line.setPlaceholderText(tr("pack.image_key.placeholder"))
    self.pack_image_key_line.setToolTip(tr("pack.image_key.tooltip"))
    self.pack_image_key_fingerprint = QLabel("SHA256: -", self.pack_image_key_row)
    self.pack_image_key_fingerprint.setObjectName("ToolDetailLabel")
    self.pack_image_key_fingerprint.setMinimumWidth(96)
    self.btn_pack_choose_image_key = QPushButton(tr("common.select"), self.pack_image_key_row)
    self.btn_pack_choose_image_key.setObjectName("SettingsPathButton")
    self.btn_pack_clear_image_key = QPushButton(tr("common.clear"), self.pack_image_key_row)
    self.btn_pack_clear_image_key.setObjectName("SettingsPathButton")
    for button in (self.btn_pack_choose_image_key, self.btn_pack_clear_image_key):
        button.setFixedHeight(28)
    self.btn_pack_choose_image_key.clicked.connect(lambda: self.choose_image_key_file(self.pack_image_key_line, self.pack_image_key_preview, self.pack_image_key_fingerprint, tr("pack.image_key.context")))
    self.btn_pack_clear_image_key.clicked.connect(lambda: self.clear_image_key_file(self.pack_image_key_line, self.pack_image_key_preview, self.pack_image_key_fingerprint, tr("pack.image_key.context")))
    pack_image_key_layout.addWidget(pack_image_key_label)
    pack_image_key_layout.addWidget(self.pack_image_key_preview)
    pack_image_key_layout.addWidget(self.pack_image_key_line, 1)
    pack_image_key_layout.addWidget(self.pack_image_key_fingerprint)
    pack_image_key_layout.addWidget(self.btn_pack_choose_image_key)
    pack_image_key_layout.addWidget(self.btn_pack_clear_image_key)
    lp.addWidget(self.pack_image_key_row)

    options_grid = QGridLayout()
    options_grid.setContentsMargins(0, 0, 0, 0)
    # Four fixed-width option columns must fit inside the right-hand pane at
    # the designed 1340x840 window size.  A 24px gap made the final combo's
    # drop-down subcontrol extend past the card edge and appear clipped.
    options_grid.setHorizontalSpacing(12)
    options_grid.setVerticalSpacing(8)
    self.pack_layers = QComboBox(group_params)
    self.pack_layers.setObjectName("ValueComboBox")
    _add_combo_options(self.pack_layers, (
        ("1", tr("pack.layers.standard")),
        ("2", tr("pack.layers.count", count=2)),
        ("3", tr("pack.layers.count", count=3)),
        ("4", tr("pack.layers.count", count=4)),
    ))
    _set_combo_text(self.pack_layers, "1")
    _add_pack_combo_field(options_grid, tr("pack.layers.label"), self.pack_layers, 138, 0, 0)

    self.pack_format = QComboBox(group_params)
    self.pack_format.setObjectName("ValueComboBox")
    self.pack_format.addItems(["7z"])
    self.pack_format.setCurrentText("7z")
    _add_pack_combo_field(options_grid, tr("pack.format.label"), self.pack_format, 100, 0, 1)

    self.pack_vol = QComboBox(group_params)
    self.pack_vol.setObjectName("ValueComboBox")
    self.pack_vol.addItems(["100M", "500M", "1G", "2G", "4G"])
    self.pack_vol.setCurrentText("4G") 
    _add_pack_combo_field(options_grid, tr("pack.volume.label"), self.pack_vol, 110, 0, 2)

    self.pack_dict_size = QComboBox(group_params)
    self.pack_dict_size.setObjectName("ValueComboBox")
    self.pack_dict_size.addItems(list(PACK_DICTIONARY_OPTIONS))
    self.pack_dict_size.setCurrentText(DEFAULT_PACK_DICTIONARY_SIZE)
    _add_pack_combo_field(options_grid, tr("pack.dictionary.label"), self.pack_dict_size, 112, 0, 3)

    self.pack_method = QComboBox(group_params)
    self.pack_method.setObjectName("ValueComboBox")
    self.pack_method.addItems(list(PACK_METHOD_OPTIONS))
    self.pack_method.setCurrentText(DEFAULT_PACK_METHOD)
    _add_pack_combo_field(options_grid, tr("pack.method.label"), self.pack_method, 112, 1, 0)

    self.pack_word_size = QComboBox(group_params)
    self.pack_word_size.setObjectName("ValueComboBox")
    self.pack_word_size.addItems(list(PACK_WORD_SIZE_OPTIONS))
    self.pack_word_size.setCurrentText(DEFAULT_PACK_WORD_SIZE)
    _add_pack_combo_field(options_grid, tr("pack.word_size.label"), self.pack_word_size, 100, 1, 1)

    self.pack_solid_block = QComboBox(group_params)
    self.pack_solid_block.setObjectName("ValueComboBox")
    for option in PACK_SOLID_BLOCK_OPTIONS:
        if option == "non_solid":
            self.pack_solid_block.addItem(tr("pack.solid.non_solid"), "non_solid")
        elif option == "solid":
            self.pack_solid_block.addItem(tr("pack.solid.solid"), "solid")
        else:
            self.pack_solid_block.addItem(option, option)
    _set_combo_text(self.pack_solid_block, DEFAULT_PACK_SOLID_BLOCK_SIZE)
    _add_pack_combo_field(options_grid, tr("pack.solid.label"), self.pack_solid_block, 112, 1, 2)

    self.pack_thread_count = QComboBox(group_params)
    self.pack_thread_count.setObjectName("ValueComboBox")
    self.pack_thread_count.addItems(list(pack_thread_options(DEFAULT_PACK_METHOD)))
    self.pack_thread_count.setCurrentText(DEFAULT_PACK_THREAD_COUNT)
    _add_pack_combo_field(options_grid, tr("pack.threads.label"), self.pack_thread_count, 100, 1, 3)

    self.pack_level = QComboBox(group_params)
    self.pack_level.setObjectName("ValueComboBox")
    level_keys = {0: "store", 1: "fastest", 3: "fast", 5: "normal", 7: "maximum", 9: "ultra"}
    for level in range(10):
        key = level_keys.get(level)
        label = tr(f"pack.level.{key}") if key else str(level)
        self.pack_level.addItem(label, str(level))
    _set_combo_text(self.pack_level, str(pack_compression_level_value(DEFAULT_PACK_COMPRESSION_LEVEL)))
    # 138px is enough for the longest level label while keeping the adjacent
    # checkbox column from overlapping this combo in the compact right pane.
    _add_pack_combo_field(options_grid, tr("pack.level.label"), self.pack_level, 138, 2, 0)

    self.cb_pack_use_media_name = QCheckBox(tr("pack.use_media_name"), group_params)
    self.cb_pack_use_media_name.setToolTip(tr("pack.use_media_name_tooltip"))
    _add_pack_check_field(options_grid, self.cb_pack_use_media_name, 2, 1)
    _add_pack_check_field(options_grid, self.cb_pack_export_plain_copy, 2, 2)
    self.cb_pack_remove_used_media = QCheckBox(tr("pack.remove_media"), group_params)
    self.cb_pack_remove_used_media.setToolTip(tr("pack.remove_media_tooltip"))
    _add_pack_check_field(options_grid, self.cb_pack_remove_used_media, 2, 3)
    lp.addLayout(options_grid)
    self.cb_onion_encrypt.toggled.connect(lambda _checked: _sync_pack_onion_options(self))
    self.pack_key_mode.currentIndexChanged.connect(lambda _index: _sync_pack_onion_options(self))
    _sync_pack_onion_options(self)
    self.pack_method.currentTextChanged.connect(lambda _text: _sync_pack_thread_options(self))
    self.pack_method.currentTextChanged.connect(lambda _text: _sync_pack_method_detail_options(self))
    self.pack_level.currentIndexChanged.connect(lambda _index: _apply_pack_level_preset(self, combo_actual_text(self.pack_level)))
    self.pack_level.activated.connect(lambda _index: _apply_pack_level_preset(self, combo_actual_text(self.pack_level)))
    _apply_pack_level_preset(self, combo_actual_text(self.pack_level))
    layout.addWidget(group_params)

    group_queue, lq = self.create_card("", "KoiShareQueuePanel")
    _apply_pack_card_layout(lq)
    group_queue.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    group_queue.setMinimumHeight(150)
    queue_header = QHBoxLayout()
    queue_header.setContentsMargins(0, 0, 0, 0)
    queue_header.setSpacing(8)
    queue_title = QLabel(tr("pack.queue.title"))
    queue_title.setObjectName("CardTitle")
    self.btn_pack_help = create_unpack_pack_help_button(group_queue, "pack")
    self.btn_open_pack_output_dir = QPushButton(tr("pack.output.open"), group_queue)
    self.btn_open_pack_output_dir.setObjectName("SettingsPathButton")
    self.btn_open_pack_output_dir.setFixedHeight(28)
    self.btn_open_pack_output_dir.clicked.connect(lambda: self.open_dir_from_line(self.out_pack_line, tr("pack.output.context")))
    queue_header.addWidget(queue_title)
    queue_header.addStretch(1)
    queue_header.addWidget(self.btn_pack_help)
    queue_header.addWidget(self.btn_open_pack_output_dir)
    lq.addLayout(queue_header)

    self.list_widget_pack = DropListWidget(is_dir_only=True, placeholder_text="")
    self.list_widget_pack.setObjectName("TaskQueue")
    self.list_widget_pack.set_remove_icon_path(icon_file_path("cancel.svg", self.icons_dir))
    self.list_widget_pack.set_compact_queue_items()
    self.list_widget_pack.setMinimumHeight(78)
    self.list_widget_pack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    lq.addWidget(self.list_widget_pack)
    self.btn_clear_pack_queue = QPushButton(tr("pack.queue.clear"), group_queue)
    self.btn_clear_pack_queue.setFixedHeight(30)
    self.btn_clear_pack_queue.clicked.connect(self.clear_pack_queue)
    lq.addWidget(self.btn_clear_pack_queue)
    layout.addWidget(group_queue, 1)

    self.pack_progress_label = ElidedLabel(tr("pack.progress.waiting"))
    self.pack_progress_label.setObjectName("TaskProgressLabel")
    self.pack_progress_bar = QProgressBar()
    self.pack_progress_bar.setObjectName("TaskProgressBar")
    self.pack_progress_bar.setRange(0, 100)
    self.pack_progress_bar.setValue(0)
    self.pack_progress_bar.setFormat("%p%")
    layout.addWidget(self.pack_progress_label)
    layout.addWidget(self.pack_progress_bar)

    self.btn_start_pack = LongPressActionButton(tr("pack.start"), self.tab_pack)
    self.btn_start_pack.setObjectName("PrimaryActionButton")
    self.btn_start_pack.setHintText(tr("pack.start_hint"))
    icon_pack_path = icon_file_path("package-closed.svg", self.icons_dir)
    self.pack_start_icon = QIcon(icon_pack_path)
    self.btn_start_pack.setIcon(self.pack_start_icon)
    self.btn_start_pack.setIconSize(QSize(20, 20))
    self.btn_start_pack.setFixedHeight(48) 
    self.btn_start_pack.longPressed.connect(self.start_packing)
    layout.addWidget(self.btn_start_pack)


def _add_pack_combo_field(grid_layout, label_text, combo, combo_width=96, row=0, column=0):
    field = QWidget(grid_layout.parentWidget())
    field_layout = QVBoxLayout(field)
    field_layout.setContentsMargins(0, 0, 0, 0)
    field_layout.setSpacing(3)
    label = QLabel(label_text, field)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(combo_width)
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    field_layout.addWidget(label)
    combo.setProperty("compactPackCombo", True)
    combo.setParent(field)
    combo.setMinimumWidth(combo_width)
    combo.setMaximumWidth(combo_width)
    combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    field_layout.addWidget(combo)
    field.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    grid_layout.addWidget(field, row, column)


def _add_pack_check_field(grid_layout, check, row=0, column=0):
    field = QWidget(grid_layout.parentWidget())
    field_layout = QVBoxLayout(field)
    field_layout.setContentsMargins(0, 0, 0, 0)
    field_layout.setSpacing(3)
    spacer_label = QLabel("", field)
    spacer_label.setObjectName("FormLabel")
    spacer_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    field_layout.addWidget(spacer_label)
    check.setParent(field)
    field_layout.addWidget(check)
    field.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    grid_layout.addWidget(field, row, column)


def _apply_pack_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(8)


def _set_combo_text(combo, value):
    if combo is None or value is None:
        return
    value = str(value)
    index = combo.findData(value)
    if index < 0:
        index = combo.findText(value)
    if index >= 0:
        combo.setCurrentIndex(index)


def set_combo_value(combo, value):
    _set_combo_text(combo, value)


def _add_combo_options(combo, options):
    for value, label in options:
        combo.addItem(str(label), str(value))


def combo_actual_text(combo):
    if combo is None:
        return ""
    current = combo.currentText()
    if current != DISABLED_COMBO_DISPLAY_TEXT:
        data = combo.currentData()
        return str(data) if data is not None else current
    stored = combo.property("disabledDisplayStoredValue")
    return str(stored or "")


def set_combo_disabled_display(combo, disabled, placeholder=DISABLED_COMBO_DISPLAY_TEXT):
    if combo is None:
        return
    placeholder = str(placeholder)
    current = combo.currentText()
    stored = combo.property("disabledDisplayStoredValue")
    actual = str(stored or "")
    if current and current != placeholder:
        data = combo.currentData()
        actual = str(data) if data is not None else current

    combo.blockSignals(True)
    try:
        if disabled:
            if actual:
                combo.setProperty("disabledDisplayStoredValue", actual)
            if combo.findText(placeholder) < 0:
                combo.insertItem(0, placeholder)
            combo.setCurrentText(placeholder)
            combo.setEnabled(False)
        else:
            combo.setEnabled(True)
            restore_text = str(combo.property("disabledDisplayStoredValue") or actual or "")
            _set_combo_text(combo, restore_text)
            placeholder_index = combo.findText(placeholder)
            if placeholder_index >= 0:
                combo.removeItem(placeholder_index)
            combo.setProperty("disabledDisplayStoredValue", "")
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
    level_enabled = pack_compression_level_value(combo_actual_text(level_combo)) > 0 if level_combo is not None else True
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
    mode_text = combo_actual_text(key_mode) if key_mode is not None else "password"
    layers = getattr(window, "pack_layers", None)
    set_combo_disabled_display(layers, onion_enabled)
    set_combo_disabled_display(key_mode, not onion_enabled)
    password = getattr(window, "pack_pwd", None)
    if password is not None:
        password_needed = (not onion_enabled) or mode_text in {"password", "image+password"}
        password.setEnabled(password_needed)
        if onion_enabled:
            if mode_text == "image":
                password.setPlaceholderText(tr("pack.password.placeholder_image"))
            elif mode_text == "image+password":
                password.setPlaceholderText(tr("pack.password.placeholder_image_password"))
            elif mode_text == "builtin":
                password.setPlaceholderText(tr("pack.password.placeholder_builtin"))
            else:
                password.setPlaceholderText(tr("pack.password.placeholder_onion"))
        else:
            password.setPlaceholderText(tr("pack.password.placeholder"))
    image_row = getattr(window, "pack_image_key_row", None)
    image_needed = onion_enabled and mode_text in {"image", "image+password"}
    if image_row is not None:
        image_row.setVisible(image_needed)
    plain_copy = getattr(window, "cb_pack_export_plain_copy", None)
    if plain_copy is not None:
        plain_copy.setEnabled(True)
