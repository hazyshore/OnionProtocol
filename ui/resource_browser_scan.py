from __future__ import annotations

from ui.resource_browser_scan_folder import ResourceBrowserScanFolderMixin
from ui.resource_browser_scan_initial import ResourceBrowserInitialLoadMixin
from ui.resource_browser_scan_stream import ResourceBrowserScanStreamMixin


class ResourceBrowserScanMixin(
    ResourceBrowserInitialLoadMixin,
    ResourceBrowserScanFolderMixin,
    ResourceBrowserScanStreamMixin,
):
    pass


__all__ = ["ResourceBrowserScanMixin"]
