from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from core.koi_loader.plugin_cloud_auth import PluginCloudIdentity, signed_headers
from core.koi_loader.plugin_cloud_catalog import CloudArtifact, CloudPluginRelease, PluginCatalog
from tools.tencent_plugin_api.handler import (
    ApiLimits,
    ApiProblem,
    LightweightPluginApiService,
    PluginApiService,
    _download_url_builder_from_environment,
)
from tools.tencent_plugin_api.repository import PluginApiRepository


def _identity() -> PluginCloudIdentity:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return PluginCloudIdentity("installation-1", "", public, private, "a" * 64)


def _body(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _request(service, identity, method, path, payload, ip="203.0.113.10", *, registration=False, nonce=None):
    body = b"" if payload is None else _body(payload)
    headers = signed_headers(identity, method, path, body, registration=registration, nonce=nonce)
    return service.dispatch(method, path, headers, body, ip)


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PLUGIN_API_SQLITE_PATH", str(tmp_path / "api.sqlite3"))
    repository = PluginApiRepository.from_environment()
    repository.initialize_sqlite()
    release = CloudPluginRelease(
        package_id="sample.plugin", release_id="sample-1", version="1.0.0", channel="stable",
        status="active", games=("kk",), published_at="", changelog="", minimum_client_version="2.3",
        guids=("com.example.sample",), dependencies=(), conflicts=(),
        owned_paths=("BepInEx/plugins/Sample.dll",),
        artifact=CloudArtifact("kk/sample.plugin/1.0.0/file.zip", 100, "b" * 64),
    )
    catalog = PluginCatalog("catalog-1", "", "c" * 64, [], service_enabled=True, minimum_client_version="2.3")
    catalog.release_index = lambda: {(release.package_id, release.release_id): release}
    service = PluginApiService(
        repository,
        catalog_loader=lambda: catalog,
        download_url_builder=lambda row, ttl: f"https://signed.example/{row.artifact_id}?ttl={ttl}",
        ip_hash_salt="test-only-salt",
        limits=ApiLimits(ticket_device_minute=10, ticket_ip_minute=30, daily_files=2, daily_bytes=1000),
    )
    return service, catalog


def _register(service: PluginApiService, identity: PluginCloudIdentity) -> None:
    payload = {
        "installation_id": identity.installation_id,
        "device_hash": identity.device_hash,
        "public_key": identity.public_key_pem,
        "app_version": "2.3",
        "auth_mode": "guest",
    }
    status, data, _headers = _request(service, identity, "POST", "/v1/devices/register", payload, registration=True)
    assert status == 200
    identity.device_id = str(data["device_id"])


def _ticket(service: PluginApiService, identity: PluginCloudIdentity, catalog: PluginCatalog) -> str:
    payload = {
        "package_id": "sample.plugin",
        "release_id": "sample-1",
        "artifact_id": "kk/sample.plugin/1.0.0/file.zip",
        "catalog_sha256": catalog.catalog_sha256,
    }
    _status, data, _headers = _request(service, identity, "POST", "/v1/plugins/ticket", payload)
    return str(data["ticket"])


def test_device_ticket_download_is_one_use_and_ip_bound(api) -> None:
    service, catalog = api
    identity = _identity()
    _register(service, identity)
    ticket = _ticket(service, identity, catalog)
    status, data, _headers = _request(service, identity, "GET", f"/v1/plugins/download/{ticket}", None)
    assert status == 200
    assert data["download_url"].startswith("https://signed.example/")
    with pytest.raises(ApiProblem) as exc:
        _request(service, identity, "GET", f"/v1/plugins/download/{ticket}", None)
    assert exc.value.code == "ticket_used"

    other_ticket = _ticket(service, identity, catalog)
    with pytest.raises(ApiProblem) as exc:
        _request(service, identity, "GET", f"/v1/plugins/download/{other_ticket}", None, ip="203.0.113.11")
    assert exc.value.code == "ticket_ip_mismatch"


def test_nonce_replay_and_remote_service_switch(api) -> None:
    service, catalog = api
    identity = _identity()
    _register(service, identity)
    payload = {
        "package_id": "sample.plugin", "release_id": "sample-1",
        "artifact_id": "kk/sample.plugin/1.0.0/file.zip", "catalog_sha256": catalog.catalog_sha256,
    }
    _request(service, identity, "POST", "/v1/plugins/ticket", payload, nonce="fixed-nonce")
    with pytest.raises(ApiProblem) as exc:
        _request(service, identity, "POST", "/v1/plugins/ticket", payload, nonce="fixed-nonce")
    assert exc.value.code == "nonce_replayed"

    catalog.service_enabled = False
    with pytest.raises(ApiProblem) as exc:
        _request(service, identity, "POST", "/v1/plugins/ticket", payload)
    assert exc.value.code == "service_disabled"
    assert exc.value.status == 503


def test_daily_quota_is_reserved_atomically(api) -> None:
    service, catalog = api
    identity = _identity()
    _register(service, identity)
    for _index in range(2):
        ticket = _ticket(service, identity, catalog)
        _request(service, identity, "GET", f"/v1/plugins/download/{ticket}", None)
    third = _ticket(service, identity, catalog)
    with pytest.raises(ApiProblem) as exc:
        _request(service, identity, "GET", f"/v1/plugins/download/{third}", None)
    assert exc.value.code == "daily_quota_exceeded"
    status, data, _headers = _request(service, identity, "GET", "/v1/device/status", None)
    assert status == 200
    assert data["remaining_files_day"] == 0


def test_lightweight_service_needs_no_device_or_database(api) -> None:
    _database_service, catalog = api
    service = LightweightPluginApiService(
        catalog_loader=lambda: catalog,
        download_url_builder=lambda row, ttl: f"https://signed.example/{row.artifact_id}?ttl={ttl}",
        ticket_secret="test-ticket-secret-that-is-long-enough-123456",
    )
    payload = _body({
        "package_id": "sample.plugin",
        "release_id": "sample-1",
        "artifact_id": "kk/sample.plugin/1.0.0/file.zip",
        "catalog_sha256": catalog.catalog_sha256,
    })
    status, issued, _headers = service.dispatch(
        "POST", "/v1/plugins/ticket", {}, payload, "203.0.113.10",
    )
    assert status == 200
    ticket = str(issued["ticket"])
    status, downloaded, _headers = service.dispatch(
        "GET", f"/v1/plugins/download/{ticket}", {}, b"", "198.51.100.99",
    )
    assert status == 200
    assert downloaded["download_url"].startswith("https://signed.example/")
    with pytest.raises(ApiProblem) as exc:
        service.dispatch("GET", f"/v1/plugins/download/{ticket}x", {}, b"", "198.51.100.99")
    assert exc.value.code == "ticket_invalid"


def test_cos_download_url_includes_scf_session_token(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeConfig:
        def __init__(self, **kwargs):
            captured["config"] = kwargs

    class FakeClient:
        def __init__(self, config):
            captured["client_config"] = config

        def get_presigned_download_url(self, **kwargs):
            captured["signed"] = kwargs
            return "https://cos.example/signed"

    monkeypatch.setitem(sys.modules, "qcloud_cos", types.SimpleNamespace(CosConfig=FakeConfig, CosS3Client=FakeClient))
    monkeypatch.setenv("COS_REGION", "ap-guangzhou")
    monkeypatch.setenv("COS_PACKAGE_BUCKET", "packages-123")
    monkeypatch.setenv("COS_PACKAGE_PREFIX", "packages")
    monkeypatch.setenv("TENCENTCLOUD_SECRETID", "temporary-id")
    monkeypatch.setenv("TENCENTCLOUD_SECRETKEY", "temporary-key")
    monkeypatch.setenv("TENCENTCLOUD_SESSIONTOKEN", "temporary-token")

    builder = _download_url_builder_from_environment()
    ticket = types.SimpleNamespace(artifact_id="kk/sample/1.0/file.zip")
    assert builder(ticket, 120) == "https://cos.example/signed"
    assert captured["config"]["Token"] == "temporary-token"
    assert captured["signed"]["Params"] == {"x-cos-security-token": "temporary-token"}
