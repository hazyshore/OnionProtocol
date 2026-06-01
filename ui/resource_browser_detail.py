from __future__ import annotations

from ui.resource_browser_detail_rename import ResourceBrowserDetailRenameMixin
from ui.resource_browser_detail_view import ResourceBrowserDetailViewMixin


class ResourceBrowserDetailMixin(
    ResourceBrowserDetailViewMixin,
    ResourceBrowserDetailRenameMixin,
):
    pass


__all__ = ["ResourceBrowserDetailMixin"]
