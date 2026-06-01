import os
from importlib import metadata

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from app.icon_resources import icon_exists


def _package_status(name: str) -> str:
    try:
        version = metadata.version(name)
        return f"已安装 · {version}"
    except Exception:
        return "未安装"


def setup_about_page(window):
    self = window
    layout = QVBoxLayout(self.tab_about)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    group_tools, tools_layout = self.create_card("压缩工具状态", "ToolStatusCard")
    group_tools.setSizePolicy(group_tools.sizePolicy().horizontalPolicy(), group_tools.sizePolicy().verticalPolicy())

    def add_tool_status(info):
        row = QFrame()
        row.setObjectName("ToolStatusRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(10)

        name_label = QLabel(info.name if info else "未知工具")
        name_label.setObjectName("ToolNameLabel")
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
        status_label.setMinimumWidth(160)

        detail_label = QLabel(detail_text)
        detail_label.setObjectName("ToolDetailLabel")
        detail_label.setWordWrap(True)

        row_layout.addWidget(name_label)
        row_layout.addWidget(status_label)
        row_layout.addWidget(detail_label, 1)
        tools_layout.addWidget(row)

    add_tool_status(getattr(self, "winrar_version_info", None))
    add_tool_status(getattr(self, "sz_version_info", None))

    hint = QLabel("提示：旧版压缩工具可能导致修复、分卷或加密包处理异常。建议只从官方站点下载更新。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    tools_layout.addWidget(hint)
    layout.addWidget(group_tools)

    group_about, about_layout = self.create_card("关于", "SettingsCard")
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

    about_title = QLabel("洋葱协议(Onion Protocol) V2.0.1 Alpha")
    about_title.setObjectName("SettingsTitle")
    about_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

    about_desc = QLabel("内部测试版解压缩/恋活集成工具箱")
    about_desc.setObjectName("SettingsText")
    about_desc.setWordWrap(True)
    about_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)

    about_more = QLabel('省时间神器 禁止外传分享<br>Release: 2026/05/30<br>©2026 <a style="color: #ffffff; text-decoration: none;" href="https://space.bilibili.com/58672844">朦胧の彼岸</a>')
    about_more.setObjectName("SettingsText")
    about_more.setTextFormat(Qt.TextFormat.RichText)
    about_more.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
    about_more.setOpenExternalLinks(True)
    about_more.setWordWrap(True)
    about_more.setAlignment(Qt.AlignmentFlag.AlignCenter)

    about_layout.addWidget(about_icon)
    about_layout.addWidget(about_title)
    about_layout.addWidget(about_desc)
    about_layout.addWidget(about_more)
    layout.addWidget(group_about)
    layout.addStretch(1)
