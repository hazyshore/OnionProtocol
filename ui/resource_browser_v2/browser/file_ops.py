from __future__ import annotations

from ui.resource_browser_v2.browser.card_file_ops import ResourceBrowserCardFileOpsMixin
from ui.resource_browser_v2.browser.file_index_ops import ResourceBrowserFileIndexOpsMixin
from ui.resource_browser_v2.browser.folder_ops import ResourceBrowserFolderOpsMixin


class ResourceBrowserFileOpsMixin(
    ResourceBrowserCardFileOpsMixin,
    ResourceBrowserFileIndexOpsMixin,
    ResourceBrowserFolderOpsMixin,
):
    pass


__all__ = ["ResourceBrowserFileOpsMixin"]
