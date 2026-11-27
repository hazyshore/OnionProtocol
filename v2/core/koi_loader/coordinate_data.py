from __future__ import annotations


from app.i18n import tr

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, List

from .dependency_reader import extract_clothes_requirements_from_card, extract_zipmod_requirements_from_bytes, has_formal_uar_requirements
from .errors import KoiLoaderError
from .models import ModRequirement
from .png_reader import file_sha256, read_png_payload

CLOTHES_MARKER = b"KoiKatuClothes"
_STOP_MARKERS = (b"KKEx", b"<additionalAccessories", b"additionalAccessories", b"Parameter", b"Status")
_NOISE_WORDS = {
    "KoiKatuClothes",
    "KKEx",
    "info",
    "ModID",
    "Slot",
    "LocalSlot",
    "CategoryNo",
    "Property",
    "additionalAccessories",
}


@dataclass
class KoiCoordinateInfo:
    """Read-only summary of a KK/KKS clothes / coordinate card.

    Koikatsu coordinate cards are PNG files with game data appended after IEND.
    Their internal structure is not opened for writing in phase 5; we only expose
    stable diagnostics and dependency information.
    """

    source_path: str
    file_name: str
    is_png: bool = False
    is_coordinate_card: bool = False
    marker: str = ""
    marker_offset: int = -1
    file_size: int = 0
    png_size: int = 0
    extra_size: int = 0
    sha256: str = ""
    coordinate_name: str = ""
    product_no_guess: str = ""
    has_kkex: bool = False
    has_additional_accessories: bool = False
    required_mods: List[ModRequirement] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    string_candidates: List[str] = field(default_factory=list)

    @property
    def required_mod_count(self) -> int:
        return len({item.guid for item in self.required_mods})

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["required_mods"] = [asdict(item) for item in self.required_mods]
        data["required_mod_count"] = self.required_mod_count
        return data


def _safe_decode_text(blob: bytes) -> str:
    return blob.decode("utf-8", errors="ignore")


def _clean_text(text: str) -> str:
    text = text.replace("\x00", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = re.sub(r"\s+", " ", text).strip(" \t\r\n\x00\ufffd.,;:'\"[]{}()")
    return text.strip()


def _looks_human_readable(text: str) -> bool:
    if not text or len(text) < 2 or len(text) > 80:
        return False
    if text in _NOISE_WORDS:
        return False
    low = text.lower()
    if low.startswith(("com.", "org.", "net.", "jp.")):
        return False
    if "<" in text or ">" in text:
        return False
    visible = sum(not ch.isspace() for ch in text)
    if visible < 2:
        return False
    # i18n: ignore - Unicode script ranges used by the parser heuristic
    letters = sum(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff" for ch in text)
    return letters >= 1


def _extract_text_candidates(blob: bytes) -> list[str]:
    text = _safe_decode_text(blob)
    # Replace control-heavy separators with line breaks, then keep readable islands.
    text = re.sub(r"[\x00-\x1f\x7f]+", "\n", text)
    parts: list[str] = []
    seen: set[str] = set()
    for line in re.split(r"[\n]+", text):
        # A binary line can contain several readable sections separated by path/xml punctuation.
        for chunk in re.split(r"[\u0000]+", line):
            cleaned = _clean_text(chunk)
            if _looks_human_readable(cleaned) and cleaned not in seen:
                seen.add(cleaned)
                parts.append(cleaned)
            if len(parts) >= 12:
                return parts
    return parts


def _guess_coordinate_name(extra: bytes, marker_offset: int) -> tuple[str, list[str]]:
    if marker_offset < 0:
        return "", []
    after_marker = extra[marker_offset + len(CLOTHES_MARKER):]
    stop_positions = [pos for pos in (after_marker.find(marker) for marker in _STOP_MARKERS) if pos > 0]
    segment = after_marker[: min(stop_positions)] if stop_positions else after_marker[:512]

    # Many coordinate cards keep the coordinate name shortly after the marker,
    # with a few length/version bytes in between.  Try a local segment first.
    local_candidates = _extract_text_candidates(segment[:256])
    global_candidates = _extract_text_candidates(after_marker[:1200])
    candidates: list[str] = []
    seen: set[str] = set()
    for item in [*local_candidates, *global_candidates]:
        if item == "KoiKatuClothes" or item in seen:
            continue
        seen.add(item)
        candidates.append(item)
    return (candidates[0] if candidates else ""), candidates


def load_coordinate_info(
    path: str | Path,
    *,
    compute_sha256: bool = True,
    extract_dependencies: bool = True,
) -> KoiCoordinateInfo:
    path = Path(path)
    info = KoiCoordinateInfo(source_path=str(path), file_name=path.name)
    if not path.is_file():
        raise KoiLoaderError(tr("report.load_coordinate_info.text_46d7e42a22"))

    info.file_size = path.stat().st_size
    info.sha256 = file_sha256(path) if compute_sha256 else ""
    payload = read_png_payload(path)
    info.is_png = payload.is_png
    info.png_size = payload.png_size
    info.extra_size = payload.extra_size
    if not payload.is_png:
        raise KoiLoaderError(payload.error or tr("report.load_coordinate_info.text_5c4d187ee7"))
    extra = payload.extra_bytes or b""
    marker_offset = extra.find(CLOTHES_MARKER)
    if marker_offset < 0:
        raise KoiLoaderError(tr("report.load_coordinate_info.text_4885d85020"))

    info.is_coordinate_card = True
    info.marker = "KoiKatuClothes"
    info.marker_offset = marker_offset
    info.has_kkex = b"KKEx" in extra or b"com.bepis.sideloader.universalautoresolver" in extra
    info.has_additional_accessories = b"additionalAccessories" in extra

    # The first 4 bytes often behave like a product/version integer on Illusion cards.
    if len(extra) >= 4:
        import struct

        try:
            info.product_no_guess = str(struct.unpack("<i", extra[:4])[0])
        except Exception:
            info.product_no_guess = ""

    name, candidates = _guess_coordinate_name(extra, marker_offset)
    info.coordinate_name = name
    info.string_candidates = candidates[:10]

    if extract_dependencies:
        by_guid: dict[str, ModRequirement] = {}
        for req in extract_clothes_requirements_from_card(path):
            by_guid.setdefault(req.guid, req)
        # Strict fallback: only ModID...Slot records are treated as zipmod deps.
        # Broad GUID scans can accidentally catch BepInEx plugin records.
        # If formal UAR ResolveInfo records were parsed, keep them as the source
        # of truth and do not add raw byte fallback duplicates/noise.
        if not has_formal_uar_requirements(by_guid.values()):
            for req in extract_zipmod_requirements_from_bytes(extra, source="coordinate_modid"):
                by_guid.setdefault(req.guid, req)
        info.required_mods = [by_guid[g] for g in sorted(by_guid)]

    if not info.coordinate_name:
        info.warnings.append(tr("report.load_coordinate_info.text_f7bbfa469c"))
    if extract_dependencies and not info.required_mods:
        info.warnings.append(tr("report.load_coordinate_info.text_a9d9c0213a"))
    return info


def coordinate_info_json(info: KoiCoordinateInfo) -> str:
    return json.dumps(info.to_dict(), ensure_ascii=False, indent=2)


def export_coordinate_info_json(path: str | Path, target: str | Path) -> str:
    info = load_coordinate_info(path)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(coordinate_info_json(info), encoding="utf-8")
    return str(target)
