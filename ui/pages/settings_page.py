from pathlib import Path
import time
import webbrowser

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QScrollArea,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QFileDialog,
    QMessageBox,
    QComboBox,
    QCheckBox,
    QWidget,
)

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_tools import (
    configure_zipmod_cache_dir,
    default_cache_path,
    derive_game_paths,
    detect_game_type,
    path_status,
    validate_game_root_pair,
    validate_mod_repository,
)
from core.koi_loader.cloud_mirror import get_cloud_member_status, normalize_cloud_config
from ui.themes import (
    DEFAULT_THEME_ID,
    LEGACY_DEFAULT_THEME_ID,
    SOLID_DARK_PURPLE_THEME_ID,
    ThemeOption,
    ensure_user_theme_dir,
    list_theme_options,
    load_theme,
)
from ui.resource_browser_v2.settings import (
    RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT,
    resource_browser_scan_worker_options,
    resource_browser_scan_workers,
    set_resource_browser_scan_workers,
)
from ui.mod_repository.settings import (
    MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT,
    MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT,
    calculate_regular_worker_ui_limit,
    calculate_scene_worker_ui_limit,
    detect_logical_cpu_count,
    detect_system_memory,
    mod_check_queue_parse_worker_options,
    mod_check_queue_parse_workers,
    mod_check_queue_scene_parse_worker_options,
    mod_check_queue_scene_parse_workers,
    set_mod_check_queue_parse_workers,
    set_mod_check_queue_scene_parse_workers,
)


DEFAULT_CLOUD_ENDPOINT = "https://mod.hazyshore.com/"
AFDIAN_CLAIM_URL = "https://mod.hazyshore.com/afdian/claim"
KOFI_CLAIM_URL = "https://mod.hazyshore.com/kofi/claim"


class _CloudMemberStatusWorker(QObject):
    finished = Signal(bool, object)

    def __init__(self, config) -> None:
        super().__init__()
        self.config = config

    def run(self) -> None:
        try:
            self.finished.emit(True, get_cloud_member_status(self.config))
        except Exception as exc:
            self.finished.emit(False, str(exc))


class _NoClosedWheelComboBox(QComboBox):
    def wheelEvent(self, event) -> None:
        view = self.view()
        if view is not None and view.isVisible():
            super().wheelEvent(event)
            return
        event.ignore()


def setup_settings_page(window):
    self = window
    self.tab_settings.setObjectName("SettingsPage")
    page_layout = QVBoxLayout(self.tab_settings)
    page_layout.setContentsMargins(0, 0, 0, 0)
    page_layout.setSpacing(0)

    self.settings_scroll_area = QScrollArea()
    self.settings_scroll_area.setObjectName("SettingsScrollArea")
    self.settings_scroll_area.setWidgetResizable(True)
    self.settings_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
    self.settings_scroll_area.setHorizontalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    )
    self.settings_scroll_area.setVerticalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    self.settings_scroll_area.viewport().setObjectName("SettingsScrollViewport")
    self.settings_scroll_area.viewport().setAttribute(
        Qt.WidgetAttribute.WA_StyledBackground, True
    )

    settings_content = QWidget()
    settings_content.setObjectName("SettingsScrollContent")
    settings_content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    layout = QVBoxLayout(settings_content)
    layout.setContentsMargins(0, 0, 14, 0)
    layout.setSpacing(8)
    self.settings_scroll_area.setWidget(settings_content)
    page_layout.addWidget(self.settings_scroll_area)

    group_koi, koi_layout = self.create_card("恋活路径设置", "KoiSharePanel")
    _apply_settings_card_layout(koi_layout)
    koi_hint = QLabel(
        "只需要选择 KK / KKS 游戏根目录，软件会自动推导 Mods、角色卡、坐标卡、场景卡和 BepInEx 目录。特殊目录后续可再做手动覆盖。"
    )
    koi_hint.setObjectName("ToolHintLabel")
    koi_hint.setWordWrap(True)
    koi_layout.addWidget(koi_hint)

    self.koi_kk_root_line = _path_row(
        self,
        koi_layout,
        "KK 游戏根目录",
        lambda: choose_game_root(self, "kk"),
        lambda: open_koi_path(self, "kk_root", "KK 游戏根目录"),
    )
    self.koi_kks_root_line = _path_row(
        self,
        koi_layout,
        "KKS 游戏根目录",
        lambda: choose_game_root(self, "kks"),
        lambda: open_koi_path(self, "kks_root", "KKS 游戏根目录"),
    )
    self.koi_repo_line = _path_row(
        self,
        koi_layout,
        "Mod 仓库目录",
        lambda: choose_mod_repository(self),
        lambda: open_koi_path(self, "mod_repository", "Mod 仓库目录"),
    )
    self.koi_repo_2_line = _path_row(
        self,
        koi_layout,
        "Mod 仓库目录 2",
        lambda: choose_mod_repository(self, "mod_repository_2", "Mod 仓库目录 2"),
        lambda: open_koi_path(self, "mod_repository_2", "Mod 仓库目录 2"),
    )

    self.koi_paths_status_label = QLabel("未加载路径设置。")
    self.koi_paths_status_label.setObjectName("ToolDetailLabel")
    self.koi_paths_status_label.setProperty("_theme_no_text_glow", True)
    self.koi_paths_status_label.setWordWrap(True)
    koi_layout.addWidget(self.koi_paths_status_label)
    layout.addWidget(group_koi)

    group_tools, tool_layout = self.create_card("压缩工具路径", "KoiSharePanel")
    _apply_settings_card_layout(tool_layout)
    tool_hint = QLabel(
        "可手动指定 WinRAR.exe 与 7z.exe。留空时会继续使用 PATH、应用目录旁便携工具和常见安装目录自动检测。"
    )
    tool_hint.setObjectName("ToolHintLabel")
    tool_hint.setWordWrap(True)
    tool_layout.addWidget(tool_hint)
    self.winrar_tool_line = _tool_path_row(
        self,
        tool_layout,
        "WinRAR",
        lambda: choose_tool_exe(self, "winrar", "WinRAR", "WinRAR.exe"),
        lambda: clear_tool_path(self, "winrar", "WinRAR"),
        lambda: open_tool_path(self, "winrar", "WinRAR"),
    )
    self.sevenzip_tool_line = _tool_path_row(
        self,
        tool_layout,
        "7-Zip",
        lambda: choose_tool_exe(self, "sevenzip", "7-Zip", "7z.exe"),
        lambda: clear_tool_path(self, "sevenzip", "7-Zip"),
        lambda: open_tool_path(self, "sevenzip", "7-Zip"),
    )
    self.tool_paths_status_label = QLabel("未加载压缩工具路径。")
    self.tool_paths_status_label.setObjectName("ToolDetailLabel")
    self.tool_paths_status_label.setProperty("_theme_no_text_glow", True)
    self.tool_paths_status_label.setWordWrap(True)
    tool_layout.addWidget(self.tool_paths_status_label)
    layout.addWidget(group_tools)

    group_mod_studio, mod_studio_layout = self.create_card(
        "Mod 制作环境", "KoiSharePanel"
    )
    _apply_settings_card_layout(mod_studio_layout)
    mod_studio_hint = QLabel(
        "新建 KK Mod 会自动复制并打开内置 Bundle 模板；FBX、GLB、glTF 均由 Onion 内置引擎直接处理，不需要 Unity 或 Blender。"
    )
    mod_studio_hint.setObjectName("ToolHintLabel")
    mod_studio_hint.setWordWrap(True)
    mod_studio_layout.addWidget(mod_studio_hint)
    self.unity_kk_tool_line = None
    self.unity_kks_tool_line = None
    self.blender_tool_line = None
    self.kk_mod_template_line = None
    self.kks_mod_template_line = None
    self.mod_projects_root_line = _path_row(
        self,
        mod_studio_layout,
        "Mod 项目目录",
        lambda: choose_mod_studio_directory(
            self, "mod_projects_root", "Onion Mod 项目根目录", create=True
        ),
        lambda: open_mod_studio_path(self, "mod_projects_root"),
    )
    self.mod_studio_environment_label = QLabel("未检查 Mod 制作环境。")
    self.mod_studio_environment_label.setObjectName("ToolDetailLabel")
    self.mod_studio_environment_label.setProperty("_theme_no_text_glow", True)
    self.mod_studio_environment_label.setWordWrap(True)
    mod_studio_layout.addWidget(self.mod_studio_environment_label)
    # Developer mode only controls the Mod Maker navigation entry.  This card
    # is an ordinary settings-page child and must be parented by the layout
    # before it can ever be shown; showing a parentless card creates a stray
    # top-level window that can intercept input on Windows.
    self.mod_studio_settings_group = group_mod_studio
    layout.addWidget(group_mod_studio)

    group_output, output_layout = self.create_card("任务目录设置", "KoiSharePanel")
    _apply_settings_card_layout(output_layout)
    output_hint = QLabel(
        "统一设置自动解包、伪装打包的输出位置，以及伪装任务使用的素材池。任务页会直接使用这里的目录。"
    )
    output_hint.setObjectName("ToolHintLabel")
    output_hint.setWordWrap(True)
    output_layout.addWidget(output_hint)
    self.out_line = _path_row(
        self,
        output_layout,
        "解包输出目录",
        lambda: self.choose_dir(self.out_line, "解包输出目录"),
        lambda: self.open_dir_from_line(self.out_line, "解包输出目录"),
    )
    self.out_line.setText(str(self.default_unpack_dir))
    self.cb_unpack_output_to_source = QCheckBox("解包输出至源文件位置")
    self.cb_unpack_output_to_source.setToolTip(
        "开启后，每个解包任务会输出到源文件所在文件夹；来自不同文件夹的队列会分别输出。"
    )
    output_layout.addWidget(self.cb_unpack_output_to_source)
    self.out_pack_line = _path_row(
        self,
        output_layout,
        "伪装输出目录",
        lambda: self.choose_dir(self.out_pack_line, "伪装输出目录"),
        lambda: self.open_dir_from_line(self.out_pack_line, "伪装输出目录"),
    )
    self.out_pack_line.setText(str(self.default_pack_dir))
    self.media_line = _path_row(
        self,
        output_layout,
        "伪装素材池目录",
        lambda: self.choose_dir(self.media_line, "伪装素材池目录"),
        lambda: self.open_dir_from_line(self.media_line, "伪装素材池目录"),
    )
    self.media_line.setPlaceholderText("请选择包含素材的文件夹...")
    layout.addWidget(group_output)

    group_index, index_layout = self.create_card("Mod 索引缓存", "KoiSharePanel")
    _apply_settings_card_layout(index_layout)
    index_hint = QLabel(
        "Mod 仓库、卡片浏览器、分享包和场景卡工具会共用这里的全局 GUID 索引缓存。更换目录后，需要在 Mod 仓库菜单重新建立一次全局索引。"
    )
    index_hint.setObjectName("ToolHintLabel")
    index_hint.setWordWrap(True)
    index_layout.addWidget(index_hint)
    self.koi_zipmod_index_line = _path_row(
        self,
        index_layout,
        "Mod 索引目录",
        lambda: choose_zipmod_index_dir(self),
        lambda: open_zipmod_index_dir(self),
    )
    layout.addWidget(group_index)

    group_cloud, cloud_layout = self.create_card("云端补全服务", "KoiSharePanel")
    _apply_settings_card_layout(cloud_layout)
    cloud_hint = QLabel(
        "用于补全 KK/KKS 角色卡缺失的 Mod。通过爱发电（国内）或 Ko-fi（海外）订阅后，"
        "请从对应平台的领取页获取会员 Key。填写并启用后，即可按会员额度下载可补资源。"
    )
    cloud_hint.setObjectName("ToolHintLabel")
    cloud_hint.setWordWrap(True)
    cloud_layout.addWidget(cloud_hint)
    self.cloud_mirror_enabled_check = QCheckBox("启用云端补全")
    self.cloud_mirror_enabled_check.stateChanged.connect(
        lambda _state: save_cloud_mirror_settings(self)
    )
    cloud_layout.addWidget(self.cloud_mirror_enabled_check)

    key_row = QHBoxLayout()
    key_row.setContentsMargins(0, 0, 0, 0)
    key_row.setSpacing(8)
    key_label = QLabel("会员 Key")
    key_label.setObjectName("FormLabel")
    key_label.setMinimumWidth(96)
    self.cloud_mirror_token_line = QLineEdit()
    self.cloud_mirror_token_line.setObjectName("PathLineEdit")
    self.cloud_mirror_token_line.setPlaceholderText("opz_paid_xxx")
    self.cloud_mirror_token_line.editingFinished.connect(
        lambda: save_cloud_mirror_settings(self)
    )
    self.cloud_mirror_token_line.setEchoMode(QLineEdit.EchoMode.Password)
    self.btn_cloud_key_paste = QPushButton("粘贴")
    self.btn_cloud_key_paste.setObjectName("SettingsPathButton")
    self.btn_cloud_key_paste.clicked.connect(lambda: paste_cloud_mirror_key(self))
    self.btn_cloud_key_clear = QPushButton("清除")
    self.btn_cloud_key_clear.setObjectName("SettingsPathButton")
    self.btn_cloud_key_clear.clicked.connect(lambda: clear_cloud_mirror_key(self))
    self.btn_cloud_afdian_claim_page = QPushButton("爱发电领取")
    self.btn_cloud_afdian_claim_page.setObjectName("SettingsPathButton")
    self.btn_cloud_afdian_claim_page.clicked.connect(lambda: open_afdian_claim_page(self))
    self.btn_cloud_kofi_claim_page = QPushButton("Ko-fi Claim")
    self.btn_cloud_kofi_claim_page.setObjectName("SettingsPathButton")
    self.btn_cloud_kofi_claim_page.clicked.connect(lambda: open_kofi_claim_page(self))
    self.btn_cloud_member_status = QPushButton("检查会员状态")
    self.btn_cloud_member_status.setObjectName("PrimaryActionButton")
    self.btn_cloud_member_status.clicked.connect(
        lambda: check_cloud_member_status(self)
    )
    for button in (
        self.btn_cloud_key_paste,
        self.btn_cloud_key_clear,
        self.btn_cloud_afdian_claim_page,
        self.btn_cloud_kofi_claim_page,
        self.btn_cloud_member_status,
    ):
        button.setFixedHeight(30)
    key_row.addWidget(key_label)
    key_row.addWidget(self.cloud_mirror_token_line, 1)
    key_row.addWidget(self.btn_cloud_key_paste)
    key_row.addWidget(self.btn_cloud_key_clear)
    key_row.addWidget(self.btn_cloud_afdian_claim_page)
    key_row.addWidget(self.btn_cloud_kofi_claim_page)
    key_row.addWidget(self.btn_cloud_member_status)
    cloud_layout.addLayout(key_row)

    self.cloud_member_status_label = QLabel("会员状态：未检查")
    self.cloud_member_status_label.setObjectName("ToolDetailLabel")
    self.cloud_member_status_label.setProperty("_theme_no_text_glow", True)
    self.cloud_member_status_label.setWordWrap(True)
    cloud_layout.addWidget(self.cloud_member_status_label)

    self.cloud_mirror_advanced_check = QCheckBox("高级设置")
    self.cloud_mirror_advanced_check.stateChanged.connect(
        lambda _state: toggle_cloud_advanced_settings(self, save=True)
    )
    cloud_layout.addWidget(self.cloud_mirror_advanced_check)
    self.cloud_mirror_advanced_panel = QWidget()
    advanced_layout = QVBoxLayout(self.cloud_mirror_advanced_panel)
    advanced_layout.setContentsMargins(0, 0, 0, 0)
    advanced_layout.setSpacing(7)
    self.cloud_mirror_endpoint_line = _editable_row(
        self,
        advanced_layout,
        "Endpoint",
        DEFAULT_CLOUD_ENDPOINT,
        lambda: save_cloud_mirror_settings(self),
    )
    cloud_layout.addWidget(self.cloud_mirror_advanced_panel)
    layout.addWidget(group_cloud)

    group_resource_cache, resource_cache_layout = self.create_card(
        "缓存与扫描性能", "KoiSharePanel"
    )
    _apply_settings_card_layout(resource_cache_layout)
    resource_cache_hint = QLabel(
        "可把资源浏览器的索引库和缩略图缓存放到固态盘。留空时继续使用所选文件夹下的 .onion_resource_cache。"
    )
    resource_cache_hint.setObjectName("ToolHintLabel")
    resource_cache_hint.setWordWrap(True)
    resource_cache_layout.addWidget(resource_cache_hint)
    self.resource_browser_cache_line = _path_row(
        self,
        resource_cache_layout,
        "缓存目录",
        lambda: choose_resource_browser_cache_dir(self),
        lambda: open_resource_browser_cache_dir(self),
    )
    (
        self.resource_browser_scan_workers_combo,
        self.mod_check_queue_parse_workers_combo,
        self.mod_check_queue_scene_parse_workers_combo,
    ) = _scan_worker_settings_row(
        self,
        resource_cache_layout,
    )
    layout.addWidget(group_resource_cache)

    group_theme, theme_layout = self.create_card("外观主题", "KoiSharePanel")
    _apply_settings_card_layout(theme_layout)
    theme_hint = QLabel(
        "管理软件外观主题。支持 themes 文件夹内的 JSON、主题文件夹和 .optheme 主题包；主题包可携带壁纸和字体。缺失的颜色会沿用默认外观。"
    )
    theme_hint.setObjectName("ToolHintLabel")
    theme_hint.setWordWrap(True)
    theme_layout.addWidget(theme_hint)

    theme_row = QHBoxLayout()
    theme_row.setContentsMargins(0, 0, 0, 0)
    theme_row.setSpacing(8)
    theme_label = QLabel("外观主题")
    theme_label.setObjectName("FormLabel")
    theme_label.setMinimumWidth(96)
    self.theme_combo = _NoClosedWheelComboBox()
    self.theme_combo.setObjectName("ValueComboBox")
    self.theme_combo.currentIndexChanged.connect(
        lambda _index: apply_selected_theme(self)
    )
    self.btn_refresh_themes = QPushButton("刷新列表")
    self.btn_refresh_themes.setObjectName("SettingsPathButton")
    self.btn_refresh_themes.clicked.connect(lambda: refresh_theme_settings(self))
    self.btn_open_theme_dir = QPushButton("打开目录")
    self.btn_open_theme_dir.setObjectName("SettingsPathButton")
    self.btn_open_theme_dir.clicked.connect(lambda: open_theme_folder(self))
    self.btn_load_theme_file = QPushButton("导入主题")
    self.btn_load_theme_file.setObjectName("SettingsPathButton")
    self.btn_load_theme_file.clicked.connect(lambda: choose_theme_file(self))
    for button in (
        self.btn_refresh_themes,
        self.btn_open_theme_dir,
        self.btn_load_theme_file,
    ):
        button.setFixedHeight(30)
    theme_row.addWidget(theme_label)
    theme_row.addWidget(self.theme_combo, 1)
    theme_row.addWidget(self.btn_refresh_themes)
    theme_row.addWidget(self.btn_open_theme_dir)
    theme_row.addWidget(self.btn_load_theme_file)
    theme_layout.addLayout(theme_row)
    self.theme_status_label = QLabel("")
    self.theme_status_label.setObjectName("ToolDetailLabel")
    self.theme_status_label.setProperty("_theme_no_text_glow", True)
    self.theme_status_label.setWordWrap(True)
    theme_layout.addWidget(self.theme_status_label)
    layout.addWidget(group_theme)

    layout.addStretch(1)
    refresh_theme_settings(self)
    refresh_koi_path_settings(self)
    refresh_tool_path_settings(self)
    refresh_mod_studio_settings(self)
    refresh_cloud_mirror_settings(self)


def _apply_settings_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(7)


def _path_row(self, parent_layout, label_text, choose_callback, open_callback):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(label_text)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(96)
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText("未设置")
    btn_choose = QPushButton("选择")
    btn_choose.setObjectName("SettingsPathButton")
    btn_choose.clicked.connect(choose_callback)
    btn_open = QPushButton("打开")
    btn_open.setObjectName("SettingsPathButton")
    btn_open.clicked.connect(open_callback)
    for button in (btn_choose, btn_open):
        button.setFixedHeight(30)
    row.addWidget(label)
    row.addWidget(line, 1)
    row.addWidget(btn_choose)
    row.addWidget(btn_open)
    parent_layout.addLayout(row)
    return line


def _tool_path_row(
    self, parent_layout, label_text, choose_callback, clear_callback, open_callback
):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(label_text)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(96)
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText("自动检测")
    btn_choose = QPushButton("选择")
    btn_choose.setObjectName("SettingsPathButton")
    btn_choose.clicked.connect(choose_callback)
    btn_clear = QPushButton("自动")
    btn_clear.setObjectName("SettingsPathButton")
    btn_clear.clicked.connect(clear_callback)
    btn_open = QPushButton("打开")
    btn_open.setObjectName("SettingsPathButton")
    btn_open.clicked.connect(open_callback)
    for button in (btn_choose, btn_clear, btn_open):
        button.setFixedHeight(30)
    row.addWidget(label)
    row.addWidget(line, 1)
    row.addWidget(btn_choose)
    row.addWidget(btn_clear)
    row.addWidget(btn_open)
    parent_layout.addLayout(row)
    return line


def _editable_row(self, parent_layout, label_text, placeholder, changed_callback):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(label_text)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(96)
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setPlaceholderText(placeholder)
    line.editingFinished.connect(changed_callback)
    row.addWidget(label)
    row.addWidget(line, 1)
    parent_layout.addLayout(row)
    return line


def _scan_worker_settings_row(self, parent_layout):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    scan_label = QLabel("扫描线程数")
    scan_label.setObjectName("FormLabel")
    scan_label.setMinimumWidth(96)
    scan_combo = _NoClosedWheelComboBox()
    scan_combo.setObjectName("ValueComboBox")
    scan_combo.setEditable(False)
    scan_combo.setToolTip(
        "限制为 1-8；线程数越高不一定越快，慢速硬盘、网络盘或大量场景卡可能更卡。修改后下次扫描生效。"
    )
    for value in resource_browser_scan_worker_options():
        suffix = "（默认）" if value == RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT else ""
        scan_combo.addItem(f"{value}{suffix}", value)
    scan_combo.currentIndexChanged.connect(
        lambda _index: save_resource_browser_scan_worker_settings(self)
    )
    logical_cpu_count = detect_logical_cpu_count()
    regular_ui_limit = calculate_regular_worker_ui_limit(logical_cpu_count)
    mod_check_label = QLabel(f"普通卡检查并发数（系统上限 {regular_ui_limit}）")
    mod_check_label.setObjectName("FormLabel")
    mod_check_label.setMinimumWidth(194)
    mod_check_combo = _NoClosedWheelComboBox()
    mod_check_combo.setObjectName("ValueComboBox")
    mod_check_combo.setEditable(False)
    mod_check_combo.setToolTip(
        f"检测到 {logical_cpu_count} 个逻辑 CPU；当前系统可选上限：{regular_ui_limit}。"
        "运行时还会按普通卡批次数自动降低，临时降低不会改写保存值。"
        "默认 3，修改后下次检查生效。"
    )
    mod_check_combo.setProperty("regularWorkerUiLimit", regular_ui_limit)
    for value in mod_check_queue_parse_worker_options(logical_cpu_count):
        suffix = "（默认）" if value == MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT else ""
        mod_check_combo.addItem(f"{value}{suffix}", value)
    mod_check_combo.currentIndexChanged.connect(
        lambda _index: save_mod_check_queue_parse_worker_settings(self)
    )
    memory_info = detect_system_memory()
    scene_ui_limit = calculate_scene_worker_ui_limit(memory_info)
    scene_label = QLabel(f"场景卡进程上限（系统上限 {scene_ui_limit}）")
    scene_label.setObjectName("FormLabel")
    scene_label.setMinimumWidth(194)
    scene_combo = _NoClosedWheelComboBox()
    scene_combo.setObjectName("ValueComboBox")
    scene_combo.setEditable(False)
    if memory_info.detected:
        memory_text = f"{memory_info.total_bytes / (1024**3):.1f} GiB"
    else:
        memory_text = "未能检测（按保守上限处理）"
    scene_combo.setToolTip(
        f"检测到物理内存：{memory_text}；当前系统可选上限：{scene_ui_limit}。"
        "运行时还会按可用内存、最大场景大小、逻辑 CPU 数和场景数量自动降低，"
        "临时降低不会改写保存值。修改后下次检查生效。"
    )
    scene_combo.setProperty("sceneWorkerUiLimit", scene_ui_limit)
    for value in mod_check_queue_scene_parse_worker_options(memory_info):
        suffix = (
            "（默认）"
            if value == MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT
            else ""
        )
        scene_combo.addItem(f"{value}{suffix}", value)
    scene_combo.currentIndexChanged.connect(
        lambda _index: save_mod_check_queue_scene_parse_worker_settings(self)
    )
    row.addWidget(scan_label)
    row.addWidget(scan_combo, 0)
    row.addSpacing(14)
    row.addWidget(mod_check_label)
    row.addWidget(mod_check_combo, 0)
    row.addSpacing(14)
    row.addWidget(scene_label)
    row.addWidget(scene_combo, 0)
    row.addStretch(1)
    parent_layout.addLayout(row)
    return scan_combo, mod_check_combo, scene_combo


def _format_cloud_bytes(value: object) -> str:
    try:
        size = float(value or 0)
    except Exception:
        size = 0.0
    units = ("B", "KB", "MB", "GB", "TB")
    index = 0
    while size >= 1024 and index < len(units) - 1:
        size /= 1024
        index += 1
    if index == 0:
        return f"{int(size)}{units[index]}"
    return f"{size:.1f}{units[index]}"


def _format_cloud_time(value: object) -> str:
    try:
        ts = int(value or 0)
    except Exception:
        ts = 0
    if ts <= 0:
        return "永久"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def _cloud_tier_label(value: object) -> str:
    tier = str(value or "").strip().lower()
    return {
        "free": "普通用户",
        "paid": "月费会员",
        "lifetime": "永久会员",
        "pioneer": "先锋测试者",
        "admin": "管理员",
    }.get(tier, tier or "未知")


def _cloud_status_text(data: dict) -> str:
    tier = str(data.get("tier") or "")
    effective = str(data.get("effective_tier") or tier)
    status = str(data.get("status") or "")
    quota = int(data.get("quota_bytes_day") or 0)
    used = int(data.get("downloaded_bytes_today") or 0)
    remaining = int(data.get("remaining_bytes_today") or max(0, quota - used))
    max_devices = int(data.get("max_devices") or 0)
    bound_devices = int(data.get("bound_devices") or 0)
    lines = [
        f"当前档位：{_cloud_tier_label(effective)}"
        + (
            f"（原档位：{_cloud_tier_label(tier)}）"
            if tier and effective and tier != effective
            else ""
        ),
        f"今日额度：{_format_cloud_bytes(used)} / {_format_cloud_bytes(quota)}（剩余 {_format_cloud_bytes(remaining)}）",
        f"到期时间：{_format_cloud_time(data.get('expires_at'))}",
        f"绑定设备：{bound_devices} / {max_devices if max_devices > 0 else '不限制'}",
        f"状态：{'正常' if status in ('active', '') else status}",
    ]
    label = str(data.get("label") or "").strip()
    if label:
        lines.append(f"备注：{label}")
    return "\n".join(lines)


def toggle_cloud_advanced_settings(self, save: bool = False):
    visible = bool(
        getattr(self, "cloud_mirror_advanced_check", None)
        and self.cloud_mirror_advanced_check.isChecked()
    )
    panel = getattr(self, "cloud_mirror_advanced_panel", None)
    if panel is not None:
        panel.setVisible(visible)
    if save:
        save_cloud_mirror_settings(self)


def paste_cloud_mirror_key(self):
    line = getattr(self, "cloud_mirror_token_line", None)
    if line is None:
        return
    line.setText(QApplication.clipboard().text().strip())
    save_cloud_mirror_settings(self)


def clear_cloud_mirror_key(self):
    line = getattr(self, "cloud_mirror_token_line", None)
    if line is None:
        return
    line.clear()
    label = getattr(self, "cloud_member_status_label", None)
    if label is not None:
        label.setText("会员状态：未检查")
    save_cloud_mirror_settings(self)


def open_afdian_claim_page(self):
    webbrowser.open(AFDIAN_CLAIM_URL)


def open_kofi_claim_page(self):
    webbrowser.open(KOFI_CLAIM_URL)


def _cloud_config_from_settings(self):
    save_cloud_mirror_settings(self)
    cfg = getattr(self, "koi_paths", {}) or {}
    return normalize_cloud_config(
        cfg.get("cloud_mirror", {})
        if isinstance(cfg.get("cloud_mirror", {}), dict)
        else {}
    )


def check_cloud_member_status(self):
    button = getattr(self, "btn_cloud_member_status", None)
    label = getattr(self, "cloud_member_status_label", None)
    config = _cloud_config_from_settings(self)
    if button is not None:
        button.setEnabled(False)
        button.setText("检查中")
    if label is not None:
        label.setText("会员状态：正在检查...")

    thread = QThread()
    worker = _CloudMemberStatusWorker(config)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    def finish(ok: bool, payload: object) -> None:
        if label is not None:
            if ok and isinstance(payload, dict):
                label.setText(_cloud_status_text(payload))
            else:
                label.setText(f"会员状态：检查失败\n{payload}")
        if button is not None:
            button.setEnabled(True)
            button.setText("检查会员状态")
        thread.quit()

    worker.finished.connect(finish)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.finished.connect(lambda: setattr(self, "_cloud_member_status_thread", None))
    thread.finished.connect(lambda: setattr(self, "_cloud_member_status_worker", None))
    self._cloud_member_status_thread = thread
    self._cloud_member_status_worker = worker
    thread.start()


def refresh_cloud_mirror_settings(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    cloud = (
        cfg.get("cloud_mirror", {})
        if isinstance(cfg.get("cloud_mirror", {}), dict)
        else {}
    )
    if hasattr(self, "cloud_mirror_enabled_check"):
        self.cloud_mirror_enabled_check.blockSignals(True)
        self.cloud_mirror_enabled_check.setChecked(bool(cloud.get("enabled", False)))
        self.cloud_mirror_enabled_check.blockSignals(False)
    if hasattr(self, "cloud_mirror_endpoint_line"):
        self.cloud_mirror_endpoint_line.blockSignals(True)
        self.cloud_mirror_endpoint_line.setText(
            str(cloud.get("endpoint", "") or DEFAULT_CLOUD_ENDPOINT)
        )
        self.cloud_mirror_endpoint_line.blockSignals(False)
    if hasattr(self, "cloud_mirror_token_line"):
        self.cloud_mirror_token_line.blockSignals(True)
        self.cloud_mirror_token_line.setText(str(cloud.get("token", "") or ""))
        self.cloud_mirror_token_line.blockSignals(False)
    if hasattr(self, "cloud_mirror_advanced_check"):
        self.cloud_mirror_advanced_check.blockSignals(True)
        self.cloud_mirror_advanced_check.setChecked(
            bool(cloud.get("advanced_visible", False))
        )
        self.cloud_mirror_advanced_check.blockSignals(False)
        toggle_cloud_advanced_settings(self, save=False)
    if hasattr(self, "cloud_member_status_label"):
        self.cloud_member_status_label.setText("会员状态：未检查")


def save_cloud_mirror_settings(self):
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    cloud = dict(self.koi_paths.get("cloud_mirror", {}) or {})
    if hasattr(self, "cloud_mirror_enabled_check"):
        cloud["enabled"] = bool(self.cloud_mirror_enabled_check.isChecked())
    if hasattr(self, "cloud_mirror_endpoint_line"):
        cloud["endpoint"] = self.cloud_mirror_endpoint_line.text().strip()
    if hasattr(self, "cloud_mirror_token_line"):
        cloud["token"] = self.cloud_mirror_token_line.text().strip()
    if hasattr(self, "cloud_mirror_advanced_check"):
        cloud["advanced_visible"] = bool(self.cloud_mirror_advanced_check.isChecked())
    self.koi_paths["cloud_mirror"] = cloud
    if hasattr(self, "save_config"):
        self.save_config()


def refresh_theme_settings(self):
    combo = getattr(self, "theme_combo", None)
    if combo is None:
        return
    self._theme_settings_refreshing = True
    try:
        current_ref = str(
            getattr(self, "theme_ref", DEFAULT_THEME_ID) or DEFAULT_THEME_ID
        )
        combo.clear()
        options = list_theme_options(getattr(self, "app_dir", Path.cwd()))
        if current_ref != DEFAULT_THEME_ID and not any(
            _same_theme_ref(current_ref, option.ref) for option in options
        ):
            current_theme = load_theme(
                current_ref, getattr(self, "app_dir", Path.cwd())
            )
            label = (
                current_theme.name
                if not current_theme.errors
                else Path(current_ref).stem or "外部外观主题"
            )
            options.append(
                ThemeOption(
                    ref=current_ref,
                    name=f"{label}（外部文件）",
                    description=getattr(current_theme, "description", ""),
                    path=Path(current_ref) if current_ref else None,
                )
            )
        for option in options:
            suffix = "  !" if option.error else ""
            combo.addItem(f"{_theme_option_label(option)}{suffix}", option.ref)
        target_index = 0
        for index in range(combo.count()):
            if _same_theme_ref(current_ref, str(combo.itemData(index) or "")):
                target_index = index
                break
        combo.setCurrentIndex(target_index)
    finally:
        self._theme_settings_refreshing = False
    _refresh_theme_status(self)


def apply_selected_theme(self):
    if getattr(self, "_theme_settings_refreshing", False):
        return
    combo = getattr(self, "theme_combo", None)
    if combo is None:
        return
    ref = combo.currentData()
    if not ref:
        return
    loaded = self.apply_theme_reference(ref)
    self.save_config()
    refresh_theme_settings(self)
    if hasattr(self, "log"):
        self.log(f"[外观主题] 已切换到：{loaded.name}")


def open_theme_folder(self):
    directory = ensure_user_theme_dir()
    if hasattr(self, "open_path_in_explorer"):
        return self.open_path_in_explorer(str(directory), "外观主题目录")


def choose_theme_file(self):
    path, _ = QFileDialog.getOpenFileName(
        self,
        "导入外观主题",
        str(ensure_user_theme_dir()),
        "外观主题 (*.json *.optheme);;主题 JSON (*.json);;主题包 (*.optheme);;所有文件 (*.*)",
    )
    if not path:
        return
    loaded = self.apply_theme_reference(path)
    self.save_config()
    refresh_theme_settings(self)
    if loaded.errors:
        QMessageBox.warning(self, "外观主题导入提示", "\n".join(loaded.errors[:8]))
    elif hasattr(self, "log"):
        self.log(f"[外观主题] 已导入主题文件：{path}")


def _refresh_theme_status(self):
    label = getattr(self, "theme_status_label", None)
    if label is None:
        return
    theme = getattr(self, "current_theme", None)
    if theme is None:
        label.setText("当前外观：Mahiro - 默认主题")
        return
    parts = [f"当前外观：{theme.name}"]
    if getattr(theme, "description", ""):
        parts.append(f"描述：{theme.description}")
    if getattr(theme, "path", None):
        parts.append(f"文件：{theme.path}")
    if getattr(theme, "errors", None):
        parts.append("加载提示：" + "；".join(theme.errors[:4]))
    label.setText("\n".join(parts))


def _theme_option_label(option: ThemeOption) -> str:
    return option.name


def _same_theme_ref(first: str, second: str) -> bool:
    first = str(first or DEFAULT_THEME_ID)
    second = str(second or DEFAULT_THEME_ID)
    first = _canonical_theme_ref(first)
    second = _canonical_theme_ref(second)
    if first == second:
        return True
    try:
        first_path = Path(first)
        second_path = Path(second)
        if first_path.is_absolute() or second_path.is_absolute():
            return first_path.resolve() == second_path.resolve()
    except Exception:
        pass
    return first.lower() == second.lower()


def _canonical_theme_ref(ref: str) -> str:
    text = str(ref or DEFAULT_THEME_ID).strip()
    if text == LEGACY_DEFAULT_THEME_ID:
        return SOLID_DARK_PURPLE_THEME_ID
    try:
        name = Path(text).name
        if name == "mahiro_rust_pastel.json":
            return DEFAULT_THEME_ID
        if name == "default_dark.json":
            return SOLID_DARK_PURPLE_THEME_ID
    except Exception:
        pass
    return text


def choose_game_root(self, game_key: str):
    title = "选择 KK 游戏根目录" if game_key == "kk" else "选择 KKS 游戏根目录"
    path = QFileDialog.getExistingDirectory(self, title, "")
    if not path:
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    ok, message = validate_game_root_pair(path, game_key, cfg)
    if not ok:
        QMessageBox.warning(self, "路径选择错误", message)
        if hasattr(self, "log"):
            self.log(f"[恋活路径] {game_key.upper()} 根目录无效：{message}")
        return
    self.koi_paths = cfg
    self.koi_paths.update(derive_game_paths(path, game_key))
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[恋活路径] 已设置 {game_key.upper()} 根目录：{path}")


def choose_mod_repository(
    self, key: str = "mod_repository", label: str = "Mod 仓库目录"
):
    key = str(key or "mod_repository").strip() or "mod_repository"
    label = str(label or "Mod 仓库目录").strip() or "Mod 仓库目录"
    path = QFileDialog.getExistingDirectory(self, f"选择 {label}", "")
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    ok, message = validate_mod_repository(path, self.koi_paths, repository_key=key)
    if not ok:
        QMessageBox.warning(self, "路径选择错误", message)
        if hasattr(self, "log"):
            self.log(f"[恋活路径] {label}无效：{message}")
        return
    if not _confirm_mod_repository_location(self, path, label):
        return
    self.koi_paths[key] = path
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[恋活路径] 已设置 {label}：{path}")


def _mod_repository_risky_location_reason(path: str | Path) -> str:
    try:
        target = Path(path).expanduser()
    except Exception:
        return ""
    if target.parent == target:
        return "磁盘根目录"
    name = target.name.strip().lower()
    common_dirs = {
        "desktop": "桌面",
        "桌面": "桌面",
        "downloads": "下载目录",
        "download": "下载目录",
        "下载": "下载目录",
        "documents": "文档目录",
        "document": "文档目录",
        "文档": "文档目录",
        "我的文档": "文档目录",
    }
    return common_dirs.get(name, "")


def _confirm_mod_repository_location(self, path: str | Path, label: str) -> bool:
    reason = _mod_repository_risky_location_reason(path)
    if not reason:
        return True
    answer = QMessageBox.question(
        self,
        "确认 Mod 仓库目录",
        (
            f"你选择的 {label} 看起来是{reason}：\n"
            f"{path}\n\n"
            "按作者名整理 Mod 时，会直接在这个目录下创建 ForCharactersLoading 等整理文件夹。\n"
            "建议新建并选择一个专用 Mod 仓库文件夹，例如 D:\\ModRepository 或 桌面\\仓库。\n\n"
            "仍要继续使用这个目录吗？"
        ),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if answer == QMessageBox.StandardButton.Yes:
        return True
    if hasattr(self, "log"):
        self.log(f"[恋活路径] 已取消设置 {label}：疑似{reason} {path}")
    return False


def choose_zipmod_index_dir(self):
    start = str(default_cache_path().parent)
    path = QFileDialog.getExistingDirectory(self, "选择 Mod 索引目录", start)
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    self.koi_paths["zipmod_index_dir"] = path
    configure_zipmod_cache_dir(path)
    self.save_config()
    refresh_koi_path_settings(self)
    try:
        from ui.mod_repository import auto_load_zipmod_index_on_startup

        auto_load_zipmod_index_on_startup(self, force=True)
    except Exception:
        pass
    if hasattr(self, "log"):
        self.log(f"[恋活路径] 已设置 Mod 索引目录：{path}")


def choose_resource_browser_cache_dir(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    current = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    start = current or str(rb_cache.default_cache_root())
    path = QFileDialog.getExistingDirectory(self, "选择资源浏览器缓存目录", start)
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    self.koi_paths["resource_browser_cache_dir"] = path
    rb_cache.configure_resource_browser_cache_dir(path)
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[资源浏览器] 已设置缓存目录：{path}")


def open_koi_path(self, key: str, label: str):
    path = (getattr(self, "koi_paths", {}) or {}).get(key, "")
    if not path:
        return self.open_path_in_explorer("", label)
    return self.open_path_in_explorer(path, label)


def open_zipmod_index_dir(self):
    self.open_path_in_explorer(str(default_cache_path().parent), "Mod 索引目录")


def open_resource_browser_cache_dir(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    path = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    if not path:
        path = str(rb_cache.default_cache_root())
    self.open_path_in_explorer(path, "资源浏览器缓存目录")


def refresh_resource_browser_scan_worker_settings(self):
    combo = getattr(self, "resource_browser_scan_workers_combo", None)
    if combo is None:
        return
    value = resource_browser_scan_workers(self)
    combo.blockSignals(True)
    try:
        index = combo.findData(value)
        combo.setCurrentIndex(
            index
            if index >= 0
            else combo.findData(RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT)
        )
    finally:
        combo.blockSignals(False)


def save_resource_browser_scan_worker_settings(self):
    combo = getattr(self, "resource_browser_scan_workers_combo", None)
    if combo is None:
        return
    value = combo.currentData()
    workers = set_resource_browser_scan_workers(self, value)
    if hasattr(self, "save_config"):
        self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[资源浏览器] 扫描线程数已设置为 {workers}，下次扫描生效。")


def refresh_mod_check_queue_parse_worker_settings(self):
    combo = getattr(self, "mod_check_queue_parse_workers_combo", None)
    if combo is None:
        return
    value = mod_check_queue_parse_workers(self)
    combo.blockSignals(True)
    try:
        index = combo.findData(value)
        if index < 0:
            index = max(0, combo.count() - 1)
        combo.setCurrentIndex(index)
    finally:
        combo.blockSignals(False)


def save_mod_check_queue_parse_worker_settings(self):
    combo = getattr(self, "mod_check_queue_parse_workers_combo", None)
    if combo is None:
        return
    value = combo.currentData()
    workers = set_mod_check_queue_parse_workers(self, value)
    if hasattr(self, "save_config"):
        self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[Mod 仓库] 普通卡检查并发数已设置为 {workers}，下次检查生效。")


def refresh_mod_check_queue_scene_parse_worker_settings(self):
    combo = getattr(self, "mod_check_queue_scene_parse_workers_combo", None)
    if combo is None:
        return
    saved_value = mod_check_queue_scene_parse_workers(self)
    combo.blockSignals(True)
    try:
        index = combo.findData(saved_value)
        if index < 0:
            index = max(0, combo.count() - 1)
        combo.setCurrentIndex(index)
    finally:
        combo.blockSignals(False)


def save_mod_check_queue_scene_parse_worker_settings(self):
    combo = getattr(self, "mod_check_queue_scene_parse_workers_combo", None)
    if combo is None:
        return
    value = combo.currentData()
    workers = set_mod_check_queue_scene_parse_workers(self, value)
    if hasattr(self, "save_config"):
        self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(
            f"[Mod 仓库] 场景卡进程上限已设置为 {workers}，"
            "运行时仍会按内存与场景大小自动调整。"
        )


def _tool_path_config(self) -> dict:
    tool_paths = getattr(self, "tool_paths", None)
    if not isinstance(tool_paths, dict):
        tool_paths = {}
        self.tool_paths = tool_paths
    return tool_paths


def _detected_tool_path(self, key: str) -> str:
    return str(getattr(self, "winrar_path" if key == "winrar" else "sz_path", "") or "")


def _configured_tool_path_is_valid(self, key: str, exe_name: str) -> bool:
    configured = str(_tool_path_config(self).get(key, "") or "").strip()
    if not configured:
        return False
    checker = getattr(self, "_valid_configured_exe", None)
    if callable(checker):
        return bool(checker(configured, [exe_name]))
    path = Path(configured)
    return path.is_file() and path.name.lower() == exe_name.lower()


def _tool_line_text(self, key: str) -> str:
    configured = str(_tool_path_config(self).get(key, "") or "").strip()
    if configured:
        return configured
    return _detected_tool_path(self, key)


def choose_tool_exe(self, key: str, label: str, exe_name: str):
    current = _tool_line_text(self, key)
    start = str(Path(current).parent) if current else ""
    path, _ = QFileDialog.getOpenFileName(
        self, f"选择 {label}", start, f"{exe_name} ({exe_name});;所有文件 (*.*)"
    )
    if not path:
        return
    selected = Path(path)
    if selected.name.lower() != exe_name.lower() or not selected.is_file():
        QMessageBox.warning(self, "工具路径无效", f"请选择有效的 {exe_name} 文件。")
        if hasattr(self, "log"):
            self.log(f"[压缩工具] {label} 路径无效：{path}")
        return
    _tool_path_config(self)[key] = str(selected)
    if hasattr(self, "refresh_compression_tool_paths"):
        self.refresh_compression_tool_paths()
    self.save_config()
    refresh_tool_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[压缩工具] 已设置 {label} 路径：{selected}")


def clear_tool_path(self, key: str, label: str):
    tool_paths = _tool_path_config(self)
    if key in tool_paths:
        tool_paths.pop(key, None)
    if hasattr(self, "refresh_compression_tool_paths"):
        self.refresh_compression_tool_paths()
    self.save_config()
    refresh_tool_path_settings(self)
    if hasattr(self, "log"):
        detected = _detected_tool_path(self, key)
        self.log(
            f"[压缩工具] {label} 已切回自动检测"
            + (f"：{detected}" if detected else "。")
        )


def open_tool_path(self, key: str, label: str):
    path_text = _tool_line_text(self, key)
    if not path_text:
        return self.open_path_in_explorer("", label)
    path = Path(path_text)
    target = path.parent if path.is_file() else path
    return self.open_path_in_explorer(str(target), f"{label} 所在目录")


def refresh_tool_path_settings(self):
    for key, line_name in (
        ("winrar", "winrar_tool_line"),
        ("sevenzip", "sevenzip_tool_line"),
    ):
        line = getattr(self, line_name, None)
        if line is not None:
            line.setText(_tool_line_text(self, key))

    tools = (
        ("winrar", "WinRAR", "WinRAR.exe"),
        ("sevenzip", "7-Zip", "7z.exe"),
    )
    lines = []
    for key, label, exe_name in tools:
        configured = str(_tool_path_config(self).get(key, "") or "").strip()
        detected = _detected_tool_path(self, key)
        if configured:
            if _configured_tool_path_is_valid(self, key, exe_name):
                mode = "手动"
                status = "可用" if Path(detected).is_file() else "未检测到"
                path_text = configured
            else:
                mode = "手动"
                status = "路径失效，已尝试自动检测" if detected else "路径失效"
                path_text = f"{configured}" + (f" -> {detected}" if detected else "")
        else:
            mode = "自动"
            status = "已检测到" if detected else "未检测到"
            path_text = detected or "未设置"
        lines.append(f"{label}：{status}（{mode}） | {path_text}")

    label = getattr(self, "tool_paths_status_label", None)
    if label is not None:
        label.setText("\n".join(lines))


def choose_unity_editor(self, game: str):
    key = f"unity_{game}"
    current = str(_tool_path_config(self).get(key, "") or "")
    start = str(Path(current).parent) if current else ""
    path, _ = QFileDialog.getOpenFileName(
        self, f"选择 {game.upper()} Unity Editor", start, "Unity Editor (Unity.exe)"
    )
    if not path:
        return
    selected = Path(path)
    if selected.name.lower() != "unity.exe" or not selected.is_file():
        QMessageBox.warning(self, "Unity 路径无效", "请选择有效的 Unity.exe。")
        return
    _tool_path_config(self)[key] = str(selected)
    self.save_config()
    refresh_mod_studio_settings(self)


def choose_mod_studio_directory(self, key: str, label: str, *, create: bool = False):
    cfg = getattr(self, "koi_paths", {}) or {}
    current = str(cfg.get(key, "") or "")
    path = QFileDialog.getExistingDirectory(self, f"选择{label}", current)
    if not path:
        return
    selected = Path(path)
    if create:
        selected.mkdir(parents=True, exist_ok=True)
    cfg[key] = str(selected)
    self.koi_paths = cfg
    self.save_config()
    refresh_mod_studio_settings(self)


def clear_mod_studio_path(self, key: str, *, tool_path: bool = False):
    container = (
        _tool_path_config(self) if tool_path else (getattr(self, "koi_paths", {}) or {})
    )
    container.pop(key, None)
    if not tool_path:
        self.koi_paths = container
    self.save_config()
    refresh_mod_studio_settings(self)


def open_mod_studio_path(self, key: str, *, tool_path: bool = False):
    container = (
        _tool_path_config(self) if tool_path else (getattr(self, "koi_paths", {}) or {})
    )
    path = Path(str(container.get(key, "") or ""))
    if path.is_file():
        path = path.parent
    return self.open_path_in_explorer(str(path) if path.exists() else "", key)


def _template_version(path: str) -> str:
    version_file = Path(path) / "ProjectSettings" / "ProjectVersion.txt"
    if not version_file.is_file():
        return ""
    text = version_file.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        if line.strip().startswith("m_EditorVersion:"):
            return line.split(":", 1)[1].strip()
    return ""


def refresh_mod_studio_settings(self):
    tools = _tool_path_config(self)
    cfg = getattr(self, "koi_paths", {}) or {}
    for key, line_name in (
        ("unity_kk", "unity_kk_tool_line"),
        ("unity_kks", "unity_kks_tool_line"),
    ):
        line = getattr(self, line_name, None)
        if line is not None:
            line.setText(str(tools.get(key, "") or ""))
    for key, line_name in (
        ("kk_mod_template", "kk_mod_template_line"),
        ("kks_mod_template", "kks_mod_template_line"),
        ("mod_projects_root", "mod_projects_root_line"),
    ):
        line = getattr(self, line_name, None)
        if line is not None:
            line.setText(str(cfg.get(key, "") or ""))
    lines: list[str] = []
    try:
        from core.koi_mod_studio import builtin_template_status

        template = builtin_template_status()
        lines.append(
            f"内置 KK 模板：{'可用' if template.get('ok') else '损坏或缺失'} | "
            f"{template.get('template_id', '')} v{template.get('version', '')} | "
            f"Unity {template.get('unity_version', '')}"
        )
        if not template.get("ok"):
            lines.append(f"模板错误：{template.get('error', '')}")
    except Exception as exc:
        lines.append(f"内置 KK 模板：检查失败 | {exc}")
    projects_root = str(cfg.get("mod_projects_root", "") or "")
    lines.append(
        f"项目目录：{path_status(projects_root)} | {projects_root or '未设置'}"
    )
    try:
        from core.koi_mod_studio import native_fbx_status

        fbx = native_fbx_status()
        lines.append(
            f"内置 FBX 引擎：{'可用' if fbx.ok else '不可用'} | "
            f"ufbx {fbx.version} | {fbx.native_sha256[:12] or '无哈希'}"
        )
        lines.extend(fbx.messages)
    except Exception as exc:
        lines.append(f"内置 FBX 引擎：检查失败 | {exc}")
    label = getattr(self, "mod_studio_environment_label", None)
    if label is not None:
        label.setText("\n".join(lines))


def refresh_koi_path_settings(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    if hasattr(self, "koi_kk_root_line"):
        self.koi_kk_root_line.setText(cfg.get("kk_root", ""))
    if hasattr(self, "koi_kks_root_line"):
        self.koi_kks_root_line.setText(cfg.get("kks_root", ""))
    if hasattr(self, "koi_repo_line"):
        self.koi_repo_line.setText(cfg.get("mod_repository", ""))
    if hasattr(self, "koi_repo_2_line"):
        self.koi_repo_2_line.setText(cfg.get("mod_repository_2", ""))
    if hasattr(self, "koi_zipmod_index_line"):
        self.koi_zipmod_index_line.setText(str(default_cache_path().parent))
    if hasattr(self, "resource_browser_cache_line"):
        self.resource_browser_cache_line.setText(
            str(cfg.get("resource_browser_cache_dir", "") or "")
        )
    refresh_resource_browser_scan_worker_settings(self)
    refresh_mod_check_queue_parse_worker_settings(self)
    refresh_mod_check_queue_scene_parse_worker_settings(self)

    lines = []
    for game_key, game_label in (("kk", "KK"), ("kks", "KKS")):
        root = cfg.get(f"{game_key}_root", "")
        if root:
            ok, message = validate_game_root_pair(root, game_key, cfg)
            game_status = detect_game_type(root) if ok else message
        else:
            game_status = "未设置"
        lines.append(f"{game_label}：{game_status}")
        for key, label in (
            ("mods", "Mods"),
            ("bepinex", "BepInEx"),
            ("female", "女性角色卡"),
            ("male", "男性角色卡"),
            ("coordinate", "服装卡"),
            ("scene", "场景卡"),
        ):
            full_key = f"{game_key}_{key}"
            path = cfg.get(full_key, "")
            lines.append(f"  - {label}：{path_status(path)} | {path or '未设置'}")
    for repo_key, repo_label in (
        ("mod_repository", "Mod 仓库"),
        ("mod_repository_2", "Mod 仓库 2"),
    ):
        repo = cfg.get(repo_key, "")
        if repo:
            ok, message = validate_mod_repository(repo, cfg, repository_key=repo_key)
            repo_status = path_status(repo) if ok else message
        else:
            repo_status = path_status(repo)
        lines.append(f"{repo_label}：{repo_status} | {repo or '未设置'}")
    index_dir = str(default_cache_path().parent)
    lines.append(f"Mod 索引目录：{path_status(index_dir)} | {index_dir}")
    resource_cache_dir = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    if resource_cache_dir:
        lines.append(
            f"资源浏览器缓存目录：{path_status(resource_cache_dir)} | {resource_cache_dir}"
        )
    else:
        lines.append("资源浏览器缓存目录：默认 | 所选文件夹下 .onion_resource_cache")
    lines.append(
        f"资源浏览器扫描线程数：{resource_browser_scan_workers(self)} | 下次扫描生效"
    )
    lines.append(
        f"普通卡检查并发数：{mod_check_queue_parse_workers(self)} | "
        f"本机系统上限 {calculate_regular_worker_ui_limit(detect_logical_cpu_count())}，"
        "运行时按普通卡批次数复核"
    )
    scene_ui_limit = calculate_scene_worker_ui_limit(detect_system_memory())
    lines.append(
        f"场景卡进程上限：{mod_check_queue_scene_parse_workers(self)} | "
        f"本机系统上限 {scene_ui_limit}，运行时按可用内存复核"
    )
    scene_extract_dir = str(cfg.get("koi_scene_extract_dir", "") or "").strip()
    lines.append(
        f"场景内嵌角色提取目录：{path_status(scene_extract_dir)} | {scene_extract_dir or '未设置'}"
    )
    if hasattr(self, "koi_paths_status_label"):
        self.koi_paths_status_label.setText("\n".join(lines))
    try:
        from ui.pages.koi_card_page import refresh_koi_import_targets

        refresh_koi_import_targets(self)
    except Exception:
        pass
    try:
        from ui.pages.koi_coordinate_page import refresh_coordinate_targets

        refresh_coordinate_targets(self)
    except Exception:
        pass
