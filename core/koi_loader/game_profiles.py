from __future__ import annotations


from app.i18n import tr
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Sequence


@dataclass(frozen=True)
class KoiGameProfile:
    """Game-specific hints for KK/KKS resource lookup.

    The real resolver should prefer ChaListData list names and MainAB/MainData.
    These mappings are intentionally treated as hints, not hard rules, because
    DLC, packs and Sunshine variants can add or rename lists.
    """

    key: str
    title: str
    card_markers: Sequence[bytes]
    list_root: str = "abdata/list/characustom"
    chara_root: str = "abdata/chara"
    default_cache_name: str = "koi_base_resource_index.json"
    hair_slot_labels: Sequence[str] = field(default_factory=tuple)
    hair_list_candidates: Dict[int, Sequence[str]] = field(default_factory=dict)
    clothing_slot_labels: Sequence[str] = field(default_factory=tuple)
    clothing_list_candidates: Dict[int, Sequence[str]] = field(default_factory=dict)

    def list_root_path(self, game_root: str | Path) -> Path:
        return Path(game_root) / self.list_root

    def chara_root_path(self, game_root: str | Path) -> Path:
        return Path(game_root) / self.chara_root

    def hair_candidates_for_slot(self, slot: int) -> List[str]:
        return _dedupe(self.hair_list_candidates.get(slot, ()) + self.hair_list_candidates.get(-1, ()))

    def clothing_candidates_for_slot(self, slot: int) -> List[str]:
        # Clothing IDs are slot-specific.  A broad fallback can map bra/socks IDs
        # to shoes simply because the numeric ID exists there, so keep this strict.
        return _dedupe(self.clothing_list_candidates.get(slot, ()))


def _dedupe(items: Sequence[str]) -> List[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = str(item or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(str(item).strip())
    return out


_COMMON_HAIR_FALLBACKS = (
    "bo_hair_f_00",
    "bo_hair_b_00",
    "bo_hair_s_00",
    "bo_hair_o_00",
)

_COMMON_CLOTH_FALLBACKS = (
    "co_top_00",
    "co_bot_00",
    "co_bra_00",
    "co_shorts_00",
    "co_gloves_00",
    "co_panst_00",
    "co_socks_00",
    "co_shoes_00",
    "co_shoes_inner_00",
    "co_shoes_outer_00",
)

KK_PROFILE = KoiGameProfile(
    key="kk",
    title="Koikatsu / Koikatu",
    card_markers=(b"KoiKatuChara", b"KoiKatuCharaS", b"KoiKatuCharaSP"),
    default_cache_name="koi_base_resource_index_kk.json",
    hair_slot_labels=(tr("report.module.text_fd543a5515"), tr("report.module.text_41b6a99178"), tr("report.module.text_278ea09c26"), tr("report.module.text_619b5a8c4c")),
    hair_list_candidates={
        # Slot 0 is KK back hair. Keep back-hair lists first so IDs that also
        # exist in front-hair lists do not steal the rear hair mesh.
        0: ("bo_hair_b_00", "bo_hair_b_11", "bo_hair_b_50", "bo_hair_f_00", "bo_hair_s_00", "bo_hair_o_00"),
        1: ("bo_hair_f_00", "bo_hair_b_00", "bo_hair_s_00", "bo_hair_o_00"),
        2: ("bo_hair_s_00", "bo_hair_f_00", "bo_hair_b_00", "bo_hair_o_00"),
        3: ("bo_hair_o_00", "bo_hair_f_00", "bo_hair_b_00", "bo_hair_s_00"),
        -1: _COMMON_HAIR_FALLBACKS,
    },
    clothing_slot_labels=(
        tr("report.module.text_0a35768503"),
        tr("report.candidate_priority.text_9dce48091f"),
        tr("report.module.text_0d397d255e"),
        tr("report.module.text_89e7180cc0"),
        tr("report.module.text_77b1a53aa2"),
        tr("report.module.text_b229a3958d"),
        tr("report.module.text_b0953735e9"),
        tr("report.module.text_dd8ca1f076"),
        tr("report.module.text_609a684518"),
    ),
    clothing_list_candidates={
        0: ("co_top_00",),
        1: ("co_bot_00", "co_bottom_00"),
        2: ("co_bra_00",),
        3: ("co_shorts_00",),
        4: ("co_gloves_00",),
        5: ("co_panst_00", "co_pantyhose_00"),
        6: ("co_socks_00",),
        7: ("co_shoes_00", "co_shoes_inner_00"),
        8: ("co_shoes_00", "co_shoes_outer_00"),
        -1: _COMMON_CLOTH_FALLBACKS,
    },
)

KKS_PROFILE = KoiGameProfile(
    key="kks",
    title="Koikatsu Sunshine",
    card_markers=(b"KoiKatuCharaSun",),
    default_cache_name="koi_base_resource_index_kks.json",
    hair_slot_labels=KK_PROFILE.hair_slot_labels,
    hair_list_candidates=KK_PROFILE.hair_list_candidates,
    clothing_slot_labels=KK_PROFILE.clothing_slot_labels,
    clothing_list_candidates=KK_PROFILE.clothing_list_candidates,
)

PROFILES: Dict[str, KoiGameProfile] = {
    KK_PROFILE.key: KK_PROFILE,
    KKS_PROFILE.key: KKS_PROFILE,
}


def get_game_profile(game: str | None = None) -> KoiGameProfile:
    key = str(game or "kk").strip().lower()
    if key in {"auto", "", "koikatsu", "koikatu"}:
        key = "kk"
    if key in {"sunshine", "koikatsu sunshine", "koikatu sunshine"}:
        key = "kks"
    return PROFILES.get(key, KK_PROFILE)


def detect_profile_from_header(header: str | bytes | None, default: str = "kk") -> KoiGameProfile:
    if isinstance(header, str):
        raw = header.encode("utf-8", errors="ignore")
    else:
        raw = header or b""
    matches: list[tuple[int, int, KoiGameProfile]] = []
    for profile in PROFILES.values():
        for marker in profile.card_markers:
            pos = raw.find(marker)
            if pos >= 0:
                matches.append((pos, -len(marker), profile))
    if matches:
        _pos, _neg_len, profile = min(matches)
        return profile
    return get_game_profile(default)
