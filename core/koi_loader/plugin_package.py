"""Validated, deterministic package format for cloud-managed BepInEx plugins."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Iterable, Mapping

from .plugin_cloud_catalog import CloudPluginRelease


PLUGIN_PACKAGE_SCHEMA = 1
PLUGIN_PACKAGE_MANIFEST = "plugin-package.json"
PLUGIN_PACKAGE_PAYLOAD_PREFIX = "payload/"
PLUGIN_PACKAGE_MAX_FILES = 4096
PLUGIN_PACKAGE_MAX_UNCOMPRESSED = 2 * 1024 * 1024 * 1024
PLUGIN_PACKAGE_ALLOWED_PREFIXES = ("bepinex/plugins/", "bepinex/patchers/")


class PluginPackageError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = str(code)
        self.detail = str(detail)


@dataclass(frozen=True)
class PluginPackageFile:
    path: str
    size: int
    sha256: str
    role: str = "resource"
    entrypoint: bool = False


@dataclass
class PluginPackageManifest:
    package_id: str
    release_id: str
    version: str
    games: tuple[str, ...]
    guids: tuple[str, ...]
    files: list[PluginPackageFile] = field(default_factory=list)
    guid_versions: dict[str, str] = field(default_factory=dict)
    schema: int = PLUGIN_PACKAGE_SCHEMA


@dataclass
class ValidatedPluginPackage:
    archive_path: str
    archive_sha256: str
    archive_size: int
    manifest: PluginPackageManifest


def inspect_plugin_package(
    archive_path: str | Path,
    *,
    expected_release: CloudPluginRelease | None = None,
    max_uncompressed: int = PLUGIN_PACKAGE_MAX_UNCOMPRESSED,
) -> ValidatedPluginPackage:
    archive = Path(archive_path).expanduser().resolve(strict=False)
    if not archive.is_file():
        raise PluginPackageError("package_missing", str(archive))
    digest = _sha256(archive)
    if expected_release:
        if archive.stat().st_size != expected_release.artifact.size:
            raise PluginPackageError("package_size_mismatch")
        if digest != expected_release.artifact.sha256:
            raise PluginPackageError("package_hash_mismatch")
    try:
        with zipfile.ZipFile(archive, "r") as package:
            infos = package.infolist()
            if len(infos) > PLUGIN_PACKAGE_MAX_FILES:
                raise PluginPackageError("package_too_many_files")
            total = 0
            normalized_names: set[str] = set()
            for info in infos:
                name = _safe_archive_name(info.filename)
                key = name.casefold()
                if key in normalized_names:
                    raise PluginPackageError("package_duplicate_path", name)
                normalized_names.add(key)
                if info.flag_bits & 0x1:
                    raise PluginPackageError("package_encrypted", name)
                mode = info.external_attr >> 16
                if mode & 0o170000 == 0o120000:
                    raise PluginPackageError("package_link", name)
                if not info.is_dir():
                    total += max(0, int(info.file_size))
                    if total > max_uncompressed:
                        raise PluginPackageError("package_too_large")
            try:
                manifest_raw = package.read(PLUGIN_PACKAGE_MANIFEST)
            except KeyError as exc:
                raise PluginPackageError("package_manifest_missing") from exc
            if len(manifest_raw) > 2 * 1024 * 1024:
                raise PluginPackageError("package_manifest_too_large")
            manifest = parse_plugin_package_manifest(manifest_raw)
            _validate_package_members(package, manifest)
    except PluginPackageError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise PluginPackageError("package_invalid", str(exc)) from exc
    if expected_release:
        _validate_release_match(manifest, expected_release)
    return ValidatedPluginPackage(str(archive), digest, archive.stat().st_size, manifest)


def parse_plugin_package_manifest(raw: bytes | str | Mapping[str, object]) -> PluginPackageManifest:
    try:
        if isinstance(raw, Mapping):
            data = dict(raw)
        else:
            text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else str(raw)
            data = json.loads(text)
    except Exception as exc:
        raise PluginPackageError("package_manifest_invalid", str(exc)) from exc
    if not isinstance(data, dict) or int(data.get("schema") or 0) != PLUGIN_PACKAGE_SCHEMA:
        raise PluginPackageError("package_manifest_schema")
    package_id = _identifier(data.get("package_id"), "package_id")
    release_id = _identifier(data.get("release_id"), "release_id")
    version = str(data.get("version") or "").strip()
    games = tuple(sorted({str(value).strip().casefold() for value in data.get("games") or [] if str(value).strip().casefold() in {"kk", "kks"}}))
    guids = tuple(sorted({_identifier(value, "guid") for value in data.get("guids") or []}, key=str.casefold))
    guid_versions_raw = data.get("guid_versions")
    if guid_versions_raw is not None and not isinstance(guid_versions_raw, Mapping):
        raise PluginPackageError("package_guid_versions")
    guid_versions = {
        _identifier(guid, "guid"): str(version or "").strip()
        for guid, version in (guid_versions_raw or {}).items()
    }
    if not version or not games or not guids:
        raise PluginPackageError("package_manifest_incomplete")
    if guid_versions:
        if {value.casefold() for value in guid_versions} != {value.casefold() for value in guids}:
            raise PluginPackageError("package_guid_versions")
        if any(not value for value in guid_versions.values()):
            raise PluginPackageError("package_guid_versions")
    raw_files = data.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise PluginPackageError("package_files_missing")
    files: list[PluginPackageFile] = []
    seen: set[str] = set()
    entrypoints = 0
    for raw_file in raw_files:
        if not isinstance(raw_file, Mapping):
            raise PluginPackageError("package_file_invalid")
        path = validate_plugin_target_path(raw_file.get("path"))
        key = path.casefold()
        if key in seen:
            raise PluginPackageError("package_duplicate_path", path)
        seen.add(key)
        try:
            size = int(raw_file.get("size"))
        except (TypeError, ValueError) as exc:
            raise PluginPackageError("package_file_size", path) from exc
        digest = str(raw_file.get("sha256") or "").strip().casefold()
        if size < 0 or len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise PluginPackageError("package_file_hash", path)
        role = str(raw_file.get("role") or "resource").strip().casefold()
        if role not in {"plugin", "patcher", "library", "native", "resource"}:
            raise PluginPackageError("package_file_role", role)
        entrypoint = bool(raw_file.get("entrypoint", False))
        entrypoints += int(entrypoint)
        if entrypoint and not path.casefold().endswith((".dll", ".dl_", ".dll.disabled")):
            raise PluginPackageError("package_entrypoint", path)
        files.append(PluginPackageFile(path, size, digest, role, entrypoint))
    if not entrypoints:
        raise PluginPackageError("package_entrypoint_missing")
    return PluginPackageManifest(package_id, release_id, version, games, guids, files, guid_versions)


def extract_plugin_package(
    package: ValidatedPluginPackage,
    target_dir: str | Path,
) -> Path:
    target = Path(target_dir).expanduser().resolve(strict=False)
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package.archive_path, "r") as archive:
        for item in package.manifest.files:
            member = PLUGIN_PACKAGE_PAYLOAD_PREFIX + item.path
            destination = target / Path(*PurePosixPath(item.path).parts)
            _require_inside(destination, target)
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_name(destination.name + ".onion-extract.tmp")
            digest = hashlib.sha256()
            size = 0
            try:
                with archive.open(member, "r") as source, temporary.open("wb") as output:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        size += len(block)
                        if size > item.size:
                            raise PluginPackageError("package_file_size_mismatch", item.path)
                        digest.update(block)
                        output.write(block)
                if size != item.size or digest.hexdigest() != item.sha256:
                    raise PluginPackageError("package_file_hash_mismatch", item.path)
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
    _reject_links(target)
    return target


def build_deterministic_plugin_package(
    payload_root: str | Path,
    manifest: PluginPackageManifest,
    output_path: str | Path,
) -> Path:
    root = Path(payload_root).expanduser().resolve(strict=False)
    output = Path(output_path).expanduser().resolve(strict=False)
    if not root.is_dir():
        raise PluginPackageError("payload_missing", str(root))
    expected = {item.path.casefold(): item for item in manifest.files}
    actual: dict[str, Path] = {}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = validate_plugin_target_path(path.relative_to(root).as_posix())
        actual[rel.casefold()] = path
    if set(actual) != set(expected):
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        raise PluginPackageError("payload_manifest_mismatch", f"missing={missing}; extra={extra}")
    for key, item in expected.items():
        source = actual[key]
        if source.stat().st_size != item.size or _sha256(source) != item.sha256:
            raise PluginPackageError("payload_file_changed", item.path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        manifest_payload = {
            "schema": manifest.schema,
            "package_id": manifest.package_id,
            "release_id": manifest.release_id,
            "version": manifest.version,
            "games": list(manifest.games),
            "guids": list(manifest.guids),
            "guid_versions": dict(sorted(manifest.guid_versions.items(), key=lambda item: item[0].casefold())),
            "files": [asdict(item) for item in manifest.files],
        }
        _write_deterministic_member(archive, PLUGIN_PACKAGE_MANIFEST, (json.dumps(manifest_payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8"))
        for item in sorted(manifest.files, key=lambda value: value.path.casefold()):
            _write_deterministic_member(archive, PLUGIN_PACKAGE_PAYLOAD_PREFIX + item.path, actual[item.path.casefold()].read_bytes())
    return output


def manifest_files_from_payload(
    payload_root: str | Path,
    *,
    entrypoint_paths: Iterable[str],
) -> list[PluginPackageFile]:
    root = Path(payload_root).expanduser().resolve(strict=False)
    entrypoints = {validate_plugin_target_path(value).casefold() for value in entrypoint_paths}
    result: list[PluginPackageFile] = []
    for path in sorted((value for value in root.rglob("*") if value.is_file()), key=lambda value: str(value).casefold()):
        rel = validate_plugin_target_path(path.relative_to(root).as_posix())
        lower = rel.casefold()
        role = "resource"
        if lower.endswith((".dll", ".dl_", ".dll.disabled")):
            role = "patcher" if lower.startswith("bepinex/patchers/") else "plugin" if lower in entrypoints else "library"
        result.append(PluginPackageFile(rel, path.stat().st_size, _sha256(path), role, lower in entrypoints))
    return result


def validate_plugin_target_path(value: object) -> str:
    text = str(value or "").replace("\\", "/").strip()
    path = PurePosixPath(text)
    if not text or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise PluginPackageError("unsafe_path", text)
    if text.startswith("//") or (len(text) > 1 and text[1] == ":") or any(":" in part for part in path.parts):
        raise PluginPackageError("unsafe_path", text)
    reserved = {"con", "prn", "aux", "nul", "clock$", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
    for part in path.parts:
        if part.rstrip(" .") != part or part.split(".", 1)[0].casefold() in reserved:
            raise PluginPackageError("unsafe_path", text)
    normalized = path.as_posix()
    if not normalized.casefold().startswith(PLUGIN_PACKAGE_ALLOWED_PREFIXES):
        raise PluginPackageError("forbidden_target", normalized)
    if normalized.casefold().endswith(".cfg"):
        raise PluginPackageError("config_forbidden", normalized)
    return normalized


def _validate_package_members(archive: zipfile.ZipFile, manifest: PluginPackageManifest) -> None:
    expected = {PLUGIN_PACKAGE_MANIFEST.casefold()}
    for item in manifest.files:
        expected.add((PLUGIN_PACKAGE_PAYLOAD_PREFIX + item.path).casefold())
        try:
            info = archive.getinfo(PLUGIN_PACKAGE_PAYLOAD_PREFIX + item.path)
        except KeyError as exc:
            raise PluginPackageError("package_file_missing", item.path) from exc
        if info.file_size != item.size:
            raise PluginPackageError("package_file_size_mismatch", item.path)
        digest = hashlib.sha256()
        with archive.open(info, "r") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != item.sha256:
            raise PluginPackageError("package_file_hash_mismatch", item.path)
    actual = {
        _safe_archive_name(info.filename).casefold()
        for info in archive.infolist()
        if not info.is_dir()
    }
    if actual != expected:
        raise PluginPackageError("package_unlisted_file", ", ".join(sorted(actual - expected)))


def _validate_release_match(manifest: PluginPackageManifest, release: CloudPluginRelease) -> None:
    if manifest.package_id.casefold() != release.package_id.casefold():
        raise PluginPackageError("package_id_mismatch")
    if manifest.release_id.casefold() != release.release_id.casefold() or manifest.version != release.version:
        raise PluginPackageError("release_mismatch")
    if not set(manifest.games).issubset(set(release.games)):
        raise PluginPackageError("package_game_mismatch")
    if {value.casefold() for value in manifest.guids} != {value.casefold() for value in release.guids}:
        raise PluginPackageError("package_guid_mismatch")
    if {
        key.casefold(): value for key, value in manifest.guid_versions.items()
    } != {
        key.casefold(): value for key, value in release.guid_versions.items()
    }:
        raise PluginPackageError("package_guid_versions_mismatch")
    if {value.casefold() for value in (item.path for item in manifest.files)} != {value.casefold() for value in release.owned_paths}:
        raise PluginPackageError("package_paths_mismatch")


def _safe_archive_name(value: str) -> str:
    text = str(value or "").replace("\\", "/").strip()
    path = PurePosixPath(text)
    if not text or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts) or any(":" in part for part in path.parts):
        raise PluginPackageError("unsafe_archive_path", text)
    return path.as_posix()


def _reject_links(root: Path) -> None:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    for path in root.rglob("*"):
        _require_inside(path, root)
        info = path.lstat()
        if path.is_symlink() or int(getattr(info, "st_file_attributes", 0)) & reparse:
            raise PluginPackageError("extracted_link", str(path))


def _write_deterministic_member(archive: zipfile.ZipFile, name: str, payload: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    archive.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def _identifier(value: object, code: str) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 200 or any(char in text for char in "\\/:\0\r\n"):
        raise PluginPackageError(code, text)
    return text


def _require_inside(path: Path, root: Path) -> None:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
    except ValueError as exc:
        raise PluginPackageError("unsafe_path", str(path)) from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


__all__ = [
    "PLUGIN_PACKAGE_MANIFEST", "PluginPackageError", "PluginPackageFile", "PluginPackageManifest",
    "ValidatedPluginPackage", "build_deterministic_plugin_package", "extract_plugin_package",
    "inspect_plugin_package", "manifest_files_from_payload", "parse_plugin_package_manifest",
    "validate_plugin_target_path",
]
