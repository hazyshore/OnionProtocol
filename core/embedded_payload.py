import hashlib
import re
import struct
from pathlib import Path

from app.constants import SYSTEM_ENCODING


SUPPORTED_MEDIA_SHELL_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".mp4", ".mp3", ".wav", ".bmp", ".avi"}


def iter_signature_offsets(file_path, signature, max_hits=20, chunk_size=4 * 1024 * 1024):
    signature = bytes(signature)
    if not signature:
        return
    overlap_size = max(0, len(signature) - 1)
    overlap = b""
    offset = 0
    hits = 0
    with open(file_path, "rb") as handle:
        while hits < max_hits:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            data = overlap + chunk
            base_offset = offset - len(overlap)
            start = 0
            while hits < max_hits:
                index = data.find(signature, start)
                if index < 0:
                    break
                absolute = base_offset + index
                if absolute >= 0:
                    hits += 1
                    yield absolute
                start = index + 1
            overlap = data[-overlap_size:] if overlap_size else b""
            offset += len(chunk)


def decode_zip_name(raw_name, flags=0):
    encodings = ["utf-8"] if flags & 0x0800 else ["utf-8", "gbk", "cp936", SYSTEM_ENCODING, "cp437"]
    for encoding in encodings:
        try:
            return raw_name.decode(encoding)
        except Exception:
            continue
    return raw_name.decode("utf-8", errors="replace")


def parse_zip64_sizes(extra, needs_uncompressed, needs_compressed):
    index = 0
    uncompressed_size = None
    compressed_size = None
    while index + 4 <= len(extra):
        header_id, data_size = struct.unpack_from("<HH", extra, index)
        index += 4
        data = extra[index:index + data_size]
        index += data_size
        if header_id != 0x0001:
            continue
        data_index = 0
        if needs_uncompressed and data_index + 8 <= len(data):
            uncompressed_size = struct.unpack_from("<Q", data, data_index)[0]
            data_index += 8
        if needs_compressed and data_index + 8 <= len(data):
            compressed_size = struct.unpack_from("<Q", data, data_index)[0]
        break
    return uncompressed_size, compressed_size


def find_zip_central_directory_offset(file_path, zip_start, file_size):
    with open(file_path, "rb") as handle:
        search_size = min(128 * 1024 * 1024, max(0, file_size - zip_start))
        handle.seek(file_size - search_size)
        data = handle.read(search_size)
    marker = b"PK\x01\x02"
    index = data.find(marker)
    while index >= 0:
        absolute = file_size - search_size + index
        if absolute > zip_start:
            return absolute
        index = data.find(marker, index + 1)
    return None


def infer_stored_zip_entry_size(file_path, zip_start, data_start, file_size):
    """兼容带 data descriptor 的 ZIP：本地头未写大小时，从后续中央目录推断。"""
    central_offset = find_zip_central_directory_offset(file_path, zip_start, file_size)
    if central_offset and central_offset > data_start:
        return central_offset - data_start
    return None


def parse_zip_local_entry(file_path, offset, file_size):
    with open(file_path, "rb") as handle:
        handle.seek(offset)
        header = handle.read(30)
        if len(header) != 30:
            return None
        (
            signature,
            _version_needed,
            flags,
            compression_method,
            _mod_time,
            _mod_date,
            _crc32,
            compressed_size,
            uncompressed_size,
            file_name_length,
            extra_length,
        ) = struct.unpack("<IHHHHHIIIHH", header)
        if signature != 0x04034B50:
            return None
        raw_name = handle.read(file_name_length)
        extra = handle.read(extra_length)
        if len(raw_name) != file_name_length or len(extra) != extra_length:
            return None
        needs_uncompressed = uncompressed_size == 0xFFFFFFFF
        needs_compressed = compressed_size == 0xFFFFFFFF
        if needs_uncompressed or needs_compressed:
            zip64_uncompressed, zip64_compressed = parse_zip64_sizes(extra, needs_uncompressed, needs_compressed)
            if zip64_uncompressed is not None:
                uncompressed_size = zip64_uncompressed
            if zip64_compressed is not None:
                compressed_size = zip64_compressed
        data_start = offset + 30 + file_name_length + extra_length
        if data_start < 0 or data_start > file_size:
            return None
        if compressed_size in (None, 0, 0xFFFFFFFF):
            compressed_size = infer_stored_zip_entry_size(file_path, offset, data_start, file_size)
        if compressed_size in (None, 0) or data_start + compressed_size > file_size:
            return None
        name = Path(decode_zip_name(raw_name, flags)).name or "embedded_payload"
        return {
            "offset": offset,
            "data_start": data_start,
            "compressed_size": int(compressed_size),
            "uncompressed_size": int(uncompressed_size) if uncompressed_size != 0xFFFFFFFF else int(compressed_size),
            "compression_method": compression_method,
            "name": name,
        }


def is_supported_embedded_payload_name(name):
    lower_name = str(name or "").lower()
    if lower_name.endswith((".7z", ".rar", ".zip")):
        return True
    if re.search(r"\.7z\.\d{3}$", lower_name):
        return True
    if re.search(r"\.part\d+\.rar$", lower_name):
        return True
    if re.search(r"\.r\d{2,3}$", lower_name):
        return True
    if re.search(r"\.z\d{2,3}$", lower_name):
        return True
    return False


def embedded_payload_target_name(entry, payload_head):
    raw_name = Path(entry.get("name") or "embedded_payload").name
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw_name).strip(" .")
    if not cleaned:
        cleaned = "embedded_payload"
    if is_supported_embedded_payload_name(cleaned):
        return cleaned
    if payload_head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return f"{cleaned}.7z"
    if payload_head.startswith(b"Rar!\x1a\x07"):
        return f"{cleaned}.rar"
    if payload_head.startswith(b"PK\x03\x04"):
        return f"{cleaned}.zip"
    return cleaned


def embedded_split_group_dir(source_path, out_dir):
    """Keep disguised split volumes from different source folders separated."""
    source_path = Path(source_path)
    out_dir = Path(out_dir)
    try:
        group_key = str(source_path.parent.resolve(strict=False)).lower()
    except Exception:
        group_key = str(source_path.parent).lower()
    digest = hashlib.sha1(group_key.encode("utf-8", errors="replace")).hexdigest()[:10]
    folder_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source_path.parent.name or "source").strip(" .")
    if not folder_name:
        folder_name = "source"
    folder_name = folder_name[:48]
    return out_dir / "__embedded_split_groups" / f"{folder_name}_{digest}"


def should_try_embedded_payload_first(file_path):
    return Path(file_path).suffix.lower() in SUPPORTED_MEDIA_SHELL_EXTENSIONS


def archive_signature_extension(filepath):
    with open(filepath, "rb") as handle:
        head = handle.read(8)
    if head.startswith(b"PK\x03\x04"):
        return ".zip"
    if head.startswith(b"Rar!\x1a\x07"):
        return ".rar"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return ".7z"
    return ""


def might_be_archive(filepath):
    path = Path(filepath)
    if path.stat().st_size < 100:
        return False
    with path.open("rb") as handle:
        head = handle.read(1024 * 512)
        if b"PK\x03\x04" in head or b"Rar!\x1a\x07" in head or b"7z\xbc\xaf\x27\x1c" in head:
            return True

        handle.seek(0, 2)
        size = handle.tell()
        if size > 1024 * 512:
            handle.seek(size - 1024 * 512)
            tail = handle.read()
            if b"PK\x03\x04" in tail or b"PK\x05\x06" in tail or b"Rar!\x1a\x07" in tail or b"7z\xbc\xaf\x27\x1c" in tail:
                return True
    return False
