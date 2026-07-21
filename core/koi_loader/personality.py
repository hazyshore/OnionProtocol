from __future__ import annotations


from app.i18n import tr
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
        suffix = tr("card_editor.display.text_6ae84d332b") if self.story_only else ""
        return f"{self.id:02d} - {self.name}{suffix}"


# Personality names copied from KKManager 1.10 source:
# KKManager.Core/Data/Cards/KK/KoiCard.cs and KKS/KoiSunCard.cs.
KK_PERSONALITY_NAMES: tuple[str, ...] = (
    tr("card_editor.module.text_0e56216fe6"),
    tr("card_editor.module.text_703c49d035"),
    tr("card_editor.module.text_5f93b67a03"),
    tr("card_editor.module.text_c9f210a45e"),
    tr("card_editor.module.text_274843bc99"),
    tr("card_editor.module.text_51b7644aa9"),
    tr("card_editor.module.text_ffb54cc46d"),
    tr("card_editor.module.text_f74e3256a7"),
    tr("card_editor.module.text_b95a12d84e"),
    tr("card_editor.module.text_2f698c4483"),
    tr("card_editor.module.text_554539438c"),
    tr("card_editor.module.text_b2093ea786"),
    tr("card_editor.module.text_b0684a167c"),
    tr("card_editor.module.text_7361f0097a"),
    tr("card_editor.module.text_8d215e75ab"),
    tr("card_editor.module.text_d81d81d8e8"),
    tr("card_editor.module.text_5c32b96070"),
    tr("card_editor.module.text_ede8aeb06a"),
    tr("card_editor.module.text_ec123f126e"),
    tr("card_editor.module.text_9ceef37b6c"),
    tr("card_editor.module.text_96400ce0c7"),
    tr("card_editor.module.text_a0ddefcb05"),
    tr("card_editor.module.text_ae1cf09a48"),
    tr("card_editor.module.text_92710efae8"),
    tr("card_editor.module.text_b230376cae"),
    tr("card_editor.module.text_b8067b488e"),
    tr("card_editor.module.text_30f44ea957"),
    tr("card_editor.module.text_c644a46bf2"),
    tr("card_editor.module.text_8ca6d534fe"),
    tr("card_editor.module.text_fb43a060c0"),
    tr("card_editor.module.text_299ba5311d"),
    tr("card_editor.module.text_230a0e1f12"),
    tr("card_editor.module.text_25bb251fa4"),
    tr("card_editor.module.text_08754c74da"),
    tr("card_editor.module.text_f525b862b0"),
    tr("card_editor.module.text_4fb5bd9fd2"),
    tr("card_editor.module.text_df85d2ac50"),
    tr("card_editor.module.text_8ade7c1b46"),
    tr("card_editor.module.text_fe37e0891b"),
)

KKS_PERSONALITY_NAMES: tuple[str, ...] = KK_PERSONALITY_NAMES + (tr("card_editor.module.text_cd530868a4"),)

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
        items.extend(PersonalityOption(i, tr("card_editor.personality_name.text_3efd251244", value1=i), game=key, story_only=True) for i in STORY_ONLY_IDS)
    return items


def personality_name(personality_id: int | None, game: str | None = None, header: str | None = None) -> str:
    if personality_id is None:
        return ""
    key = normalize_game_key(game, header)
    names = KKS_PERSONALITY_NAMES if key == "kks" else KK_PERSONALITY_NAMES
    if 0 <= int(personality_id) < len(names):
        return names[int(personality_id)]
    if int(personality_id) in STORY_ONLY_IDS:
        return tr("card_editor.personality_name.text_3efd251244", value1=int(personality_id))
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
