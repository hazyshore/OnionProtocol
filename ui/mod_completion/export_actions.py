"""Export unresolved dependencies from the current Mod completion queue."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox

from app.i18n import tr
from ui.mod_completion.check_queue import _queue_card_game, mod_check_queue_paths
from ui.mod_repository.common import _log_zipmod_report
from ui.resource_browser_v2.file_ops import _path_match_key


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
        QMessageBox.information(
            self,
            tr("modrepo.check_mod_check_queue.text_ab3656a956"),
            tr("modrepo.check_mod_check_queue.text_5a80e0f57f"),
        )
        return
    if not reports:
        QMessageBox.information(
            self,
            tr("modrepo.check_mod_check_queue.text_ab3656a956"),
            tr("modrepo.export_missing_mod_list_from_queue.text_2285fc26ca"),
        )
        return
    records = _missing_list_records_from_reports(self, paths, reports)
    if not records:
        QMessageBox.information(
            self,
            tr("modrepo.check_mod_check_queue.text_ab3656a956"),
            tr("modrepo.export_missing_mod_list_from_queue.text_a8db26fac5"),
        )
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
        QMessageBox.warning(
            self,
            tr("modrepo.export_missing_mod_list_from_queue.text_6753381261"),
            tr(
                "modrepo.export_missing_mod_list_from_queue.text_af242f2904",
                value1=target,
                value2=exc,
            ),
        )
        return

    lines = [
        tr("modrepo.export_missing_mod_list_from_queue.text_74826c2287"),
        "=" * 48,
        tr("modrepo.export_missing_mod_list_from_queue.text_fdb2d62def", value1=target),
        tr(
            "modrepo.export_missing_mod_list_from_queue.text_7488d83fec",
            value1=len(records),
        ),
        "",
        tr("modrepo.export_missing_mod_list_from_queue.text_30ac67488e"),
    ]
    for item in records[:40]:
        lines.append(f"- [{item['game']}] {item['guid']} | {item['card_name']}")
    if len(records) > 40:
        lines.append(
            tr(
                "modrepo.export_missing_mod_list_from_queue.text_982c1c2e3a",
                value1=len(records) - 40,
            )
        )
    _log_zipmod_report(self, lines)
    if hasattr(self, "log"):
        self.log(
            tr(
                "modrepo.export_missing_mod_list_from_queue.text_addb984b7e",
                value1=target,
                value2=len(records),
            )
        )
    QMessageBox.information(
        self,
        tr("modrepo.export_missing_mod_list_from_queue.text_a117aacf82"),
        tr(
            "modrepo.export_missing_mod_list_from_queue.text_fa2425c972",
            value1=len(records),
        ),
    )
