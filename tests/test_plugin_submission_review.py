import io
import json
from pathlib import Path

from core.koi_loader.plugin_manager import PluginDeclaration, PluginFileRecord, PluginScanResult
from core.koi_loader.plugin_package import inspect_plugin_package
from core.koi_loader.plugin_submission import discard_plugin_submission_draft, prepare_plugin_submission
from tools.plugin_submission_review import (
    CosPluginReviewStore,
    PluginReviewMetadata,
    build_release_from_submission,
    load_admin_config,
    load_submission_manifest,
    publish_reviewed_submission,
    save_admin_config,
    suggested_review_metadata,
)


class _NotFound(RuntimeError):
    status = 404


class _FakeCos:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def list_objects(self, **kwargs):
        prefix = kwargs["Prefix"]
        keys = sorted(key for key in self.objects if key.startswith(prefix))
        return {"Contents": [{"Key": key} for key in keys], "IsTruncated": "false"}

    def get_object(self, **kwargs):
        key = kwargs["Key"]
        if key not in self.objects:
            raise _NotFound(key)
        return {"Body": io.BytesIO(self.objects[key])}

    def put_object(self, **kwargs):
        body = kwargs["Body"]
        self.objects[kwargs["Key"]] = bytes(body.read()) if hasattr(body, "read") else bytes(body)
        return {}


def _fake_scan(game, bepinex, files, **_kwargs):
    path = files[0]
    declaration = PluginDeclaration(
        guid="com.example.reviewed",
        name="Reviewed Plugin",
        version="1.2.3",
        website="https://example.invalid/plugin",
        processes=["Koikatu"],
    )
    record = PluginFileRecord(
        path=str(path),
        relative_path=path.resolve().relative_to(Path(bepinex).resolve()).as_posix(),
        file_name=path.name,
        author="Example Author",
        description="Detected description",
        declarations=[declaration],
    )
    return PluginScanResult(game, str(bepinex), records=[record])


def _review_store(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    source = tmp_path / "Reviewed.dll"
    source.write_bytes(b"managed plugin")
    draft = prepare_plugin_submission(source, "kk")
    submission_id = "sub_" + "1" * 32
    state = {
        "schema": 1,
        "submission_id": submission_id,
        "request_id": draft.request_id,
        "request_digest": "a" * 64,
        "game": "kk",
        "source_kind": "dll",
        "original_name": draft.original_name,
        "object_key": f"submissions/pending/{submission_id}.zip",
        "size": draft.size,
        "sha256": draft.sha256,
        "scan_json": json.dumps(draft.scan.summary_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        "client_version": "2.3",
        "status": "pending_review",
        "created_at": 100,
        "upload_expires_at": 200,
        "completed_at": 150,
    }
    client = _FakeCos()
    client.objects[f"submissions/state/{submission_id}.json"] = json.dumps(state).encode()
    client.objects[state["object_key"]] = Path(draft.archive_path).read_bytes()
    return CosPluginReviewStore(client, bucket="isolated-123", prefix="submissions"), client, draft


def test_review_store_lists_downloads_validates_and_saves_status(tmp_path: Path, monkeypatch) -> None:
    store, _client, draft = _review_store(tmp_path, monkeypatch)
    try:
        progress = []
        items = store.list_submissions(progress_callback=lambda current, total: progress.append((current, total)))
        assert len(items) == 1
        assert progress == [(0, 1), (1, 1)]
        item = items[0]
        assert item.display_name == "Reviewed Plugin"
        assert item.display_version == "1.2.3"
        output = store.download_and_validate(item, tmp_path / "cache" / "review.zip")
        manifest = load_submission_manifest(output)
        assert manifest["declarations"][0]["guid"] == "com.example.reviewed"

        store.save_review(item.submission_id, "draft", metadata={"license": "MIT"})
        refreshed = store.get_submission(item.submission_id)
        assert refreshed.review_status == "draft"
        assert refreshed.metadata == {"license": "MIT"}
    finally:
        discard_plugin_submission_draft(draft)


def test_admin_config_round_trip_keeps_local_credentials(tmp_path: Path) -> None:
    path = tmp_path / "plugin_cloud_admin.local.json"
    saved = save_admin_config({
        "schema": 999,
        "cos_region": "ap-guangzhou",
        "tencentcloud_secret_id": "test-secret-id",
        "tencentcloud_secret_key": "test-secret-key",
        "tencentcloud_session_token": "",
    }, path)
    assert saved == path
    loaded = load_admin_config(path)
    assert loaded["schema"] == 1
    assert loaded["tencentcloud_secret_id"] == "test-secret-id"
    assert loaded["tencentcloud_secret_key"] == "test-secret-key"


def test_review_build_translates_submission_to_official_package(tmp_path: Path, monkeypatch) -> None:
    store, _client, draft = _review_store(tmp_path, monkeypatch)
    try:
        item = store.list_submissions()[0]
        archive = store.download_and_validate(item, tmp_path / "review.zip")
        manifest = load_submission_manifest(archive)
        suggested = suggested_review_metadata(item, manifest)
        assert suggested.primary_guid == "com.example.reviewed"
        assert suggested.author == "Example Author"
        metadata = PluginReviewMetadata(
            **{**suggested.__dict__, "license_name": "MIT", "description": "Reviewed description"}
        )
        output, release = build_release_from_submission(
            archive,
            tmp_path / "official.zip",
            metadata,
            game="kk",
        )
        package = inspect_plugin_package(output)
        assert package.manifest.guids == ("com.example.reviewed",)
        assert package.manifest.version == "1.2.3"
        assert release["artifact"]["sha256"] == package.archive_sha256
        assert all(not item.path.startswith("submission-") for item in package.manifest.files)
    finally:
        discard_plugin_submission_draft(draft)


def test_review_publish_updates_catalog_then_marks_approved(tmp_path: Path, monkeypatch) -> None:
    store, _client, draft = _review_store(tmp_path, monkeypatch)
    try:
        item = store.list_submissions()[0]
        archive = store.download_and_validate(item, tmp_path / "review.zip")
        manifest = load_submission_manifest(archive)
        suggested = suggested_review_metadata(item, manifest)
        metadata = PluginReviewMetadata(**{**suggested.__dict__, "license_name": "MIT"})

        def fake_publish(catalog, catalog_path, private_key_path, **kwargs):
            assert kwargs["package_path"].is_file()
            assert private_key_path.name == "private.pem"
            catalog["release_id"] = "catalog-test"
            return {"signed": {"release_id": "pointer-test"}}

        monkeypatch.setattr("tools.plugin_submission_review.publish_catalog_and_package", fake_publish)
        result = publish_reviewed_submission(
            store,
            item,
            archive,
            metadata,
            catalog_path=tmp_path / "catalog.json",
            private_key_path=tmp_path / "private.pem",
            output_dir=tmp_path / "packages",
        )
        assert result["catalog_release_id"] == "pointer-test"
        catalog = json.loads((tmp_path / "catalog.json").read_text(encoding="utf-8"))
        assert catalog["packages"][0]["description"] == "Detected description"
        reviewed = store.get_submission(item.submission_id)
        assert reviewed.review_status == "approved"
        assert reviewed.published["artifact_id"] == result["artifact_id"]

        # If the remote publish succeeded but the review marker had failed,
        # retrying from the saved catalog only repairs the marker.
        store.client.objects.pop(f"submissions/reviews/{item.submission_id}.json")
        second = publish_reviewed_submission(
            store,
            store.get_submission(item.submission_id),
            archive,
            metadata,
            catalog_path=tmp_path / "catalog.json",
            private_key_path=tmp_path / "private.pem",
            output_dir=tmp_path / "packages",
        )
        assert second["artifact_id"] == result["artifact_id"]
        assert store.get_submission(item.submission_id).review_status == "approved"
    finally:
        discard_plugin_submission_draft(draft)
