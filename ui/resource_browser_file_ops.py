from __future__ import annotations

from ui.resource_browser_card_file_ops import ResourceBrowserCardFileOpsMixin
from ui.resource_browser_file_index_ops import ResourceBrowserFileIndexOpsMixin
from ui.resource_browser_folder_ops import ResourceBrowserFolderOpsMixin


class ResourceBrowserFileOpsMixin(
    ResourceBrowserCardFileOpsMixin,
    ResourceBrowserFileIndexOpsMixin,
    ResourceBrowserFolderOpsMixin,
):
    pass


__all__ = ["ResourceBrowserFileOpsMixin"]
