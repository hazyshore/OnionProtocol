from html import escape as html_escape
from pathlib import Path
import time
import webbrowser

from PySide6.QtCore import QObject, QSize, Qt, QThread, Signal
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

from app.i18n import (
    available_locales,
    localized_theme_description,
    localized_theme_name,
    normalize_locale,
    tr,
    tr_for_locale,
)
from app.sponsorship import (
    AFDIAN_CLAIM_URL,
    KOFI_CLAIM_URL,
    uses_afdian_sponsor_channel,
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
from core.koi_loader.cloud_mirror import CloudMemberStatusError, get_cloud_member_status, normalize_cloud_config
from ui.dialogs import ThemedMessageBox
from ui.themes import (
    DEFAULT_THEME_ID,
    LEGACY_DEFAULT_THEME_ID,
    SOLID_DARK_PURPLE_THEME_ID,
    ThemeOption,
    ensure_user_theme_dir,
    list_theme_options,
    load_theme,
    theme_color,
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


class _CloudMemberStatusWorker(QObject):
    finished = Signal(bool, object)

    def __init__(self, config) -> None:
        super().__init__()
        self.config = config

    def run(self) -> None:
        try:
            self.finished.emit(True, get_cloud_member_status(self.config))
        except Exception as exc:
            self.finished.emit(False, exc)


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

    self.settings_scroll_area = QScrollArea(self.tab_settings)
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

    settings_content = QWidget(self.settings_scroll_area)
    settings_content.setObjectName("SettingsScrollContent")
    settings_content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    layout = QVBoxLayout(settings_content)
    layout.setContentsMargins(0, 0, 14, 0)
    layout.setSpacing(8)
    self.settings_scroll_area.setWidget(settings_content)
    page_layout.addWidget(self.settings_scroll_area)

    group_language, language_layout = self.create_card(
        tr("settings.language.card_title"), "KoiSharePanel"
    )
    _apply_settings_card_layout(language_layout)
    language_hint = QLabel(tr("settings.language.hint"), group_language)
    language_hint.setObjectName("ToolHintLabel")
    language_hint.setWordWrap(True)
    language_layout.addWidget(language_hint)

    language_row = QHBoxLayout()
    language_row.setContentsMargins(0, 0, 0, 0)
    language_row.setSpacing(8)
    language_label = QLabel(tr("settings.language.label"), group_language)
    language_label.setObjectName("FormLabel")
    language_label.setMinimumWidth(96)
    self.language_combo = _NoClosedWheelComboBox(group_language)
    self.language_combo.setObjectName("ValueComboBox")
    for info in available_locales():
        self.language_combo.addItem(info.name, info.locale)
    selected_locale = normalize_locale(getattr(self, "language", "zh-CN"))
    selected_index = self.language_combo.findData(selected_locale)
    self.language_combo.setCurrentIndex(max(0, selected_index))
    self.language_combo.currentIndexChanged.connect(
        lambda _index: apply_selected_language(self)
    )
    language_row.addWidget(language_label)
    language_row.addWidget(self.language_combo, 1)
    language_layout.addLayout(language_row)
    self.language_status_label = QLabel("", group_language)
    self.language_status_label.setObjectName("ToolDetailLabel")
    self.language_status_label.setProperty("_theme_no_text_glow", True)
    self.language_status_label.setWordWrap(True)
    language_layout.addWidget(self.language_status_label)
    group_koi, koi_layout = self.create_card(tr("settings.paths.title"), "KoiSharePanel")
    _apply_settings_card_layout(koi_layout)
    koi_hint = QLabel(tr("settings.paths.hint"), group_koi)
    koi_hint.setObjectName("ToolHintLabel")
    koi_hint.setWordWrap(True)
    koi_layout.addWidget(koi_hint)

    self.koi_kk_root_line = _path_row(
        self,
        koi_layout,
        tr("settings.paths.kk_root"),
        lambda: choose_game_root(self, "kk"),
        lambda: open_koi_path(self, "kk_root", tr("settings.paths.kk_root")),
        manual_callback=lambda: commit_game_root(self, "kk"),
        clear_callback=lambda: clear_game_root(self, "kk"),
    )
    self.koi_kks_root_line = _path_row(
        self,
        koi_layout,
        tr("settings.paths.kks_root"),
        lambda: choose_game_root(self, "kks"),
        lambda: open_koi_path(self, "kks_root", tr("settings.paths.kks_root")),
        manual_callback=lambda: commit_game_root(self, "kks"),
        clear_callback=lambda: clear_game_root(self, "kks"),
    )
    self.koi_repo_line = _path_row(
        self,
        koi_layout,
        tr("settings.paths.mod_repository"),
        lambda: choose_mod_repository(self),
        lambda: open_koi_path(self, "mod_repository", tr("settings.paths.mod_repository")),
        manual_callback=lambda: commit_mod_repository(self),
    )
    self.koi_repo_2_line = _path_row(
        self,
        koi_layout,
        tr("settings.paths.mod_repository_2"),
        lambda: choose_mod_repository(self, "mod_repository_2", tr("settings.paths.mod_repository_2")),
        lambda: open_koi_path(self, "mod_repository_2", tr("settings.paths.mod_repository_2")),
        manual_callback=lambda: commit_mod_repository(
            self, "mod_repository_2", tr("settings.paths.mod_repository_2")
        ),
    )
    repository_hint = QLabel(tr("settings.paths.mod_repository_hint"), group_koi)
    repository_hint.setObjectName("ToolDetailLabel")
    repository_hint.setProperty("_theme_no_text_glow", True)
    repository_hint.setWordWrap(True)
    koi_layout.addWidget(repository_hint)
    self.koi_scene_extract_line = _path_row(
        self,
        koi_layout,
        tr("settings.paths.scene_extract_dir"),
        lambda: choose_scene_extract_dir(self),
        lambda: open_koi_path(self, "koi_scene_extract_dir", tr("settings.paths.scene_extract_dir")),
        manual_callback=lambda: commit_scene_extract_dir(self),
        clear_callback=lambda: clear_scene_extract_dir(self),
    )

    self.koi_paths_status_label = QLabel(tr("settings.paths.not_loaded"), group_koi)
    self.koi_paths_status_label.setObjectName("ToolDetailLabel")
    self.koi_paths_status_label.setProperty("_theme_no_text_glow", True)
    self.koi_paths_status_label.setWordWrap(True)
    self.koi_paths_status_label.setTextFormat(Qt.TextFormat.RichText)
    self.koi_paths_status_label.setTextInteractionFlags(
        Qt.TextInteractionFlag.LinksAccessibleByMouse
    )
    self.koi_paths_status_label.setOpenExternalLinks(False)
    self.koi_paths_status_label.linkActivated.connect(
        lambda href: open_settings_path_link(self, href)
    )
    self._settings_path_link_targets = {}
    koi_layout.addWidget(self.koi_paths_status_label)
    layout.addWidget(group_koi)

    group_tools, tool_layout = self.create_card(tr("settings.tools.title"), "KoiSharePanel")
    _apply_settings_card_layout(tool_layout)
    tool_hint = QLabel(tr("settings.tools.hint"), group_tools)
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
        lambda: commit_tool_exe(self, "winrar", "WinRAR", "WinRAR.exe"),
    )
    self.sevenzip_tool_line = _tool_path_row(
        self,
        tool_layout,
        "7-Zip",
        lambda: choose_tool_exe(self, "sevenzip", "7-Zip", "7z.exe"),
        lambda: clear_tool_path(self, "sevenzip", "7-Zip"),
        lambda: open_tool_path(self, "sevenzip", "7-Zip"),
        lambda: commit_tool_exe(self, "sevenzip", "7-Zip", "7z.exe"),
    )
    self.tool_paths_status_label = QLabel(tr("settings.tools.not_loaded"), group_tools)
    self.tool_paths_status_label.setObjectName("ToolDetailLabel")
    self.tool_paths_status_label.setProperty("_theme_no_text_glow", True)
    self.tool_paths_status_label.setWordWrap(True)
    tool_layout.addWidget(self.tool_paths_status_label)
    layout.addWidget(group_tools)

    group_output, output_layout = self.create_card(tr("settings.output.title"), "KoiSharePanel")
    _apply_settings_card_layout(output_layout)
    output_hint = QLabel(tr("settings.output.hint"), group_output)
    output_hint.setObjectName("ToolHintLabel")
    output_hint.setWordWrap(True)
    output_layout.addWidget(output_hint)
    self.out_line = _path_row(
        self,
        output_layout,
        tr("settings.output.unpack"),
        lambda: self.choose_dir(self.out_line, tr("settings.output.unpack")),
        lambda: self.open_dir_from_line(self.out_line, tr("settings.output.unpack")),
        manual_callback=lambda: commit_task_directory(
            self, self.out_line, tr("settings.output.unpack"), create=True
        ),
    )
    self.out_line.setText(str(self.default_unpack_dir))
    self.cb_unpack_output_to_source = QCheckBox(tr("settings.output.source"), group_output)
    self.cb_unpack_output_to_source.setToolTip(
        tr("settings.output.source_tooltip")
    )
    output_layout.addWidget(self.cb_unpack_output_to_source)
    self.out_pack_line = _path_row(
        self,
        output_layout,
        tr("settings.output.pack"),
        lambda: self.choose_dir(self.out_pack_line, tr("settings.output.pack")),
        lambda: self.open_dir_from_line(self.out_pack_line, tr("settings.output.pack")),
        manual_callback=lambda: commit_task_directory(
            self, self.out_pack_line, tr("settings.output.pack"), create=True
        ),
    )
    self.out_pack_line.setText(str(self.default_pack_dir))
    self.media_line = _path_row(
        self,
        output_layout,
        tr("settings.output.media_pool"),
        lambda: self.choose_dir(self.media_line, tr("settings.output.media_pool")),
        lambda: self.open_dir_from_line(self.media_line, tr("settings.output.media_pool")),
        manual_callback=lambda: commit_task_directory(
            self, self.media_line, tr("settings.output.media_pool")
        ),
    )
    self.media_line.setPlaceholderText(tr("settings.output.media_placeholder"))
    layout.addWidget(group_output)

    group_index, index_layout = self.create_card(tr("settings.index.title"), "KoiSharePanel")
    _apply_settings_card_layout(index_layout)
    index_hint = QLabel(tr("settings.index.hint"), group_index)
    index_hint.setObjectName("ToolHintLabel")
    index_hint.setWordWrap(True)
    index_layout.addWidget(index_hint)
    self.koi_zipmod_index_line = _path_row(
        self,
        index_layout,
        tr("settings.index.directory"),
        lambda: choose_zipmod_index_dir(self),
        lambda: open_zipmod_index_dir(self),
        manual_callback=lambda: commit_zipmod_index_dir(self),
    )
    layout.addWidget(group_index)

    group_cloud, cloud_layout = self.create_card(tr("settings.cloud.title"), "KoiSharePanel")
    _apply_settings_card_layout(cloud_layout)
    cloud_hint = QLabel(tr("settings.cloud.hint"), group_cloud)
    cloud_hint.setObjectName("ToolHintLabel")
    cloud_hint.setWordWrap(True)
    cloud_layout.addWidget(cloud_hint)
    self.cloud_mirror_enabled_check = QCheckBox(tr("settings.cloud.enable"), group_cloud)
    self.cloud_mirror_enabled_check.stateChanged.connect(
        lambda _state: save_cloud_mirror_settings(self)
    )
    cloud_layout.addWidget(self.cloud_mirror_enabled_check)

    key_row = QHBoxLayout()
    key_row.setContentsMargins(0, 0, 0, 0)
    key_row.setSpacing(8)
    key_label = QLabel(tr("settings.cloud.member_key"), group_cloud)
    key_label.setObjectName("FormLabel")
    key_label.setMinimumWidth(96)
    self.cloud_mirror_token_line = QLineEdit(group_cloud)
    self.cloud_mirror_token_line.setObjectName("PathLineEdit")
    self.cloud_mirror_token_line.setPlaceholderText("opz_paid_xxx")
    self.cloud_mirror_token_line.editingFinished.connect(
        lambda: save_cloud_mirror_settings(self)
    )
    self.cloud_mirror_token_line.setEchoMode(QLineEdit.EchoMode.Password)
    self.btn_cloud_key_visibility = QPushButton("", group_cloud)
    self.btn_cloud_key_visibility.setObjectName("SettingsPathButton")
    self.btn_cloud_key_visibility.setCheckable(True)
    self.btn_cloud_key_visibility.setFixedSize(30, 30)
    self.btn_cloud_key_visibility.setIconSize(QSize(17, 17))
    self.btn_cloud_key_visibility.clicked.connect(
        lambda visible: toggle_cloud_mirror_token_visibility(self, visible)
    )
    refresh_cloud_mirror_token_visibility(self)
    self.btn_cloud_key_paste = QPushButton(tr("settings.cloud.paste"), group_cloud)
    self.btn_cloud_key_paste.setObjectName("SettingsPathButton")
    self.btn_cloud_key_paste.clicked.connect(lambda: paste_cloud_mirror_key(self))
    self.btn_cloud_key_clear = QPushButton(tr("settings.cloud.clear"), group_cloud)
    self.btn_cloud_key_clear.setObjectName("SettingsPathButton")
    self.btn_cloud_key_clear.clicked.connect(lambda: clear_cloud_mirror_key(self))
    self.btn_cloud_afdian_claim_page = QPushButton(tr("settings.cloud.afdian"), group_cloud)
    self.btn_cloud_afdian_claim_page.setObjectName("SettingsPathButton")
    self.btn_cloud_afdian_claim_page.setProperty("sponsorChannel", "afdian")
    self.btn_cloud_afdian_claim_page.clicked.connect(lambda: open_afdian_claim_page(self))
    self.btn_cloud_kofi_claim_page = QPushButton(tr("settings.cloud.kofi"), group_cloud)
    self.btn_cloud_kofi_claim_page.setObjectName("SettingsPathButton")
    self.btn_cloud_kofi_claim_page.setProperty("sponsorChannel", "kofi")
    self.btn_cloud_kofi_claim_page.clicked.connect(lambda: open_kofi_claim_page(self))
    self.btn_cloud_member_status = QPushButton(tr("settings.cloud.check"), group_cloud)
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
    key_row.addWidget(self.btn_cloud_key_visibility)
    key_row.addWidget(self.btn_cloud_key_paste)
    key_row.addWidget(self.btn_cloud_key_clear)
    key_row.addWidget(self.btn_cloud_afdian_claim_page)
    key_row.addWidget(self.btn_cloud_kofi_claim_page)
    key_row.addWidget(self.btn_cloud_member_status)
    show_afdian = uses_afdian_sponsor_channel()
    self.btn_cloud_afdian_claim_page.setVisible(show_afdian)
    self.btn_cloud_kofi_claim_page.setVisible(not show_afdian)
    cloud_layout.addLayout(key_row)

    self.cloud_member_status_label = QLabel(tr("settings.cloud.unchecked"), group_cloud)
    self.cloud_member_status_label.setObjectName("ToolDetailLabel")
    self.cloud_member_status_label.setProperty("_theme_no_text_glow", True)
    self.cloud_member_status_label.setWordWrap(True)
    cloud_layout.addWidget(self.cloud_member_status_label)

    self.cloud_mirror_advanced_check = QCheckBox(tr("settings.cloud.advanced"), group_cloud)
    self.cloud_mirror_advanced_check.stateChanged.connect(
        lambda _state: toggle_cloud_advanced_settings(self, save=True)
    )
    cloud_layout.addWidget(self.cloud_mirror_advanced_check)
    self.cloud_mirror_advanced_panel = QWidget(group_cloud)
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
        tr("settings.performance.title"), "KoiSharePanel"
    )
    _apply_settings_card_layout(resource_cache_layout)
    resource_cache_hint = QLabel(tr("settings.performance.hint"), group_resource_cache)
    resource_cache_hint.setObjectName("ToolHintLabel")
    resource_cache_hint.setWordWrap(True)
    resource_cache_layout.addWidget(resource_cache_hint)
    self.resource_browser_cache_line = _path_row(
        self,
        resource_cache_layout,
        tr("settings.performance.cache"),
        lambda: choose_resource_browser_cache_dir(self),
        lambda: open_resource_browser_cache_dir(self),
        manual_callback=lambda: commit_resource_browser_cache_dir(self),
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
    layout.addWidget(group_language)

    group_theme, theme_layout = self.create_card(tr("settings.theme.title"), "KoiSharePanel")
    _apply_settings_card_layout(theme_layout)
    theme_hint = QLabel(tr("settings.theme.hint"), group_theme)
    theme_hint.setObjectName("ToolHintLabel")
    theme_hint.setWordWrap(True)
    theme_layout.addWidget(theme_hint)

    theme_row = QHBoxLayout()
    theme_row.setContentsMargins(0, 0, 0, 0)
    theme_row.setSpacing(8)
    theme_label = QLabel(tr("settings.theme.label"), group_theme)
    theme_label.setObjectName("FormLabel")
    theme_label.setMinimumWidth(96)
    self.theme_combo = _NoClosedWheelComboBox(group_theme)
    self.theme_combo.setObjectName("ValueComboBox")
    self.theme_combo.currentIndexChanged.connect(
        lambda _index: apply_selected_theme(self)
    )
    self.btn_refresh_themes = QPushButton(tr("settings.theme.refresh"), group_theme)
    self.btn_refresh_themes.setObjectName("SettingsPathButton")
    self.btn_refresh_themes.clicked.connect(lambda: refresh_theme_settings(self))
    self.btn_open_theme_dir = QPushButton(tr("settings.theme.open_folder"), group_theme)
    self.btn_open_theme_dir.setObjectName("SettingsPathButton")
    self.btn_open_theme_dir.clicked.connect(lambda: open_theme_folder(self))
    self.btn_load_theme_file = QPushButton(tr("settings.theme.import"), group_theme)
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
    self.theme_status_label = QLabel("", group_theme)
    self.theme_status_label.setObjectName("ToolDetailLabel")
    self.theme_status_label.setProperty("_theme_no_text_glow", True)
    self.theme_status_label.setWordWrap(True)
    theme_layout.addWidget(self.theme_status_label)
    layout.addWidget(group_theme)

    layout.addStretch(1)
    refresh_theme_settings(self)
    refresh_koi_path_settings(self)
    refresh_tool_path_settings(self)
    refresh_cloud_mirror_settings(self)


def _apply_settings_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(7)


def _settings_path_link(self, path: object, label: str) -> str:
    """Render a configured directory as a local link in the path summary."""
    path_text = str(path or "").strip()
    if not path_text:
        return tr("common.not_set")
    targets = getattr(self, "_settings_path_link_targets", None)
    if not isinstance(targets, dict):
        targets = {}
        self._settings_path_link_targets = targets
    href = f"settings-path-{len(targets)}"
    targets[href] = (path_text, str(label or tr("shell.path.directory")))
    color = html_escape(
        theme_color(getattr(self, "current_theme", None), "card_body_text"),
        quote=True,
    )
    return (
        f'<a href="{href}" style="color: {color}; text-decoration: underline;">'
        f"{html_escape(path_text)}</a>"
    )


def open_settings_path_link(self, href: str) -> None:
    targets = getattr(self, "_settings_path_link_targets", {})
    target = targets.get(str(href or "")) if isinstance(targets, dict) else None
    if not target:
        return
    path_text, label = target
    opener = getattr(self, "open_path_in_explorer", None)
    if callable(opener):
        opener(path_text, label)


def _settings_summary_html(lines: list[str]) -> str:
    """Keep the summary's indentation while rendering its path links."""
    rendered = []
    for line in lines:
        text = str(line or "")
        leading = len(text) - len(text.lstrip(" "))
        rendered.append("&nbsp;" * leading + text[leading:])
    return "<br/>".join(rendered)


def _path_row(
    self,
    parent_layout,
    label_text,
    choose_callback,
    open_callback,
    *,
    manual_callback=None,
    clear_callback=None,
):
    row_host = QWidget(getattr(self, "tab_settings", self))
    row = QHBoxLayout(row_host)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(label_text, row_host)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(96)
    line = QLineEdit(row_host)
    line.setObjectName("PathLineEdit")
    line.setReadOnly(False)
    line.setClearButtonEnabled(True)
    line.setPlaceholderText(tr("settings.path.not_set"))
    if callable(manual_callback):
        line.editingFinished.connect(manual_callback)
    btn_choose = QPushButton(tr("settings.path.choose"), row_host)
    btn_choose.setObjectName("SettingsPathButton")
    btn_choose.clicked.connect(choose_callback)
    btn_clear = None
    if callable(clear_callback):
        btn_clear = QPushButton(tr("settings.path.clear"), row_host)
        btn_clear.setObjectName("SettingsPathButton")
        btn_clear.clicked.connect(clear_callback)
    btn_open = QPushButton(tr("settings.path.open"), row_host)
    btn_open.setObjectName("SettingsPathButton")
    btn_open.clicked.connect(open_callback)
    for button in (btn_choose, btn_clear, btn_open):
        if button is None:
            continue
        button.setFixedHeight(30)
    row.addWidget(label)
    row.addWidget(line, 1)
    row.addWidget(btn_choose)
    if btn_clear is not None:
        row.addWidget(btn_clear)
    row.addWidget(btn_open)
    parent_layout.addWidget(row_host)
    return line


def _tool_path_row(
    self,
    parent_layout,
    label_text,
    choose_callback,
    clear_callback,
    open_callback,
    manual_callback=None,
):
    row_host = QWidget(getattr(self, "tab_settings", self))
    row = QHBoxLayout(row_host)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(label_text, row_host)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(96)
    line = QLineEdit(row_host)
    line.setObjectName("PathLineEdit")
    line.setReadOnly(False)
    line.setClearButtonEnabled(True)
    line.setPlaceholderText(tr("settings.path.auto_detect"))
    if callable(manual_callback):
        line.editingFinished.connect(manual_callback)
    btn_choose = QPushButton(tr("settings.path.choose"), row_host)
    btn_choose.setObjectName("SettingsPathButton")
    btn_choose.clicked.connect(choose_callback)
    btn_clear = QPushButton(tr("settings.path.auto"), row_host)
    btn_clear.setObjectName("SettingsPathButton")
    btn_clear.clicked.connect(clear_callback)
    btn_open = QPushButton(tr("settings.path.open"), row_host)
    btn_open.setObjectName("SettingsPathButton")
    btn_open.clicked.connect(open_callback)
    for button in (btn_choose, btn_clear, btn_open):
        button.setFixedHeight(30)
    row.addWidget(label)
    row.addWidget(line, 1)
    row.addWidget(btn_choose)
    row.addWidget(btn_clear)
    row.addWidget(btn_open)
    parent_layout.addWidget(row_host)
    return line


def _editable_row(self, parent_layout, label_text, placeholder, changed_callback):
    row_host = QWidget(getattr(self, "tab_settings", self))
    row = QHBoxLayout(row_host)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(label_text, row_host)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(96)
    line = QLineEdit(row_host)
    line.setObjectName("PathLineEdit")
    line.setPlaceholderText(placeholder)
    line.editingFinished.connect(changed_callback)
    row.addWidget(label)
    row.addWidget(line, 1)
    parent_layout.addWidget(row_host)
    return line


def _scan_worker_settings_row(self, parent_layout):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    scan_label = QLabel(tr("settings.workers.scan"))
    scan_label.setObjectName("FormLabel")
    scan_label.setMinimumWidth(96)
    scan_combo = _NoClosedWheelComboBox()
    scan_combo.setObjectName("ValueComboBox")
    scan_combo.setEditable(False)
    scan_combo.setToolTip(tr("settings.workers.scan_tip"))
    for value in resource_browser_scan_worker_options():
        suffix = tr("settings.workers.default_suffix") if value == RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT else ""
        scan_combo.addItem(f"{value}{suffix}", value)
    scan_combo.currentIndexChanged.connect(
        lambda _index: save_resource_browser_scan_worker_settings(self)
    )
    logical_cpu_count = detect_logical_cpu_count()
    regular_ui_limit = calculate_regular_worker_ui_limit(logical_cpu_count)
    mod_check_label = QLabel(tr("settings.workers.regular", limit=regular_ui_limit))
    mod_check_label.setObjectName("FormLabel")
    mod_check_label.setMinimumWidth(194)
    mod_check_combo = _NoClosedWheelComboBox()
    mod_check_combo.setObjectName("ValueComboBox")
    mod_check_combo.setEditable(False)
    mod_check_combo.setToolTip(tr("settings.workers.regular_tip", cpu=logical_cpu_count, limit=regular_ui_limit))
    mod_check_combo.setProperty("regularWorkerUiLimit", regular_ui_limit)
    for value in mod_check_queue_parse_worker_options(logical_cpu_count):
        suffix = tr("settings.workers.default_suffix") if value == MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT else ""
        mod_check_combo.addItem(f"{value}{suffix}", value)
    mod_check_combo.currentIndexChanged.connect(
        lambda _index: save_mod_check_queue_parse_worker_settings(self)
    )
    memory_info = detect_system_memory()
    scene_ui_limit = calculate_scene_worker_ui_limit(memory_info)
    scene_label = QLabel(tr("settings.workers.scene", limit=scene_ui_limit))
    scene_label.setObjectName("FormLabel")
    scene_label.setMinimumWidth(194)
    scene_combo = _NoClosedWheelComboBox()
    scene_combo.setObjectName("ValueComboBox")
    scene_combo.setEditable(False)
    if memory_info.detected:
        memory_text = f"{memory_info.total_bytes / (1024**3):.1f} GiB"
    else:
        memory_text = tr("settings.workers.memory_unknown")
    scene_combo.setToolTip(tr("settings.workers.scene_tip", memory=memory_text, limit=scene_ui_limit))
    scene_combo.setProperty("sceneWorkerUiLimit", scene_ui_limit)
    for value in mod_check_queue_scene_parse_worker_options(memory_info):
        suffix = (
            tr("settings.workers.default_suffix")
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
        return tr("settings.cloud.permanent")
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def _cloud_tier_label(value: object) -> str:
    tier = str(value or "").strip().lower()
    return {
        "free": tr("settings.cloud.tier.free"),
        "paid": tr("settings.cloud.tier.paid"),
        "lifetime": tr("settings.cloud.tier.lifetime"),
        "pioneer": tr("settings.cloud.tier.pioneer"),
        "admin": tr("settings.cloud.tier.admin"),
    }.get(tier, tier or tr("common.unknown"))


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
        tr("settings.cloud.tier.current", tier=_cloud_tier_label(effective))
        + (
            tr("settings.cloud.tier.original", tier=_cloud_tier_label(tier))
            if tier and effective and tier != effective
            else ""
        ),
        tr("settings.cloud.quota", used=_format_cloud_bytes(used), quota=_format_cloud_bytes(quota), remaining=_format_cloud_bytes(remaining)),
        tr("settings.cloud.expires", time=_format_cloud_time(data.get('expires_at'))),
        tr("settings.cloud.devices", bound=bound_devices, maximum=max_devices if max_devices > 0 else tr("settings.cloud.unlimited")),
        tr("settings.cloud.status", status=tr("settings.cloud.active") if status in ('active', '') else status),
    ]
    label = str(data.get("label") or "").strip()
    if label:
        lines.append(tr("settings.cloud.note", label=label))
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


def refresh_cloud_mirror_token_visibility(self) -> None:
    line = getattr(self, "cloud_mirror_token_line", None)
    button = getattr(self, "btn_cloud_key_visibility", None)
    if line is None or button is None:
        return
    visible = bool(button.isChecked())
    line.setEchoMode(
        QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
    )
    button.setToolTip(
        tr("settings.cloud.hide_key") if visible else tr("settings.cloud.show_key")
    )
    button.setAccessibleName(button.toolTip())
    icon_name = "eye-off.svg" if visible else "eye.svg"
    icon_factory = getattr(self, "tinted_svg_icon", None)
    if callable(icon_factory):
        button.setIcon(
            icon_factory(
                icon_name,
                theme_color(getattr(self, "current_theme", None), "path_text"),
                17,
            )
        )


def toggle_cloud_mirror_token_visibility(self, visible: bool) -> None:
    button = getattr(self, "btn_cloud_key_visibility", None)
    if button is not None and button.isChecked() != bool(visible):
        button.setChecked(bool(visible))
    refresh_cloud_mirror_token_visibility(self)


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
        label.setText(tr("settings.cloud.unchecked"))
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


def _cloud_member_status_error_text(error: object) -> str:
    if isinstance(error, CloudMemberStatusError):
        category = error.category
        attempts = error.attempts
        detail = error.detail
    else:
        category = "unknown"
        attempts = 1
        detail = " ".join(str(error or "").split())[:300]
    key = {
        "invalid_key": "settings.cloud.error.invalid_key",
        "inactive_key": "settings.cloud.error.inactive_key",
        "device_limit": "settings.cloud.error.device_limit",
        "device_identity": "settings.cloud.error.device_identity",
        "access_denied": "settings.cloud.error.access_denied",
        "rate_limited": "settings.cloud.error.rate_limited",
        "server": "settings.cloud.error.server",
        "dns": "settings.cloud.error.dns",
        "tls": "settings.cloud.error.tls",
        "timeout": "settings.cloud.error.timeout",
        "connection_refused": "settings.cloud.error.connection_refused",
        "network": "settings.cloud.error.network",
    }.get(category, "settings.cloud.error.unknown")
    message = tr(key, attempts=attempts)
    if detail:
        message += "\n" + tr("settings.cloud.error.technical", detail=detail)
    return message


def check_cloud_member_status(self):
    button = getattr(self, "btn_cloud_member_status", None)
    label = getattr(self, "cloud_member_status_label", None)
    config = _cloud_config_from_settings(self)
    if button is not None:
        button.setEnabled(False)
        button.setText(tr("settings.cloud.checking"))
    if label is not None:
        label.setText(tr("settings.cloud.checking_status"))

    thread = QThread()
    worker = _CloudMemberStatusWorker(config)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    def finish(ok: bool, payload: object) -> None:
        if label is not None:
            if ok and isinstance(payload, dict):
                label.setText(_cloud_status_text(payload))
            else:
                label.setText(tr("settings.cloud.check_failed", error=_cloud_member_status_error_text(payload)))
        if button is not None:
            button.setEnabled(True)
            button.setText(tr("settings.cloud.check"))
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
        self.cloud_member_status_label.setText(tr("settings.cloud.member_unchecked"))
    refresh_cloud_mirror_token_visibility(self)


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


def apply_selected_language(self):
    combo = getattr(self, "language_combo", None)
    if combo is None:
        return
    selected = normalize_locale(combo.currentData())
    if not selected or selected == normalize_locale(getattr(self, "language", "")):
        return
    self.language = selected
    if hasattr(self, "save_config"):
        self.save_config()
    message = tr_for_locale(
        selected,
        "settings.language.current_pending",
        language=combo.currentText(),
    )
    status = getattr(self, "language_status_label", None)
    if status is not None:
        status.setText(message)
    dialog = ThemedMessageBox(
        self,
        icon=QMessageBox.Icon.Information,
        title=tr_for_locale(selected, "common.restart_required.title"),
        text=tr_for_locale(selected, "common.restart_required.message"),
        buttons=QMessageBox.StandardButton.Ok,
        default_button=QMessageBox.StandardButton.Ok,
        button_texts={
            QMessageBox.StandardButton.Ok: tr_for_locale(
                selected, "dialog.button.ok"
            )
        },
    )
    dialog.exec()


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
                localized_theme_name(current_theme.theme_id, current_theme.name)
                if not current_theme.errors
                else Path(current_ref).stem or tr("settings.theme.external_fallback")
            )
            options.append(
                ThemeOption(
                    ref=current_ref,
                    name=tr("settings.theme.external", name=label),
                    description=localized_theme_description(
                        current_theme.theme_id,
                        getattr(current_theme, "description", ""),
                    ),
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
    refresh_koi_path_settings(self)
    refresh_cloud_mirror_token_visibility(self)
    if hasattr(self, "log"):
        self.log(tr("settings.theme.log.switched", name=loaded.name))


def open_theme_folder(self):
    directory = ensure_user_theme_dir()
    if hasattr(self, "open_path_in_explorer"):
        return self.open_path_in_explorer(str(directory), tr("settings.theme.folder"))


def choose_theme_file(self):
    path, _ = QFileDialog.getOpenFileName(
        self,
        tr("settings.theme.import_title"),
        str(ensure_user_theme_dir()),
        tr("settings.theme.import_filter"),
    )
    if not path:
        return
    loaded = self.apply_theme_reference(path)
    self.save_config()
    refresh_theme_settings(self)
    refresh_koi_path_settings(self)
    refresh_cloud_mirror_token_visibility(self)
    if loaded.errors:
        QMessageBox.warning(self, tr("settings.theme.import_warning"), "\n".join(loaded.errors[:8]))
    elif hasattr(self, "log"):
        self.log(tr("settings.theme.log.imported", path=path))


def _refresh_theme_status(self):
    label = getattr(self, "theme_status_label", None)
    if label is None:
        return
    theme = getattr(self, "current_theme", None)
    if theme is None:
        label.setText(tr("settings.theme.current_default"))
        return
    theme_name = localized_theme_name(theme.theme_id, theme.name)
    parts = [tr("settings.theme.current", name=theme_name)]
    if getattr(theme, "description", ""):
        parts.append(tr("settings.theme.description", description=localized_theme_description(theme.theme_id, theme.description)))
    if getattr(theme, "path", None):
        parts.append(tr("settings.theme.file", path=theme.path))
    if getattr(theme, "errors", None):
        parts.append(tr("settings.theme.errors", errors="; ".join(theme.errors[:4])))
    label.setText("\n".join(parts))


def _theme_option_label(option: ThemeOption) -> str:
    theme_id = str(option.ref or "")
    if theme_id.startswith("builtin:"):
        return localized_theme_name(theme_id, option.name)
    if option.path is not None:
        try:
            loaded = load_theme(option.ref, option.path.parent)
            return localized_theme_name(loaded.theme_id, option.name)
        except Exception:
            pass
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


def _manual_path_text(line: QLineEdit | None) -> str:
    """Normalize paths typed or pasted from Explorer, including quoted paths."""
    if line is None:
        return ""
    text = str(line.text() or "").strip().strip('"')
    if not text:
        return ""
    try:
        return str(Path(text).expanduser().resolve(strict=False))
    except Exception:
        return text


def _set_normalized_line_text(line: QLineEdit | None, value: str) -> None:
    if line is None or line.text() == value:
        return
    line.blockSignals(True)
    try:
        line.setText(value)
    finally:
        line.blockSignals(False)


def _manual_paths_equal(first: object, second: object) -> bool:
    if not str(first or "").strip() or not str(second or "").strip():
        return False
    try:
        return Path(str(first)).resolve(strict=False) == Path(str(second)).resolve(
            strict=False
        )
    except Exception:
        return str(first).strip().casefold() == str(second).strip().casefold()


def _warn_invalid_manual_directory(self, path: str, label: str) -> None:
    target = Path(path) if path else None
    if target is None or not target.exists():
        message = tr("shell.path.missing", label=label, path=path)
    else:
        message = tr("shell.path.not_directory", label=label, path=path)
    QMessageBox.warning(self, tr("shell.path.open_failed_title"), message)


def commit_game_root(self, game_key: str) -> None:
    game = str(game_key or "").strip().lower()
    line = getattr(self, f"koi_{game}_root_line", None)
    path = _manual_path_text(line)
    if not path:
        refresh_koi_path_settings(self)
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    if _manual_paths_equal(path, cfg.get(f"{game}_root")):
        _set_normalized_line_text(line, path)
        return
    ok, message = validate_game_root_pair(path, game, cfg)
    if not ok:
        QMessageBox.warning(self, tr("settings.paths.selection_error"), message)
        refresh_koi_path_settings(self)
        return
    _set_normalized_line_text(line, path)
    cfg.update(derive_game_paths(path, game))
    self.koi_paths = cfg
    self.save_config()
    refresh_koi_path_settings(self)


def commit_mod_repository(
    self, key: str = "mod_repository", label: str = ""
) -> None:
    key = str(key or "mod_repository").strip() or "mod_repository"
    label = str(label or tr("settings.paths.mod_repository"))
    line_name = "koi_repo_2_line" if key == "mod_repository_2" else "koi_repo_line"
    line = getattr(self, line_name, None)
    path = _manual_path_text(line)
    cfg = getattr(self, "koi_paths", {}) or {}
    if not path:
        cfg.pop(key, None)
        self.koi_paths = cfg
        self.save_config()
        refresh_koi_path_settings(self)
        return
    if _manual_paths_equal(path, cfg.get(key)):
        _set_normalized_line_text(line, path)
        return
    ok, message = validate_mod_repository(path, cfg, repository_key=key)
    if not ok:
        QMessageBox.warning(self, tr("settings.paths.selection_error"), message)
        refresh_koi_path_settings(self)
        return
    if not _confirm_mod_repository_location(self, path, label):
        refresh_koi_path_settings(self)
        return
    _set_normalized_line_text(line, path)
    cfg[key] = path
    self.koi_paths = cfg
    self.save_config()
    refresh_koi_path_settings(self)


def commit_scene_extract_dir(self) -> None:
    line = getattr(self, "koi_scene_extract_line", None)
    path = _manual_path_text(line)
    cfg = getattr(self, "koi_paths", {}) or {}
    if _manual_paths_equal(path, cfg.get("koi_scene_extract_dir")):
        _set_normalized_line_text(line, path)
        return
    if not path:
        cfg.pop("koi_scene_extract_dir", None)
    elif not Path(path).is_dir():
        _warn_invalid_manual_directory(
            self, path, tr("settings.paths.scene_extract_dir")
        )
        refresh_koi_path_settings(self)
        return
    else:
        cfg["koi_scene_extract_dir"] = path
        _set_normalized_line_text(line, path)
    self.koi_paths = cfg
    self.save_config()
    refresh_koi_path_settings(self)


def commit_zipmod_index_dir(self) -> None:
    line = getattr(self, "koi_zipmod_index_line", None)
    path = _manual_path_text(line)
    cfg = getattr(self, "koi_paths", {}) or {}
    current = str(cfg.get("zipmod_index_dir", "") or "").strip()
    if _manual_paths_equal(path, current):
        _set_normalized_line_text(line, path)
        return
    if not current and path == str(default_cache_path().parent):
        return
    if path:
        cfg["zipmod_index_dir"] = path
    else:
        cfg.pop("zipmod_index_dir", None)
    self.koi_paths = cfg
    configure_zipmod_cache_dir(path)
    self.save_config()
    refresh_koi_path_settings(self)
    try:
        from ui.mod_repository import auto_load_zipmod_index_on_startup

        auto_load_zipmod_index_on_startup(self, force=True)
    except Exception:
        pass


def commit_resource_browser_cache_dir(self) -> None:
    line = getattr(self, "resource_browser_cache_line", None)
    path = _manual_path_text(line)
    cfg = getattr(self, "koi_paths", {}) or {}
    if _manual_paths_equal(path, cfg.get("resource_browser_cache_dir")):
        _set_normalized_line_text(line, path)
        return
    if path:
        cfg["resource_browser_cache_dir"] = path
    else:
        cfg.pop("resource_browser_cache_dir", None)
    self.koi_paths = cfg
    rb_cache.configure_resource_browser_cache_dir(path or None)
    self.save_config()
    refresh_koi_path_settings(self)


def commit_task_directory(
    self, line: QLineEdit | None, label: str, *, create: bool = False
) -> None:
    path = _manual_path_text(line)
    _set_normalized_line_text(line, path)
    if create and path:
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(
                self,
                tr("shell.path.open_failed_title"),
                tr("shell.path.create_failed", label=label, path=path, error=exc),
            )
            return
    self.save_config()


def choose_game_root(self, game_key: str):
    title = tr("settings.paths.choose_game_root", game=game_key.upper())
    path = QFileDialog.getExistingDirectory(self, title, "")
    if not path:
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    ok, message = validate_game_root_pair(path, game_key, cfg)
    if not ok:
        QMessageBox.warning(self, tr("settings.paths.selection_error"), message)
        if hasattr(self, "log"):
            self.log(tr("settings.paths.log.invalid_root", game=game_key.upper(), error=message))
        return
    self.koi_paths = cfg
    self.koi_paths.update(derive_game_paths(path, game_key))
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(tr("settings.paths.log.root_set", game=game_key.upper(), path=path))


def clear_game_root(self, game_key: str) -> None:
    game = str(game_key or "").strip().lower()
    if game not in {"kk", "kks"}:
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    empty_paths = derive_game_paths("", game)
    if not any(str(cfg.get(key, "") or "").strip() for key in empty_paths):
        return
    label = game.upper()
    if (
        QMessageBox.question(
            self,
            tr("settings.paths.clear_game_title", game=label),
            tr("settings.paths.clear_game_confirm", game=label),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        != QMessageBox.StandardButton.Yes
    ):
        return
    cfg.update(empty_paths)
    self.koi_paths = cfg
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(tr("settings.paths.log.root_cleared", game=label))


def choose_mod_repository(self, key: str = "mod_repository", label: str = ""):
    key = str(key or "mod_repository").strip() or "mod_repository"
    label = str(label or tr("settings.paths.mod_repository")).strip() or tr("settings.paths.mod_repository")
    path = QFileDialog.getExistingDirectory(self, tr("settings.paths.choose_named", label=label), "")
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    ok, message = validate_mod_repository(path, self.koi_paths, repository_key=key)
    if not ok:
        QMessageBox.warning(self, tr("settings.paths.selection_error"), message)
        if hasattr(self, "log"):
            self.log(tr("settings.paths.log.invalid_named", label=label, error=message))
        return
    if not _confirm_mod_repository_location(self, path, label):
        return
    self.koi_paths[key] = path
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(tr("settings.paths.log.named_set", label=label, path=path))


def choose_scene_extract_dir(self) -> None:
    label = tr("settings.paths.scene_extract_dir")
    cfg = getattr(self, "koi_paths", {}) or {}
    current = str(cfg.get("koi_scene_extract_dir", "") or "").strip()
    start = current if Path(current).is_dir() else ""
    path = QFileDialog.getExistingDirectory(
        self,
        tr("settings.paths.choose_named", label=label),
        start,
    )
    if not path:
        return
    cfg["koi_scene_extract_dir"] = str(Path(path))
    self.koi_paths = cfg
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(tr("settings.paths.log.named_set", label=label, path=path))


def clear_scene_extract_dir(self) -> None:
    cfg = getattr(self, "koi_paths", {}) or {}
    if not str(cfg.get("koi_scene_extract_dir", "") or "").strip():
        return
    cfg.pop("koi_scene_extract_dir", None)
    self.koi_paths = cfg
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(tr("settings.paths.log.named_cleared", label=tr("settings.paths.scene_extract_dir")))


def _mod_repository_risky_location_reason(path: str | Path) -> str:
    try:
        target = Path(path).expanduser()
    except Exception:
        return ""
    if target.parent == target:
        return "drive_root"
    name = target.name.strip().lower()
    common_dirs = {
        "desktop": "desktop",
        "桌面": "desktop",  # i18n: ignore - localized Windows folder name matched as path data.
        "downloads": "downloads",
        "download": "downloads",
        "下载": "downloads",  # i18n: ignore - localized Windows folder name matched as path data.
        "documents": "documents",
        "document": "documents",
        "文档": "documents",  # i18n: ignore - localized Windows folder name matched as path data.
        "我的文档": "documents",  # i18n: ignore - localized Windows folder name matched as path data.
    }
    return common_dirs.get(name, "")


def _confirm_mod_repository_location(self, path: str | Path, label: str) -> bool:
    reason = _mod_repository_risky_location_reason(path)
    if not reason:
        return True
    reason_text = tr(f"settings.paths.risky.{reason}")
    answer = QMessageBox.question(
        self,
        tr("settings.paths.confirm_repository_title"),
        tr("settings.paths.confirm_repository", label=label, reason=reason_text, path=path),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if answer == QMessageBox.StandardButton.Yes:
        return True
    if hasattr(self, "log"):
        self.log(tr("settings.paths.log.repository_cancelled", label=label, reason=reason_text, path=path))
    return False


def choose_zipmod_index_dir(self):
    start = str(default_cache_path().parent)
    path = QFileDialog.getExistingDirectory(self, tr("settings.paths.choose_index"), start)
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
        self.log(tr("settings.paths.log.index_set", path=path))


def choose_resource_browser_cache_dir(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    current = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    start = current or str(rb_cache.default_cache_root())
    path = QFileDialog.getExistingDirectory(self, tr("settings.paths.choose_browser_cache"), start)
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    self.koi_paths["resource_browser_cache_dir"] = path
    rb_cache.configure_resource_browser_cache_dir(path)
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(tr("settings.paths.log.browser_cache_set", path=path))


def open_koi_path(self, key: str, label: str):
    path = (getattr(self, "koi_paths", {}) or {}).get(key, "")
    if not path:
        return self.open_path_in_explorer("", label)
    return self.open_path_in_explorer(path, label)


def open_zipmod_index_dir(self):
    self.open_path_in_explorer(str(default_cache_path().parent), tr("settings.paths.index"))


def open_resource_browser_cache_dir(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    path = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    if not path:
        path = str(rb_cache.default_cache_root())
    self.open_path_in_explorer(path, tr("settings.paths.browser_cache"))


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
        self.log(tr("settings.workers.log.scan", count=workers))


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
        self.log(tr("settings.workers.log.regular", count=workers))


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
        self.log(tr("settings.workers.log.scene", count=workers))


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


def commit_tool_exe(self, key: str, label: str, exe_name: str) -> None:
    line_name = "winrar_tool_line" if key == "winrar" else "sevenzip_tool_line"
    line = getattr(self, line_name, None)
    path = _manual_path_text(line)
    tool_paths = _tool_path_config(self)
    if not path:
        tool_paths.pop(key, None)
    else:
        if _manual_paths_equal(path, tool_paths.get(key)):
            _set_normalized_line_text(line, path)
            return
        detected = _detected_tool_path(self, key)
        if not tool_paths.get(key) and detected and _manual_paths_equal(path, detected):
            return
        selected = Path(path)
        if selected.name.lower() != exe_name.lower() or not selected.is_file():
            QMessageBox.warning(
                self,
                tr("settings.tools.invalid_title"),
                tr("settings.tools.choose_valid", name=exe_name),
            )
            refresh_tool_path_settings(self)
            return
        tool_paths[key] = str(selected)
        _set_normalized_line_text(line, str(selected))
    if hasattr(self, "refresh_compression_tool_paths"):
        self.refresh_compression_tool_paths()
    self.save_config()
    refresh_tool_path_settings(self)


def choose_tool_exe(self, key: str, label: str, exe_name: str):
    current = _tool_line_text(self, key)
    start = str(Path(current).parent) if current else ""
    path, _ = QFileDialog.getOpenFileName(
        self, tr("settings.tools.choose", label=label), start, f"{exe_name} ({exe_name});;{tr('common.all_files_filter')}"
    )
    if not path:
        return
    selected = Path(path)
    if selected.name.lower() != exe_name.lower() or not selected.is_file():
        QMessageBox.warning(self, tr("settings.tools.invalid_title"), tr("settings.tools.choose_valid", name=exe_name))
        if hasattr(self, "log"):
            self.log(tr("settings.tools.log.invalid", label=label, path=path))
        return
    _tool_path_config(self)[key] = str(selected)
    if hasattr(self, "refresh_compression_tool_paths"):
        self.refresh_compression_tool_paths()
    self.save_config()
    refresh_tool_path_settings(self)
    if hasattr(self, "log"):
        self.log(tr("settings.tools.log.set", label=label, path=selected))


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
        self.log(tr("settings.tools.log.auto", label=label, path=detected or ""))


def open_tool_path(self, key: str, label: str):
    path_text = _tool_line_text(self, key)
    if not path_text:
        return self.open_path_in_explorer("", label)
    path = Path(path_text)
    target = path.parent if path.is_file() else path
    return self.open_path_in_explorer(str(target), tr("settings.tools.folder", label=label))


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
                mode = tr("settings.tools.mode.manual")
                status = tr("common.available") if Path(detected).is_file() else tr("common.not_detected")
                path_text = configured
            else:
                mode = tr("settings.tools.mode.manual")
                status = tr("settings.tools.status.invalid_fallback") if detected else tr("settings.tools.status.invalid")
                path_text = f"{configured}" + (f" -> {detected}" if detected else "")
        else:
            mode = tr("settings.tools.mode.auto")
            status = tr("settings.tools.status.detected") if detected else tr("common.not_detected")
            path_text = detected or tr("common.not_set")
        lines.append(tr("settings.tools.status_line", tool=label, status=status, mode=mode, path=path_text))

    label = getattr(self, "tool_paths_status_label", None)
    if label is not None:
        label.setText("\n".join(lines))


def refresh_koi_path_settings(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    if hasattr(self, "koi_paths_status_label"):
        self._settings_path_link_targets = {}
    if hasattr(self, "koi_kk_root_line"):
        self.koi_kk_root_line.setText(cfg.get("kk_root", ""))
    if hasattr(self, "koi_kks_root_line"):
        self.koi_kks_root_line.setText(cfg.get("kks_root", ""))
    if hasattr(self, "koi_repo_line"):
        self.koi_repo_line.setText(cfg.get("mod_repository", ""))
    if hasattr(self, "koi_repo_2_line"):
        self.koi_repo_2_line.setText(cfg.get("mod_repository_2", ""))
    if hasattr(self, "koi_scene_extract_line"):
        self.koi_scene_extract_line.setText(str(cfg.get("koi_scene_extract_dir", "") or ""))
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
            game_status = tr("common.not_set")
        lines.append(tr("settings.paths.game_line", game=game_label, status=game_status))
        for key, label in (
            ("mods", "Mods"),
            ("bepinex", "BepInEx"),
            ("female", tr("settings.paths.female")),
            ("male", tr("settings.paths.male")),
            ("coordinate", tr("settings.paths.coordinate")),
            ("scene", tr("settings.paths.scene")),
        ):
            full_key = f"{game_key}_{key}"
            path = cfg.get(full_key, "")
            lines.append(
                tr(
                    "settings.paths.item_line",
                    label=label,
                    status=path_status(path),
                    path=_settings_path_link(self, path, label),
                )
            )
    for repo_key, repo_label in (
        ("mod_repository", tr("settings.paths.mod_repository")),
        ("mod_repository_2", tr("settings.paths.mod_repository_2")),
    ):
        repo = cfg.get(repo_key, "")
        if repo:
            ok, message = validate_mod_repository(repo, cfg, repository_key=repo_key)
            repo_status = path_status(repo) if ok else message
        else:
            repo_status = path_status(repo)
        lines.append(
            tr(
                "settings.paths.repository_line",
                label=repo_label,
                status=repo_status,
                path=_settings_path_link(self, repo, repo_label),
            )
        )
    index_dir = str(default_cache_path().parent)
    lines.append(
        tr(
            "settings.paths.index_line",
            status=path_status(index_dir),
            path=_settings_path_link(self, index_dir, tr("settings.paths.index")),
        )
    )
    resource_cache_dir = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    if resource_cache_dir:
        lines.append(
            tr(
                "settings.paths.cache_line",
                status=path_status(resource_cache_dir),
                path=_settings_path_link(self, resource_cache_dir, tr("settings.paths.browser_cache")),
            )
        )
    else:
        lines.append(tr("settings.paths.cache_default"))
    lines.append(
        tr("settings.paths.scan_line", count=resource_browser_scan_workers(self))
    )
    lines.append(
        tr("settings.paths.regular_workers", count=mod_check_queue_parse_workers(self), limit=calculate_regular_worker_ui_limit(detect_logical_cpu_count()))
    )
    scene_ui_limit = calculate_scene_worker_ui_limit(detect_system_memory())
    lines.append(
        tr("settings.paths.scene_workers", count=mod_check_queue_scene_parse_workers(self), limit=scene_ui_limit)
    )
    scene_extract_dir = str(cfg.get("koi_scene_extract_dir", "") or "").strip()
    lines.append(
        tr(
            "settings.paths.scene_extract",
            status=path_status(scene_extract_dir),
            path=_settings_path_link(self, scene_extract_dir, tr("settings.paths.scene_extract_dir")),
        )
    )
    if hasattr(self, "koi_paths_status_label"):
        self.koi_paths_status_label.setText(_settings_summary_html(lines))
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
