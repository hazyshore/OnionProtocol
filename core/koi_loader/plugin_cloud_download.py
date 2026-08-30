"""Ticketed plugin package downloads and bounded verified package cache."""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .plugin_cloud_auth import (
    PluginCloudIdentity,
    consume_plugin_download_ticket,
    request_plugin_download_ticket,
)
from .plugin_cloud_catalog import (
    CloudPluginRelease,
    PluginCatalog,
    PluginCloudConfig,
    default_plugin_cloud_cache_dir,
)


class PluginCloudDownloadError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = str(code)
        self.detail = str(detail)


@dataclass
class PluginCloudDownloadResult:
    path: str
    sha256: str
    size: int
    from_cache: bool = False


def plugin_package_cache_dir(config: PluginCloudConfig) -> Path:
    root = Path(config.cache_dir).expanduser() if config.cache_dir else default_plugin_cloud_cache_dir()
    return root / "packages"


def cached_plugin_package_path(config: PluginCloudConfig, release: CloudPluginRelease) -> Path:
    safe_package = "".join(char if char.isalnum() or char in "._-" else "_" for char in release.package_id)
    return plugin_package_cache_dir(config) / safe_package / f"{release.artifact.sha256}.zip"


def find_cached_plugin_package(config: PluginCloudConfig, release: CloudPluginRelease) -> Path | None:
    path = cached_plugin_package_path(config, release)
    if not path.is_file():
        return None
    try:
        if path.stat().st_size != release.artifact.size or _sha256(path) != release.artifact.sha256:
            path.unlink(missing_ok=True)
            return None
        os.utime(path, None)
        return path
    except OSError:
        return None


def download_plugin_release(
    config: PluginCloudConfig,
    identity: PluginCloudIdentity | None,
    catalog: PluginCatalog,
    release: CloudPluginRelease,
    *,
    progress_callback: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> PluginCloudDownloadResult:
    if not catalog.service_enabled:
        raise PluginCloudDownloadError("service_disabled", catalog.announcement)
    if not release.downloadable:
        raise PluginCloudDownloadError("release_not_downloadable", release.status)
    cached = find_cached_plugin_package(config, release)
    if cached is not None:
        return PluginCloudDownloadResult(str(cached), release.artifact.sha256, release.artifact.size, True)
    cancel = cancel_check or (lambda: False)
    target = cached_plugin_package_path(config, release)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    last_error: BaseException | None = None
    for attempt in range(2):
        if cancel():
            raise PluginCloudDownloadError("cancelled")
        part.unlink(missing_ok=True)
        try:
            ticket = request_plugin_download_ticket(
                config,
                identity,
                package_id=release.package_id,
                release_id=release.release_id,
                artifact_id=release.artifact.artifact_id,
                catalog_sha256=catalog.catalog_sha256,
                urlopen=urlopen,
            )
            ticket_value = str(ticket.get("ticket") or "").strip()
            if not ticket_value:
                raise PluginCloudDownloadError("ticket_invalid")
            response = consume_plugin_download_ticket(config, identity, ticket_value, urlopen=urlopen)
            download_url = str(response.get("download_url") or "").strip()
            if not download_url:
                raise PluginCloudDownloadError("download_url_missing")
            _download_to_part(
                download_url,
                part,
                expected_size=release.artifact.size,
                expected_sha256=release.artifact.sha256,
                timeout=config.timeout,
                progress_callback=progress_callback,
                cancel_check=cancel,
                urlopen=urlopen,
            )
            os.replace(part, target)
            _write_cache_metadata(target, release, catalog)
            trim_plugin_package_cache(config, protected={str(target.resolve(strict=False)).casefold()})
            return PluginCloudDownloadResult(str(target), release.artifact.sha256, release.artifact.size, False)
        except PluginCloudDownloadError as exc:
            last_error = exc
            if exc.code in {"cancelled", "package_hash_mismatch", "package_size_mismatch"} or attempt:
                raise
        except Exception as exc:
            last_error = exc
            if attempt:
                raise PluginCloudDownloadError("download_failed", str(exc)) from exc
    raise PluginCloudDownloadError("download_failed", str(last_error or ""))


def trim_plugin_package_cache(config: PluginCloudConfig, *, protected: set[str] | None = None) -> int:
    root = plugin_package_cache_dir(config)
    if not root.is_dir():
        return 0
    keep = {value.casefold() for value in (protected or set())}
    files = []
    total = 0
    for path in root.rglob("*.zip"):
        try:
            stat = path.stat()
        except OSError:
            continue
        total += stat.st_size
        files.append((stat.st_mtime, stat.st_size, path))
    removed = 0
    for _modified, size, path in sorted(files):
        if total <= config.package_cache_bytes:
            break
        if str(path.resolve(strict=False)).casefold() in keep:
            continue
        try:
            path.unlink()
            path.with_suffix(path.suffix + ".json").unlink(missing_ok=True)
            total -= size
            removed += 1
        except OSError:
            continue
    return removed


def clear_plugin_package_cache(config: PluginCloudConfig) -> int:
    root = plugin_package_cache_dir(config)
    removed = 0
    if not root.is_dir():
        return removed
    for path in sorted(root.rglob("*"), key=lambda value: len(value.parts), reverse=True):
        try:
            if path.is_file():
                path.unlink()
                removed += 1
            elif path.is_dir():
                path.rmdir()
        except OSError:
            continue
    return removed


def _download_to_part(
    url: str,
    part: Path,
    *,
    expected_size: int,
    expected_sha256: str,
    timeout: float,
    progress_callback: Callable[[int, int], None] | None,
    cancel_check: Callable[[], bool],
    urlopen,
) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "OnionProtocol PluginCloud/1.0", "Accept": "application/octet-stream"})
    digest = hashlib.sha256()
    received = 0
    try:
        response = urlopen(request, timeout=timeout)
        with response, part.open("wb") as output:
            content_length = str(getattr(response, "headers", {}).get("Content-Length", "") or "")
            if content_length and int(content_length) != expected_size:
                raise PluginCloudDownloadError("package_size_mismatch")
            while True:
                if cancel_check():
                    raise PluginCloudDownloadError("cancelled")
                block = response.read(1024 * 1024)
                if not block:
                    break
                received += len(block)
                if received > expected_size:
                    raise PluginCloudDownloadError("package_size_mismatch")
                digest.update(block)
                output.write(block)
                if progress_callback:
                    progress_callback(received, expected_size)
    except PluginCloudDownloadError:
        raise
    except (OSError, urllib.error.HTTPError, urllib.error.URLError) as exc:
        raise PluginCloudDownloadError("network", str(exc)) from exc
    if received != expected_size:
        raise PluginCloudDownloadError("package_size_mismatch", f"{received}/{expected_size}")
    if digest.hexdigest() != expected_sha256:
        raise PluginCloudDownloadError("package_hash_mismatch")


def _write_cache_metadata(path: Path, release: CloudPluginRelease, catalog: PluginCatalog) -> None:
    metadata = path.with_suffix(path.suffix + ".json")
    payload = {
        "schema": 1,
        "package_id": release.package_id,
        "release_id": release.release_id,
        "version": release.version,
        "sha256": release.artifact.sha256,
        "size": release.artifact.size,
        "catalog_sha256": catalog.catalog_sha256,
        "downloaded_at": time.time(),
    }
    temp = metadata.with_name(f".{metadata.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, metadata)
    finally:
        temp.unlink(missing_ok=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


__all__ = [
    "PluginCloudDownloadError", "PluginCloudDownloadResult", "cached_plugin_package_path",
    "clear_plugin_package_cache", "download_plugin_release", "find_cached_plugin_package",
    "plugin_package_cache_dir", "trim_plugin_package_cache",
]
