from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from core.koi_loader.plugin_package import (
    PluginPackageManifest,
    build_deterministic_plugin_package,
    manifest_files_from_payload,
)
from tools.plugin_github_versions import (
    PluginGithubReviewError,
    _effective_license,
    catalog_github_candidates,
    github_asset_matches_game,
    github_repository,
    normalize_github_asset,
    stage_audited_releases,
)


def _plugin_zip(path: Path, relative: str, payload: bytes) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(relative, payload)


def test_github_repository_accepts_only_repository_urls() -> None:
    assert github_repository("https://github.com/IllusionMods/KK_Plugins/releases/tag/v1") == "IllusionMods/KK_Plugins"
    assert github_repository("https://github.com/owner/repo.git") == "owner/repo"
    assert github_repository("https://github.com/owner") == ""
    assert github_repository("https://example.invalid/owner/repo") == ""


def test_catalog_candidates_map_legacy_author_url_by_guid() -> None:
    current = {"packages": [{
        "package_id": "onion.kk.sample",
        "name": "Sample",
        "releases": [{"status": "active", "games": ["kk"], "guids": ["com.example.sample"]}],
    }]}
    metadata = {"packages": [{
        "author": "Author at https://github.com/example/sample/releases",
        "releases": [{"guids": ["com.example.sample"]}],
    }]}
    rows = catalog_github_candidates(current, metadata)
    assert rows[0]["repositories"] == ["example/sample"]
    assert rows[0]["games"] == ["kk"]


def test_game_asset_filter_does_not_mix_kk_and_kks() -> None:
    assert github_asset_matches_game("KK_Plugin_v1.zip", "kk")
    assert github_asset_matches_game("KKABMX_v5.zip", "kk")
    assert not github_asset_matches_game("KKS_Plugin_v1.zip", "kk")
    assert github_asset_matches_game("KKS_Plugin_v1.zip", "kks")
    assert not github_asset_matches_game("HS2_Plugin_v1.zip", "kks")
    assert github_asset_matches_game("KKSandbox.AnimBrowser.dll", "kk")
    assert not github_asset_matches_game("KKSandbox.AnimBrowser.dll", "kks")
    assert github_asset_matches_game("KKSSandbox.AnimBrowser.dll", "kks")
    assert not github_asset_matches_game("KKSSandbox.AnimBrowser.dll", "kk")


def test_unverified_license_requires_explicit_private_catalog_override() -> None:
    assert _effective_license("NOASSERTION") == ""
    assert _effective_license("NOASSERTION", allow_unverified=True) == "LicenseRef-Unverified"
    assert _effective_license("MIT", allow_unverified=True) == "MIT"


def test_nested_release_bundle_selects_only_requested_game(tmp_path: Path) -> None:
    kk = tmp_path / "KK_Sample_v1.zip"
    kks = tmp_path / "KKS_Sample_v1.zip"
    _plugin_zip(kk, "BepInEx/plugins/Sample.dll", b"kk")
    _plugin_zip(kks, "BepInEx/plugins/Sample.dll", b"kks")
    outer = tmp_path / "release.zip"
    with zipfile.ZipFile(outer, "w") as archive:
        archive.write(kk, kk.name)
        archive.write(kks, kks.name)
        archive.writestr("Unsupported/readme.txt", "ignored")

    payload = tmp_path / "payload"
    selected = normalize_github_asset(outer, payload, game="kk")
    assert selected == [kk.name]
    assert (payload / "BepInEx/plugins/Sample.dll").read_bytes() == b"kk"


def test_nested_release_bundle_rejects_different_path_collisions(tmp_path: Path) -> None:
    first = tmp_path / "KK_First.zip"
    second = tmp_path / "KK_Second.zip"
    _plugin_zip(first, "BepInEx/plugins/Shared.dll", b"first")
    _plugin_zip(second, "BepInEx/plugins/Shared.dll", b"second")
    outer = tmp_path / "release.zip"
    with zipfile.ZipFile(outer, "w") as archive:
        archive.write(first, first.name)
        archive.write(second, second.name)

    with pytest.raises(PluginGithubReviewError, match="path collision"):
        normalize_github_asset(outer, tmp_path / "payload", game="kk")


def test_stage_audited_release_verifies_package_and_updates_reviewed_metadata(tmp_path: Path) -> None:
    payload = tmp_path / "payload"
    plugin = payload / "BepInEx/plugins/Sample.dll"
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b"managed fixture")
    files = manifest_files_from_payload(payload, entrypoint_paths=["BepInEx/plugins/Sample.dll"])
    manifest = PluginPackageManifest(
        "sample.package", "sample-github-v2", "2.0", ("kk",), ("com.example.sample",), files,
        {"com.example.sample": "2.0"},
    )
    archive = build_deterministic_plugin_package(payload, manifest, tmp_path / "sample.zip")
    digest = __import__("hashlib").sha256(archive.read_bytes()).hexdigest()
    release = {
        "release_id": "sample-github-v2",
        "version": "2.0",
        "channel": "stable",
        "status": "active",
        "games": ["kk"],
        "published_at": "2026-08-29T00:00:00Z",
        "guids": ["com.example.sample"],
        "guid_versions": {"com.example.sample": "2.0"},
        "dependencies": [],
        "conflicts": [],
        "owned_paths": [item.path for item in files],
        "artifact": {"artifact_id": "kk/sample/2.zip", "size": archive.stat().st_size, "sha256": digest},
    }
    catalog = {"packages": [{
        "package_id": "sample.package",
        "primary_guid": "com.example.sample",
        "name": "Sample",
        "license": "LicenseRef-Unverified",
        "releases": [{
            "release_id": "sample-1",
            "version": "1.0",
            "status": "active",
            "games": ["kk"],
            "guids": ["com.example.sample"],
        }],
    }]}
    report = {
        "schema": 1,
        "source": "github-release",
        "package_id": "sample.package",
        "game": "kk",
        "tag": "v2",
        "archive": str(archive),
        "license": "MIT",
        "source_url": "https://github.com/example/sample/tree/v2",
        "release": release,
    }

    staged, plan = stage_audited_releases(catalog, [report])
    package = staged["packages"][0]
    assert package["license"] == "MIT"
    assert package["source_url"].endswith("/tree/v2")
    assert [item["version"] for item in package["releases"]] == ["2.0", "1.0"]
    assert plan[0]["uploaded"] is False
    assert catalog["packages"][0]["license"] == "LicenseRef-Unverified"
