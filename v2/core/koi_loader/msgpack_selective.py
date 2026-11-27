from __future__ import annotations

from collections.abc import Iterator

import msgpack


class MsgpackSpanError(ValueError):
    pass


def _require(view: memoryview, start: int, size: int) -> None:
    if start < 0 or size < 0 or start + size > len(view):
        raise MsgpackSpanError("truncated MessagePack value")


def _length(view: memoryview, start: int, size: int) -> int:
    _require(view, start, size)
    return int.from_bytes(view[start : start + size], "big")


def _container(view: memoryview, start: int) -> tuple[str, int, int] | None:
    _require(view, start, 1)
    marker = int(view[start])
    if 0x80 <= marker <= 0x8F:
        return "map", marker & 0x0F, start + 1
    if 0x90 <= marker <= 0x9F:
        return "array", marker & 0x0F, start + 1
    if marker == 0xDC:
        return "array", _length(view, start + 1, 2), start + 3
    if marker == 0xDD:
        return "array", _length(view, start + 1, 4), start + 5
    if marker == 0xDE:
        return "map", _length(view, start + 1, 2), start + 3
    if marker == 0xDF:
        return "map", _length(view, start + 1, 4), start + 5
    return None


def msgpack_value_end(blob, start: int = 0, *, _depth: int = 0) -> int:
    """Return the exclusive end of one MessagePack value without decoding it."""
    if _depth > 512:
        raise MsgpackSpanError("MessagePack nesting is too deep")
    view = blob if isinstance(blob, memoryview) else memoryview(blob)
    _require(view, start, 1)
    marker = int(view[start])
    container = _container(view, start)
    if container is not None:
        kind, count, position = container
        values = count * 2 if kind == "map" else count
        for _ in range(values):
            position = msgpack_value_end(view, position, _depth=_depth + 1)
        return position
    if marker <= 0x7F or marker >= 0xE0 or marker in {0xC0, 0xC2, 0xC3}:
        return start + 1
    if 0xA0 <= marker <= 0xBF:
        end = start + 1 + (marker & 0x1F)
        _require(view, start, end - start)
        return end

    fixed_sizes = {
        0xCA: 4,
        0xCB: 8,
        0xCC: 1,
        0xCD: 2,
        0xCE: 4,
        0xCF: 8,
        0xD0: 1,
        0xD1: 2,
        0xD2: 4,
        0xD3: 8,
        0xD4: 2,
        0xD5: 3,
        0xD6: 5,
        0xD7: 9,
        0xD8: 17,
    }
    if marker in fixed_sizes:
        end = start + 1 + fixed_sizes[marker]
        _require(view, start, end - start)
        return end

    length_formats = {
        0xC4: (1, 0),
        0xC5: (2, 0),
        0xC6: (4, 0),
        0xC7: (1, 1),
        0xC8: (2, 1),
        0xC9: (4, 1),
        0xD9: (1, 0),
        0xDA: (2, 0),
        0xDB: (4, 0),
    }
    if marker in length_formats:
        prefix_size, extra_size = length_formats[marker]
        data_size = _length(view, start + 1, prefix_size)
        end = start + 1 + prefix_size + extra_size + data_size
        _require(view, start, end - start)
        return end
    raise MsgpackSpanError(f"unsupported MessagePack marker 0x{marker:02x}")


def unpack_msgpack_span(blob, start: int, end: int):
    view = blob if isinstance(blob, memoryview) else memoryview(blob)
    _require(view, start, end - start)
    return msgpack.unpackb(
        bytes(view[start:end]),
        raw=False,
        strict_map_key=False,
    )


def iter_msgpack_map_entries(
    blob,
    start: int = 0,
) -> Iterator[tuple[object, int, int]]:
    """Yield decoded keys and undecoded value spans from one MessagePack map."""
    view = blob if isinstance(blob, memoryview) else memoryview(blob)
    container = _container(view, start)
    if container is None or container[0] != "map":
        return
    _kind, count, position = container
    for _ in range(count):
        key_start = position
        key_end = msgpack_value_end(view, key_start)
        key = unpack_msgpack_span(view, key_start, key_end)
        value_start = key_end
        value_end = msgpack_value_end(view, value_start)
        yield key, value_start, value_end
        position = value_end


def find_msgpack_map_value_spans(
    blob,
    target_key: str,
    *,
    start: int = 0,
) -> list[tuple[int, int]]:
    """Find named map values recursively while skipping binary payload bodies."""
    view = blob if isinstance(blob, memoryview) else memoryview(blob)
    target = str(target_key).casefold()
    found: list[tuple[int, int]] = []

    def visit(position: int, depth: int) -> None:
        if depth > 512:
            raise MsgpackSpanError("MessagePack nesting is too deep")
        container = _container(view, position)
        if container is None:
            return
        kind, count, cursor = container
        if kind == "array":
            for _ in range(count):
                value_start = cursor
                cursor = msgpack_value_end(view, value_start, _depth=depth + 1)
                visit(value_start, depth + 1)
            return
        for _ in range(count):
            key_start = cursor
            key_end = msgpack_value_end(view, key_start, _depth=depth + 1)
            try:
                key = unpack_msgpack_span(view, key_start, key_end)
            except Exception:
                key = ""
            value_start = key_end
            value_end = msgpack_value_end(view, value_start, _depth=depth + 1)
            if str(key).casefold() == target:
                found.append((value_start, value_end))
            else:
                visit(value_start, depth + 1)
            cursor = value_end

    visit(start, 0)
    return found
