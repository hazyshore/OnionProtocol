"""Static BepInEx plugin discovery and guarded file operations for KK/KKS."""

from __future__ import annotations

from app.paths import resource_root

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from queue import Empty, Queue
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Mapping

from core.update_checker import compare_versions
from core.utils import get_app_dir

from .sideloader_cache import GameProcessCheck, check_running_game_processes, clear_sideloader_zipmod_cache


PLUGIN_SCAN_PROTOCOL_VERSION = 1
PLUGIN_EXTENSIONS = (".dll", ".dl_", ".dll.disabled")
PLUGIN_BACKUP_SCHEMA = 2
ALLOWED_INSTALL_PREFIXES = (
    "bepinex/plugins/",
    "bepinex/patchers/",
    "bepinex/config/",
)


class PluginManagerError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = str(code)
        self.detail = str(detail)


@dataclass(frozen=True)
class PluginDependency:
    guid: str
    kind: str = "hard"
    minimum_version: str = ""


@dataclass
class PluginDeclaration:
    type_name: str = ""
    guid: str = ""
    name: str = ""
    version: str = ""
    dependencies: list[PluginDependency] = field(default_factory=list)
    processes: list[str] = field(default_factory=list)
    website: str = ""


@dataclass
class PluginFileRecord:
    path: str
    relative_path: str = ""
    file_name: str = ""
    enabled: bool = True
    kind: str = "error"
    managed: bool = False
    assembly_name: str = ""
    file_version: str = ""
    author: str = ""
    description: str = ""
    declarations: list[PluginDeclaration] = field(default_factory=list)
    assembly_references: list[str] = field(default_factory=list)
    ext_data_guids: list[str] = field(default_factory=list)
    config_files: list[str] = field(default_factory=list)
    reverse_dependencies: list[str] = field(default_factory=list)
    reverse_hard_dependencies: list[str] = field(default_factory=list)
    reverse_soft_dependencies: list[str] = field(default_factory=list)
    missing_hard_dependencies: list[str] = field(default_factory=list)
    duplicate_guids: list[str] = field(default_factory=list)
    process_mismatch: bool = False
    compatibility_status: str = "unknown"
    compatibility_issues: list[str] = field(default_factory=list)
    load_status: str = "unavailable"
    load_messages: list[str] = field(default_factory=list)
    load_log_path: str = ""
    load_log_modified: float = 0.0
    error: str = ""
    file_size: int = 0
    modified_ns: int = 0
    sha256: str = ""

    @property
    def primary_guid(self) -> str:
        return next((item.guid for item in self.declarations if item.guid), "")

    @property
    def primary_name(self) -> str:
        return next((item.name for item in self.declarations if item.name), self.assembly_name or self.file_name)

    @property
    def primary_version(self) -> str:
        return next((item.version for item in self.declarations if item.version), self.file_version)


@dataclass
class PluginScanResult:
    game: str
    bepinex_path: str
    records: list[PluginFileRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    scanned_at: float = field(default_factory=time.time)

    def guid_index(self) -> dict[str, PluginFileRecord]:
        result: dict[str, PluginFileRecord] = {}
        for record in self.records:
            for guid in _record_guids(record):
                result.setdefault(guid.casefold(), record)
        return result


@dataclass
class PluginInstallItem:
    source_path: str
    relative_path: str
    target_path: str
    supported: bool = True
    selected: bool = True
    status: str = "new"
    existing_path: str = ""
    candidate_guid: str = ""
    candidate_guids: list[str] = field(default_factory=list)
    candidate_version: str = ""
    existing_version: str = ""
    existing_sha256: str = ""
    existing_size: int = 0
    existing_modified_ns: int = 0
    target_existed: bool = False
    target_sha256: str = ""
    target_size: int = 0
    target_modified_ns: int = 0
    sha256: str = ""
    message: str = ""


@dataclass
class PluginInstallPlan:
    game: str
    game_root: str
    bepinex_path: str
    source_path: str
    staging_path: str
    items: list[PluginInstallItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class PluginOperationItem:
    source_path: str
    target_path: str = ""
    backup_path: str = ""
    status: str = "pending"
    sha256_before: str = ""
    sha256_after: str = ""


@dataclass
class PluginOperationBatch:
    batch_id: str
    operation: str
    game: str
    game_root: str
    bepinex_path: str
    created_at: float = field(default_factory=time.time)
    status: str = "pending"
    items: list[PluginOperationItem] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    manifest_path: str = ""
    package_id: str = ""
    from_release_id: str = ""
    to_release_id: str = ""
    receipt_path: str = ""
    receipt_backup_path: str = ""
    receipt_sha256_before: str = ""
    receipt_sha256_after: str = ""


def configured_plugin_paths(config: Mapping[str, object] | None, game: str) -> tuple[Path, Path]:
    cfg = config or {}
    key = str(game or "").strip().lower()
    if key not in {"kk", "kks"}:
        raise PluginManagerError("invalid_game", key)
    root_text = str(cfg.get(f"{key}_root", "") or "").strip()
    bepinex_text = str(cfg.get(f"{key}_bepinex", "") or "").strip()
    if not root_text:
        raise PluginManagerError("game_not_configured", key.upper())
    root = Path(root_text).expanduser().resolve(strict=False)
    bepinex = Path(bepinex_text).expanduser().resolve(strict=False) if bepinex_text else root / "BepInEx"
    if not root.is_dir() or not bepinex.is_dir():
        raise PluginManagerError("bepinex_missing", str(bepinex))
    _require_inside(bepinex, root)
    return root, bepinex


def plugin_metadata_host_path() -> Path:
    candidates = (
        get_app_dir() / "tools" / "plugin_metadata" / "OnionProtocol.PluginMetadataHost.exe",
        resource_root() / "third_party" / "plugin_metadata" / "OnionProtocol.PluginMetadataHost.exe",
    )
    return next((path for path in candidates if path.is_file()), candidates[0])


def discover_plugin_files(bepinex_path: str | Path) -> list[Path]:
    root = Path(bepinex_path).resolve(strict=False)
    candidates: list[Path] = []
    scan_roots = [(root, False), (root / "plugins", True), (root / "patchers", True)]
    seen: set[str] = set()
    for scan_root, recursive in scan_roots:
        if not scan_root.is_dir():
            continue
        iterator = scan_root.rglob("*") if recursive else scan_root.iterdir()
        for path in iterator:
            if not path.is_file() or not _is_plugin_candidate(path.name):
                continue
            key = str(path.resolve(strict=False)).casefold()
            if key not in seen:
                seen.add(key)
                candidates.append(path)
    return sorted(candidates, key=lambda item: str(item).casefold())


def scan_plugins(
    game: str,
    config: Mapping[str, object] | None,
    *,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> PluginScanResult:
    _root, bepinex = configured_plugin_paths(config, game)
    files = discover_plugin_files(bepinex)
    return _scan_plugin_path(
        game,
        bepinex,
        files,
        progress_callback=progress_callback,
        cancel_check=cancel_check,
    )


def _scan_plugin_path(
    game: str,
    bepinex: Path,
    files: Iterable[Path],
    *,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> PluginScanResult:
    bepinex = Path(bepinex).resolve(strict=False)
    files = list(files)
    host = plugin_metadata_host_path()
    if not host.is_file():
        raise PluginManagerError("metadata_host_missing", str(host))
    request = {"version": PLUGIN_SCAN_PROTOCOL_VERSION, "bepinexPath": str(bepinex), "files": [str(path) for path in files]}
    result = PluginScanResult(game=str(game).lower(), bepinex_path=str(bepinex))
    with tempfile.TemporaryDirectory(prefix="OnionPluginScan_") as tmp:
        request_path = Path(tmp) / "request.json"
        request_path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        process = subprocess.Popen(
            [str(host), str(request_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert process.stdout is not None
        output_queue: Queue[str | None] = Queue()

        def read_stdout() -> None:
            try:
                for line in process.stdout or ():
                    output_queue.put(line)
            finally:
                output_queue.put(None)

        reader = threading.Thread(target=read_stdout, name="PluginMetadataStdout", daemon=True)
        reader.start()
        try:
            while True:
                if cancel_check and cancel_check():
                    process.terminate()
                    raise PluginManagerError("cancelled")
                try:
                    raw = output_queue.get(timeout=0.1)
                except Empty:
                    if process.poll() is not None and not reader.is_alive():
                        break
                    continue
                if raw is None:
                    break
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    result.warnings.append(raw.strip())
                    continue
                kind = str(event.get("event") or "")
                if kind == "progress" and progress_callback:
                    progress_callback(int(event.get("current") or 0), int(event.get("total") or len(files)), str(event.get("path") or ""))
                elif kind == "file":
                    result.records.append(_record_from_event(event, bepinex))
                elif kind == "error":
                    result.errors.append(str(event.get("message") or "metadata parser failed"))
            code = process.wait()
            stderr = process.stderr.read().strip() if process.stderr is not None else ""
            if stderr:
                result.warnings.append(stderr)
            if code != 0 and not result.errors:
                result.errors.append(f"metadata parser exited with code {code}")
        finally:
            if process.poll() is None:
                process.kill()
    _finalize_dependency_graph(result)
    _apply_plugin_load_log(result)
    _finalize_compatibility(result)
    return result


def _record_from_event(event: Mapping[str, object], bepinex: Path) -> PluginFileRecord:
    declarations: list[PluginDeclaration] = []
    for raw in event.get("declarations") or []:
        if not isinstance(raw, Mapping):
            continue
        dependencies = [
            PluginDependency(
                str(dep.get("guid") or ""),
                str(dep.get("kind") or "hard"),
                str(dep.get("minimumVersion") or ""),
            )
            for dep in (raw.get("dependencies") or []) if isinstance(dep, Mapping) and str(dep.get("guid") or "").strip()
        ]
        declarations.append(PluginDeclaration(
            type_name=str(raw.get("typeName") or ""), guid=str(raw.get("guid") or ""), name=str(raw.get("name") or ""),
            version=str(raw.get("version") or ""), dependencies=dependencies,
            processes=[str(value) for value in (raw.get("processes") or [])], website=str(raw.get("website") or ""),
        ))
    path = Path(str(event.get("path") or "")).resolve(strict=False)
    _require_inside(path, bepinex)
    try:
        stat = path.stat()
        size, modified, digest = stat.st_size, stat.st_mtime_ns, _sha256(path)
    except OSError:
        size, modified, digest = 0, 0, ""
    config_files = []
    for declaration in declarations:
        cfg = bepinex / "config" / f"{declaration.guid}.cfg"
        if declaration.guid and cfg.is_file():
            config_files.append(str(cfg.relative_to(bepinex)).replace("\\", "/"))
    return PluginFileRecord(
        path=str(path), relative_path=str(event.get("relativePath") or path.relative_to(bepinex)).replace("\\", "/"),
        file_name=str(event.get("fileName") or path.name), enabled=bool(event.get("enabled", True)),
        kind=str(event.get("kind") or "error"), managed=bool(event.get("managed", False)),
        assembly_name=str(event.get("assemblyName") or ""), file_version=str(event.get("fileVersion") or ""),
        author=str(event.get("author") or ""), description=str(event.get("description") or ""), declarations=declarations,
        assembly_references=[str(value) for value in (event.get("assemblyReferences") or [])],
        ext_data_guids=[str(value) for value in (event.get("extDataGuids") or [])], config_files=config_files,
        error=str(event.get("error") or ""),
        file_size=size, modified_ns=modified, sha256=digest,
    )


def _finalize_dependency_graph(result: PluginScanResult) -> None:
    guid_to_records: dict[str, list[PluginFileRecord]] = {}
    assembly_to_record: dict[str, PluginFileRecord] = {}
    for record in result.records:
        record.reverse_dependencies = []
        record.reverse_hard_dependencies = []
        record.reverse_soft_dependencies = []
        record.missing_hard_dependencies = []
        record.duplicate_guids = []
        record.process_mismatch = False
        record.compatibility_status = "unknown"
        record.compatibility_issues = []
        if record.assembly_name:
            assembly_to_record.setdefault(record.assembly_name.casefold(), record)
        for declaration in record.declarations:
            if declaration.guid:
                guid_to_records.setdefault(declaration.guid.casefold(), []).append(record)
    for guid, records in guid_to_records.items():
        if len(records) > 1:
            for record in records:
                record.duplicate_guids.append(guid)
    reverse: dict[str, set[str]] = {record.path: set() for record in result.records}
    reverse_hard: dict[str, set[str]] = {record.path: set() for record in result.records}
    reverse_soft: dict[str, set[str]] = {record.path: set() for record in result.records}
    for record in result.records:
        for declaration in record.declarations:
            for dependency in declaration.dependencies:
                providers = guid_to_records.get(dependency.guid.casefold(), [])
                if not providers and dependency.kind == "hard":
                    record.missing_hard_dependencies.append(dependency.guid)
                for provider in providers:
                    if provider.path != record.path:
                        reverse.setdefault(provider.path, set()).add(record.primary_name)
                        target = reverse_soft if dependency.kind == "soft" else reverse_hard
                        target.setdefault(provider.path, set()).add(record.primary_name)
        for reference in record.assembly_references:
            name = reference.split(",", 1)[0].strip().casefold()
            provider = assembly_to_record.get(name)
            if provider and provider.path != record.path:
                reverse.setdefault(provider.path, set()).add(record.primary_name)
    for record in result.records:
        record.reverse_dependencies = sorted(reverse.get(record.path, set()), key=str.casefold)
        record.reverse_hard_dependencies = sorted(reverse_hard.get(record.path, set()), key=str.casefold)
        record.reverse_soft_dependencies = sorted(reverse_soft.get(record.path, set()), key=str.casefold)
        record.missing_hard_dependencies = sorted(set(record.missing_hard_dependencies), key=str.casefold)
        record.duplicate_guids = sorted(set(record.duplicate_guids), key=str.casefold)
        constrained = {
            process.casefold().removesuffix(".exe")
            for declaration in record.declarations
            for process in declaration.processes
            if process.strip()
        }
        expected = (
            {"koikatu", "koikatsu", "koikatsu party", "koikatsu party vr", "koikatuvr", "charastudio"}
            if result.game == "kk"
            else {"koikatsusunshine", "charastudio"}
        )
        record.process_mismatch = bool(constrained and constrained.isdisjoint(expected))
    _finalize_compatibility(result, guid_to_records)


def _finalize_compatibility(
    result: PluginScanResult,
    guid_to_records: Mapping[str, list[PluginFileRecord]] | None = None,
) -> None:
    index = dict(guid_to_records or {})
    if not index:
        for record in result.records:
            for declaration in record.declarations:
                if declaration.guid:
                    index.setdefault(declaration.guid.casefold(), []).append(record)
    for record in result.records:
        issues: list[str] = []
        hard_failure = bool(
            record.error
            or record.process_mismatch
            or record.missing_hard_dependencies
            or record.load_status == "failed"
        )
        warning = bool(record.duplicate_guids)
        if record.error:
            issues.append(f"parse_error:{record.error}")
        if record.process_mismatch:
            issues.append("process_mismatch")
        for guid in record.missing_hard_dependencies:
            issues.append(f"missing_hard:{guid}")
        for guid in record.duplicate_guids:
            issues.append(f"duplicate_guid:{guid}")
        for declaration in record.declarations:
            for dependency in declaration.dependencies:
                providers = index.get(dependency.guid.casefold(), [])
                enabled_providers = [provider for provider in providers if provider.enabled]
                if not providers and dependency.kind == "soft":
                    issues.append(f"missing_soft:{dependency.guid}")
                    warning = True
                if providers and not enabled_providers:
                    issues.append(f"dependency_disabled:{dependency.guid}:{dependency.kind}")
                    if dependency.kind == "hard":
                        hard_failure = True
                    else:
                        warning = True
                if not dependency.minimum_version:
                    continue
                if not enabled_providers:
                    continue
                dependency_guid = dependency.guid.casefold()
                installed_versions = [
                    provider_declaration.version
                    for provider in enabled_providers
                    for provider_declaration in provider.declarations
                    if provider_declaration.guid.casefold() == dependency_guid and provider_declaration.version
                ]
                comparisons = [compare_versions(version, dependency.minimum_version) for version in installed_versions]
                comparable = [value for value in comparisons if value is not None]
                if comparable and all(value == -1 for value in comparable):
                    issues.append(
                        f"version_too_low:{dependency.guid}:{max(installed_versions, key=str.casefold)}:{dependency.minimum_version}:{dependency.kind}"
                    )
                    if dependency.kind == "hard":
                        hard_failure = True
                    else:
                        warning = True
                elif installed_versions and not comparable:
                    issues.append(f"version_unknown:{dependency.guid}:{installed_versions[0]}:{dependency.minimum_version}")
                    warning = True
        record.compatibility_issues = issues
        if hard_failure:
            record.compatibility_status = "incompatible"
        elif warning:
            record.compatibility_status = "risk"
        elif record.kind in {"plugin", "patcher"} and record.declarations:
            record.compatibility_status = "compatible"
        else:
            record.compatibility_status = "unknown"


_LOG_LOAD_RE = re.compile(r"(?:Loading|Loaded)\s+\[(?P<body>[^\]]+)\]", re.IGNORECASE)
_LOG_PROCESS_FILTER_RE = re.compile(
    r"Skipping\s+\[(?P<body>[^\]]+)\]\s+because of process filters?",
    re.IGNORECASE,
)
_LOG_GUID_RE = re.compile(r"GUID:\s*(?P<guid>[A-Za-z0-9_.-]+)", re.IGNORECASE)
_LOG_ERROR_HINTS = (
    "error", "exception", "failed", "could not load", "could not resolve", "missingmethodexception",
    "typeloadexception", "filenotfoundexception", "reflectiontypeloadexception", "harmonyexception",
)


def _plugin_log_candidates(bepinex: Path) -> list[Path]:
    game_root = bepinex.parent
    candidates = [
        bepinex / "LogOutput.log",
        game_root / "output_log.txt",
    ]
    candidates.extend(game_root.glob("*_Data/output_log.txt"))
    local_low = Path(os.environ.get("USERPROFILE", "")) / "AppData" / "LocalLow" / "ILLUSION"
    if local_low.is_dir():
        for folder in ("Koikatu", "Koikatsu", "KoikatsuSunshine"):
            candidates.append(local_low / folder / "Player.log")
    return [path for path in candidates if path.is_file()]


def _apply_plugin_load_log(result: PluginScanResult) -> None:
    for record in result.records:
        record.load_status = "unavailable"
        record.load_messages = []
        record.load_log_path = ""
        record.load_log_modified = 0.0
    candidates = _plugin_log_candidates(Path(result.bepinex_path))
    if not candidates:
        for record in result.records:
            if not record.enabled:
                record.load_status = "disabled"
        return
    log_path = max(candidates, key=lambda path: path.stat().st_mtime)
    try:
        raw = log_path.read_bytes()
    except OSError as exc:
        result.warnings.append(str(exc))
        return
    text = raw[-8 * 1024 * 1024 :].decode("utf-8-sig", errors="replace")
    modified = log_path.stat().st_mtime
    lines = text.splitlines()
    for record in result.records:
        record.load_log_path = str(log_path)
        record.load_log_modified = modified
        if not record.enabled:
            record.load_status = "disabled"
            continue
        try:
            if modified + 2 < Path(record.path).stat().st_mtime:
                record.load_status = "outdated"
                continue
        except OSError:
            pass
        alias_values = [record.assembly_name, Path(record.file_name).stem]
        alias_values.extend(item.guid for item in record.declarations)
        alias_values.extend(item.name for item in record.declarations)
        aliases = {
            value.casefold()
            for value in alias_values
            if value and len(value.strip()) >= 3
        }
        declaration_versions = {item.version.casefold() for item in record.declarations if item.version}
        loaded: list[str] = []
        errors: list[str] = []
        process_filtered: list[str] = []
        for index, line in enumerate(lines):
            lowered = line.casefold()
            if not any(alias in lowered for alias in aliases):
                continue
            compact = line.strip()[:600]
            if not compact:
                continue
            if _LOG_PROCESS_FILTER_RE.search(line):
                process_filtered.append(compact)
                continue
            if any(hint in lowered for hint in _LOG_ERROR_HINTS):
                context = "\n".join(lines[index : index + 4])
                errors.append(context.strip()[:1200])
                continue
            match = _LOG_LOAD_RE.search(line)
            guid_match = _LOG_GUID_RE.search(line)
            if match or (guid_match and guid_match.group("guid").casefold() in aliases):
                body = match.group("body").casefold() if match else lowered
                if not declaration_versions or any(version in body for version in declaration_versions) or any(alias in body for alias in aliases):
                    loaded.append(compact)
        if errors:
            record.load_status = "failed"
            record.load_messages = errors[-5:]
        elif loaded:
            record.load_status = "loaded"
            record.load_messages = loaded[-5:]
        elif process_filtered:
            record.load_status = "process_filtered"
            record.load_messages = process_filtered[-5:]
        else:
            record.load_status = "not_seen"


def set_plugins_enabled(
    records: Iterable[PluginFileRecord], enabled: bool, *, game: str, config: Mapping[str, object] | None,
    process_check: GameProcessCheck | None = None,
) -> PluginOperationBatch:
    game_root, bepinex = configured_plugin_paths(config, game)
    _require_game_stopped(process_check)
    unique = _unique_records(records)
    batch = _new_batch("enable" if enabled else "disable", game, game_root, bepinex)
    completed: list[tuple[Path, Path]] = []
    try:
        for record in unique:
            source = _validate_record(record, bepinex)
            target = _enabled_path(source, enabled)
            if target.exists() and target.resolve(strict=False) != source.resolve(strict=False):
                raise PluginManagerError("target_exists", str(target))
            os.replace(source, target)
            completed.append((target, source))
            batch.items.append(PluginOperationItem(str(source), str(target), status="completed", sha256_before=record.sha256, sha256_after=_sha256(target)))
        batch.status = "completed"
    except Exception as exc:
        for current, original in reversed(completed):
            if current.exists() and not original.exists():
                os.replace(current, original)
        batch.status = "rolled_back"
        batch.errors.append(str(exc))
        raise
    finally:
        _write_batch(batch)
    clear_sideloader_zipmod_cache({f"{game}_bepinex": str(bepinex)}, process_check=GameProcessCheck())
    return batch


def archive_plugins(
    records: Iterable[PluginFileRecord], *, game: str, config: Mapping[str, object] | None,
    include_configs: bool = False, process_check: GameProcessCheck | None = None,
) -> PluginOperationBatch:
    game_root, bepinex = configured_plugin_paths(config, game)
    _require_game_stopped(process_check)
    batch = _new_batch("archive", game, game_root, bepinex)
    batch_root = Path(batch.manifest_path).parent
    _write_batch(batch)
    try:
        for record in _unique_records(records):
            source = _validate_record(record, bepinex)
            relative = source.relative_to(bepinex)
            backup = batch_root / "files" / relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(backup))
            batch.items.append(PluginOperationItem(str(source), backup_path=str(backup), status="completed", sha256_before=record.sha256))
            _write_batch(batch)
            if include_configs:
                for declaration in record.declarations:
                    cfg = bepinex / "config" / f"{declaration.guid}.cfg"
                    if declaration.guid and cfg.is_file():
                        cfg_backup = batch_root / "files" / cfg.relative_to(bepinex)
                        cfg_backup.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(cfg), str(cfg_backup))
                        batch.items.append(PluginOperationItem(str(cfg), backup_path=str(cfg_backup), status="completed", sha256_before=_sha256(cfg_backup)))
                        _write_batch(batch)
        batch.status = "completed"
    except Exception as exc:
        batch.status = "partial"
        batch.errors.append(str(exc))
        _restore_batch_items(batch, bepinex, only_completed=True)
        raise
    finally:
        _write_batch(batch)
    clear_sideloader_zipmod_cache({f"{game}_bepinex": str(bepinex)}, process_check=GameProcessCheck())
    return batch


def list_plugin_operation_batches(game_root: str | Path) -> list[dict[str, object]]:
    root = _backup_root(Path(game_root))
    rows: list[dict[str, object]] = []
    if not root.is_dir():
        return rows
    for manifest in root.glob("*/batch.json"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["manifest_path"] = str(manifest)
            rows.append(data)
        except (OSError, ValueError):
            continue
    return sorted(rows, key=lambda item: float(item.get("created_at") or 0), reverse=True)


def restore_plugin_operation_batch(
    manifest_path: str | Path, *, process_check: GameProcessCheck | None = None,
) -> PluginOperationBatch:
    _require_game_stopped(process_check)
    manifest = Path(manifest_path).resolve(strict=False)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    batch = _batch_from_dict(data, manifest)
    bepinex = Path(batch.bepinex_path).resolve(strict=False)
    _require_inside(manifest, _backup_root(Path(batch.game_root)))
    if batch.operation not in {"archive", "install", "version_switch"}:
        raise PluginManagerError("restore_unsupported", batch.operation)
    _restore_batch_items(batch, bepinex)
    if batch.operation == "version_switch":
        _restore_batch_receipt(batch)
    receipt_ok = not batch.receipt_path or not any(value.startswith("receipt_") for value in batch.errors)
    batch.status = "restored" if all(item.status == "restored" for item in batch.items) and receipt_ok else "partial"
    _write_batch(batch)
    clear_sideloader_zipmod_cache({f"{batch.game}_bepinex": str(bepinex)}, process_check=GameProcessCheck())
    return batch


def prepare_plugin_install(
    source_path: str | Path, *, game: str, config: Mapping[str, object] | None,
    current_scan: PluginScanResult | None = None, sevenzip_path: str = "",
) -> PluginInstallPlan:
    if current_scan is None:
        raise PluginManagerError("scan_required")
    game_root, bepinex = configured_plugin_paths(config, game)
    source = Path(source_path).expanduser().resolve(strict=False)
    if not source.is_file():
        raise PluginManagerError("source_missing", str(source))
    staging = Path(tempfile.mkdtemp(prefix="OnionPluginInstall_"))
    plan = PluginInstallPlan(str(game).lower(), str(game_root), str(bepinex), str(source), str(staging))
    try:
        if _is_plugin_candidate(source.name):
            target_rel = PurePosixPath("BepInEx/plugins/Installed by OnionProtocol") / _enabled_install_name(source.name)
            staged = staging / "payload" / target_rel
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, staged)
        elif source.suffix.lower() == ".zip":
            _safe_extract_zip(source, staging / "raw")
        elif source.suffix.lower() in {".7z", ".rar"}:
            _safe_extract_7z(source, staging / "raw", sevenzip_path)
        else:
            raise PluginManagerError("unsupported_source", source.suffix)
        _reject_unsafe_tree(staging)
        payload_root = staging / "payload"
        if not payload_root.exists():
            payload_root.mkdir(parents=True)
            _normalize_archive_payload(staging / "raw", payload_root)
        for file in sorted((path for path in payload_root.rglob("*") if path.is_file()), key=lambda path: str(path).casefold()):
            rel = file.relative_to(payload_root).as_posix()
            normalized = rel.casefold().lstrip("/")
            supported = any(normalized.startswith(prefix) for prefix in ALLOWED_INSTALL_PREFIXES)
            target = game_root / Path(*PurePosixPath(rel).parts)
            item = PluginInstallItem(str(file), rel, str(target), supported=supported, selected=supported, sha256=_sha256(file))
            if not supported:
                item.status, item.selected = "unsupported", False
            elif target.is_file():
                item.existing_path = str(target)
                target_stat = target.stat()
                item.existing_sha256 = _sha256(target)
                item.existing_size = target_stat.st_size
                item.existing_modified_ns = target_stat.st_mtime_ns
                item.target_existed = True
                item.target_sha256 = item.existing_sha256
                item.target_size = item.existing_size
                item.target_modified_ns = item.existing_modified_ns
                if item.existing_sha256 == item.sha256:
                    item.status, item.selected = "same_hash", False
                else:
                    item.status, item.selected = "path_conflict", False
            plan.items.append(item)
        _enrich_install_conflicts(plan, current_scan, config, sevenzip_path)
        return plan
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def apply_plugin_install(
    plan: PluginInstallPlan, *, selected_indexes: Iterable[int], config: Mapping[str, object] | None,
    process_check: GameProcessCheck | None = None,
) -> PluginOperationBatch:
    game_root, bepinex = configured_plugin_paths(config, plan.game)
    _require_game_stopped(process_check)
    if game_root != Path(plan.game_root).resolve(strict=False) or bepinex != Path(plan.bepinex_path).resolve(strict=False):
        raise PluginManagerError("target_changed")
    selected = {int(index) for index in selected_indexes}
    if not selected:
        shutil.rmtree(plan.staging_path, ignore_errors=True)
        raise PluginManagerError("nothing_selected")
    selected_guids: dict[str, int] = {}
    for index in sorted(selected):
        if index < 0 or index >= len(plan.items):
            raise PluginManagerError("invalid_selection", str(index))
        for raw_guid in plan.items[index].candidate_guids or [plan.items[index].candidate_guid]:
            guid = raw_guid.strip().casefold()
            if guid and guid in selected_guids:
                raise PluginManagerError("duplicate_install_guid", raw_guid)
            if guid:
                selected_guids[guid] = index
    fresh_scan = scan_plugins(plan.game, config)
    fresh_guid_paths: dict[str, set[str]] = {}
    for record in fresh_scan.records:
        for guid in _record_guids(record):
            fresh_guid_paths.setdefault(guid.casefold(), set()).add(str(Path(record.path).resolve(strict=False)).casefold())
    for index in selected:
        item = plan.items[index]
        allowed_paths = {
            str(Path(path).resolve(strict=False)).casefold()
            for path in (item.existing_path, item.target_path)
            if path
        }
        for guid in item.candidate_guids or [item.candidate_guid]:
            unexpected = fresh_guid_paths.get(guid.casefold(), set()) - allowed_paths
            if unexpected:
                raise PluginManagerError("target_changed", next(iter(unexpected)))
    batch = _new_batch("install", plan.game, game_root, bepinex)
    batch_root = Path(batch.manifest_path).parent
    committed: list[PluginOperationItem] = []
    _write_batch(batch)
    try:
        for index, item in enumerate(plan.items):
            if index not in selected or not item.supported:
                continue
            source = Path(item.source_path).resolve(strict=False)
            _require_inside(source, Path(plan.staging_path))
            if not source.is_file() or _sha256(source) != item.sha256:
                raise PluginManagerError("staging_changed", str(source))
            target = Path(item.target_path).resolve(strict=False)
            _require_inside(target, bepinex)
            if item.target_existed:
                if not target.is_file():
                    raise PluginManagerError("file_changed", str(target))
                target_stat = target.stat()
                if (
                    target_stat.st_size != item.target_size
                    or target_stat.st_mtime_ns != item.target_modified_ns
                    or _sha256(target) != item.target_sha256
                ):
                    raise PluginManagerError("file_changed", str(target))
            elif target.exists():
                raise PluginManagerError("file_changed", str(target))
            existing = Path(item.existing_path).resolve(strict=False) if item.existing_path else None
            if existing is not None:
                _require_inside(existing, bepinex)
                if not existing.is_file():
                    raise PluginManagerError("file_changed", str(existing))
                stat = existing.stat()
                if (
                    item.existing_sha256
                    and (
                        stat.st_size != item.existing_size
                        or stat.st_mtime_ns != item.existing_modified_ns
                        or _sha256(existing) != item.existing_sha256
                    )
                ):
                    raise PluginManagerError("file_changed", str(existing))
            if existing is not None and existing != target:
                old_backup = batch_root / "files" / existing.relative_to(bepinex)
                old_backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(existing, old_backup)
                old_op = PluginOperationItem(
                    str(existing), backup_path=str(old_backup), status="completed",
                    sha256_before=_sha256(old_backup),
                )
                existing.unlink()
                batch.items.append(old_op)
                committed.append(old_op)
                _write_batch(batch)
            backup = ""
            if target.exists():
                backup_path = batch_root / "files" / target.relative_to(bepinex)
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup_path)
                backup = str(backup_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            temp_target = target.with_name(target.name + ".onion-install.tmp")
            shutil.copy2(source, temp_target)
            os.replace(temp_target, target)
            op_item = PluginOperationItem(str(target), target_path=str(target), backup_path=backup, status="completed", sha256_before=_sha256(Path(backup)) if backup else "", sha256_after=_sha256(target))
            batch.items.append(op_item)
            committed.append(op_item)
            _write_batch(batch)
        batch.status = "completed"
    except Exception as exc:
        batch.errors.append(str(exc))
        batch.status = "rolled_back"
        _restore_batch_items(batch, bepinex, only_completed=True)
        raise
    finally:
        _write_batch(batch)
        shutil.rmtree(plan.staging_path, ignore_errors=True)
    clear_sideloader_zipmod_cache({f"{plan.game}_bepinex": str(bepinex)}, process_check=GameProcessCheck())
    return batch


def _enrich_install_conflicts(plan: PluginInstallPlan, current_scan: PluginScanResult | None, config: Mapping[str, object] | None, sevenzip_path: str) -> None:
    dll_items = [(index, item) for index, item in enumerate(plan.items) if item.supported and _is_plugin_candidate(Path(item.source_path).name)]
    if not dll_items:
        return
    candidate_dir = Path(plan.staging_path) / "candidate_bepinex"
    for _index, item in dll_items:
        source = Path(item.source_path)
        rel = PurePosixPath(item.relative_path)
        local_rel = list(rel.parts)[1:] if rel.parts and rel.parts[0].casefold() == "bepinex" else list(rel.parts)
        target = candidate_dir / Path(*local_rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    fake_cfg = {f"{plan.game}_root": plan.game_root, f"{plan.game}_bepinex": str(candidate_dir)}
    try:
        candidate_scan = _scan_plugin_path(plan.game, candidate_dir, discover_plugin_files(candidate_dir))
    except Exception as exc:
        plan.warnings.append(str(exc))
        return
    by_source = {str(Path(record.path).resolve(strict=False)).casefold(): record for record in candidate_scan.records}
    current_index = current_scan.guid_index() if current_scan else {}
    candidate_guid_items: dict[str, list[PluginInstallItem]] = {}
    for _index, item in dll_items:
        rel = PurePosixPath(item.relative_path)
        local_rel = list(rel.parts)[1:] if rel.parts and rel.parts[0].casefold() == "bepinex" else list(rel.parts)
        record = by_source.get(str((candidate_dir / Path(*local_rel)).resolve(strict=False)).casefold())
        if not record:
            continue
        item.candidate_guid = record.primary_guid
        item.candidate_guids = sorted(_record_guids(record), key=str.casefold)
        item.candidate_version = record.primary_version
        for guid in item.candidate_guids:
            candidate_guid_items.setdefault(guid.casefold(), []).append(item)
        existing = next((current_index.get(guid.casefold()) for guid in item.candidate_guids if current_index.get(guid.casefold())), None)
        if existing and item.status != "same_hash":
            item.existing_path = existing.path
            item.existing_version = existing.primary_version
            item.existing_sha256 = existing.sha256
            item.existing_size = existing.file_size
            item.existing_modified_ns = existing.modified_ns
            order = compare_versions(item.candidate_version, item.existing_version)
            item.status = "upgrade" if order == 1 else "downgrade" if order == -1 else "same_version" if order == 0 else "guid_conflict"
            item.selected = False
        missing = [guid for guid in record.missing_hard_dependencies if guid.casefold() not in current_index]
        if missing:
            item.message = ", ".join(missing)
            item.selected = False
            if item.status == "new":
                item.status = "missing_dependency"
    for guid, items in candidate_guid_items.items():
        if len(items) < 2:
            continue
        for item in items:
            item.status = "guid_conflict"
            item.selected = False
            item.message = guid


def _safe_extract_zip(source: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(source, "r") as archive:
            for info in archive.infolist():
                _validate_archive_name(info.filename)
                if info.flag_bits & 0x1:
                    raise PluginManagerError("encrypted_archive", info.filename)
                mode = info.external_attr >> 16
                if mode & 0o170000 == 0o120000:
                    raise PluginManagerError("archive_link", info.filename)
            archive.extractall(target)
    except RuntimeError as exc:
        raise PluginManagerError("encrypted_archive", str(exc)) from exc


def _safe_extract_7z(source: Path, target: Path, sevenzip_path: str) -> None:
    tool = Path(str(sevenzip_path or "")).expanduser()
    if not tool.is_file():
        raise PluginManagerError("sevenzip_missing")
    target.mkdir(parents=True, exist_ok=True)
    listed = subprocess.run([str(tool), "l", "-slt", str(source)], capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if listed.returncode != 0:
        raise PluginManagerError("archive_list_failed", listed.stderr or listed.stdout)
    for line in listed.stdout.splitlines():
        if line.startswith("Path = "):
            value = line[7:].strip()
            if value and value != str(source):
                _validate_archive_name(value)
        if line.startswith("Encrypted = +"):
            raise PluginManagerError("encrypted_archive")
    completed = subprocess.run([str(tool), "x", "-y", "-p-", f"-o{target}", str(source)], capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if completed.returncode != 0:
        raise PluginManagerError("archive_extract_failed", completed.stderr or completed.stdout)


def _normalize_archive_payload(raw_root: Path, payload_root: Path) -> None:
    files = [path for path in raw_root.rglob("*") if path.is_file()]
    bepinex_roots: list[Path] = []
    for directory in [raw_root, *[path for path in raw_root.rglob("*") if path.is_dir()]]:
        if directory.name.casefold() == "bepinex":
            bepinex_roots.append(directory)
    if bepinex_roots:
        chosen = min(bepinex_roots, key=lambda path: len(path.parts))
        for source in files:
            try:
                target = payload_root / "BepInEx" / source.relative_to(chosen)
            except ValueError:
                target = payload_root / source.relative_to(raw_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        return
    dlls = [path for path in files if _is_plugin_candidate(path.name)]
    if dlls:
        for source in dlls:
            target = payload_root / "BepInEx" / "plugins" / "Installed by OnionProtocol" / _enabled_install_name(source.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        for source in files:
            if source in dlls:
                continue
            target = payload_root / source.relative_to(raw_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        return
    for source in files:
        target = payload_root / "Unsupported" / source.relative_to(raw_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def _validate_archive_name(name: str) -> None:
    text = str(name or "").replace("\\", "/")
    path = PurePosixPath(text)
    if not text or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise PluginManagerError("unsafe_archive_path", text)
    if text.startswith("//") or (len(text) > 1 and text[1] == ":") or any(":" in part for part in path.parts):
        raise PluginManagerError("unsafe_archive_path", text)
    reserved = {"con", "prn", "aux", "nul", "clock$", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
    for part in path.parts:
        if part.rstrip(" .") != part or part.split(".", 1)[0].casefold() in reserved:
            raise PluginManagerError("unsafe_archive_path", text)


def _reject_unsafe_tree(root: Path) -> None:
    reparse = getattr(__import__("stat"), "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    for path in root.rglob("*"):
        _require_inside(path, root)
        stat_result = path.lstat()
        if path.is_symlink() or int(getattr(stat_result, "st_file_attributes", 0)) & reparse:
            raise PluginManagerError("unsafe_extracted_link", str(path))


def _new_batch(operation: str, game: str, game_root: Path, bepinex: Path) -> PluginOperationBatch:
    batch_id = time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-{time.time_ns() % 1000000:06d}"
    manifest = _backup_root(game_root) / batch_id / "batch.json"
    return PluginOperationBatch(batch_id, operation, str(game).lower(), str(game_root), str(bepinex), manifest_path=str(manifest))


def _write_batch(batch: PluginOperationBatch) -> None:
    if not batch.manifest_path:
        return
    path = Path(batch.manifest_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"schema": PLUGIN_BACKUP_SCHEMA, **asdict(batch)}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _batch_from_dict(data: Mapping[str, object], manifest: Path) -> PluginOperationBatch:
    items = [PluginOperationItem(**item) for item in (data.get("items") or []) if isinstance(item, dict)]
    return PluginOperationBatch(
        batch_id=str(data.get("batch_id") or manifest.parent.name), operation=str(data.get("operation") or ""),
        game=str(data.get("game") or ""), game_root=str(data.get("game_root") or ""), bepinex_path=str(data.get("bepinex_path") or ""),
        created_at=float(data.get("created_at") or 0), status=str(data.get("status") or ""), items=items,
        errors=[str(value) for value in (data.get("errors") or [])], manifest_path=str(manifest),
        package_id=str(data.get("package_id") or ""),
        from_release_id=str(data.get("from_release_id") or ""),
        to_release_id=str(data.get("to_release_id") or ""),
        receipt_path=str(data.get("receipt_path") or ""),
        receipt_backup_path=str(data.get("receipt_backup_path") or ""),
        receipt_sha256_before=str(data.get("receipt_sha256_before") or ""),
        receipt_sha256_after=str(data.get("receipt_sha256_after") or ""),
    )


def _restore_batch_items(batch: PluginOperationBatch, bepinex: Path, *, only_completed: bool = False) -> None:
    for item in reversed(batch.items):
        if only_completed and item.status != "completed":
            continue
        source = Path(item.source_path).resolve(strict=False)
        _require_inside(source, bepinex)
        backup = Path(item.backup_path).resolve(strict=False) if item.backup_path else None
        try:
            if batch.operation == "archive":
                if source.exists():
                    item.status = "restore_conflict"
                elif backup and backup.is_file():
                    if item.sha256_before and _sha256(backup) != item.sha256_before:
                        item.status = "restore_conflict"
                        continue
                    source.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(backup), str(source))
                    item.status = "restored"
                else:
                    item.status = "restore_missing_backup"
            elif batch.operation in {"install", "version_switch"}:
                if source.is_file() and item.sha256_after and _sha256(source) != item.sha256_after:
                    item.status = "restore_conflict"
                elif backup and backup.is_file():
                    if item.sha256_before and _sha256(backup) != item.sha256_before:
                        item.status = "restore_conflict"
                        continue
                    source.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(backup, source)
                    item.status = "restored"
                elif source.exists():
                    source.unlink()
                    item.status = "restored"
                else:
                    item.status = "restored"
        except OSError as exc:
            item.status = "restore_failed"
            batch.errors.append(str(exc))


def _restore_batch_receipt(batch: PluginOperationBatch) -> None:
    if not batch.receipt_path:
        return
    receipt = Path(batch.receipt_path).resolve(strict=False)
    expected_root = _backup_root(Path(batch.game_root)) / "receipts"
    _require_inside(receipt, expected_root)
    backup = Path(batch.receipt_backup_path).resolve(strict=False) if batch.receipt_backup_path else None
    try:
        if receipt.is_file() and batch.receipt_sha256_after and _sha256(receipt) != batch.receipt_sha256_after:
            batch.errors.append("receipt_restore_conflict")
            return
        if backup and backup.is_file():
            if batch.receipt_sha256_before and _sha256(backup) != batch.receipt_sha256_before:
                batch.errors.append("receipt_backup_changed")
                return
            receipt.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup, receipt)
        else:
            receipt.unlink(missing_ok=True)
    except OSError as exc:
        batch.errors.append(f"receipt_restore_failed:{exc}")


def _validate_record(record: PluginFileRecord, bepinex: Path) -> Path:
    path = Path(record.path).resolve(strict=False)
    _require_inside(path, bepinex)
    if not path.is_file():
        raise PluginManagerError("file_missing", str(path))
    stat = path.stat()
    if stat.st_size != record.file_size or stat.st_mtime_ns != record.modified_ns or _sha256(path) != record.sha256:
        raise PluginManagerError("file_changed", str(path))
    return path


def _require_game_stopped(process_check: GameProcessCheck | None) -> None:
    check = process_check or check_running_game_processes()
    if not check.checked:
        raise PluginManagerError("process_unverified", check.error)
    if check.running_processes:
        raise PluginManagerError("game_running", ", ".join(check.running_processes))


def _enabled_path(path: Path, enabled: bool) -> Path:
    lower = path.name.casefold()
    if enabled:
        if lower.endswith(".dll.disabled"):
            return path.with_name(path.name[:-9])
        if lower.endswith(".dl_"):
            return path.with_suffix(".dll")
        return path
    if lower.endswith(".dll"):
        return path.with_suffix(".dl_")
    return path


def _enabled_install_name(name: str) -> str:
    lower = name.casefold()
    if lower.endswith(".dll.disabled"):
        return name[:-9]
    if lower.endswith(".dl_"):
        return name[:-4] + ".dll"
    return name


def _is_plugin_candidate(name: str) -> bool:
    lower = str(name or "").casefold()
    return lower.endswith(PLUGIN_EXTENSIONS)


def _record_guids(record: PluginFileRecord) -> set[str]:
    values = {value.strip() for value in record.ext_data_guids if value.strip()}
    values.update(item.guid.strip() for item in record.declarations if item.guid.strip())
    return values


def _unique_records(records: Iterable[PluginFileRecord]) -> list[PluginFileRecord]:
    result: list[PluginFileRecord] = []
    seen: set[str] = set()
    for record in records:
        key = str(Path(record.path).resolve(strict=False)).casefold()
        if key not in seen:
            seen.add(key)
            result.append(record)
    return result


def _backup_root(game_root: Path) -> Path:
    return game_root.resolve(strict=False) / "OnionProtocol_Backups" / "Plugins"


def _require_inside(path: Path, root: Path) -> None:
    candidate = path.resolve(strict=False)
    parent = root.resolve(strict=False)
    try:
        candidate.relative_to(parent)
    except ValueError as exc:
        raise PluginManagerError("unsafe_path", str(path)) from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
