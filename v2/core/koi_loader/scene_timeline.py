"""Read-only Timeline metadata analysis for KK/KKS Studio scene cards.

The recognition heuristics are adapted, with permission, from
AX-MMD/kk-scene-wrapper 0.4.0.  OnionProtocol keeps the parser independent
from that package so scene analysis has no additional runtime dependency.
"""

from __future__ import annotations

import itertools
import math
import re
import struct
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Literal, Sequence
from xml.etree import ElementTree as ET

from app.i18n import tr

from .png_reader import read_png_payload


TimelineClassification = Literal["static", "dynamic", "animation", "unknown"]
TimelineConfidence = Literal["high", "medium", "low"]

MAX_TIMELINE_XML_BYTES = 64 * 1024 * 1024
MAX_TIMELINE_EXTRA_READ_BYTES = 256 * 1024 * 1024
TIMELINE_STREAM_CHUNK_BYTES = 4 * 1024 * 1024
TIMELINE_KKEX_SEARCH_CHUNK_BYTES = 4 * 1024 * 1024
MIN_ANIMATION_KEYFRAMES = 3


@dataclass
class SceneTimelineInfo:
    classification: TimelineClassification = "static"
    timeline_present: bool = False
    duration_seconds: float = 0.0
    duration_known: bool = False
    sfx_detected: bool = False
    classification_confidence: TimelineConfidence = "high"
    sfx_confidence: TimelineConfidence = "low"
    interpolable_count: int = 0
    keyframe_count: int = 0
    character_motion_track_count: int = 0
    guide_object_track_count: int = 0
    studio_animation_reference_count: int = 0
    parse_error: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass
class SceneAutoMotionInfo:
    """Automatic scene motion that does not depend on Timeline tracks."""

    present: bool = False
    character_animation_count: int = 0
    animated_item_count: int = 0
    active_route_count: int = 0
    vmd_animation_count: int = 0
    sources: list[str] = field(default_factory=list)
    parse_error: str = ""


def _case_variants(terms: Iterable[str]) -> Iterable[bytes]:
    for term in terms:
        yield term.encode("utf-8")
        yield term.capitalize().encode("utf-8")
        yield term.upper().encode("utf-8")


def _make_terms_regex(terms: Iterable[bytes]) -> re.Pattern[bytes]:
    patterns: list[bytes] = []
    for term in terms:
        patterns.append(term if b"\\" in term else re.escape(term))
    return re.compile(
        rb"(?<![\[{(\w._:;'\"?+=-]{2})("
        + b"|".join(patterns)
        + rb")(?![\w._:;'\"?+=)}\]-])"
    )


_SFX_TERMS = _make_terms_regex(
    itertools.chain(
        _case_variants(("sound", "sounds", "audio", "voice", "voices", "moan")),
        (b"3DSE", b"piston", rb"\(S\)\s{0,1}\w{2,}", rb'name="[^\"]*moan[^\"]*"', rb'name="[^\"]*piston[^\"]*"', rb"org\.fox\.thebirdofhermes"),
    )
)
_SFX_EXTRA_TERMS = _make_terms_regex(
    itertools.chain(
        _case_variants(("sound", "sounds", "audio", "voice", "voices", "moan", "sfx")),
        (b"3DSE", b"SE", b"VA", b"piston", rb"\(S\)\s{0,1}\w{2,}", rb'name="[^\"]*moan[^\"]*"', rb'name="[^\"]*piston[^\"]*"', rb"org\.fox\.thebirdofhermes"),
    )
)
_ANIMATION_TERMS = _make_terms_regex(
    _case_variants(("animation", "motion", "move", "armature"))
)
_BODY_TERMS = _make_terms_regex(
    _case_variants(
        (
            "body",
            "hips",
            "waist",
            "chest",
            "thigh",
            "head",
            "neck",
            "shoulder",
            "hand",
            "finger",
            "knee",
            "foot",
            "elbow",
        )
    )
)
_BODY_EXTRA_TERMS = _make_terms_regex(
    itertools.chain(
        _case_variants(
            (
                "body",
                "hips",
                "waist",
                "chest",
                "thigh",
                "head",
                "neck",
                "shoulder",
                "hand",
                "finger",
                "knee",
                "foot",
                "elbow",
            )
        ),
        _case_variants(("arm", "leg")),
    )
)
_TREE_NODE_NAMING_PATTERN = re.compile(
    rb"org\.njaecha\.plugins\.treenodenaming\xe2\x80\x99(?P<workspace>.+?)(?:\xe2\x80\x99\x00|$)",
    re.DOTALL,
)
_PLUGIN_LIST_PATTERN = re.compile(
    rb"PluginListTool(?P<plugins>.+?)(?<=[^\w ])PNG(?=[^\w ])", re.DOTALL
)
_VMD_PLAY_PATTERN = re.compile(
    rb"<VMDPlaySaveData(?P<data>.+?)</VMDPlaySaveData>", re.DOTALL
)


def _extract_timeline_xml(data: bytes) -> tuple[bytes | None, str]:
    """Find the bounded Timeline XML payload without scanning image pixels."""

    cursor = 0
    while True:
        marker = data.find(b"timeline", cursor)
        if marker < 0:
            return None, ""
        scene_info = data.find(b"sceneInfo", marker + len(b"timeline"), marker + 80)
        if scene_info < 0:
            cursor = marker + len(b"timeline")
            continue
        search_end = min(len(data), scene_info + MAX_TIMELINE_XML_BYTES + 512)
        root_start = data.find(b"<root", scene_info, search_end)
        if root_start < 0:
            return None, tr("timeline.error.root_missing")
        open_end = data.find(b">", root_start, min(search_end, root_start + 64 * 1024))
        if open_end < 0:
            return None, tr("timeline.error.root_unterminated")
        if data[max(root_start, open_end - 1) : open_end + 1] == b"/>":
            return data[root_start : open_end + 1], ""
        close_start = data.find(b"</root>", open_end + 1, search_end)
        if close_start < 0:
            if search_end < len(data):
                return None, tr("timeline.error.xml_too_large")
            return None, tr("timeline.error.root_unterminated")
        return data[root_start : close_start + len(b"</root>")], ""


def _tree_node_workspace(data: bytes) -> bytes | None:
    match = _TREE_NODE_NAMING_PATTERN.search(data)
    return match.group("workspace") if match else None


def _outside_excluded_ranges(pattern: re.Pattern[bytes], data: bytes) -> bool:
    excluded = [match.span() for match in _PLUGIN_LIST_PATTERN.finditer(data)]
    excluded.extend(match.span() for match in _VMD_PLAY_PATTERN.finditer(data))
    if not excluded:
        return pattern.search(data) is not None
    return any(
        not any(start <= match.start() < end for start, end in excluded)
        for match in pattern.finditer(data)
    )


def _detect_sfx(data: bytes, workspace: bytes | None) -> tuple[bool, TimelineConfidence]:
    if workspace is not None:
        return _SFX_EXTRA_TERMS.search(workspace) is not None, "medium"
    return _outside_excluded_ranges(_SFX_TERMS, data), "low"


def _count_terms(pattern: re.Pattern[bytes], data: bytes, limit: int) -> int:
    count = 0
    for _ in pattern.finditer(data):
        count += 1
        if count >= limit:
            break
    return count


def _studio_animation_reference_count(scene_objects: Sequence[Any]) -> int:
    count = 0
    for scene_object in scene_objects:
        fields = getattr(scene_object, "fields", None)
        if not isinstance(fields, dict):
            continue
        character = fields.get("character")
        anime_info = (
            character.get("anime_info")
            if isinstance(character, dict)
            else fields.get("anime_info")
        )
        if not isinstance(anime_info, dict):
            continue
        values = (anime_info.get("group"), anime_info.get("category"), anime_info.get("no"))
        if any(isinstance(value, int) and value > 0 for value in values):
            count += 1
    return count


def _nonzero_number(value: Any, *, epsilon: float = 1e-6) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and abs(number) > epsilon


def analyze_scene_auto_motion(
    scene_objects: Sequence[Any],
    *,
    extra_bytes: bytes = b"",
) -> SceneAutoMotionInfo:
    """Detect saved playback states that keep moving without Timeline.

    Studio character animations, animated items and active routes are stored
    in the ordinary scene object stream. KKVMDPlay stores its enabled state in
    scene-level plugin XML. None of these mechanisms needs Timeline tracks, so
    the organizer can place them in the separate ``dynamic pose`` class.
    """

    character_count = 0
    item_count = 0
    route_count = 0
    for scene_object in scene_objects:
        fields = getattr(scene_object, "fields", None)
        if not isinstance(fields, dict):
            continue

        character = fields.get("character")
        if isinstance(character, dict):
            anime_info = character.get("anime_info")
            has_animation_id = isinstance(anime_info, dict) and any(
                isinstance(anime_info.get(key), int) and anime_info.get(key, 0) > 0
                for key in ("group", "category", "no")
            )
            progressed = _nonzero_number(character.get("anime_normalized_time"))
            playing = _nonzero_number(character.get("anime_speed"))
            forced_loop = bool(character.get("is_anime_force_loop", False))
            if forced_loop or (has_animation_id and playing and progressed):
                character_count += 1

        item = fields.get("item")
        if isinstance(item, dict):
            has_animation_id = any(
                isinstance(item.get(key), int) and item.get(key, 0) > 0
                for key in ("group", "category", "no")
            )
            if (
                has_animation_id
                and _nonzero_number(item.get("anime_speed"))
                and _nonzero_number(item.get("anime_normalized_time"))
            ):
                item_count += 1

        route = fields.get("route")
        if isinstance(route, dict) and bool(route.get("active", False)):
            route_count += 1

    data = bytes(extra_bytes or b"")
    vmd_count = len(re.findall(rb'VMDAnimEnabled\s*=\s*["\']True["\']', data, re.IGNORECASE))
    # A saved camera VMD has no separate VMDAnimEnabled flag. A non-empty
    # filename means KKVMDPlay has an actual camera motion assigned.
    vmd_count += len(
        re.findall(rb'Camera\.VMDFilename\s*=\s*["\'](?!["\'])[^"\']+["\']', data, re.IGNORECASE)
    )

    sources: list[str] = []
    if character_count:
        sources.append("character_animation")
    if item_count:
        sources.append("animated_item")
    if route_count:
        sources.append("active_route")
    if vmd_count:
        sources.append("vmd")
    return SceneAutoMotionInfo(
        present=bool(sources),
        character_animation_count=character_count,
        animated_item_count=item_count,
        active_route_count=route_count,
        vmd_animation_count=vmd_count,
        sources=sources,
    )


def inspect_scene_auto_motion(
    path: str | Path,
    *,
    extra_bytes: bytes | None = None,
    extra_complete: bool = True,
    png_size: int = 0,
    extra_size: int | None = None,
) -> SceneAutoMotionInfo:
    """Read a scene card and detect automatic non-Timeline playback."""

    try:
        data = extra_bytes
        if data is None:
            payload = read_png_payload(Path(path), keep_png_bytes=False)
            if not payload.is_png:
                return SceneAutoMotionInfo(parse_error=payload.error or tr("timeline.error.not_png"))
            data = payload.extra_bytes or b""
            extra_complete = True
        from .scene_data import parse_scene_header, parse_scene_object_tree

        header = parse_scene_header(data or b"")
        if header.parse_error:
            return SceneAutoMotionInfo(parse_error=header.parse_error)
        scene_objects, environment = parse_scene_object_tree(data or b"", header)
        if not environment.object_stream_complete and not extra_complete:
            # The detector's bounded payload ended inside the object tree.
            # Fall back to a full read only for this genuinely large scene.
            return inspect_scene_auto_motion(path)
        if environment.parse_error and not scene_objects:
            return SceneAutoMotionInfo(parse_error=environment.parse_error)
        info = analyze_scene_auto_motion(scene_objects, extra_bytes=data or b"")
        if info.present or extra_complete:
            return info
        # The object tree fitted in the detector's bounded prefix, while the
        # scene-level KKVMDPlay block lives near EOF. Read only that MessagePack
        # value instead of loading the entire remaining card.
        indexed = _inspect_scene_vmd_motion_kkex_index(
            Path(path),
            max(0, int(png_size or 0)),
            max(0, int(png_size or 0)) + max(0, int(extra_size or 0)),
        )
        return indexed if indexed is not None else info
    except Exception as exc:
        return SceneAutoMotionInfo(parse_error=str(exc))


def _timeline_root(root: ET.Element, xml: bytes) -> bool:
    if b"timeline" in xml[: min(len(xml), 64 * 1024)].lower():
        return True
    if any("timeline" in str(value).lower() for value in root.attrib.values()):
        return True
    # Timeline does not always write ``name=\"Timeline\"`` on the root.  In
    # large cards, the first ``owner=\"Timeline\"`` attribute can also occur
    # well beyond the bounded marker probe above.  The plugin's saved XML is
    # still unambiguous: it contains interpolable groups/tracks and normally a
    # duration.  This structural check is independent of whether the Timeline
    # window was enabled or hidden when the scene was saved.
    if root.tag == "root" and "duration" in root.attrib:
        return any(node.tag in {"interpolable", "interpolableGroup"} for node in root.iter())
    return False


def analyze_scene_timeline_bytes(
    extra_bytes: bytes,
    *,
    scene_objects: Sequence[Any] = (),
) -> SceneTimelineInfo:
    """Analyze Timeline and SFX metadata from a scene card's appended bytes."""

    data = bytes(extra_bytes or b"")
    preset_count = _studio_animation_reference_count(scene_objects)
    workspace = _tree_node_workspace(data)
    sfx_detected, sfx_confidence = _detect_sfx(data, workspace)
    xml, extract_error = _extract_timeline_xml(data)
    if extract_error:
        return SceneTimelineInfo(
            classification="unknown",
            sfx_detected=sfx_detected,
            classification_confidence="low",
            sfx_confidence=sfx_confidence,
            studio_animation_reference_count=preset_count,
            parse_error=extract_error,
            warnings=[tr("timeline.warning.unreadable")],
        )
    if not xml:
        warnings: list[str] = []
        if preset_count:
            warnings.append(tr("timeline.warning.preset_static"))
        return SceneTimelineInfo(
            classification="static",
            timeline_present=False,
            sfx_detected=sfx_detected,
            classification_confidence="medium" if preset_count else "high",
            sfx_confidence=sfx_confidence,
            studio_animation_reference_count=preset_count,
            warnings=warnings,
        )

    try:
        root = ET.fromstring(xml)
    except Exception as exc:
        return SceneTimelineInfo(
            classification="unknown",
            sfx_detected=sfx_detected,
            classification_confidence="low",
            sfx_confidence=sfx_confidence,
            studio_animation_reference_count=preset_count,
            parse_error=str(exc),
            warnings=[tr("timeline.warning.unreadable")],
        )

    if not _timeline_root(root, xml):
        warnings = [tr("timeline.warning.preset_static")] if preset_count else []
        return SceneTimelineInfo(
            classification="static",
            timeline_present=False,
            sfx_detected=sfx_detected,
            classification_confidence="medium" if preset_count else "high",
            sfx_confidence=sfx_confidence,
            studio_animation_reference_count=preset_count,
            warnings=warnings,
        )

    duration_text = root.attrib.get("duration")
    duration_known = duration_text is not None
    duration = 0.0
    warnings: list[str] = []
    if duration_known:
        try:
            duration = float(duration_text or "0")
            if not math.isfinite(duration) or duration < 0:
                raise ValueError(duration_text)
        except Exception:
            duration = 0.0
            duration_known = False
            warnings.append(tr("timeline.warning.duration_invalid"))
    else:
        warnings.append(tr("timeline.warning.duration_missing"))

    interpolables = [node for node in root.iter() if node.tag == "interpolable"]
    keyframe_count = sum(len(node) for node in interpolables)
    character_tracks = 0
    guide_tracks = 0
    for node in interpolables:
        keyframes = len(node)
        path = node.attrib.get("guideObjectPath")
        alias = node.attrib.get("alias", "")
        if (
            path is not None
            and "camera" not in path.lower()
            and "camera" not in alias.lower()
            and keyframes >= MIN_ANIMATION_KEYFRAMES
        ):
            character_tracks += 1
        if "guideObject" in node.attrib.get("id", "") and keyframes >= MIN_ANIMATION_KEYFRAMES:
            guide_tracks += 1

    analysis_workspace = workspace if workspace is not None else data
    body_pattern = _BODY_EXTRA_TERMS if workspace is not None else _BODY_TERMS
    classification: TimelineClassification = "dynamic"
    confidence: TimelineConfidence = "high"
    if character_tracks >= 3:
        classification = "animation"
    elif (
        (_count_terms(_ANIMATION_TERMS, analysis_workspace, 2) >= 2
         or _count_terms(body_pattern, analysis_workspace, 4) >= 4)
        and guide_tracks >= 6
    ):
        classification = "animation"
        confidence = "medium"

    return SceneTimelineInfo(
        classification=classification,
        timeline_present=True,
        duration_seconds=duration,
        duration_known=duration_known,
        sfx_detected=sfx_detected,
        classification_confidence=confidence,
        sfx_confidence=sfx_confidence,
        interpolable_count=len(interpolables),
        keyframe_count=keyframe_count,
        character_motion_track_count=character_tracks,
        guide_object_track_count=guide_tracks,
        studio_animation_reference_count=preset_count,
        warnings=warnings,
    )


def inspect_scene_timeline(path: str | Path) -> SceneTimelineInfo:
    """Read only the appended payload needed for Timeline analysis."""

    payload = read_png_payload(
        Path(path),
        keep_png_bytes=False,
        extra_read_limit=MAX_TIMELINE_EXTRA_READ_BYTES,
    )
    if not payload.is_png:
        return SceneTimelineInfo(
            classification="unknown",
            classification_confidence="low",
            parse_error=payload.error or tr("timeline.error.not_png"),
            warnings=[tr("timeline.warning.unreadable")],
        )
    info = analyze_scene_timeline_bytes(payload.extra_bytes or b"")
    if payload.extra_size > len(payload.extra_bytes or b""):
        return replace(
            info,
            classification="unknown",
            classification_confidence="low",
            parse_error=tr("timeline.error.extra_too_large"),
            warnings=[*info.warnings, tr("timeline.warning.unreadable")],
        )
    return info


def _stream_read(handle, position: int, size: int, limit: int) -> bytes:
    if position < 0 or size < 0 or position + size > limit:
        raise ValueError("truncated MessagePack value")
    handle.seek(position)
    value = handle.read(size)
    if len(value) != size:
        raise ValueError("truncated MessagePack value")
    return value


def _stream_msgpack_length(handle, position: int, size: int, limit: int) -> int:
    return int.from_bytes(_stream_read(handle, position, size, limit), "big")


def _stream_msgpack_container(handle, position: int, limit: int) -> tuple[str, int, int] | None:
    marker = _stream_read(handle, position, 1, limit)[0]
    if 0x80 <= marker <= 0x8F:
        return "map", marker & 0x0F, position + 1
    if 0x90 <= marker <= 0x9F:
        return "array", marker & 0x0F, position + 1
    if marker == 0xDC:
        return "array", _stream_msgpack_length(handle, position + 1, 2, limit), position + 3
    if marker == 0xDD:
        return "array", _stream_msgpack_length(handle, position + 1, 4, limit), position + 5
    if marker == 0xDE:
        return "map", _stream_msgpack_length(handle, position + 1, 2, limit), position + 3
    if marker == 0xDF:
        return "map", _stream_msgpack_length(handle, position + 1, 4, limit), position + 5
    return None


def _stream_msgpack_value_end(handle, position: int, limit: int, *, depth: int = 0) -> int:
    """Skip one MessagePack value using seeks for string/binary payload bodies."""
    if depth > 512:
        raise ValueError("MessagePack nesting is too deep")
    marker = _stream_read(handle, position, 1, limit)[0]
    container = _stream_msgpack_container(handle, position, limit)
    if container is not None:
        kind, count, cursor = container
        values = count * 2 if kind == "map" else count
        for _ in range(values):
            cursor = _stream_msgpack_value_end(handle, cursor, limit, depth=depth + 1)
        return cursor
    if marker <= 0x7F or marker >= 0xE0 or marker in {0xC0, 0xC2, 0xC3}:
        return position + 1
    if 0xA0 <= marker <= 0xBF:
        end = position + 1 + (marker & 0x1F)
        _stream_read(handle, position, end - position, limit)
        return end
    fixed_sizes = {
        0xCA: 4, 0xCB: 8, 0xCC: 1, 0xCD: 2, 0xCE: 4, 0xCF: 8,
        0xD0: 1, 0xD1: 2, 0xD2: 4, 0xD3: 8,
        0xD4: 2, 0xD5: 3, 0xD6: 5, 0xD7: 9, 0xD8: 17,
    }
    if marker in fixed_sizes:
        end = position + 1 + fixed_sizes[marker]
        _stream_read(handle, position, end - position, limit)
        return end
    length_formats = {
        0xC4: (1, 0), 0xC5: (2, 0), 0xC6: (4, 0),
        0xC7: (1, 1), 0xC8: (2, 1), 0xC9: (4, 1),
        0xD9: (1, 0), 0xDA: (2, 0), 0xDB: (4, 0),
    }
    if marker in length_formats:
        prefix_size, extra_size = length_formats[marker]
        data_size = _stream_msgpack_length(handle, position + 1, prefix_size, limit)
        end = position + 1 + prefix_size + extra_size + data_size
        if end > limit:
            raise ValueError("truncated MessagePack value")
        return end
    raise ValueError(f"unsupported MessagePack marker 0x{marker:02x}")


def _decode_stream_msgpack_key(handle, start: int, end: int, limit: int) -> str:
    blob = _stream_read(handle, start, end - start, limit)
    if not blob:
        return ""
    marker = blob[0]
    if 0xA0 <= marker <= 0xBF:
        raw = blob[1 : 1 + (marker & 0x1F)]
    elif marker == 0xD9 and len(blob) >= 2:
        raw = blob[2 : 2 + blob[1]]
    elif marker == 0xDA and len(blob) >= 3:
        length = int.from_bytes(blob[1:3], "big")
        raw = blob[3 : 3 + length]
    elif marker == 0xDB and len(blob) >= 5:
        length = int.from_bytes(blob[1:5], "big")
        raw = blob[5 : 5 + length]
    else:
        return ""
    return raw.decode("utf-8", errors="replace")


def _find_scene_kkex_block(handle, start: int, end: int, cancel: Callable[[], bool] | None) -> tuple[int, int] | None:
    """Find the final scene-level KKEx block and validate that it ends at EOF."""
    token = b"\x04KKEx"
    cursor = end
    suffix = b""
    while cursor > start:
        if cancel is not None and cancel():
            return None
        chunk_start = max(start, cursor - TIMELINE_KKEX_SEARCH_CHUNK_BYTES)
        handle.seek(chunk_start)
        chunk = handle.read(cursor - chunk_start)
        if not chunk:
            return None
        window = chunk + suffix
        search_end = len(window)
        while True:
            relative = window.rfind(token, 0, search_end)
            if relative < 0:
                break
            absolute = chunk_start + relative
            header = _stream_read(handle, absolute + len(token), 8, end)
            _version, length = struct.unpack("<ii", header)
            data_start = absolute + len(token) + 8
            if length >= 0 and data_start + length == end:
                return data_start, end
            search_end = relative
        suffix = chunk[: len(token) - 1]
        cursor = chunk_start
    return None


def _inspect_scene_timeline_kkex_index(
    target: Path,
    start: int,
    end: int,
    cancel: Callable[[], bool] | None,
) -> SceneTimelineInfo | None:
    """Use the scene KKEx map to skip large unrelated plugin values."""
    try:
        with target.open("rb") as handle:
            block = _find_scene_kkex_block(handle, start, end, cancel)
            if block is None:
                return None
            data_start, data_end = block
            container = _stream_msgpack_container(handle, data_start, data_end)
            if container is None or container[0] != "map":
                return None
            _kind, count, cursor = container
            for _ in range(count):
                if cancel is not None and cancel():
                    return SceneTimelineInfo(
                        classification="unknown",
                        classification_confidence="low",
                        parse_error="cancelled",
                    )
                key_start = cursor
                key_end = _stream_msgpack_value_end(handle, key_start, data_end)
                key = _decode_stream_msgpack_key(handle, key_start, key_end, data_end)
                value_start = key_end
                value_end = _stream_msgpack_value_end(handle, value_start, data_end)
                if key.casefold() == "timeline":
                    value_size = value_end - value_start
                    if value_size > MAX_TIMELINE_XML_BYTES + 1024 * 1024:
                        return None
                    value = _stream_read(handle, value_start, value_size, data_end)
                    xml, extract_error = _extract_timeline_xml(b"timeline " + value)
                    if extract_error or not xml:
                        return None
                    return analyze_scene_timeline_bytes(b"timeline sceneInfo " + xml)
                cursor = value_end
            return SceneTimelineInfo(classification="static", timeline_present=False)
    except Exception:
        # Older or malformed cards still use the established byte scanner.
        return None


def _inspect_scene_vmd_motion_kkex_index(
    target: Path,
    start: int,
    end: int,
) -> SceneAutoMotionInfo | None:
    """Read only KKVMDPlay's value from the final scene KKEx map."""

    try:
        file_size = target.stat().st_size
        start = max(0, min(int(start), file_size))
        end = max(start, min(int(end), file_size))
        with target.open("rb") as handle:
            block = _find_scene_kkex_block(handle, start, end, None)
            if block is None:
                return None
            data_start, data_end = block
            container = _stream_msgpack_container(handle, data_start, data_end)
            if container is None or container[0] != "map":
                return None
            _kind, count, cursor = container
            for _ in range(count):
                key_start = cursor
                key_end = _stream_msgpack_value_end(handle, key_start, data_end)
                key = _decode_stream_msgpack_key(handle, key_start, key_end, data_end)
                value_start = key_end
                value_end = _stream_msgpack_value_end(handle, value_start, data_end)
                if key.casefold() == "kkvmdplayextsave":
                    value_size = value_end - value_start
                    if value_size > 8 * 1024 * 1024:
                        return None
                    value = _stream_read(handle, value_start, value_size, data_end)
                    return analyze_scene_auto_motion([], extra_bytes=value)
                cursor = value_end
            return SceneAutoMotionInfo()
    except Exception:
        return None


def inspect_scene_timeline_stream(
    path: str | Path,
    *,
    png_size: int = 0,
    extra_size: int | None = None,
    cancel: Callable[[], bool] | None = None,
) -> SceneTimelineInfo:
    """Locate and parse Timeline XML without loading the full card payload.

    Repository cleanup only needs the real Timeline payload for static/dynamic
    grouping.  Running the richer SFX heuristics over hundreds of megabytes of
    appended scene data is unnecessary and can monopolize the Python GIL.  This
    scanner reads bounded chunks, finds the Timeline marker with a small
    overlap, and then analyzes only the XML-bearing tail.
    """

    target = Path(path)
    try:
        file_size = target.stat().st_size
    except Exception as exc:
        return SceneTimelineInfo(
            classification="unknown",
            classification_confidence="low",
            parse_error=str(exc),
            warnings=[tr("timeline.warning.unreadable")],
        )
    if png_size <= 0:
        payload = read_png_payload(target, keep_png_bytes=False, extra_read_limit=0)
        if not payload.is_png:
            return SceneTimelineInfo(
                classification="unknown",
                classification_confidence="low",
                parse_error=payload.error or tr("timeline.error.not_png"),
                warnings=[tr("timeline.warning.unreadable")],
            )
        png_size = int(payload.png_size or 0)
        extra_size = int(payload.extra_size or 0)
    start = max(0, min(int(png_size or 0), file_size))
    end = file_size if extra_size is None else min(file_size, start + max(int(extra_size or 0), 0))
    if end <= start:
        return SceneTimelineInfo(classification="static", timeline_present=False)

    indexed = _inspect_scene_timeline_kkex_index(target, start, end, cancel)
    if indexed is not None:
        return indexed

    marker_token = b"timeline"
    scene_token = b"sceneInfo"
    overlap_size = 128
    marker_offset = -1
    try:
        with target.open("rb") as handle:
            handle.seek(start)
            cursor = start
            overlap = b""
            while cursor < end:
                if cancel is not None and cancel():
                    return SceneTimelineInfo(
                        classification="unknown",
                        classification_confidence="low",
                        parse_error="cancelled",
                    )
                chunk = handle.read(min(TIMELINE_STREAM_CHUNK_BYTES, end - cursor))
                if not chunk:
                    break
                window = overlap + chunk
                window_start = cursor - len(overlap)
                search_at = 0
                while True:
                    marker = window.find(marker_token, search_at)
                    if marker < 0:
                        break
                    scene = window.find(
                        scene_token,
                        marker + len(marker_token),
                        min(len(window), marker + 80),
                    )
                    if scene >= 0:
                        marker_offset = window_start + marker
                        break
                    search_at = marker + len(marker_token)
                if marker_offset >= 0:
                    break
                overlap = window[-overlap_size:]
                cursor += len(chunk)

            if marker_offset < 0:
                return SceneTimelineInfo(classification="static", timeline_present=False)
            handle.seek(marker_offset)
            candidate = handle.read(
                min(end - marker_offset, MAX_TIMELINE_XML_BYTES + 512)
            )
    except Exception as exc:
        return SceneTimelineInfo(
            classification="unknown",
            classification_confidence="low",
            parse_error=str(exc),
            warnings=[tr("timeline.warning.unreadable")],
        )

    xml, extract_error = _extract_timeline_xml(candidate)
    if extract_error:
        return SceneTimelineInfo(
            classification="unknown",
            classification_confidence="low",
            parse_error=extract_error,
            warnings=[tr("timeline.warning.unreadable")],
        )
    if not xml:
        return SceneTimelineInfo(classification="static", timeline_present=False)
    # Analyze only the extracted XML.  The synthetic prefix preserves the
    # established parser and classification semantics without rescanning all
    # binary scene data for unrelated SFX metadata.
    return analyze_scene_timeline_bytes(b"timeline sceneInfo " + xml)


def format_timeline_duration(seconds: float, *, known: bool = True) -> str:
    if not known:
        return "-"
    total = max(0, int(float(seconds or 0.0)))
    return f"{total // 60}m{total % 60:02d}"


def timeline_filename_token(info: SceneTimelineInfo) -> str:
    if info.classification == "static":
        return "static"
    if info.classification == "dynamic":
        return (
            f"dynamic;{format_timeline_duration(info.duration_seconds)}"
            if info.duration_known
            else "dynamic"
        )
    if info.classification == "animation":
        return (
            format_timeline_duration(info.duration_seconds)
            if info.duration_known
            else "animation"
        )
    return "unknown"


__all__ = [
    "SceneAutoMotionInfo",
    "SceneTimelineInfo",
    "TimelineClassification",
    "TimelineConfidence",
    "analyze_scene_auto_motion",
    "analyze_scene_timeline_bytes",
    "format_timeline_duration",
    "inspect_scene_auto_motion",
    "inspect_scene_timeline",
    "inspect_scene_timeline_stream",
    "timeline_filename_token",
]
