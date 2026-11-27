from __future__ import annotations


from app.i18n import tr
import hashlib
import struct
from pathlib import Path
from typing import Iterable, List

from .models import PngChunk, PngPayload

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def file_sha256(path: Path, limit_mb: int = 512) -> str:
    path = Path(path)
    try:
        if path.stat().st_size > limit_mb * 1024 * 1024:
            return ""
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
        return h.hexdigest()
    except Exception:
        return ""


def read_head(path: Path, size: int = 8) -> bytes:
    with Path(path).open("rb") as f:
        return f.read(size)


def is_png(path: Path) -> bool:
    try:
        return read_head(Path(path), len(PNG_SIGNATURE)) == PNG_SIGNATURE
    except Exception:
        return False


def parse_png_bytes(data: bytes, path: str = "") -> PngPayload:
    payload = PngPayload(path=path, is_png=False)
    if not data.startswith(PNG_SIGNATURE):
        payload.error = tr("report.inspect_scene_card.text_edeb0a2677")
        return payload

    payload.is_png = True
    pos = len(PNG_SIGNATURE)
    data_len = len(data)
    chunks: List[PngChunk] = []

    while pos + 12 <= data_len:
        try:
            length = int.from_bytes(data[pos:pos + 4], "big")
            raw_type = data[pos + 4:pos + 8]
            chunk_type = raw_type.decode("ascii", errors="replace")
        except Exception as exc:
            payload.error = tr("report.parse_png_bytes.text_9b3527c5ac", value1=exc)
            return payload

        data_offset = pos + 8
        crc_offset = data_offset + length
        chunk_end = crc_offset + 4
        if length < 0 or chunk_end > data_len:
            payload.error = tr("report.parse_png_bytes.text_866af19628")
            return payload

        chunks.append(PngChunk(chunk_type, pos, length, data_offset, crc_offset))
        if raw_type == b"IEND":
            payload.iend_offset = pos
            payload.chunks = chunks
            payload.png_bytes = data[:chunk_end]
            payload.extra_bytes = data[chunk_end:]
            payload.png_size = len(payload.png_bytes)
            payload.extra_size = len(payload.extra_bytes)
            return payload
        pos = chunk_end

    payload.chunks = chunks
    payload.error = tr("report.parse_png_bytes.text_260f04ba09")
    return payload


def read_png_payload(
    path: Path,
    max_size_mb: int = 1024,
    *,
    keep_png_bytes: bool = True,
    extra_read_limit: int | None = None,
) -> PngPayload:
    path = Path(path)
    try:
        size = path.stat().st_size
        if size > max_size_mb * 1024 * 1024:
            return PngPayload(path=str(path), is_png=False, error=tr("report.read_png_payload.text_e1e75f1ef4", value1=size))
        if not keep_png_bytes:
            with path.open("rb") as f:
                signature = f.read(len(PNG_SIGNATURE))
                if signature != PNG_SIGNATURE:
                    return PngPayload(path=str(path), is_png=False, error=tr("report.inspect_scene_card.text_edeb0a2677"))

                payload = PngPayload(path=str(path), is_png=True)
                pos = len(PNG_SIGNATURE)
                chunks: List[PngChunk] = []
                while pos + 12 <= size:
                    header = f.read(8)
                    if len(header) != 8:
                        payload.error = tr("report.read_png_payload.text_65e945caef")
                        payload.chunks = chunks
                        return payload
                    length = int.from_bytes(header[:4], "big")
                    raw_type = header[4:8]
                    data_offset = pos + 8
                    crc_offset = data_offset + length
                    chunk_end = crc_offset + 4
                    if chunk_end > size:
                        payload.error = tr("report.parse_png_bytes.text_866af19628")
                        payload.chunks = chunks
                        return payload
                    chunk_type = raw_type.decode("ascii", errors="replace")
                    chunks.append(PngChunk(chunk_type, pos, length, data_offset, crc_offset))
                    if raw_type == b"IEND":
                        f.seek(length + 4, 1)
                        payload.iend_offset = pos
                        payload.chunks = chunks
                        payload.png_size = chunk_end
                        payload.extra_size = max(0, size - chunk_end)
                        payload.png_bytes = b""
                        if payload.extra_size:
                            read_size = payload.extra_size
                            if extra_read_limit is not None:
                                read_size = max(0, min(read_size, int(extra_read_limit)))
                            payload.extra_bytes = f.read(read_size) if read_size else b""
                        return payload
                    f.seek(length + 4, 1)
                    pos = chunk_end
                payload.chunks = chunks
                payload.error = tr("report.parse_png_bytes.text_260f04ba09")
                return payload
        data = path.read_bytes()
    except Exception as exc:
        return PngPayload(path=str(path), is_png=False, error=tr("report.read_png_payload.text_b1a774d8cd", value1=exc))
    return parse_png_bytes(data, str(path))


def extend_png_payload_extra(path: Path, payload: PngPayload, extra_read_limit: int) -> PngPayload:
    """Continue reading appended PNG data without rereading bytes already loaded."""
    if not payload.is_png or payload.extra_size <= len(payload.extra_bytes):
        return payload
    read_total = min(max(int(extra_read_limit or 0), 0), payload.extra_size)
    remaining = read_total - len(payload.extra_bytes)
    if remaining <= 0:
        return payload
    try:
        with Path(path).open("rb") as handle:
            handle.seek(payload.png_size + len(payload.extra_bytes))
            payload.extra_bytes += handle.read(remaining)
    except Exception as exc:
        payload.error = tr("report.read_png_payload.text_b1a774d8cd", value1=exc)
    return payload


def find_png_extra(data: bytes) -> bytes:
    return parse_png_bytes(data).extra_bytes if data.startswith(PNG_SIGNATURE) else b""


def split_png_file(path: Path) -> tuple[bytes, bytes]:
    payload = read_png_payload(path)
    return payload.png_bytes, payload.extra_bytes
