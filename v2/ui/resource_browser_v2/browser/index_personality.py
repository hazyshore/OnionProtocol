# 卡片浏览器索引人格标签：整理性格字段和显示文本。
from __future__ import annotations

from pathlib import Path

from core.koi_loader.character_data import load_character_edit_info_fast


# 这个函数块负责处理索引条目缺失personality，服务浏览器网格、侧栏或详情的当前运行路径。
def index_item_missing_personality(data: dict) -> bool:
    return (
        str(data.get("file_type", "") or "").strip().lower() == "character"
        and (
            not (str(data.get("personality_name", "") or "").strip() or str(data.get("personality", "") or "").strip())
            or data.get("personality_id") is None
        )
    )


# 这个函数块负责应用fastcharacterpersonality结果，把后台数据转换为当前 UI 状态。
def apply_fast_character_personality(data: dict, path: str | Path) -> bool:
    if not index_item_missing_personality(data):
        return False
    try:
        edit = load_character_edit_info_fast(path)
    except Exception:
        return False
    if edit.display_name and not str(data.get("name", "") or "").strip():
        data["name"] = edit.display_name
    if edit.nickname and not str(data.get("nickname", "") or "").strip():
        data["nickname"] = edit.nickname
    personality = edit.personality_name or edit.personality
    if personality:
        data["personality"] = personality
    if edit.personality_id is not None:
        data["personality_id"] = edit.personality_id
    if edit.personality_name:
        data["personality_name"] = edit.personality_name
    return not index_item_missing_personality(data)
