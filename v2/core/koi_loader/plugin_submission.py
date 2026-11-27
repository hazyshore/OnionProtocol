"""Anonymous client-side submission bundles for the plugin cloud review queue."""

from __future__ import annotations

import hashlib
import json
import shutil
import stat
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Callable, Mapping

from app.version import APP_VERSION

from .plugin_cloud_auth import PluginCloudAuthError, plugin_cloud_api_request
from .plugin_cloud_catalog import PluginCloudConfig
from .plugin_manager import (
    PluginDeclaration,
    PluginFileRecord,
    PluginManagerError,
    PluginScanResult,
    _normalize_archive_payload,
    _reject_unsafe_tree,
    _scan_plugin_path,
    _validate_archive_name,
    discover_plugin_files,
)
from .plugin_package import PluginPackageError, validate_plugin_target_path


PLUGIN_SUBMISSION_SCHEMA = 1
PLUGIN_SUBMISSION_KIND = "onionprotocol_plugin_submission"
PLUGIN_SUBMISSION_MANIFEST = "submission-manifest.json"
PLUGIN_SUBMISSION_PAYLOAD_PREFIX = "payload/"
PLUGIN_SUBMISSION_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
PLUGIN_SUBMISSION_MAX_UNCOMPRESSED_BYTES = 256 * 1024 * 1024
PLUGIN_SUBMISSION_MAX_FILES = 2048


class PluginSubmissionError(RuntimeError):
    def __init__(self, code: str, detail: str = "", *, status: int | None = None) -> None:
        super().__init__(detail or code)
        self.code = str(code)
        self.detail = str(detail)
        self.status = status


@dataclass(frozen=True)
class PluginSubmissionFile:
    path: str
    size: int
    sha256: str
    role: str = "resource"
    entrypoint: bool = False


@dataclass(frozen=True)
class PluginSubmissionScan:
    names: tuple[str, ...] = ()
    guids: tuple[str, ...] = ()
    versions: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    processes: tuple[str, ...] = ()
    files: tuple[PluginSubmissionFile, ...] = ()
    warnings: tuple[str, ...] = ()

    def summary_dict(self) -> dict[str, object]:
        return {
            "names": list(self.names),
            "guids": list(self.guids),
            "versions": list(self.versions),
            "dependencies": list(self.dependencies),
            "processes": list(self.processes),
            "file_count": len(self.files),
        }


@dataclass
class PluginSubmissionDraft:
    game: str
    source_kind: str
    original_name: str
    staging_path: str
    archive_path: str
    size: int
    sha256: str
    request_id: str
    scan: PluginSubmissionScan


@dataclass(frozen=True)
class PluginSubmissionReceipt:
    submission_id: str
    duplicate: bool = False
    duplicate_reason: str = ""


@dataclass
class PluginUploadBatch:
    game: str
    source_directory: str
    drafts: tuple[PluginSubmissionDraft, ...]
    ignored_files: tuple[str, ...] = ()
    local_duplicates: tuple[str, ...] = ()

    @property
    def size(self) -> int:
        return sum(draft.size for draft in self.drafts)


@dataclass(frozen=True)
class PluginUploadBatchReceipt:
    receipts: tuple[PluginSubmissionReceipt, ...]

    @property
    def uploaded(self) -> tuple[PluginSubmissionReceipt, ...]:
        return tuple(receipt for receipt in self.receipts if not receipt.duplicate)

    @property
    def skipped(self) -> tuple[PluginSubmissionReceipt, ...]:
        return tuple(receipt for receipt in self.receipts if receipt.duplicate)


class _ProgressBody:
    def __init__(
        self,
        source,
        total: int,
        callback: Callable[[int, int, str], None] | None,
        cancel_check: Callable[[], bool],
    ) -> None:
        self.source = source
        self.total = total
        self.callback = callback
        self.cancel_check = cancel_check
        self.current = 0

    def read(self, size: int = -1) -> bytes:
        _require_not_cancelled(self.cancel_check)
        amount = 1024 * 1024 if size is None or size < 0 else min(int(size), 1024 * 1024)
        block = self.source.read(amount)
        self.current += len(block)
        if self.callback:
            self.callback(self.current, self.total, "upload")
        return block


def prepare_plugin_submission(
    source_path: str | Path,
    game: str,
    *,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_archive_bytes: int = PLUGIN_SUBMISSION_MAX_ARCHIVE_BYTES,
    max_uncompressed_bytes: int = PLUGIN_SUBMISSION_MAX_UNCOMPRESSED_BYTES,
    max_files: int = PLUGIN_SUBMISSION_MAX_FILES,
    target_section: str = "plugins",
    _precomputed_record: PluginFileRecord | None = None,
) -> PluginSubmissionDraft:
    selected_source = Path(source_path).expanduser()
    if selected_source.exists() and _is_source_link(selected_source):
        raise PluginSubmissionError("submission_source_link", selected_source.name)
    source = selected_source.resolve(strict=False)
    game_key = str(game or "").strip().casefold()
    cancel = cancel_check or (lambda: False)
    if game_key not in {"kk", "kks"}:
        raise PluginSubmissionError("submission_game_invalid")
    section = str(target_section or "").strip().casefold()
    if section not in {"plugins", "patchers"}:
        raise PluginSubmissionError("submission_forbidden_target", section)
    if not source.exists():
        raise PluginSubmissionError("submission_source_missing", str(source))
    source_name_lower = source.name.casefold()
    source_kind = "directory" if source.is_dir() else "zip" if source.suffix.casefold() == ".zip" else "dll" if source_name_lower.endswith((".dll", ".dl_", ".dll.disabled")) else ""
    if not source_kind:
        raise PluginSubmissionError("submission_source_unsupported", source.name)
    staging = Path(tempfile.mkdtemp(prefix="OnionPluginSubmission_"))
    try:
        payload = staging / "payload"
        raw = staging / "raw"
        payload.mkdir(parents=True, exist_ok=True)
        _emit(progress_callback, 0, 100, "prepare")
        _require_not_cancelled(cancel)
        if source_kind == "dll":
            target = payload / "BepInEx" / section / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            _copy_file(source, target, cancel)
        elif source_kind == "zip":
            _extract_submission_zip(source, raw, cancel, max_uncompressed_bytes, max_files, progress_callback)
            _normalize_archive_payload(raw, payload)
        else:
            _copy_submission_tree(source, raw, cancel, max_uncompressed_bytes, max_files, progress_callback)
            _normalize_archive_payload(raw, payload)
        _require_not_cancelled(cancel)
        _reject_unsafe_tree(payload)
        files = [path for path in payload.rglob("*") if path.is_file()]
        if not files:
            raise PluginSubmissionError("submission_empty")
        if len(files) > max_files:
            raise PluginSubmissionError("submission_too_many_files")
        relative_keys: set[str] = set()
        for path in files:
            relative_key = path.relative_to(payload).as_posix().casefold()
            if relative_key in relative_keys:
                raise PluginSubmissionError("submission_duplicate_path", relative_key)
            relative_keys.add(relative_key)
        total_size = sum(path.stat().st_size for path in files)
        if total_size > max_uncompressed_bytes:
            raise PluginSubmissionError("submission_uncompressed_too_large")
        for path in files:
            if path.suffix.casefold() == ".cfg":
                raise PluginSubmissionError("config_forbidden", path.name)
            validate_plugin_target_path(path.relative_to(payload).as_posix())
        bepinex = payload / "BepInEx"
        candidates = discover_plugin_files(bepinex)
        if not candidates:
            raise PluginSubmissionError("submission_plugin_missing")

        def scan_progress(current: int, total: int, label: str) -> None:
            fraction = current / max(1, total)
            _emit(progress_callback, 40 + int(fraction * 30), 100, label or "scan")

        if _precomputed_record is not None:
            if source_kind != "dll" or Path(_precomputed_record.path).resolve(strict=False) != source:
                raise PluginSubmissionError("submission_scan_failed", source.name)
            staged_record = replace(
                _precomputed_record,
                path=str(bepinex / section / source.name),
                relative_path=f"{section}/{source.name}",
                file_name=source.name,
                declarations=_merge_plugin_declarations(_precomputed_record.declarations),
                # These values describe collisions across the source directory.
                # A single review bundle contains only this entry DLL, while
                # same-version directory collisions are handled by the batch.
                duplicate_guids=[],
            )
            scan_result = PluginScanResult(game_key, str(bepinex), records=[staged_record])
            _emit(progress_callback, 70, 100, "scan")
        else:
            scan_result = _scan_plugin_path(
                game_key,
                bepinex,
                candidates,
                progress_callback=scan_progress,
                cancel_check=cancel,
            )
        declarations = [declaration for record in scan_result.records for declaration in record.declarations]
        if not declarations:
            raise PluginSubmissionError("submission_declaration_missing")
        duplicate_guids = sorted({guid for record in scan_result.records for guid in record.duplicate_guids}, key=str.casefold)
        if duplicate_guids:
            raise PluginSubmissionError("submission_duplicate_guid", ", ".join(duplicate_guids))
        entrypoints = {
            ("BepInEx/" + record.relative_path.lstrip("/")).casefold()
            for record in scan_result.records
            if record.declarations
        }
        manifest_files = tuple(_submission_file(path, payload, entrypoints) for path in sorted(files, key=lambda item: str(item).casefold()))
        names = tuple(sorted({value for declaration in declarations if (value := declaration.name.strip())}, key=str.casefold))
        # Extended-data GUIDs describe save-data namespaces, not BepInEx plugin
        # declarations.  Including them here made valid plugins such as Timeline
        # advertise an extra ``timeline`` GUID that could never appear in the
        # declaration list verified by the submission service.
        guids = tuple(sorted({value for declaration in declarations if (value := declaration.guid.strip())}, key=str.casefold))
        versions = tuple(sorted({value for declaration in declarations if (value := declaration.version.strip())}, key=str.casefold))
        dependencies = tuple(sorted({
            f"{dependency.kind.strip().casefold()}:{dependency.guid.strip()}:{dependency.minimum_version.strip()}"
            for declaration in declarations
            for dependency in declaration.dependencies
            if dependency.guid.strip()
        }, key=str.casefold))
        processes = tuple(sorted({
            value.casefold()
            for declaration in declarations
            for process in declaration.processes
            if (value := process.strip())
        }, key=str.casefold))
        warnings = tuple(str(value) for value in [*scan_result.warnings, *scan_result.errors] if str(value).strip())
        scan = PluginSubmissionScan(names, guids, versions, dependencies, processes, manifest_files, warnings)
        manifest = {
            "schema": PLUGIN_SUBMISSION_SCHEMA,
            "kind": PLUGIN_SUBMISSION_KIND,
            "game": game_key,
            "source_kind": source_kind,
            "original_name": source.name,
            "detected": scan.summary_dict(),
            "declarations": [
                {
                    "file": ("BepInEx/" + record.relative_path.lstrip("/")),
                    "guid": declaration.guid,
                    "name": declaration.name,
                    "version": declaration.version,
                    "author": record.author,
                    "description": record.description,
                    "assembly_name": record.assembly_name,
                    "dependencies": [
                        {
                            "guid": dependency.guid,
                            "kind": dependency.kind,
                            "minimum_version": dependency.minimum_version,
                        }
                        for dependency in declaration.dependencies
                    ],
                    "processes": list(declaration.processes),
                    "website": declaration.website,
                }
                for record in scan_result.records
                for declaration in record.declarations
            ],
            "files": [asdict(item) for item in manifest_files],
        }
        archive = staging / "submission.zip"
        _write_submission_archive(archive, payload, manifest, cancel, progress_callback)
        size = archive.stat().st_size
        if size > max_archive_bytes:
            raise PluginSubmissionError("submission_archive_too_large")
        digest = _sha256_file(archive, cancel)
        _emit(progress_callback, 100, 100, "ready")
        return PluginSubmissionDraft(
            game=game_key,
            source_kind=source_kind,
            original_name=source.name,
            staging_path=str(staging),
            archive_path=str(archive),
            size=size,
            sha256=digest,
            request_id=str(uuid.uuid4()),
            scan=scan,
        )
    except PluginSubmissionError:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except PluginManagerError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        code = {
            "cancelled": "cancelled",
            "metadata_host_missing": "submission_metadata_host_missing",
            "unsafe_archive_path": "submission_unsafe_path",
            "unsafe_extracted_link": "submission_source_link",
        }.get(exc.code, "submission_scan_failed")
        raise PluginSubmissionError(code, exc.detail or str(exc)) from exc
    except PluginPackageError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        code = {
            "config_forbidden": "config_forbidden",
            "forbidden_target": "submission_forbidden_target",
            "unsafe_path": "submission_unsafe_path",
        }.get(exc.code, "submission_prepare_failed")
        raise PluginSubmissionError(code, exc.detail or str(exc)) from exc
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise PluginSubmissionError("submission_prepare_failed", str(exc)) from exc


def discard_plugin_submission_draft(draft: PluginSubmissionDraft | None) -> None:
    if draft is not None and draft.staging_path:
        shutil.rmtree(draft.staging_path, ignore_errors=True)


def discard_plugin_upload_batch(batch: PluginUploadBatch | None) -> None:
    if batch is None:
        return
    for draft in batch.drafts:
        discard_plugin_submission_draft(draft)


def infer_plugin_submission_source_game(
    source_path: str | Path,
    config: Mapping[str, object] | None,
    fallback_game: str,
) -> str:
    """Resolve a selected directory to its configured KK/KKS installation."""
    fallback = str(fallback_game or "").strip().casefold()
    if fallback not in {"kk", "kks"}:
        fallback = "kk"
    source = Path(source_path).expanduser().resolve(strict=False)
    matches: set[str] = set()
    cfg = config or {}
    for game in ("kk", "kks"):
        root_text = str(cfg.get(f"{game}_root") or "").strip()
        bepinex_text = str(cfg.get(f"{game}_bepinex") or "").strip()
        candidates = [Path(root_text).expanduser()] if root_text else []
        if bepinex_text:
            candidates.append(Path(bepinex_text).expanduser())
        elif root_text:
            candidates.append(Path(root_text).expanduser() / "BepInEx")
        for candidate in candidates:
            try:
                source.relative_to(candidate.resolve(strict=False))
            except ValueError:
                continue
            matches.add(game)
            break
    return next(iter(matches)) if len(matches) == 1 else fallback


def infer_plugin_submission_record_game(record: PluginFileRecord, fallback_game: str) -> str:
    """Use unambiguous BepInProcess declarations before falling back to the selected game."""
    fallback = str(fallback_game or "").strip().casefold()
    if fallback not in {"kk", "kks"}:
        fallback = "kk"
    signals: set[str] = set()
    for declaration in record.declarations:
        for process in declaration.processes:
            compact = "".join(char for char in process.casefold() if char.isalnum())
            if compact.endswith("exe"):
                compact = compact[:-3]
            if compact.startswith("koikatsusunshine") or compact.startswith("studioneov2"):
                signals.add("kks")
            elif compact in {"koikatu", "koikatuvr", "koikatsuparty", "koikatsupartyvr"}:
                signals.add("kk")
    if len(signals) == 1:
        return next(iter(signals))
    return fallback


def prepare_plugin_upload_directory(
    source_path: str | Path,
    game: str,
    *,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_files: int = PLUGIN_SUBMISSION_MAX_FILES,
) -> PluginUploadBatch:
    """Scan a directory once and build one isolated review bundle per entry DLL."""
    source = Path(source_path).expanduser().resolve(strict=False)
    game_key = str(game or "").strip().casefold()
    cancel = cancel_check or (lambda: False)
    if game_key not in {"kk", "kks"}:
        raise PluginSubmissionError("submission_game_invalid")
    if not source.is_dir():
        raise PluginSubmissionError("submission_directory_required", str(source))
    _reject_source_links(source)
    candidates = sorted(
        (
            path for path in source.rglob("*")
            if path.is_file() and path.name.casefold().endswith((".dll", ".dl_", ".dll.disabled"))
        ),
        key=lambda path: str(path).casefold(),
    )
    if not candidates:
        raise PluginSubmissionError("submission_plugin_missing")
    if len(candidates) > max_files:
        raise PluginSubmissionError("submission_too_many_files")
    if source.name.casefold() == "bepinex":
        bepinex = source
    elif source.name.casefold() in {"plugins", "patchers"} and source.parent.name.casefold() == "bepinex":
        bepinex = source.parent
    else:
        bepinex = source

    scan_result = _scan_plugin_path(
        game_key,
        bepinex,
        candidates,
        progress_callback=lambda current, total, label: _emit(
            progress_callback,
            int(current / max(1, total) * 35),
            100,
            label or "scan",
        ),
        cancel_check=cancel,
    )
    drafts: list[PluginSubmissionDraft] = []
    ignored: list[str] = []
    duplicates: list[str] = []
    seen_versions: set[tuple[str, tuple[str, ...], tuple[str, ...]]] = set()
    records = [record for record in scan_result.records if record.declarations]
    for record in scan_result.records:
        if not record.declarations:
            ignored.append(record.file_name or Path(record.path).name)
    try:
        for index, record in enumerate(records, 1):
            _require_not_cancelled(cancel)
            record_game = infer_plugin_submission_record_game(record, game_key)
            identity = _record_version_identity(record_game, record)
            if identity in seen_versions:
                duplicates.append(_record_label(record))
                continue
            relative = str(record.relative_path or "").replace("\\", "/").casefold()
            section = "patchers" if relative.startswith("patchers/") else "plugins"

            def item_progress(current: int, total: int, label: str) -> None:
                fraction = (index - 1 + current / max(1, total)) / max(1, len(records))
                _emit(progress_callback, 35 + int(fraction * 65), 100, label)

            try:
                draft = prepare_plugin_submission(
                    record.path,
                    record_game,
                    progress_callback=item_progress,
                    cancel_check=cancel,
                    target_section=section,
                    _precomputed_record=record,
                )
            except PluginSubmissionError as exc:
                if exc.code == "cancelled":
                    raise
                ignored.append(record.file_name or Path(record.path).name)
                continue
            seen_versions.add(identity)
            drafts.append(draft)
    except Exception:
        for draft in drafts:
            discard_plugin_submission_draft(draft)
        raise
    if not drafts:
        raise PluginSubmissionError("submission_declaration_missing")
    _emit(progress_callback, 100, 100, "ready")
    return PluginUploadBatch(
        game=game_key,
        source_directory=str(source),
        drafts=tuple(drafts),
        ignored_files=tuple(ignored),
        local_duplicates=tuple(duplicates),
    )


def get_plugin_submission_capabilities(
    config: PluginCloudConfig,
    *,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> dict[str, bool]:
    anonymous = replace(config, auth_mode="none", device_id="")
    data = plugin_cloud_api_request(anonymous, None, "GET", "/v1/device/status", urlopen=urlopen)
    raw = data.get("capabilities")
    values = raw if isinstance(raw, Mapping) else {}
    return {
        "downloads": bool(values.get("downloads", True)),
        "submissions": bool(values.get("submissions", False)),
    }


def submit_plugin_submission(
    config: PluginCloudConfig,
    draft: PluginSubmissionDraft,
    *,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> PluginSubmissionReceipt:
    cancel = cancel_check or (lambda: False)
    config = replace(config, auth_mode="none", device_id="")
    archive = Path(draft.archive_path)
    if not archive.is_file() or archive.stat().st_size != draft.size or _sha256_file(archive, cancel) != draft.sha256:
        raise PluginSubmissionError("submission_draft_changed")
    payload = {
        "schema": PLUGIN_SUBMISSION_SCHEMA,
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
    _emit(progress_callback, 0, max(1, draft.size), "request")
    issued = _api_request_with_network_retry(
        config,
        "POST",
        "/v1/submissions/request",
        payload,
        cancel,
        urlopen,
    )
    submission_id = _submission_id(issued.get("submission_id"))
    if issued.get("duplicate") is True:
        reason = str(issued.get("duplicate_reason") or "existing").strip()[:64]
        _emit(progress_callback, draft.size, max(1, draft.size), "skipped")
        return PluginSubmissionReceipt(submission_id, True, reason)
    upload = issued.get("upload")
    if not isinstance(upload, Mapping):
        raise PluginSubmissionError("submission_upload_invalid")
    upload_url = str(upload.get("url") or "").strip()
    parsed_url = urllib.parse.urlsplit(upload_url)
    if parsed_url.scheme.casefold() != "https" or not parsed_url.netloc:
        raise PluginSubmissionError("submission_upload_url_invalid")
    try:
        expires_at = int(upload.get("expires_at") or 0)
    except (TypeError, ValueError) as exc:
        raise PluginSubmissionError("submission_upload_invalid") from exc
    if expires_at <= int(time.time()):
        raise PluginSubmissionError("submission_upload_expired")
    raw_headers = upload.get("headers")
    upload_headers = _upload_headers(raw_headers if isinstance(raw_headers, Mapping) else {})
    upload_headers.setdefault("Content-Type", "application/zip")
    upload_headers["Content-Length"] = str(draft.size)
    for upload_attempt in range(2):
        _require_not_cancelled(cancel)
        if expires_at <= int(time.time()):
            raise PluginSubmissionError("submission_upload_expired")
        try:
            with archive.open("rb") as source:
                body = _ProgressBody(source, draft.size, progress_callback, cancel)
                request = urllib.request.Request(upload_url, data=body, headers=upload_headers, method="PUT")
                response = urlopen(request, timeout=max(config.timeout, 120.0))
                with response:
                    response.read(4097)
            break
        except PluginSubmissionError:
            raise
        except urllib.error.HTTPError as exc:
            raise PluginSubmissionError("submission_upload_http", status=int(exc.code)) from exc
        except (OSError, urllib.error.URLError) as exc:
            if upload_attempt:
                raise PluginSubmissionError("submission_upload_network", type(exc).__name__) from exc
    _require_not_cancelled(cancel)
    completed = _api_request_with_network_retry(
        config,
        "POST",
        f"/v1/submissions/{urllib.parse.quote(submission_id, safe='')}/complete",
        {"request_id": draft.request_id, "size": draft.size, "sha256": draft.sha256},
        cancel,
        urlopen,
    )
    confirmed_id = _submission_id(completed.get("submission_id") or submission_id)
    if completed.get("accepted") is False:
        raise PluginSubmissionError("submission_not_accepted")
    _emit(progress_callback, draft.size, max(1, draft.size), "complete")
    return PluginSubmissionReceipt(confirmed_id)


def submit_plugin_upload_batch(
    config: PluginCloudConfig,
    batch: PluginUploadBatch,
    *,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    urlopen: Callable[..., object] = urllib.request.urlopen,
) -> PluginUploadBatchReceipt:
    cancel = cancel_check or (lambda: False)
    receipts: list[PluginSubmissionReceipt] = []
    total = max(1, batch.size)
    completed_bytes = 0
    for draft in batch.drafts:
        _require_not_cancelled(cancel)

        def item_progress(current: int, item_total: int, label: str) -> None:
            scaled = int(current / max(1, item_total) * draft.size)
            _emit(progress_callback, completed_bytes + scaled, total, label)

        receipt = submit_plugin_submission(
            config,
            draft,
            progress_callback=item_progress,
            cancel_check=cancel,
            urlopen=urlopen,
        )
        receipts.append(receipt)
        completed_bytes += draft.size
        _emit(progress_callback, completed_bytes, total, "skipped" if receipt.duplicate else "complete")
    return PluginUploadBatchReceipt(tuple(receipts))


def _record_version_identity(
    game: str,
    record: PluginFileRecord,
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    return (
        str(game).casefold(),
        tuple(sorted({item.guid.strip().casefold() for item in record.declarations if item.guid.strip()})),
        tuple(sorted({item.version.strip().casefold() for item in record.declarations if item.version.strip()})),
    )


def _record_label(record: PluginFileRecord) -> str:
    name = record.primary_name or record.file_name
    version = record.primary_version or "-"
    return f"{name} {version}"


def _merge_plugin_declarations(declarations: list[PluginDeclaration]) -> list[PluginDeclaration]:
    """Merge process-specific BepInEx entry classes sharing one package GUID."""
    merged: dict[str, PluginDeclaration] = {}
    for declaration in declarations:
        key = declaration.guid.strip().casefold()
        if not key or key not in merged:
            merged[key] = replace(
                declaration,
                dependencies=list(declaration.dependencies),
                processes=list(declaration.processes),
            )
            continue
        current = merged[key]
        if (
            current.name.strip().casefold() != declaration.name.strip().casefold()
            or current.version.strip().casefold() != declaration.version.strip().casefold()
        ):
            raise PluginSubmissionError("submission_duplicate_guid", declaration.guid)
        dependency_keys = {
            (item.guid.strip().casefold(), item.kind.strip().casefold(), item.minimum_version.strip().casefold())
            for item in current.dependencies
        }
        for dependency in declaration.dependencies:
            dependency_key = (
                dependency.guid.strip().casefold(),
                dependency.kind.strip().casefold(),
                dependency.minimum_version.strip().casefold(),
            )
            if dependency_key not in dependency_keys:
                current.dependencies.append(dependency)
                dependency_keys.add(dependency_key)
        process_keys = {item.strip().casefold() for item in current.processes}
        for process in declaration.processes:
            if process.strip().casefold() not in process_keys:
                current.processes.append(process)
                process_keys.add(process.strip().casefold())
        if not current.website.strip() and declaration.website.strip():
            current.website = declaration.website
    return list(merged.values())


def _api_request_with_network_retry(
    config: PluginCloudConfig,
    method: str,
    path: str,
    payload: Mapping[str, object],
    cancel: Callable[[], bool],
    urlopen,
) -> dict[str, object]:
    last_error: PluginCloudAuthError | None = None
    for attempt in range(2):
        _require_not_cancelled(cancel)
        try:
            return plugin_cloud_api_request(config, None, method, path, payload, urlopen=urlopen)
        except PluginCloudAuthError as exc:
            last_error = exc
            if exc.code != "network" or attempt:
                raise PluginSubmissionError(exc.code, exc.detail, status=exc.status) from exc
    assert last_error is not None
    raise PluginSubmissionError(last_error.code, last_error.detail, status=last_error.status)


def _copy_submission_tree(
    source: Path,
    target: Path,
    cancel: Callable[[], bool],
    max_bytes: int,
    max_files: int,
    progress_callback,
) -> None:
    _reject_source_links(source)
    files = [path for path in source.rglob("*") if path.is_file()]
    if len(files) > max_files:
        raise PluginSubmissionError("submission_too_many_files")
    total = sum(path.stat().st_size for path in files)
    if total > max_bytes:
        raise PluginSubmissionError("submission_uncompressed_too_large")
    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for path in files:
        _require_not_cancelled(cancel)
        relative = path.relative_to(source)
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        _copy_file(path, destination, cancel)
        copied += path.stat().st_size
        _emit(progress_callback, min(35, int(copied / max(1, total) * 35)), 100, "copy")


def _extract_submission_zip(
    source: Path,
    target: Path,
    cancel: Callable[[], bool],
    max_bytes: int,
    max_files: int,
    progress_callback,
) -> None:
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(source, "r") as archive:
            infos = archive.infolist()
            file_infos = [info for info in infos if not info.is_dir()]
            if len(file_infos) > max_files:
                raise PluginSubmissionError("submission_too_many_files")
            total = 0
            member_keys: set[str] = set()
            for info in infos:
                _validate_archive_name(info.filename)
                member_key = PurePosixPath(info.filename.replace("\\", "/")).as_posix().rstrip("/").casefold()
                if member_key in member_keys:
                    raise PluginSubmissionError("submission_duplicate_path", info.filename)
                member_keys.add(member_key)
                if info.flag_bits & 0x1:
                    raise PluginSubmissionError("submission_archive_encrypted", info.filename)
                mode = info.external_attr >> 16
                if mode & 0o170000 == 0o120000:
                    raise PluginSubmissionError("submission_archive_link", info.filename)
                if not info.is_dir():
                    total += max(0, int(info.file_size))
                    if total > max_bytes:
                        raise PluginSubmissionError("submission_uncompressed_too_large")
            extracted = 0
            for info in file_infos:
                _require_not_cancelled(cancel)
                relative = Path(*PurePosixPath(info.filename.replace("\\", "/")).parts)
                destination = (target / relative).resolve(strict=False)
                _require_inside(destination, target)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, "r") as input_stream, destination.open("wb") as output:
                    for block in iter(lambda: input_stream.read(1024 * 1024), b""):
                        _require_not_cancelled(cancel)
                        extracted += len(block)
                        if extracted > max_bytes:
                            raise PluginSubmissionError("submission_uncompressed_too_large")
                        output.write(block)
                        _emit(progress_callback, min(35, int(extracted / max(1, total) * 35)), 100, "extract")
    except PluginSubmissionError:
        raise
    except PluginManagerError as exc:
        raise PluginSubmissionError("submission_unsafe_path", exc.detail or str(exc)) from exc
    except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
        raise PluginSubmissionError("submission_archive_invalid", str(exc)) from exc


def _write_submission_archive(archive: Path, payload: Path, manifest: Mapping[str, object], cancel, progress_callback) -> None:
    files = [path for path in payload.rglob("*") if path.is_file()]
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as output:
        _write_member(output, PLUGIN_SUBMISSION_MANIFEST, (json.dumps(dict(manifest), ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8"))
        for index, path in enumerate(sorted(files, key=lambda item: str(item).casefold()), 1):
            _require_not_cancelled(cancel)
            relative = validate_plugin_target_path(path.relative_to(payload).as_posix())
            info = _member_info(PLUGIN_SUBMISSION_PAYLOAD_PREFIX + relative)
            with path.open("rb") as source, output.open(info, "w", force_zip64=True) as destination:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    _require_not_cancelled(cancel)
                    destination.write(block)
            _emit(progress_callback, 70 + int(index / max(1, len(files)) * 25), 100, "package")


def _write_member(archive: zipfile.ZipFile, name: str, payload: bytes) -> None:
    info = _member_info(name)
    archive.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def _member_info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    return info


def _submission_file(path: Path, root: Path, entrypoints: set[str]) -> PluginSubmissionFile:
    relative = validate_plugin_target_path(path.relative_to(root).as_posix())
    lowered = relative.casefold()
    entrypoint = lowered in entrypoints
    role = "resource"
    if lowered.endswith((".dll", ".dl_", ".dll.disabled")):
        role = "patcher" if lowered.startswith("bepinex/patchers/") else "plugin" if entrypoint else "library"
    return PluginSubmissionFile(relative, path.stat().st_size, _sha256_file(path, lambda: False), role, entrypoint)


def _upload_headers(raw: Mapping[object, object]) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in raw.items():
        name = str(key or "").strip()
        text = str(value or "").strip()
        if not name or any(char in name + text for char in "\r\n\0"):
            raise PluginSubmissionError("submission_upload_header_invalid")
        result[name] = text
    return result


def _submission_id(value: object) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 200 or any(char in text for char in "\\/\0\r\n"):
        raise PluginSubmissionError("submission_id_invalid")
    return text


def _copy_file(source: Path, target: Path, cancel: Callable[[], bool]) -> None:
    _require_not_cancelled(cancel)
    with source.open("rb") as input_stream, target.open("wb") as output:
        for block in iter(lambda: input_stream.read(1024 * 1024), b""):
            _require_not_cancelled(cancel)
            output.write(block)


def _reject_source_links(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        if _is_source_link(path):
            raise PluginSubmissionError("submission_source_link", path.name)


def _is_source_link(path: Path) -> bool:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    info = path.lstat()
    return path.is_symlink() or bool(int(getattr(info, "st_file_attributes", 0)) & reparse)


def _sha256_file(path: Path, cancel: Callable[[], bool]) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            _require_not_cancelled(cancel)
            digest.update(block)
    return digest.hexdigest()


def _require_inside(path: Path, root: Path) -> None:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
    except ValueError as exc:
        raise PluginSubmissionError("submission_unsafe_path") from exc


def _require_not_cancelled(cancel: Callable[[], bool]) -> None:
    if cancel():
        raise PluginSubmissionError("cancelled")


def _emit(callback, current: int, total: int, label: str) -> None:
    if callback:
        callback(int(current), int(total), str(label))


__all__ = [
    "PLUGIN_SUBMISSION_KIND",
    "PLUGIN_SUBMISSION_MANIFEST",
    "PLUGIN_SUBMISSION_MAX_ARCHIVE_BYTES",
    "PLUGIN_SUBMISSION_MAX_FILES",
    "PLUGIN_SUBMISSION_MAX_UNCOMPRESSED_BYTES",
    "PLUGIN_SUBMISSION_SCHEMA",
    "PluginSubmissionDraft",
    "PluginSubmissionError",
    "PluginSubmissionFile",
    "PluginSubmissionReceipt",
    "PluginSubmissionScan",
    "PluginUploadBatch",
    "PluginUploadBatchReceipt",
    "discard_plugin_upload_batch",
    "discard_plugin_submission_draft",
    "get_plugin_submission_capabilities",
    "prepare_plugin_upload_directory",
    "prepare_plugin_submission",
    "submit_plugin_upload_batch",
    "submit_plugin_submission",
]
