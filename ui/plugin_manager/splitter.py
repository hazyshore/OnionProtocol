from __future__ import annotations

from PySide6.QtWidgets import QSplitter


def configure_plugin_splitter(splitter: QSplitter) -> None:
    """Keep a generous resize hit area without painting a divider line."""
    splitter.setObjectName("PluginManagerSplitter")
    splitter.setHandleWidth(8)
    splitter.setStyleSheet("""
        QSplitter#PluginManagerSplitter::handle:horizontal,
        QSplitter#PluginManagerSplitter::handle:horizontal:hover,
        QSplitter#PluginManagerSplitter::handle:horizontal:pressed {
            background: transparent;
            border: none;
        }
    """)
