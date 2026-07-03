# 卡片浏览器模型定义：集中 ResourceBrowserEntry 和树节点角色常量。
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import Qt


# 这个类块封装资源浏览器条目，集中维护浏览器 UI 核心的状态和回调。
@dataclass
class ResourceBrowserEntry:
    path: str
    title: str
    subtitle: str
    game: str
    file_type: str
    item: object
    linked_role: str = ""
    link_note: str = ""
    coordinate_count: int = 0
    mod_count: int = 0
    missing_count: int = 0
    available_count: int = 0
    not_found_count: int = 0
    image_size: str = ""
    image_width: int = 0
    image_height: int = 0
    palette_hex: list[str] = field(default_factory=list)
    cached_resource_type: str = ""
    auto_tags: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    duplicate_group_id: str = ""
    duplicate_sha256: str = ""
    duplicate_role: str = ""


_TREE_FILTER_ROLE = Qt.ItemDataRole.UserRole + 40
_TREE_COUNT_ROLE = Qt.ItemDataRole.UserRole + 41
_TREE_KIND_ROLE = Qt.ItemDataRole.UserRole + 42
_TREE_FAVORITE_ROLE = Qt.ItemDataRole.UserRole + 43
_TREE_TEXT_COLOR_ROLE = Qt.ItemDataRole.UserRole + 44
_TREE_BG_COLOR_ROLE = Qt.ItemDataRole.UserRole + 45
