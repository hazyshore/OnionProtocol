from __future__ import annotations

from ui.resource_browser_v2.browser.tag_detail import ResourceBrowserTagDetailMixin
from ui.resource_browser_v2.browser.tag_manager import ResourceBrowserTagManagerMixin
from ui.resource_browser_v2.browser.tag_metadata import ResourceBrowserTagMetadataMixin


class ResourceBrowserTagMixin(
    ResourceBrowserTagManagerMixin,
    ResourceBrowserTagDetailMixin,
    ResourceBrowserTagMetadataMixin,
):
    pass


__all__ = ["ResourceBrowserTagMixin"]
