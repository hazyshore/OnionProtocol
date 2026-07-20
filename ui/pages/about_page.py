from html import escape
from importlib import metadata

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app.icon_resources import icon_exists, icon_file_path
from app.version import APP_RELEASE_DATE, APP_RELEASE_CHANNEL, APP_VERSION_DISPLAY, app_title_with_version, release_channel_label
from core.update_checker import (
    UPDATE_STATUS_AVAILABLE,
    UPDATE_STATUS_DISABLED,
    UPDATE_STATUS_ERROR,
    UPDATE_STATUS_UNCONFIGURED,
    UPDATE_STATUS_UP_TO_DATE,
    update_notes_text,
)
from ui.themes import theme_color


DEVELOPER_CREDITS = [
    {
        "name": "朦胧の彼岸",
        "role": "开发者",
        "url": "https://space.bilibili.com/58672844",
    },
]

SPECIAL_THANKS = [
    {
        "name": "内部测试伙伴：KTCCOOOOO",
        "role": "优化建议、功能构想与内测反馈",
        "url": "",
    },
    {
        "name": "【哈基🧊 】",
        "role": "提供签到助手源码",
        "url": "",
    },
]

AFDIAN_SPONSOR_URL = "https://www.ifdian.net/a/hazyshore"
KOFI_SPONSOR_URL = "https://ko-fi.com/hazyshore"
AFDIAN_CLAIM_URL = "https://mod.hazyshore.com/afdian/claim"
KOFI_CLAIM_URL = "https://mod.hazyshore.com/kofi/claim"
QQ_GROUP_URL = (
    "https://qm.qq.com/cgi-bin/qm/qr?"
    "k=KPzBbAVoMOy1HMuLOANEadpnD1evW9J5"
    "&jump_from=webapi"
    "&authKey=ptXjvx4SvmUipcx615O7gLBNPYdutoatFzDg4Aa/anyUYup7kp03os63OY8QqX1x"
)


def _package_status(name: str) -> str:
    try:
        version = metadata.version(name)
        return f"已安装 · {version}"
    except Exception:
        return "未安装"


def _credit_name_html(item: dict[str, str], link_color: str | None = None) -> str:
    name = escape(item.get("name", ""))
    url = escape(item.get("url", ""), quote=True)
    if url:
        style = "text-decoration: none;"
        if link_color:
            style += f" color: {escape(str(link_color), quote=True)};"
        return f'<a style="{style}" href="{url}">{name}</a>'
    return name


def _about_more_html(link_color: str | None = None) -> str:
    link_style = "text-decoration: none;"
    if link_color:
        link_style += f" color: {escape(str(link_color), quote=True)};"
    return (
        "内测版本 禁止外传分享<br>"
        f"Release: {APP_RELEASE_DATE}<br>"
        f"©2026 {_credit_name_html(DEVELOPER_CREDITS[0], link_color)}<br>"
        f'<a style="{link_style}" target="_blank" href="{escape(QQ_GROUP_URL, quote=True)}">加入QQ群</a>'
    )


def _is_cyberpunk_theme(theme) -> bool:
    return str(getattr(theme, "name", "") or "").strip().casefold() == "cyberpunk 2077"


def _hex_luminance(color: str) -> float:
    text = str(color or "").strip().lstrip("#")
    if len(text) not in {6, 8}:
        return 0.0
    try:
        r = int(text[0:2], 16) / 255.0
        g = int(text[2:4], 16) / 255.0
        b = int(text[4:6], 16) / 255.0
    except ValueError:
        return 0.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _theme_is_light(theme) -> bool:
    return _hex_luminance(theme_color(theme, "panel_bg")) > 0.58


def _afd_logo_path(theme, icons_dir: str = "") -> str:
    file_name = "afd-logo-light.png" if _theme_is_light(theme) else "afd-logo-dark.png"
    return icon_file_path(file_name, icons_dir)


def refresh_about_theme_local_styles(window) -> None:
    theme = getattr(window, "current_theme", None)
    link_color = theme_color(theme, "accent") if _is_cyberpunk_theme(theme) else None

    about_more = getattr(window, "about_more_label", None)
    if about_more is not None:
        about_more.setText(_about_more_html(link_color))

    developer_name = getattr(window, "about_developer_name_label", None)
    if developer_name is not None:
        developer_name.setText(_credit_name_html(DEVELOPER_CREDITS[0], link_color))

    sponsor_logo = getattr(window, "about_sponsor_logo_label", None)
    if sponsor_logo is not None:
        logo_path = _afd_logo_path(theme, getattr(window, "icons_dir", ""))
        if icon_exists(logo_path):
            pixmap = QPixmap(logo_path).scaled(
                330,
                60,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            sponsor_logo.setPixmap(pixmap)
            sponsor_logo.setText("")
        else:
            sponsor_logo.setPixmap(QPixmap())
            sponsor_logo.setText("爱发电")


def _disable_theme_text_glow(label: QLabel) -> QLabel:
    label.setProperty("_theme_no_text_glow", True)
    return label


def _round_avatar_pixmap(path: str, size: int) -> QPixmap:
    source = QPixmap(path)
    if source.isNull():
        return QPixmap()

    scaled = source.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    offset_x = max(0, (scaled.width() - size) // 2)
    offset_y = max(0, (scaled.height() - size) // 2)

    avatar = QPixmap(size, size)
    avatar.fill(Qt.GlobalColor.transparent)

    painter = QPainter(avatar)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addEllipse(0, 0, size, size)
        painter.setClipPath(clip)
        painter.drawPixmap(-offset_x, -offset_y, scaled)
        painter.setClipping(False)
        painter.setPen(QColor("#ffffff"))
        painter.drawEllipse(1, 1, size - 2, size - 2)
    finally:
        painter.end()
    return avatar


def _add_credit_section(layout, title: str, items: list[dict[str, str]]):
    title_label = QLabel(title)
    title_label.setObjectName("SettingsTitle")
    title_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
    layout.addWidget(title_label)

    for item in items:
        row = QFrame()
        row.setObjectName("ToolStatusRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(10)

        name_label = QLabel(_credit_name_html(item))
        name_label.setObjectName("ToolNameLabel")
        name_label.setTextFormat(Qt.TextFormat.RichText)
        name_label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        name_label.setOpenExternalLinks(True)
        name_label.setMinimumWidth(150)

        role_label = QLabel(item.get("role", ""))
        role_label.setObjectName("ToolDetailLabel")
        _disable_theme_text_glow(role_label)
        role_label.setWordWrap(True)

        row_layout.addWidget(name_label)
        row_layout.addWidget(role_label, 1)
        layout.addWidget(row)


def _open_external_page(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


def refresh_about_update_status(window, *, checking: bool = False) -> None:
    status_label = getattr(window, "about_update_status_label", None)
    detail_label = getattr(window, "about_update_detail_label", None)
    check_button = getattr(window, "about_update_check_button", None)
    download_button = getattr(window, "about_update_download_button", None)
    skip_button = getattr(window, "about_update_skip_button", None)
    if status_label is None or detail_label is None:
        return

    result = getattr(window, "update_check_result", None)
    config = getattr(window, "update_check_config", {}) or {}
    skipped_version = str(config.get("skipped_version") or "").strip()

    state_name = "ToolStatusOk"
    status_text = "当前版本"
    detail_text = f"{APP_VERSION_DISPLAY} · {release_channel_label(APP_RELEASE_CHANNEL)}"
    has_download = False
    can_skip = False

    if checking:
        state_name = "ToolStatusWarn"
        status_text = "正在检查"
        detail_text = "正在连接更新清单..."
    elif result is None:
        detail_text = "启动后会自动静默检查，也可以手动检查。"
    elif result.status == UPDATE_STATUS_DISABLED:
        state_name = "ToolStatusWarn"
        status_text = "已关闭"
        detail_text = "配置中已关闭自动更新检查。"
    elif result.status == UPDATE_STATUS_UNCONFIGURED:
        state_name = "ToolStatusWarn"
        status_text = "未配置更新源"
        detail_text = "在配置文件 update_check.manifest_url 填入 latest-alpha.json 地址后即可检查。"
    elif result.status == UPDATE_STATUS_ERROR:
        state_name = "ToolStatusWarn"
        status_text = "检查失败"
        detail_text = result.error or "暂时无法检查更新。"
    elif result.status == UPDATE_STATUS_UP_TO_DATE:
        state_name = "ToolStatusOk"
        status_text = "已是最新"
        detail_text = f"当前 {APP_VERSION_DISPLAY}，通道 {release_channel_label(result.channel)}。"
    elif result.status == UPDATE_STATUS_AVAILABLE and result.manifest:
        manifest = result.manifest
        ignored = skipped_version and skipped_version == manifest.version and not manifest.mandatory
        state_name = "ToolStatusWarn" if not ignored else "ToolStatusOk"
        status_text = f"发现新版 {manifest.shown_version}"
        if ignored:
            status_text = f"已忽略 {manifest.shown_version}"
        parts = []
        if manifest.title:
            parts.append(manifest.title)
        if manifest.release_date:
            parts.append(f"发布日期：{manifest.release_date}")
        if manifest.mandatory:
            parts.append("这是必要更新。")
        notes = update_notes_text(manifest, limit=4)
        if notes:
            parts.append(notes)
        if manifest.sha256:
            parts.append(f"SHA256：{manifest.sha256}")
        if ignored:
            parts.append("已设置为不再提醒这个版本，手动检查仍会显示。")
        detail_text = "\n".join(parts) if parts else f"当前 {APP_VERSION_DISPLAY}，最新 {manifest.shown_version}。"
        has_download = bool(manifest.action_url)
        can_skip = bool(not manifest.mandatory)

    status_label.setText(status_text)
    status_label.setObjectName(state_name)
    status_label.setProperty(
        "aboutToolStatusGlowToken",
        {"ToolStatusOk": "success", "ToolStatusWarn": "warning", "ToolStatusMissing": "danger"}.get(state_name, "report_text"),
    )
    status_label.style().unpolish(status_label)
    status_label.style().polish(status_label)
    status_label.update()
    detail_label.setText(detail_text)

    if check_button is not None:
        check_button.setEnabled(not checking)
        check_button.setText("检查中..." if checking else "检查更新")
    if download_button is not None:
        download_button.setVisible(has_download and not checking)
    if skip_button is not None:
        skip_button.setVisible(can_skip and not checking and result is not None and result.has_update)


def setup_about_page(window):
    self = window
    self.tab_about.setObjectName("AboutPage")
    page_layout = QVBoxLayout(self.tab_about)
    page_layout.setContentsMargins(0, 0, 0, 0)
    page_layout.setSpacing(0)

    self.about_scroll_area = QScrollArea()
    self.about_scroll_area.setObjectName("AboutScrollArea")
    self.about_scroll_area.setWidgetResizable(True)
    self.about_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
    self.about_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    self.about_scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    self.about_scroll_area.viewport().setObjectName("AboutScrollViewport")
    self.about_scroll_area.viewport().setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    about_content = QWidget()
    about_content.setObjectName("AboutScrollContent")
    about_content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    layout = QVBoxLayout(about_content)
    layout.setContentsMargins(0, 0, 14, 0)
    layout.setSpacing(8)
    self.about_scroll_area.setWidget(about_content)
    page_layout.addWidget(self.about_scroll_area)

    group_tools, tools_layout = self.create_card("压缩工具状态", "KoiSharePanel")
    _apply_about_card_layout(tools_layout)
    group_tools.setSizePolicy(group_tools.sizePolicy().horizontalPolicy(), group_tools.sizePolicy().verticalPolicy())

    def add_tool_status(info):
        row = QFrame()
        row.setObjectName("ToolStatusRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(10)

        name_label = QLabel(info.name if info else "未知工具")
        name_label.setObjectName("ToolNameLabel")
        name_label.setProperty("aboutToolStatusGlow", True)
        name_label.setProperty("aboutToolStatusGlowToken", "report_text")
        name_label.setMinimumWidth(72)

        if not info or not info.found:
            status_text = "未检测到"
            detail_text = "功能受限，请安装后重启软件。"
            state_name = "ToolStatusMissing"
        else:
            version_text = info.version if info.version else "无法读取"
            if info.status == "ok":
                status_text = f"版本 {version_text} · 正常"
                detail_text = f"路径：{info.path}"
                state_name = "ToolStatusOk"
            else:
                status_text = f"版本 {version_text} · 建议更新"
                detail_text = f"{info.detail}\n路径：{info.path}"
                state_name = "ToolStatusWarn"

        status_label = QLabel(status_text)
        status_label.setObjectName(state_name)
        status_label.setProperty("aboutToolStatusGlow", True)
        status_label.setProperty(
            "aboutToolStatusGlowToken",
            {"ToolStatusOk": "success", "ToolStatusWarn": "warning", "ToolStatusMissing": "danger"}.get(state_name, "report_text"),
        )
        status_label.setMinimumWidth(160)

        detail_label = QLabel(detail_text)
        detail_label.setObjectName("ToolDetailLabel")
        detail_label.setProperty("aboutToolDetail", True)
        _disable_theme_text_glow(detail_label)
        detail_label.setWordWrap(True)

        row_layout.addWidget(name_label)
        row_layout.addWidget(status_label)
        row_layout.addWidget(detail_label, 1)
        tools_layout.addWidget(row)

    add_tool_status(getattr(self, "winrar_version_info", None))
    add_tool_status(getattr(self, "sz_version_info", None))

    hint = QLabel("提示：旧版压缩工具可能导致修复、分卷或加密包处理异常。建议只从官方站点下载更新。")
    hint.setObjectName("ToolHintLabel")
    _disable_theme_text_glow(hint)
    hint.setWordWrap(True)
    tools_layout.addWidget(hint)
    layout.addWidget(group_tools)

    group_update, update_layout = self.create_card("软件更新", "KoiSharePanel")
    _apply_about_card_layout(update_layout)

    update_row = QFrame()
    update_row.setObjectName("ToolStatusRow")
    update_row_layout = QHBoxLayout(update_row)
    update_row_layout.setContentsMargins(0, 0, 0, 0)
    update_row_layout.setSpacing(10)

    update_name = QLabel("当前软件")
    update_name.setObjectName("ToolNameLabel")
    update_name.setProperty("aboutToolStatusGlow", True)
    update_name.setProperty("aboutToolStatusGlowToken", "report_text")
    update_name.setMinimumWidth(72)

    update_status = QLabel("当前版本")
    update_status.setObjectName("ToolStatusOk")
    update_status.setProperty("aboutToolStatusGlow", True)
    update_status.setProperty("aboutToolStatusGlowToken", "success")
    update_status.setMinimumWidth(160)
    self.about_update_status_label = update_status

    update_detail = QLabel("")
    update_detail.setObjectName("ToolDetailLabel")
    update_detail.setProperty("aboutToolDetail", True)
    _disable_theme_text_glow(update_detail)
    update_detail.setWordWrap(True)
    self.about_update_detail_label = update_detail

    update_row_layout.addWidget(update_name)
    update_row_layout.addWidget(update_status)
    update_row_layout.addWidget(update_detail, 1)
    update_layout.addWidget(update_row)

    update_buttons = QHBoxLayout()
    update_buttons.setContentsMargins(0, 0, 0, 0)
    update_buttons.setSpacing(8)
    update_buttons.addStretch(1)

    check_button = QPushButton("检查更新")
    check_button.setObjectName("PrimaryActionButton")
    check_button.setFixedHeight(30)
    check_button.clicked.connect(lambda: self.start_update_check(silent=False))
    self.about_update_check_button = check_button

    download_button = QPushButton("打开下载")
    download_button.setObjectName("PrimaryActionButton")
    download_button.setFixedHeight(30)
    download_button.clicked.connect(self.open_update_download_page)
    download_button.hide()
    self.about_update_download_button = download_button

    skip_button = QPushButton("忽略此版本")
    skip_button.setObjectName("SecondaryActionButton")
    skip_button.setFixedHeight(30)
    skip_button.clicked.connect(self.skip_current_update_version)
    skip_button.hide()
    self.about_update_skip_button = skip_button

    update_buttons.addWidget(skip_button)
    update_buttons.addWidget(download_button)
    update_buttons.addWidget(check_button)
    update_layout.addLayout(update_buttons)
    layout.addWidget(group_update)
    refresh_about_update_status(self)

    group_sponsor, sponsor_layout = self.create_card("支持项目", "KoiSharePanel")
    _apply_about_card_layout(sponsor_layout)
    sponsor_layout.setContentsMargins(18, 10, 18, 10)
    sponsor_layout.setSpacing(4)
    sponsor_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    sponsor_body = QFrame()
    sponsor_body.setObjectName("ToolStatusRow")
    sponsor_body_layout = QHBoxLayout(sponsor_body)
    sponsor_body_layout.setContentsMargins(0, 0, 0, 0)
    sponsor_body_layout.setSpacing(16)

    sponsor_channels_panel = QFrame()
    sponsor_channels_panel.setObjectName("ToolStatusRow")
    sponsor_channels_layout = QVBoxLayout(sponsor_channels_panel)
    sponsor_channels_layout.setContentsMargins(0, 0, 0, 0)
    sponsor_channels_layout.setSpacing(0)

    sponsor_logo = QLabel("爱发电")
    sponsor_logo.setObjectName("AboutSponsorLogo")
    sponsor_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
    sponsor_logo.setMinimumWidth(380)
    sponsor_logo.setFixedHeight(68)
    self.about_sponsor_logo_label = sponsor_logo

    kofi_label = QLabel("Ko-fi（海外）")
    kofi_label.setObjectName("SettingsTitle")
    kofi_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    kofi_label.setFixedHeight(26)

    sponsor_channels_layout.addWidget(sponsor_logo)
    sponsor_channels_layout.addWidget(kofi_label)

    sponsor_text_panel = QFrame()
    sponsor_text_panel.setObjectName("ToolStatusRow")
    sponsor_text_layout = QVBoxLayout(sponsor_text_panel)
    sponsor_text_layout.setContentsMargins(0, 0, 0, 0)
    sponsor_text_layout.setSpacing(4)

    sponsor_title = QLabel("支持 OnionProtocol 云端 Mod 补全服务")
    sponsor_title.setObjectName("SettingsTitle")
    sponsor_title.setAlignment(Qt.AlignmentFlag.AlignLeft)

    sponsor_desc = QLabel(
        "用于补全 KK/KKS 角色卡缺失的 Mod。订阅费用将用于云端存储、下载流量、"
        "索引维护和后续功能开发。会员可获得更高下载额度；云端资源库不保证包含所有缺失 Mod。"
    )
    sponsor_desc.setObjectName("ToolDetailLabel")
    sponsor_desc.setProperty("aboutToolDetail", True)
    _disable_theme_text_glow(sponsor_desc)
    sponsor_desc.setWordWrap(True)

    sponsor_buttons = QHBoxLayout()
    sponsor_buttons.setContentsMargins(0, 0, 0, 0)
    sponsor_buttons.setSpacing(8)
    sponsor_buttons.addStretch(1)

    afdian_button = QPushButton("爱发电订阅")
    afdian_button.setObjectName("PrimaryActionButton")
    afdian_button.clicked.connect(
        lambda: _open_external_page(AFDIAN_SPONSOR_URL)
    )

    kofi_button = QPushButton("Ko-fi Subscribe")
    kofi_button.setObjectName("PrimaryActionButton")
    kofi_button.clicked.connect(lambda: _open_external_page(KOFI_SPONSOR_URL))

    afdian_claim_button = QPushButton("爱发电领取")
    afdian_claim_button.setObjectName("SettingsPathButton")
    afdian_claim_button.clicked.connect(lambda: _open_external_page(AFDIAN_CLAIM_URL))

    kofi_claim_button = QPushButton("Ko-fi Claim")
    kofi_claim_button.setObjectName("SettingsPathButton")
    kofi_claim_button.clicked.connect(lambda: _open_external_page(KOFI_CLAIM_URL))

    for button in (afdian_button, kofi_button, afdian_claim_button, kofi_claim_button):
        button.setFixedHeight(30)
        sponsor_buttons.addWidget(button)

    sponsor_text_layout.addWidget(sponsor_title)
    sponsor_text_layout.addWidget(sponsor_desc)
    sponsor_text_layout.addLayout(sponsor_buttons)

    sponsor_body_layout.addWidget(sponsor_channels_panel)
    sponsor_body_layout.addWidget(sponsor_text_panel, 1)
    sponsor_layout.addWidget(sponsor_body)
    layout.addWidget(group_sponsor)

    group_credits, credits_layout = self.create_card("开发者与特别感谢", "KoiSharePanel")
    _apply_about_card_layout(credits_layout)
    credits_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    credits_body = QFrame()
    credits_body.setObjectName("ToolStatusRow")
    credits_body_layout = QHBoxLayout(credits_body)
    credits_body_layout.setContentsMargins(0, 2, 0, 0)
    credits_body_layout.setSpacing(22)

    profile_panel = QFrame()
    profile_panel.setObjectName("ToolStatusRow")
    profile_layout = QVBoxLayout(profile_panel)
    profile_layout.setContentsMargins(0, 0, 0, 0)
    profile_layout.setSpacing(5)

    developer_avatar = QLabel()
    developer_avatar.setObjectName("AboutAppIcon")
    developer_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
    developer_avatar.setFixedHeight(76)
    developer_avatar_path = icon_file_path("developer_avatar.png", getattr(self, "icons_dir", ""))
    if icon_exists(developer_avatar_path):
        developer_avatar.setPixmap(_round_avatar_pixmap(developer_avatar_path, 72))
    elif icon_exists(self.icon_path):
        developer_avatar.setPixmap(_round_avatar_pixmap(self.icon_path, 72))
    else:
        developer_avatar.setText("OP")

    developer_name = QLabel(_credit_name_html(DEVELOPER_CREDITS[0]))
    developer_name.setObjectName("SettingsTitle")
    developer_name.setTextFormat(Qt.TextFormat.RichText)
    developer_name.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
    developer_name.setOpenExternalLinks(True)
    developer_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.about_developer_name_label = developer_name

    developer_role = QLabel(DEVELOPER_CREDITS[0].get("role", ""))
    developer_role.setObjectName("SettingsText")
    developer_role.setProperty("aboutCreditRole", True)
    developer_role.setWordWrap(True)
    developer_role.setAlignment(Qt.AlignmentFlag.AlignCenter)

    profile_layout.addWidget(developer_avatar)
    profile_layout.addWidget(developer_name)
    profile_layout.addWidget(developer_role)
    profile_layout.addStretch(1)

    divider = QFrame()
    divider.setObjectName("AboutDivider")
    divider.setFrameShape(QFrame.Shape.VLine)
    divider.setFrameShadow(QFrame.Shadow.Plain)

    thanks_panel = QFrame()
    thanks_panel.setObjectName("ToolStatusRow")
    thanks_layout = QVBoxLayout(thanks_panel)
    thanks_layout.setContentsMargins(0, 0, 0, 0)
    thanks_layout.setSpacing(6)
    _add_credit_section(thanks_layout, "特别感谢", SPECIAL_THANKS)
    thanks_layout.addStretch(1)

    credits_body_layout.addWidget(profile_panel, 5)
    credits_body_layout.addWidget(divider)
    credits_body_layout.addWidget(thanks_panel, 4)
    credits_layout.addWidget(credits_body)
    layout.addWidget(group_credits)

    group_about, about_layout = self.create_card("关于", "KoiSharePanel")
    _apply_about_card_layout(about_layout)
    about_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    about_icon = QLabel()
    about_icon.setObjectName("AboutAppIcon")
    about_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
    about_icon.setFixedHeight(56)
    if icon_exists(self.icon_path):
        icon_pixmap = QPixmap(self.icon_path).scaled(
            52, 52,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        about_icon.setPixmap(icon_pixmap)
    else:
        about_icon.setText("OP")

    about_title = QLabel(app_title_with_version())
    about_title.setObjectName("SettingsTitle")
    about_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

    about_desc = QLabel("内部测试版解压缩/恋活集成工具箱")
    about_desc.setObjectName("SettingsText")
    about_desc.setProperty("aboutInfoText", True)
    about_desc.setWordWrap(True)
    about_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)

    about_more = QLabel(_about_more_html())
    about_more.setObjectName("SettingsText")
    about_more.setProperty("aboutInfoText", True)
    about_more.setTextFormat(Qt.TextFormat.RichText)
    about_more.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
    about_more.setOpenExternalLinks(True)
    about_more.setWordWrap(True)
    about_more.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.about_more_label = about_more

    about_layout.addWidget(about_icon)
    about_layout.addWidget(about_title)
    about_layout.addWidget(about_desc)
    about_layout.addWidget(about_more)
    layout.addWidget(group_about)

    layout.addStretch(1)
    refresh_about_theme_local_styles(self)


def _apply_about_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(7)
