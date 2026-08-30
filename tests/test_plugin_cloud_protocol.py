from __future__ import annotations

import gzip
import hashlib
import io
import json
import urllib.error
import zipfile
from pathlib import Path

import pytest

from core.koi_loader.plugin_cloud_auth import (
    PluginCloudAuthError,
    PluginCloudIdentity,
    signed_headers,
    verify_signed_request,
)
from core.koi_loader.plugin_cloud_catalog import (
    PLUGIN_CATALOG_KIND,
    PLUGIN_POINTER_KIND,
    CloudArtifact,
    CloudPluginRelease,
    PluginCatalog,
    PluginCloudCatalogError,
    PluginCloudConfig,
    canonical_json_bytes,
    fetch_plugin_catalog,
    sign_pointer_payload,
)
from core.koi_loader.plugin_cloud_download import (
    PluginCloudDownloadError,
    download_plugin_release,
)
from core.koi_loader.plugin_package import (
    PluginPackageError,
    PluginPackageManifest,
    build_deterministic_plugin_package,
    inspect_plugin_package,
    manifest_files_from_payload,
    validate_plugin_target_path,
)


class _Response:
    def __init__(self, payload: bytes, *, headers=None):
        self._stream = io.BytesIO(payload)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self._stream.read(size)


def _key_pair() -> tuple[bytes, bytes]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    return (
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        private.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ),
    )


def _catalog_fixture(private_key: bytes, release_id: str = "20260827T010000Z"):
    catalog = {
        "schema": 1,
        "kind": PLUGIN_CATALOG_KIND,
        "complete": True,
        "release_id": release_id,
        "generated_at": "2026-08-27T01:00:00Z",
        "packages": [{
            "package_id": "sample.plugin",
            "primary_guid": "com.example.sample",
            "name": "Sample",
            "author": "Tester",
            "license": "MIT",
            "releases": [{
                "release_id": "sample-1.0.0",
                "version": "1.0.0",
                "channel": "stable",
                "status": "active",
                "games": ["kk"],
                "published_at": "2026-08-27T01:00:00Z",
                "minimum_client_version": "2.3",
                "guids": ["com.example.sample"],
                "dependencies": [],
                "conflicts": [],
                "owned_paths": ["BepInEx/plugins/Sample.dll"],
                "artifact": {
                    "artifact_id": "kk/sample.plugin/1.0.0/a.zip",
                    "size": 10,
                    "sha256": "a" * 64,
                },
            }],
        }],
    }
    raw = gzip.compress(canonical_json_bytes(catalog), mtime=0)
    signed = {
        "release_id": release_id,
        "generated_at": "2026-08-27T01:00:00Z",
        "catalog": {
            "key": f"catalogs/{release_id}.json.gz",
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        },
        "service": {
            "enabled": True,
            "minimum_client_version": "2.3",
            "announcement": "ok",
        },
    }
    pointer = {
        "schema": 1,
        "kind": PLUGIN_POINTER_KIND,
        "signed": signed,
        "signature": sign_pointer_payload(signed, private_key),
    }
    return json.dumps(pointer).encode(), raw


def test_signed_catalog_cache_fallback_and_rollback(tmp_path: Path) -> None:
    private, public = _key_pair()
    pointer, catalog = _catalog_fixture(private)

    def online(request, timeout=0):
        return _Response(pointer if request.full_url.endswith("latest.json") else catalog)

    config = PluginCloudConfig(public_key=public.decode(), cache_dir=str(tmp_path), cache_seconds=0)
    loaded = fetch_plugin_catalog(config, force_refresh=True, urlopen=online)
    assert loaded.release_id == "20260827T010000Z"
    assert loaded.service_enabled is True
    assert loaded.minimum_client_version == "2.3"

    def offline(_request, timeout=0):
        raise urllib.error.URLError("offline")

    cached = fetch_plugin_catalog(config, force_refresh=True, urlopen=offline)
    assert cached.from_cache is True
    assert cached.catalog_sha256 == loaded.catalog_sha256

    old_pointer, old_catalog = _catalog_fixture(private, "20260826T010000Z")

    def rollback(request, timeout=0):
        return _Response(old_pointer if request.full_url.endswith("latest.json") else old_catalog)

    retained = fetch_plugin_catalog(config, force_refresh=True, urlopen=rollback)
    assert retained.from_cache is True
    assert retained.release_id == loaded.release_id


def test_tampered_pointer_is_rejected_without_verified_cache(tmp_path: Path) -> None:
    private, public = _key_pair()
    pointer, catalog = _catalog_fixture(private)
    data = json.loads(pointer)
    data["signed"]["catalog"]["sha256"] = "b" * 64
    tampered = json.dumps(data).encode()

    def urlopen(request, timeout=0):
        return _Response(tampered if request.full_url.endswith("latest.json") else catalog)

    config = PluginCloudConfig(public_key=public.decode(), cache_dir=str(tmp_path))
    with pytest.raises(PluginCloudCatalogError) as exc:
        fetch_plugin_catalog(config, force_refresh=True, urlopen=urlopen)
    assert exc.value.code == "pointer_signature_invalid"


def test_request_signature_detects_replay_inputs_and_tampering() -> None:
    private, public = _key_pair()
    identity = PluginCloudIdentity("install", "dev_1", public.decode(), private, "f" * 64)
    body = b'{"hello":"world"}'
    headers = signed_headers(identity, "POST", "/v1/plugins/ticket", body, timestamp=1_800_000_000, nonce="nonce-1")
    assert verify_signed_request(public, "POST", "/v1/plugins/ticket", body, headers, now=1_800_000_001) == (
        "dev_1", "nonce-1", 1_800_000_000,
    )
    with pytest.raises(PluginCloudAuthError) as exc:
        verify_signed_request(public, "POST", "/v1/plugins/ticket", body + b"!", headers, now=1_800_000_001)
    assert exc.value.code == "body_hash_mismatch"
    with pytest.raises(PluginCloudAuthError) as exc:
        verify_signed_request(public, "POST", "/v1/plugins/ticket", body, headers, now=1_800_000_400)
    assert exc.value.code == "timestamp_expired"


@pytest.mark.parametrize("path", [
    "../evil.dll",
    "C:/evil.dll",
    "BepInEx/core/evil.dll",
    "BepInEx/plugins/name.cfg",
    "BepInEx/plugins/file.dll:stream",
    "BepInEx/plugins/CON.dll",
    "BepInEx/plugins/trailing. /x.dll",
])
def test_plugin_package_rejects_unsafe_targets(path: str) -> None:
    with pytest.raises(PluginPackageError):
        validate_plugin_target_path(path)


def test_deterministic_package_and_manifest_hash_validation(tmp_path: Path) -> None:
    payload = tmp_path / "payload"
    dll = payload / "BepInEx" / "plugins" / "Sample.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"managed-dll-fixture")
    files = manifest_files_from_payload(payload, entrypoint_paths=["BepInEx/plugins/Sample.dll"])
    manifest = PluginPackageManifest("sample.plugin", "sample-1", "1.0.0", ("kk",), ("com.example.sample",), files)
    first = build_deterministic_plugin_package(payload, manifest, tmp_path / "first.zip")
    second = build_deterministic_plugin_package(payload, manifest, tmp_path / "second.zip")
    assert first.read_bytes() == second.read_bytes()
    assert inspect_plugin_package(first).manifest.files == files

    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(first) as source, zipfile.ZipFile(broken, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename.endswith("Sample.dll"):
                data += b"tampered"
            target.writestr(info, data)
    with pytest.raises(PluginPackageError) as exc:
        inspect_plugin_package(broken)
    assert exc.value.code in {"package_file_size_mismatch", "package_file_hash_mismatch"}


def test_component_package_preserves_per_guid_versions(tmp_path: Path) -> None:
    payload = tmp_path / "component-payload"
    first_dll = payload / "BepInEx" / "plugins" / "Suite" / "First.dll"
    second_dll = payload / "BepInEx" / "plugins" / "Suite" / "Second.dll"
    first_dll.parent.mkdir(parents=True)
    first_dll.write_bytes(b"first")
    second_dll.write_bytes(b"second")
    files = manifest_files_from_payload(
        payload,
        entrypoint_paths=[
            "BepInEx/plugins/Suite/First.dll",
            "BepInEx/plugins/Suite/Second.dll",
        ],
    )
    manifest = PluginPackageManifest(
        "suite.component",
        "suite-2026.08.29",
        "2026.08.29",
        ("kks",),
        ("com.example.first", "com.example.second"),
        files,
        {"com.example.first": "1.2.0", "com.example.second": "4.5.0"},
    )

    package = build_deterministic_plugin_package(payload, manifest, tmp_path / "suite.zip")
    inspected = inspect_plugin_package(package)

    assert inspected.manifest.guid_versions == {
        "com.example.first": "1.2.0",
        "com.example.second": "4.5.0",
    }


def test_ticketed_download_is_verified_and_cache_avoids_new_ticket(tmp_path: Path) -> None:
    payload = b"plugin package bytes"
    digest = hashlib.sha256(payload).hexdigest()
    release = CloudPluginRelease(
        package_id="sample.plugin", release_id="sample-1", version="1.0.0", channel="stable",
        status="active", games=("kk",), published_at="", changelog="", minimum_client_version="",
        guids=("com.example.sample",), dependencies=(), conflicts=(),
        owned_paths=("BepInEx/plugins/Sample.dll",),
        artifact=CloudArtifact("kk/sample.plugin/1.0.0/file.zip", len(payload), digest),
    )
    catalog = PluginCatalog("cat-1", "", "c" * 64, [], service_enabled=True)
    private, public = _key_pair()
    identity = PluginCloudIdentity("install", "dev_1", public.decode(), private, "f" * 64)
    calls: list[str] = []

    def urlopen(request, timeout=0):
        calls.append(request.full_url)
        if request.full_url.endswith("/plugins/ticket"):
            return _Response(b'{"ticket":"ticket-1"}')
        if "/plugins/download/" in request.full_url:
            return _Response(b'{"download_url":"https://cdn.example/package"}')
        return _Response(payload, headers={"Content-Length": str(len(payload))})

    config = PluginCloudConfig(api_endpoint="https://api.example/v1", cache_dir=str(tmp_path))
    result = download_plugin_release(config, identity, catalog, release, urlopen=urlopen)
    assert Path(result.path).read_bytes() == payload
    assert result.from_cache is False
    cached = download_plugin_release(
        config, identity, catalog, release,
        urlopen=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("network should not be used")),
    )
    assert cached.from_cache is True
    assert len(calls) == 3

    disabled = PluginCatalog("cat-1", "", "c" * 64, [], service_enabled=False)
    with pytest.raises(PluginCloudDownloadError) as exc:
        download_plugin_release(config, identity, disabled, release)
    assert exc.value.code == "service_disabled"
