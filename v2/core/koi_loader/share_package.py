from __future__ import annotations


from app.i18n import tr
import hashlib
import json
import shutil
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, List, Mapping, Tuple

from .dependency_analysis import _scan_with_global_index, analyze_card_mod_dependencies, dependency_resolution_note
from .g_pack_baseline import GuidBaseline, GuidBaselineHit, load_guid_baseline, normalize_guid
from .models import DependencyCheckResult, ModRequirement, ZipmodInfo
from .zipmod_cache import lookup_zipmod_info


@dataclass
class SharePackageResult:
    package_path: str
    card_path: str
    game: str
    card_paths: List[str] = field(default_factory=list)
    included_mods: List[str] = field(default_factory=list)
    excluded_baseline_guids: List[str] = field(default_factory=list)
    excluded_reconcile_guids: List[str] = field(default_factory=list)
    skipped_mods: List[str] = field(default_factory=list)
    missing_guids: List[str] = field(default_factory=list)
    collision_renamed: int = 0
    collision_skipped_same_size: int = 0
    collision_skipped_same_hash: int = 0
    collision_hash_errors: int = 0
    report_text: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _safe_name(name: str) -> str:
    bad = '<>:"/\\|?*\0'
    out = ''.join('_' if ch in bad else ch for ch in name).strip()
    return out or 'card'


def _file_match_key(path: str | Path) -> str:
    try:
        return str(Path(path).resolve()).lower()
    except Exception:
        return str(path or "").strip().lower()


def _unique_arcname(base: str, used: set[str]) -> str:
    base_path = Path(base)
    stem, suffix = base_path.stem, base_path.suffix
    candidate = base
    index = 1
    while candidate.lower() in used:
        candidate = str(base_path.with_name(f"{stem}_{index}{suffix}"))
        index += 1
    used.add(candidate.lower())
    return candidate


def _normalize_package_layout(package_layout: str) -> str:
    value = str(package_layout or "").strip().lower()
    if value in {"centralized", "organized_categories"}:
        return value
    return "grouped"


def _organized_card_type(meta: Mapping[str, object] | None) -> str:
    raw = str((meta or {}).get("organize_file_type") or (meta or {}).get("file_type") or "").strip().lower()
    if raw == "scene":
        return "scene"
    if raw in {"coordinate", "clothes"}:
        return "coordinate"
    return "character"


def _organized_card_subdir(meta: Mapping[str, object] | None) -> str:
    card_type = _organized_card_type(meta)
    if card_type == "scene":
        if bool((meta or {}).get("organize_scene_by_timeline", False)):
            scene_mode = (  # i18n: ignore - stable generated folder names.
                "动态"
                if bool((meta or {}).get("scene_timeline_present", False))
                else "动态姿势"
                if str((meta or {}).get("scene_timeline_classification") or "") == "dynamic_pose"
                else "静态"
            )
            return f"场景卡/{scene_mode}"  # i18n: ignore - stable generated folder names.
        author = _safe_name(str((meta or {}).get("scene_author") or tr("report.organized_card_subdir.text_9c5bde2a9e"))).strip() or tr("report.organized_card_subdir.text_9c5bde2a9e")
        return tr("report.organized_card_subdir.text_6c01e11937", value1=author)
    if card_type == "coordinate":
        return tr("report.organized_card_subdir.text_65bef0dc74")
    return tr("report.organized_card_subdir.text_5faece5e08")


def _card_archive_path(card: Path, card_folder: str, package_layout: str, meta: Mapping[str, object] | None = None) -> str:
    if package_layout == "centralized":
        return f"cards/{card.name}"
    if package_layout == "organized_categories":
        return f"{_organized_card_subdir(meta)}/{card.name}"
    return f"{card_folder}/card/{card.name}"


def _mod_archive_path(src: Path, card_folder: str, package_layout: str) -> str:
    if package_layout == "centralized":
        return f"mods/{src.name}"
    if package_layout == "organized_categories":
        return f"Mods/{src.name}"
    return f"{card_folder}/mods/{src.name}"


class _ShareOutputWriter:
    def __init__(self, output: Path, *, as_folder: bool, strict_duplicate_check: bool = False):
        self.output = Path(output)
        self.as_folder = bool(as_folder)
        self.strict_duplicate_check = bool(strict_duplicate_check)
        self._zip: zipfile.ZipFile | None = None
        self.collision_stats = {
            "renamed": 0,
            "skipped_same_size": 0,
            "skipped_same_hash": 0,
            "hash_errors": 0,
        }

    def __enter__(self):
        if self.as_folder:
            self.output.mkdir(parents=True, exist_ok=True)
        else:
            self._zip = zipfile.ZipFile(self.output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._zip is not None:
            self._zip.close()
        return False

    def _file_sha256(self, path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(chunk_size), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _unique_collision_target(self, target: Path) -> Path:
        index = 2
        candidate = target
        while candidate.exists():
            candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
            index += 1
        return candidate

    def _resolve_folder_target(self, source: Path, target: Path) -> tuple[Path | None, str]:
        if not target.exists():
            return target, "new"
        try:
            source_size = source.stat().st_size
            target_size = target.stat().st_size
        except Exception:
            return self._unique_collision_target(target), "renamed_stat_error"
        if source_size != target_size:
            return self._unique_collision_target(target), "renamed_size"
        if not self.strict_duplicate_check:
            return None, "skipped_same_size"
        try:
            if self._file_sha256(source) == self._file_sha256(target):
                return None, "skipped_same_hash"
        except Exception:
            return self._unique_collision_target(target), "renamed_hash_error"
        return self._unique_collision_target(target), "renamed_hash"

    def _record_collision(self, status: str) -> None:
        if status.startswith("renamed_"):
            self.collision_stats["renamed"] += 1
        elif status == "skipped_same_hash":
            self.collision_stats["skipped_same_hash"] += 1
        elif status == "skipped_same_size":
            self.collision_stats["skipped_same_size"] += 1
        if status == "renamed_hash_error":
            self.collision_stats["hash_errors"] += 1

    def write_file(self, source: str | Path, archive_path: str) -> str:
        if self.as_folder:
            source_path = Path(source)
            requested_target = self.output / Path(str(archive_path).replace("\\", "/"))
            requested_target.parent.mkdir(parents=True, exist_ok=True)
            target, status = self._resolve_folder_target(source_path, requested_target)
            self._record_collision(status)
            if target is None:
                return Path(str(archive_path).replace("\\", "/")).as_posix()
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            return str(target.relative_to(self.output).as_posix())
        assert self._zip is not None
        self._zip.write(source, archive_path)
        return archive_path

    def write_text(self, archive_path: str, text: str) -> None:
        if self.as_folder:
            target = self.output / Path(str(archive_path).replace("\\", "/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            return
        assert self._zip is not None
        self._zip.writestr(archive_path, text)


def _apply_collision_stats(package: SharePackageResult, writer: _ShareOutputWriter) -> None:
    package.collision_renamed = int(writer.collision_stats.get("renamed", 0) or 0)
    package.collision_skipped_same_size = int(writer.collision_stats.get("skipped_same_size", 0) or 0)
    package.collision_skipped_same_hash = int(writer.collision_stats.get("skipped_same_hash", 0) or 0)
    package.collision_hash_errors = int(writer.collision_stats.get("hash_errors", 0) or 0)


def _collision_report_lines(package: SharePackageResult) -> list[str]:
    if not any((
        package.collision_renamed,
        package.collision_skipped_same_size,
        package.collision_skipped_same_hash,
        package.collision_hash_errors,
    )):
        return []
    lines = [
        tr("report.collision_report_lines.text_ca20b510f5"),
        tr("report.collision_report_lines.text_d995f55280", value1=package.collision_renamed),
        tr("report.collision_report_lines.text_d5ead33d62", value1=package.collision_skipped_same_size),
        tr("report.collision_report_lines.text_4e7db7a4f9", value1=package.collision_skipped_same_hash),
    ]
    if package.collision_hash_errors:
        lines.append(tr("report.collision_report_lines.text_60cbcd89ba", value1=package.collision_hash_errors))
    return lines


ProgressCallback = Callable[[int, int, str], bool]


def _emit_progress(callback: ProgressCallback | None, current: int, total: int, message: str) -> None:
    if callback is not None and callback(current, total, message) is False:
        raise RuntimeError(tr("report.emit_progress.text_83db8cb663"))


def _zipmod_path_for_req(req: ModRequirement, report: DependencyCheckResult, include_installed: bool, include_repository: bool) -> Tuple[Path | None, str]:
    resolution = report.resolution_for(req.guid)
    if resolution is not None:
        if include_installed and resolution.status == "installed" and resolution.path:
            return Path(resolution.path), "installed"
        if include_repository and resolution.status == "available" and resolution.path:
            return Path(resolution.path), "repository"
    if include_installed:
        info, _matched_guid = lookup_zipmod_info(report.game_index, req.guid)
        if info is not None:
            return Path(info.path), "installed"
    if include_repository:
        info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
        if info is not None:
            return Path(info.path), "repository"
    return None, "missing"


def _baseline_hit_manifest(req: ModRequirement, hit: GuidBaselineHit) -> dict[str, object]:
    return {
        "guid": req.guid,
        "status": "excluded_g_pack",
        "baseline": tr("report.baseline_hit_manifest.text_e6f0d7b85d"),
        "matched_guid": hit.matched_guid,
        "primary_guid": hit.primary_guid,
        "match_method": hit.match_method,
        "file_name": hit.file_name,
        "name": hit.name,
        "version": hit.version,
        "relative_path": hit.relative_path,
    }


def _baseline_report_text(baseline: GuidBaseline | None, hits: list[tuple[ModRequirement, GuidBaselineHit]]) -> str:
    if not baseline or not hits:
        return ""
    lines = [
        "",
        tr("report.baseline_report_text.text_5f87930954"),
        tr("report.baseline_report_text.text_445bf7b70f", value1=baseline.name, value2=' ' + baseline.version if baseline.version else ''),
        tr("report.baseline_report_text.text_348659a312", value1=len(hits)),
    ]
    for req, hit in hits:
        detail = hit.file_name or hit.name or "-"
        if hit.primary_guid and hit.primary_guid != hit.matched_guid:
            lines.append(tr("report.baseline_report_text.text_331e7ee29f", value1=req.guid, value2=hit.matched_guid, value3=hit.primary_guid, value4=detail))
        elif hit.matched_guid and hit.matched_guid != normalize_guid(req.guid):
            lines.append(tr("report.baseline_report_text.text_a018ee3499", value1=req.guid, value2=hit.matched_guid, value3=detail))
        else:
            lines.append(f"- {req.guid} | {detail}")
    return "\n".join(lines)


def _share_readme_text(
    *,
    baseline: GuidBaseline | None,
    card_count: int,
    included_mod_count: int,
    excluded_count: int,
    missing_count: int,
) -> str:
    lines = [
        tr("report.share_readme_text.text_353c7b17a1"),
        "=" * 32,
        "",
        tr("report.share_readme_text.text_c5d19853c3"),
        tr("report.share_readme_text.text_7db97eaf5d"),
        tr("report.share_readme_text.text_f7ee387bb7"),
        tr("report.share_readme_text.text_c4892bd416"),
        "",
        tr("report.share_readme_text.text_cb98d16457", value1=card_count),
        tr("report.share_readme_text.text_6dbf21d021", value1=included_mod_count),
        tr("report.share_readme_text.text_923454881d", value1=missing_count),
    ]
    if baseline:
        name = baseline.name or tr("report.baseline_hit_manifest.text_e6f0d7b85d")
        version = f" {baseline.version}" if baseline.version else ""
        lines.extend([
            tr("report.share_package_summary.text_df1a9d3699", value1=excluded_count),
            "",
            tr("report.share_readme_text.text_16ec182f5f", value1=name, value2=version),
            tr("report.share_readme_text.text_a275394ab1"),
            tr("report.share_readme_text.text_ad52547a63"),
        ])
    else:
        lines.append(tr("report.share_readme_text.text_068277fea4"))
    lines.extend([
        "",
        tr("report.share_readme_text.text_942a660032"),
        tr("report.share_readme_text.text_f216fd3b72"),
        "",
    ])
    return "\n".join(lines)


def _share_readme_text_for_output(
    *,
    baseline: GuidBaseline | None,
    package_layout: str,
    output_as_folder: bool,
    card_count: int,
    included_mod_count: int,
    excluded_count: int,
    missing_count: int,
) -> str:
    lines = [
        tr("report.share_readme_text.text_353c7b17a1"),
        "=" * 32,
        "",
        tr("report.share_readme_text.text_c5d19853c3"),
    ]
    if package_layout == "centralized":
        lines.extend([
            tr("report.share_readme_text_for_output.text_ded4dd0e82"),
            tr("report.share_readme_text.text_c4892bd416"),
        ])
    elif package_layout == "organized_categories":
        lines.extend([
            tr("report.share_readme_text_for_output.text_74ef761aec"),
            tr("report.share_readme_text_for_output.text_ff15e3a844"),
            tr("report.share_readme_text_for_output.text_7f38fb8c11"),
            tr("report.share_readme_text_for_output.text_891f0cd87b"),
        ])
    else:
        lines.extend([
            tr("report.share_readme_text.text_7db97eaf5d"),
            tr("report.share_readme_text.text_f7ee387bb7"),
            tr("report.share_readme_text.text_c4892bd416"),
        ])
    lines.extend([
        "",
        tr("report.share_readme_text_for_output.text_db795e5ce7", value1=tr("report.share_readme_text_for_output.text_fe51cfdcc1") if output_as_folder else tr("report.share_readme_text_for_output.text_21a041fbdb")),
        tr("report.share_readme_text.text_cb98d16457", value1=card_count),
        tr("report.share_readme_text.text_6dbf21d021", value1=included_mod_count),
        tr("report.share_readme_text.text_923454881d", value1=missing_count),
    ])
    if baseline:
        name = baseline.name or tr("report.baseline_hit_manifest.text_e6f0d7b85d")
        version = f" {baseline.version}" if baseline.version else ""
        lines.extend([
            tr("report.share_package_summary.text_df1a9d3699", value1=excluded_count),
            "",
            tr("report.share_readme_text.text_16ec182f5f", value1=name, value2=version),
            tr("report.share_readme_text_for_output.text_0648802dcd", value1='Mods/' if package_layout == 'organized_categories' else 'mods/'),
            tr("report.share_readme_text.text_ad52547a63"),
        ])
    else:
        lines.append(tr("report.share_readme_text.text_068277fea4"))
    lines.extend([
        "",
        tr("report.share_readme_text.text_942a660032"),
        tr("report.share_readme_text.text_f216fd3b72"),
        "",
    ])
    return "\n".join(lines)


def _card_metadata_lookup(card_metadata: Mapping[str, Mapping[str, object]] | None, card: Path) -> dict[str, object]:
    if not card_metadata:
        return {}
    key = _file_match_key(card)
    for candidate in (str(card), key, card.name):
        value = card_metadata.get(candidate) if hasattr(card_metadata, "get") else None
        if isinstance(value, Mapping):
            return dict(value)
    return {}


def dependency_report_text(report: DependencyCheckResult) -> str:
    lines: list[str] = [
        tr("report.dependency_report_text.text_63cf771c91"),
        "=" * 48,
        tr("report.character_smart_preview_report_to_text.text_fc889159aa", value1=report.card_path),
        tr("report.scene_dependency_report_to_text.text_6d9e4bca24", value1=report.game.upper()),
        tr("report.scene_dependency_report_to_text.text_cc91c48e01", value1=report.game_mods_path or '-'),
        tr("report.batch_report_to_text.text_e4b5ffb6e5", value1=report.repository_path or '-'),
        "",
        tr("report.dependency_report_text.text_0c3d206b75", value1=len(report.required)),
        tr("report.scene_dependency_report_to_text.text_abe0edbd95", value1=len(report.installed)),
        tr("report.scene_dependency_report_to_text.text_7ece682fd2", value1=len(report.missing)),
        tr("report.scene_dependency_report_to_text.text_b34292347a", value1=len(report.available)),
        tr("report.scene_dependency_report_to_text.text_f7e9b65141", value1=len(report.not_found)),
        "",
    ]
    if report.required:
        lines.append(tr("report.dependency_report_text.text_1552a15fcc"))
        for req in report.required:
            status = tr("report.dependency_report_text.text_df5ccaf092")
            name = ""
            rel = ""
            info, _matched_guid = lookup_zipmod_info(report.game_index, req.guid)
            if info is not None:
                status = tr("report.dependency_report_text.text_f0c90ae1ec")
                name, rel = info.name, info.relative_path
            else:
                info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
                if info is not None:
                    status = tr("report.dependency_report_text.text_f96090f71a")
                    name, rel = info.name, info.relative_path
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {req.guid} | {status} | {name or '-'} | {rel or '-'}{note_text}")
        lines.append("")
    if report.game_duplicates or report.repo_duplicates or report.game_bad_files or report.repo_bad_files or report.warnings:
        lines.append(tr("report.dependency_report_text.text_fd2455c3c0"))
        if report.game_duplicates:
            lines.append(tr("report.dependency_report_text.text_3863d902d3", value1=len(report.game_duplicates)))
        if report.repo_duplicates:
            lines.append(tr("report.dependency_report_text.text_3318e56b6b", value1=len(report.repo_duplicates)))
        if report.game_bad_files:
            lines.append(tr("report.dependency_report_text.text_46204a398d", value1=len(report.game_bad_files)))
        if report.repo_bad_files:
            lines.append(tr("report.dependency_report_text.text_d70baf20f1", value1=len(report.repo_bad_files)))
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def build_share_package(
    card_path: str | Path,
    output_path: str | Path,
    game_mods_path: str | Path,
    repository_path: str | Path = "",
    *,
    game: str = "kk",
    include_installed: bool = True,
    include_repository: bool = True,
    exclude_guid_baseline: bool = False,
    guid_baseline_path: str | Path = "",
    package_layout: str = "grouped",
    output_as_folder: bool = False,
    card_metadata: Mapping[str, Mapping[str, object]] | None = None,
    strict_duplicate_check: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> SharePackageResult:
    card = Path(card_path)
    if not card.is_file():
        raise FileNotFoundError(tr("report.build_share_package.text_cd77a295e4", value1=card))
    output = Path(output_path)
    package_layout = _normalize_package_layout(package_layout)
    if output_as_folder:
        output = output.with_suffix("") if output.suffix.lower() == ".zip" else output
    elif output.suffix.lower() != ".zip":
        output = output.with_suffix(".zip")
    output.parent.mkdir(parents=True, exist_ok=True)

    _emit_progress(progress_callback, 0, 3, tr("report.build_share_package.text_b94ef52148"))
    baseline = load_guid_baseline(guid_baseline_path) if exclude_guid_baseline and str(guid_baseline_path or "").strip() else None
    _emit_progress(progress_callback, 1, 3, tr("report.build_share_package.text_def1083879", value1=card.name))
    dep_report = analyze_card_mod_dependencies(
        card,
        game_mods_path if include_installed else "",
        repository_path if include_repository else "",
        game=game,
        collect_plugin_records=False,
    )
    baseline_hits: list[tuple[ModRequirement, GuidBaselineHit]] = []
    report_text = dependency_report_text(dep_report)
    package = SharePackageResult(
        package_path=str(output),
        card_path=str(card),
        game=game,
        report_text=report_text,
    )

    used: set[str] = set()
    meta = _card_metadata_lookup(card_metadata, card)
    manifest = {
        "format": "OnionProtocol Koi Share Package",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "game": game,
        "card_file": card.name,
        "include_installed": include_installed,
        "include_repository": include_repository,
        "exclude_guid_baseline": bool(baseline),
        "guid_baseline": {
            "name": baseline.name,
            "version": baseline.version,
            "path": baseline.path,
            "total_guids": baseline.total_guids,
            "total_aliases": baseline.total_aliases,
        } if baseline else None,
        "required_guids": [req.guid for req in dep_report.required],
        "missing_guids": [],
        "excluded_g_pack_guids": [],
        "mods": [],
    }

    with _ShareOutputWriter(output, as_folder=output_as_folder, strict_duplicate_check=strict_duplicate_check) as zf:
        _emit_progress(progress_callback, 2, 3, tr("report.build_share_package.text_20996ce3e5", value1=card.name))
        card_folder = _unique_arcname(_safe_name(card.stem), used)
        card_arc = _unique_arcname(_card_archive_path(card, card_folder, package_layout, meta), used)
        card_arc = zf.write_file(card, card_arc)
        manifest["card_folder"] = card_folder
        manifest["card_archive_path"] = card_arc
        share_info = {
            "schema": "onion.share_info.v1",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "layout": package_layout,
            "cards": [{
                "file_name": card.name,
                "archive_path": card_arc,
                "folder": card_folder,
                "game": str(meta.get("game") or game or ""),
                "gender": str(meta.get("gender") or ""),
            }],
        }
        for req in dep_report.required:
            hit = baseline.lookup(req.guid) if baseline else None
            if hit is not None:
                baseline_hits.append((req, hit))
                package.excluded_baseline_guids.append(req.guid)
                manifest["excluded_g_pack_guids"].append(req.guid)
                manifest["mods"].append(_baseline_hit_manifest(req, hit))
                continue
            src, source_label = _zipmod_path_for_req(req, dep_report, include_installed, include_repository)
            if src is None or not src.is_file():
                package.missing_guids.append(req.guid)
                manifest["missing_guids"].append(req.guid)
                manifest["mods"].append({"guid": req.guid, "status": "missing"})
                continue
            arc = _unique_arcname(_mod_archive_path(src, card_folder, package_layout), used)
            try:
                arc = zf.write_file(src, arc)
                package.included_mods.append(str(src))
                resolution = dep_report.resolution_for(req.guid)
                info = lookup_zipmod_info(dep_report.game_index, req.guid)[0] or lookup_zipmod_info(dep_report.repo_index, req.guid)[0]
                manifest["mods"].append({
                    "guid": req.guid,
                    "source": source_label,
                    "archive_path": arc,
                    "file_name": src.name,
                    "name": getattr(info, "name", "") if info else "",
                    "version": getattr(info, "version", "") if info else "",
                    "relative_path": getattr(info, "relative_path", "") if info else "",
                    "matched_guid": getattr(resolution, "matched_guid", "") if resolution else "",
                    "primary_guid": getattr(resolution, "primary_guid", "") if resolution else "",
                    "match_method": getattr(resolution, "match_method", "") if resolution else "",
                })
            except Exception as exc:
                package.skipped_mods.append(f"{src} | {exc}")
                manifest["mods"].append({"guid": req.guid, "status": "copy_failed", "error": str(exc)})
        if baseline_hits:
            report_text = f"{report_text}{_baseline_report_text(baseline, baseline_hits)}"
            package.report_text = report_text
        _apply_collision_stats(package, zf)
        collision_lines = _collision_report_lines(package)
        if collision_lines:
            package.report_text = f"{package.report_text}\n\n" + "\n".join(collision_lines)
        zf.write_text(
            "onion_share_info.json",
            json.dumps(share_info, ensure_ascii=False, indent=2),
        )
        zf.write_text(
            "README.txt",
            _share_readme_text_for_output(
                baseline=baseline,
                package_layout=package_layout,
                output_as_folder=output_as_folder,
                card_count=1,
                included_mod_count=len(package.included_mods),
                excluded_count=len(package.excluded_baseline_guids),
                missing_count=len(package.missing_guids),
            ),
        )
    _emit_progress(progress_callback, 3, 3, tr("report.build_share_package.text_c67e2c1d65"))
    return package



def build_multi_card_share_package(
    card_paths: Iterable[str | Path],
    output_path: str | Path,
    game_mods_paths: Mapping[str, str | Path] | None = None,
    repository_path: str | Path = "",
    *,
    card_games: Mapping[str, str] | None = None,
    include_installed: bool = True,
    include_repository: bool = True,
    exclude_guid_baseline: bool = False,
    guid_baseline_path: str | Path = "",
    package_layout: str = "grouped",
    output_as_folder: bool = False,
    card_metadata: Mapping[str, Mapping[str, object]] | None = None,
    include_only_guids: Iterable[str] | None = None,
    exclude_guids: Iterable[str] | None = None,
    strict_duplicate_check: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> SharePackageResult:
    cards: list[Path] = []
    seen_cards: set[str] = set()
    for raw in card_paths or []:
        card = Path(raw)
        key = _file_match_key(card)
        if not card.is_file():
            raise FileNotFoundError(tr("report.build_share_package.text_cd77a295e4", value1=card))
        if key in seen_cards:
            continue
        seen_cards.add(key)
        cards.append(card)
    if not cards:
        raise ValueError(tr("report.build_multi_card_share_package.text_e3f3d9125b"))

    output = Path(output_path)
    package_layout = _normalize_package_layout(package_layout)
    if output_as_folder:
        output = output.with_suffix("") if output.suffix.lower() == ".zip" else output
    elif output.suffix.lower() != ".zip":
        output = output.with_suffix(".zip")
    output.parent.mkdir(parents=True, exist_ok=True)

    game_mods_paths = game_mods_paths or {}
    card_games = card_games or {}
    include_only_guid_set = (
        {str(guid or "").strip().lower() for guid in include_only_guids if str(guid or "").strip()}
        if include_only_guids is not None else None
    )
    exclude_guid_set = {str(guid or "").strip().lower() for guid in exclude_guids or [] if str(guid or "").strip()}
    total_progress = max(len(cards), 1) + 2
    _emit_progress(progress_callback, 0, total_progress, tr("report.build_share_package.text_b94ef52148"))
    baseline = load_guid_baseline(guid_baseline_path) if exclude_guid_baseline and str(guid_baseline_path or "").strip() else None

    package = SharePackageResult(
        package_path=str(output),
        card_path=str(cards[0]) if len(cards) == 1 else tr("report.build_multi_card_share_package.text_2aed626f8a", value1=len(cards)),
        card_paths=[str(card) for card in cards],
        game="mixed" if len({str(card_games.get(str(card), card_games.get(_file_match_key(card), "kk"))).lower() for card in cards}) > 1 else str(card_games.get(str(cards[0]), card_games.get(_file_match_key(cards[0]), "kk"))).lower(),
    )

    used_archive_names: set[str] = set()
    written_mods: dict[str, dict[str, object]] = {}
    missing_seen: set[str] = set()
    excluded_seen: set[str] = set()
    skipped_seen: set[str] = set()
    card_entries: list[dict[str, object]] = []
    per_card_reports: list[tuple[str, str]] = []
    share_info_cards: list[dict[str, object]] = []

    manifest: dict[str, object] = {
        "format": "OnionProtocol Koi Multi-Card Share Package",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "include_installed": include_installed,
        "include_repository": include_repository,
        "exclude_guid_baseline": bool(baseline),
        "guid_baseline": {
            "name": baseline.name,
            "version": baseline.version,
            "path": baseline.path,
            "total_guids": baseline.total_guids,
            "total_aliases": baseline.total_aliases,
        } if baseline else None,
        "repository_path": str(repository_path or ""),
        "cards": card_entries,
        "mods": [],
        "excluded_g_pack_guids": [],
        "excluded_reconcile_guids": [],
    }

    with _ShareOutputWriter(output, as_folder=output_as_folder, strict_duplicate_check=strict_duplicate_check) as zf:
        _emit_progress(progress_callback, 1, total_progress, tr("report.build_multi_card_share_package.text_8a06d96b52"))
        game_scan_cache = {}
        repo_scan = None
        if include_installed:
            games_to_index = {
                str(card_games.get(str(card), card_games.get(_file_match_key(card), "kk")) or "kk").lower()
                for card in cards
            }
            for game in sorted(g for g in games_to_index if g in {"kk", "kks"}):
                game_mods = str(game_mods_paths.get(game, "") or "")
                game_scan_cache[game] = _scan_with_global_index(game_mods, f"{game}_mods") if game_mods else None
        if include_repository and repository_path and str(repository_path).strip():
            repo_scan = _scan_with_global_index(repository_path, "mod_repository")

        for index, card in enumerate(cards, 1):
            _emit_progress(progress_callback, index + 1, total_progress, tr("report.build_multi_card_share_package.text_e7c8cfdd23", value1=index, value2=len(cards), value3=card.name))
            card_key = _file_match_key(card)
            game = str(card_games.get(str(card), card_games.get(card_key, "kk")) or "kk").lower()
            if game not in {"kk", "kks"}:
                game = "kk"
            game_mods = str(game_mods_paths.get(game, "") or "") if include_installed else ""
            card_folder = _unique_arcname(_safe_name(card.stem), used_archive_names)
            meta = _card_metadata_lookup(card_metadata, card)
            card_arc = _unique_arcname(_card_archive_path(card, card_folder, package_layout, meta), used_archive_names)
            card_arc = zf.write_file(card, card_arc)
            share_info_cards.append({
                "file_name": card.name,
                "archive_path": card_arc,
                "folder": card_folder,
                "game": str(meta.get("game") or game or ""),
                "gender": str(meta.get("gender") or ""),
                "file_type": str(meta.get("file_type") or ""),
            })
            per_card_written_mods: dict[str, dict[str, object]] = {}

            dep_report = analyze_card_mod_dependencies(
                card,
                game_mods,
                repository_path if include_repository else "",
                game=game,
                game_scan=game_scan_cache.get(game),
                repo_scan=repo_scan,
                collect_plugin_records=False,
            )
            baseline_hits: list[tuple[ModRequirement, GuidBaselineHit]] = []
            report_text = dependency_report_text(dep_report)

            card_entry: dict[str, object] = {
                "file_name": card.name,
                "source_path": str(card),
                "folder": card_folder,
                "archive_path": card_arc,
                "game": game,
                "required_guids": [req.guid for req in dep_report.required],
                "missing_guids": [],
                "excluded_g_pack_guids": [],
                "mods": [],
            }
            card_entries.append(card_entry)

            for req in dep_report.required:
                guid = str(getattr(req, "guid", "") or "").strip().lower()
                if include_only_guid_set is not None and guid not in include_only_guid_set:
                    card_entry["mods"].append({"guid": req.guid, "status": "excluded_by_guid_filter"})
                    continue
                if guid and guid in exclude_guid_set:
                    card_entry["mods"].append({"guid": req.guid, "status": "excluded_by_reconcile_ledger"})
                    if guid not in excluded_seen:
                        excluded_seen.add(guid)
                        package.excluded_reconcile_guids.append(guid)
                        manifest["excluded_reconcile_guids"].append(guid)
                    continue
                hit = baseline.lookup(req.guid) if baseline else None
                if hit is not None:
                    baseline_hits.append((req, hit))
                    card_entry["mods"].append(_baseline_hit_manifest(req, hit))
                    card_entry["excluded_g_pack_guids"].append(req.guid)
                    if guid and guid not in excluded_seen:
                        excluded_seen.add(guid)
                        package.excluded_baseline_guids.append(guid)
                    continue
                src, source_label = _zipmod_path_for_req(req, dep_report, include_installed, include_repository)
                resolution = dep_report.resolution_for(req.guid)
                if src is None or not src.is_file():
                    if guid and guid not in missing_seen:
                        missing_seen.add(guid)
                        package.missing_guids.append(guid)
                    card_entry["missing_guids"].append(req.guid)
                    card_entry["mods"].append({"guid": req.guid, "status": "missing"})
                    continue

                mod_key = _file_match_key(src)
                dedupe_mods = written_mods if package_layout in {"centralized", "organized_categories"} else per_card_written_mods
                if mod_key in dedupe_mods:
                    mod_entry = dedupe_mods[mod_key]
                    arc = str(mod_entry.get("archive_path", ""))
                    if req.guid not in mod_entry.setdefault("guids", []):
                        mod_entry["guids"].append(req.guid)
                    mod_entry.setdefault("used_by", []).append(card.name)
                    card_entry["mods"].append({
                        "guid": req.guid,
                        "status": "included_deduped",
                        "archive_path": arc,
                        "source": source_label,
                        "matched_guid": getattr(resolution, "matched_guid", "") if resolution else "",
                        "primary_guid": getattr(resolution, "primary_guid", "") if resolution else "",
                        "match_method": getattr(resolution, "match_method", "") if resolution else "",
                    })
                    continue

                arc = _unique_arcname(_mod_archive_path(src, card_folder, package_layout), used_archive_names)
                try:
                    arc = zf.write_file(src, arc)
                    package.included_mods.append(str(src))
                    info = lookup_zipmod_info(dep_report.game_index, req.guid)[0] or lookup_zipmod_info(dep_report.repo_index, req.guid)[0]
                    mod_entry = {
                        "file_name": src.name,
                        "source_path": str(src),
                        "archive_path": arc,
                        "source": source_label,
                        "guids": [req.guid],
                        "used_by": [card.name],
                        "name": getattr(info, "name", "") if info else "",
                        "version": getattr(info, "version", "") if info else "",
                        "relative_path": getattr(info, "relative_path", "") if info else "",
                    }
                    dedupe_mods[mod_key] = mod_entry
                    if package_layout == "grouped":
                        written_mods[f"{card_folder}|{mod_key}"] = mod_entry
                    card_entry["mods"].append({
                        "guid": req.guid,
                        "status": "included",
                        "archive_path": arc,
                        "source": source_label,
                        "matched_guid": getattr(resolution, "matched_guid", "") if resolution else "",
                        "primary_guid": getattr(resolution, "primary_guid", "") if resolution else "",
                        "match_method": getattr(resolution, "match_method", "") if resolution else "",
                    })
                except Exception as exc:
                    err = f"{src} | {exc}"
                    if err not in skipped_seen:
                        skipped_seen.add(err)
                        package.skipped_mods.append(err)
                    card_entry["mods"].append({"guid": req.guid, "status": "copy_failed", "error": str(exc)})

            if baseline_hits:
                report_text = f"{report_text}{_baseline_report_text(baseline, baseline_hits)}"
            per_card_reports.append((card.name, report_text))

        manifest["mods"] = list(written_mods.values())
        manifest["excluded_g_pack_guids"] = list(package.excluded_baseline_guids)
        manifest["excluded_reconcile_guids"] = list(package.excluded_reconcile_guids)
        aggregate_lines = [
            tr("report.build_multi_card_share_package.text_f71fe03ad3"),
            "=" * 48,
            tr("report.share_readme_text.text_cb98d16457", value1=len(cards)),
            tr("report.share_package_summary.text_c64e9aa5ed", value1=len(package.included_mods)),
            tr("report.share_readme_text.text_923454881d", value1=len(package.missing_guids)),
            tr("report.share_package_summary.text_a233996c84", value1=len(package.skipped_mods)),
            "",
            tr("report.build_multi_card_share_package.text_3d97d8de9e"),
            "",
        ]
        if len(aggregate_lines) > 7:
            if package_layout == "centralized":
                aggregate_lines[7] = tr("report.build_multi_card_share_package.text_a6dbd25c88")
            elif package_layout == "organized_categories":
                aggregate_lines[7] = tr("report.build_multi_card_share_package.text_50f32f9c77")
            else:
                aggregate_lines[7] = tr("report.build_multi_card_share_package.text_e718937400")
        aggregate_lines.insert(5, tr("report.share_package_summary.text_df1a9d3699", value1=len(package.excluded_baseline_guids)))
        aggregate_lines.insert(6, tr("report.share_package_summary.text_1d49e7c67b", value1=len(package.excluded_reconcile_guids)))
        if baseline:
            aggregate_lines.extend([
                tr("report.build_multi_card_share_package.text_bad4626f02", value1=baseline.name, value2=' ' + baseline.version if baseline.version else ''),
                tr("report.build_multi_card_share_package.text_08ed7358a1", value1=baseline.path),
                "",
            ])
        _apply_collision_stats(package, zf)
        collision_lines = _collision_report_lines(package)
        if collision_lines:
            aggregate_lines.extend(["", *collision_lines, ""])
        for name, text in per_card_reports:
            aggregate_lines.append(f"--- {name} ---")
            aggregate_lines.append(text)
            aggregate_lines.append("")
        package.report_text = "\n".join(aggregate_lines).rstrip()
        zf.write_text(
            "onion_share_info.json",
            json.dumps(
                {
                    "schema": "onion.share_info.v1",
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "layout": package_layout,
                    "cards": share_info_cards,
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        zf.write_text(
            "README.txt",
            _share_readme_text_for_output(
                baseline=baseline,
                package_layout=package_layout,
                output_as_folder=output_as_folder,
                card_count=len(cards),
                included_mod_count=len(package.included_mods),
                excluded_count=len(package.excluded_baseline_guids),
                missing_count=len(package.missing_guids),
            ),
        )
    _emit_progress(progress_callback, total_progress, total_progress, tr("report.build_share_package.text_c67e2c1d65"))
    return package

def share_package_summary(result: SharePackageResult) -> str:
    lines = [
        tr("report.share_package_summary.text_cfad70b120"),
        "=" * 42,
        tr("report.share_package_summary.text_2428d20ab1", value1=result.package_path),
        tr("report.share_package_summary.text_eb7a470d08", value1=len(result.card_paths) if result.card_paths else 1) if result.card_paths else tr("report.character_smart_preview_report_to_text.text_fc889159aa", value1=result.card_path),
        tr("report.scene_dependency_report_to_text.text_6d9e4bca24", value1=result.game.upper()),
        tr("report.share_package_summary.text_c64e9aa5ed", value1=len(result.included_mods)),
        tr("report.share_readme_text.text_923454881d", value1=len(result.missing_guids)),
        tr("report.share_package_summary.text_a233996c84", value1=len(result.skipped_mods)),
    ]
    lines.insert(6, tr("report.share_package_summary.text_df1a9d3699", value1=len(result.excluded_baseline_guids)))
    lines.insert(7, tr("report.share_package_summary.text_1d49e7c67b", value1=len(result.excluded_reconcile_guids)))
    if result.missing_guids:
        lines.append("")
        lines.append(tr("report.character_smart_preview_report_to_text.text_61a1708112"))
        lines.extend(f"- {guid}" for guid in result.missing_guids[:80])
    if result.skipped_mods:
        lines.append("")
        lines.append(tr("report.share_package_summary.text_db4f6b3a4c"))
        lines.extend(f"- {item}" for item in result.skipped_mods[:30])
    return "\n".join(lines)
