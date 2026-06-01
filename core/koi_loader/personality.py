from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional


@dataclass(frozen=True)
class PersonalityOption:
    id: int
    name: str
    game: str = "kk"
    story_only: bool = False

    @property
    def display(self) -> str:
        suffix = " · 剧情专用" if self.story_only else ""
        return f"{self.id:02d} - {self.name}{suffix}"


# Personality names copied from KKManager 1.10 source:
# KKManager.Core/Data/Cards/KK/KoiCard.cs and KKS/KoiSunCard.cs.
KK_PERSONALITY_NAMES: tuple[str, ...] = (
    "性感",
    "贵族气质",
    "高傲",
    "后辈系",
    "难以捉摸",
    "电波系",
    "淑女",
    "男孩子气",
    "天真无邪",
    "单纯",
    "中二病",
    "母性特质",
    "御姐",
    "时尚达人",
    "不良少女",
    "野性的",
    "高冷的",
    "乖僻的",
    "不幸少女",
    "文艺少女",
    "内向胆怯",
    "传统女主角",
    "追星族",
    "宅女",
    "病娇",
    "懒散的",
    "沉默寡言",
    "固执的",
    "说话老气",
    "理性的",
    "随和的",
    "好胜的",
    "诚实的",
    "娇艳的",
    "海归少女",
    "爱好方言",
    "抖S",
    "无感情的",
    "一丝不苟",
)

KKS_PERSONALITY_NAMES: tuple[str, ...] = KK_PERSONALITY_NAMES + ("海岛少女",)

STORY_ONLY_IDS: tuple[int, ...] = tuple(range(80, 87))


def game_label(game: str | None = None, header: str | None = None) -> str:
    key = normalize_game_key(game=game, header=header)
    return "KKS / Koikatsu Sunshine" if key == "kks" else "KK / Koikatu"


def personality_id_range(game: str | None = None, header: str | None = None, *, include_story_only: bool = True) -> set[int]:
    key = normalize_game_key(game=game, header=header)
    base_max = len(KKS_PERSONALITY_NAMES if key == "kks" else KK_PERSONALITY_NAMES) - 1
    allowed = set(range(0, base_max + 1))
    if include_story_only:
        allowed.update(STORY_ONLY_IDS)
    return allowed


def is_personality_id_allowed(personality_id: int | None, game: str | None = None, header: str | None = None, *, include_story_only: bool = True) -> bool:
    if personality_id is None:
        return False
    try:
        value = int(personality_id)
    except Exception:
        return False
    return value in personality_id_range(game=game, header=header, include_story_only=include_story_only)


def normalize_game_key(game: str | None = None, header: str | None = None) -> str:
    text = " ".join(part for part in (game or "", header or "") if part).lower()
    if "sun" in text or "kks" in text or "sunshine" in text or "koikatu chara sun" in text:
        return "kks"
    return "kk"


def personality_options(game: str | None = None, header: str | None = None, *, include_story_only: bool = True) -> list[PersonalityOption]:
    key = normalize_game_key(game, header)
    names = KKS_PERSONALITY_NAMES if key == "kks" else KK_PERSONALITY_NAMES
    items = [PersonalityOption(i, name, game=key) for i, name in enumerate(names)]
    if include_story_only:
        items.extend(PersonalityOption(i, f"剧情专用 {i}", game=key, story_only=True) for i in STORY_ONLY_IDS)
    return items


def personality_name(personality_id: int | None, game: str | None = None, header: str | None = None) -> str:
    if personality_id is None:
        return ""
    key = normalize_game_key(game, header)
    names = KKS_PERSONALITY_NAMES if key == "kks" else KK_PERSONALITY_NAMES
    if 0 <= int(personality_id) < len(names):
        return names[int(personality_id)]
    if int(personality_id) in STORY_ONLY_IDS:
        return f"剧情专用 {int(personality_id)}"
    if int(personality_id) < 0 or int(personality_id) > 90:
        return "Invalid"
    return "Unknown"


def personality_display(personality_id: int | None, game: str | None = None, header: str | None = None) -> str:
    if personality_id is None:
        return ""
    return f"{int(personality_id):02d} - {personality_name(personality_id, game=game, header=header)}"


def coerce_personality_id(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = str(value).strip()
    if not text:
        return None
    # Accept combo labels like "06 - Yamato Nadeshiko" or raw "6".
    first = text.split("-", 1)[0].strip()
    try:
        return int(first)
    except Exception:
        try:
            return int(text)
        except Exception:
            return None


__all__ = [
    "PersonalityOption",
    "KK_PERSONALITY_NAMES",
    "KKS_PERSONALITY_NAMES",
    "STORY_ONLY_IDS",
    "normalize_game_key",
    "game_label",
    "personality_id_range",
    "is_personality_id_allowed",
    "personality_options",
    "personality_name",
    "personality_display",
    "coerce_personality_id",
]
