

from app.i18n import tr
import base64
import hashlib
import hmac
import json
import os
import shutil
import struct
import time
from pathlib import Path


FOOTER_MAGIC = b"ONIONPKG1"
PLAINTEXT_MAGIC = b"OPM1"
FORMAT_NAME = "OnionProtocol.Package"
FORMAT_VERSION = 1
DEFAULT_CHUNK_SIZE = 4 * 1024 * 1024
DEFAULT_SCRYPT_PARAMS = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
BUILTIN_SECRET = b"OnionProtocol builtin package key v1; format privacy only"
IMAGE_KEY_DOMAIN = b"OnionProtocol image key material v1\0"
IMAGE_PASSWORD_KEY_DOMAIN = b"OnionProtocol image+password key material v1\0"


class OnionContainerError(Exception):
    """Base error for Onion package container operations."""


class OnionCryptoUnavailable(OnionContainerError):
    """Raised when the required crypto backend is not installed."""


class OnionPasswordRequired(OnionContainerError):
    """Raised when a password-protected Onion package is opened without a password."""


class OnionImageKeyRequired(OnionContainerError):
    """Raised when an image-key-protected Onion package is opened without an image key."""


class OnionDecryptError(OnionContainerError):
    """Raised when authentication, password validation, or payload verification fails."""


def _require_crypto():
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except Exception as exc:
        raise OnionCryptoUnavailable(tr("report.require_crypto.text_4cf2aed676")) from exc
    return Cipher, algorithms, modes


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(bytes(data)).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    raw = str(text or "").encode("ascii")
    raw += b"=" * ((4 - len(raw) % 4) % 4)
    return base64.urlsafe_b64decode(raw)


def _canonical_json(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _aad_dict(footer: dict) -> dict:
    return {
        key: footer[key]
        for key in (
            "format",
            "version",
            "algorithm",
            "kdf",
            "kdf_params",
            "salt",
            "nonce",
            "package_id",
            "part_index",
            "part_count",
            "payload_offset",
            "ciphertext_size",
            "key_fingerprint",
        )
        if key in footer
    }


def _image_key_material(image_key_path: str | Path | None, chunk_size: int = DEFAULT_CHUNK_SIZE) -> tuple[bytes, str]:
    if not image_key_path:
        raise OnionImageKeyRequired(tr("report.image_key_material.text_b2bc29c9ee"))
    path = Path(image_key_path)
    if not path.is_file():
        raise OnionImageKeyRequired(tr("report.image_key_material.text_bd3df5bba1"))

    raw_digest = hashlib.sha256()
    secret_digest = hashlib.sha256(IMAGE_KEY_DOMAIN)
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            raw_digest.update(chunk)
            secret_digest.update(chunk)
    return secret_digest.digest(), raw_digest.hexdigest()


def _normalize_key_mode(key_mode: str | None, password: str | None) -> str:
    text = str(key_mode or "").strip().lower().replace(" ", "")
    # i18n: exclude-start - legacy persisted key-mode aliases must remain readable
    aliases = {
        "": "password" if password else "builtin",
        "密码": "password",
        "password": "password",
        "图片": "image",
        "image": "image",
        "图片+密码": "image+password",
        "image+password": "image+password",
        "imagepassword": "image+password",
        "无密码": "builtin",
        "builtin": "builtin",
        "none": "builtin",
    }
    # i18n: exclude-end
    if text in aliases:
        return aliases[text]
    raise OnionDecryptError(tr("report.normalize_key_mode.text_cc2fc95f59", value1=key_mode))


def _derive_secret(password: str | None, mode: str, image_key_path: str | Path | None = None) -> tuple[bytes, str]:
    if mode == "password":
        if not password:
            raise OnionPasswordRequired(tr("report.derive_secret.text_74c29de804"))
        return str(password).encode("utf-8"), ""
    elif mode == "builtin":
        return BUILTIN_SECRET, ""
    elif mode == "image":
        image_secret, fingerprint = _image_key_material(image_key_path)
        return image_secret, fingerprint
    elif mode == "image+password":
        if not password:
            raise OnionPasswordRequired(tr("report.derive_secret.text_74c29de804"))
        image_secret, fingerprint = _image_key_material(image_key_path)
        secret = hashlib.sha256(
            IMAGE_PASSWORD_KEY_DOMAIN + image_secret + b"\0" + str(password).encode("utf-8")
        ).digest()
        return secret, fingerprint
    else:
        raise OnionDecryptError(tr("report.normalize_key_mode.text_cc2fc95f59", value1=mode))


def _derive_key(
    password: str | None,
    salt: bytes,
    mode: str,
    params: dict,
    image_key_path: str | Path | None = None,
) -> tuple[bytes, str]:
    secret, fingerprint = _derive_secret(password, mode, image_key_path)
    n = int(params.get("n", DEFAULT_SCRYPT_PARAMS["n"]))
    r = int(params.get("r", DEFAULT_SCRYPT_PARAMS["r"]))
    p = int(params.get("p", DEFAULT_SCRYPT_PARAMS["p"]))
    dklen = int(params.get("dklen", DEFAULT_SCRYPT_PARAMS["dklen"]))
    key = hashlib.scrypt(secret, salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=128 * 1024 * 1024)
    return key, fingerprint


def _sha256_file(path: Path, chunk_size: int = DEFAULT_CHUNK_SIZE) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def new_package_id() -> str:
    return _b64e(os.urandom(18))


def is_onion_package(path: str | Path) -> bool:
    return read_footer(path) is not None


def read_footer(path: str | Path) -> dict | None:
    path = Path(path)
    trailer_size = 4 + len(FOOTER_MAGIC)
    try:
        size = path.stat().st_size
        if size < trailer_size:
            return None
        with path.open("rb") as handle:
            handle.seek(size - trailer_size)
            raw_len = handle.read(4)
            magic = handle.read(len(FOOTER_MAGIC))
            if magic != FOOTER_MAGIC or len(raw_len) != 4:
                return None
            footer_len = struct.unpack("<I", raw_len)[0]
            if footer_len <= 0 or footer_len > 256 * 1024:
                return None
            footer_start = size - trailer_size - footer_len
            if footer_start < 0:
                return None
            handle.seek(footer_start)
            footer = json.loads(handle.read(footer_len).decode("utf-8"))
    except Exception:
        return None

    if footer.get("format") != FORMAT_NAME or int(footer.get("version", 0) or 0) != FORMAT_VERSION:
        return None
    try:
        payload_offset = int(footer.get("payload_offset", -1))
        ciphertext_size = int(footer.get("ciphertext_size", -1))
    except Exception:
        return None
    if payload_offset < 0 or ciphertext_size <= 0 or payload_offset + ciphertext_size > footer_start:
        return None
    footer["_footer_start"] = footer_start
    return footer


def seal_file_to_media(
    source: str | Path,
    media: str | Path,
    target: str | Path,
    *,
    password: str | None = "",
    key_mode: str | None = "",
    image_key_path: str | Path | None = None,
    package_id: str = "",
    part_index: int = 1,
    part_count: int = 1,
    payload_name: str = "",
    compression: str = "",
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    progress=None,
) -> Path:
    """Append an encrypted Onion payload to a media file.

    The media bytes are copied as-is, then the encrypted compressed volume is
    appended, followed by a compact footer. Original payload metadata lives
    inside the encrypted manifest, so generic archive tools do not see archive
    signatures or filenames.
    """
    Cipher, algorithms, modes = _require_crypto()
    source = Path(source)
    media = Path(media)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)

    source_size = source.stat().st_size
    media_size = media.stat().st_size
    manifest = {
        "payload_name": Path(payload_name or source.name).name,
        "payload_size": source_size,
        "payload_sha256": _sha256_file(source, chunk_size),
        "compression": compression,
        "created_at": int(time.time()),
    }
    manifest_blob = _canonical_json(manifest)
    plaintext_prefix = PLAINTEXT_MAGIC + struct.pack("<I", len(manifest_blob)) + manifest_blob
    ciphertext_size = len(plaintext_prefix) + source_size

    salt = os.urandom(16)
    nonce = os.urandom(12)
    mode = _normalize_key_mode(key_mode, password)
    kdf_params = dict(DEFAULT_SCRYPT_PARAMS)
    key, fingerprint = _derive_key(password, salt, mode, kdf_params, image_key_path)
    footer = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "algorithm": "AES-256-GCM",
        "kdf": mode,
        "kdf_params": kdf_params,
        "salt": _b64e(salt),
        "nonce": _b64e(nonce),
        "package_id": package_id or new_package_id(),
        "part_index": int(part_index),
        "part_count": int(part_count),
        "payload_offset": media_size,
        "ciphertext_size": ciphertext_size,
    }
    if fingerprint:
        footer["key_fingerprint"] = fingerprint[:16]
    aad = _canonical_json(_aad_dict(footer))

    cipher = Cipher(algorithms.AES(key), modes.GCM(nonce))
    encryptor = cipher.encryptor()
    encryptor.authenticate_additional_data(aad)

    written = 0
    with media.open("rb") as src_media, source.open("rb") as src_payload, target.open("wb") as dst:
        shutil.copyfileobj(src_media, dst, length=chunk_size)
        encrypted = encryptor.update(plaintext_prefix)
        dst.write(encrypted)
        written += len(plaintext_prefix)
        if progress:
            progress(written, ciphertext_size)
        while True:
            chunk = src_payload.read(chunk_size)
            if not chunk:
                break
            dst.write(encryptor.update(chunk))
            written += len(chunk)
            if progress:
                progress(written, ciphertext_size)
        dst.write(encryptor.finalize())
        footer["tag"] = _b64e(encryptor.tag)
        footer_blob = _canonical_json(footer)
        dst.write(footer_blob)
        dst.write(struct.pack("<I", len(footer_blob)))
        dst.write(FOOTER_MAGIC)

    return target


def _safe_payload_name(name: str) -> str:
    cleaned = "".join("_" if ch in '<>:"/\\|?*\x00\r\n\t' else ch for ch in str(name or "")).strip(" .")
    return cleaned or "onion_payload.bin"


def open_onion_package(
    source: str | Path,
    output_dir: str | Path,
    *,
    password: str | None = "",
    image_key_path: str | Path | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> tuple[Path, dict]:
    """Decrypt an Onion package and restore its compressed payload file."""
    Cipher, algorithms, modes = _require_crypto()
    source = Path(source)
    output_dir = Path(output_dir)
    footer = read_footer(source)
    if not footer:
        raise OnionContainerError(tr("report.open_onion_package.text_a04812d7b5"))

    salt = _b64d(footer.get("salt", ""))
    nonce = _b64d(footer.get("nonce", ""))
    tag = _b64d(footer.get("tag", ""))
    kdf_params = dict(footer.get("kdf_params") or DEFAULT_SCRYPT_PARAMS)
    key, _fingerprint = _derive_key(password, salt, str(footer.get("kdf", "")), kdf_params, image_key_path)
    aad = _canonical_json(_aad_dict(footer))

    cipher = Cipher(algorithms.AES(key), modes.GCM(nonce, tag))
    decryptor = cipher.decryptor()
    decryptor.authenticate_additional_data(aad)

    payload_offset = int(footer["payload_offset"])
    remaining = int(footer["ciphertext_size"])
    package_id = str(footer.get("package_id") or "package")
    package_dir = output_dir / "__onion_packages" / package_id[:24]
    package_dir.mkdir(parents=True, exist_ok=True)

    header = bytearray()
    manifest = None
    target_tmp = None
    target = None
    payload_digest = hashlib.sha256()
    payload_written = 0

    def consume_plaintext(data: bytes):
        nonlocal manifest, target_tmp, target, payload_written
        if not data:
            return
        view = memoryview(data)
        if manifest is None:
            header.extend(view)
            if len(header) < 8:
                return
            if bytes(header[:4]) != PLAINTEXT_MAGIC:
                raise OnionDecryptError(tr("report.consume_plaintext.text_875cdb9c22"))
            manifest_len = struct.unpack("<I", bytes(header[4:8]))[0]
            if manifest_len <= 0 or manifest_len > 1024 * 1024:
                raise OnionDecryptError(tr("report.consume_plaintext.text_29ac11bf9b"))
            total_header = 8 + manifest_len
            if len(header) < total_header:
                return
            manifest = json.loads(bytes(header[8:total_header]).decode("utf-8"))
            payload_name = _safe_payload_name(manifest.get("payload_name", "onion_payload.bin"))
            target = package_dir / payload_name
            target_tmp = target.with_name(target.name + ".decrypting")
            target_tmp.unlink(missing_ok=True)
            payload = bytes(header[total_header:])
            header.clear()
        else:
            payload = bytes(view)

        if payload:
            with target_tmp.open("ab") as dst:
                dst.write(payload)
            payload_digest.update(payload)
            payload_written += len(payload)

    try:
        with source.open("rb") as src:
            src.seek(payload_offset)
            while remaining > 0:
                chunk = src.read(min(chunk_size, remaining))
                if not chunk:
                    raise OnionDecryptError(tr("report.open_onion_package.text_fe74ff2a4b"))
                remaining -= len(chunk)
                consume_plaintext(decryptor.update(chunk))
            consume_plaintext(decryptor.finalize())
    except Exception:
        if target_tmp is not None:
            target_tmp.unlink(missing_ok=True)
        raise

    if manifest is None or target_tmp is None or target is None:
        raise OnionDecryptError(tr("report.open_onion_package.text_66b9d78662"))

    expected_size = int(manifest.get("payload_size", -1))
    expected_sha = str(manifest.get("payload_sha256", ""))
    if payload_written != expected_size:
        target_tmp.unlink(missing_ok=True)
        raise OnionDecryptError(tr("report.open_onion_package.text_8932f41b04"))
    if expected_sha and not hmac.compare_digest(payload_digest.hexdigest(), expected_sha):
        target_tmp.unlink(missing_ok=True)
        raise OnionDecryptError(tr("report.open_onion_package.text_c8c71dad29"))

    target.unlink(missing_ok=True)
    target_tmp.replace(target)
    return target, manifest
