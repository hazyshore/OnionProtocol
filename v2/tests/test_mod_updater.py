from __future__ import annotations

from pathlib import Path
import json
import time
from concurrent.futures import ThreadPoolExecutor
import zipfile

import pytest
from PySide6.QtCore import Qt

from core.koi_loader.mod_updater import (
    ModUpdateManifest,
    ModUpdateRemoteFile,
    apply_mod_update,
    build_update_task,
    fetch_update_sources,
    manifest_applies,
    parse_update_manifest,
)
from core.koi_loader.mod_update_index import build_remote_mod_update_index, write_remote_mod_update_index


MANIFEST = """<Updates><Version>5</Version><UpdateInfo>
<GUID>demo.guid</GUID><Name>Demo Modpack</Name><ClientPath>mods\\Demo</ClientPath>
<ServerPath>files</ServerPath><Recursive>true</Recursive><RemoveExtraClientFiles>true</RemoveExtraClientFiles>
<Versioning>Contents</Versioning><InstallByDefault>Always</InstallByDefault>
<SupportedGames><GameType>KK</GameType></SupportedGames>
<Conditions><Condition Type=\"ClientFileNotExists\" Operand=\"never.flag\" /></Conditions>
<ContentHashes><ContentHash RelativeFileName=\"a.zipmod\" FileHash=\"0x352441c2\" /></ContentHashes>
</UpdateInfo></Updates>"""


def test_parse_manifest_and_conditions(tmp_path: Path):
    entries = parse_update_manifest(MANIFEST, "https://example.test/source/")
    assert len(entries) == 1
    item = entries[0]
    assert item.guid == "demo.guid"
    assert item.target_relative_path == "mods/Demo"
    assert item.recursive is True
    assert item.remove_extra_client_files is True
    assert item.versioning == "contents"
    assert item.content_hashes[0].file_hash == 0x352441C2
    assert manifest_applies(item, "kk", tmp_path)
    assert not manifest_applies(item, "kks", tmp_path)
    (tmp_path / "never.flag").write_text("1", encoding="utf-8")
    assert not manifest_applies(item, "kk", tmp_path)


def test_source_list_rot13_is_decoded():
    source = "https://enj.rknzcyr.pbz/hcqngrf.com"
    result = fetch_update_sources(fetcher=lambda _url, _timeout: (source + "\n# comment\n").encode())
    assert result[0].url == "https://raw.example.com/updates.com"


def test_download_url_normalizes_ftp_spaces_before_request():
    from core.koi_loader import mod_updater

    raw = "ftp://user:pass@example.test:2121/KK/mods/Sideloader Modpack - Animations/[author]Custom Animations.zipmod"
    normalized = mod_updater._normalize_remote_url(raw)
    assert " " not in normalized
    assert "Sideloader%20Modpack%20-%20Animations" in normalized
    assert "%5Bauthor%5DCustom%20Animations.zipmod" in normalized


def test_resumable_download_cache_is_stable_across_batches(tmp_path: Path):
    from core.koi_loader import mod_updater

    first = mod_updater._download_cache_path(
        tmp_path,
        "ftp://user:pass@example.test:2121/KK/mods/file.zipmod",
        "file.zipmod",
        123,
    )
    second = mod_updater._download_cache_path(
        tmp_path,
        "ftp://other:secret@example.test:2121/KK/mods/file.zipmod",
        "file.zipmod",
        123,
    )
    assert first == second
    assert ".downloads" in first.parts


def test_expired_download_cache_is_cleaned_without_touching_backups(tmp_path: Path):
    from core.koi_loader import mod_updater

    cache = mod_updater._download_cache_path(tmp_path, "https://example.test/file", "file", 1)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(b"x")
    backup = tmp_path / "OnionProtocol_Backups" / "ModUpdates" / "batch" / "batch.json"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text("{}", encoding="utf-8")
    old = time.time() - 8 * 86400
    import os
    os.utime(cache, (old, old))
    removed = mod_updater.cleanup_mod_update_staging(tmp_path, retention_days=7)
    assert str(cache) in removed
    assert backup.is_file()


def test_path_traversal_is_rejected(tmp_path: Path):
    manifest = ModUpdateManifest(
        source_url="https://example.test/",
        guid="x",
        name="x",
        client_path="mods",
        server_path="files",
        install_by_default="always",
    )
    with pytest.raises(ValueError):
        build_update_task(
            manifest,
            [ModUpdateRemoteFile(manifest.source_url, manifest.guid, "../bad", "https://example.test/bad")],
            tmp_path,
        )


def test_schema_version_and_expands_guid_are_applied(tmp_path: Path):
    body = """<Updates><Version>5</Version><UpdateInfo><GUID>base</GUID><Name>Base</Name><ClientPath>mods</ClientPath><ServerPath>base</ServerPath><InstallByDefault>Always</InstallByDefault></UpdateInfo><UpdateInfo><GUID>ext</GUID><Name>Extension</Name><ClientPath>mods</ClientPath><ServerPath>ext</ServerPath><ExpandsGUID>base</ExpandsGUID><InstallByDefault>Always</InstallByDefault></UpdateInfo></Updates>"""
    manifests = parse_update_manifest(body, "https://example.test/")
    base, extension = manifests
    base_task = build_update_task(base, [ModUpdateRemoteFile(base.source_url, base.guid, "same.zipmod", "https://example.test/base")], tmp_path)
    extension_task = build_update_task(extension, [ModUpdateRemoteFile(extension.source_url, extension.guid, "same.zipmod", "https://example.test/ext")], tmp_path)
    from core.koi_loader.mod_updater import _apply_manifest_expansions
    assert not _apply_manifest_expansions([base_task, extension_task])
    assert not base_task.items


def test_disabled_zipmod_is_updated_in_place(tmp_path: Path):
    target = tmp_path / "mods"
    target.mkdir()
    disabled = target / "demo.zipmod.disabled"
    disabled.write_bytes(b"old")
    manifest = ModUpdateManifest("https://example.test/", "x", "x", "mods", install_by_default="always")
    task = build_update_task(manifest, [ModUpdateRemoteFile(manifest.source_url, manifest.guid, "demo.zipmod", "https://example.test/demo", size=4)], tmp_path)
    assert task.items[0].target_path == str(disabled)
    assert task.items[0].action == "update"


def test_file_archive_source_lists_and_extracts_members(tmp_path: Path):
    archive = tmp_path / "source.zip"
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr("Updates.xml", "<Updates><Version>5</Version><UpdateInfo><GUID>x</GUID><Name>X</Name><ClientPath>mods</ClientPath><ServerPath>files</ServerPath></UpdateInfo></Updates>")
        stream.writestr("files/demo.zipmod", b"abc")
    from core.koi_loader.mod_updater import discover_mod_updates
    plan = discover_mod_updates("kk", tmp_path, source_urls=[archive.as_uri()], force_refresh=True)
    assert plan.tasks and plan.tasks[0].items[0].remote_url.startswith("archive://")


def test_delete_batch_validates_backup_root(tmp_path: Path):
    from core.koi_loader.mod_updater import delete_mod_update_batch
    batch = tmp_path / "OnionProtocol_Backups" / "ModUpdates" / "id"
    batch.mkdir(parents=True)
    manifest = batch / "batch.json"
    manifest.write_text("{}", encoding="utf-8")
    delete_mod_update_batch(manifest, tmp_path)
    assert not batch.exists()
    outside = tmp_path / "outside" / "batch.json"
    outside.parent.mkdir()
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        delete_mod_update_batch(outside, tmp_path)


def test_build_task_marks_extra_without_selecting_it(tmp_path: Path):
    target = tmp_path / "mods" / "Demo"
    target.mkdir(parents=True)
    (target / "old.zipmod").write_bytes(b"old")
    manifest = ModUpdateManifest(
        source_url="file:///remote/",
        guid="x",
        name="x",
        client_path="mods/Demo",
        server_path="files",
        remove_extra_client_files=True,
        install_by_default="Always",
    )
    task = build_update_task(
        manifest,
        [ModUpdateRemoteFile(manifest.source_url, manifest.guid, "new.zipmod", "file:///remote/new.zipmod", size=3)],
        tmp_path,
    )
    assert task.selected
    assert {item.action for item in task.items} == {"new", "extra"}
    assert not next(item for item in task.items if item.action == "extra").selected


def test_apply_rolls_back_one_modpack_when_one_file_fails(tmp_path: Path, monkeypatch):
    target = tmp_path / "mods" / "Demo"
    target.mkdir(parents=True)
    old = target / "old.zipmod"
    old.write_bytes(b"old")
    good = target / "good.zipmod"
    bad = target / "bad.zipmod"
    manifest = ModUpdateManifest("file:///remote/", "x", "x", "mods/Demo", install_by_default="Always")
    task = build_update_task(
        manifest,
        [
            ModUpdateRemoteFile(manifest.source_url, manifest.guid, "good.zipmod", good.as_uri(), size=4),
            ModUpdateRemoteFile(manifest.source_url, manifest.guid, "bad.zipmod", bad.as_uri(), size=99),
        ],
        tmp_path,
    )
    from core.koi_loader import mod_updater

    monkeypatch.setattr(mod_updater, "check_running_game_processes", lambda: type("C", (), {"checked": True, "running_processes": (), "error": ""})())
    monkeypatch.setattr(mod_updater, "clear_sideloader_zipmod_cache", lambda _config: type("C", (), {"errors": []})())
    monkeypatch.setattr(mod_updater, "_download_file", lambda _url, destination, _timeout: destination.write_bytes(b"good" if destination.name.startswith("good") else b"bad"))
    from core.koi_loader.mod_updater import ModUpdatePlan

    result = apply_mod_update(ModUpdatePlan("kk", str(tmp_path), tasks=[task]), config={})
    assert not good.exists()
    assert not bad.exists()
    assert result.status == "failed"
    assert all(item.status == "rolled_back" for item in result.items)


def test_apply_reports_download_progress_before_commit(tmp_path: Path, monkeypatch):
    remote = tmp_path / "remote"
    remote.mkdir()
    first_source = remote / "first.zipmod"
    second_source = remote / "second.zipmod"
    first_source.write_bytes(b"first")
    second_source.write_bytes(b"second")
    manifest = ModUpdateManifest(
        remote.as_uri() + "/",
        "progress-guid",
        "Progress Modpack",
        "mods/Progress",
        install_by_default="Always",
    )
    task = build_update_task(
        manifest,
        [
            ModUpdateRemoteFile(manifest.source_url, manifest.guid, first_source.name, first_source.as_uri(), size=5),
            ModUpdateRemoteFile(manifest.source_url, manifest.guid, second_source.name, second_source.as_uri(), size=6),
        ],
        tmp_path,
    )
    from core.koi_loader import mod_updater
    from core.koi_loader.mod_updater import ModUpdatePlan

    monkeypatch.setattr(mod_updater, "check_running_game_processes", lambda: type("C", (), {"checked": True, "running_processes": (), "error": ""})())
    monkeypatch.setattr(mod_updater, "clear_sideloader_zipmod_cache", lambda _config: type("C", (), {"errors": []})())
    monkeypatch.setattr(mod_updater, "_refresh_updated_zipmod_index", lambda *_args: [])
    events = []

    result = apply_mod_update(
        ModUpdatePlan("kk", str(tmp_path), tasks=[task]),
        config={},
        progress_callback=lambda *event: events.append(event) or True,
    )

    assert result.status == "completed"
    assert [event[0] for event in events] == ["download", "download", "apply", "apply"]
    assert [event[1] for event in events] == [1, 2, 3, 4]
    assert all(event[2] == 4 for event in events)


def test_ftp_listing_waits_for_slot_without_using_network_timeout(monkeypatch):
    from core.koi_loader import mod_updater

    manifest = ModUpdateManifest(
        "ftp://example.test:2121",
        "x",
        "x",
        "mods",
        "remote",
    )
    active = 0
    peak = 0

    def fake_listing(_url, _guid, _recursive, _timeout, _cancel):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        time.sleep(0.05)
        active -= 1
        return []

    monkeypatch.setattr(mod_updater, "_remote_files_from_ftp", fake_listing)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _item: mod_updater.list_remote_files(manifest, timeout=0.01), range(2)))

    assert results == [[], []]
    assert peak == 1


def test_remote_urls_quote_spaces_without_double_encoding():
    from core.koi_loader import mod_updater

    base = "ftp://user:pass@example.test:2121/KK/mods/Sideloader Modpack - Fixes"
    joined = mod_updater._join_remote_url(base, "Contents/Some File.zipmod")
    assert joined == "ftp://user:pass@example.test:2121/KK/mods/Sideloader%20Modpack%20-%20Fixes/Contents/Some%20File.zipmod"
    assert mod_updater._normalize_remote_url(joined) == joined
    assert mod_updater._ftp_url_parts(base)[2] == "/KK/mods/Sideloader Modpack - Fixes"


def test_update_table_models_accept_check_state_enum_and_integer():
    from ui.mod_upgrade.models import ModUpdateFileModel, ModUpdateTaskModel
    from core.koi_loader.mod_updater import ModUpdateItem, ModUpdateTask

    task_model = ModUpdateTaskModel()
    task = ModUpdateTask(manifest=ModUpdateManifest("file:///", "x", "x", "mods"))
    task_model.set_tasks([task])
    task_index = task_model.index(0, 0)
    assert task_model.setData(task_index, Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    assert task.selected
    assert task_model.setData(task_index, Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)
    assert not task.selected

    file_model = ModUpdateFileModel()
    item = ModUpdateItem("extra", "x", "x")
    file_model.set_task(ModUpdateTask(manifest=task.manifest, items=[item]))
    file_index = file_model.index(0, 0)
    assert file_model.setData(file_index, Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)
    assert item.selected
    assert file_model.setData(file_index, Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
    assert not item.selected

    # Safe download rows are individually selectable from the file details
    # table, while unsafe rows remain locked by the model's safety boundary.
    download = ModUpdateItem("update", "download.bin", "download.bin", safe=True)
    unsafe = ModUpdateItem("update", "unsafe.bin", "unsafe.bin", safe=False)
    file_model.set_task(ModUpdateTask(manifest=task.manifest, items=[download, unsafe]))
    download_index = file_model.index(0, 0)
    unsafe_index = file_model.index(1, 0)
    assert file_model.flags(download_index) & Qt.ItemFlag.ItemIsUserCheckable
    assert not (file_model.flags(unsafe_index) & Qt.ItemFlag.ItemIsUserCheckable)
    assert file_model.setData(download_index, Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    assert download.selected
    assert not file_model.setData(unsafe_index, Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)


def test_remote_update_index_builds_complete_tree_without_publishing_credentials(tmp_path, monkeypatch):
    from core.koi_loader import mod_update_index

    source_url = "ftp://user:password@example.test:2121"

    def fake_read(url, _timeout):
        if url.endswith("Updates.xml"):
            return MANIFEST.encode("utf-8")
        return b"<Updates />"

    def fake_list(manifest, timeout=30.0, cancel=None):
        return [
            ModUpdateRemoteFile(
                manifest.source_url,
                manifest.guid,
                "Author/demo.zipmod",
                f"{manifest.source_url}/{manifest.server_path}/Author/demo.zipmod",
                size=123,
            )
        ]

    monkeypatch.setattr(mod_update_index, "_http_read", fake_read)
    monkeypatch.setattr(mod_update_index, "list_remote_files", fake_list)
    result = build_remote_mod_update_index("kk", source_urls=[source_url], pack_filter="Demo")

    assert result.complete
    assert result.file_count == 1
    assert result.packs[0].status == "complete"
    assert "user:password" not in str(result.to_dict())

    json_path = write_remote_mod_update_index(result, tmp_path / "catalog.json")
    gzip_path = write_remote_mod_update_index(result, tmp_path / "catalog.json.gz")
    assert json_path.is_file()
    assert gzip_path.is_file()


def test_remote_update_index_refuses_partial_publish(tmp_path):
    from core.koi_loader.mod_update_index import RemoteModUpdateIndex

    incomplete = RemoteModUpdateIndex("kk", errors=["directory failed"])
    with pytest.raises(ValueError):
        write_remote_mod_update_index(incomplete, tmp_path / "catalog.json")


def test_monotorrent_path_prefers_explicit_runtime(tmp_path: Path):
    from core.koi_loader.mod_updater import _monotorrent_path

    runtime = tmp_path / "MonoTorrentHost.exe"
    runtime.write_bytes(b"runtime")
    assert _monotorrent_path({"mod_upgrade_monotorrent_path": str(runtime)}) == runtime


def test_monotorrent_request_contains_selection_and_seeding_settings(tmp_path: Path, monkeypatch):
    from core.koi_loader import mod_updater

    runtime = tmp_path / "MonoTorrentHost.exe"
    runtime.write_bytes(b"runtime")

    def bencode(value):
        if isinstance(value, int):
            return f"i{value}e".encode("ascii")
        if isinstance(value, bytes):
            return str(len(value)).encode("ascii") + b":" + value
        if isinstance(value, list):
            return b"l" + b"".join(bencode(item) for item in value) + b"e"
        return b"d" + b"".join(bencode(key) + bencode(value[key]) for key in sorted(value)) + b"e"

    descriptor = bencode({
        b"announce": b"http://127.0.0.1:1/a",
        b"info": {
            b"files": [
                {b"length": 3, b"path": [b"keep.bin"]},
                {b"length": 4, b"path": [b"skip.bin"]},
            ],
            b"name": b"root",
            b"piece length": 16384,
            b"pieces": b"0" * 20,
        },
    })
    captured = {}

    def fake_run(command, completion_path, **kwargs):
        captured["command"] = command
        captured["request"] = json.loads(Path(command[1]).read_text(encoding="utf-8"))
        captured["keep_seeding"] = kwargs["keep_seeding"]
        completion_path.write_text("complete", encoding="ascii")
        return "seed-process"

    monkeypatch.setattr(mod_updater, "_run_monotorrent_process", fake_run)
    detached = mod_updater._download_torrent_with_monotorrent(
        descriptor,
        tmp_path / "downloads",
        timeout=1,
        selected_paths=["root/keep.bin"],
        config={
            "mod_upgrade_monotorrent_path": str(runtime),
            "mod_upgrade": {
                "p2p_port": 23456,
                "p2p_port_forward": True,
                "p2p_upload_limit": 1024,
                "p2p_seed_after_complete": True,
            },
        },
    )

    assert detached == "seed-process"
    assert captured["command"][0] == str(runtime)
    assert captured["request"]["selectedPaths"] == ["root/keep.bin"]
    assert captured["request"]["listenPort"] == 23456
    assert captured["request"]["portForward"] is True
    assert captured["request"]["uploadLimit"] == 1024
    assert captured["request"]["seedAfterComplete"] is True
    assert captured["keep_seeding"] is True
