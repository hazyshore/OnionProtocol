from __future__ import annotations

from pathlib import Path

from .dependency_reader import (
    extract_structured_requirements_from_card,
    extract_zipmod_requirements_from_bytes,
    filter_zipmod_requirements,
    has_formal_uar_requirements,
)
from .models import ModRequirement
from .png_reader import read_png_payload

MOD_CHECK_MODID_MARKERS = (b"ModID", b"modid", b"MODID", b"ModId", b"modId")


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
