from __future__ import annotations

from pathlib import Path
from typing import Iterable, Tuple

from .dependency_reader import extract_required_guids_from_card
from .models import KoiCardInfo
from .png_reader import file_sha256, read_png_payload

CARD_MARKERS: list[tuple[bytes, str, str]] = [
    (b"KoiKatuCharaSun", "KKS 人物卡", "kks_character"),
    (b"KoiKatuCharaSP", "KK 人物卡（Special Patch）", "kk_character_sp"),
    (b"KoiKatuCharaS", "KK 人物卡（Steam）", "kk_character_steam"),
    (b"KoiKatuChara", "KK 人物卡", "kk_character"),
    (b"KoiKatuClothes", "KK/KKS 服装卡", "clothes"),
    (b"KoiKatuStudio", "KK/KKS 场景卡", "scene"),
]


def _find_primary_card_marker(extra: bytes) -> tuple[bytes, str, str] | None:
    """Return the earliest card marker, preferring longer markers on exact ties."""
    matches: list[tuple[int, int, bytes, str, str]] = []
    for marker, label, card_type in CARD_MARKERS:
        pos = extra.find(marker)
        if pos >= 0:
            matches.append((pos, -len(marker), marker, label, card_type))
    if not matches:
        return None
    _pos, _length_sort, marker, label, card_type = min(matches)
    return marker, label, card_type


def _looks_like_scene_card(extra: bytes) -> bool:
    try:
        from .scene_data import parse_scene_header

        header = parse_scene_header(extra)
        return not bool(header.parse_error)
    except Exception:
        return False


def _try_read_deep_basic_info(path: Path) -> tuple[str, str, str, int | None, str, bool, str, str, str]:
    """Read basic fields with OnionKoiLoader first; optionally fall back to kkloader."""
    try:
        from .character_data import KoiCharacterData
        card = KoiCharacterData.load(path)
        edit_info = card.get_edit_info()
        name = edit_info.display_name
        return (
            name,
            edit_info.nickname,
            edit_info.personality_name or edit_info.personality,
            edit_info.personality_id,
            edit_info.personality_name,
            edit_info.has_kkex,
            "已通过 OnionKoiLoader 深度读取基础信息",
            edit_info.version,
            str(edit_info.product_no),
        )
    except Exception:
        pass

    try:
        try:
            from kkloader.KoikatuCharaData import KoikatuCharaData  # type: ignore
        except Exception:
            from kkloader import KoikatuCharaData  # type: ignore
        loader = getattr(KoikatuCharaData, "load", None)
        card = loader(str(path)) if callable(loader) else KoikatuCharaData(str(path))

        def safe_get(obj, *keys):
            cur = obj
            for key in keys:
                try:
                    cur = cur[key]
                except Exception:
                    return ""
            return cur

        param = safe_get(card, "Parameter") or {}
        lastname = safe_get(param, "lastname") or safe_get(param, "lastName") or ""
        firstname = safe_get(param, "firstname") or safe_get(param, "firstName") or ""
        nickname = safe_get(param, "nickname") or ""
        name = " ".join([str(lastname).strip(), str(firstname).strip()]).strip()
        has_kkex = bool(safe_get(card, "KKEx"))
        version = getattr(card, "version", b"")
        if isinstance(version, bytes):
            version = version.decode("utf-8", errors="replace")
        product_no = str(getattr(card, "product_no", ""))
        return name, str(nickname or ""), "", None, "", has_kkex, "已通过可选 kkloader 读取基础信息", str(version or ""), product_no
    except Exception:
        return "", "", "", None, "", False, "OnionKoiLoader 轻量识别；未启用深度读取", "", ""


def detect_card(
    path: Path,
    use_optional_kkloader: bool = True,
    *,
    compute_sha256: bool = True,
    extract_dependencies: bool = True,
) -> KoiCardInfo:
    path = Path(path)
    exists = path.exists() and path.is_file()
    info = KoiCardInfo(
        path=str(path),
        file_name=path.name,
        is_png=False,
        is_card=False,
        file_size=path.stat().st_size if exists else 0,
        sha256=file_sha256(path) if exists and compute_sha256 else "",
    )
    if not exists:
        info.note = "文件不存在或不是普通文件"
        return info

    payload = read_png_payload(path, keep_png_bytes=False, extra_read_limit=2 * 1024 * 1024)
    info.is_png = payload.is_png
    info.png_size = payload.png_size
    info.extra_size = payload.extra_size
    if not payload.is_png:
        info.note = payload.error or "不是 PNG 文件"
        return info
    if not payload.extra_bytes:
        info.card_label = "普通 PNG"
        info.note = "PNG 后未检测到恋活卡片数据"
        return info

    if _looks_like_scene_card(payload.extra_bytes):
        info.is_card = True
        info.card_label = "KK/KKS 场景卡"
        info.card_type = "scene"
        info.marker = "SceneHeader"

    primary_marker = None if info.is_card else _find_primary_card_marker(payload.extra_bytes)
    if primary_marker is not None:
        marker, label, card_type = primary_marker
        info.is_card = True
        info.card_label = label
        info.card_type = card_type
        info.marker = marker.decode("utf-8", errors="ignore")

    if not info.is_card:
        info.card_label = "未知 PNG 附加数据"
        info.note = "存在 PNG 后置数据，但未匹配 KK/KKS 标记"
        return info

    info.has_kkex = b"KKEx" in payload.extra_bytes or b"com.bepis.sideloader.universalautoresolver" in payload.extra_bytes
    info.has_about = b"About" in payload.extra_bytes
    if extract_dependencies:
        try:
            info.required_mod_count = len(extract_required_guids_from_card(path))
        except Exception:
            info.required_mod_count = 0

    if info.card_type == "clothes" and use_optional_kkloader:
        try:
            from .coordinate_data import load_coordinate_info

            coordinate = load_coordinate_info(path)
            info.character_name = coordinate.coordinate_name
            info.has_kkex = info.has_kkex or coordinate.has_kkex
            info.product_no = coordinate.product_no_guess
            info.required_mod_count = coordinate.required_mod_count
            info.note = "已通过 OnionKoiLoader 坐标卡读取器获取只读摘要"
        except Exception:
            info.note = "OnionKoiLoader 轻量识别完成；坐标卡深度摘要读取失败"
    elif use_optional_kkloader and info.card_type not in {"scene"}:
        name, nickname, personality, personality_id, personality_name, has_kkex, note, version, product_no = _try_read_deep_basic_info(path)
        info.character_name = name
        info.nickname = nickname
        info.personality = personality
        info.personality_id = personality_id
        info.personality_name = personality_name
        info.has_kkex = info.has_kkex or has_kkex
        info.version = version
        info.product_no = product_no
        info.note = note
    else:
        info.note = "OnionKoiLoader 轻量识别完成"
    return info
