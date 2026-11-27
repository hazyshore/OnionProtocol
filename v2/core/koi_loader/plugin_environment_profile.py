"""Signed-catalog environment profiles and local integrity checks."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from .plugin_manager import PluginScanResult
PLUGIN_ENVIRONMENT_PROFILE_SCHEMA = 1
PROFILE_IMPORTANCE = {"foundation", "recommended"}


class PluginEnvironmentProfileError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = str(code)
        self.detail = str(detail)


@dataclass(frozen=True)
class PluginEnvironmentProfileFile:
    path: str
    size: int
    sha256: str


@dataclass
class PluginEnvironmentProfileComponent:
    component_id: str
    package_id: str
    release_id: str
    name: str
    importance: str
    guids: tuple[str, ...]
    guid_versions: dict[str, str]
    files: tuple[PluginEnvironmentProfileFile, ...]


@dataclass
class PluginEnvironmentProfile:
    profile_id: str
    game: str
    version: str
    name: str
    components: tuple[PluginEnvironmentProfileComponent, ...]
    optional_files: tuple[PluginEnvironmentProfileFile, ...] = ()
    schema: int = PLUGIN_ENVIRONMENT_PROFILE_SCHEMA


@dataclass(frozen=True)
class PluginEnvironmentComponentHealth:
    component_id: str
    package_id: str
    name: str
    importance: str
    status: str
    missing_guids: tuple[str, ...] = ()
    version_mismatches: tuple[str, ...] = ()
    missing_files: tuple[str, ...] = ()
    damaged_files: tuple[str, ...] = ()
    duplicate_guids: tuple[str, ...] = ()


@dataclass
class PluginEnvironmentHealth:
    profile_id: str
    game: str
    profile_version: str
    components: tuple[PluginEnvironmentComponentHealth, ...]
    optional_present: int = 0
    optional_total: int = 0

    @property
    def status_counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for component in self.components:
            result[component.status] = result.get(component.status, 0) + 1
        return result

    @property
    def foundation_healthy(self) -> bool:
        return all(
            item.status == "healthy"
            for item in self.components
            if item.importance == "foundation"
        )


def parse_environment_profiles(raw: object) -> tuple[PluginEnvironmentProfile, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise PluginEnvironmentProfileError("profiles_invalid")
    profiles = tuple(_parse_profile(item) for item in raw if isinstance(item, Mapping))
    keys = [(item.game, item.profile_id.casefold()) for item in profiles]
    if len(keys) != len(set(keys)):
        raise PluginEnvironmentProfileError("profile_duplicate")
    return profiles


def check_environment_profile(
    profile: PluginEnvironmentProfile,
    scan: PluginScanResult,
    bepinex_path: str | Path | None = None,
) -> PluginEnvironmentHealth:
    # The SCF API imports the catalog parser but never performs local plugin
    # health checks.  Keep the desktop-only scanner/version dependencies lazy
    # so the minimal server deployment does not need the complete client.
    from core.update_checker import compare_versions

    if scan.game.casefold() != profile.game:
        raise PluginEnvironmentProfileError("profile_game_mismatch")
    bepinex = Path(bepinex_path or scan.bepinex_path).expanduser().resolve(strict=False)
    installed_versions = {
        declaration.guid.casefold(): declaration.version
        for record in scan.records
        for declaration in record.declarations
        if declaration.guid
    }
    installed_guid_sources: dict[str, set[str]] = {}
    for record in scan.records:
        for declaration in record.declarations:
            if declaration.guid:
                key = declaration.guid.casefold()
                installed_guid_sources.setdefault(key, set()).add(str(record.path).casefold())
    results: list[PluginEnvironmentComponentHealth] = []
    for component in profile.components:
        missing_guids = tuple(
            guid for guid in component.guids if guid.casefold() not in installed_versions
        )
        mismatches: list[str] = []
        for guid, expected in component.guid_versions.items():
            actual = installed_versions.get(guid.casefold())
            if actual and expected and compare_versions(actual, expected) != 0:
                mismatches.append(f"{guid}: {actual} != {expected}")
        missing_files: list[str] = []
        damaged_files: list[str] = []
        duplicate_guids = tuple(
            guid for guid in component.guids if len(installed_guid_sources.get(guid.casefold(), ())) > 1
        )
        for expected_file in component.files:
            path = _profile_file_path(bepinex, expected_file.path)
            if not path.is_file():
                missing_files.append(expected_file.path)
                continue
            try:
                if path.stat().st_size != expected_file.size or _sha256(path) != expected_file.sha256:
                    damaged_files.append(expected_file.path)
            except OSError:
                damaged_files.append(expected_file.path)
        if duplicate_guids:
            status = "duplicate_guid"
        elif missing_guids and len(missing_guids) == len(component.guids):
            status = "missing"
        elif missing_guids:
            status = "partial"
        elif mismatches:
            status = "version_mismatch"
        elif missing_files:
            status = "files_missing"
        elif damaged_files:
            status = "damaged"
        else:
            status = "healthy"
        results.append(PluginEnvironmentComponentHealth(
            component.component_id,
            component.package_id,
            component.name,
            component.importance,
            status,
            missing_guids,
            tuple(mismatches),
            tuple(missing_files),
            tuple(damaged_files),
            duplicate_guids,
        ))
    optional_present = sum(
        _profile_file_matches(bepinex, item) for item in profile.optional_files
    )
    return PluginEnvironmentHealth(
        profile.profile_id,
        profile.game,
        profile.version,
        tuple(results),
        optional_present,
        len(profile.optional_files),
    )


def _parse_profile(raw: Mapping[str, object]) -> PluginEnvironmentProfile:
    try:
        schema = int(raw.get("schema") or 0)
    except (TypeError, ValueError) as exc:
        raise PluginEnvironmentProfileError("profile_schema") from exc
    if schema != PLUGIN_ENVIRONMENT_PROFILE_SCHEMA:
        raise PluginEnvironmentProfileError("profile_schema")
    profile_id = _identifier(raw.get("profile_id"), "profile_id")
    game = str(raw.get("game") or "").strip().casefold()
    version = str(raw.get("version") or "").strip()
    name = str(raw.get("name") or profile_id).strip()
    if game not in {"kk", "kks"} or not version:
        raise PluginEnvironmentProfileError("profile_incomplete", profile_id)
    components_raw = raw.get("components")
    if not isinstance(components_raw, list) or not components_raw:
        raise PluginEnvironmentProfileError("profile_components", profile_id)
    components = tuple(_parse_component(value) for value in components_raw if isinstance(value, Mapping))
    component_ids = [value.component_id.casefold() for value in components]
    if len(component_ids) != len(set(component_ids)):
        raise PluginEnvironmentProfileError("profile_component_duplicate", profile_id)
    optional_raw = raw.get("optional_files") or []
    if not isinstance(optional_raw, list):
        raise PluginEnvironmentProfileError("profile_optional_files", profile_id)
    optional = tuple(_parse_file(value) for value in optional_raw if isinstance(value, Mapping))
    return PluginEnvironmentProfile(profile_id, game, version, name, components, optional, schema)


def _parse_component(raw: Mapping[str, object]) -> PluginEnvironmentProfileComponent:
    component_id = _identifier(raw.get("component_id"), "profile_component_id")
    package_id = _identifier(raw.get("package_id"), "profile_package_id")
    release_id = _identifier(raw.get("release_id"), "profile_release_id")
    importance = str(raw.get("importance") or "recommended").strip().casefold()
    if importance not in PROFILE_IMPORTANCE:
        raise PluginEnvironmentProfileError("profile_importance", importance)
    guids = tuple(sorted({_identifier(value, "profile_guid") for value in raw.get("guids") or []}, key=str.casefold))
    if not guids:
        raise PluginEnvironmentProfileError("profile_guids", component_id)
    versions_raw = raw.get("guid_versions") or {}
    if not isinstance(versions_raw, Mapping):
        raise PluginEnvironmentProfileError("profile_guid_versions", component_id)
    versions = {_identifier(key, "profile_guid"): str(value or "").strip() for key, value in versions_raw.items()}
    if {key.casefold() for key in versions} != {guid.casefold() for guid in guids} or any(not value for value in versions.values()):
        raise PluginEnvironmentProfileError("profile_guid_versions", component_id)
    files_raw = raw.get("files")
    if not isinstance(files_raw, list) or not files_raw:
        raise PluginEnvironmentProfileError("profile_files", component_id)
    files = tuple(_parse_file(value) for value in files_raw if isinstance(value, Mapping))
    return PluginEnvironmentProfileComponent(
        component_id,
        package_id,
        release_id,
        str(raw.get("name") or component_id).strip(),
        importance,
        guids,
        versions,
        files,
    )


def _parse_file(raw: Mapping[str, object]) -> PluginEnvironmentProfileFile:
    try:
        path = _validate_profile_target_path(raw.get("path"))
        size = int(raw.get("size"))
    except (PluginEnvironmentProfileError, TypeError, ValueError) as exc:
        raise PluginEnvironmentProfileError("profile_file") from exc
    digest = str(raw.get("sha256") or "").strip().casefold()
    if size < 0 or len(digest) != 64 or any(value not in "0123456789abcdef" for value in digest):
        raise PluginEnvironmentProfileError("profile_file", path)
    return PluginEnvironmentProfileFile(path, size, digest)


def _profile_file_path(bepinex: Path, value: str) -> Path:
    path = PurePosixPath(_validate_profile_target_path(value))
    if not path.parts or path.parts[0].casefold() != "bepinex":
        raise PluginEnvironmentProfileError("profile_file", value)
    target = bepinex.joinpath(*path.parts[1:]).resolve(strict=False)
    try:
        target.relative_to(bepinex)
    except ValueError as exc:
        raise PluginEnvironmentProfileError("profile_file", value) from exc
    return target


def _profile_file_matches(bepinex: Path, item: PluginEnvironmentProfileFile) -> bool:
    path = _profile_file_path(bepinex, item.path)
    try:
        return path.is_file() and path.stat().st_size == item.size and _sha256(path) == item.sha256
    except OSError:
        return False


def _identifier(value: object, code: str) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 240 or any(char in text for char in "\\/:\0\r\n"):
        raise PluginEnvironmentProfileError(code, text)
    return text


def _validate_profile_target_path(value: object) -> str:
    text = str(value or "").replace("\\", "/").strip()
    path = PurePosixPath(text)
    if not text or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise PluginEnvironmentProfileError("profile_file", text)
    if text.startswith("//") or (len(text) > 1 and text[1] == ":") or any(":" in part for part in path.parts):
        raise PluginEnvironmentProfileError("profile_file", text)
    reserved = {
        "con", "prn", "aux", "nul", "clock$",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
    for part in path.parts:
        if part.rstrip(" .") != part or part.split(".", 1)[0].casefold() in reserved:
            raise PluginEnvironmentProfileError("profile_file", text)
    normalized = path.as_posix()
    if not normalized.casefold().startswith(("bepinex/plugins/", "bepinex/patchers/")):
        raise PluginEnvironmentProfileError("profile_file", normalized)
    if normalized.casefold().endswith(".cfg"):
        raise PluginEnvironmentProfileError("profile_file", normalized)
    return normalized


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


__all__ = [
    "PLUGIN_ENVIRONMENT_PROFILE_SCHEMA",
    "PluginEnvironmentComponentHealth",
    "PluginEnvironmentHealth",
    "PluginEnvironmentProfile",
    "PluginEnvironmentProfileComponent",
    "PluginEnvironmentProfileError",
    "PluginEnvironmentProfileFile",
    "check_environment_profile",
    "parse_environment_profiles",
]
