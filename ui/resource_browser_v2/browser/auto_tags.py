# 卡片浏览器自动标签：根据索引项生成类型、游戏和来源标签。
from __future__ import annotations

import re

from core.koi_loader.card_item_filter import CARD_RESOURCE_FILE_TYPES
from core.koi_loader.personality import personality_name as resolve_personality_name


_TYPE_TAGS = {
    "character": "角色卡",
    "coordinate": "服装卡",
    "scene": "场景卡",
}


# 这个函数块负责处理cleanpersonality标签，服务浏览器网格、侧栏或详情的当前运行路径。
def _clean_personality_tag(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    text = re.sub(r"^\s*\d+\s*[-:：]\s*", "", text).strip()
    if text in {"Unknown", "Invalid", "-"}:
        return ""
    if not re.search(r"[\u4e00-\u9fff]", text):
        return ""
    return text


# 这个函数块负责构建资源auto标签数据或控件，供后续渲染和操作复用。
def build_resource_auto_tags(item: object, *, game: str = "", file_type: str = "") -> list[str]:
    tags: list[str] = []

    game_key = str(game or getattr(item, "game", "") or "").strip().lower()
    type_key = str(file_type or getattr(item, "file_type", "") or "").strip().lower()
    if type_key not in CARD_RESOURCE_FILE_TYPES:
        return []
    if game_key in {"kk", "kks"}:
        tags.append(game_key.upper())
    type_tag = _TYPE_TAGS.get(type_key)
    if type_tag:
        tags.append(type_tag)

    if type_key == "character":
        personality = _clean_personality_tag(getattr(item, "personality_name", "") or getattr(item, "personality", ""))
        if not personality:
            try:
                personality = _clean_personality_tag(
                    resolve_personality_name(getattr(item, "personality_id", None), game=game_key)
                )
            except Exception:
                personality = ""
        if personality:
            tags.append(personality)

    clean: list[str] = []
    for tag in tags:
        text = str(tag or "").strip()
        if text and text not in clean:
            clean.append(text)
    return clean
