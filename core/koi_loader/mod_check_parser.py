from __future__ import annotations

import mmap
from pathlib import Path

from .dependency_reader import (
    extract_kkex_uar_requirements_from_bytes,
    extract_structured_requirements_from_kkex_data,
    extract_structured_requirements_from_card,
    extract_zipmod_requirements_from_bytes,
    extract_zipmod_requirements_from_file,
    filter_zipmod_requirements,
    has_formal_uar_requirements,
)
from .character_data import locate_card_block_from_path
from .material_shader_resolver import (
    MATERIAL_EDITOR_PLUGIN_GUID,
    extract_material_shader_requirements_from_kkex_data,
)
from .models import MaterialShaderRequirement, ModRequirement
from .msgpack_selective import (
    find_msgpack_map_value_spans,
    iter_msgpack_map_entries,
    unpack_msgpack_span,
)
from .png_reader import read_png_payload

MOD_CHECK_MODID_MARKERS = (b"ModID", b"modid", b"MODID", b"ModId", b"modId")
_UAR_PLUGIN_KEYS = {
    "com.bepis.sideloader.universalautoresolver",
    "ec.core.sideloader.universalautoresolver",
    "com.bepis.bepinex.sideloader",
}


def _extract_selective_kkex_data(
    blob: memoryview,
) -> tuple[list[ModRequirement], list[MaterialShaderRequirement]]:
    requirements: dict[str, ModRequirement] = {}
    shaders: dict[str, MaterialShaderRequirement] = {}
    for raw_key, value_start, value_end in iter_msgpack_map_entries(blob):
        key = str(raw_key or "").strip()
        normalized = key.casefold()
        if normalized in _UAR_PLUGIN_KEYS or "universalautoresolver" in normalized:
            try:
                plugin_value = unpack_msgpack_span(blob, value_start, value_end)
                extracted = extract_structured_requirements_from_kkex_data(
                    {key: plugin_value}
                )
            except Exception:
                extracted = []
            for requirement in extracted:
                requirements[requirement.guid] = requirement
        if normalized != MATERIAL_EDITOR_PLUGIN_GUID:
            continue
        try:
            spans = find_msgpack_map_value_spans(
                blob,
                "MaterialShaderList",
                start=value_start,
            )
        except Exception:
            spans = []
        for shader_start, shader_end in spans:
            try:
                packed_list = unpack_msgpack_span(blob, shader_start, shader_end)
                extracted_shaders = extract_material_shader_requirements_from_kkex_data(
                    {
                        MATERIAL_EDITOR_PLUGIN_GUID: [
                            "",
                            {"MaterialShaderList": packed_list},
                        ]
                    }
                )
            except Exception:
                continue
            for shader in extracted_shaders:
                shaders[shader.shader_name.casefold()] = shader
    return (
        [requirements[guid] for guid in sorted(requirements)],
        [shaders[name] for name in sorted(shaders)],
    )


def parse_card_mod_requirements_fast(path: str | Path, *, use_structured_fallback: bool = False) -> list[ModRequirement]:
    """Fast, zipmod-only dependency extraction for the Mod missing queue.

    This intentionally avoids character-card/game detection and deep KKEx parsing
    by default so it can run safely in a worker process without importing UI code.
    """
    try:
        payload = read_png_payload(Path(path), keep_png_bytes=False)
    except Exception:
        return []
    blob = payload.extra_bytes or b""
    if not blob:
        return []
    if not any(marker in blob for marker in MOD_CHECK_MODID_MARKERS):
        return []

    by_guid: dict[str, ModRequirement] = {}
    if use_structured_fallback:
        structured = filter_zipmod_requirements(extract_structured_requirements_from_card(Path(path)))
        for req in structured:
            by_guid[req.guid] = req
        if has_formal_uar_requirements(structured):
            return [by_guid[guid] for guid in sorted(by_guid)]

    for req in extract_zipmod_requirements_from_bytes(blob, source="queue_modid"):
        by_guid.setdefault(req.guid, req)

    return [by_guid[guid] for guid in sorted(by_guid)]


def parse_card_mod_requirements_fast_job(payload: tuple[int, str, bool]) -> tuple[int, str, list[ModRequirement], float, str]:
    import time

    index, path, use_structured_fallback = payload
    started = time.perf_counter()
    try:
        required = parse_card_mod_requirements_fast(path, use_structured_fallback=bool(use_structured_fallback))
        return int(index), str(path), list(required), time.perf_counter() - started, ""
    except Exception as exc:
        return int(index), str(path), [], time.perf_counter() - started, str(exc)


def parse_card_mod_requirements_fast_batch(
    payloads: list[tuple[int, str, bool]],
) -> list[tuple[int, str, list[ModRequirement], float, str]]:
    return [parse_card_mod_requirements_fast_job(payload) for payload in payloads]


def parse_card_mod_check_data(
    path: str | Path,
    *,
    use_structured_fallback: bool = True,
    file_type: str = "",
    raise_errors: bool = False,
) -> tuple[list[ModRequirement], list[MaterialShaderRequirement]]:
    """Read a regular card once and extract zipmod plus Shader requirements."""
    by_guid: dict[str, ModRequirement] = {}
    shaders: list[MaterialShaderRequirement] = []
    kind = str(file_type or "").strip().lower()
    try:
        payload = read_png_payload(
            Path(path),
            keep_png_bytes=False,
            extra_read_limit=None if kind == "coordinate" else 0,
        )
    except Exception:
        if raise_errors:
            raise
        return [], []
    if not payload.is_png:
        if raise_errors:
            raise ValueError(str(getattr(payload, "error", "") or "invalid PNG card"))
        return [], []
    blob = payload.extra_bytes or b""

    if use_structured_fallback:
        if kind == "coordinate" or b"KoiKatuClothes" in blob:
            for req in extract_kkex_uar_requirements_from_bytes(
                blob, source="coordinate_kkex"
            ):
                by_guid[req.guid] = req
        else:
            try:
                block_offset, block_size, _extra_offset = locate_card_block_from_path(
                    path,
                    "KKEx",
                    png_payload=payload,
                )
                if block_offset > 0 and block_size > 0:
                    with Path(path).open("rb") as stream:
                        with mmap.mmap(
                            stream.fileno(),
                            length=0,
                            access=mmap.ACCESS_READ,
                        ) as mapped:
                            kkex_view = memoryview(mapped)[
                                block_offset : block_offset + block_size
                            ]
                            try:
                                extracted, shaders = _extract_selective_kkex_data(
                                    kkex_view
                                )
                                for req in extracted:
                                    by_guid[req.guid] = req
                            finally:
                                kkex_view.release()
            except Exception:
                pass
        if has_formal_uar_requirements(by_guid.values()):
            return [by_guid[guid] for guid in sorted(by_guid)], shaders

    if any(marker in blob for marker in MOD_CHECK_MODID_MARKERS):
        for req in extract_zipmod_requirements_from_bytes(
            blob, source="queue_modid"
        ):
            by_guid.setdefault(req.guid, req)
    if kind != "coordinate":
        # Legacy character cards can place strict ModID records outside KKEx.
        # Keep the old whole-card semantics, but scan in chunks instead of
        # materializing hundreds of megabytes as one bytes object.
        for req in extract_zipmod_requirements_from_file(
            path,
            start_offset=int(getattr(payload, "png_size", 0) or 0),
            source="queue_modid",
        ):
            by_guid.setdefault(req.guid, req)
    return [by_guid[guid] for guid in sorted(by_guid)], shaders


def parse_card_mod_check_data_job(
    payload: tuple[int, str, bool, str],
) -> tuple[
    int,
    str,
    list[ModRequirement],
    list[MaterialShaderRequirement],
    float,
    str,
]:
    import time

    index, path, use_structured_fallback, file_type = payload
    started = time.perf_counter()
    try:
        required, shaders = parse_card_mod_check_data(
            path,
            use_structured_fallback=bool(use_structured_fallback),
            file_type=file_type,
            raise_errors=True,
        )
        return (
            int(index),
            str(path),
            list(required),
            list(shaders),
            time.perf_counter() - started,
            "",
        )
    except Exception as exc:
        return (
            int(index),
            str(path),
            [],
            [],
            time.perf_counter() - started,
            str(exc),
        )


def parse_card_mod_check_data_batch(
    payloads: list[tuple[int, str, bool, str]],
) -> list[
    tuple[
        int,
        str,
        list[ModRequirement],
        list[MaterialShaderRequirement],
        float,
        str,
    ]
]:
    return [parse_card_mod_check_data_job(payload) for payload in payloads]
