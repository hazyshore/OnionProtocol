from __future__ import annotations

from typing import Any


CARD_RESOURCE_FILE_TYPES = frozenset({"character", "coordinate", "scene"})
ORDINARY_PNG_LABELS = frozenset({"普通 PNG", "\u93c5\ue1c0\u20ac?PNG"})


def item_value(item: object, key: str, default: Any = "") -> Any:
    if item is None:
        return default
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def item_status_text(item: object) -> str:
    return str(item_value(item, "status", "") or item_value(item, "label", "") or "")


def item_file_type(item: object) -> str:
    return str(item_value(item, "file_type", "") or "").strip().lower()


def item_is_card_resource(item: object) -> bool:
    """Return True for entries that belong in the card/resource browser.

    Older index rows may not have an explicit ``is_card`` field, so a known
    card file_type is accepted unless the row explicitly says ``is_card=False``.
    """

    if item_file_type(item) not in CARD_RESOURCE_FILE_TYPES:
        return False
    is_card = item_value(item, "is_card", None)
    if is_card is False:
        return False
    return True


def item_is_ordinary_png(item: object) -> bool:
    return (
        bool(item_value(item, "is_png", False))
        and not bool(item_value(item, "is_card", False))
        and item_status_text(item) in ORDINARY_PNG_LABELS
    )


def item_is_non_card_png(item: object) -> bool:
    return bool(item_value(item, "is_png", False)) and not bool(item_value(item, "is_card", False))


def item_should_show_in_card_browser(item: object) -> bool:
    return item_is_card_resource(item)
