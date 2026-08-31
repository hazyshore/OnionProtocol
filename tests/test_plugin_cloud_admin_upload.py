from __future__ import annotations

import hashlib
import io

import pytest

from tools.plugin_cloud_admin import (
    PluginCloudPublishError,
    _put_verified,
    add_release_to_catalog,
    reclassify_catalog_games,
)


class _DeniedHead(RuntimeError):
    status_code = 403


class _Body:
    def __init__(self, value: bytes) -> None:
        self.stream = io.BytesIO(value)

    def get_raw_stream(self):
        return self.stream


class _CosClient:
    def __init__(self, remote: bytes = b"") -> None:
        self.remote = remote
        self.uploads = 0

    def head_object(self, **_kwargs):
        raise _DeniedHead("AccessDenied")

    def upload_file(self, *, LocalFilePath: str, **_kwargs):
        self.uploads += 1
        with open(LocalFilePath, "rb") as stream:
            self.remote = stream.read()

    def put_object(self, *, Body, **_kwargs):
        self.uploads += 1
        self.remote = Body.read()

    def get_object(self, **_kwargs):
        return {"Body": _Body(self.remote)}


class _HeadWithoutMetadataClient(_CosClient):
    def head_object(self, **_kwargs):
        return {"Content-Length": len(self.remote), "Metadata": {}}


def test_put_verified_falls_back_to_get_when_head_is_denied(tmp_path):
    payload = b"plugin package"
    source = tmp_path / "plugin.zip"
    source.write_bytes(payload)
    client = _CosClient()

    result = _put_verified(client, "bucket", "packages/plugin.zip", source, "application/zip", "private")

    assert client.uploads == 1
    assert result["bytes"] == len(payload)
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()


def test_put_verified_reuses_matching_immutable_object_when_head_is_denied(tmp_path):
    payload = b"immutable package"
    source = tmp_path / "plugin.zip"
    source.write_bytes(payload)
    client = _CosClient(payload)

    _put_verified(
        client,
        "bucket",
        "packages/plugin.zip",
        source,
        "application/zip",
        "private",
        immutable=True,
    )

    assert client.uploads == 0


def test_put_verified_falls_back_to_get_when_head_has_no_hash_metadata(tmp_path):
    payload = b"public catalog"
    source = tmp_path / "catalog.json.gz"
    source.write_bytes(payload)
    client = _HeadWithoutMetadataClient()

    result = _put_verified(client, "bucket", "index/catalog.json.gz", source, "application/gzip", "public")

    assert client.uploads == 1
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()


def test_reclassify_catalog_games_uses_installed_guid_versions() -> None:
    catalog = {
        "packages": [
            {
                "package_id": "shared",
                "releases": [{"release_id": "shared-1", "version": "1.0", "guids": ["com.example.shared"], "games": ["kk"]}],
            },
            {
                "package_id": "sunshine",
                "releases": [{"release_id": "sunshine-1", "version": "2.0", "guids": ["com.example.sunshine"], "games": ["kk"]}],
            },
            {
                "package_id": "unknown",
                "releases": [{"release_id": "unknown-1", "version": "3.0", "guids": ["com.example.unknown"], "games": ["kk"]}],
            },
        ],
    }
    result = reclassify_catalog_games(catalog, {
        "kk": {("com.example.shared", "1.0")},
        "kks": {("com.example.shared", "1.0"), ("com.example.sunshine", "2.0")},
    })

    assert result["changed"] == 2
    assert result["counts"] == {"kk": 1, "kks": 0, "both": 2, "unmatched": 1}
    assert catalog["packages"][0]["releases"][0]["games"] == ["kk", "kks"]
    assert catalog["packages"][1]["releases"][0]["games"] == ["kk", "kks"]
    assert catalog["packages"][2]["releases"][0]["games"] == ["kk"]


def test_add_release_allows_cross_game_and_withdrawn_guid_history_but_blocks_active_owner() -> None:
    def package(package_id, game, status):
        return {
            "package_id": package_id,
            "primary_guid": "com.example.shared",
            "name": package_id,
            "releases": [{
                "release_id": f"{package_id}-1",
                "version": "1",
                "status": status,
                "games": [game],
                "guids": ["com.example.shared"],
            }],
        }

    release = {
        "release_id": "target-2",
        "version": "2",
        "status": "active",
        "games": ["kk"],
        "guids": ["com.example.shared"],
    }
    catalog = {"packages": [package("old", "kk", "withdrawn"), package("sunshine", "kks", "active")]}
    add_release_to_catalog(
        catalog,
        release,
        package_id="target",
        primary_guid="com.example.shared",
        name="Target",
        author="",
        description="",
        website="",
        source_url="",
        license_name="MIT",
    )
    assert any(item["package_id"] == "target" for item in catalog["packages"])

    blocked = {"packages": [package("active-owner", "kk", "active")]}
    with pytest.raises(PluginCloudPublishError, match="already belongs") as error:
        add_release_to_catalog(
            blocked,
            release,
            package_id="target",
            primary_guid="com.example.shared",
            name="Target",
            author="",
            description="",
            website="",
            source_url="",
            license_name="MIT",
        )
    assert "complete KK/KKS BepisPlugins bundle" in str(error.value)


def test_add_release_rejects_single_dll_under_existing_bundle() -> None:
    catalog = {
        "packages": [{
            "package_id": "onion.kks.component.plugins.kks_bepisplugins",
            "primary_guid": "com.bepis.bepinex.colorcorrector",
            "name": "KKS_BepisPlugins",
            "releases": [],
        }],
    }
    with pytest.raises(PluginCloudPublishError, match="single-DLL") as error:
        add_release_to_catalog(
            catalog,
            {
                "release_id": "sideloader-only-21",
                "version": "21.0",
                "status": "active",
                "games": ["kks"],
                "guids": ["com.bepis.bepinex.sideloader"],
            },
            package_id="onion.kks.component.plugins.kks_bepisplugins",
            primary_guid="com.bepis.bepinex.sideloader",
            name="Sideloader",
            author="",
            description="",
            website="",
            source_url="",
            license_name="MIT",
        )
    assert "complete KK/KKS BepisPlugins bundle" in str(error.value)
