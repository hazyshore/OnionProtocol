# 卡片浏览器文件操作 mixin：连接 UI 命令、确认对话框和后台 worker。
from __future__ import annotations

from ui.resource_browser_v2.browser.card_file_ops import ResourceBrowserCardFileOpsMixin
from ui.resource_browser_v2.browser.file_index_ops import ResourceBrowserFileIndexOpsMixin
from ui.resource_browser_v2.browser.folder_ops import ResourceBrowserFolderOpsMixin


# 这个类块封装资源浏览器文件OpsMixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserFileOpsMixin(
    ResourceBrowserCardFileOpsMixin,
    ResourceBrowserFileIndexOpsMixin,
    ResourceBrowserFolderOpsMixin,
):
    pass


__all__ = ["ResourceBrowserFileOpsMixin"]
