from __future__ import annotations

from ui.resource_browser_v2.window import ResourceBrowserWindow, open_resource_browser_window

# Keep the legacy import surface stable while the browser implementation lives in v2.
__all__ = ["ResourceBrowserWindow", "open_resource_browser_window"]
