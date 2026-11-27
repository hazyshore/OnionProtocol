from __future__ import annotations

import hashlib
import io
import json
import urllib.parse
import uuid
import zipfile
from pathlib import Path

import pytest

from app.version import APP_VERSION
from core.koi_loader.plugin_cloud_catalog import (
    CloudArtifact,
    CloudPluginPackage,
    CloudPluginRelease,
    PluginCatalog,
    PluginCloudConfig,
)
from core.koi_loader.plugin_manager import PluginDeclaration, PluginFileRecord, PluginScanResult
from core.koi_loader.plugin_submission import (
    discard_plugin_submission_draft,
    get_plugin_submission_capabilities,
    prepare_plugin_submission,
    submit_plugin_submission,
)
from tools.tencent_plugin_api.handler import (
    ApiProblem,
    LightweightPluginApiService,
    PluginApiService,
    _submission_controller_from_environment,
)
from tools.tencent_plugin_api.repository import PluginApiRepository, RepositoryError, SubmissionRow
from tools.tencent_plugin_api.submissions import (
    CosSubmissionStorage,
    CosSubmissionRepository,
    PluginSubmissionController,
    SubmissionLimits,
    SubmissionProblem,
)


class _Response:
    def __init__(self, payload: bytes = b"") -> None:
        self.stream = io.BytesIO(payload)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self.stream.read(size)


class _Storage:
    def __init__(self) -> None:
        self.rows = {}
        self.objects: dict[str, bytes] = {}
        self.issue_count = 0
        self.download_count = 0

    def issue_upload(self, row, ttl):
        self.issue_count += 1
        self.rows[row.submission_id] = row
        return f"https://upload.example/{row.submission_id}?ttl={ttl}", {
            "Content-Type": "application/zip",
            "Content-Length": str(row.size),
            "x-cos-meta-sha256": row.sha256,
        }

    def download_to(self, object_key, destination, max_bytes):
        self.download_count += 1
        payload = self.objects[object_key]
        if len(payload) > max_bytes:
            raise SubmissionProblem("submission_archive_too_large", 413)
        destination.write_bytes(payload)


class _CosError(RuntimeError):
    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


class _CosClient:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, **kwargs):
        key = kwargs["Key"]
        if kwargs.get("IfNoneMatch") == "*" and key in self.objects:
            raise _CosError(412)
        self.objects[key] = bytes(kwargs["Body"])
        return {"ETag": "test"}

    def get_object(self, **kwargs):
        key = kwargs["Key"]
        if key not in self.objects:
            raise _CosError(404)
        payload = self.objects[key]
        return {"Content-Length": str(len(payload)), "Body": io.BytesIO(payload)}

    def get_presigned_url(self, **kwargs):
        return f"https://cos.example/{kwargs['Key']}"


def _fake_scan(game, bepinex, files, **_kwargs):
    records = []
    for index, path in enumerate(files):
        records.append(PluginFileRecord(
            path=str(path),
            relative_path=path.resolve().relative_to(Path(bepinex).resolve()).as_posix(),
            file_name=path.name,
            declarations=[PluginDeclaration(
                guid=f"com.example.submission{index}",
                name=f"Submission {index}",
                version="1.0.0",
                processes=["Koikatu.exe"],
            )],
        ))
    return PluginScanResult(game, str(bepinex), records=records)


@pytest.fixture
def submission_api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PLUGIN_API_SQLITE_PATH", str(tmp_path / "submissions.sqlite3"))
    repository = PluginApiRepository.from_environment()
    repository.initialize_sqlite()
    storage = _Storage()
    controller = PluginSubmissionController(
        repository,
        storage,
        enabled=True,
        object_prefix="isolated-submissions",
        limits=SubmissionLimits(upload_ttl=120),
    )
    catalog = PluginCatalog("catalog", "", "a" * 64, [])
    service = LightweightPluginApiService(
        catalog_loader=lambda: catalog,
        download_url_builder=lambda _row, _ttl: "https://download.example/file.zip",
        ticket_secret="submission-test-ticket-secret-1234567890",
        submission_controller=controller,
    )
    return service, controller, storage


def _draft(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("core.koi_loader.plugin_submission._scan_plugin_path", _fake_scan)
    source = tmp_path / "Sample.dll"
    source.write_bytes(b"managed plugin payload")
    return prepare_plugin_submission(source, "kk")


def _request_payload(draft) -> dict[str, object]:
    return {
        "schema": 1,
        "request_id": draft.request_id,
        "game": draft.game,
        "source_kind": draft.source_kind,
        "original_name": draft.original_name,
        "artifact": {
            "size": draft.size,
            "sha256": draft.sha256,
            "content_type": "application/zip",
        },
        "detected": draft.scan.summary_dict(),
        "client_version": APP_VERSION,
    }


def _body(payload: dict[str, object]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def test_client_to_anonymous_scf_to_isolated_storage(submission_api, tmp_path: Path, monkeypatch) -> None:
    service, _controller, storage = submission_api
    draft = _draft(tmp_path, monkeypatch)

    def urlopen(request, timeout=0):
        del timeout
        parsed = urllib.parse.urlsplit(request.full_url)
        if parsed.netloc == "upload.example":
            submission_id = parsed.path.rsplit("/", 1)[-1]
            row = storage.rows[submission_id]
            assert request.headers["Content-length"] == str(row.size)
            storage.objects[row.object_key] = request.data.read()
            return _Response()
        request_body = bytes(request.data or b"")
        status, response, _headers = service.dispatch(request.method, parsed.path, request.headers, request_body, "203.0.113.10")
        assert status == 200
        return _Response(json.dumps(response).encode("utf-8"))

    try:
        config = PluginCloudConfig(api_endpoint="https://api.example/v1", auth_mode="none")
        assert get_plugin_submission_capabilities(config, urlopen=urlopen)["submissions"] is True
        receipt = submit_plugin_submission(config, draft, urlopen=urlopen)
        assert receipt.submission_id.startswith("sub_")
        row = storage.rows[receipt.submission_id]
        assert row.object_key.startswith("isolated-submissions/pending/")
        assert row.status == "requested"
        persisted = _controller.repository.get_submission(receipt.submission_id)
        assert persisted is not None and persisted.status == "pending_review"
        assert storage.download_count == 1

        completed = _controller.complete(receipt.submission_id, _body({
            "request_id": draft.request_id,
            "size": draft.size,
            "sha256": draft.sha256,
        }))
        assert completed["accepted"] is True
        assert storage.download_count == 1
        duplicate = _controller.request_upload(_body(_request_payload(draft)))
        assert duplicate["duplicate"] is True
        assert duplicate["duplicate_reason"] == "reviewed"
        assert storage.issue_count == 1
    finally:
        discard_plugin_submission_draft(draft)


def test_submission_request_is_idempotent_and_conflicts_are_rejected(submission_api, tmp_path: Path, monkeypatch) -> None:
    _service, controller, storage = submission_api
    draft = _draft(tmp_path, monkeypatch)
    try:
        payload = _request_payload(draft)
        first = controller.request_upload(_body(payload))
        second = controller.request_upload(_body(payload))
        assert first["submission_id"] == second["submission_id"]
        assert storage.issue_count == 2

        payload["original_name"] = "Changed.dll"
        with pytest.raises(SubmissionProblem) as exc:
            controller.request_upload(_body(payload))
        assert exc.value.code == "submission_request_conflict"
    finally:
        discard_plugin_submission_draft(draft)


def test_submission_request_skips_version_already_in_catalog(submission_api, tmp_path: Path, monkeypatch) -> None:
    _service, controller, storage = submission_api
    draft = _draft(tmp_path, monkeypatch)
    release = CloudPluginRelease(
        package_id="sample",
        release_id="sample-1.0.0",
        version="1.0.0",
        channel="stable",
        status="active",
        games=("kk",),
        published_at="2026-08-28T00:00:00Z",
        changelog="",
        minimum_client_version="",
        guids=("com.example.submission0",),
        dependencies=(),
        conflicts=(),
        owned_paths=("BepInEx/plugins/Sample.dll",),
        artifact=CloudArtifact("sample.zip", 1, "a" * 64),
    )
    catalog = PluginCatalog("catalog", "", "b" * 64, [
        CloudPluginPackage("sample", "com.example.submission0", "Sample", releases=[release]),
    ])
    try:
        result = controller.request_upload(_body(_request_payload(draft)), catalog=catalog)
        assert result["duplicate"] is True
        assert result["duplicate_reason"] == "published"
        assert storage.issue_count == 0
    finally:
        discard_plugin_submission_draft(draft)


def test_server_rechecks_bundle_file_hashes(submission_api, tmp_path: Path, monkeypatch) -> None:
    _service, controller, storage = submission_api
    draft = _draft(tmp_path, monkeypatch)
    try:
        original = Path(draft.archive_path)
        tampered = tmp_path / "tampered.zip"
        with zipfile.ZipFile(original, "r") as source, zipfile.ZipFile(tampered, "w", zipfile.ZIP_DEFLATED) as output:
            for info in source.infolist():
                payload = source.read(info)
                if info.filename.startswith("payload/"):
                    payload += b"tampered"
                output.writestr(info.filename, payload)
        tampered_bytes = tampered.read_bytes()
        request = _request_payload(draft)
        request["artifact"] = {
            "size": len(tampered_bytes),
            "sha256": hashlib.sha256(tampered_bytes).hexdigest(),
            "content_type": "application/zip",
        }
        issued = controller.request_upload(_body(request))
        row = storage.rows[str(issued["submission_id"])]
        storage.objects[row.object_key] = tampered_bytes
        with pytest.raises(SubmissionProblem) as exc:
            controller.complete(row.submission_id, _body({
                "request_id": row.request_id,
                "size": row.size,
                "sha256": row.sha256,
            }))
        assert exc.value.code in {"submission_file_size_mismatch", "submission_file_hash_mismatch"}
        assert controller.repository.get_submission(row.submission_id).status == "requested"
    finally:
        discard_plugin_submission_draft(draft)


def test_server_accepts_legacy_auxiliary_detected_guid(submission_api, tmp_path: Path, monkeypatch) -> None:
    _service, controller, storage = submission_api
    draft = _draft(tmp_path, monkeypatch)
    try:
        original = Path(draft.archive_path)
        legacy = tmp_path / "legacy-extra-guid.zip"
        with zipfile.ZipFile(original, "r") as source, zipfile.ZipFile(legacy, "w", zipfile.ZIP_DEFLATED) as output:
            for info in source.infolist():
                payload = source.read(info)
                if info.filename == "submission-manifest.json":
                    manifest = json.loads(payload.decode("utf-8"))
                    manifest["detected"]["guids"].append("submission0")
                    payload = json.dumps(
                        manifest,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                output.writestr(info, payload)
        legacy_bytes = legacy.read_bytes()
        request = _request_payload(draft)
        request["request_id"] = str(uuid.uuid4())
        request["detected"]["guids"].append("submission0")
        request["artifact"] = {
            "size": len(legacy_bytes),
            "sha256": hashlib.sha256(legacy_bytes).hexdigest(),
            "content_type": "application/zip",
        }
        issued = controller.request_upload(_body(request))
        row = storage.rows[str(issued["submission_id"])]
        storage.objects[row.object_key] = legacy_bytes
        completed = controller.complete(row.submission_id, _body({
            "request_id": row.request_id,
            "size": row.size,
            "sha256": row.sha256,
        }))
        assert completed == {"submission_id": row.submission_id, "accepted": True}
    finally:
        discard_plugin_submission_draft(draft)


@pytest.mark.parametrize(
    ("unsafe_name", "expected"),
    [
        ("../evil.dll", "submission_unsafe_path"),
        ("payload/BepInEx/core/Evil.dll", "submission_forbidden_target"),
        ("payload/BepInEx/plugins/CON.dll", "submission_unsafe_path"),
    ],
)
def test_server_rejects_unsafe_bundle_paths(
    submission_api,
    tmp_path: Path,
    monkeypatch,
    unsafe_name: str,
    expected: str,
) -> None:
    _service, controller, storage = submission_api
    draft = _draft(tmp_path, monkeypatch)
    try:
        original = Path(draft.archive_path)
        unsafe = tmp_path / "unsafe.zip"
        with zipfile.ZipFile(original, "r") as source, zipfile.ZipFile(unsafe, "w", zipfile.ZIP_DEFLATED) as output:
            for info in source.infolist():
                name = unsafe_name if info.filename.startswith("payload/") else info.filename
                output.writestr(name, source.read(info))
        unsafe_bytes = unsafe.read_bytes()
        request = _request_payload(draft)
        request["request_id"] = str(uuid.uuid4())
        request["artifact"] = {
            "size": len(unsafe_bytes),
            "sha256": hashlib.sha256(unsafe_bytes).hexdigest(),
            "content_type": "application/zip",
        }
        issued = controller.request_upload(_body(request))
        row = storage.rows[str(issued["submission_id"])]
        storage.objects[row.object_key] = unsafe_bytes
        with pytest.raises(SubmissionProblem) as exc:
            controller.complete(row.submission_id, _body({
                "request_id": row.request_id,
                "size": row.size,
                "sha256": row.sha256,
            }))
        assert exc.value.code == expected
    finally:
        discard_plugin_submission_draft(draft)


def test_cos_submission_storage_signs_required_headers_and_stays_in_prefix(tmp_path: Path) -> None:
    class Client:
        def __init__(self):
            self.signed = None

        def get_presigned_url(self, **kwargs):
            self.signed = kwargs
            return "https://cos.example/signed"

        def get_object(self, **_kwargs):
            return {"Content-Length": "4", "Body": io.BytesIO(b"data")}

    client = Client()
    storage = CosSubmissionStorage(
        client,
        bucket="isolated-123",
        prefix="submissions",
        security_token="temporary-session-token",
    )
    row = SubmissionRow(
        "sub_1", str(uuid.uuid4()), "a" * 64, "kk", "dll", "Sample.dll",
        "submissions/pending/sub_1.zip", 4, "b" * 64, "{}", "2.3", "requested", 1, 2, 0,
    )
    url, headers = storage.issue_upload(row, 300)
    assert url.startswith("https://")
    assert client.signed["Method"] == "PUT"
    assert client.signed["Key"] == row.object_key
    assert client.signed["Params"] == {"x-cos-security-token": "temporary-session-token"}
    assert headers["Content-Length"] == "4"
    assert headers["x-cos-meta-sha256"] == row.sha256
    destination = tmp_path / "download.zip"
    storage.download_to(row.object_key, destination, 10)
    assert destination.read_bytes() == b"data"

    bad = SubmissionRow(**{**row.__dict__, "object_key": "packages/private.zip"})
    with pytest.raises(SubmissionProblem) as exc:
        storage.issue_upload(bad, 300)
    assert exc.value.code == "submission_object_key_invalid"


def test_cos_submission_repository_is_idempotent_without_database() -> None:
    client = _CosClient()
    repository = CosSubmissionRepository(
        client,
        bucket="isolated-123",
        prefix="submissions",
        signing_secret="cos-state-test-secret-that-is-long-enough",
    )
    request_id = str(uuid.uuid4())
    values = {
        "submission_id": "ignored-random-id",
        "request_id": request_id,
        "request_digest": "a" * 64,
        "game": "kk",
        "source_kind": "dll",
        "original_name": "Sample.dll",
        "object_key": "ignored/object.zip",
        "size": 100,
        "sha256": "b" * 64,
        "scan_json": "{}",
        "client_version": "2.3",
        "upload_expires_at": 123,
    }
    first = repository.create_or_get_submission(**values)
    second = repository.create_or_get_submission(**{**values, "submission_id": "another-id"})
    assert first == second
    assert first.submission_id.startswith("sub_")
    assert first.object_key == f"submissions/pending/{first.submission_id}.zip"
    assert f"submissions/state/{first.submission_id}.json" in client.objects

    with pytest.raises(RepositoryError) as exc:
        repository.create_or_get_submission(**{**values, "request_digest": "c" * 64})
    assert str(exc.value) == "submission_request_conflict"

    completed = repository.complete_submission(first.submission_id, request_id)
    assert completed.status == "pending_review"
    assert repository.get_submission(first.submission_id).status == "pending_review"
    assert repository.complete_submission(first.submission_id, request_id) == completed


def test_cos_state_controller_completes_valid_review_bundle(tmp_path: Path, monkeypatch) -> None:
    draft = _draft(tmp_path, monkeypatch)
    client = _CosClient()
    repository = CosSubmissionRepository(
        client,
        bucket="isolated-123",
        prefix="submissions",
        signing_secret="cos-controller-test-secret-long-enough",
    )
    controller = PluginSubmissionController(
        repository,
        CosSubmissionStorage(client, bucket="isolated-123", prefix="submissions"),
        enabled=True,
        object_prefix="submissions",
    )
    try:
        issued = controller.request_upload(_body(_request_payload(draft)))
        submission_id = str(issued["submission_id"])
        row = repository.get_submission(submission_id)
        assert row is not None
        client.objects[row.object_key] = Path(draft.archive_path).read_bytes()
        completed = controller.complete(submission_id, _body({
            "request_id": draft.request_id,
            "size": draft.size,
            "sha256": draft.sha256,
        }))
        assert completed == {"submission_id": submission_id, "accepted": True}
        assert repository.get_submission(submission_id).status == "pending_review"
    finally:
        discard_plugin_submission_draft(draft)


def test_cos_state_controller_factory_does_not_need_database(monkeypatch) -> None:
    monkeypatch.setenv("COS_REGION", "ap-guangzhou")
    monkeypatch.setenv("COS_SUBMISSION_BUCKET", "isolated-1301414656")
    monkeypatch.setenv("COS_SUBMISSION_PREFIX", "submissions")
    monkeypatch.setenv("PLUGIN_TICKET_SIGNING_SECRET", "factory-test-secret-that-is-long-enough")
    monkeypatch.setenv("TENCENTCLOUD_SECRET_ID", "test-secret-id")
    monkeypatch.setenv("TENCENTCLOUD_SECRET_KEY", "test-secret-key")
    controller = _submission_controller_from_environment(None, True, state_mode="cos")
    assert controller is not None
    assert isinstance(controller.repository, CosSubmissionRepository)


def test_submission_capability_defaults_closed_and_routes_require_switch(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PLUGIN_API_SQLITE_PATH", str(tmp_path / "closed.sqlite3"))
    repository = PluginApiRepository.from_environment()
    repository.initialize_sqlite()
    catalog = PluginCatalog("catalog", "", "a" * 64, [])
    service = PluginApiService(
        repository,
        catalog_loader=lambda: catalog,
        download_url_builder=lambda _row, _ttl: "https://download.example/file.zip",
        ip_hash_salt="submission-capability-test",
    )
    status, payload, _headers = service.dispatch("GET", "/v1/device/status", {}, b"", "203.0.113.10")
    assert status == 200
    assert payload["capabilities"] == {"downloads": True, "submissions": False}
    with pytest.raises(ApiProblem) as exc:
        service.dispatch("POST", "/v1/submissions/request", {}, b"{}", "203.0.113.10")
    assert exc.value.code == "submissions_disabled"
    assert exc.value.status == 503


def test_status_download_capability_follows_signed_catalog_switch(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PLUGIN_API_SQLITE_PATH", str(tmp_path / "status.sqlite3"))
    repository = PluginApiRepository.from_environment()
    repository.initialize_sqlite()
    catalog = PluginCatalog(
        "catalog", "", "a" * 64, [], service_enabled=False,
        announcement="下载服务维护中。",
    )
    database_service = PluginApiService(
        repository,
        catalog_loader=lambda: catalog,
        download_url_builder=lambda _row, _ttl: "https://download.example/file.zip",
        ip_hash_salt="status-capability-test",
    )
    lightweight_service = LightweightPluginApiService(
        catalog_loader=lambda: catalog,
        download_url_builder=lambda _row, _ttl: "https://download.example/file.zip",
        ticket_secret="status-capability-secret-that-is-long-enough",
    )
    for service in (database_service, lightweight_service):
        status, payload, _headers = service.dispatch("GET", "/v1/device/status", {}, b"", "203.0.113.10")
        assert status == 200
        assert payload["capabilities"]["downloads"] is False
        assert payload["announcement"] == "下载服务维护中。"


def test_submission_request_enforces_server_limits(submission_api) -> None:
    _service, controller, _storage = submission_api
    payload = {
        "schema": 1,
        "request_id": str(uuid.uuid4()),
        "game": "kk",
        "source_kind": "zip",
        "original_name": "Sample.zip",
        "artifact": {
            "size": 50 * 1024 * 1024 + 1,
            "sha256": "a" * 64,
            "content_type": "application/zip",
        },
        "detected": {
            "names": ["Sample"],
            "guids": ["com.example.sample"],
            "versions": ["1.0.0"],
            "dependencies": [],
            "processes": [],
            "file_count": 1,
        },
        "client_version": "2.3.0",
    }
    with pytest.raises(SubmissionProblem) as exc:
        controller.request_upload(_body(payload))
    assert exc.value.code == "submission_size_invalid"
    assert exc.value.status == 413
