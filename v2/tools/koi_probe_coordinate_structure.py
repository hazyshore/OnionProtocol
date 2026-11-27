from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_loader.character_data import KoiCharacterData  # noqa: E402
from core.koi_loader.custom_coordinate_parser import (  # noqa: E402
    _decode_nested_msgpack,
    _read_prefixed_chunks,
    _to_int,
    parse_character_card_ids,
)


def _type_name(value: Any) -> str:
    if isinstance(value, dict):
        return f"dict[{len(value)}]"
    if isinstance(value, (list, tuple)):
        return f"list[{len(value)}]"
    return type(value).__name__


def _small_int(value: Any) -> int | None:
    item = _to_int(value)
    if item is None:
        return None
    if -1 <= item <= 100000:
        return int(item)
    return None


def _walk(value: Any, path: str = "$", *, depth: int = 0, max_depth: int = 8):
    yield path, value
    if depth >= max_depth:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(item, f"{path}.{key}", depth=depth + 1, max_depth=max_depth)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _walk(item, f"{path}[{index}]", depth=depth + 1, max_depth=max_depth)


def _preview(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _preview(v) for k, v in list(value.items())[:8]}
    if isinstance(value, (list, tuple)):
        return [_preview(v) for v in list(value)[:12]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _int_sequences(obj: Any, *, lengths: set[int] = {4, 7, 8, 9, 10, 20}) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for path, value in _walk(obj, max_depth=10):
        if not isinstance(value, (list, tuple)):
            continue
        ints = [_small_int(item) for item in value]
        if not ints:
            continue
        prefix_len = 0
        for item in ints:
            if item is None:
                break
            prefix_len += 1
        if prefix_len in lengths or prefix_len >= 9:
            seq = [int(item) for item in ints[:prefix_len] if item is not None]
            found.append(
                {
                    "path": path,
                    "length": prefix_len,
                    "non_zero": sum(1 for item in seq if item),
                    "values": seq[:40],
                }
            )
    found.sort(key=lambda item: (item["length"], item["non_zero"], item["path"]), reverse=True)
    return found


def _key_paths(obj: Any, needles: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path, value in _walk(obj, max_depth=10):
        text = path.lower()
        if any(needle in text for needle in needles):
            out.append({"path": path, "type": _type_name(value), "preview": _preview(value)})
    return out[:80]


def _load_coordinate_chunks(path: str | Path) -> list[Any]:
    card = KoiCharacterData.load(path)
    block = card.blocks.get("Coordinate")
    if block is None:
        return []
    chunks = _read_prefixed_chunks(block.raw, expected=7)
    return [_decode_nested_msgpack(item) for item in chunks]


def probe_card(path: str | Path) -> dict[str, Any]:
    parsed = parse_character_card_ids(path)
    chunks = _load_coordinate_chunks(path)
    sets = parsed.coordinate.sets
    return {
        "path": str(path),
        "hair_ids": parsed.custom.hair.part_ids,
        "chunk_count": len(chunks),
        "chunk_types": [_type_name(item) for item in chunks],
        "parsed_sets": [item.to_dict() for item in sets],
        "chunk_summaries": [
            {
                "index": index,
                "type": _type_name(item),
                "preview": _preview(item),
                "int_sequences": _int_sequences(item)[:40],
                "key_paths": _key_paths(item, ("cloth", "clothes", "part", "sub", "access", "acs", "id")),
            }
            for index, item in enumerate(chunks)
        ],
    }


def _sequence_key(item: dict[str, Any]) -> tuple[str, tuple[int, ...]]:
    return str(item.get("path") or ""), tuple(int(v) for v in item.get("values") or [])


def diff_probe(base: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    out: list[dict[str, Any]] = []
    for index, (a, b) in enumerate(zip(base.get("chunk_summaries") or [], other.get("chunk_summaries") or [])):
        a_map = {_sequence_key(item): item for item in a.get("int_sequences") or []}
        b_map = {_sequence_key(item): item for item in b.get("int_sequences") or []}
        changed = []
        for key, b_item in b_map.items():
            a_item = a_map.get(key)
            if a_item is None:
                changed.append({"kind": "added", "path": b_item["path"], "values": b_item["values"]})
            elif a_item.get("values") != b_item.get("values"):
                changed.append(
                    {
                        "kind": "changed",
                        "path": b_item["path"],
                        "base": a_item.get("values"),
                        "other": b_item.get("values"),
                    }
                )
        if changed:
            out.append({"chunk": index, "changed_sequences": changed[:40]})
    return {"base": base.get("path"), "other": other.get("path"), "chunks": out}


def main() -> None:
    parser = argparse.ArgumentParser(description="Probe KK/KKS character Coordinate block structure.")
    parser.add_argument("cards", nargs="+", help="Character card PNG paths.")
    parser.add_argument("-o", "--output", default="coordinate_probe_report.json", help="Output JSON path.")
    args = parser.parse_args()

    probes = [probe_card(path) for path in args.cards]
    diffs = [diff_probe(probes[0], item) for item in probes[1:]] if len(probes) > 1 else []
    data = {"cards": probes, "diffs": diffs}
    output = Path(args.output)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {output} | cards={len(probes)}")
    for probe in probes:
        parsed = probe.get("parsed_sets") or []
        non_empty = sum(1 for item in parsed if item.get("clothes_part_ids") or item.get("accessory_ids"))
        print(f"- {Path(probe['path']).name}: chunks={probe['chunk_count']} parsed_sets={len(parsed)} non_empty_sets={non_empty}")


if __name__ == "__main__":
    main()
