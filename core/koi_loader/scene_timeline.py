"""Read-only Timeline metadata analysis for KK/KKS Studio scene cards.

The recognition heuristics are adapted, with permission, from
AX-MMD/kk-scene-wrapper 0.4.0.  OnionProtocol keeps the parser independent
from that package so scene analysis has no additional runtime dependency.
"""

from __future__ import annotations

import itertools
import math
import re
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
        anime_info = fields.get("anime_info")
        if not isinstance(anime_info, dict):
            continue
        values = (anime_info.get("group"), anime_info.get("category"), anime_info.get("no"))
        if any(isinstance(value, int) and value > 0 for value in values):
            count += 1
    return count


def _timeline_root(root: ET.Element, xml: bytes) -> bool:
    if b"timeline" in xml[: min(len(xml), 64 * 1024)].lower():
        return True
    return any("timeline" in str(value).lower() for value in root.attrib.values())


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
    "SceneTimelineInfo",
    "TimelineClassification",
    "TimelineConfidence",
    "analyze_scene_timeline_bytes",
    "format_timeline_duration",
    "inspect_scene_timeline",
    "inspect_scene_timeline_stream",
    "timeline_filename_token",
]
