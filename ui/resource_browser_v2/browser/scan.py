from __future__ import annotations

from ui.resource_browser_v2.browser.scan_folder import ResourceBrowserScanFolderMixin
from ui.resource_browser_v2.browser.scan_initial import ResourceBrowserInitialLoadMixin
from ui.resource_browser_v2.browser.scan_stream import ResourceBrowserScanStreamMixin


class ResourceBrowserScanMixin(
    ResourceBrowserInitialLoadMixin,
    ResourceBrowserScanFolderMixin,
    ResourceBrowserScanStreamMixin,
):
    pass


__all__ = ["ResourceBrowserScanMixin"]
