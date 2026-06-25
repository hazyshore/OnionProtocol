# 卡片浏览器缩略图流水线：调度缩略图请求、缓存命中和逐步回填。
from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from typing import TypeVar

from PySide6.QtGui import QPixmap


TCard = TypeVar("TCard")


# 这个函数块负责处理缓存缩略图Pixmap，服务浏览器网格、侧栏或详情的当前运行路径。
def cached_thumb_pixmap(cache: dict[str, QPixmap], key: str) -> QPixmap | None:
    pix = cache.get(str(key or ""))
    if isinstance(pix, QPixmap) and pix.isNull():
        cache.pop(str(key or ""), None)
        return None
    return pix if isinstance(pix, QPixmap) else None


# 这个函数块负责记住缩略图Pixmap状态，供后续恢复和最近路径使用。
def remember_thumb_pixmap(cache: dict[str, QPixmap], key: str, pix: QPixmap, *, limit: int = 700, prune_count: int = 100) -> None:
    if not key or pix.isNull():
        return
    cache[str(key)] = pix
    if len(cache) > max(1, int(limit)):
        for old_key in list(cache.keys())[: max(1, int(prune_count))]:
            cache.pop(old_key, None)


# 这个函数块负责处理rebuild缩略图队列，服务浏览器网格、侧栏或详情的当前运行路径。
def rebuild_thumbnail_queue(
    existing_queue: Iterable[TCard],
    cards: Iterable[TCard],
    *,
    live_cards: Iterable[TCard],
    cache_key: Callable[[TCard], str],
    parent_alive: Callable[[TCard], bool],
) -> tuple[deque[TCard], set[str], int]:
    live_ids = {id(card) for card in live_cards}
    queue: deque[TCard] = deque(
        card
        for card in existing_queue
        if id(card) in live_ids and parent_alive(card)
    )
    queued_keys = {
        cache_key(card)
        for card in queue
        if id(card) in live_ids and parent_alive(card)
    }
    added = 0
    for card in cards:
        if not parent_alive(card):
            continue
        key = cache_key(card)
        if key in queued_keys:
            continue
        queue.append(card)
        queued_keys.add(key)
        added += 1
    return queue, queued_keys, added
