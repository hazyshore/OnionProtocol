from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable
from xml.etree import ElementTree

from .analysis import ImportedBundleAnalysis, analyze_imported_bundle
from .chalist import parse_chalist_csv
from .project import (
    ComponentReferenceBinding,
    ModListEntry,
    ModProject,
    TemplateBundleContract,
    TemplateNodeDecision,
    TemplateSourceRef,
    ensure_within_workspace,
    normalize_relative_path,
    save_mod_project,
    sha256_file,
)


MAX_TEMPLATE_ENTRIES = 50_000
MAX_TEMPLATE_UNCOMPRESSED_BYTES = 64 * 1024 * 1024 * 1024
TEMPLATE_ROOT = "Imported/TemplateSource"
_BUNDLE_SUFFIXES = {".unity3d", ".assetbundle", ".bundle", ".assets"}
_THUMB_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


@dataclass
class TemplateSourceInspection:
    path: str
    source_kind: str
    sha256: str
    entries: list[str] = field(default_factory=list)
    bundle_paths: list[str] = field(default_factory=list)
    csv_paths: list[str] = field(default_factory=list)
    manifest_paths: list[str] = field(default_factory=list)
    thumbnail_paths: list[str] = field(default_factory=list)
    unity_versions: dict[str, str] = field(default_factory=dict)
    list_entries: list[ModListEntry] = field(default_factory=list)
    manifest: dict[str, str] = field(default_factory=dict)
    selected_bundle: str = ""
    selected_csv: str = ""
    selected_manifest: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def main_ab(self) -> str:
        return self.list_entries[0].main_ab if self.list_entries else ""

    @property
    def main_data(self) -> str:
        return self.list_entries[0].main_data if self.list_entries else ""


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("模板导入已取消。")


def _safe_entry_name(value: str) -> str:
    raw = str(value or "").replace("\\", "/")
    while raw.startswith("./"):
        raw = raw[2:]
    raw = raw.rstrip("/")
    if not raw or raw.startswith("/") or raw.startswith("//"):
        raise ValueError(f"模板包含不安全路径：{value}")
    path = PurePosixPath(raw)
    if any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"模板包含不安全路径：{value}")
    first = path.parts[0]
    if ":" in first or first.startswith("~"):
        raise ValueError(f"模板包含绝对路径：{value}")
    return path.as_posix()


def _hash_directory(root: Path) -> str:
    digest = hashlib.sha256()
    entries = _validate_directory_tree(root)
    for relative, path in entries:
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(path.stat().st_size).encode("ascii"))
        digest.update(b"\0")
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        digest.update(b"\0")
    return digest.hexdigest()


def _validate_directory_tree(root: Path) -> list[tuple[str, Path]]:
    if not root.is_dir():
        raise ValueError("模板文件夹不存在。")
    result: list[tuple[str, Path]] = []
    seen: set[str] = set()
    total = 0
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix().casefold()):
        if path.is_symlink():
            raise ValueError(f"模板文件夹包含符号链接：{path}")
        if not path.is_file():
            continue
        relative = _safe_entry_name(path.relative_to(root).as_posix())
        folded = relative.casefold()
        if folded in seen:
            raise ValueError(f"模板包含大小写重复路径：{relative}")
        seen.add(folded)
        total += path.stat().st_size
        if len(result) >= MAX_TEMPLATE_ENTRIES:
            raise ValueError("模板文件数量超过安全上限。")
        if total > MAX_TEMPLATE_UNCOMPRESSED_BYTES:
            raise ValueError("模板文件总体积超过 64 GiB 安全上限。")
        result.append((relative, path))
    return result


def _zip_entries(source: Path) -> list[tuple[str, zipfile.ZipInfo]]:
    result: list[tuple[str, zipfile.ZipInfo]] = []
    seen: set[str] = set()
    total = 0
    with zipfile.ZipFile(source, "r") as archive:
        infos = archive.infolist()
        if len(infos) > MAX_TEMPLATE_ENTRIES:
            raise ValueError("模板压缩包条目数超过安全上限。")
        for info in infos:
            if info.is_dir():
                continue
            name = _safe_entry_name(info.filename)
            folded = name.casefold()
            if folded in seen:
                raise ValueError(f"模板压缩包包含重复路径：{name}")
            seen.add(folded)
            unix_mode = (info.external_attr >> 16) & 0xFFFF
            if unix_mode and stat.S_ISLNK(unix_mode):
                raise ValueError(f"模板压缩包包含符号链接：{name}")
            total += max(0, info.file_size)
            if total > MAX_TEMPLATE_UNCOMPRESSED_BYTES:
                raise ValueError("模板解压后体积超过 64 GiB 安全上限。")
            result.append((name, info))
    return result


def _find_7zip(explicit: str | Path | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    repo_root = Path(__file__).resolve().parents[2]
    candidates.extend(
        [
            bundle_root / "tools" / "7-Zip" / "7z.exe",
            bundle_root / "third_party" / "7zip" / "7z.exe",
            repo_root / "third_party" / "7zip" / "7z.exe",
            repo_root / "tools" / "7-Zip" / "7z.exe",
        ]
    )
    found = shutil.which("7z") or shutil.which("7z.exe")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError("RAR 模板需要 7-Zip，但未找到 7z.exe。")


def _rar_entries(source: Path, seven_zip: str | Path | None = None) -> list[str]:
    executable = _find_7zip(seven_zip)
    result = subprocess.run(
        [str(executable), "l", "-slt", "-sccUTF-8", str(source)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        raise ValueError(f"RAR 模板无法读取：{result.stderr or result.stdout}")
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if not line.strip():
            if current:
                records.append(current)
                current = {}
            continue
        if " = " in line:
            key, value = line.split(" = ", 1)
            current[key.strip()] = value.strip()
    if current:
        records.append(current)
    names: list[str] = []
    seen: set[str] = set()
    total = 0
    for record in records:
        raw = record.get("Path", "")
        if (
            not raw
            or "Type" in record
            or "Physical Size" in record
            or Path(raw).resolve(strict=False) == source.resolve(strict=False)
        ):
            continue
        if record.get("Folder", "-") == "+":
            continue
        attributes = record.get("Attributes", "").casefold()
        if (
            record.get("Symbolic Link")
            or record.get("Hard Link")
            or "reparse" in attributes
            or attributes.startswith("l")
        ):
            raise ValueError(f"RAR 模板包含链接条目：{raw}")
        name = _safe_entry_name(raw)
        folded = name.casefold()
        if folded in seen:
            raise ValueError(f"RAR 模板包含重复路径：{name}")
        seen.add(folded)
        try:
            total += max(0, int(record.get("Size", "0") or "0"))
        except ValueError:
            raise ValueError(f"RAR 模板条目大小无效：{name}") from None
        if len(names) >= MAX_TEMPLATE_ENTRIES:
            raise ValueError("RAR 模板条目数超过安全上限。")
        if total > MAX_TEMPLATE_UNCOMPRESSED_BYTES:
            raise ValueError("RAR 模板解压后体积超过 64 GiB 安全上限。")
        names.append(name)
    return names


def _classify_source(source: Path) -> str:
    if source.is_dir():
        return "folder"
    suffix = source.suffix.casefold()
    if suffix == ".rar":
        return "rar"
    if suffix == ".zipmod":
        return "zipmod"
    if suffix == ".zip":
        return "zip"
    if suffix in _BUNDLE_SUFFIXES:
        return "bundle"
    raise ValueError("模板仅支持 RAR、ZIP、zipmod、文件夹或 .unity3d Bundle。")


def _read_manifest_bytes(raw: bytes) -> dict[str, str]:
    try:
        root = ElementTree.fromstring(raw)
    except Exception:
        return {}
    return {
        name: str(root.findtext(name) or "").strip()
        for name in ("guid", "name", "version", "author", "description", "game")
    }


def _scan_candidates(
    names: Iterable[str],
) -> tuple[list[str], list[str], list[str], list[str]]:
    bundles: list[str] = []
    csvs: list[str] = []
    manifests: list[str] = []
    thumbs: list[str] = []
    for raw in names:
        name = str(raw).replace("\\", "/")
        suffix = Path(name).suffix.casefold()
        folded = name.casefold()
        if suffix in _BUNDLE_SUFFIXES:
            bundles.append(name)
        elif suffix == ".csv":
            csvs.append(name)
        elif folded.endswith("manifest.xml"):
            manifests.append(name)
        elif suffix in _THUMB_SUFFIXES and any(
            token in folded for token in ("thumb", "thumbnail", "preview")
        ):
            thumbs.append(name)

    def key(item: str) -> tuple[int, str]:
        return item.count("/"), item.casefold()

    return (
        sorted(bundles, key=key),
        sorted(csvs, key=key),
        sorted(manifests, key=key),
        sorted(thumbs, key=key),
    )


def _bundle_unity_version(path: Path) -> str:
    try:
        import UnityPy  # type: ignore

        env = UnityPy.load(path.read_bytes())
        versions = sorted(
            {
                str(
                    getattr(item, "version_engine", "")
                    or getattr(item, "unity_version", "")
                    or ""
                )
                for item in getattr(env, "files", {}).values()
            }
            - {""}
        )
        return versions[0] if len(versions) == 1 else ", ".join(versions)
    except Exception:
        return ""


def _choose_bundle(bundles: list[str], entries: list[ModListEntry]) -> str:
    for entry in entries:
        wanted = entry.main_ab.replace("\\", "/").strip("/").casefold()
        wanted = wanted.removeprefix("abdata/")
        matches = [
            item
            for item in bundles
            if item.casefold().removeprefix("abdata/") == wanted
            or item.casefold().endswith("/" + wanted)
            or Path(item).name.casefold() == Path(wanted).name.casefold()
        ]
        if len(matches) == 1:
            return matches[0]
    return bundles[0] if len(bundles) == 1 else ""


def inspect_template_source(
    path: str | Path,
    *,
    seven_zip: str | Path | None = None,
) -> TemplateSourceInspection:
    source = Path(path).resolve()
    if not source.exists():
        raise FileNotFoundError(f"模板来源不存在：{source}")
    kind = _classify_source(source)
    digest = _hash_directory(source) if kind == "folder" else sha256_file(source)
    names: list[str]
    reader: Callable[[str], bytes] | None = None
    if kind in {"zip", "zipmod"}:
        members = _zip_entries(source)
        names = [name for name, _info in members]

        archive_names = {name: info.filename for name, info in members}

        def read_zip(name: str) -> bytes:
            with zipfile.ZipFile(source, "r") as archive:
                return archive.read(archive_names[name])

        reader = read_zip
    elif kind == "rar":
        names = _rar_entries(source, seven_zip)
    elif kind == "folder":
        records = _validate_directory_tree(source)
        names = [name for name, _path in records]
        mapping = {name: item for name, item in records}

        def read_folder(name: str) -> bytes:
            return mapping[name].read_bytes()

        reader = read_folder
    else:
        names = [source.name]
    bundles, csvs, manifests, thumbs = _scan_candidates(names)
    entries: list[ModListEntry] = []
    warnings: list[str] = []
    if reader is not None:
        for csv_name in csvs:
            try:
                entries.append(parse_chalist_csv(reader(csv_name)))
            except Exception as exc:
                warnings.append(f"CSV 无法解析：{csv_name}（{exc}）")
    manifest: dict[str, str] = {}
    if reader is not None and manifests:
        manifest = _read_manifest_bytes(reader(manifests[0]))
        if not manifest:
            warnings.append(f"manifest XML 无法解析：{manifests[0]}")
    selected_bundle = _choose_bundle(bundles, entries)
    versions: dict[str, str] = {}
    if kind == "bundle":
        selected_bundle = source.name
        version = _bundle_unity_version(source)
        if version:
            versions[source.name] = version
    if not bundles:
        warnings.append("模板中未找到 Unity Bundle。")
    elif not selected_bundle:
        warnings.append("存在多个 Bundle，且无法从 CSV 唯一确定 MainAB。")
    if not entries:
        warnings.append("未解析到受支持的 ChaListData，需要手动选择 MainData。")
    return TemplateSourceInspection(
        path=str(source),
        source_kind=kind,
        sha256=digest,
        entries=names,
        bundle_paths=bundles,
        csv_paths=csvs,
        manifest_paths=manifests,
        thumbnail_paths=thumbs,
        unity_versions=versions,
        list_entries=entries,
        manifest=manifest,
        selected_bundle=selected_bundle,
        selected_csv=csvs[0] if csvs else "",
        selected_manifest=manifests[0] if manifests else "",
        warnings=warnings,
    )


def _copy_folder_checked(
    source: Path,
    destination: Path,
    cancel_event: threading.Event | None,
) -> list[str]:
    entries = _validate_directory_tree(source)
    for relative, path in entries:
        _check_cancel(cancel_event)
        target = destination.joinpath(*PurePosixPath(relative).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return [name for name, _path in entries]


def _extract_zip_checked(
    source: Path,
    destination: Path,
    cancel_event: threading.Event | None,
) -> list[str]:
    entries = _zip_entries(source)
    with zipfile.ZipFile(source, "r") as archive:
        for name, info in entries:
            _check_cancel(cancel_event)
            target = destination.joinpath(*PurePosixPath(name).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info, "r") as reader, target.open("wb") as writer:
                shutil.copyfileobj(reader, writer, length=1024 * 1024)
    return [name for name, _info in entries]


def _extract_rar_checked(
    source: Path,
    destination: Path,
    seven_zip: str | Path | None,
    cancel_event: threading.Event | None,
) -> list[str]:
    names = _rar_entries(source, seven_zip)
    _check_cancel(cancel_event)
    executable = _find_7zip(seven_zip)
    process = subprocess.Popen(
        [
            str(executable),
            "x",
            "-y",
            "-sccUTF-8",
            "-bso0",
            "-bsp0",
            f"-o{destination}",
            str(source),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    started = time.monotonic()
    while process.poll() is None:
        if cancel_event is not None and cancel_event.wait(0.1):
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
            raise RuntimeError("模板导入已取消。")
        if time.monotonic() - started > 1800:
            process.kill()
            raise TimeoutError("RAR 模板解包超时。")
        if cancel_event is None:
            time.sleep(0.1)
    output = process.stdout.read() if process.stdout is not None else ""
    if process.returncode != 0:
        raise ValueError(f"RAR 模板解包失败：{output}")
    extracted = _validate_directory_tree(destination)
    actual = {name.casefold() for name, _path in extracted}
    expected = {name.casefold() for name in names}
    if actual != expected:
        raise ValueError("RAR 解包后的文件清单与预检查结果不一致。")
    _check_cancel(cancel_event)
    return names


def _source_digest(path: Path, kind: str) -> str:
    return _hash_directory(path) if kind == "folder" else sha256_file(path)


def import_template_source(
    project: ModProject,
    path: str | Path,
    *,
    seven_zip: str | Path | None = None,
    status: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> TemplateSourceInspection:
    if project.workflow.mode not in {"template_retarget", "bundle_retarget"}:
        raise ValueError("当前项目不是模板换芯模式。")
    inspection = inspect_template_source(path, seven_zip=seven_zip)
    source = Path(inspection.path)
    imported_parent = project.root / "Imported"
    imported_parent.mkdir(parents=True, exist_ok=True)
    pending = imported_parent / f".TemplateSource.{uuid.uuid4().hex}.pending"
    target = ensure_within_workspace(project.root, TEMPLATE_ROOT)
    try:
        source.relative_to(target)
    except ValueError:
        pass
    else:
        raise ValueError("不能把当前 Imported/TemplateSource 自身再次作为模板来源。")
    previous = imported_parent / f".TemplateSource.{uuid.uuid4().hex}.previous"
    try:
        pending.mkdir(parents=False, exist_ok=False)
        if status:
            status("正在复制模板到只读工作副本...")
        if inspection.source_kind == "folder":
            names = _copy_folder_checked(source, pending, cancel_event)
        elif inspection.source_kind in {"zip", "zipmod"}:
            names = _extract_zip_checked(source, pending, cancel_event)
        elif inspection.source_kind == "rar":
            names = _extract_rar_checked(source, pending, seven_zip, cancel_event)
        else:
            shutil.copy2(source, pending / source.name)
            names = [source.name]
        _check_cancel(cancel_event)
        if _source_digest(source, inspection.source_kind) != inspection.sha256:
            raise RuntimeError("模板来源在导入期间发生变化。")
        _validate_directory_tree(pending)
        if target.exists():
            os.replace(target, previous)
        try:
            os.replace(pending, target)
        except Exception:
            if previous.exists() and not target.exists():
                os.replace(previous, target)
            raise
        if previous.exists():
            shutil.rmtree(previous, ignore_errors=True)
    except Exception:
        shutil.rmtree(pending, ignore_errors=True)
        raise

    prefix = TEMPLATE_ROOT + "/"
    bundles, csvs, manifests, thumbs = _scan_candidates(names)
    imported_entries: list[ModListEntry] = []
    warnings = list(inspection.warnings)
    for csv_name in csvs:
        try:
            imported_entries.append(
                parse_chalist_csv(
                    target.joinpath(*PurePosixPath(csv_name).parts).read_bytes()
                )
            )
        except Exception as exc:
            warnings.append(f"CSV 无法解析：{csv_name}（{exc}）")
    imported_manifest = (
        _read_manifest_bytes(
            target.joinpath(*PurePosixPath(manifests[0]).parts).read_bytes()
        )
        if manifests
        else {}
    )
    chosen = _choose_bundle(bundles, imported_entries) or inspection.selected_bundle
    selected_bundle = prefix + chosen if chosen else ""
    version = ""
    if selected_bundle:
        version = _bundle_unity_version(
            ensure_within_workspace(project.root, selected_bundle)
        )
    project.template_source = TemplateSourceRef(
        source_kind=inspection.source_kind,
        source_path=str(source),
        source_sha256=inspection.sha256,
        source_size=source.stat().st_size if source.is_file() else 0,
        source_mtime_ns=source.stat().st_mtime_ns,
        imported_root=TEMPLATE_ROOT,
        bundle_path=selected_bundle,
        csv_path=prefix + csvs[0] if csvs else "",
        manifest_path=prefix + manifests[0] if manifests else "",
        thumbnail_paths=[prefix + item for item in thumbs],
        unity_version=version,
        archive_entries=names,
    )
    if imported_entries:
        project.list_entries = imported_entries
    manifest = imported_manifest or inspection.manifest
    if manifest:
        project.build_options["template_manifest"] = manifest
    project.template_targets = []
    project.build_options.pop("bundle_outputs", None)
    project.build_options.pop("last_successful_build", None)
    save_mod_project(project)
    inspection.entries = names
    inspection.bundle_paths = [prefix + item for item in bundles]
    inspection.csv_paths = [prefix + item for item in csvs]
    inspection.manifest_paths = [prefix + item for item in manifests]
    inspection.thumbnail_paths = [prefix + item for item in thumbs]
    inspection.list_entries = imported_entries
    inspection.selected_bundle = selected_bundle
    inspection.selected_csv = project.template_source.csv_path
    inspection.selected_manifest = project.template_source.manifest_path
    inspection.manifest = manifest
    inspection.unity_versions = {selected_bundle: version} if version else {}
    inspection.warnings = warnings
    return inspection


def import_template_companions(
    project: ModProject, paths: Iterable[str | Path]
) -> list[str]:
    """Copy optional CSV/XML/thumbnail files beside an imported template."""

    if project.workflow.mode != "template_retarget":
        raise ValueError("当前项目不是模板换芯模式。")
    if not project.template_source.imported_root:
        raise ValueError("请先导入模板来源。")
    destination = ensure_within_workspace(
        project.root, f"{project.template_source.imported_root}/Companions"
    )
    destination.mkdir(parents=True, exist_ok=True)
    allowed = {".csv", ".xml", *_THUMB_SUFFIXES}
    copied: list[str] = []
    for raw in paths:
        source = Path(raw).resolve()
        if not source.is_file() or source.suffix.casefold() not in allowed:
            raise ValueError(f"不支持的模板配套文件：{source}")
        digest = sha256_file(source)
        target = destination / source.name
        if target.exists() and sha256_file(target) != digest:
            target = destination / f"{source.stem}_{digest[:8]}{source.suffix}"
        if not target.exists():
            shutil.copy2(source, target)
        if sha256_file(source) != digest:
            raise RuntimeError(f"配套文件在导入期间发生变化：{source}")
        relative = target.relative_to(project.root).as_posix()
        project.template_source.companion_sha256[str(source)] = digest
        if source.suffix.casefold() == ".csv":
            try:
                entry = parse_chalist_csv(target.read_bytes())
            except Exception as exc:
                raise ValueError(
                    f"ChaListData CSV 无法解析：{source}（{exc}）"
                ) from exc
            project.list_entries = [entry]
            project.template_source.csv_path = relative
        elif source.suffix.casefold() == ".xml":
            manifest = _read_manifest_bytes(target.read_bytes())
            if not manifest:
                raise ValueError(f"manifest XML 无法解析：{source}")
            project.build_options["template_manifest"] = manifest
            project.template_source.manifest_path = relative
        else:
            if relative not in project.template_source.thumbnail_paths:
                project.template_source.thumbnail_paths.append(relative)
        copied.append(relative)
    save_mod_project(project)
    return copied


def _path_is_within(path: str, branch: str) -> bool:
    left = path.replace("\\", "/").strip("/").casefold()
    right = branch.replace("\\", "/").strip("/").casefold()
    return bool(right) and (left == right or left.startswith(right + "/"))


def infer_template_contract(
    project: ModProject,
    *,
    bundle_path: str = "",
    main_data: str = "",
    analysis: ImportedBundleAnalysis | None = None,
) -> TemplateBundleContract:
    selected = bundle_path or project.template_source.bundle_path
    if not selected:
        raise ValueError("请先选择模板 Bundle。")
    if analysis is None:
        analysis = analyze_imported_bundle(project, selected)
    if not analysis.ok:
        raise ValueError("模板 Bundle 分析失败：" + "；".join(analysis.errors))
    if not main_data and project.list_entries:
        matching = [
            item
            for item in project.list_entries
            if Path(item.main_ab).name.casefold() == Path(selected).name.casefold()
        ]
        main_data = (matching[0] if matching else project.list_entries[0]).main_data
    game_objects = [item for item in analysis.objects if item.type_name == "GameObject"]
    if not main_data:
        roots = [
            item for item in game_objects if item.path_id in analysis.top_level_assets
        ]
        if len(roots) == 1:
            main_data = roots[0].name
    root = next(
        (
            item
            for item in game_objects
            if item.name.casefold() == main_data.casefold()
            and item.path_id in analysis.top_level_assets
        ),
        None,
    )
    if root is None and main_data:
        root = next(
            (
                item
                for item in game_objects
                if item.name.casefold() == main_data.casefold()
            ),
            None,
        )
    if root is None:
        roots = [
            item for item in game_objects if item.path_id in analysis.top_level_assets
        ]
        root = roots[0] if len(roots) == 1 else None
    root_path = root.hierarchy_path if root is not None else main_data
    n_move = next(
        (
            item.hierarchy_path
            for item in game_objects
            if item.name.casefold() == "n_move"
            and (not root_path or _path_is_within(item.hierarchy_path, root_path))
        ),
        "",
    )
    merge_parent = n_move or (f"{root_path}/N_move" if root_path else "N_move")
    decisions: list[TemplateNodeDecision] = []
    renderer_paths = {
        item.hierarchy_path
        for item in analysis.objects
        if item.type_name in {"SkinnedMeshRenderer", "MeshRenderer"}
        and item.hierarchy_path
    }
    for item in sorted(
        game_objects, key=lambda record: record.hierarchy_path.casefold()
    ):
        path = item.hierarchy_path or item.name
        if not path or (root_path and not _path_is_within(path, root_path)):
            continue
        folded_name = item.name.casefold()
        if path.casefold() in {root_path.casefold(), merge_parent.casefold()}:
            action, reason = "protect", "MainData 根节点/N_move 必须保留"
        elif path in renderer_paths:
            action, reason = "replace", "模板 Renderer 占位候选，需预览确认"
        elif folded_name in {"骨架", "armature", "skeleton", "bone", "bones"}:
            action, reason = "replace", "模板占位骨架候选，需确认后替换"
        else:
            action, reason = "protect", "默认保护，避免静默丢失模板对象"
        decisions.append(
            TemplateNodeDecision(
                hierarchy_path=path,
                action=action,
                reason=reason,
                protected=action == "protect"
                and path.casefold() in {root_path.casefold(), merge_parent.casefold()},
            )
        )
    required_components: list[str] = []
    bindings: list[ComponentReferenceBinding] = []
    records = {item.path_id: item for item in analysis.objects}
    for record in analysis.objects:
        if record.type_name != "MonoBehaviour":
            continue
        component_type = str(record.details.get("component_type") or "MonoBehaviour")
        if component_type not in required_components:
            required_components.append(component_type)
        for reference_id in record.references:
            target = records.get(reference_id)
            if target is None or not target.hierarchy_path:
                continue
            if any(
                item.action == "replace"
                and _path_is_within(target.hierarchy_path, item.hierarchy_path)
                for item in decisions
            ):
                bindings.append(
                    ComponentReferenceBinding(
                        component_path=record.hierarchy_path,
                        component_type=component_type,
                        property_path=f"PathID:{reference_id}",
                        old_target_path=target.hierarchy_path,
                    )
                )
    dependency_paths: list[str] = []
    missing_dependencies: list[str] = []
    for item in analysis.dependencies:
        candidate = f"{TEMPLATE_ROOT}/{item.lstrip('/')}"
        try:
            exists = ensure_within_workspace(project.root, candidate).is_file()
        except ValueError:
            exists = False
        (dependency_paths if exists else missing_dependencies).append(candidate)
    if missing_dependencies:
        project.build_options.setdefault("template_missing_dependencies", {})[
            selected
        ] = missing_dependencies
    contract = TemplateBundleContract(
        bundle_path=selected,
        main_data=main_data or (root.name if root else ""),
        root_path=root_path,
        merge_parent=merge_parent,
        node_decisions=decisions,
        component_bindings=bindings,
        required_components=sorted(required_components, key=str.casefold),
        dependency_paths=dependency_paths,
    )
    project.template_targets = [contract]
    save_mod_project(project)
    return contract


def template_target_fingerprint(
    project: ModProject, target: TemplateBundleContract
) -> str:
    target_payload = asdict(target)
    target_payload["artifact"] = {}
    files: dict[str, str] = {}
    paths = [project.template_source.bundle_path]
    paths.extend(item.source_path for item in target.operations if item.source_path)
    for override in target.material_overrides:
        paths.extend(override.texture_slots.values())
    for relative in sorted({item for item in paths if item}, key=str.casefold):
        try:
            path = ensure_within_workspace(project.root, relative)
            files[relative] = sha256_file(path) if path.is_file() else "missing"
        except ValueError:
            files[relative] = "unsafe"
    payload = {
        "project_id": project.project_id,
        "target_game": project.target_game,
        "mod_type": project.mod_type,
        "template_source_sha256": project.template_source.source_sha256,
        "target": target_payload,
        "files": files,
        "list_entries": [asdict(item) for item in project.list_entries],
        "manifest": asdict(project.manifest),
        "thumbnail_path": project.thumbnail_path,
    }
    return hashlib.sha256(
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()


def template_target_stat_fingerprint(
    project: ModProject, target: TemplateBundleContract
) -> str:
    """Return a cheap UI signature; task boundaries still use full SHA-256."""

    target_payload = asdict(target)
    target_payload["artifact"] = {}
    files: dict[str, list[int] | str] = {}
    paths = [project.template_source.bundle_path]
    paths.extend(item.source_path for item in target.operations if item.source_path)
    for override in target.material_overrides:
        paths.extend(override.texture_slots.values())
    for relative in sorted({item for item in paths if item}, key=str.casefold):
        try:
            path = ensure_within_workspace(project.root, relative)
            if path.is_file():
                value = path.stat()
                files[relative] = [value.st_size, value.st_mtime_ns]
            else:
                files[relative] = "missing"
        except ValueError:
            files[relative] = "unsafe"
    payload = {
        "project_id": project.project_id,
        "target_game": project.target_game,
        "mod_type": project.mod_type,
        "template_source_sha256": project.template_source.source_sha256,
        "target": target_payload,
        "files": files,
        "list_entries": [asdict(item) for item in project.list_entries],
        "manifest": asdict(project.manifest),
        "thumbnail_path": project.thumbnail_path,
    }
    return hashlib.sha256(
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()


def _template_diagnostic(
    severity: str,
    code: str,
    message: str,
    *,
    step: str,
    path: str = "",
    target_id: str = "",
):
    from .package import BuildDiagnostic

    return BuildDiagnostic(
        severity=severity,
        code=code,
        message=message,
        path=path,
        step=step,
        resource_id=target_id,
        fix_target=step,
    )


def validate_template_step(
    project: ModProject,
    step: str = "",
    *,
    phase: str = "readiness",
    deep_integrity: bool | None = None,
) -> list[Any]:
    if deep_integrity is None:
        deep_integrity = phase == "package"
    diagnostics: list[Any] = []
    source = project.template_source
    if not source.source_path or not source.source_sha256:
        diagnostics.append(
            _template_diagnostic(
                "error",
                "template_source_missing",
                "尚未导入模板来源。",
                step="template_source",
            )
        )
    else:
        original = Path(source.source_path)
        if not original.exists():
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_source_missing",
                    "模板原始来源已不存在。",
                    step="template_source",
                    path=source.source_path,
                )
            )
        else:
            source_stat = original.stat()
            fast_changed = (
                bool(source.source_mtime_ns)
                and source_stat.st_mtime_ns != source.source_mtime_ns
            ) or (
                original.is_file()
                and bool(source.source_size)
                and source_stat.st_size != source.source_size
            )
            if fast_changed:
                diagnostics.append(
                    _template_diagnostic(
                        "error",
                        "template_source_hash",
                        "模板原始来源的大小或修改时间已经变化。",
                        step="template_source",
                        path=source.source_path,
                    )
                )
            elif deep_integrity:
                try:
                    current = _source_digest(original, source.source_kind)
                except Exception as exc:
                    diagnostics.append(
                        _template_diagnostic(
                            "error",
                            "template_source_hash",
                            str(exc),
                            step="template_source",
                        )
                    )
                else:
                    if current != source.source_sha256:
                        diagnostics.append(
                            _template_diagnostic(
                                "error",
                                "template_source_hash",
                                "模板原始来源哈希已经变化。",
                                step="template_source",
                                path=source.source_path,
                            )
                        )
        for companion_path, expected_hash in source.companion_sha256.items():
            companion = Path(companion_path)
            if not companion.is_file() or (
                deep_integrity and sha256_file(companion) != expected_hash
            ):
                diagnostics.append(
                    _template_diagnostic(
                        "error",
                        "template_companion_hash",
                        f"模板配套来源已丢失或变化：{companion}",
                        step="template_source",
                        path=str(companion),
                    )
                )
    if source.bundle_path:
        try:
            if not ensure_within_workspace(project.root, source.bundle_path).is_file():
                raise FileNotFoundError
        except (ValueError, FileNotFoundError):
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_bundle_missing",
                    "模板 Bundle 工作副本不存在。",
                    step="template_source",
                    path=source.bundle_path,
                )
            )
    else:
        diagnostics.append(
            _template_diagnostic(
                "error",
                "template_bundle_missing",
                "尚未选择模板 Bundle。",
                step="template_source",
            )
        )
    expected = "2019.4.9f1" if project.target_game == "kks" else "5.6.2f1"
    if source.unity_version and source.unity_version != expected:
        diagnostics.append(
            _template_diagnostic(
                "error",
                "template_unity_version",
                f"模板 Unity 版本应为 {expected}，检测到 {source.unity_version}。",
                step="template_source",
            )
        )
    if not project.template_targets:
        diagnostics.append(
            _template_diagnostic(
                "error",
                "template_contract_missing",
                "尚未生成 MainData 模板契约。",
                step="template_contract",
            )
        )
    for target in project.template_targets:
        missing_dependencies = (
            project.build_options.get("template_missing_dependencies") or {}
        ).get(target.bundle_path, [])
        if missing_dependencies:
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_dependency_missing",
                    "模板外部依赖尚未提供：" + "、".join(missing_dependencies),
                    step="template_contract",
                    target_id=target.target_id,
                )
            )
        if not target.main_data:
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_main_data",
                    "MainData 不能为空。",
                    step="template_contract",
                    target_id=target.target_id,
                )
            )
        if not target.merge_parent:
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_merge_parent",
                    "N_move/骨架合并父节点不能为空。",
                    step="template_contract",
                    target_id=target.target_id,
                )
            )
        for decision in target.node_decisions:
            if decision.action == "delete" and decision.protected:
                diagnostics.append(
                    _template_diagnostic(
                        "error",
                        "template_protected_delete",
                        f"保护节点不可删除：{decision.hierarchy_path}",
                        step="template_contract",
                        target_id=target.target_id,
                    )
                )
        deleted = [
            item.hierarchy_path
            for item in target.node_decisions
            if item.action == "delete"
        ]
        for binding in target.component_bindings:
            affected = any(
                _path_is_within(binding.old_target_path, branch) for branch in deleted
            )
            if affected and (binding.status != "mapped" or not binding.new_target_path):
                diagnostics.append(
                    _template_diagnostic(
                        "error",
                        "template_component_binding",
                        f"组件引用尚未映射：{binding.component_type} / {binding.old_target_path}",
                        step="template_skeleton",
                        target_id=target.target_id,
                    )
                )
        for mapping in target.bone_mappings:
            if mapping.status != "mapped" or not mapping.target_path:
                diagnostics.append(
                    _template_diagnostic(
                        "error",
                        "template_bone_mapping",
                        f"骨骼映射尚未唯一确认：{mapping.source_path or mapping.source_name}",
                        step="template_skeleton",
                        target_id=target.target_id,
                    )
                )
        enabled = [item for item in target.operations if item.enabled]
        if not enabled:
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_operation_missing",
                    "至少需要一个骨架合并或 Renderer 替换操作。",
                    step="template_renderer",
                    target_id=target.target_id,
                )
            )
        for operation in enabled:
            if not operation.confirmed:
                diagnostics.append(
                    _template_diagnostic(
                        "error",
                        "template_operation_unconfirmed",
                        f"换芯操作尚未确认：{operation.operation_type}",
                        step="template_renderer",
                        target_id=target.target_id,
                    )
                )
        for override in target.material_overrides:
            if not override.renderer_path or not override.template_material:
                diagnostics.append(
                    _template_diagnostic(
                        "error",
                        "template_material_target",
                        "材质覆盖必须指定 Renderer 和模板材质。",
                        step="template_material",
                        target_id=target.target_id,
                    )
                )
            if not override.shader:
                diagnostics.append(
                    _template_diagnostic(
                        "error",
                        "template_shader",
                        "模板材质必须保留一个可用 Shader。",
                        step="template_material",
                        target_id=target.target_id,
                    )
                )
            for property_name, relative in override.texture_slots.items():
                try:
                    exists = ensure_within_workspace(project.root, relative).is_file()
                except ValueError:
                    exists = False
                if not property_name or not exists:
                    diagnostics.append(
                        _template_diagnostic(
                            "error",
                            "template_texture",
                            f"贴图属性或文件无效：{property_name} / {relative}",
                            step="template_material",
                            target_id=target.target_id,
                        )
                    )
        current = (
            template_target_fingerprint(project, target)
            if deep_integrity
            else template_target_stat_fingerprint(project, target)
        )
        stored_fingerprint = (
            target.artifact.input_fingerprint
            if deep_integrity
            else target.artifact.input_stat_fingerprint
        )
        if (
            enabled
            and all(item.confirmed for item in enabled)
            and not target.artifact.preview_report
        ):
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_preview_missing",
                    "正式构建前必须先生成并确认模板换芯差异预览。",
                    step="template_build",
                    target_id=target.target_id,
                )
            )
        if stored_fingerprint and stored_fingerprint != current:
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_preview_stale",
                    "模板换芯预览已因输入变化而过期。",
                    step="template_build",
                    target_id=target.target_id,
                )
            )
        if phase == "package" and (
            not target.artifact.verified
            or not target.artifact.output_bundle
            or target.artifact.input_fingerprint != current
        ):
            diagnostics.append(
                _template_diagnostic(
                    "error",
                    "template_output_unverified",
                    "模板 Bundle 尚未通过独立回读，或构建结果已过期。",
                    step="template_build",
                    target_id=target.target_id,
                )
            )
    for entry in project.list_entries:
        if entry.thumb_ab and entry.thumb_ab.casefold().removeprefix("abdata/") not in {
            str(name).casefold().removeprefix("abdata/")
            for name in (project.build_options.get("bundle_outputs") or {})
        }:
            diagnostics.append(
                _template_diagnostic(
                    "warning",
                    "template_external_thumb",
                    f"ThumbAB 位于当前输出包之外，将保留模板引用：{entry.thumb_ab}",
                    step="template_metadata",
                )
            )
    if step:
        diagnostics = [item for item in diagnostics if item.step == step]
    return diagnostics


def assert_template_source_unchanged(project: ModProject) -> None:
    diagnostics = validate_template_step(
        project,
        "template_source",
        phase="readiness",
        deep_integrity=True,
    )
    errors = [item.message for item in diagnostics if item.severity == "error"]
    if errors:
        raise RuntimeError("；".join(errors))


def safe_template_bundle_name(target: TemplateBundleContract) -> str:
    clean = target.bundle_path.replace("\\", "/").removeprefix(TEMPLATE_ROOT + "/")
    marker = clean.casefold().find("/abdata/")
    if marker >= 0:
        clean = clean[marker + len("/abdata/") :]
    clean = clean.removeprefix("abdata/")
    path = PurePosixPath(clean or "chara/onion/template.unity3d")
    name = f"{path.stem}__onion_{target.target_id}{path.suffix or '.unity3d'}"
    return str(path.with_name(name)).replace("\\", "/")


def snapshot_template_inputs(
    project: ModProject, target: TemplateBundleContract
) -> Path:
    """Create an immutable-by-convention input snapshot for a Unity v4 task."""

    baseline = (
        project.root / "Build" / "TemplateRetarget" / target.target_id / "Baseline"
    )
    pending = baseline.parent / f".{baseline.name}.{uuid.uuid4().hex}.pending"
    previous = baseline.parent / f".{baseline.name}.{uuid.uuid4().hex}.previous"
    pending.mkdir(parents=True, exist_ok=False)
    copied: dict[str, str] = {}
    try:
        for relative in [target.bundle_path, *target.dependency_paths]:
            if not relative or relative in copied:
                continue
            source = ensure_within_workspace(project.root, relative)
            if not source.is_file():
                raise FileNotFoundError(f"模板依赖不存在：{relative}")
            clean = relative.removeprefix(TEMPLATE_ROOT + "/").removeprefix("Imported/")
            destination = pending.joinpath(*PurePosixPath(clean).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied[relative] = sha256_file(destination)
            try:
                destination.chmod(stat.S_IREAD)
            except OSError:
                pass
        (pending / "snapshot.json").write_text(
            json.dumps(
                {
                    "template_source_sha256": project.template_source.source_sha256,
                    "target_id": target.target_id,
                    "files": copied,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        baseline.parent.mkdir(parents=True, exist_ok=True)
        if baseline.exists():
            os.replace(baseline, previous)
        try:
            os.replace(pending, baseline)
        except Exception:
            if previous.exists() and not baseline.exists():
                os.replace(previous, baseline)
            raise
        shutil.rmtree(previous, ignore_errors=True)
        return baseline
    except Exception:
        shutil.rmtree(pending, ignore_errors=True)
        raise


def register_template_output(
    project: ModProject,
    target: TemplateBundleContract,
    output_bundle: str | Path,
    *,
    preview_report: str | Path = "",
    build_report: str | Path = "",
    verified: bool = False,
) -> str:
    output = Path(output_bundle).resolve()
    try:
        relative = output.relative_to(project.root).as_posix()
    except ValueError as exc:
        raise ValueError("模板构建产物必须位于项目工作区。") from exc
    if not output.is_file():
        raise FileNotFoundError(f"模板构建产物不存在：{output}")
    target.artifact.output_bundle = normalize_relative_path(relative, allow_empty=False)
    target.artifact.preview_report = (
        Path(preview_report).resolve().relative_to(project.root).as_posix()
        if preview_report
        else ""
    )
    target.artifact.build_report = (
        Path(build_report).resolve().relative_to(project.root).as_posix()
        if build_report
        else ""
    )
    target.artifact.verified = bool(verified)
    archive_name = "abdata/" + safe_template_bundle_name(target)
    outputs = dict(project.build_options.get("bundle_outputs") or {})
    outputs[archive_name] = relative
    project.build_options["bundle_outputs"] = outputs
    for entry in project.list_entries:
        if (
            not entry.main_data
            or entry.main_data.casefold() == target.main_data.casefold()
        ):
            entry.main_ab = archive_name.removeprefix("abdata/")
            entry.main_data = target.main_data
    target.artifact.input_fingerprint = template_target_fingerprint(project, target)
    target.artifact.input_stat_fingerprint = template_target_stat_fingerprint(
        project, target
    )
    save_mod_project(project)
    return archive_name


def verify_template_output(
    project: ModProject,
    target: TemplateBundleContract,
    *,
    result: dict[str, Any] | None = None,
) -> list[Any]:
    diagnostics: list[Any] = []
    try:
        output = ensure_within_workspace(project.root, target.artifact.output_bundle)
    except ValueError as exc:
        return [
            _template_diagnostic(
                "error",
                "template_output_path",
                str(exc),
                step="template_build",
                target_id=target.target_id,
            )
        ]
    if not output.is_file():
        return [
            _template_diagnostic(
                "error",
                "template_output_missing",
                "模板构建产物不存在。",
                step="template_build",
                target_id=target.target_id,
            )
        ]
    payload = dict(result or {})
    if payload and not payload.get("ok", False):
        diagnostics.extend(
            _template_diagnostic(
                "error",
                "template_verify",
                str(message),
                step="template_build",
                target_id=target.target_id,
            )
            for message in payload.get("errors", ["Unity 独立回读失败。"])
        )
    verification = dict(payload.get("template") or payload.get("rebuild") or {})
    reported_main = str(verification.get("mainData") or target.main_data)
    if reported_main.casefold() != target.main_data.casefold():
        diagnostics.append(
            _template_diagnostic(
                "error",
                "template_main_data_mismatch",
                f"回读 MainData 不一致：{reported_main}",
                step="template_build",
                target_id=target.target_id,
            )
        )
    if not diagnostics:
        target.artifact.verified = True
        target.artifact.input_fingerprint = template_target_fingerprint(project, target)
        target.artifact.input_stat_fingerprint = template_target_stat_fingerprint(
            project, target
        )
        save_mod_project(project)
    return diagnostics
