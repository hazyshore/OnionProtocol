from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from core.koi_loader.mod_update_mirror import (
    BetterRepackMirrorFile,
    ModUpdateMirrorError,
    discover_mod_updates_from_mirror,
    match_betterrepack_files,
)
from core.koi_loader.mod_updater import ModUpdateManifest, ModUpdateRemoteFile


def _mirror_payload(*, complete: bool = True) -> tuple[bytes, bytes]:
    catalog = {
        "schema": 1,
        "kind": "kkmanager_mod_update_index",
        "game": "kk",
        "complete": complete,
        "cancelled": False,
        "packs": [
            {
                "identity": "demo|mods/Pack|remote",
                "guid": "demo.guid",
                "name": "Demo Pack",
                "client_path": "mods/Pack",
                "server_path": "remote",
                "source_url": "https://example.test/",
                "recursive": True,
                "versioning": "size",
                "remove_extra_client_files": False,
                "install_by_default": "always",
                "supported_games": ["kk"],
                "conditions": [],
                "content_hashes": [],
                "files": [
                    {
                        "relative_path": "demo.zipmod",
                        "size": 5,
                        "modified_at": 0,
                        "remote_url": "https://example.test/demo.zipmod",
                        "crc32": 0,
                        "sb3u_hash": 0,
                    }
                ],
                "status": "complete",
                "error": "",
            }
        ],
    }
    raw = json.dumps(catalog, separators=(",", ":")).encode("utf-8")
    return gzip.compress(raw, mtime=0), raw


def _pointer(compressed: bytes) -> bytes:
    payload = {
        "schema": 1,
        "kind": "onionprotocol_mod_update_index_pointer",
        "release_id": "test-release",
        "artifacts": {
            "kk_json_gz": {
                "key": "mod-index/releases/test/kk_catalog.json.gz",
                "sha256": hashlib.sha256(compressed).hexdigest(),
                "bytes": len(compressed),
            },
            "kks_json_gz": {
                "key": "mod-index/releases/test/kks_catalog.json.gz",
                "sha256": hashlib.sha256(compressed).hexdigest(),
                "bytes": len(compressed),
            },
        },
    }
    return json.dumps(payload).encode("utf-8")


def test_mirror_catalog_is_converted_to_update_plan(tmp_path: Path, monkeypatch):
    compressed, _raw = _mirror_payload()
    pointer = _pointer(compressed)
    calls: list[str] = []

    def fake_read(url, _timeout, _cancel, *, max_bytes=0):
        calls.append(url)
        return pointer if url.endswith("latest.json") else compressed

    from core.koi_loader import mod_update_mirror

    monkeypatch.setattr(mod_update_mirror, "_read_url", fake_read)
    plan = discover_mod_updates_from_mirror("kk", tmp_path, cache_path=tmp_path / "cache", force_refresh=True)

    assert plan.source_mode == "mirror"
    assert len(plan.tasks) == 1
    assert plan.tasks[0].manifest.guid == "demo.guid"
    assert plan.tasks[0].items[0].action == "new"
    assert plan.tasks[0].items[0].selected
    assert len(calls) == 2


def test_mirror_cache_is_used_when_refresh_fails(tmp_path: Path, monkeypatch):
    compressed, _raw = _mirror_payload()
    pointer = _pointer(compressed)
    from core.koi_loader import mod_update_mirror

    monkeypatch.setattr(
        mod_update_mirror,
        "_read_url",
        lambda url, _timeout, _cancel, **_kwargs: pointer if url.endswith("latest.json") else compressed,
    )
    first = discover_mod_updates_from_mirror("kk", tmp_path, cache_path=tmp_path / "cache", force_refresh=True)
    assert first.tasks

    def fail(*_args, **_kwargs):
        raise ModUpdateMirrorError("offline")

    monkeypatch.setattr(mod_update_mirror, "_read_url", fail)
    second = discover_mod_updates_from_mirror("kk", tmp_path, cache_path=tmp_path / "cache", force_refresh=True)
    assert second.source_mode == "mirror"
    assert second.tasks[0].manifest.guid == "demo.guid"


def test_mirror_rejects_checksum_mismatch(tmp_path: Path, monkeypatch):
    compressed, _raw = _mirror_payload()
    pointer = json.loads(_pointer(compressed))
    pointer["artifacts"]["kk_json_gz"]["sha256"] = "0" * 64
    pointer_bytes = json.dumps(pointer).encode("utf-8")
    from core.koi_loader import mod_update_mirror

    monkeypatch.setattr(
        mod_update_mirror,
        "_read_url",
        lambda url, _timeout, _cancel, **_kwargs: pointer_bytes if url.endswith("latest.json") else compressed,
    )
    with pytest.raises(ModUpdateMirrorError, match="checksum"):
        discover_mod_updates_from_mirror("kk", tmp_path, cache_path=tmp_path / "cache", force_refresh=True)


def test_mirror_rejects_incomplete_catalog(tmp_path: Path, monkeypatch):
    compressed, _raw = _mirror_payload(complete=False)
    pointer = _pointer(compressed)
    from core.koi_loader import mod_update_mirror

    monkeypatch.setattr(
        mod_update_mirror,
        "_read_url",
        lambda url, _timeout, _cancel, **_kwargs: pointer if url.endswith("latest.json") else compressed,
    )
    with pytest.raises(ModUpdateMirrorError, match="incomplete"):
        discover_mod_updates_from_mirror("kk", tmp_path, cache_path=tmp_path / "cache", force_refresh=True)


def test_worker_falls_back_to_official_discovery(tmp_path: Path, monkeypatch):
    from core.koi_loader.mod_updater import ModUpdatePlan
    from ui.mod_upgrade import worker as worker_module

    monkeypatch.setattr(
        worker_module,
        "discover_mod_updates_from_mirror",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ModUpdateMirrorError("mirror offline")),
    )
    monkeypatch.setattr(
        worker_module,
        "discover_mod_updates",
        lambda *_args, **_kwargs: ModUpdatePlan("kk", str(tmp_path)),
    )
    results = []
    worker = worker_module.ModUpgradeWorker("check", "kk", str(tmp_path))
    worker.finished.connect(results.append)
    worker.run()

    assert len(results) == 1
    assert results[0].source_mode == "official-fallback"
    assert results[0].source_error == "mirror offline"


def test_betterrepack_files_match_official_manifest_paths_only():
    manifest = ModUpdateManifest(
        source_url="ftp://official.example/",
        guid="sideloader modpack - bleeding edge",
        name="Sideloader Modpack - Bleeding Edge",
        client_path="mods/Sideloader Modpack - Bleeding Edge",
        server_path="KK/mods/SideloaderModpack-BleedingEdge",
        recursive=True,
    )
    official = [
        ModUpdateRemoteFile("ftp://official.example/", manifest.guid, "Discord/a/mod.zipmod", "ftp://official.example/mod.zipmod", size=10),
        ModUpdateRemoteFile("ftp://official.example/", manifest.guid, "missing.zipmod", "ftp://official.example/missing.zipmod", size=20),
    ]
    mirror = [
        BetterRepackMirrorFile(
            "AISHS2/Sideloader Modpack - Bleeding Edge/Discord/a/mod.zipmod",
            "https://sideload.betterrepack.com/download/AISHS2/Sideloader%20Modpack%20-%20Bleeding%20Edge/Discord/a/mod.zipmod",
            size=10,
        ),
        BetterRepackMirrorFile(
            "AISHS2/Other Pack/missing.zipmod",
            "https://sideload.betterrepack.com/download/AISHS2/Other%20Pack/missing.zipmod",
            size=20,
        ),
    ]
    matched = match_betterrepack_files(manifest, official, mirror)
    assert [item.relative_path for item in matched] == ["Discord/a/mod.zipmod"]
    assert matched[0].remote_url.startswith("https://sideload.betterrepack.com/")
