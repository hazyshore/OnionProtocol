from __future__ import annotations


from app.i18n import tr
from pathlib import Path
from typing import Iterable, Tuple

from .dependency_reader import extract_required_guids_from_card
from .models import KoiCardInfo, PngPayload
from .png_reader import file_sha256, read_png_payload

CARD_MARKERS: list[tuple[bytes, str, str]] = [
    (b"KoiKatuCharaSun", tr("report.module.text_9deaf524b7"), "kks_character"),
    (b"KoiKatuCharaSP", tr("report.module.text_a47c66b01d"), "kk_character_sp"),
    (b"KoiKatuCharaS", tr("report.module.text_3041edde9a"), "kk_character_steam"),
    (b"KoiKatuChara", tr("report.module.text_2bb8523db6"), "kk_character"),
    (b"KoiKatuClothes", tr("report.module.text_15f6e50e2e"), "clothes"),
    (b"KoiKatuStudio", tr("report.module.text_adff407a7c"), "scene"),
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
            tr("report.try_read_deep_basic_info.text_67b8a88724"),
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
        return name, str(nickname or ""), "", None, "", has_kkex, tr("report.try_read_deep_basic_info.text_0997af86bb"), str(version or ""), product_no
    except Exception:
        return "", "", "", None, "", False, tr("report.try_read_deep_basic_info.text_2cffd5c621"), "", ""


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
        info.note = tr("report.detect_card.text_589d70822a")
        return info

    payload = read_png_payload(path, keep_png_bytes=False, extra_read_limit=2 * 1024 * 1024)
    return _detect_card_from_payload(
        path,
        info,
        payload,
        use_optional_kkloader=use_optional_kkloader,
        extract_dependencies=extract_dependencies,
    )


def detect_card_and_payload(
    path: Path,
    *,
    extra_read_limit: int,
    use_optional_kkloader: bool = False,
    compute_sha256: bool = False,
    extract_dependencies: bool = False,
) -> tuple[KoiCardInfo, PngPayload]:
    """Detect a card and retain its already-read payload for a second parser."""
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
        info.note = tr("report.detect_card.text_589d70822a")
        return info, PngPayload(path=str(path), is_png=False, error=info.note)
    payload = read_png_payload(path, keep_png_bytes=False, extra_read_limit=extra_read_limit)
    return (
        _detect_card_from_payload(
            path,
            info,
            payload,
            use_optional_kkloader=use_optional_kkloader,
            extract_dependencies=extract_dependencies,
        ),
        payload,
    )


def _detect_card_from_payload(
    path: Path,
    info: KoiCardInfo,
    payload: PngPayload,
    *,
    use_optional_kkloader: bool,
    extract_dependencies: bool,
) -> KoiCardInfo:
    info.is_png = payload.is_png
    info.png_size = payload.png_size
    info.extra_size = payload.extra_size
    if not payload.is_png:
        info.note = payload.error or tr("report.inspect_scene_card.text_edeb0a2677")
        return info
    if not payload.extra_bytes:
        info.card_label = tr("report.batch_status_label.text_be8b3f1f91")
        info.note = tr("report.detect_card.text_879e120b3d")
        return info

    if _looks_like_scene_card(payload.extra_bytes):
        info.is_card = True
        info.card_label = tr("report.module.text_adff407a7c")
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
        info.card_label = tr("report.detect_card.text_625983cea0")
        info.note = tr("report.detect_card.text_addff0f687")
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
            info.note = tr("report.detect_card.text_41cadafcfb")
        except Exception:
            info.note = tr("report.detect_card.text_0e0f92aeb2")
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
        info.note = tr("report.detect_card.text_903bceedbd")
    return info
