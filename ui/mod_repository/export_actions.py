"""Missing Mod list import and export actions."""

from __future__ import annotations


from app.i18n import tr
from pathlib import Path

import json

import zipfile

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
)

from ui.resource_browser_v2.file_ops import _path_match_key

from core.koi_tools import (
    load_global_zipmod_scan_for_guids,
)

from core.koi_loader.zipmod_cache import lookup_zipmod_hit


from ui.mod_repository.check_queue import _queue_card_game, mod_check_queue_paths

from ui.mod_repository.common import _log_zipmod_report

from ui.mod_repository.state import (
    _global_zipmod_index_available,
    _global_zipmod_sources,
    _zipmod_repository_busy,
)


def _current_mod_check_reports_for_queue(self) -> tuple[list[str], dict[str, object]]:
    paths = [path for path in mod_check_queue_paths(self) if Path(path).is_file()]
    reports = getattr(self, "koi_zipmod_mod_check_reports", {}) or {}
    keys = [_path_match_key(path) for path in paths]
    if not paths or not keys:
        return paths, {}
    if not all(key in reports for key in keys):
        return paths, {}
    return paths, {key: reports[key] for key in keys}


def _missing_list_records_from_reports(
    self, paths: list[str], reports: dict[str, object]
) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for path in paths:
        report = reports.get(_path_match_key(path))
        if report is None:
            continue
        card_name = Path(str(getattr(report, "card_path", "") or path)).name
        game = (
            str(getattr(report, "game", "") or _queue_card_game(self, path) or "kk")
            .strip()
            .upper()
        )
        if game not in {"KK", "KKS"}:
            game = "KK"
        for req in getattr(report, "not_found", []) or []:
            guid = str(getattr(req, "guid", "") or "").strip().lower()
            if not guid:
                continue
            key = (guid, card_name, game)
            if key in seen:
                continue
            seen.add(key)
            records.append({"guid": guid, "card_name": card_name, "game": game})
    return records


def export_missing_mod_list_from_queue(self) -> None:
    paths, reports = _current_mod_check_reports_for_queue(self)
    if not paths:
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.check_mod_check_queue.text_5a80e0f57f"))
        return
    if not reports:
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.export_missing_mod_list_from_queue.text_2285fc26ca"))
        return
    records = _missing_list_records_from_reports(self, paths, reports)
    if not records:
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.export_missing_mod_list_from_queue.text_a8db26fac5"))
        return

    path, _ = QFileDialog.getSaveFileName(
        self,
        tr("modrepo.export_missing_mod_list_from_queue.text_f5b2052810"),
        "missing_mod_guid_list.json",
        tr("modrepo.export_zipmod_index.text_151c072032"),
    )
    if not path:
        return
    target = Path(path)
    if target.suffix.lower() != ".json":
        target = target.with_suffix(".json")
    try:
        target.write_text(
            json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:
        QMessageBox.warning(self, tr("modrepo.export_missing_mod_list_from_queue.text_6753381261"), tr("modrepo.export_missing_mod_list_from_queue.text_af242f2904", value1=target, value2=exc))
        return

    lines = [
        tr("modrepo.export_missing_mod_list_from_queue.text_74826c2287"),
        "=" * 48,
        tr("modrepo.export_missing_mod_list_from_queue.text_fdb2d62def", value1=target),
        tr("modrepo.export_missing_mod_list_from_queue.text_7488d83fec", value1=len(records)),
        "",
        tr("modrepo.export_missing_mod_list_from_queue.text_30ac67488e"),
    ]
    for item in records[:40]:
        lines.append(f"- [{item['game']}] {item['guid']} | {item['card_name']}")
    if len(records) > 40:
        lines.append(tr("modrepo.export_missing_mod_list_from_queue.text_982c1c2e3a", value1=len(records) - 40))
    _log_zipmod_report(self, lines)
    if hasattr(self, "log"):
        self.log(tr("modrepo.export_missing_mod_list_from_queue.text_addb984b7e", value1=target, value2=len(records)))
    QMessageBox.information(self, tr("modrepo.export_missing_mod_list_from_queue.text_a117aacf82"), tr("modrepo.export_missing_mod_list_from_queue.text_fa2425c972", value1=len(records)))


def _load_missing_mod_list(path: str | Path) -> tuple[list[dict[str, str]], list[str]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return [], [tr("modrepo.load_missing_mod_list.text_427ae721ff", value1=exc)]
    if isinstance(data, dict):
        if isinstance(data.get("items"), list):
            data = data.get("items")
        elif isinstance(data.get("missing"), list):
            data = data.get("missing")
    if not isinstance(data, list):
        return [], [tr("modrepo.load_missing_mod_list.text_c1eaa55de2")]

    records: list[dict[str, str]] = []
    errors: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict):
            errors.append(tr("modrepo.load_missing_mod_list.text_3cace1342a", value1=index))
            continue
        guid = str(item.get("guid", "") or "").strip().lower()
        card_name = str(
            item.get("card_name", "") or item.get(tr("modrepo.load_missing_mod_list.text_8f0b909ace"), "") or ""
        ).strip()
        game = str(item.get("game", "") or item.get(tr("modrepo.column.game"), "") or "").strip().upper()
        if game not in {"KK", "KKS"}:
            game = "KK" if game in {"", "KOIKATSU"} else game
        if not guid:
            errors.append(tr("modrepo.load_missing_mod_list.text_1fd25fe98a", value1=index))
            continue
        if game not in {"KK", "KKS"}:
            errors.append(tr("modrepo.load_missing_mod_list.text_2e4e55ef37", value1=index, value2=game))
            continue
        key = (guid, card_name, game)
        if key in seen:
            continue
        seen.add(key)
        records.append({"guid": guid, "card_name": card_name or "-", "game": game})
    return records, errors


def _lookup_mod_paths_for_missing_records(
    self, records: list[dict[str, str]]
) -> tuple[list[Path], list[dict[str, str]], list[str]]:
    guids = {
        str(item.get("guid", "") or "").strip().lower()
        for item in records
        if str(item.get("guid", "") or "").strip()
    }
    if not guids:
        return [], list(records), []

    scans: dict[str, object] = {}
    warnings: list[str] = []
    for source in _global_zipmod_sources(self):
        source_key = str(source.get("source_key", "") or "").strip()
        root = str(source.get("root", "") or "").strip()
        if not source_key or not root:
            continue
        root_path = Path(root)
        if not root_path.is_dir():
            warnings.append(
                tr("modrepo.lookup_mod_paths_for_missing_records.text_a9757d2c68", value1=source.get('source_label') or source_key, value2=root)
            )
            continue
        try:
            scan = load_global_zipmod_scan_for_guids(source_key, guids, root_path)
        except Exception as exc:
            warnings.append(
                tr("modrepo.lookup_mod_paths_for_missing_records.text_b5972c2ba0", value1=source.get('source_label') or source_key, value2=exc)
            )
            continue
        if scan is not None:
            scans[source_key] = scan

    found_paths: list[Path] = []
    found_source_keys: set[str] = set()
    unresolved: list[dict[str, str]] = []
    for item in records:
        guid = str(item.get("guid", "") or "").strip().lower()
        game = str(item.get("game", "") or "").strip().upper()
        if game == "KKS":
            source_order = ("kks_mods", "mod_repository", "mod_repository_2", "kk_mods")
        else:
            source_order = ("kk_mods", "mod_repository", "mod_repository_2", "kks_mods")
        hit_info = None
        for source_key in source_order:
            scan = scans.get(source_key)
            if scan is None:
                continue
            hit = lookup_zipmod_hit(getattr(scan, "index", {}) or {}, guid)
            if hit is not None:
                hit_info = hit.info
                break
        if hit_info is None:
            unresolved.append(item)
            continue
        path = Path(str(getattr(hit_info, "path", "") or ""))
        path_key = _path_match_key(path)
        if path.is_file() and path_key not in found_source_keys:
            found_source_keys.add(path_key)
            found_paths.append(path)
        elif not path.is_file():
            unresolved.append(item)
    return found_paths, unresolved, warnings


def _zip_entry_name_for_mod(path: Path, used_names: set[str]) -> str:
    safe_name = (
        str(path.name or "mod.zipmod").replace("\\", "_").replace("/", "_").strip(" .")
    )
    if not safe_name:
        safe_name = "mod.zipmod"
    base = f"mods/{safe_name}"
    if base.lower() not in used_names:
        used_names.add(base.lower())
        return base
    stem = Path(safe_name).stem or "mod"
    suffix = Path(safe_name).suffix or path.suffix or ".zipmod"
    for index in range(2, 10000):
        candidate = f"mods/{stem}__{index}{suffix}"
        key = candidate.lower()
        if key not in used_names:
            used_names.add(key)
            return candidate
    raise RuntimeError(tr("modrepo.zip_entry_name_for_mod.text_4160a4f726", value1=safe_name))


def _write_mod_export_zip(
    zip_path: str | Path,
    mod_paths: list[Path],
    *,
    list_path: str | Path,
    records: list[dict[str, str]],
    unresolved: list[dict[str, str]],
    warnings: list[str],
) -> tuple[int, list[str], list[str]]:
    target = Path(zip_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    used_names: set[str] = set()
    exported_entries: list[dict[str, str]] = []
    errors: list[str] = []
    written = 0
    with zipfile.ZipFile(
        target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as zf:
        for path in mod_paths:
            src = Path(path)
            if not src.is_file():
                errors.append(tr("modrepo.write_mod_export_zip.text_c5c84d23a1", value1=src))
                continue
            try:
                arcname = _zip_entry_name_for_mod(src, used_names)
                zf.write(src, arcname)
                written += 1
                exported_entries.append(
                    {
                        "file": arcname,
                        "source_path": str(src),
                        "file_name": src.name,
                    }
                )
            except Exception as exc:
                errors.append(f"{src.name}: {exc}")

        if unresolved:
            zf.writestr(
                "still_missing_mod_guid_list.json",
                json.dumps(unresolved, ensure_ascii=False, indent=2),
            )

        report = {
            "source_list": str(list_path),
            "record_count": len(records),
            "unique_mod_file_count": len(mod_paths),
            "packed_count": written,
            "still_missing_count": len(unresolved),
            "exported_files": exported_entries,
            "still_missing": unresolved,
            "warnings": list(warnings or []),
            "errors": list(errors or []),
        }
        zf.writestr(
            "export_report.json", json.dumps(report, ensure_ascii=False, indent=2)
        )

    return written, [item["file"] for item in exported_entries], errors


def export_mods_from_missing_mod_list(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return
    if not _global_zipmod_index_available(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.export_mods_from_missing_mod_list.text_5cbf81c069"))
        return
    list_path, _ = QFileDialog.getOpenFileName(
        self,
        tr("modrepo.export_mods_from_missing_mod_list.text_d712ac898c"),
        "",
        tr("modrepo.export_zipmod_index.text_151c072032"),
    )
    if not list_path:
        return
    records, load_errors = _load_missing_mod_list(list_path)
    if not records:
        message = tr("modrepo.export_mods_from_missing_mod_list.text_2a1b84dc6c")
        if load_errors:
            message += "\n\n" + "\n".join(load_errors[:8])
        QMessageBox.warning(self, tr("modrepo.export_mods_from_missing_mod_list.text_a01a8d5393"), message)
        return

    default_zip = Path(list_path).with_name(f"{Path(list_path).stem}_mods.zip")
    target_zip, _ = QFileDialog.getSaveFileName(
        self,
        tr("modrepo.export_mods_from_missing_mod_list.text_453e5dc49d"),
        str(default_zip),
        tr("modrepo.export_mods_from_missing_mod_list.text_439b64395d"),
    )
    if not target_zip:
        return
    zip_target = Path(target_zip)
    if zip_target.suffix.lower() != ".zip":
        zip_target = zip_target.with_suffix(".zip")

    found_paths, unresolved, warnings = _lookup_mod_paths_for_missing_records(
        self, records
    )
    if not found_paths:
        lines = [tr("modrepo.scan.export_list"), "=" * 48, tr("modrepo.export_mods_from_missing_mod_list.text_4385e37124")]
        if unresolved:
            lines.extend(["", tr("modrepo.export_mods_from_missing_mod_list.text_b97769806f", value1=len(unresolved))])
            lines.extend(
                f"- [{item['game']}] {item['guid']} | {item['card_name']}"
                for item in unresolved[:40]
            )
        if warnings:
            lines.extend(["", tr("modrepo.render_zipmod_author_organize_result.text_3857afe0ca"), *[f"- {item}" for item in warnings[:12]]])
        _log_zipmod_report(self, lines)
        QMessageBox.information(self, tr("modrepo.export_mods_from_missing_mod_list.text_df5ccaf092"), tr("modrepo.export_mods_from_missing_mod_list.text_48f41d08ed"))
        return

    try:
        packed, zip_entries, errors = _write_mod_export_zip(
            zip_target,
            found_paths,
            list_path=list_path,
            records=records,
            unresolved=unresolved,
            warnings=warnings,
        )
    except Exception as exc:
        QMessageBox.warning(
            self, tr("modrepo.export_missing_mod_list_from_queue.text_6753381261"), tr("modrepo.export_mods_from_missing_mod_list.text_a1f5832c35", value1=zip_target, value2=exc)
        )
        return

    lines = [
        tr("modrepo.export_mods_from_missing_mod_list.text_12c3f50e1b"),
        "=" * 48,
        tr("modrepo.export_mods_from_missing_mod_list.text_19802fbc1c", value1=list_path),
        tr("modrepo.export_mods_from_missing_mod_list.text_2a4652916c", value1=zip_target),
        tr("modrepo.export_mods_from_missing_mod_list.text_76b479bd34", value1=len(records)),
        tr("modrepo.export_mods_from_missing_mod_list.text_b5445ed0c3", value1=len(found_paths)),
        tr("modrepo.export_mods_from_missing_mod_list.text_513ffd7c0a", value1=packed),
        tr("modrepo.export_mods_from_missing_mod_list.text_30ede00ed5", value1=len(unresolved)),
        tr("modrepo.export_mods_from_missing_mod_list.text_2b5c6b13f4"),
    ]
    if unresolved:
        lines.append(tr("modrepo.export_mods_from_missing_mod_list.text_dc79640dc2"))
    if warnings:
        lines.extend(["", tr("modrepo.render_zipmod_author_organize_result.text_3857afe0ca"), *[f"- {item}" for item in warnings[:12]]])
    if errors:
        lines.extend(["", tr("modrepo.copy_available_mods_from_mod_check_queue.text_60c44c4287"), *[f"- {item}" for item in errors[:12]]])
    if zip_entries:
        lines.extend(["", tr("modrepo.export_mods_from_missing_mod_list.text_6afe3197b4")])
        lines.extend(f"- {entry}" for entry in zip_entries[:80])
        if len(zip_entries) > 80:
            lines.append(tr("modrepo.export_mods_from_missing_mod_list.text_c5e6cf142a", value1=len(zip_entries) - 80))
    _log_zipmod_report(self, lines)
    if hasattr(self, "log"):
        self.log(
            tr("modrepo.export_mods_from_missing_mod_list.text_0974b8fbbf", value1=packed, value2=len(unresolved))
        )
    QMessageBox.information(
        self, tr("modrepo.copy_available_mods_from_mod_check_queue.text_33246f6a5e"), tr("modrepo.export_mods_from_missing_mod_list.text_040631975d", value1=packed, value2=len(unresolved))
    )
