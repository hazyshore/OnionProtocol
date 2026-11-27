"""Signed public catalog support for the OnionProtocol plugin cloud."""

from __future__ import annotations

from app.paths import resource_root

import base64
import io
import gzip
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping

from .plugin_environment_profile import (
    PluginEnvironmentProfile,
    PluginEnvironmentProfileError,
    parse_environment_profiles,
)

DEFAULT_PLUGIN_INDEX_URL = "https://plugins.hazyshore.com/index/latest.json"
DEFAULT_PLUGIN_API_ENDPOINT = "https://plugin-api.hazyshore.com/v1"
PLUGIN_POINTER_SCHEMA = 1
PLUGIN_CATALOG_SCHEMA = 1
PLUGIN_POINTER_KIND = "onionprotocol_plugin_index_pointer"
PLUGIN_CATALOG_KIND = "onionprotocol_plugin_catalog"
PLUGIN_CATALOG_CACHE_SECONDS = 30 * 60
PLUGIN_INDEX_MAX_BYTES = 1024 * 1024
PLUGIN_CATALOG_MAX_BYTES = 32 * 1024 * 1024
ALLOWED_RELEASE_CHANNELS = {"stable", "beta", "legacy"}
ALLOWED_RELEASE_STATUSES = {"active", "deprecated", "withdrawn", "security_blocked", "hidden"}


class PluginCloudCatalogError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = str(code)
        self.detail = str(detail)


@dataclass(frozen=True)
class CloudPluginDependency:
    guid: str
    kind: str = "hard"
    minimum_version: str = ""
    maximum_version: str = ""


@dataclass(frozen=True)
class CloudArtifact:
    artifact_id: str
    size: int
    sha256: str


@dataclass
class CloudPluginRelease:
    package_id: str
    release_id: str
    version: str
    channel: str
    status: str
    games: tuple[str, ...]
    published_at: str
    changelog: str
    minimum_client_version: str
    guids: tuple[str, ...]
    dependencies: tuple[CloudPluginDependency, ...]
    conflicts: tuple[str, ...]
    owned_paths: tuple[str, ...]
    artifact: CloudArtifact
    processes: tuple[str, ...] = ()
    guid_versions: dict[str, str] = field(default_factory=dict)

    @property
    def downloadable(self) -> bool:
        return self.status in {"active", "deprecated"}


@dataclass
class CloudPluginPackage:
    package_id: str
    primary_guid: str
    name: str
    author: str = ""
    description: str = ""
    website: str = ""
    source_url: str = ""
    license: str = ""
    categories: tuple[str, ...] = ()
    releases: list[CloudPluginRelease] = field(default_factory=list)

    def releases_for_game(
        self,
        game: str,
        *,
        include_beta: bool = False,
        include_hidden: bool = False,
    ) -> list[CloudPluginRelease]:
        key = str(game or "").casefold()
        values = [release for release in self.releases if key in release.games]
        if not include_beta:
            values = [release for release in values if release.channel != "beta"]
        if not include_hidden:
            values = [release for release in values if release.status != "hidden"]
        return values


@dataclass
class PluginCatalog:
    release_id: str
    generated_at: str
    catalog_sha256: str
    packages: list[CloudPluginPackage]
    service_enabled: bool = True
    minimum_client_version: str = ""
    announcement: str = ""
    source_url: str = ""
    environment_profiles: tuple[PluginEnvironmentProfile, ...] = ()
    fetched_at: float = field(default_factory=time.time)
    from_cache: bool = False

    def release_index(self) -> dict[tuple[str, str], CloudPluginRelease]:
        return {
            (package.package_id.casefold(), release.release_id.casefold()): release
            for package in self.packages
            for release in package.releases
        }

    def environment_profile_for_game(self, game: str) -> PluginEnvironmentProfile | None:
        key = str(game or "").strip().casefold()
        candidates = [value for value in self.environment_profiles if value.game == key]
        return candidates[0] if candidates else None


@dataclass
class PluginCloudConfig:
    index_url: str = DEFAULT_PLUGIN_INDEX_URL
    api_endpoint: str = DEFAULT_PLUGIN_API_ENDPOINT
    public_key: str = ""
    cache_dir: str = ""
    auth_mode: str = "none"
    device_id: str = ""
    timeout: float = 30.0
    cache_seconds: int = PLUGIN_CATALOG_CACHE_SECONDS
    package_cache_bytes: int = 2 * 1024 * 1024 * 1024


def normalize_plugin_cloud_config(raw: Mapping[str, object] | None) -> PluginCloudConfig:
    data = raw if isinstance(raw, Mapping) else {}
    return PluginCloudConfig(
        index_url=str(data.get("index_url") or DEFAULT_PLUGIN_INDEX_URL).strip(),
        api_endpoint=str(data.get("api_endpoint") or DEFAULT_PLUGIN_API_ENDPOINT).strip(),
        public_key=str(data.get("public_key") or "").strip(),
        cache_dir=str(data.get("cache_dir") or "").strip(),
        auth_mode=str(data.get("auth_mode") or "none").strip().casefold(),
        device_id=str(data.get("device_id") or "").strip(),
        timeout=max(3.0, min(120.0, float(data.get("timeout") or 30.0))),
        cache_seconds=max(0, int(data.get("cache_seconds") or PLUGIN_CATALOG_CACHE_SECONDS)),
        package_cache_bytes=max(64 * 1024 * 1024, int(data.get("package_cache_bytes") or 2 * 1024 * 1024 * 1024)),
    )


def plugin_cloud_config_to_dict(config: PluginCloudConfig) -> dict[str, object]:
    return {
        "index_url": config.index_url,
        "api_endpoint": config.api_endpoint,
        "public_key": config.public_key,
        "cache_dir": config.cache_dir,
        "auth_mode": config.auth_mode,
        "device_id": config.device_id,
        "timeout": config.timeout,
        "cache_seconds": config.cache_seconds,
        "package_cache_bytes": config.package_cache_bytes,
    }


def default_plugin_cloud_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / ".cache"
    return root / "OnionProtocol" / "plugin_cloud"


def plugin_cloud_public_key_path() -> Path:
    candidates = (
        _get_app_dir() / "resources" / "plugin_cloud_public_key.pem",
        resource_root() / "resources" / "plugin_cloud_public_key.pem",
    )
    return next((path for path in candidates if path.is_file()), candidates[0])


def _get_app_dir() -> Path:
    import sys

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    try:
        return Path(sys.argv[0]).resolve().parent
    except Exception:
        return Path.cwd()


def load_plugin_cloud_public_key(config: PluginCloudConfig) -> bytes:
    value = str(config.public_key or "").strip()
    if value:
        candidate = Path(value).expanduser()
        if candidate.is_file():
            return candidate.read_bytes()
        return value.encode("utf-8")
    path = plugin_cloud_public_key_path()
    if not path.is_file():
        raise PluginCloudCatalogError("public_key_missing", str(path))
    return path.read_bytes()


def canonical_json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_pointer_payload(signed: Mapping[str, object], private_key_pem: bytes) -> str:
    try:
        from cryptography.hazmat.primitives import serialization

        private_key = serialization.load_pem_private_key(private_key_pem, password=None)
        signature = private_key.sign(canonical_json_bytes(dict(signed)))
    except Exception as exc:
        raise PluginCloudCatalogError("pointer_sign_failed", str(exc)) from exc
    return base64.b64encode(signature).decode("ascii")


def verify_pointer(pointer: Mapping[str, object], public_key_pem: bytes) -> dict[str, object]:
    if int(pointer.get("schema") or 0) != PLUGIN_POINTER_SCHEMA or pointer.get("kind") != PLUGIN_POINTER_KIND:
        raise PluginCloudCatalogError("pointer_schema")
    signed = pointer.get("signed")
    signature_text = str(pointer.get("signature") or "").strip()
    if not isinstance(signed, Mapping) or not signature_text:
        raise PluginCloudCatalogError("pointer_signature_missing")
    try:
        from cryptography.hazmat.primitives import serialization

        public_key = serialization.load_pem_public_key(public_key_pem)
        public_key.verify(base64.b64decode(signature_text, validate=True), canonical_json_bytes(dict(signed)))
    except Exception as exc:
        raise PluginCloudCatalogError("pointer_signature_invalid", str(exc)) from exc
    catalog = signed.get("catalog")
    if not isinstance(catalog, Mapping):
        raise PluginCloudCatalogError("pointer_catalog_missing")
    key = _safe_artifact_key(catalog.get("key"))
    sha256 = str(catalog.get("sha256") or "").strip().casefold()
    size = _positive_int(catalog.get("bytes"), "pointer_catalog_size")
    if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
        raise PluginCloudCatalogError("pointer_catalog_hash")
    return {
        "release_id": str(signed.get("release_id") or ""),
        "generated_at": str(signed.get("generated_at") or ""),
        "catalog": {"key": key, "sha256": sha256, "bytes": size},
        "service": dict(signed.get("service") or {}) if isinstance(signed.get("service"), Mapping) else {},
    }


def parse_catalog(raw_gzip: bytes, pointer: Mapping[str, object], *, source_url: str = "") -> PluginCatalog:
    artifact = pointer["catalog"]
    if len(raw_gzip) != int(artifact["bytes"]):
        raise PluginCloudCatalogError("catalog_size_mismatch")
    digest = hashlib.sha256(raw_gzip).hexdigest()
    if digest != artifact["sha256"]:
        raise PluginCloudCatalogError("catalog_hash_mismatch")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw_gzip), mode="rb") as stream:
            decoded = stream.read(PLUGIN_CATALOG_MAX_BYTES + 1)
        if len(decoded) > PLUGIN_CATALOG_MAX_BYTES:
            raise PluginCloudCatalogError("catalog_too_large")
        data = json.loads(decoded.decode("utf-8-sig"))
    except PluginCloudCatalogError:
        raise
    except Exception as exc:
        raise PluginCloudCatalogError("catalog_invalid", str(exc)) from exc
    if not isinstance(data, Mapping):
        raise PluginCloudCatalogError("catalog_invalid")
    if int(data.get("schema") or 0) != PLUGIN_CATALOG_SCHEMA or data.get("kind") != PLUGIN_CATALOG_KIND:
        raise PluginCloudCatalogError("catalog_schema")
    if data.get("complete") is not True:
        raise PluginCloudCatalogError("catalog_incomplete")
    packages_raw = data.get("packages")
    if not isinstance(packages_raw, list):
        raise PluginCloudCatalogError("catalog_packages")
    packages = [_parse_package(value) for value in packages_raw if isinstance(value, Mapping)]
    package_ids = [item.package_id.casefold() for item in packages]
    if len(package_ids) != len(set(package_ids)):
        raise PluginCloudCatalogError("duplicate_package_id")
    service = pointer.get("service") if isinstance(pointer.get("service"), Mapping) else {}
    try:
        profiles = parse_environment_profiles(data.get("environment_profiles"))
    except PluginEnvironmentProfileError as exc:
        raise PluginCloudCatalogError(exc.code, exc.detail) from exc
    return PluginCatalog(
        release_id=str(pointer.get("release_id") or data.get("release_id") or ""),
        generated_at=str(pointer.get("generated_at") or data.get("generated_at") or ""),
        catalog_sha256=digest,
        packages=packages,
        service_enabled=bool(service.get("enabled", True)),
        minimum_client_version=str(service.get("minimum_client_version") or "").strip(),
        announcement=str(service.get("announcement") or "").strip(),
        source_url=source_url,
        environment_profiles=profiles,
    )


def fetch_plugin_catalog(
    config: PluginCloudConfig,
    *,
    force_refresh: bool = False,
    cancel_check: Callable[[], bool] | None = None,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> PluginCatalog:
    cancel = cancel_check or (lambda: False)
    cache_root = Path(config.cache_dir).expanduser() if config.cache_dir else default_plugin_cloud_cache_dir()
    pointer_path = cache_root / "latest.json"
    catalog_path = cache_root / "catalog.json.gz"
    public_key = load_plugin_cloud_public_key(config)
    cached = _read_cached_catalog(pointer_path, catalog_path, public_key, config.index_url)
    if cached and not force_refresh:
        newest = max(pointer_path.stat().st_mtime, catalog_path.stat().st_mtime)
        if time.time() - newest <= config.cache_seconds:
            cached.from_cache = True
            return cached
    if cancel():
        raise PluginCloudCatalogError("cancelled")
    try:
        pointer_raw = _read_url(config.index_url, config.timeout, PLUGIN_INDEX_MAX_BYTES, cancel, urlopen)
        pointer_data = json.loads(pointer_raw.decode("utf-8-sig"))
        if not isinstance(pointer_data, Mapping):
            raise PluginCloudCatalogError("pointer_invalid")
        verified = verify_pointer(pointer_data, public_key)
        if cached and _catalog_is_older(verified, cached):
            raise PluginCloudCatalogError("catalog_rollback")
        catalog_url = _catalog_url(config.index_url, verified["catalog"]["key"])
        catalog_raw = _read_url(catalog_url, config.timeout, PLUGIN_CATALOG_MAX_BYTES, cancel, urlopen)
        catalog = parse_catalog(catalog_raw, verified, source_url=config.index_url)
        cache_root.mkdir(parents=True, exist_ok=True)
        _atomic_write(pointer_path, pointer_raw)
        _atomic_write(catalog_path, catalog_raw)
        return catalog
    except Exception as exc:
        if cached is not None and not cancel():
            cached.from_cache = True
            return cached
        if isinstance(exc, PluginCloudCatalogError):
            raise
        raise PluginCloudCatalogError("catalog_fetch_failed", str(exc)) from exc


def _parse_package(raw: Mapping[str, object]) -> CloudPluginPackage:
    package_id = _identifier(raw.get("package_id"), "package_id")
    primary_guid = _identifier(raw.get("primary_guid"), "primary_guid")
    releases_raw = raw.get("releases")
    if not isinstance(releases_raw, list):
        raise PluginCloudCatalogError("package_releases", package_id)
    releases = [_parse_release(package_id, item) for item in releases_raw if isinstance(item, Mapping)]
    if not releases:
        raise PluginCloudCatalogError("package_releases", package_id)
    release_ids = [item.release_id.casefold() for item in releases]
    if len(release_ids) != len(set(release_ids)):
        raise PluginCloudCatalogError("duplicate_release_id", package_id)
    if any(primary_guid.casefold() not in {guid.casefold() for guid in release.guids} for release in releases):
        raise PluginCloudCatalogError("primary_guid_missing", package_id)
    return CloudPluginPackage(
        package_id=package_id,
        primary_guid=primary_guid,
        name=str(raw.get("name") or package_id).strip(),
        author=str(raw.get("author") or "").strip(),
        description=str(raw.get("description") or "").strip(),
        website=str(raw.get("website") or "").strip(),
        source_url=str(raw.get("source_url") or "").strip(),
        license=str(raw.get("license") or "").strip(),
        categories=tuple(_text_list(raw.get("categories"))),
        releases=releases,
    )


def _parse_release(package_id: str, raw: Mapping[str, object]) -> CloudPluginRelease:
    release_id = _identifier(raw.get("release_id"), "release_id")
    version = str(raw.get("version") or "").strip()
    if not version:
        raise PluginCloudCatalogError("release_version", release_id)
    channel = str(raw.get("channel") or "stable").strip().casefold()
    status = str(raw.get("status") or "active").strip().casefold()
    if channel not in ALLOWED_RELEASE_CHANNELS or status not in ALLOWED_RELEASE_STATUSES:
        raise PluginCloudCatalogError("release_state", release_id)
    games = tuple(sorted({value.casefold() for value in _text_list(raw.get("games")) if value.casefold() in {"kk", "kks"}}))
    if not games:
        raise PluginCloudCatalogError("release_games", release_id)
    artifact_raw = raw.get("artifact")
    if not isinstance(artifact_raw, Mapping):
        artifact_raw = {
            "artifact_id": raw.get("artifact_id"),
            "size": raw.get("size"),
            "sha256": raw.get("sha256"),
        }
    artifact_id = _safe_artifact_key(artifact_raw.get("artifact_id"))
    digest = str(artifact_raw.get("sha256") or "").strip().casefold()
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise PluginCloudCatalogError("artifact_hash", release_id)
    dependencies = []
    for value in raw.get("dependencies") or []:
        if not isinstance(value, Mapping):
            continue
        kind = str(value.get("kind") or "hard").strip().casefold()
        if kind not in {"hard", "soft"}:
            raise PluginCloudCatalogError("dependency_kind", release_id)
        dependencies.append(CloudPluginDependency(
            guid=_identifier(value.get("guid"), "dependency_guid"),
            kind=kind,
            minimum_version=str(value.get("minimum_version") or "").strip(),
            maximum_version=str(value.get("maximum_version") or "").strip(),
        ))
    guids = tuple(_identifier(value, "release_guid") for value in _text_list(raw.get("guids")))
    guid_versions_raw = raw.get("guid_versions")
    guid_versions: dict[str, str] = {}
    if guid_versions_raw is not None:
        if not isinstance(guid_versions_raw, Mapping):
            raise PluginCloudCatalogError("release_guid_versions", release_id)
        guid_versions = {
            _identifier(guid, "release_guid_version_guid"): str(version or "").strip()
            for guid, version in guid_versions_raw.items()
        }
    owned_paths = tuple(_safe_owned_path(value) for value in _text_list(raw.get("owned_paths")))
    if not guids or len({value.casefold() for value in guids}) != len(guids):
        raise PluginCloudCatalogError("release_guids", release_id)
    if guid_versions:
        normalized_guids = {value.casefold() for value in guids}
        normalized_versions = {value.casefold() for value in guid_versions}
        if normalized_versions != normalized_guids or any(not value for value in guid_versions.values()):
            raise PluginCloudCatalogError("release_guid_versions", release_id)
    if not owned_paths or len({value.casefold() for value in owned_paths}) != len(owned_paths):
        raise PluginCloudCatalogError("release_owned_paths", release_id)
    return CloudPluginRelease(
        package_id=package_id,
        release_id=release_id,
        version=version,
        channel=channel,
        status=status,
        games=games,
        published_at=str(raw.get("published_at") or "").strip(),
        changelog=str(raw.get("changelog") or "").strip(),
        minimum_client_version=str(raw.get("minimum_client_version") or "").strip(),
        guids=guids,
        dependencies=tuple(dependencies),
        conflicts=tuple(_identifier(value, "conflict_guid") for value in _text_list(raw.get("conflicts"))),
        owned_paths=owned_paths,
        artifact=CloudArtifact(artifact_id, _positive_int(artifact_raw.get("size"), "artifact_size"), digest),
        processes=tuple(sorted({value.casefold() for value in _text_list(raw.get("processes"))})),
        guid_versions=guid_versions,
    )


def _read_cached_catalog(pointer_path: Path, catalog_path: Path, public_key: bytes, source_url: str) -> PluginCatalog | None:
    try:
        pointer_data = json.loads(pointer_path.read_text(encoding="utf-8-sig"))
        verified = verify_pointer(pointer_data, public_key)
        catalog = parse_catalog(catalog_path.read_bytes(), verified, source_url=source_url)
        catalog.from_cache = True
        return catalog
    except Exception:
        return None


def _read_url(url: str, timeout: float, max_bytes: int, cancel: Callable[[], bool], urlopen) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "OnionProtocol PluginCloud/1.0", "Accept": "application/json, application/gzip"})
    try:
        response = urlopen(request, timeout=timeout)
        with response:
            chunks: list[bytes] = []
            total = 0
            while True:
                if cancel():
                    raise PluginCloudCatalogError("cancelled")
                block = response.read(1024 * 1024)
                if not block:
                    break
                total += len(block)
                if total > max_bytes:
                    raise PluginCloudCatalogError("response_too_large")
                chunks.append(block)
            return b"".join(chunks)
    except PluginCloudCatalogError:
        raise
    except (OSError, urllib.error.URLError, urllib.error.HTTPError) as exc:
        raise PluginCloudCatalogError("network", str(exc)) from exc


def _catalog_url(pointer_url: str, key: str) -> str:
    parsed = urllib.parse.urlsplit(pointer_url)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "/index/" + key.removeprefix("index/").lstrip("/"), "", ""))


def _catalog_is_older(pointer: Mapping[str, object], cached: PluginCatalog) -> bool:
    release_id = str(pointer.get("release_id") or "")
    return bool(release_id and cached.release_id and release_id < cached.release_id)


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_bytes(payload)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _identifier(value: object, code: str) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 200 or any(char in text for char in "\\/:\0\r\n"):
        raise PluginCloudCatalogError(code, text)
    return text


def _safe_artifact_key(value: object) -> str:
    text = str(value or "").replace("\\", "/").strip().lstrip("/")
    parts = text.split("/")
    if not text or len(text) > 500 or any(part in {"", ".", ".."} or ":" in part for part in parts):
        raise PluginCloudCatalogError("artifact_id", text)
    return text


def _safe_owned_path(value: object) -> str:
    text = _safe_artifact_key(value)
    lower = text.casefold()
    if not lower.startswith(("bepinex/plugins/", "bepinex/patchers/")):
        raise PluginCloudCatalogError("owned_path", text)
    return text


def _positive_int(value: object, code: str) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise PluginCloudCatalogError(code, str(value)) from exc
    if result <= 0:
        raise PluginCloudCatalogError(code, str(value))
    return result


def _text_list(value: object) -> list[str]:
    if not isinstance(value, Iterable) or isinstance(value, (str, bytes, Mapping)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


__all__ = [
    "CloudArtifact", "CloudPluginDependency", "CloudPluginPackage", "CloudPluginRelease",
    "DEFAULT_PLUGIN_API_ENDPOINT", "DEFAULT_PLUGIN_INDEX_URL", "PluginCatalog", "PluginCloudCatalogError",
    "PluginCloudConfig", "canonical_json_bytes", "fetch_plugin_catalog", "normalize_plugin_cloud_config",
    "parse_catalog", "plugin_cloud_config_to_dict", "sign_pointer_payload", "verify_pointer",
]
