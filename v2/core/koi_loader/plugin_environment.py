"""Conservative component ownership analysis for an installed BepInEx environment."""

from __future__ import annotations

import hashlib
import fnmatch
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Iterable, Mapping

from core.update_checker import compare_versions

from .plugin_manager import PluginFileRecord, PluginScanResult, scan_plugins
from .plugin_package import PluginPackageError, validate_plugin_target_path


_PLUGIN_EXTENSIONS = (".dll", ".dl_", ".dll.disabled")
_MUTABLE_PARTS = {"userprefs", "cache", "caches", "temp", "tmp"}
_MUTABLE_SUFFIXES = {".cfg", ".log", ".bak", ".tmp"}


@dataclass(frozen=True)
class PluginEnvironmentFile:
    path: str
    size: int
    sha256: str
    role: str
    mutable: bool = False


@dataclass(frozen=True)
class PluginEnvironmentDependency:
    guid: str
    kind: str = "hard"
    minimum_version: str = ""


@dataclass
class PluginEnvironmentComponent:
    component_id: str
    name: str
    kind: str
    confidence: str
    authors: list[str] = field(default_factory=list)
    descriptions: list[str] = field(default_factory=list)
    websites: list[str] = field(default_factory=list)
    entrypoints: list[str] = field(default_factory=list)
    guids: list[str] = field(default_factory=list)
    guid_versions: dict[str, str] = field(default_factory=dict)
    files: list[PluginEnvironmentFile] = field(default_factory=list)
    dependencies: list[PluginEnvironmentDependency] = field(default_factory=list)
    processes: list[str] = field(default_factory=list)
    dependency_components: list[str] = field(default_factory=list)
    unresolved_assembly_references: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class PluginEnvironmentReport:
    schema: int
    game: str
    bepinex_path: str
    components: list[PluginEnvironmentComponent]
    unassigned_files: list[PluginEnvironmentFile]
    excluded_mutable_files: list[PluginEnvironmentFile]
    optional_content_files: list[PluginEnvironmentFile]
    quarantined_files: list[PluginEnvironmentFile]
    parse_warnings: list[str]

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def build_plugin_environment_report(
    game: str,
    config: Mapping[str, object],
    *,
    attachment_overrides: Mapping[str, Iterable[str]] | None = None,
    optional_content_patterns: Iterable[str] = (),
) -> PluginEnvironmentReport:
    return analyze_plugin_environment(
        scan_plugins(game, config),
        attachment_overrides=attachment_overrides,
        optional_content_patterns=optional_content_patterns,
    )


def analyze_plugin_environment(
    scan: PluginScanResult,
    *,
    attachment_overrides: Mapping[str, Iterable[str]] | None = None,
    optional_content_patterns: Iterable[str] = (),
) -> PluginEnvironmentReport:
    bepinex = Path(scan.bepinex_path).resolve(strict=False)
    files, excluded, quarantined = _environment_files(bepinex)
    optional_patterns = tuple(str(value).casefold() for value in optional_content_patterns)
    optional = [
        item for item in files
        if any(fnmatch.fnmatch(item.path.casefold(), pattern) for pattern in optional_patterns)
    ]
    optional_paths = {item.path.casefold() for item in optional}
    files = [item for item in files if item.path.casefold() not in optional_paths]
    entry_records = [
        record for record in scan.records
        if (record.declarations or record.kind == "patcher")
        and _normalized_record_path(record).casefold() not in optional_paths
    ]
    entry_records, duplicate_paths = _select_unique_guid_records(entry_records)
    if duplicate_paths:
        retained_files: list[PluginEnvironmentFile] = []
        for item in files:
            if item.path.casefold() in duplicate_paths:
                quarantined.append(PluginEnvironmentFile(
                    item.path, item.size, item.sha256, "duplicate_guid", False,
                ))
            else:
                retained_files.append(item)
        files = retained_files
    file_by_path = {item.path.casefold(): item for item in files}
    record_by_path = {
        _normalized_record_path(record).casefold(): record
        for record in scan.records
        if _normalized_record_path(record).casefold() in file_by_path
    }
    entry_by_path = {
        _normalized_record_path(record).casefold(): record
        for record in entry_records
    }
    top_groups: dict[str, list[PluginFileRecord]] = {}
    root_records: list[PluginFileRecord] = []
    for record in entry_records:
        path = PurePosixPath(_normalized_record_path(record))
        if len(path.parts) >= 3:
            top_groups.setdefault("/".join(path.parts[:2]).casefold(), []).append(record)
        else:
            root_records.append(record)

    components: list[PluginEnvironmentComponent] = []
    claimed: dict[str, set[str]] = {}
    record_component: dict[str, str] = {}

    for group, records in sorted(top_groups.items()):
        folder_files = [item for item in files if item.path.casefold().startswith(group + "/")]
        if len(records) == 1:
            record = records[0]
            component = _component_from_records(
                records,
                kind="complete_folder" if len(folder_files) > 1 else "standalone",
                confidence="high",
                component_hint=record.primary_guid or record.assembly_name or record.file_name,
                files=folder_files,
            )
        else:
            component = _component_from_records(
                records,
                kind="suite",
                confidence="high",
                component_hint=group.replace("/", "."),
                files=folder_files,
            )
            component.notes.append(
                "该目录包含多个插件入口和共享文件，应作为经过审核的组件套件处理，不能按单 DLL 拆分。"
            )
        components.append(component)
        _claim(component, claimed)
        for record in records:
            record_component[_normalized_record_path(record).casefold()] = component.component_id

    for record in sorted(root_records, key=lambda value: _normalized_record_path(value).casefold()):
        record_path = _normalized_record_path(record)
        selected = [file_by_path[record_path.casefold()]] if record_path.casefold() in file_by_path else []
        section, stem = _root_section_and_stem(record_path)
        attachment_prefix = f"{section}/{stem}/".casefold()
        normalized_stem = _attachment_name_key(stem)
        attachments = [
            item for item in files
            if item.path.casefold().startswith(attachment_prefix)
            or _root_attachment_matches(item.path, section, stem, normalized_stem)
        ]
        selected.extend(item for item in attachments if item.path.casefold() not in {value.path.casefold() for value in selected})
        component = _component_from_records(
            [record],
            kind="root_with_assets" if attachments else "standalone",
            confidence="high" if attachments else "medium",
            component_hint=record.primary_guid or record.assembly_name or record.file_name,
            files=selected,
        )
        if attachments:
            component.notes.append("已按入口 DLL 同名目录收录附属运行库和资源。")
        components.append(component)
        _claim(component, claimed)
        record_component[record_path.casefold()] = component.component_id

    _apply_attachment_overrides(components, files, claimed, attachment_overrides or {})
    retained: list[PluginEnvironmentComponent] = []
    removed_component_ids: set[str] = set()
    for component in components:
        merged_elsewhere = bool(
            not component.guids
            and component.files
            and all(
                any(owner != component.component_id for owner in claimed.get(item.path.casefold(), set()))
                for item in component.files
            )
        )
        if merged_elsewhere:
            removed_component_ids.add(component.component_id)
        else:
            retained.append(component)
    components = retained
    if removed_component_ids:
        for owners in claimed.values():
            owners.difference_update(removed_component_ids)
    for component in components:
        for item in component.files:
            if item.path.casefold() in record_by_path:
                record_component.setdefault(item.path.casefold(), component.component_id)

    assembly_records = {
        record.assembly_name.casefold(): record
        for record in scan.records
        if record.assembly_name and _normalized_record_path(record).casefold() in file_by_path
    }
    framework_assemblies = _framework_assembly_names(scan.records)
    for component in components:
        dependencies: set[str] = set()
        unresolved: set[str] = set()
        pending = [record_by_path[path.casefold()] for path in component.entrypoints if path.casefold() in record_by_path]
        visited: set[str] = set()
        while pending:
            record = pending.pop()
            record_key = _normalized_record_path(record).casefold()
            if record_key in visited:
                continue
            visited.add(record_key)
            for reference in record.assembly_references:
                assembly_name = reference.split(",", 1)[0].strip()
                key = assembly_name.casefold()
                provider = assembly_records.get(key)
                if provider is None:
                    if key and key not in framework_assemblies:
                        unresolved.add(assembly_name)
                    continue
                provider_path = _normalized_record_path(provider).casefold()
                provider_component = record_component.get(provider_path)
                if provider_component and provider_component != component.component_id:
                    dependencies.add(provider_component)
                    continue
                if provider_component == component.component_id:
                    pending.append(provider)
                    continue
                file = file_by_path.get(provider_path)
                if file is not None:
                    component.files.append(file)
                    claimed.setdefault(provider_path, set()).add(component.component_id)
                    pending.append(provider)
        component.files = _deduplicate_files(component.files)
        component.dependency_components = sorted(dependencies)
        component.unresolved_assembly_references = sorted(unresolved, key=str.casefold)

    components = _merge_overlapping_components(components)

    unassigned = [
        item for item in files
        if item.path.casefold() not in claimed
    ]
    additional_optional = [
        item for item in unassigned
        if any(fnmatch.fnmatch(item.path.casefold(), pattern) for pattern in optional_patterns)
    ]
    optional = _deduplicate_files([*optional, *additional_optional])
    optional_paths.update(item.path.casefold() for item in additional_optional)
    unassigned = [item for item in unassigned if item.path.casefold() not in optional_paths]
    for item in unassigned:
        if item.path.casefold() in entry_by_path:
            raise RuntimeError(f"插件入口未归属组件：{item.path}")
    components.sort(key=lambda item: (item.kind != "suite", item.name.casefold(), item.component_id))
    return PluginEnvironmentReport(
        schema=1,
        game=scan.game,
        bepinex_path=str(bepinex),
        components=components,
        unassigned_files=sorted(unassigned, key=lambda item: item.path.casefold()),
        excluded_mutable_files=sorted(excluded, key=lambda item: item.path.casefold()),
        optional_content_files=sorted(optional, key=lambda item: item.path.casefold()),
        quarantined_files=sorted(quarantined, key=lambda item: item.path.casefold()),
        parse_warnings=[*scan.warnings, *scan.errors],
    )


def _environment_files(
    bepinex: Path,
) -> tuple[list[PluginEnvironmentFile], list[PluginEnvironmentFile], list[PluginEnvironmentFile]]:
    files: list[PluginEnvironmentFile] = []
    excluded: list[PluginEnvironmentFile] = []
    quarantined: list[PluginEnvironmentFile] = []
    for section in ("plugins", "patchers"):
        root = bepinex / section
        if not root.is_dir():
            continue
        for path in sorted((value for value in root.rglob("*") if value.is_file()), key=lambda value: str(value).casefold()):
            relative = path.relative_to(bepinex).as_posix()
            if re.search(r"\.dll[^./\\]+$", path.name, re.IGNORECASE):
                quarantined.append(
                    PluginEnvironmentFile(relative, path.stat().st_size, _sha256(path), "quarantine", False)
                )
                continue
            try:
                validate_plugin_target_path(f"BepInEx/{relative}")
            except PluginPackageError:
                mutable = _is_mutable(relative)
                item = PluginEnvironmentFile(relative, path.stat().st_size, _sha256(path), _file_role(path), mutable)
                if mutable:
                    excluded.append(item)
                    continue
                raise
            item = PluginEnvironmentFile(relative, path.stat().st_size, _sha256(path), _file_role(path), _is_mutable(relative))
            if item.mutable:
                excluded.append(item)
            else:
                files.append(item)
    return files, excluded, quarantined


def _component_from_records(
    records: Iterable[PluginFileRecord],
    *,
    kind: str,
    confidence: str,
    component_hint: str,
    files: Iterable[PluginEnvironmentFile],
) -> PluginEnvironmentComponent:
    records = list(records)
    guids: set[str] = set()
    versions: dict[str, str] = {}
    dependencies: dict[tuple[str, str, str], PluginEnvironmentDependency] = {}
    processes: set[str] = set()
    authors = sorted({record.author.strip() for record in records if record.author.strip()}, key=str.casefold)
    descriptions = sorted({record.description.strip() for record in records if record.description.strip()}, key=str.casefold)
    websites: set[str] = set()
    for record in records:
        for declaration in record.declarations:
            if not declaration.guid.strip():
                continue
            guids.add(declaration.guid.strip())
            versions[declaration.guid.strip()] = declaration.version.strip()
            if declaration.website.strip():
                websites.add(declaration.website.strip())
            processes.update(value.strip().casefold() for value in declaration.processes if value.strip())
            for dependency in declaration.dependencies:
                dependency_guid = dependency.guid.strip()
                if not dependency_guid:
                    continue
                dependency_kind = dependency.kind.strip().casefold() or "hard"
                minimum = dependency.minimum_version.strip()
                key = (dependency_guid.casefold(), dependency_kind, minimum)
                dependencies[key] = PluginEnvironmentDependency(dependency_guid, dependency_kind, minimum)
    internal_guids = {value.casefold() for value in guids}
    names = [record.primary_name for record in records if record.primary_name]
    hint = _slug(component_hint)
    return PluginEnvironmentComponent(
        component_id=hint,
        name=names[0] if len(names) == 1 else PurePosixPath(_normalized_record_path(records[0])).parts[1],
        kind=kind,
        confidence=confidence,
        authors=authors,
        descriptions=descriptions,
        websites=sorted(websites, key=str.casefold),
        entrypoints=sorted({_normalized_record_path(record) for record in records}, key=str.casefold),
        guids=sorted(guids, key=str.casefold),
        guid_versions=dict(sorted(versions.items(), key=lambda item: item[0].casefold())),
        files=_deduplicate_files(files),
        dependencies=sorted(
            (value for value in dependencies.values() if value.guid.casefold() not in internal_guids),
            key=lambda value: (value.guid.casefold(), value.kind, value.minimum_version),
        ),
        processes=sorted(processes),
    )


def _claim(component: PluginEnvironmentComponent, claimed: dict[str, set[str]]) -> None:
    for item in component.files:
        claimed.setdefault(item.path.casefold(), set()).add(component.component_id)


def _normalized_record_path(record: PluginFileRecord) -> str:
    return str(record.relative_path or record.file_name).replace("\\", "/").strip("/")


def _root_section_and_stem(relative: str) -> tuple[str, str]:
    path = PurePosixPath(relative)
    section = path.parts[0]
    name = path.name
    lowered = name.casefold()
    for suffix in _PLUGIN_EXTENSIONS:
        if lowered.endswith(suffix):
            return section, name[: -len(suffix)]
    return section, path.stem


def _root_attachment_matches(path_text: str, section: str, stem: str, normalized_stem: str) -> bool:
    path = PurePosixPath(path_text)
    if not path.parts or path.parts[0].casefold() != section.casefold():
        return False
    if len(path.parts) == 2 and not path.name.casefold().endswith(_PLUGIN_EXTENSIONS):
        sidecar_key = _attachment_name_key(path.stem)
        if sidecar_key == normalized_stem or sidecar_key.startswith(normalized_stem):
            return True
    if len(path.parts) < 3:
        return False
    return _attachment_name_key(path.parts[1]) == normalized_stem


def _attachment_name_key(value: str) -> str:
    text = str(value or "").casefold()
    text = re.sub(r"^(?:kks?|koikatsu(?:sunshine)?)[._ -]+", "", text)
    return re.sub(r"[^a-z0-9]+", "", text)


def _apply_attachment_overrides(
    components: list[PluginEnvironmentComponent],
    files: list[PluginEnvironmentFile],
    claimed: dict[str, set[str]],
    overrides: Mapping[str, Iterable[str]],
) -> None:
    for owner, patterns in overrides.items():
        owner_key = str(owner).strip().casefold()
        component = next((
            item for item in components
            if item.component_id.casefold() == owner_key
            or owner_key in {guid.casefold() for guid in item.guids}
        ), None)
        if component is None:
            raise RuntimeError(f"组件附件规则找不到所有者：{owner}")
        matched = [
            item for item in files
            if any(fnmatch.fnmatch(item.path.casefold(), str(pattern).casefold()) for pattern in patterns)
        ]
        if not matched:
            raise RuntimeError(f"组件附件规则没有匹配文件：{owner}")
        component.files = _deduplicate_files([*component.files, *matched])
        component.notes.append("已应用管理员审核的附属文件规则。")
        _claim(component, claimed)


def _file_role(path: Path) -> str:
    lower = path.name.casefold()
    if lower.endswith(_PLUGIN_EXTENSIONS):
        return "assembly"
    if path.suffix.casefold() in {".exe", ".dll", ".so", ".dylib"}:
        return "runtime"
    return "resource"


def _is_mutable(relative: str) -> bool:
    path = PurePosixPath(relative)
    return bool(
        {part.casefold() for part in path.parts} & _MUTABLE_PARTS
        or path.suffix.casefold() in _MUTABLE_SUFFIXES
    )


def _framework_assembly_names(records: Iterable[PluginFileRecord]) -> set[str]:
    local = {record.assembly_name.casefold() for record in records if record.assembly_name}
    common = {
        "mscorlib", "netstandard", "system", "system.core", "system.data", "system.xml",
        "unityengine", "unityengine.coremodule", "unityengine.uimodule", "unityengine.imguimodule",
        "bepinex", "0harmony", "mono.cecil",
    }
    return common - local


def _select_unique_guid_records(
    records: list[PluginFileRecord],
) -> tuple[list[PluginFileRecord], set[str]]:
    by_guid: dict[str, list[PluginFileRecord]] = {}
    for record in records:
        for declaration in record.declarations:
            if declaration.guid.strip():
                by_guid.setdefault(declaration.guid.strip().casefold(), []).append(record)
    winner_ids: set[int] = set()
    duplicated_record_ids: set[int] = set()
    for values in by_guid.values():
        unique = list({id(value): value for value in values}.values())
        if len(unique) == 1:
            winner_ids.add(id(unique[0]))
            continue
        winner = unique[0]
        for candidate in unique[1:]:
            if _prefer_duplicate_record(candidate, winner):
                winner = candidate
        winner_ids.add(id(winner))
        duplicated_record_ids.update(id(value) for value in unique)
    retained: list[PluginFileRecord] = []
    quarantined: set[str] = set()
    for record in records:
        record_id = id(record)
        if record_id not in duplicated_record_ids or record_id in winner_ids or not record.declarations:
            retained.append(record)
        else:
            quarantined.add(_normalized_record_path(record).casefold())
    return retained, quarantined


def _prefer_duplicate_record(candidate: PluginFileRecord, current: PluginFileRecord) -> bool:
    if candidate.enabled != current.enabled:
        return candidate.enabled
    compared = compare_versions(candidate.primary_version, current.primary_version)
    if compared is not None and compared != 0:
        return compared == 1
    candidate_path = _normalized_record_path(candidate)
    current_path = _normalized_record_path(current)
    return (len(PurePosixPath(candidate_path).parts), candidate_path.casefold()) < (
        len(PurePosixPath(current_path).parts), current_path.casefold(),
    )


def _deduplicate_files(files: Iterable[PluginEnvironmentFile]) -> list[PluginEnvironmentFile]:
    result: dict[str, PluginEnvironmentFile] = {}
    for item in files:
        result.setdefault(item.path.casefold(), item)
    return sorted(result.values(), key=lambda item: item.path.casefold())


def _merge_overlapping_components(
    components: list[PluginEnvironmentComponent],
) -> list[PluginEnvironmentComponent]:
    """Merge components that would otherwise claim the same runtime file.

    A shared, dynamically loaded helper DLL cannot safely be owned by two independently
    switchable packages. Treat the connected ownership group as one suite instead.
    """
    groups: list[list[PluginEnvironmentComponent]] = []
    for component in components:
        paths = {item.path.casefold() for item in component.files}
        touching = [group for group in groups if any(
            paths & {item.path.casefold() for member in group for item in member.files}
        )]
        if not touching:
            groups.append([component])
            continue
        merged = [component]
        for group in touching:
            merged.extend(group)
            groups.remove(group)
        groups.append(merged)
    result: list[PluginEnvironmentComponent] = []
    for group in groups:
        if len(group) == 1:
            result.append(group[0])
            continue
        guids = sorted({guid for item in group for guid in item.guids}, key=str.casefold)
        internal = {value.casefold() for value in guids}
        dependencies = {
            (value.guid.casefold(), value.kind, value.minimum_version): value
            for item in group
            for value in item.dependencies
            if value.guid.casefold() not in internal
        }
        group_ids = sorted((item.component_id for item in group), key=str.casefold)
        result.append(PluginEnvironmentComponent(
            component_id=_slug("suite." + "+".join(group_ids)),
            name=" + ".join(item.name for item in sorted(group, key=lambda value: value.name.casefold())),
            kind="suite",
            confidence="high",
            authors=sorted({value for item in group for value in item.authors}, key=str.casefold),
            descriptions=sorted({value for item in group for value in item.descriptions}, key=str.casefold),
            websites=sorted({value for item in group for value in item.websites}, key=str.casefold),
            entrypoints=sorted({value for item in group for value in item.entrypoints}, key=str.casefold),
            guids=guids,
            guid_versions=dict(sorted({
                key: value for item in group for key, value in item.guid_versions.items()
            }.items(), key=lambda item: item[0].casefold())),
            files=_deduplicate_files(value for item in group for value in item.files),
            dependencies=sorted(dependencies.values(), key=lambda value: (value.guid.casefold(), value.kind, value.minimum_version)),
            processes=sorted({value for item in group for value in item.processes}),
            dependency_components=sorted({
                value for item in group for value in item.dependency_components if value not in group_ids
            }),
            unresolved_assembly_references=sorted({
                value for item in group for value in item.unresolved_assembly_references
            }, key=str.casefold),
            notes=[
                "多个插件共用同一运行文件，已合并为不可拆分套件，避免版本切换时相互覆盖。",
                *(note for item in group for note in item.notes),
            ],
        ))
    return result


def _slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9._+-]+", "-", str(value or "").strip().casefold()).strip("-.")
    return (text or "plugin-component")[:160]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


__all__ = [
    "PluginEnvironmentComponent",
    "PluginEnvironmentDependency",
    "PluginEnvironmentFile",
    "PluginEnvironmentReport",
    "analyze_plugin_environment",
    "build_plugin_environment_report",
]
