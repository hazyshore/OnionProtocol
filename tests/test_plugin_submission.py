from __future__ import annotations

import io
import json
import stat
import urllib.error
import zipfile
from pathlib import Path

import pytest

from core.koi_loader.plugin_cloud_catalog import PluginCloudConfig
from core.koi_loader.plugin_manager import (
    PluginDeclaration,
    PluginDependency,
    PluginFileRecord,
    PluginScanResult,
)
from core.koi_loader.plugin_submission import (
    PLUGIN_SUBMISSION_KIND,
    PLUGIN_SUBMISSION_MANIFEST,
    PluginSubmissionError,
    discard_plugin_upload_batch,
    discard_plugin_submission_draft,
    get_plugin_submission_capabilities,
    infer_plugin_submission_record_game,
    infer_plugin_submission_source_game,
    prepare_plugin_upload_directory,
    prepare_plugin_submission,
    submit_plugin_submission,
)


class _Response:
    def __init__(self, payload: bytes = b"", *, headers=None):
        self.stream = io.BytesIO(payload)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self.stream.read(size)


def _fake_scan(game, bepinex, files, **_kwargs):
    records = []
    for index, path in enumerate(files):
        declaration = PluginDeclaration(
            guid=f"com.example.plugin{index}",
            name=f"Example {index}",
            version="1.2.3",
            dependencies=[PluginDependency("com.example.dependency", "hard", "1.0")],
            processes=["Koikatu.exe"],
            website="https://example.invalid/plugin",
        )
        records.append(PluginFileRecord(
            path=str(path),
            relative_path=path.resolve().relative_to(Path(bepinex).resolve()).as_posix(),
            file_name=path.name,
            declarations=[declaration],
        ))
    return PluginScanResult(game, str(bepinex), records=records)


@pytest.mark.parametrize("source_kind", ["dll", "directory", "zip"])
def test_prepare_submission_bundle_is_anonymous_and_verified(tmp_path: Path, monkeypatch, source_kind: str) -> None:
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    if source_kind == "dll":
        source = tmp_path / "Sample.dll"
        source.write_bytes(b"managed plugin")
    elif source_kind == "directory":
        source = tmp_path / "Source Folder"
        dll = source / "BepInEx" / "plugins" / "Sample.dll"
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b"managed plugin")
    else:
        source = tmp_path / "Sample.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("BepInEx/plugins/Sample.dll", b"managed plugin")

    draft = prepare_plugin_submission(source, "kk")
    try:
        assert draft.source_kind == source_kind
        assert draft.scan.guids == ("com.example.plugin0",)
        assert len(draft.sha256) == 64
        with zipfile.ZipFile(draft.archive_path) as archive:
            manifest = json.loads(archive.read(PLUGIN_SUBMISSION_MANIFEST))
            assert manifest["kind"] == PLUGIN_SUBMISSION_KIND
            assert manifest["game"] == "kk"
            assert manifest["files"][0]["path"].startswith("BepInEx/plugins/")
            assert archive.read("payload/" + manifest["files"][0]["path"]) == b"managed plugin"
            serialized = json.dumps(manifest, ensure_ascii=False)
            assert str(tmp_path) not in serialized
            assert "device_id" not in serialized
            assert "contact" not in serialized
    finally:
        staging = Path(draft.staging_path)
        discard_plugin_submission_draft(draft)
        assert not staging.exists()


@pytest.mark.parametrize("member", ["../evil.dll", "C:/evil.dll", "BepInEx/plugins/file.dll:stream"])
def test_prepare_submission_rejects_unsafe_zip_paths(tmp_path: Path, member: str) -> None:
    source = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(member, b"bad")
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(source, "kk")
    assert exc.value.code == "submission_unsafe_path"


def test_prepare_submission_rejects_config_and_missing_declaration(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "with-config"
    dll = source / "BepInEx" / "plugins" / "Sample.dll"
    cfg = source / "BepInEx" / "plugins" / "Sample.cfg"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"dll")
    cfg.write_text("private player config", encoding="utf-8")
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    with pytest.raises(Exception) as exc:
        prepare_plugin_submission(source, "kk")
    assert getattr(exc.value, "code", "") == "config_forbidden"

    cfg.unlink()
    monkeypatch.setattr(
        "core.koi_loader.plugin_submission._scan_plugin_path",
        lambda game, bepinex, files, **kwargs: PluginScanResult(game, str(bepinex)),
    )
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(source, "kk")
    assert exc.value.code == "submission_declaration_missing"


def test_prepare_submission_maps_target_and_scanner_errors(tmp_path: Path, monkeypatch) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "Sample.dll").write_bytes(b"dll")
    (outside / "readme.txt").write_text("resource", encoding="utf-8")
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(outside, "kk")
    assert exc.value.code == "submission_forbidden_target"

    standard = tmp_path / "standard"
    dll = standard / "BepInEx" / "plugins" / "Sample.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"dll")

    def missing_host(*_args, **_kwargs):
        from core.koi_loader.plugin_manager import PluginManagerError

        raise PluginManagerError("metadata_host_missing", "metadata-host.exe")

    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", missing_host)
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(standard, "kk")
    assert exc.value.code == "submission_metadata_host_missing"


def test_prepare_submission_accepts_multiple_dlls_and_rejects_duplicate_guid(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "multi"
    plugins = source / "BepInEx" / "plugins"
    plugins.mkdir(parents=True)
    (plugins / "One.dll").write_bytes(b"one")
    (plugins / "Two.dll").write_bytes(b"two")
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    draft = prepare_plugin_submission(source, "kk")
    try:
        assert len(draft.scan.guids) == 2
        assert sum(item.entrypoint for item in draft.scan.files) == 2
    finally:
        discard_plugin_submission_draft(draft)

    def duplicate_scan(game, bepinex, files, **kwargs):
        result = _fake_scan(game, bepinex, files, **kwargs)
        for record in result.records:
            record.duplicate_guids = ["com.example.duplicate"]
        return result

    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", duplicate_scan)
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(source, "kk")
    assert exc.value.code == "submission_duplicate_guid"


def test_prepare_submission_uses_declared_guids_and_normalizes_summary(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "Timeline.dll"
    source.write_bytes(b"managed plugin")

    def timeline_scan(game, bepinex, files, **_kwargs):
        path = files[0]
        declaration = PluginDeclaration(
            guid="  com.joan6694.illusionplugins.timeline  ",
            name="  Timeline  ",
            version="  1.5.6  ",
            dependencies=[PluginDependency("  marco.kkapi  ", "HARD", "  1.43  ")],
            processes=["  CharaStudio  "],
        )
        record = PluginFileRecord(
            path=str(path),
            relative_path=path.resolve().relative_to(Path(bepinex).resolve()).as_posix(),
            file_name=path.name,
            declarations=[declaration],
            ext_data_guids=["timeline"],
        )
        return PluginScanResult(game, str(bepinex), records=[record])

    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", timeline_scan)
    draft = prepare_plugin_submission(source, "kk")
    try:
        assert draft.scan.guids == ("com.joan6694.illusionplugins.timeline",)
        assert draft.scan.names == ("Timeline",)
        assert draft.scan.versions == ("1.5.6",)
        assert draft.scan.dependencies == ("hard:marco.kkapi:1.43",)
        assert draft.scan.processes == ("charastudio",)
    finally:
        discard_plugin_submission_draft(draft)


def test_prepare_plugin_upload_directory_builds_items_and_skips_local_version_duplicates(
    tmp_path: Path,
    monkeypatch,
) -> None:
    plugins = tmp_path / "BepInEx" / "plugins"
    plugins.mkdir(parents=True)
    for name in ("One.dll", "OneCopy.dll", "Two.dll"):
        (plugins / name).write_bytes(name.encode("ascii"))

    scan_calls = 0

    def directory_scan(game, bepinex, files, **_kwargs):
        nonlocal scan_calls
        scan_calls += 1
        assert scan_calls == 1
        records = []
        for path in files:
            identity = "one" if path.stem.casefold().startswith("one") else "two"
            records.append(PluginFileRecord(
                path=str(path),
                relative_path=path.resolve().relative_to(Path(bepinex).resolve()).as_posix(),
                file_name=path.name,
                declarations=[PluginDeclaration(
                    guid=f"com.example.{identity}",
                    name=identity.title(),
                    version="1.0.0",
                )],
            ))
        return PluginScanResult(game, str(bepinex), records=records)

    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", directory_scan)
    batch = prepare_plugin_upload_directory(plugins, "kk")
    try:
        assert len(batch.drafts) == 2
        assert {draft.scan.guids[0] for draft in batch.drafts} == {
            "com.example.one",
            "com.example.two",
        }
        assert batch.local_duplicates == ("One 1.0.0",)
        assert scan_calls == 1
    finally:
        staging = [Path(draft.staging_path) for draft in batch.drafts]
        discard_plugin_upload_batch(batch)
        assert all(not path.exists() for path in staging)


def test_prepare_plugin_upload_directory_merges_process_specific_guid_declarations(
    tmp_path: Path,
    monkeypatch,
) -> None:
    plugins = tmp_path / "BepInEx" / "plugins"
    plugins.mkdir(parents=True)
    source = plugins / "LoveMachine.KK.dll"
    source.write_bytes(b"managed plugin")

    def directory_scan(game, bepinex, files, **_kwargs):
        path = files[0]
        shared = {
            "guid": "Sauceke.LoveMachine",
            "name": "LoveMachine",
            "version": "4.4.0",
        }
        record = PluginFileRecord(
            path=str(path),
            relative_path=path.resolve().relative_to(Path(bepinex).resolve()).as_posix(),
            file_name=path.name,
            declarations=[
                PluginDeclaration(**shared, processes=["Koikatu"]),
                PluginDeclaration(**shared, processes=["CharaStudio"]),
            ],
            duplicate_guids=["sauceke.lovemachine"],
        )
        return PluginScanResult(game, str(bepinex), records=[record])

    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", directory_scan)
    batch = prepare_plugin_upload_directory(plugins, "kk")
    try:
        assert len(batch.drafts) == 1
        assert batch.drafts[0].scan.guids == ("Sauceke.LoveMachine",)
        assert batch.drafts[0].scan.processes == ("charastudio", "koikatu")
        with zipfile.ZipFile(batch.drafts[0].archive_path) as archive:
            manifest = json.loads(archive.read(PLUGIN_SUBMISSION_MANIFEST))
        assert len(manifest["declarations"]) == 1
        assert manifest["declarations"][0]["processes"] == ["Koikatu", "CharaStudio"]
    finally:
        discard_plugin_upload_batch(batch)


def test_submission_game_inference_uses_install_path_and_process_filters(tmp_path: Path) -> None:
    kk_root = tmp_path / "Koikatu"
    kks_root = tmp_path / "KoikatsuSunshine"
    kk_plugins = kk_root / "BepInEx" / "plugins"
    kks_plugins = kks_root / "BepInEx" / "plugins"
    kk_plugins.mkdir(parents=True)
    kks_plugins.mkdir(parents=True)
    config = {"kk_root": str(kk_root), "kks_root": str(kks_root)}

    assert infer_plugin_submission_source_game(kks_plugins, config, "kk") == "kks"
    assert infer_plugin_submission_source_game(kk_plugins, config, "kks") == "kk"
    assert infer_plugin_submission_source_game(tmp_path / "unknown", config, "kks") == "kks"

    sunshine = PluginFileRecord(
        path="Sunshine.dll",
        declarations=[PluginDeclaration(
            guid="com.example.sunshine",
            name="Sunshine",
            version="1.0",
            processes=["KoikatsuSunshine.exe"],
        )],
    )
    koikatu = PluginFileRecord(
        path="Koikatu.dll",
        declarations=[PluginDeclaration(
            guid="com.example.koikatu",
            name="Koikatu",
            version="1.0",
            processes=["Koikatu.exe"],
        )],
    )
    shared = PluginFileRecord(
        path="Shared.dll",
        declarations=[PluginDeclaration(
            guid="com.example.shared",
            name="Shared",
            version="1.0",
            processes=["Koikatu.exe", "KoikatsuSunshine.exe"],
        )],
    )
    assert infer_plugin_submission_record_game(sunshine, "kk") == "kks"
    assert infer_plugin_submission_record_game(koikatu, "kks") == "kk"
    assert infer_plugin_submission_record_game(shared, "kks") == "kks"


def test_prepare_plugin_upload_directory_ignores_one_failed_item(
    tmp_path: Path,
    monkeypatch,
) -> None:
    plugins = tmp_path / "BepInEx" / "plugins"
    plugins.mkdir(parents=True)
    for name in ("Broken.dll", "Working.dll"):
        (plugins / name).write_bytes(name.encode("ascii"))

    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    original_prepare = prepare_plugin_submission

    def tolerant_prepare(source_path, *args, **kwargs):
        if Path(source_path).name == "Broken.dll":
            raise PluginSubmissionError("submission_prepare_failed", "broken test item")
        return original_prepare(source_path, *args, **kwargs)

    monkeypatch.setattr("core.koi_loader.plugin_submission.prepare_plugin_submission", tolerant_prepare)
    batch = prepare_plugin_upload_directory(plugins, "kk")
    try:
        assert len(batch.drafts) == 1
        assert batch.drafts[0].original_name == "Working.dll"
        assert batch.ignored_files == ("Broken.dll",)
    finally:
        discard_plugin_upload_batch(batch)


def test_prepare_submission_rejects_encrypted_and_link_zip(tmp_path: Path) -> None:
    encrypted = tmp_path / "encrypted.zip"
    with zipfile.ZipFile(encrypted, "w") as archive:
        archive.writestr("BepInEx/plugins/Sample.dll", b"dll")
    payload = bytearray(encrypted.read_bytes())
    local = payload.find(b"PK\x03\x04")
    central = payload.find(b"PK\x01\x02")
    assert local >= 0 and central >= 0
    payload[local + 6:local + 8] = (1).to_bytes(2, "little")
    payload[central + 8:central + 10] = (1).to_bytes(2, "little")
    encrypted.write_bytes(payload)
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(encrypted, "kk")
    assert exc.value.code == "submission_archive_encrypted"

    linked = tmp_path / "linked.zip"
    with zipfile.ZipFile(linked, "w") as archive:
        info = zipfile.ZipInfo("BepInEx/plugins/Sample.dll")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "target.dll")
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(linked, "kk")
    assert exc.value.code == "submission_archive_link"


def test_prepare_submission_rejects_duplicate_archive_member(tmp_path: Path) -> None:
    source = tmp_path / "duplicate.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("BepInEx/plugins/Sample.dll", b"first")
        archive.writestr("bepinex/PLUGINS/sample.dll", b"second")
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(source, "kk")
    assert exc.value.code == "submission_duplicate_path"


def test_prepare_submission_limits_and_cancel_cleanup(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "Sample.dll"
    source.write_bytes(b"managed plugin")
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(source, "kk", max_uncompressed_bytes=2)
    assert exc.value.code == "submission_uncompressed_too_large"

    staging = tmp_path / "forced-staging"
    monkeypatch.setattr("core.koi_loader.plugin_submission.tempfile.mkdtemp", lambda **kwargs: str(staging))
    with pytest.raises(PluginSubmissionError) as exc:
        prepare_plugin_submission(source, "kk", cancel_check=lambda: True)
    assert exc.value.code == "cancelled"
    assert not staging.exists()


def test_submission_capability_defaults_closed() -> None:
    def urlopen(request, timeout=0):
        assert "X-onion-device" not in request.headers
        return _Response(b'{"device_status":"not_required"}')

    capabilities = get_plugin_submission_capabilities(
        PluginCloudConfig(api_endpoint="https://api.example/v1", auth_mode="guest-db"),
        urlopen=urlopen,
    )
    assert capabilities == {"downloads": True, "submissions": False}


def test_submission_upload_retries_request_id_and_completes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    source = tmp_path / "Sample.dll"
    source.write_bytes(b"managed plugin")
    draft = prepare_plugin_submission(source, "kk")
    request_ids = []
    uploaded = bytearray()
    request_attempts = 0
    complete_attempts = 0

    def urlopen(request, timeout=0):
        nonlocal request_attempts, complete_attempts
        url = request.full_url
        if url.endswith("/submissions/request"):
            request_attempts += 1
            body = json.loads(bytes(request.data).decode("utf-8"))
            request_ids.append(body["request_id"])
            if request_attempts == 1:
                raise urllib.error.URLError("temporary")
            response = {
                "submission_id": "sub_123",
                "upload": {
                    "url": "https://cos.example/upload",
                    "headers": {"x-cos-meta-review": "pending"},
                    "expires_at": 2_000_000_000,
                },
            }
            return _Response(json.dumps(response).encode())
        if url == "https://cos.example/upload":
            while True:
                block = request.data.read(4)
                if not block:
                    break
                uploaded.extend(block)
            assert request.headers["Content-length"] == str(draft.size)
            return _Response()
        if url.endswith("/submissions/sub_123/complete"):
            complete_attempts += 1
            body = json.loads(bytes(request.data).decode("utf-8"))
            assert body["request_id"] == draft.request_id
            if complete_attempts == 1:
                raise urllib.error.URLError("temporary")
            return _Response(b'{"submission_id":"sub_123","accepted":true}')
        raise AssertionError(url)

    try:
        receipt = submit_plugin_submission(
            PluginCloudConfig(api_endpoint="https://api.example/v1"),
            draft,
            urlopen=urlopen,
        )
        assert receipt.submission_id == "sub_123"
        assert request_ids == [draft.request_id, draft.request_id]
        assert complete_attempts == 2
        assert bytes(uploaded) == Path(draft.archive_path).read_bytes()
    finally:
        discard_plugin_submission_draft(draft)


def test_submission_rejects_changed_draft_and_expired_upload_url(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    source = tmp_path / "Sample.dll"
    source.write_bytes(b"managed plugin")
    draft = prepare_plugin_submission(source, "kk")
    try:
        Path(draft.archive_path).write_bytes(b"changed")
        with pytest.raises(PluginSubmissionError) as exc:
            submit_plugin_submission(
                PluginCloudConfig(api_endpoint="https://api.example/v1"),
                draft,
                urlopen=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("network must not run")),
            )
        assert exc.value.code == "submission_draft_changed"
    finally:
        discard_plugin_submission_draft(draft)

    draft = prepare_plugin_submission(source, "kk")
    try:
        def expired(request, timeout=0):
            assert request.full_url.endswith("/submissions/request")
            return _Response(json.dumps({
                "submission_id": "sub_expired",
                "upload": {
                    "url": "https://cos.example/upload",
                    "headers": {},
                    "expires_at": 1,
                },
            }).encode())

        with pytest.raises(PluginSubmissionError) as exc:
            submit_plugin_submission(
                PluginCloudConfig(api_endpoint="https://api.example/v1"), draft, urlopen=expired,
            )
        assert exc.value.code == "submission_upload_expired"
    finally:
        discard_plugin_submission_draft(draft)


def test_submission_retries_interrupted_put(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    source = tmp_path / "Sample.dll"
    source.write_bytes(b"managed plugin")
    draft = prepare_plugin_submission(source, "kk")
    put_attempts = 0
    successful_upload = b""

    def urlopen(request, timeout=0):
        nonlocal put_attempts, successful_upload
        if request.full_url.endswith("/submissions/request"):
            return _Response(json.dumps({
                "submission_id": "sub_retry",
                "upload": {
                    "url": "https://cos.example/upload",
                    "headers": {},
                    "expires_at": 2_000_000_000,
                },
            }).encode())
        if request.full_url == "https://cos.example/upload":
            put_attempts += 1
            if put_attempts == 1:
                request.data.read(4)
                raise urllib.error.URLError("interrupted")
            successful_upload = request.data.read()
            return _Response()
        if request.full_url.endswith("/submissions/sub_retry/complete"):
            return _Response(b'{"submission_id":"sub_retry","accepted":true}')
        raise AssertionError(request.full_url)

    try:
        receipt = submit_plugin_submission(
            PluginCloudConfig(api_endpoint="https://api.example/v1"), draft, urlopen=urlopen,
        )
        assert receipt.submission_id == "sub_retry"
        assert put_attempts == 2
        assert successful_upload == Path(draft.archive_path).read_bytes()
    finally:
        discard_plugin_submission_draft(draft)
