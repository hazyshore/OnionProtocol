"""Card dependency check queue orchestration and workers."""

from __future__ import annotations


from app.i18n import tr
import os
from pathlib import Path

from concurrent.futures import (
    FIRST_COMPLETED,
    ProcessPoolExecutor,
    ThreadPoolExecutor,
    wait,
)

import threading

import time

from PySide6.QtCore import QObject, QThread, Signal, Qt, Slot, QTimer

from PySide6.QtWidgets import (
    QMessageBox,
    QProgressDialog,
)

from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width

from ui.resource_browser_v2.shared import _game_from_configured_path, _paths_for_game

from ui.resource_browser_v2.dependency_report import dependency_report_to_text

from ui.resource_browser_v2.file_ops import _copy_files_skip_existing, _path_match_key

from ui.mod_repository.settings import (
    RegularWorkerLimit,
    SceneWorkerLimit,
    calculate_regular_worker_runtime_limit,
    calculate_scene_worker_runtime_limit,
    detect_system_memory,
    mod_check_queue_parse_workers,
    mod_check_queue_scene_parse_workers,
    normalize_mod_check_queue_parse_workers,
    normalize_mod_check_queue_scene_parse_workers,
)

from core.koi_tools import (
    detect_card,
    load_global_zipmod_scan,
    load_global_zipmod_scan_for_guids,
)

from core.koi_loader.dependency_reader import (
    extract_plugin_records_from_card,
    extract_requirements_from_card,
)

from core.koi_loader.scene_data import (
    extract_scene_zipmod_requirements,
    parse_scene_zipmod_requirements_job,
)
from core.koi_loader.png_reader import read_png_payload

from core.koi_loader.material_shader_resolver import (
    MaterialShaderResolver,
    extract_material_shader_requirements_from_card,
)

from core.koi_loader.mod_check_parser import (
    parse_card_mod_check_data,
    parse_card_mod_check_data_batch,
    parse_card_mod_requirements_fast,
)

from core.koi_loader.mod_check_cache import (
    MOD_CHECK_CARD_CACHE_VERSION,
    ModCheckCardCacheRecord,
    load_mod_check_card_cache_many,
    write_mod_check_card_cache,
)

from core.koi_loader.models import (
    DependencyCheckResult,
    DependencyResolution,
    ZipmodScanResult,
)

from core.koi_loader.zipmod_cache import (
    AUTHOR_ORGANIZE_FOLDER,
    _author_folder_name,
    lookup_zipmod_hit,
)

from core.koi_loader.zipmod_dependency_resolver import ZipmodDependencyResolver

from core.koi_loader.zipmod_reader import read_zipmod_manifest

from core.koi_loader.unused_mod_archive import load_cached_full_card_dependencies_many
from core.koi_loader.unused_mod_archive import (
    CardDependencyCacheRecord,
    write_full_card_dependency_cache,
)


from ui.mod_repository.common import (
    _append_mod_check_queue_guid_section,
    _fit_zipmod_badge_label,
    _log_zipmod_report,
    _show_zipmod_mod_usage_table,
)

from ui.mod_completion.dependency_table import (
    COPYABLE_LOCAL_STATUSES,
    SCENE_AUTHOR_ORGANIZE_FOLDER,
    _build_mod_usage_rows_from_reports,
    _merge_zipmod_scans,
    _mod_check_queue_card_type_label,
    _mod_usage_rows_for_current_scope,
    _target_folder_for_mod_requirement,
    normalize_local_status,
    refresh_mod_usage_table,
)

from ui.mod_completion.card_queue_scan import (
    CardFolderScanBridge,
    CardFolderScanDialog,
    CardFolderScanWorker,
)

from ui.mod_repository.state import (
    _configured_mod_repositories,
    _global_zipmod_index_available,
    _repository_source_label,
    _set_zipmod_repository_busy,
    _zipmod_repository_busy,
)


MOD_CHECK_SCENE_THREAD_FALLBACK_MAX = 4
MOD_CHECK_REGULAR_PARSE_BATCH_SIZE = 16
MOD_CHECK_SCENE_PROCESS_TASKS_PER_CHILD = 128
MOD_CHECK_SCENE_HEAVY_MIN_EXTRA_BYTES = 64 * 1024 * 1024
MOD_CHECK_REGULAR_LARGE_BYTES = 64 * 1024 * 1024
MOD_CHECK_REGULAR_MEDIUM_BYTES = 16 * 1024 * 1024
MOD_CHECK_REGULAR_SMALL_BYTES = 4 * 1024 * 1024
MOD_CHECK_REPORT_DETAIL_LIMIT = 500
CARD_FOLDER_QUEUE_ADD_BATCH_SIZE = 256
MOD_CHECK_QUEUE_PREPARE_BATCH_SIZE = 256

_MOD_CHECK_CARD_DEP_CACHE: dict[str, dict[str, object]] = {}

_MOD_CHECK_CARD_DEP_CACHE_LIMIT = 2048

_MOD_CHECK_CARD_DEP_CACHE_LOCK = threading.Lock()


def _create_mod_check_process_executor(max_workers: int):
    """Create a pool that periodically recycles workers when supported.

    A small compatibility fallback keeps test doubles and older Python builds
    usable while the normal runtime gets protection from allocator high-water
    memory after many large scene parses.
    """
    try:
        return ProcessPoolExecutor(
            max_workers=max(1, int(max_workers)),
            max_tasks_per_child=MOD_CHECK_SCENE_PROCESS_TASKS_PER_CHILD,
        )
    except TypeError:
        return ProcessPoolExecutor(max_workers=max(1, int(max_workers)))


def mod_check_queue_paths(self) -> list[str]:
    queue = getattr(self, "koi_zipmod_mod_check_queue", None)
    if queue is None:
        return []
    paths: list[str] = []
    for index in range(queue.count()):
        item = queue.item(index)
        if item is None:
            continue
        value = item.data(Qt.ItemDataRole.UserRole)
        if value == getattr(queue, "PLACEHOLDER_MARK", "__queue_placeholder__"):
            continue
        text = str(value or "").strip()
        if text:
            paths.append(text)
    return paths


def _mod_check_queue_item_count(self) -> int:
    """Return the queue size without walking every QListWidget row."""
    queue = getattr(self, "koi_zipmod_mod_check_queue", None)
    if queue is None:
        return 0
    count = max(0, int(queue.count()))
    if count != 1:
        return count
    item = queue.item(0)
    if item is None:
        return 0
    if item.data(Qt.ItemDataRole.UserRole) == getattr(
        queue, "PLACEHOLDER_MARK", "__queue_placeholder__"
    ):
        return 0
    return 1


def _mod_check_queue_metadata_keys(path: str | Path) -> list[str]:
    text = str(path or "")
    keys = [text, text.lower()]
    try:
        p = Path(text)
        keys.extend([str(p), str(p).lower(), p.name])
    except Exception:
        pass
    out: list[str] = []
    seen: set[str] = set()
    for key in keys:
        value = str(key or "").strip()
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out


def _remember_mod_check_queue_metadata(
    self, path: str | Path, metadata: dict[str, object] | None
) -> None:
    if not hasattr(self, "koi_zipmod_mod_check_queue_metadata"):
        self.koi_zipmod_mod_check_queue_metadata = {}
    clean = {
        "game": str((metadata or {}).get("game", "") or "").strip().lower(),
        "file_type": str((metadata or {}).get("file_type", "") or "").strip().lower(),
        "card_type": str((metadata or {}).get("card_type", "") or "").strip().lower(),
    }
    for key in _mod_check_queue_metadata_keys(path):
        self.koi_zipmod_mod_check_queue_metadata[key] = clean


def _mod_check_queue_metadata_for_path(self, path: str | Path) -> dict[str, str]:
    metadata = getattr(self, "koi_zipmod_mod_check_queue_metadata", {}) or {}
    for key in _mod_check_queue_metadata_keys(path):
        value = metadata.get(key)
        if isinstance(value, dict):
            return {
                "game": str(value.get("game", "") or "").strip().lower(),
                "file_type": str(value.get("file_type", "") or "").strip().lower(),
                "card_type": str(value.get("card_type", "") or "").strip().lower(),
            }
    return {}


_MOD_CHECK_QUEUE_ALLOWED_CARD_TYPES = {
    "kk_character",
    "kk_character_sp",
    "kk_character_steam",
    "kks_character",
    "clothes",
    "scene",
}

_MOD_CHECK_QUEUE_ALLOWED_FILE_TYPES = {"character", "coordinate", "scene"}


def _mod_check_queue_file_type_from_card_type(card_type: str) -> str:
    value = str(card_type or "").strip().lower()
    if value == "scene":
        return "scene"
    if value == "clothes":
        return "coordinate"
    if value in {
        "kk_character",
        "kk_character_sp",
        "kk_character_steam",
        "kks_character",
    }:
        return "character"
    return ""


def _mod_check_queue_metadata_is_allowed(metadata: dict[str, object] | None) -> bool:
    file_type = str((metadata or {}).get("file_type", "") or "").strip().lower()
    return not file_type or file_type in _MOD_CHECK_QUEUE_ALLOWED_FILE_TYPES


def _mod_check_queue_card_metadata(
    path: str | Path,
) -> tuple[bool, str, dict[str, str]]:
    p = Path(str(path or ""))
    if not p.is_file():
        return False, tr("modrepo.mod_check_queue_card_metadata.text_ffcf0a1eb0"), {}
    if p.suffix.lower() != ".png":
        return False, tr("modrepo.mod_check_queue_card_metadata.text_e26c75134e"), {}
    try:
        info = detect_card(
            p,
            use_optional_kkloader=False,
            compute_sha256=False,
            extract_dependencies=False,
        )
    except Exception as exc:
        return False, tr("modrepo.mod_check_queue_card_metadata.text_405db6c869", value1=exc), {}
    if not bool(getattr(info, "is_card", False)):
        return False, tr("modrepo.mod_check_queue_card_metadata.text_a08d9ba056"), {}
    card_type = str(getattr(info, "card_type", "") or "").strip().lower()
    if card_type not in _MOD_CHECK_QUEUE_ALLOWED_CARD_TYPES:
        return False, tr("modrepo.mod_check_queue_card_metadata.text_cd75350175"), {}
    return (
        True,
        "",
        {
            "file_type": _mod_check_queue_file_type_from_card_type(card_type),
            "card_type": card_type,
        },
    )


def _mod_check_queue_card_is_valid(path: str | Path) -> tuple[bool, str]:
    ok, reason, _metadata = _mod_check_queue_card_metadata(path)
    return ok, reason


def _prepare_cards_for_mod_check_queue(
    self,
    paths,
    card_metadata: dict[str, dict[str, object]] | None = None,
    trusted_existing: bool = False,
) -> tuple[list[str], list[str], list[str], list[str]]:
    queue = getattr(self, "koi_zipmod_mod_check_queue", None)
    if queue is None:
        return [], [tr("modrepo.add_cards_to_mod_check_queue.text_369dc05e12")], [], []

    accepted: list[str] = []
    rejected: list[str] = []
    added: list[str] = []
    already: list[str] = []
    existing = {_path_match_key(path) for path in mod_check_queue_paths(self)}
    seen_input: set[str] = set()

    for raw in paths or []:
        if not raw:
            continue
        path = str(Path(str(raw)))
        key = _path_match_key(path)
        if not key or key in seen_input:
            continue
        seen_input.add(key)
        metadata = {}
        if card_metadata:
            metadata = (
                card_metadata.get(path)
                or card_metadata.get(path.lower())
                or card_metadata.get(Path(path).name)
                or {}
            )
        if bool(trusted_existing):
            if Path(path).suffix.lower() != ".png":
                rejected.append(tr("modrepo.add_cards_to_mod_check_queue.text_e4bea8a39e", value1=Path(path).name))
                continue
            if not _mod_check_queue_metadata_is_allowed(metadata):
                rejected.append(tr("modrepo.add_cards_to_mod_check_queue.text_7daac2c302", value1=Path(path).name))
                continue
        else:
            ok, reason, detected_metadata = _mod_check_queue_card_metadata(path)
            if not ok:
                rejected.append(f"{Path(path).name}: {reason}")
                continue
            metadata = {**detected_metadata, **metadata}
        _remember_mod_check_queue_metadata(self, path, metadata)
        if key in existing:
            accepted.append(path)
            already.append(path)
            continue
        accepted.append(path)
        added.append(path)
        existing.add(key)
    return accepted, rejected, added, already


def _log_mod_check_queue_add_result(
    self,
    *,
    source_label: str,
    added: list[str],
    already: list[str],
    rejected: list[str],
) -> None:
    if not (added or already or rejected):
        return
    lines = [tr("modrepo.add_cards_to_mod_check_queue.text_2d1948dbf0", value1=source_label)]
    lines.append(
        tr(
            "modrepo.add_cards_to_mod_check_queue.text_fd3904a750",
            value1=len(added),
            value2=len(already),
            value3=len(rejected),
        )
    )
    if added:
        lines.extend(["", tr("modrepo.add_cards_to_mod_check_queue.text_c30023821b")])
        lines.extend(f"- {Path(path).name}" for path in added[:40])
    if already:
        lines.extend(["", tr("modrepo.add_cards_to_mod_check_queue.text_45adaed3f0")])
        lines.extend(f"- {Path(path).name}" for path in already[:20])
    if rejected:
        lines.extend(["", tr("modrepo.add_cards_to_mod_check_queue.text_4810ac38ad")])
        lines.extend(f"- {item}" for item in rejected[:20])
    _log_zipmod_report(
        self,
        lines,
        tr("modrepo.clear_mod_check_queue.text_c08849697d"),
    )


def add_cards_to_mod_check_queue(
    self,
    paths,
    source_label: str = tr("modrepo.add_cards_to_mod_check_queue.text_2ffba3c5d3"),
    card_metadata: dict[str, dict[str, object]] | None = None,
    trusted_existing: bool = False,
) -> tuple[list[str], list[str]]:
    queue = getattr(self, "koi_zipmod_mod_check_queue", None)
    if queue is None:
        return [], [tr("modrepo.add_cards_to_mod_check_queue.text_369dc05e12")]

    accepted, rejected, added, already = _prepare_cards_for_mod_check_queue(
        self,
        paths,
        card_metadata=card_metadata,
        trusted_existing=trusted_existing,
    )

    really_added = queue.add_queue_paths(added)
    if really_added != len(added):
        added = []
        current_keys = {_path_match_key(path) for path in mod_check_queue_paths(self)}
        for path in accepted:
            if _path_match_key(path) in current_keys and path not in already:
                added.append(path)

    queue.ensure_placeholder()
    update_mod_check_queue_status(self)
    _log_mod_check_queue_add_result(
        self,
        source_label=source_label,
        added=added,
        already=already,
        rejected=rejected,
    )
    return accepted, rejected


def add_card_folders_to_mod_check_queue(self, folders) -> None:
    """Collect and validate dropped folders off the GUI thread."""
    folder_paths = [
        os.path.abspath(str(path))
        for path in folders or []
        if str(path or "").strip() and os.path.isdir(str(path))
    ]
    if not folder_paths:
        return
    if bool(getattr(self, "koi_zipmod_card_folder_scan_active", False)):
        return

    dialog = CardFolderScanDialog(self)
    bridge = CardFolderScanBridge(self)
    thread = QThread(self)
    worker = CardFolderScanWorker(folder_paths, _mod_check_queue_card_metadata)
    worker.moveToThread(thread)
    previous_busy = bool(getattr(self, "koi_zipmod_operation_busy", False))
    self.koi_zipmod_card_folder_scan_active = True
    self.koi_zipmod_card_folder_scan_dialog = dialog
    self.koi_zipmod_card_folder_scan_bridge = bridge
    self.koi_zipmod_card_folder_scan_thread = thread
    self.koi_zipmod_card_folder_scan_worker = worker
    self.koi_zipmod_card_folder_scan_previous_busy = previous_busy
    operation_finished = False

    def finalize_operation() -> None:
        nonlocal operation_finished
        if operation_finished:
            return
        operation_finished = True
        dialog.mark_finished()
        dialog.close()
        if getattr(self, "koi_zipmod_card_folder_scan_dialog", None) is dialog:
            self.koi_zipmod_card_folder_scan_dialog = None
            self.koi_zipmod_card_folder_scan_active = False
            self.koi_zipmod_card_folder_scan_previous_busy = False
            self.koi_zipmod_operation_busy = previous_busy
            update_mod_check_queue_status(self)

    def log_folder_result(
        accepted: list[str],
        add_rejected: list[str],
        scan_rejected: list[str],
        errors: list[str],
        added: list[str],
        already: list[str],
    ) -> None:
        _log_mod_check_queue_add_result(
            self,
            source_label=tr("modrepo.source.drag"),
            added=added,
            already=already,
            rejected=add_rejected,
        )
        all_rejected = scan_rejected + add_rejected
        _log_zipmod_report(
            self,
            tr(
                "modrepo.card_folder_scan.summary",
                value1=len(folder_paths),
                value2=len(accepted),
                value3=len(all_rejected),
                value4=len(errors),
            ),
            tr("modrepo.clear_mod_check_queue.text_c08849697d"),
        )

    def start_chunked_queue_add(
        accepted_paths,
        metadata,
        scan_rejected,
        errors,
    ) -> None:
        queue = getattr(self, "koi_zipmod_mod_check_queue", None)
        if queue is None:
            finalize_operation()
            return
        accepted, add_rejected, added, already = _prepare_cards_for_mod_check_queue(
            self,
            list(accepted_paths or []),
            card_metadata=dict(metadata or {}),
            trusted_existing=True,
        )
        scan_rejected_list = list(scan_rejected or [])
        errors_list = list(errors or [])
        dialog.begin_queue_add(len(added))
        if not added:
            queue.ensure_placeholder()
            update_mod_check_queue_status(self)
            log_folder_result(
                accepted,
                add_rejected,
                scan_rejected_list,
                errors_list,
                added,
                already,
            )
            finalize_operation()
            return

        queue.remove_placeholder()
        old_updates = queue.updatesEnabled()
        queue.setUpdatesEnabled(False)
        state = {"offset": 0}

        def restore_queue_updates() -> None:
            queue.setUpdatesEnabled(old_updates)
            if old_updates:
                queue.viewport().update()

        def add_next_batch() -> None:
            if operation_finished:
                restore_queue_updates()
                return
            start = int(state["offset"])
            end = min(len(added), start + CARD_FOLDER_QUEUE_ADD_BATCH_SIZE)
            try:
                queue.append_prepared_queue_paths(
                    added[start:end],
                    emit_changed=False,
                )
            except Exception as exc:
                restore_queue_updates()
                finalize_operation()
                QMessageBox.warning(
                    self,
                    tr("modrepo.card_folder_scan.title"),
                    tr("modrepo.card_folder_scan.failed", value1=exc),
                )
                return
            state["offset"] = end
            dialog.update_queue_add(end, len(added))
            if end < len(added):
                QTimer.singleShot(1, add_next_batch)
                return

            restore_queue_updates()
            queue.ensure_placeholder()
            queue.queueChanged.emit()
            update_mod_check_queue_status(self)
            log_folder_result(
                accepted,
                add_rejected,
                scan_rejected_list,
                errors_list,
                added,
                already,
            )
            finalize_operation()

        QTimer.singleShot(1, add_next_batch)

    def finish_scan(
        accepted_paths,
        metadata,
        rejected,
        errors,
        cancelled,
    ) -> None:
        thread.quit()
        if cancelled:
            finalize_operation()
            return
        start_chunked_queue_add(
            accepted_paths,
            metadata,
            rejected,
            errors,
        )

    def fail_scan(error: str) -> None:
        thread.quit()
        finalize_operation()
        QMessageBox.warning(
            self,
            tr("modrepo.card_folder_scan.title"),
            tr("modrepo.card_folder_scan.failed", value1=error),
        )

    def cleanup_thread() -> None:
        if getattr(self, "koi_zipmod_card_folder_scan_thread", None) is thread:
            self.koi_zipmod_card_folder_scan_thread = None
            self.koi_zipmod_card_folder_scan_worker = None
        if getattr(self, "koi_zipmod_card_folder_scan_bridge", None) is bridge:
            self.koi_zipmod_card_folder_scan_bridge = None
        bridge.deleteLater()
        thread.deleteLater()

    worker.progress.connect(dialog.update_progress, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.receive_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.receive_failed, Qt.ConnectionType.QueuedConnection)
    bridge.scanFinished.connect(finish_scan)
    bridge.scanFailed.connect(fail_scan)
    dialog.cancelRequested.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
    thread.started.connect(worker.run)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(
        bridge.receive_thread_finished,
        Qt.ConnectionType.QueuedConnection,
    )
    bridge.scanThreadFinished.connect(cleanup_thread)
    self.koi_zipmod_operation_busy = True
    update_mod_check_queue_status(self)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    thread.start()


def update_mod_check_queue_status(self) -> None:
    item_count = _mod_check_queue_item_count(self)
    label = getattr(self, "koi_zipmod_mod_check_queue_status", None)
    if label is not None:
        label.setText(tr("modrepo.update_mod_check_queue_status.text_4d0a974abd", value1=item_count))
        _fit_zipmod_badge_label(label)
    busy = bool(getattr(self, "koi_zipmod_operation_busy", False))
    has_items = item_count > 0
    has_global_index = _global_zipmod_index_available(self)
    reports = getattr(self, "koi_zipmod_mod_check_reports", {}) or {}
    has_current_reports = False
    # Every control that consumes reports is disabled while busy.  Avoid an
    # otherwise pointless full queue traversal at task startup/teardown.
    if not busy and has_items and len(reports) >= item_count:
        current_keys = {
            _path_match_key(path) for path in mod_check_queue_paths(self)
        }
        has_current_reports = bool(current_keys) and all(
            key in reports for key in current_keys
        )

    check_button = getattr(self, "koi_zipmod_mod_check_button", None)
    if check_button is not None:
        check_enabled = (not busy) and has_items and has_global_index
        check_button.setEnabled(check_enabled)
        if busy:
            check_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_bf15dd3066"))
        elif not has_items:
            check_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_966bb368e9"))
        elif not has_global_index:
            check_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_fdfd226d24"))
        else:
            check_button.setToolTip("")

    copy_button = getattr(self, "koi_zipmod_mod_copy_button", None)
    if copy_button is not None:
        copy_enabled = (not busy) and has_items and has_current_reports
        copy_button.setEnabled(copy_enabled)
        if busy:
            copy_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_bf15dd3066"))
        elif not has_items:
            copy_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_966bb368e9"))
        elif not has_current_reports:
            copy_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_c5b1ff6fcf"))
        else:
            copy_button.setToolTip("")

    clear_button = getattr(self, "koi_zipmod_mod_queue_clear_button", None)
    if clear_button is not None:
        clear_button.setEnabled((not busy) and has_items)

    for game in ("kk", "kks"):
        button = getattr(self, f"koi_zipmod_add_{game}_cards_button", None)
        if button is None:
            continue
        roots = _configured_character_card_roots(self, game)
        button.setEnabled((not busy) and bool(roots))
        if busy:
            button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_bf15dd3066"))
        elif roots:
            button.setToolTip(
                tr("modrepo.update_mod_check_queue_status.text_187a96fa55", value1=game.upper())
            )
        else:
            button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_e235161dad", value1=game.upper()))

    export_missing_button = getattr(self, "koi_zipmod_export_missing_list_button", None)
    if export_missing_button is not None:
        export_missing_button.setEnabled(
            (not busy) and has_items and has_current_reports
        )
        if busy:
            export_missing_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_bf15dd3066"))
        elif not has_items:
            export_missing_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_966bb368e9"))
        elif not has_current_reports:
            export_missing_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_c5b1ff6fcf"))
        else:
            export_missing_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_2b885bdcc0"))

    import_missing_button = getattr(self, "koi_zipmod_import_missing_list_button", None)
    if import_missing_button is not None:
        import_missing_button.setEnabled((not busy) and has_global_index)
        if busy:
            import_missing_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_bf15dd3066"))
        elif not has_global_index:
            import_missing_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_fdfd226d24"))
        else:
            import_missing_button.setToolTip(
                tr("modrepo.update_mod_check_queue_status.text_1ea9e1ed48")
            )


def clear_mod_check_queue(self) -> None:
    queue = getattr(self, "koi_zipmod_mod_check_queue", None)
    if queue is not None:
        queue.clear_queue()
    if hasattr(self, "koi_zipmod_mod_check_queue_metadata"):
        self.koi_zipmod_mod_check_queue_metadata.clear()
    if hasattr(self, "koi_zipmod_mod_check_reports"):
        self.koi_zipmod_mod_check_reports.clear()
    self.koi_zipmod_mod_usage_rows = []
    refresh_mod_usage_table(self)
    update_mod_check_queue_status(self)
    _log_zipmod_report(self, tr("modrepo.clear_mod_check_queue.text_e9f5e7d644"), tr("modrepo.clear_mod_check_queue.text_c08849697d"))


def _queue_card_game(self, path: str | Path) -> str:
    metadata = _mod_check_queue_metadata_for_path(self, path)
    game = str(metadata.get("game", "") or "").strip().lower()
    if game in {"kk", "kks"}:
        return game
    game = _game_from_configured_path(self, path)
    if game in {"kk", "kks"}:
        return game
    return _preferred_mod_target_game(self)


def _preferred_mod_target_game(self) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    current = str(getattr(self, "koi_manage_current_game", "") or "kk").strip().lower()
    kk_mods = str(cfg.get("kk_mods", "") or "").strip()
    kks_mods = str(cfg.get("kks_mods", "") or "").strip()
    if current in {"kk", "kks"} and str(cfg.get(f"{current}_mods", "") or "").strip():
        return current
    if kks_mods and not kk_mods:
        return "kks"
    if kk_mods and not kks_mods:
        return "kk"
    return current if current in {"kk", "kks"} else "kk"


class _ModCheckQueuePreparation(QObject):
    """Build queue jobs incrementally on the GUI thread.

    QListWidget may only be read from its owning thread.  Large queues are
    therefore prepared in bounded event-loop turns before the parser worker is
    started, keeping paint and cancel events responsive.
    """

    progressChanged = Signal(int, int, str)
    completed = Signal(object, object)
    cancelled = Signal()
    failed = Signal(str)

    def __init__(
        self,
        page,
        *,
        queue,
        item_count: int,
        fallback_game: str,
        kk_mods: str,
        kks_mods: str,
        primary_repo: str,
        repo_sources,
        batch_size: int = MOD_CHECK_QUEUE_PREPARE_BATCH_SIZE,
    ):
        super().__init__(page)
        self.page = page
        self.queue = queue
        self.item_count = max(0, int(item_count))
        self.fallback_game = str(fallback_game or "kk")
        self.kk_mods = str(kk_mods or "")
        self.kks_mods = str(kks_mods or "")
        self.primary_repo = str(primary_repo or "")
        self.repo_sources = list(repo_sources or [])
        self.batch_size = max(1, int(batch_size or 1))
        self.offset = 0
        self.jobs: list[dict[str, object]] = []
        self.paths: list[str] = []
        self.cancel_requested = False
        self.finished = False

    @Slot()
    def start(self) -> None:
        if self.finished:
            return
        self.progressChanged.emit(
            0,
            self.item_count,
            tr(
                "modrepo.check_queue_prepare.progress",
                value1=0,
                value2=self.item_count,
            ),
        )
        QTimer.singleShot(0, self._prepare_next_batch)

    @Slot()
    def cancel(self) -> None:
        self.cancel_requested = True

    def _metadata_game(self, metadata: dict[str, str], path: str) -> str:
        game = str(metadata.get("game", "") or "").strip().lower()
        if game in {"kk", "kks"}:
            return game
        card_type = str(metadata.get("card_type", "") or "").strip().lower()
        if card_type == "kks_character":
            return "kks"
        if card_type in {
            "kk_character",
            "kk_character_sp",
            "kk_character_steam",
        }:
            return "kk"
        game = _game_from_configured_path(self.page, path)
        return game if game in {"kk", "kks"} else ""

    @Slot()
    def _prepare_next_batch(self) -> None:
        if self.finished:
            return
        if self.cancel_requested:
            self.finished = True
            self.cancelled.emit()
            return
        try:
            end = min(self.item_count, self.offset + self.batch_size)
            placeholder = getattr(
                self.queue, "PLACEHOLDER_MARK", "__queue_placeholder__"
            )
            for index in range(self.offset, end):
                item = self.queue.item(index)
                if item is None:
                    continue
                raw_path = item.data(Qt.ItemDataRole.UserRole)
                if raw_path == placeholder:
                    continue
                path = str(raw_path or "").strip()
                if not path:
                    continue
                metadata = _mod_check_queue_metadata_for_path(self.page, path)
                game = self._metadata_game(metadata, path)
                file_type = str(
                    metadata.get("file_type", "") or ""
                ).strip().lower()
                target_game = game or self.fallback_game
                # KKS loads KK zipmods. If KK has no configured Mods folder,
                # treat the sole KKS target as the effective game target so
                # indexing and dependency checks use the KKS global source.
                if target_game == "kk" and not self.kk_mods and self.kks_mods:
                    target_game = "kks"
                self.paths.append(path)
                self.jobs.append(
                    {
                        "path": path,
                        "game": target_game if target_game in {"kk", "kks"} else game,
                        "file_type": file_type,
                        "fallback_game": self.fallback_game,
                        "kk_mods": self.kk_mods,
                        "kks_mods": self.kks_mods,
                        "mods": (
                            self.kk_mods
                            if target_game == "kk"
                            else self.kks_mods
                        ),
                        "repo": self.primary_repo,
                        "repo_sources": self.repo_sources,
                    }
                )
            self.offset = end
            self.progressChanged.emit(
                self.offset,
                self.item_count,
                tr(
                    "modrepo.check_queue_prepare.progress",
                    value1=self.offset,
                    value2=self.item_count,
                ),
            )
        except Exception as exc:
            self.finished = True
            self.failed.emit(str(exc))
            return

        if self.offset < self.item_count:
            QTimer.singleShot(0, self._prepare_next_batch)
            return
        self.finished = True
        self.completed.emit(self.jobs, self.paths)


def check_mod_check_queue(self) -> None:
    queue = getattr(self, "koi_zipmod_mod_check_queue", None)
    item_count = _mod_check_queue_item_count(self)
    if queue is None or item_count <= 0:
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.check_mod_check_queue.text_5a80e0f57f"))
        return
    if not _global_zipmod_index_available(self):
        update_mod_check_queue_status(self)
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.check_mod_check_queue.text_aae47e9be4"))
        return
    if _zipmod_repository_busy(self):
        QMessageBox.information(
            self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.check_mod_check_queue.text_bd6f3a2416")
        )
        return

    cfg = getattr(self, "koi_paths", {}) or {}
    fallback_game = _preferred_mod_target_game(self)
    if fallback_game not in {"kk", "kks"}:
        fallback_game = "kk"
    repo_sources = _configured_mod_repositories(cfg)
    primary_repo = str(repo_sources[0].get("root", "") or "") if repo_sources else ""
    kk_mods = str(cfg.get("kk_mods", "") or "")
    kks_mods = str(cfg.get("kks_mods", "") or "")
    progress = QProgressDialog(tr("modrepo.check_mod_check_queue.text_52e841b538"), tr("modrepo.check_mod_check_queue.text_4d0b4688c7"), 0, item_count, self)
    progress.setWindowTitle(tr("modrepo.workbench.queue"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    preparation = _ModCheckQueuePreparation(
        self,
        queue=queue,
        item_count=item_count,
        fallback_game=fallback_game,
        kk_mods=kk_mods,
        kks_mods=kks_mods,
        primary_repo=primary_repo,
        repo_sources=repo_sources,
    )
    self.koi_zipmod_mod_check_preparation = preparation
    self.koi_zipmod_mod_check_progress = progress
    _set_zipmod_repository_busy(self, True, tr("modrepo.check_mod_check_queue.text_f621c33564"))
    progress.canceled.connect(preparation.cancel)
    preparation.progressChanged.connect(
        lambda current, total, message: _update_mod_check_preparation_progress(
            progress, current, total, message
        )
    )

    def clear_preparation() -> None:
        if getattr(self, "koi_zipmod_mod_check_preparation", None) is preparation:
            self.koi_zipmod_mod_check_preparation = None
        preparation.deleteLater()

    def cancel_preparation() -> None:
        clear_preparation()
        progress.close()
        self.koi_zipmod_mod_check_progress = None
        _set_zipmod_repository_busy(self, False)

    def fail_preparation(error: str) -> None:
        clear_preparation()
        progress.close()
        self.koi_zipmod_mod_check_progress = None
        _set_zipmod_repository_busy(self, False)
        QMessageBox.warning(
            self,
            tr("modrepo.on_thread_finished.text_9fe494e79c"),
            str(error or tr("modrepo.on_failed.text_daf4d45b03")),
        )

    def start_worker(jobs, prepared_paths) -> None:
        if progress.wasCanceled():
            cancel_preparation()
            return
        clear_preparation()
        thread = QThread(self)
        worker = create_mod_check_queue_worker(self, list(jobs or []))
        worker.moveToThread(thread)
        bridge = _ZipmodModCheckQueueUiBridge(self, progress, thread)
        progress.canceled.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
        thread.started.connect(worker.run)
        worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(
            bridge.on_thread_finished, Qt.ConnectionType.QueuedConnection
        )
        self.koi_zipmod_mod_check_active_paths = list(prepared_paths or [])
        self.koi_zipmod_mod_check_thread = thread
        self.koi_zipmod_mod_check_worker = worker
        self.koi_zipmod_mod_check_bridge = bridge
        progress.setLabelText(tr("modrepo.check_mod_check_queue.text_52e841b538"))
        progress.setValue(0)
        QTimer.singleShot(0, thread.start)

    preparation.completed.connect(start_worker)
    preparation.cancelled.connect(cancel_preparation)
    preparation.failed.connect(fail_preparation)
    QTimer.singleShot(25, preparation.start)


def _update_mod_check_preparation_progress(
    progress: QProgressDialog,
    current: int,
    total: int,
    message: str,
) -> None:
    total = max(1, int(total or 0))
    progress.setRange(0, total)
    progress.setValue(min(max(0, int(current or 0)), total))
    progress.setLabelText(str(message or ""))


def _cleanup_mod_check_queue_thread(self, thread: QThread) -> None:
    if getattr(self, "koi_zipmod_mod_check_thread", None) is thread:
        self.koi_zipmod_mod_check_thread = None
        self.koi_zipmod_mod_check_worker = None
        self.koi_zipmod_mod_check_bridge = None
        self.koi_zipmod_mod_check_progress = None
        self.koi_zipmod_mod_check_active_paths = None


def _apply_mod_check_queue_result(self, payload) -> None:
    data = dict(payload or {}) if isinstance(payload, dict) else {}
    reports = dict(data.get("reports") or {})
    errors = list(data.get("errors") or [])
    processed = int(data.get("processed") or len(reports))
    total = int(data.get("total") or processed)
    cancelled = bool(data.get("cancelled"))
    total_required = int(data.get("total_required") or 0)
    total_missing = int(data.get("total_missing") or 0)
    total_available = int(data.get("total_available") or 0)
    total_not_found = int(data.get("total_not_found") or 0)
    lines = list(data.get("lines") or [tr("modrepo.run.text_0a538338fc"), ""])
    self.koi_zipmod_mod_check_reports = reports
    summary = [
        tr("modrepo.apply_mod_check_queue_result.text_02a55d0c8b", value1=processed, value2=total)
        if not cancelled
        else tr("modrepo.apply_mod_check_queue_result.text_0842b5c97d", value1=processed, value2=total),
        tr("modrepo.apply_mod_check_queue_result.text_58484933fe", value1=total_required, value2=total_missing, value3=total_available, value4=total_not_found),
    ]
    if errors:
        summary.append(tr("modrepo.apply_mod_check_queue_result.text_432e1a9cc9", value1=len(errors)))
        summary.extend(f"- {line}" for line in errors[:12])
    _log_zipmod_report(self, [*summary, "", *lines], tr("modrepo.clear_mod_check_queue.text_c08849697d"))
    paths = list(data.get("queue_paths") or []) or mod_check_queue_paths(self)
    usage_rows = data.get("usage_rows")
    self.koi_zipmod_mod_usage_rows = (
        list(usage_rows)
        if isinstance(usage_rows, list)
        else _build_mod_usage_rows_from_reports(self, paths, reports)
    )
    refresh_mod_usage_table(self)
    _show_zipmod_mod_usage_table(self)
    logger = getattr(self, "log", None)
    if callable(logger):
        for text in list(data.get("report_logs") or []):
            logger(str(text))
    QMessageBox.information(
        self, tr("modrepo.copy_available_mods_from_mod_check_queue.text_33246f6a5e") if not cancelled else tr("modrepo.apply_mod_check_queue_result.text_a5ffdc95ee"), "\n".join(summary[:4])
    )
    update_mod_check_queue_status(self)


def _queue_report_zipmod_author(report, req, path: Path) -> str:
    req_key = str(getattr(req, "guid", "") or "").strip().lower()
    repo_index = getattr(report, "repo_index", {}) or {}
    hit = lookup_zipmod_hit(repo_index, req_key) if req_key and repo_index else None
    if hit is not None:
        info = getattr(hit, "info", None)
        author = str(getattr(info, "author", "") or "").strip()
        if author:
            return author
    manifest = read_zipmod_manifest(path)
    return str((manifest or {}).get("author") or "").strip()


def _zipmod_author_from_path(path: Path) -> str:
    manifest = read_zipmod_manifest(path)
    return str((manifest or {}).get("author") or "").strip()


def _available_mod_sources_from_queue_report(
    report, allowed_items: set[tuple[str, str, str]] | None = None
) -> list[tuple[Path, str, str]]:
    sources: list[tuple[Path, str, str]] = []
    seen: set[str] = set()
    if report is None:
        return sources
    allowed = {
        (
            str(kind or "").strip().lower(),
            str(value or "").strip().lower(),
            str(folder or AUTHOR_ORGANIZE_FOLDER).strip() or AUTHOR_ORGANIZE_FOLDER,
        )
        for kind, value, folder in (allowed_items or set())
        if str(kind or "").strip() and str(value or "").strip()
    }
    card_type = str(getattr(report, "card_type", "") or "").strip().lower()
    for req in getattr(report, "available", []) or []:
        req_key = str(getattr(req, "guid", "") or "").strip().lower()
        target_folder = _target_folder_for_mod_requirement(
            card_type, str(getattr(req, "source", "") or "")
        )
        if allowed and ("guid", req_key, target_folder) not in allowed:
            continue
        resolution = (
            report.resolution_for(getattr(req, "guid", ""))
            if hasattr(report, "resolution_for")
            else None
        )
        raw = (
            str(getattr(resolution, "path", "") or "") if resolution is not None else ""
        )
        if not raw:
            continue
        path = Path(raw)
        key = f"{_path_match_key(path)}|{target_folder}"
        if path.is_file() and key not in seen:
            seen.add(key)
            sources.append(
                (path, _queue_report_zipmod_author(report, req, path), target_folder)
            )
    for req in getattr(report, "not_found", []) or []:
        req_key = str(getattr(req, "guid", "") or "").strip().lower()
        target_folder = _target_folder_for_mod_requirement(
            card_type, str(getattr(req, "source", "") or "")
        )
        if allowed and ("guid", req_key, target_folder) not in allowed:
            continue
        resolution = (
            report.resolution_for(getattr(req, "guid", ""))
            if hasattr(report, "resolution_for")
            else None
        )
        if str(getattr(resolution, "status", "") or "").strip().lower() != "guid_only":
            continue
        raw = (
            str(getattr(resolution, "path", "") or "") if resolution is not None else ""
        )
        if not raw:
            continue
        path = Path(raw)
        key = f"{_path_match_key(path)}|{target_folder}"
        if path.is_file() and key not in seen:
            seen.add(key)
            sources.append(
                (path, _queue_report_zipmod_author(report, req, path), target_folder)
            )
    for shader_req in getattr(report, "shader_required", []) or []:
        shader_name = str(getattr(shader_req, "shader_name", "") or "").strip()
        shader_key = shader_name.lower()
        if allowed and ("shader", shader_key, AUTHOR_ORGANIZE_FOLDER) not in allowed:
            continue
        resolution = (
            report.shader_resolution_for(shader_name)
            if hasattr(report, "shader_resolution_for")
            else None
        )
        if str(getattr(resolution, "status", "") or "").strip().lower() != "available":
            continue
        raw = str(getattr(resolution, "path", "") or "")
        if not raw:
            continue
        path = Path(raw)
        key = f"{_path_match_key(path)}|{AUTHOR_ORGANIZE_FOLDER}"
        if path.is_file() and key not in seen:
            seen.add(key)
            sources.append(
                (path, _zipmod_author_from_path(path), AUTHOR_ORGANIZE_FOLDER)
            )
    return sources


def _available_mod_author_target(
    mods_dir: str | Path, author: str, target_folder: str = AUTHOR_ORGANIZE_FOLDER
) -> Path:
    folder = (
        str(target_folder or AUTHOR_ORGANIZE_FOLDER).strip() or AUTHOR_ORGANIZE_FOLDER
    )
    return Path(mods_dir) / folder / _author_folder_name(author)


def _format_copy_available_groups(
    groups: dict[str, dict], *, limit: int = 12
) -> list[str]:
    lines: list[str] = []
    values = list(groups.values())
    for group in values[:limit]:
        lines.append(
            tr("modrepo.format_copy_available_groups.text_d05ccabe7a", value1=group['label'], value2=len(group['sources']), value3=group['target'])
        )
    remaining = len(values) - limit
    if remaining > 0:
        lines.append(tr("modrepo.format_copy_available_groups.text_f3703f6a53", value1=remaining))
    return lines


def copy_available_mods_from_mod_check_queue(self) -> None:
    paths = mod_check_queue_paths(self)
    reports = getattr(self, "koi_zipmod_mod_check_reports", {}) or {}
    if not paths:
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.check_mod_check_queue.text_5a80e0f57f"))
        return
    if not reports:
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.copy_available_mods_from_mod_check_queue.text_1e96bf6e0e"))
        return
    current_keys = {_path_match_key(path) for path in paths}
    if not current_keys or not all(key in reports for key in current_keys):
        update_mod_check_queue_status(self)
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.copy_available_mods_from_mod_check_queue.text_156595492b"))
        return

    scoped_rows, has_selection = _mod_usage_rows_for_current_scope(self)
    selected_copy_items_by_card: dict[str, set[tuple[str, str, str]]] = {}
    if has_selection:
        for row in scoped_rows:
            if normalize_local_status(row.get("local_status")) not in COPYABLE_LOCAL_STATUSES:
                continue
            card_key = _path_match_key(row.get("card_path", ""))
            guid = str(row.get("guid", "") or "").strip().lower()
            shader_name = str(row.get("shader_name", "") or "").strip().lower()
            target_folder = (
                str(row.get("target_folder", "") or AUTHOR_ORGANIZE_FOLDER).strip()
                or AUTHOR_ORGANIZE_FOLDER
            )
            if card_key and guid:
                selected_copy_items_by_card.setdefault(card_key, set()).add(
                    ("guid", guid, target_folder)
                )
            elif card_key and shader_name:
                selected_copy_items_by_card.setdefault(card_key, set()).add(
                    ("shader", shader_name, target_folder)
                )
        if not selected_copy_items_by_card:
            QMessageBox.information(
                self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.copy_available_mods_from_mod_check_queue.text_5d57d1387b")
            )
            return

    groups: dict[str, dict] = {}
    skipped: list[str] = []
    missing_mods_games: set[str] = set()
    for path in paths:
        card_key = _path_match_key(path)
        if has_selection and card_key not in selected_copy_items_by_card:
            continue
        report = reports.get(_path_match_key(path))
        allowed_items = (
            selected_copy_items_by_card.get(card_key) if has_selection else None
        )
        available_sources = _available_mod_sources_from_queue_report(
            report, allowed_items
        )
        if not available_sources:
            skipped.append(tr("modrepo.copy_available_mods_from_mod_check_queue.text_b80890918f", value1=Path(path).name))
            continue
        game = (
            str(getattr(report, "game", "") or _queue_card_game(self, path))
            .strip()
            .lower()
        )
        mods, _repo = _paths_for_game(self, game)
        if not mods:
            missing_mods_games.add(
                game.upper() if game in {"kk", "kks"} else (game or tr("modrepo.copy_available_mods_from_mod_check_queue.text_7e390df7b7"))
            )
            skipped.append(
                tr("modrepo.copy_available_mods_from_mod_check_queue.text_f47347ebaf", value1=Path(path).name, value2=game.upper() if game else tr("modrepo.copy_available_mods_from_mod_check_queue.text_c8093ed64a"))
            )
            continue
        for src, author, target_folder in available_sources:
            target = _available_mod_author_target(mods, author, target_folder)
            author_folder = target.name
            label = f"{game.upper()} Mods/{target_folder}/{author_folder}"
            group_key = _path_match_key(target)
            group = groups.setdefault(
                group_key,
                {"target": target, "label": label, "sources": [], "source_keys": set()},
            )
            src_key = _path_match_key(src)
            if src_key and src_key not in group["source_keys"]:
                group["source_keys"].add(src_key)
                group["sources"].append(src)

    if not groups:
        message = (
            tr("modrepo.copy_available_mods_from_mod_check_queue.text_5d57d1387b")
            if has_selection
            else tr("modrepo.copy_available_mods_from_mod_check_queue.text_6d37191c3b")
        )
        if missing_mods_games:
            message = (
                tr("modrepo.copy_available_mods_from_mod_check_queue.text_e651a6d0be")
                + "\n".join(f"- {name} Mods" for name in sorted(missing_mods_games))
            )
        if skipped:
            message += "\n\n" + "\n".join(skipped[:12])
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), message)
        return

    scope_text = tr("modrepo.copy_available_mods_from_mod_check_queue.text_0a6f93e18b") if has_selection else tr("modrepo.copy_available_mods_from_mod_check_queue.text_e75c5d6b25")
    lines = [tr("modrepo.copy_available_mods_from_mod_check_queue.text_55a4c6b759", value1=scope_text), ""]
    total_sources = 0
    for group in groups.values():
        total_sources += len(group["sources"])
    lines.extend(_format_copy_available_groups(groups))
    if missing_mods_games:
        lines.extend(
            [
                "",
                tr("modrepo.copy_available_mods_from_mod_check_queue.text_261621fe63"),
                *[tr("modrepo.copy_available_mods_from_mod_check_queue.text_a0dec1bf86", value1=name) for name in sorted(missing_mods_games)],
            ]
        )
    if skipped:
        lines.extend(
            [
                "",
                tr("modrepo.copy_available_mods_from_mod_check_queue.text_3834f714ed", value1=len(skipped)),
                *[f"- {line}" for line in skipped[:8]],
            ]
        )
    lines.extend(
        [
            "",
            tr("modrepo.copy_available_mods_from_mod_check_queue.text_81ee4e1894", value1=total_sources),
            tr("modrepo.copy_available_mods_from_mod_check_queue.text_d445a65e15", value1=AUTHOR_ORGANIZE_FOLDER, value2=SCENE_AUTHOR_ORGANIZE_FOLDER),
            tr("modrepo.copy_available_mods_from_mod_check_queue.text_a31e3f2935"),
            "",
            tr("modrepo.copy_available_mods_from_mod_check_queue.text_9bc048ac21"),
        ]
    )
    if (
        QMessageBox.question(
            self,
            tr("modrepo.copy_available_mods_from_mod_check_queue.text_3c897659a0"),
            "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        != QMessageBox.StandardButton.Yes
    ):
        return

    copied = 0
    skipped_existing = 0
    errors: list[str] = []
    result_lines = [tr("modrepo.copy_available_mods_from_mod_check_queue.text_23a28ad0bd"), ""]
    for group in groups.values():
        group_copied, group_skipped, group_errors = _copy_files_skip_existing(
            group["sources"], group["target"]
        )
        copied += group_copied
        skipped_existing += len(group_skipped)
        errors.extend(group_errors)
        result_lines.append(
            tr("modrepo.copy_available_mods_from_mod_check_queue.text_de15ebb468", value1=group['label'], value2=group_copied, value3=len(group_skipped), value4=group['target'])
        )
    if missing_mods_games:
        result_lines.extend(
            [
                "",
                tr("modrepo.copy_available_mods_from_mod_check_queue.text_261621fe63"),
                *[tr("modrepo.copy_available_mods_from_mod_check_queue.text_a0dec1bf86", value1=name) for name in sorted(missing_mods_games)],
            ]
        )
    if skipped:
        result_lines.extend(
            ["", tr("modrepo.copy_available_mods_from_mod_check_queue.text_547495980e"), *[f"- {line}" for line in skipped[:12]]]
        )
    if errors:
        result_lines.extend(["", tr("modrepo.copy_available_mods_from_mod_check_queue.text_60c44c4287"), *[f"- {line}" for line in errors[:12]]])
    _log_zipmod_report(self, result_lines)
    QMessageBox.information(
        self, tr("modrepo.copy_available_mods_from_mod_check_queue.text_33246f6a5e"), tr("modrepo.copy_available_mods_from_mod_check_queue.text_ec0c3b98bc", value1=copied, value2=skipped_existing)
    )


def _configured_character_card_roots(self, game: str) -> list[Path]:
    cfg = getattr(self, "koi_paths", {}) or {}
    game_key = str(game or "").strip().lower()
    roots: list[Path] = []
    seen: set[str] = set()
    for key in ("female", "male"):
        raw = str(cfg.get(f"{game_key}_{key}", "") or "").strip()
        if not raw:
            continue
        path = Path(raw)
        if not path.is_dir():
            continue
        match_key = _path_match_key(path)
        if match_key in seen:
            continue
        seen.add(match_key)
        roots.append(path)
    return roots


def configured_card_directory_roots(
    self, game: str, card_kind: str
) -> list[Path]:
    """Return configured card roots without scanning their contents."""
    cfg = getattr(self, "koi_paths", {}) or {}
    game_key = str(game or "").strip().lower()
    kind_key = str(card_kind or "").strip().lower()
    if game_key not in {"kk", "kks"}:
        return []
    if kind_key == "character":
        keys = (f"{game_key}_female", f"{game_key}_male")
    elif kind_key in {"coordinate", "scene"}:
        keys = (f"{game_key}_{kind_key}",)
    else:
        return []

    roots: list[Path] = []
    seen: set[str] = set()
    for key in keys:
        raw = str(cfg.get(key, "") or "").strip()
        if not raw:
            continue
        path = Path(raw)
        try:
            if not path.is_dir():
                continue
        except OSError:
            continue
        match_key = _path_match_key(path)
        if match_key in seen:
            continue
        seen.add(match_key)
        roots.append(path)
    return roots


def add_configured_card_directory_to_mod_check_queue(
    self, game: str, card_kind: str
) -> None:
    """Add one explicit configured card source through the cancellable scanner."""
    game_key = str(game or "").strip().lower()
    kind_key = str(card_kind or "").strip().lower()
    roots = configured_card_directory_roots(self, game_key, kind_key)
    if not roots:
        QMessageBox.information(
            self,
            tr("mod_completion.source.unavailable_title"),
            tr(
                "mod_completion.source.unavailable",
                game=game_key.upper(),
                kind=tr(f"mod_completion.source.kind.{kind_key}"),
            ),
        )
        return
    add_card_folders_to_mod_check_queue(self, roots)


def _character_png_paths_from_roots(roots: list[Path]) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for root in roots:
        try:
            iterator = root.rglob("*.png")
        except Exception:
            continue
        for path in iterator:
            try:
                if not path.is_file():
                    continue
                key = _path_match_key(path)
                if key in seen:
                    continue
                seen.add(key)
                paths.append(str(path))
            except Exception:
                continue
    return sorted(paths, key=lambda item: item.lower())


def add_game_character_cards_to_mod_check_queue(self, game: str) -> None:
    game_key = str(game or "").strip().lower()
    if game_key not in {"kk", "kks"}:
        game_key = "kk"
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return

    roots = _configured_character_card_roots(self, game_key)
    if not roots:
        QMessageBox.information(
            self,
            tr("modrepo.check_mod_check_queue.text_ab3656a956"),
            tr("modrepo.add_game_character_cards_to_mod_check_queue.text_9ef706a5fb", value1=game_key.upper()),
        )
        return

    paths = _character_png_paths_from_roots(roots)
    if not paths:
        QMessageBox.information(
            self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_b0c1a2b006", value1=game_key.upper())
        )
        return
    if len(paths) >= 500:
        if (
            QMessageBox.question(
                self,
                tr("modrepo.add_game_character_cards_to_mod_check_queue.text_cd2bfb66b7"),
                tr("modrepo.add_game_character_cards_to_mod_check_queue.text_f84474f1b3", value1=len(paths), value2=game_key.upper()),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

    metadata = {path: {"game": game_key, "file_type": "character"} for path in paths}
    accepted, rejected = add_cards_to_mod_check_queue(
        self,
        paths,
        source_label=tr("modrepo.add_game_character_cards_to_mod_check_queue.text_2a8290ee07", value1=game_key.upper()),
        card_metadata=metadata,
    )
    set_workbench_face = getattr(self, "koi_zipmod_set_workbench_face", None)
    if callable(set_workbench_face):
        set_workbench_face(0, animated=False)
    update_mod_check_queue_status(self)
    QMessageBox.information(
        self,
        tr("modrepo.add_game_character_cards_to_mod_check_queue.text_e66e348ccc"),
        tr("modrepo.add_game_character_cards_to_mod_check_queue.text_fe9e0fa90d", value1=len(paths), value2=len(accepted), value3=len(rejected)),
    )


class _ZipmodModCheckQueueWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        jobs: list[dict[str, str]],
        parse_workers: int | None = None,
        scene_parse_workers: int | None = None,
    ):
        super().__init__()
        self.jobs = list(jobs or [])
        self.cancelled = False
        self.collect_plugin_records = False
        self.collect_report_logs = False
        self.use_fast_requirements = True
        self.use_structured_fast_fallback = True
        self.use_process_parser = True
        self.parse_workers = normalize_mod_check_queue_parse_workers(parse_workers)
        self.scene_parse_workers = normalize_mod_check_queue_scene_parse_workers(
            scene_parse_workers
        )
        self.progress_emit_interval = 0.35
        self._scene_extra_sizes: dict[str, int] = {}
        self._job_file_sizes: dict[str, int] = {}

    def cancel(self) -> None:
        self.cancelled = True

    def _card_signature(self, path: str, file_type: str = "") -> str:
        try:
            stat = Path(path).stat()
            return f"{Path(path).resolve(strict=False)}|{int(stat.st_size)}|{int(stat.st_mtime_ns)}|{str(file_type or '').strip().lower()}"
        except Exception:
            return f"{path or ''}|{str(file_type or '').strip().lower()}"

    def _cache_requirements_for_card(
        self,
        path: str,
        required: list,
        plugin_records: list | None = None,
        shader_requirements: list | None = None,
        *,
        plugin_records_collected: bool = False,
        file_type: str = "",
    ) -> None:
        signature = self._card_signature(path, file_type)
        with _MOD_CHECK_CARD_DEP_CACHE_LOCK:
            if len(_MOD_CHECK_CARD_DEP_CACHE) >= _MOD_CHECK_CARD_DEP_CACHE_LIMIT:
                try:
                    for key in list(_MOD_CHECK_CARD_DEP_CACHE.keys())[
                        : max(1, _MOD_CHECK_CARD_DEP_CACHE_LIMIT // 4)
                    ]:
                        _MOD_CHECK_CARD_DEP_CACHE.pop(key, None)
                except Exception:
                    _MOD_CHECK_CARD_DEP_CACHE.clear()
            _MOD_CHECK_CARD_DEP_CACHE[signature] = {
                "required": list(required or []),
                "plugin_records": list(plugin_records or []),
                "shader_requirements": list(shader_requirements or []),
                "plugin_records_collected": bool(plugin_records_collected),
            }

    def _fast_card_data_for_card(self, path: str) -> list:
        return parse_card_mod_requirements_fast(
            path, use_structured_fallback=bool(self.use_structured_fast_fallback)
        )

    def _fast_requirements_for_card(self, path: str) -> list:
        return self._fast_card_data_for_card(path)

    def _requirements_for_card(
        self, path: str, file_type: str = ""
    ) -> tuple[list, list, list]:
        file_type = str(file_type or "").strip().lower()
        signature = self._card_signature(path, file_type)
        with _MOD_CHECK_CARD_DEP_CACHE_LOCK:
            cached = _MOD_CHECK_CARD_DEP_CACHE.get(signature)
        if isinstance(cached, dict):
            required = list(cached.get("required") or [])
            shader_requirements = list(cached.get("shader_requirements") or [])
            plugin_records = []
            if self.collect_plugin_records:
                if bool(cached.get("plugin_records_collected")):
                    plugin_records = list(cached.get("plugin_records") or [])
                else:
                    plugin_records = list(extract_plugin_records_from_card(Path(path)))
                    with _MOD_CHECK_CARD_DEP_CACHE_LOCK:
                        cached["plugin_records"] = list(plugin_records)
                        cached["plugin_records_collected"] = True
            return required, plugin_records, shader_requirements
        if file_type == "scene":
            required = list(extract_scene_zipmod_requirements(path))
            self._cache_requirements_for_card(
                path,
                required,
                [],
                [],
                plugin_records_collected=False,
                file_type=file_type,
            )
            return required, [], []
        if self.use_fast_requirements:
            required, shader_requirements = parse_card_mod_check_data(
                path,
                use_structured_fallback=bool(self.use_structured_fast_fallback),
                file_type=file_type,
                raise_errors=True,
            )
            required = list(required)
            shader_requirements = list(shader_requirements)
        else:
            required = list(extract_requirements_from_card(Path(path)))
            shader_requirements = list(
                extract_material_shader_requirements_from_card(Path(path))
            )
        plugin_records = (
            list(extract_plugin_records_from_card(Path(path)))
            if self.collect_plugin_records
            else []
        )
        self._cache_requirements_for_card(
            path,
            required,
            plugin_records,
            shader_requirements,
            plugin_records_collected=bool(self.collect_plugin_records),
            file_type=file_type,
        )
        return required, plugin_records, shader_requirements

    def _parse_card_job(
        self, index: int, total: int, job: dict[str, str]
    ) -> dict[str, object]:
        path = str(job.get("path", "") or "")
        file_type = str(job.get("file_type", "") or "").strip().lower()
        phase_started = time.perf_counter()
        required, plugin_records, shader_requirements = self._requirements_for_card(
            path, file_type
        )
        elapsed = time.perf_counter() - phase_started
        return self._parsed_card_job(
            index,
            total,
            job,
            required,
            plugin_records,
            elapsed,
            shader_requirements=shader_requirements,
        )

    def _parsed_card_job(
        self,
        index: int,
        total: int,
        job: dict[str, str],
        required: list,
        plugin_records: list,
        elapsed: float,
        shader_requirements: list | None = None,
    ) -> dict[str, object]:
        path = str(job.get("path", "") or "")
        if shader_requirements is None:
            shader_requirements = list(
                extract_material_shader_requirements_from_card(Path(path))
            )
        game = str(job.get("game", "") or "").strip().lower()
        if game not in {"kk", "kks"}:
            game = str(job.get("fallback_game", "") or "kk").strip().lower() or "kk"
        if game not in {"kk", "kks"}:
            game = "kk"
        file_type = str(job.get("file_type", "") or "").strip().lower()
        if file_type not in _MOD_CHECK_QUEUE_ALLOWED_FILE_TYPES:
            file_type = ""
        mods = str(job.get(f"{game}_mods", "") or job.get("mods", "") or "")
        repo = str(job.get("repo", "") or "")
        repo_sources = list(job.get("repo_sources") or [])
        if not repo_sources and repo:
            repo_sources = [
                {
                    "source_key": "mod_repository",
                    "source_label": tr("modrepo.parsed_card_job.text_2be34e432b"),
                    "root": repo,
                    "game": "repository",
                }
            ]
        guid_set = {
            str(getattr(req, "guid", "") or "").strip().lower()
            for req in required
            if str(getattr(req, "guid", "") or "").strip()
        }
        return {
            "index": int(index),
            "total": int(total),
            "path": path,
            "game": game,
            "file_type": file_type,
            "mods": mods,
            "repo": repo,
            "repo_sources": repo_sources,
            "required": required,
            "plugin_records": plugin_records,
            "shader_requirements": list(shader_requirements or []),
            "guids": guid_set,
            "parse_seconds": elapsed,
        }

    def _job_file_size(self, job: dict[str, str]) -> int:
        path = str(job.get("path", "") or "")
        if path in self._job_file_sizes:
            return self._job_file_sizes[path]
        try:
            size = int(Path(path).stat().st_size)
        except Exception:
            size = -1
        self._job_file_sizes[path] = size
        return size

    def _parse_job_order(
        self,
        jobs: list[tuple[int, dict[str, str]]] | None = None,
    ) -> list[tuple[int, dict[str, str]]]:
        candidates = jobs if jobs is not None else list(enumerate(self.jobs, 1))
        weighted = [
            (0 if size >= 0 else 1, size, index, job)
            for index, job in candidates
            for size in (self._job_file_size(job),)
        ]
        weighted.sort(key=lambda item: (item[0], -item[1], item[2]))
        return [(index, job) for _missing, _size, index, job in weighted]

    def _regular_parse_batches(
        self,
        regular_jobs: list[tuple[int, dict[str, str]]],
    ) -> list[list[tuple[int, str, bool, str]]]:
        batches: list[list[tuple[int, str, bool, str]]] = []
        offset = 0
        while offset < len(regular_jobs):
            _index, job = regular_jobs[offset]
            size = self._job_file_size(job)
            if size >= MOD_CHECK_REGULAR_LARGE_BYTES:
                batch_size = 1
            elif size >= MOD_CHECK_REGULAR_MEDIUM_BYTES:
                batch_size = 2
            elif size >= MOD_CHECK_REGULAR_SMALL_BYTES:
                batch_size = 4
            else:
                batch_size = MOD_CHECK_REGULAR_PARSE_BATCH_SIZE
            selected = regular_jobs[offset : offset + batch_size]
            batches.append(
                [
                    (
                        index,
                        str(item.get("path", "") or ""),
                        bool(self.use_structured_fast_fallback),
                        str(item.get("file_type", "") or "").strip().lower(),
                    )
                    for index, item in selected
                ]
            )
            offset += len(selected)
        return batches

    def _scene_extra_size(self, job: dict[str, str]) -> int:
        path = str(job.get("path", "") or "")
        if not path:
            return 0
        cache_key = str(Path(path).resolve(strict=False)).lower()
        cached = self._scene_extra_sizes.get(cache_key)
        if cached is not None:
            return cached
        try:
            payload = read_png_payload(
                Path(path), keep_png_bytes=False, extra_read_limit=0
            )
            size = max(0, int(getattr(payload, "extra_size", 0) or 0))
        except Exception:
            size = 0
        self._scene_extra_sizes[cache_key] = size
        return size

    def _scene_parse_queues(
        self, scene_jobs: list[tuple[int, dict[str, str]]]
    ) -> tuple[list[tuple[int, dict[str, str]]], list[tuple[int, dict[str, str]]], int, int]:
        """Split long scene tasks without allowing them to monopolize the pool."""
        if not scene_jobs:
            return [], [], 0, 0
        ranked = [
            (self._scene_extra_size(job), index, job)
            for index, job in scene_jobs
        ]
        largest = max(size for size, _index, _job in ranked)
        threshold = max(MOD_CHECK_SCENE_HEAVY_MIN_EXTRA_BYTES, largest // 4)
        heavy = (
            [item for item in ranked if item[0] >= threshold]
            if largest >= MOD_CHECK_SCENE_HEAVY_MIN_EXTRA_BYTES
            else []
        )
        heavy_indexes = {index for _size, index, _job in heavy}
        normal = [item for item in ranked if item[1] not in heavy_indexes]
        heavy.sort(key=lambda item: (-item[0], item[1]))
        normal.sort(key=lambda item: (-item[0], item[1]))
        heavy_jobs = [(index, job) for _size, index, job in heavy]
        normal_jobs = [(index, job) for _size, index, job in normal]
        return heavy_jobs, normal_jobs, threshold, largest

    def _scene_cache_record(
        self,
        path: str,
        file_type: str,
        required: list,
        *,
        expected_signature: str = "",
    ) -> CardDependencyCacheRecord | None:
        if expected_signature and self._card_signature(path, file_type) != expected_signature:
            return None
        try:
            stat = Path(path).stat()
        except Exception:
            return None
        return CardDependencyCacheRecord(
            path=str(Path(path).resolve(strict=False)),
            path_key=str(Path(path).resolve(strict=False)).lower(),
            file_size=int(stat.st_size),
            mtime_ns=int(stat.st_mtime_ns),
            card_type=str(file_type or "scene").strip().lower() or "scene",
            requirements=list(required or []),
        )

    def _regular_cache_record(
        self,
        path: str,
        file_type: str,
        required: list,
        shader_requirements: list,
    ) -> ModCheckCardCacheRecord | None:
        try:
            resolved = Path(path).resolve(strict=False)
            stat = resolved.stat()
        except OSError:
            return None
        return ModCheckCardCacheRecord(
            path=str(resolved),
            path_key=str(resolved).lower(),
            file_size=int(stat.st_size),
            mtime_ns=int(stat.st_mtime_ns),
            file_type=str(file_type or "").strip().lower(),
            parser_version=MOD_CHECK_CARD_CACHE_VERSION,
            requirements=list(required or []),
            shader_requirements=list(shader_requirements or []),
            updated_at=time.time(),
        )

    def _scene_worker_limit(
        self, scene_jobs: list[tuple[int, dict[str, str]]]
    ) -> SceneWorkerLimit | None:
        if not scene_jobs:
            return None
        largest_extra = max(self._scene_extra_size(job) for _index, job in scene_jobs)
        return calculate_scene_worker_runtime_limit(
            self.scene_parse_workers,
            memory_info=detect_system_memory(),
            largest_scene_extra_bytes=largest_extra,
            scene_count=len(scene_jobs),
        )

    def _regular_worker_limit(
        self, regular_jobs: list[tuple[int, dict[str, str]]]
    ) -> RegularWorkerLimit | None:
        if not regular_jobs:
            return None
        batch_count = len(self._regular_parse_batches(regular_jobs))
        return calculate_regular_worker_runtime_limit(
            self.parse_workers,
            batch_count=batch_count,
        )

    def _progress_emit_step(self, total: int) -> int:
        total = max(0, int(total or 0))
        if total <= 50:
            return 5
        return max(10, min(100, total // 50 or 10))

    def _scan_for_guids(
        self,
        root: str,
        source_key: str,
        guids: set[str],
        cache: dict[tuple[str, str], object],
    ):
        raw = str(root or "").strip()
        if not raw:
            return None
        if not guids:
            return ZipmodScanResult(root=raw)
        path = Path(raw)
        cache_key = (
            str(source_key or ""),
            str(path.resolve(strict=False)).replace("\\", "/").rstrip("/").lower(),
        )
        if cache_key in cache:
            return cache[cache_key]
        scan = None
        if path.is_dir() and source_key and guids:
            scan = load_global_zipmod_scan_for_guids(source_key, guids, path)
        if scan is None:
            scan = ZipmodScanResult(root=raw)
            if path.is_dir() and source_key:
                scan.warnings.append(
                    tr("modrepo.scan_for_guids.text_920c31844c")
                )
            elif not path.is_dir():
                scan.warnings.append(tr("modrepo.scan_for_guids.text_4978f14189", value1=raw))
        setattr(scan, "_partial_guid_scan", True)
        cache[cache_key] = scan
        return scan

    def _scan_full_source(
        self, root: str, source_key: str, cache: dict[tuple[str, str], object]
    ):
        raw = str(root or "").strip()
        if not raw:
            return None
        path = Path(raw)
        cache_key = (
            str(source_key or ""),
            str(path.resolve(strict=False)).replace("\\", "/").rstrip("/").lower(),
        )
        if cache_key in cache and not bool(
            getattr(cache[cache_key], "_partial_guid_scan", False)
        ):
            return cache[cache_key]
        scan = None
        if path.is_dir() and source_key:
            scan = load_global_zipmod_scan(source_key, path)
        if scan is None:
            scan = ZipmodScanResult(root=raw)
            if path.is_dir() and source_key:
                scan.warnings.append(
                    tr("modrepo.scan_full_source.text_f7a84d5ae4")
                )
            elif not path.is_dir():
                scan.warnings.append(tr("modrepo.scan_for_guids.text_4978f14189", value1=raw))
        setattr(scan, "_partial_guid_scan", False)
        cache[cache_key] = scan
        return scan

    def _build_report(
        self,
        *,
        path: str,
        game: str,
        card_type: str,
        mods: str,
        repo: str,
        required: list,
        plugin_records: list,
        game_scan,
        repo_scan,
        shader_requirements: list | None = None,
        resolver: ZipmodDependencyResolver | None = None,
        shader_resolver: MaterialShaderResolver | None = None,
        resolution_cache: dict[tuple, DependencyResolution] | None = None,
        shader_resolution_cache: dict[tuple, object] | None = None,
    ):
        if game_scan is None:
            game_scan = ZipmodScanResult(root=str(mods or ""))
        repo_index = repo_scan.index if repo_scan else {}
        installed = []
        missing = []
        available = []
        not_found = []
        resolutions: dict[str, DependencyResolution] = {}
        resolver = resolver or ZipmodDependencyResolver()
        shader_resolver = shader_resolver or MaterialShaderResolver()
        resolution_cache = resolution_cache if resolution_cache is not None else {}
        shader_resolution_cache = (
            shader_resolution_cache if shader_resolution_cache is not None else {}
        )
        shader_resolutions = {}
        for req in required:
            req_key = str(getattr(req, "guid", "") or "").strip().lower()
            req_signature = (
                req_key,
                str(getattr(req, "category", "") or ""),
                str(getattr(req, "slot", "") or ""),
                str(getattr(req, "local_slot", "") or ""),
                str(getattr(req, "property_name", "") or ""),
            )
            game_cache_key = (id(game_scan), "game", *req_signature)
            game_resolution = resolution_cache.get(game_cache_key)
            if game_resolution is None:
                game_resolution = resolver.resolve(
                    game_scan,
                    req,
                    source="game",
                    confirmed_status="installed",
                    allow_guid_only_installed=True,
                    skip_structured_validation=True,
                )
                resolution_cache[game_cache_key] = game_resolution
            if game_resolution.status == "installed":
                installed.append(req)
                resolutions[req_key] = game_resolution
                continue
            missing.append(req)
            repo_cache_key = (id(repo_scan), "repository", *req_signature)
            repo_resolution = resolution_cache.get(repo_cache_key)
            if repo_resolution is None:
                repo_resolution = resolver.resolve(
                    repo_scan,
                    req,
                    source="repository",
                    confirmed_status="available",
                    allow_guid_only_installed=False,
                )
                resolution_cache[repo_cache_key] = repo_resolution
            if repo_resolution.status == "available":
                available.append(req)
                resolutions[req_key] = repo_resolution
            else:
                not_found.append(req)
                resolutions[req_key] = repo_resolution
        for shader_req in shader_requirements or []:
            shader_key = (
                str(getattr(shader_req, "shader_name", "") or "").strip().lower()
            )
            game_shader_key = (id(game_scan), "game", shader_key)
            game_shader = shader_resolution_cache.get(game_shader_key)
            if game_shader is None:
                game_shader = shader_resolver.resolve(
                    game_scan,
                    shader_req,
                    source="game",
                    confirmed_status="installed",
                )
                shader_resolution_cache[game_shader_key] = game_shader
            if game_shader.status in {"builtin", "installed"}:
                shader_resolutions[shader_key] = game_shader
                continue
            repo_shader_key = (id(repo_scan), "repository", shader_key)
            repo_shader = shader_resolution_cache.get(repo_shader_key)
            if repo_shader is None:
                repo_shader = shader_resolver.resolve(
                    repo_scan,
                    shader_req,
                    source="repository",
                    confirmed_status="available",
                )
                shader_resolution_cache[repo_shader_key] = repo_shader
            if (
                repo_shader.status == "not_found"
                and str(getattr(game_shader, "diagnostic_code", "") or "")
                == "index_metadata_missing"
            ):
                shader_resolutions[shader_key] = game_shader
            else:
                shader_resolutions[shader_key] = repo_shader
        warnings: list[str] = []
        if plugin_records:
            warnings.append(
                tr("modrepo.build_report.text_58947a37f8", value1=len(plugin_records))
            )
        if not required:
            if plugin_records:
                warnings.append(
                    tr("modrepo.build_report.text_92f59dc327")
                )
            else:
                warnings.append(tr("modrepo.build_report.text_71c6f9d466"))
        if not str(mods or "").strip():
            warnings.append(tr("modrepo.build_report.text_4f8e4d1b39"))
        if not str(repo or "").strip():
            warnings.append(tr("modrepo.build_report.text_1e2033d529"))
        for item in getattr(game_scan, "warnings", []) or []:
            warnings.append(tr("modrepo.build_report.text_cc91c48e01", value1=item))
        if repo_scan:
            for item in getattr(repo_scan, "warnings", []) or []:
                warnings.append(tr("modrepo.build_report.text_e4b5ffb6e5", value1=item))
        if shader_requirements:
            unmatched_shader_count = sum(
                1 for item in shader_resolutions.values() if item.status == "not_found"
            )
            warnings.append(
                tr("modrepo.build_report.text_35b88a079b", value1=len(shader_requirements), value2=unmatched_shader_count)
            )
        return DependencyCheckResult(
            card_path=str(path),
            game=game,
            game_mods_path=str(mods or ""),
            repository_path=str(repo or ""),
            card_type=str(card_type or ""),
            required=list(required),
            installed=installed,
            missing=missing,
            available=available,
            not_found=not_found,
            game_duplicates=getattr(game_scan, "duplicates", []),
            repo_duplicates=getattr(repo_scan, "duplicates", []) if repo_scan else [],
            game_bad_files=getattr(game_scan, "bad_files", []),
            repo_bad_files=getattr(repo_scan, "bad_files", []) if repo_scan else [],
            repo_index=repo_index,
            game_index=getattr(game_scan, "index", {}),
            warnings=warnings,
            resolutions=resolutions,
            shader_required=list(shader_requirements or []),
            shader_resolutions=shader_resolutions,
        )

    @Slot()
    def run(self):
        started_at = time.perf_counter()
        total = len(self.jobs)
        scan_cache: dict[tuple[str, str], object] = {}
        reports: dict[str, object] = {}
        usage_rows: list[dict[str, str]] = []
        report_logs: list[str] = []
        errors: list[str] = []
        total_required = total_missing = total_available = total_not_found = 0
        lines = [tr("modrepo.run.text_0a538338fc"), ""]
        processed = 0
        parse_seconds = 0.0
        index_seconds = 0.0
        report_seconds = 0.0
        potential_sources: set[tuple[str, str]] = set()
        for job in self.jobs:
            game = str(
                job.get("game", "")
                or job.get("fallback_game", "")
                or "kk"
            )
            mods = str(
                job.get(f"{game}_mods", "") or job.get("mods", "") or ""
            )
            if mods:
                potential_sources.add((f"{game}_mods", mods))
            for repo_source in list(job.get("repo_sources") or []):
                source_key = str(
                    repo_source.get("source_key", "") or ""
                ).strip()
                root = str(repo_source.get("root", "") or "").strip()
                if source_key and root:
                    potential_sources.add((source_key, root))
        source_progress_budget = max(1, len(potential_sources))
        overall_total = max(1, total * 2 + source_progress_budget)
        try:
            self.progress.emit(
                0,
                overall_total,
                tr("modrepo.run.cache_loading") if total else "",
            )
            persistent_scene_cache = load_cached_full_card_dependencies_many(
                (
                    (
                        str(job.get("path", "") or ""),
                        "scene",
                    )
                    for job in self.jobs
                    if str(job.get("path", "") or "").strip()
                    and str(job.get("file_type", "") or "").strip().lower()
                    == "scene"
                )
            )
            persistent_regular_cache = load_mod_check_card_cache_many(
                (
                    (
                        str(job.get("path", "") or ""),
                        str(job.get("file_type", "") or "").strip().lower(),
                    )
                    for job in self.jobs
                    if str(job.get("path", "") or "").strip()
                    and str(job.get("file_type", "") or "").strip().lower()
                    != "scene"
                )
            )
            persistent_scene_cache_by_index: dict[int, list] = {}
            persistent_regular_cache_by_index: dict[
                int, ModCheckCardCacheRecord
            ] = {}
            for index, job in enumerate(self.jobs, 1):
                file_type = str(job.get("file_type", "") or "").strip().lower()
                path = str(job.get("path", "") or "")
                key = str(Path(path).resolve(strict=False)).lower() if path else ""
                if file_type == "scene" and key in persistent_scene_cache:
                    persistent_scene_cache_by_index[index] = list(
                        persistent_scene_cache.get(key) or []
                    )
                elif file_type != "scene" and key in persistent_regular_cache:
                    persistent_regular_cache_by_index[index] = (
                        persistent_regular_cache[key]
                    )
            prepared_jobs: list[dict[str, object]] = []
            source_guids: dict[tuple[str, str], set[str]] = {}
            source_needs_full: set[tuple[str, str]] = set()
            parse_wall_started = time.perf_counter()
            jobs_by_index = dict(enumerate(self.jobs, 1))
            uncached_jobs = [
                (index, job)
                for index, job in jobs_by_index.items()
                if index not in persistent_regular_cache_by_index
                and index not in persistent_scene_cache_by_index
            ]
            ordered_jobs = self._parse_job_order(uncached_jobs)
            regular_jobs = [
                (index, job)
                for index, job in ordered_jobs
                if str(job.get("file_type", "") or "").strip().lower() != "scene"
                and index not in persistent_regular_cache_by_index
            ]
            scene_jobs = [
                (index, job)
                for index, job in ordered_jobs
                if (
                    str(job.get("file_type", "") or "").strip().lower() == "scene"
                    and index not in persistent_scene_cache_by_index
                )
            ]
            regular_limit = self._regular_worker_limit(regular_jobs)
            regular_workers = regular_limit.actual if regular_limit is not None else 0
            regular_thread_workers = (
                min(self.parse_workers, regular_limit.cpu_limit, len(regular_jobs))
                if regular_limit is not None
                else 0
            )
            scene_limit = self._scene_worker_limit(scene_jobs)
            scene_workers = scene_limit.actual if scene_limit is not None else 0
            parsed_by_index: dict[int, dict[str, object]] = {}
            for index, record in persistent_regular_cache_by_index.items():
                job = jobs_by_index.get(index, {"path": record.path})
                parsed_by_index[index] = self._parsed_card_job(
                    index,
                    total,
                    job,
                    list(record.requirements),
                    [],
                    0.0,
                    shader_requirements=list(record.shader_requirements),
                )
            for index, required in persistent_scene_cache_by_index.items():
                job = jobs_by_index.get(index, {"path": "", "file_type": "scene"})
                parsed_by_index[index] = self._parsed_card_job(
                    index,
                    total,
                    job,
                    required,
                    [],
                    0.0,
                    shader_requirements=[],
                )
            progress_state: dict[str, tuple[int, float]] = {}
            progress_step = self._progress_emit_step(total)
            use_process_parser = bool(
                total
                and self.use_process_parser
                and bool(regular_jobs or scene_jobs)
                and (
                    not regular_jobs
                    or (
                        self.use_fast_requirements
                        and not self.collect_plugin_records
                    )
                )
            )
            parse_execution_mode = tr("modrepo.run.text_4eb4768d27") if use_process_parser else tr("modrepo.run.text_ab8112670f")
            scene_job_signatures = {
                index: self._card_signature(str(job.get("path", "") or ""), "scene")
                for index, job in scene_jobs
            }
            completed_parses = len(persistent_scene_cache_by_index) + len(
                persistent_regular_cache_by_index
            )

            def format_memory(value: int) -> str:
                if int(value or 0) <= 0:
                    return tr("modrepo.format_memory.text_d9c32a4c3d")
                return f"{int(value) / (1024**3):.1f} GiB"

            regular_limit_text = ""
            if regular_limit is not None:
                reason = "、".join(regular_limit.reasons) or tr("modrepo.run.text_b72b374bf3")
                regular_limit_text = (
                    tr("modrepo.run.text_8a2d1b502e", value1=regular_limit.requested, value2=regular_limit.actual, value3=regular_limit.cpu_limit, value4=regular_limit.batch_count, value5=reason)
                )

            scene_limit_text = ""
            if scene_limit is not None:
                reason = "、".join(scene_limit.reasons) or tr("modrepo.run.text_b72b374bf3")
                scene_limit_text = (
                    tr("modrepo.run.text_c5f3e3cce0", value1=scene_limit.requested, value2=scene_limit.actual, value3=format_memory(scene_limit.memory_info.total_bytes), value4=format_memory(scene_limit.memory_info.available_bytes), value5=scene_limit.largest_scene_extra_bytes / 1024 ** 2, value6=scene_limit.estimated_per_worker_bytes / 1024 ** 2, value7=reason)
                )

            def emit_progress(
                current: int,
                total_count: int,
                message: str,
                phase: str,
                *,
                force: bool = False,
            ) -> None:
                current = int(current)
                total_count = int(total_count)
                now = time.perf_counter()
                last_current, last_at = progress_state.get(phase, (-(10**9), 0.0))
                should_emit = (
                    force
                    or current <= 0
                    or (total_count > 0 and current >= total_count)
                    or current - last_current >= progress_step
                    or now - last_at >= float(self.progress_emit_interval or 0.0)
                )
                if not should_emit:
                    return
                progress_state[phase] = (current, now)
                overall_current = current
                if phase == "check":
                    overall_current = total + source_progress_budget + current
                self.progress.emit(overall_current, overall_total, message)

            if total > 0:
                if use_process_parser:
                    parse_label = tr("modrepo.run.text_457b741178")
                    worker_parts = []
                    if regular_workers:
                        worker_parts.append(tr("modrepo.run.text_6c08d881c6", value1=regular_workers))
                    if scene_workers:
                        worker_parts.append(tr("modrepo.run.text_053e4f226b", value1=scene_workers))
                    parse_worker_text = tr("modrepo.run.text_5b1789db61") + " / ".join(worker_parts)
                else:
                    parse_label = (
                        tr("modrepo.run.text_26532c8d03")
                        if max(regular_thread_workers, min(scene_workers, 4)) > 1
                        else tr("modrepo.run.text_7e5419117c")
                    )
                    worker_parts = []
                    if regular_thread_workers:
                        worker_parts.append(tr("modrepo.run.text_6c08d881c6", value1=regular_thread_workers))
                    if scene_workers:
                        worker_parts.append(
                            tr("modrepo.run.text_053e4f226b", value1=min(scene_workers, MOD_CHECK_SCENE_THREAD_FALLBACK_MAX))
                        )
                    parse_worker_text = tr("modrepo.run.text_d59c80d4a8") + " / ".join(worker_parts)
                emit_progress(
                    completed_parses,
                    total,
                    f"{parse_label}：{completed_parses}/{total}\n{parse_worker_text}"
                    + (
                        f"\n{tr('modrepo.run.cache_hits', value1=completed_parses, value2=len(persistent_regular_cache_by_index), value3=len(persistent_scene_cache_by_index))}"
                        if completed_parses
                        else ""
                    )
                    + (f"\n{regular_limit_text}" if regular_limit_text else "")
                    + (f"\n{scene_limit_text}" if scene_limit_text else ""),
                    "parse",
                    force=True,
                )
            scene_cache_records: list[CardDependencyCacheRecord] = []
            regular_cache_records: list[ModCheckCardCacheRecord] = []
            process_parse_failures: dict[int, str] = {}

            def flush_scene_cache() -> None:
                if not scene_cache_records:
                    return
                records = list(scene_cache_records)
                scene_cache_records.clear()
                try:
                    write_full_card_dependency_cache(records)
                except Exception as exc:
                    errors.append(tr("modrepo.run.text_03290f4965", value1=exc))

            def flush_regular_cache() -> None:
                if not regular_cache_records:
                    return
                records = list(regular_cache_records)
                regular_cache_records.clear()
                try:
                    write_mod_check_card_cache(records)
                except Exception as exc:
                    errors.append(
                        tr("modrepo.run.text_03290f4965", value1=exc)
                    )

            def collect_parsed_result(
                result,
                *,
                executor_kind: str,
            ) -> None:
                nonlocal completed_parses, parse_seconds
                if executor_kind == "regular":
                    index, path, required, shader_requirements, elapsed, error = result
                else:
                    index, path, required, elapsed, error = result
                    shader_requirements = []
                job = jobs_by_index.get(int(index), {"path": path})
                job_file_type = str(job.get("file_type", "") or "").strip().lower()
                required_list = list(required or [])
                if error:
                    process_parse_failures[int(index)] = str(error)
                    emit_progress(
                        completed_parses,
                        total,
                        tr(
                            "modrepo.run.text_e044aede61",
                            value1=completed_parses,
                            value2=total,
                            value3=Path(path).name,
                        ),
                        "parse",
                        force=True,
                    )
                    return
                self._cache_requirements_for_card(
                    str(path),
                    required_list,
                    [],
                    shader_requirements,
                    plugin_records_collected=False,
                    file_type=job_file_type,
                )
                if job_file_type == "scene":
                    record = self._scene_cache_record(
                        str(path),
                        job_file_type,
                        required_list,
                        expected_signature=scene_job_signatures.get(int(index), ""),
                    )
                    if record is not None:
                        scene_cache_records.append(record)
                        if len(scene_cache_records) >= 64:
                            flush_scene_cache()
                else:
                    record = self._regular_cache_record(
                        str(path),
                        job_file_type,
                        required_list,
                        list(shader_requirements or []),
                    )
                    if record is not None:
                        regular_cache_records.append(record)
                        if len(regular_cache_records) >= 128:
                            flush_regular_cache()
                parsed = self._parsed_card_job(
                    int(index),
                    total,
                    job,
                    required_list,
                    [],
                    float(elapsed or 0.0),
                    shader_requirements=list(shader_requirements or []),
                )
                completed_parses += 1
                parsed_by_index[int(index)] = parsed
                parse_seconds += float(elapsed or 0.0)
                emit_progress(
                    completed_parses,
                    total,
                    tr(
                        "modrepo.run.text_9d619bc45e"
                        if executor_kind.startswith("scene") or executor_kind == "regular"
                        else "modrepo.run.text_24a25b793d",
                        value1=completed_parses,
                        value2=total,
                        value3=Path(path).name,
                    ),
                    "parse",
                    force=completed_parses >= total,
                )

            if use_process_parser:
                try:
                    regular_batches = self._regular_parse_batches(regular_jobs)
                    regular_iter = iter(regular_batches)
                    scene_heavy_jobs, scene_normal_jobs, heavy_threshold, largest_scene = self._scene_parse_queues(scene_jobs)
                    scene_heavy_iter = iter(scene_heavy_jobs)
                    scene_normal_iter = iter(scene_normal_jobs)
                    heavy_slot_limit = (
                        min(scene_workers, max(1, (scene_workers + 3) // 4))
                        if scene_heavy_jobs
                        else 0
                    )
                    heavy_inflight = 0
                    scene_inflight = 0
                    heavy_exhausted = False
                    normal_exhausted = False
                    futures: dict[object, str] = {}
                    pool_workers = max(regular_workers, scene_workers, 1)
                    with _create_mod_check_process_executor(pool_workers) as executor:

                        def submit_next_regular() -> bool:
                            try:
                                batch = next(regular_iter)
                            except StopIteration:
                                return False
                            futures[
                                executor.submit(parse_card_mod_check_data_batch, batch)
                            ] = "regular"
                            return True

                        def submit_next_scene(kind: str) -> bool:
                            nonlocal scene_inflight, heavy_inflight
                            iterator = scene_heavy_iter if kind == "scene_heavy" else scene_normal_iter
                            try:
                                index, job = next(iterator)
                            except StopIteration:
                                return False
                            path = str(job.get("path", "") or "")
                            futures[executor.submit(parse_scene_zipmod_requirements_job, (index, path))] = kind
                            scene_inflight += 1
                            if kind == "scene_heavy":
                                heavy_inflight += 1
                            return True

                        def fill_scene_slots() -> None:
                            nonlocal heavy_exhausted, normal_exhausted
                            while scene_inflight < scene_workers:
                                selected_kind = ""
                                if not heavy_exhausted and heavy_inflight < heavy_slot_limit:
                                    selected_kind = "scene_heavy"
                                elif not normal_exhausted:
                                    selected_kind = "scene_normal"
                                elif not heavy_exhausted:
                                    selected_kind = "scene_heavy"
                                if not selected_kind:
                                    break
                                if submit_next_scene(selected_kind):
                                    continue
                                if selected_kind == "scene_heavy":
                                    heavy_exhausted = True
                                else:
                                    normal_exhausted = True

                        for _ in range(min(regular_workers, len(regular_batches))):
                            submit_next_regular()
                        fill_scene_slots()

                        while futures:
                            if self.cancelled:
                                for pending_future in futures:
                                    pending_future.cancel()
                                break
                            done, _pending = wait(
                                set(futures.keys()),
                                timeout=0.1,
                                return_when=FIRST_COMPLETED,
                            )
                            if not done:
                                continue
                            for future in done:
                                kind = futures.pop(future)
                                results = future.result() if kind == "regular" else [future.result()]
                                for result in results:
                                    collect_parsed_result(result, executor_kind=kind)
                                if kind == "regular":
                                    submit_next_regular()
                                else:
                                    scene_inflight -= 1
                                    if kind == "scene_heavy":
                                        heavy_inflight -= 1
                                    fill_scene_slots()
                                time.sleep(0.001)
                    flush_scene_cache()
                    flush_regular_cache()
                    if scene_heavy_jobs:
                        lines.append(
                            tr(
                                "modrepo.run.text_8e6c3a7d21",
                                value1=len(scene_heavy_jobs),
                                value2=len(scene_normal_jobs),
                                value3=heavy_slot_limit,
                                value4=heavy_threshold / 1024 ** 2,
                                value5=largest_scene / 1024 ** 2,
                            )
                        )
                except Exception as exc:
                    flush_scene_cache()
                    flush_regular_cache()
                    errors.append(tr("modrepo.run.text_03290f4965", value1=exc))
                    use_process_parser = False
                    parse_execution_mode = tr("modrepo.run.text_5c10d3edcc")
                    scene_thread_workers = min(
                        scene_workers, MOD_CHECK_SCENE_THREAD_FALLBACK_MAX
                    )
                    emit_progress(
                        completed_parses,
                        total,
                        tr("modrepo.run.text_8e91719623", value1=regular_thread_workers, value2=scene_thread_workers),
                        "parse",
                        force=True,
                    )

            pending_regular_jobs = [
                item for item in regular_jobs if item[0] not in parsed_by_index
            ]
            pending_scene_jobs = [
                item for item in scene_jobs if item[0] not in parsed_by_index
            ]
            if total > 0 and not self.cancelled and (
                pending_regular_jobs or pending_scene_jobs
            ):
                scene_thread_workers = min(
                    scene_workers, MOD_CHECK_SCENE_THREAD_FALLBACK_MAX
                )
                thread_pool_workers = max(
                    regular_thread_workers, scene_thread_workers, 1
                )
                with ThreadPoolExecutor(
                    max_workers=thread_pool_workers, thread_name_prefix="mod-card-parse"
                ) as executor:
                    regular_iter = iter(pending_regular_jobs)
                    scene_heavy_jobs, scene_normal_jobs, _threshold, _largest = self._scene_parse_queues(
                        pending_scene_jobs
                    )
                    scene_heavy_iter = iter(scene_heavy_jobs)
                    scene_normal_iter = iter(scene_normal_jobs)
                    heavy_slot_limit = (
                        min(scene_thread_workers, max(1, (scene_thread_workers + 3) // 4))
                        if scene_heavy_jobs
                        else 0
                    )
                    heavy_inflight = 0
                    scene_inflight = 0
                    heavy_exhausted = False
                    normal_exhausted = False
                    futures: dict[object, tuple[str, int, dict[str, str]]] = {}

                    def submit_next_thread(kind: str) -> bool:
                        nonlocal scene_inflight, heavy_inflight
                        if kind == "scene_heavy":
                            job_iter = scene_heavy_iter
                        elif kind == "scene_normal":
                            job_iter = scene_normal_iter
                        else:
                            job_iter = regular_iter
                        try:
                            item = next(job_iter)
                        except StopIteration:
                            return False
                        if kind == "regular":
                            next_index, next_job = item
                        else:
                            next_index, next_job = item
                        future = executor.submit(
                            self._parse_card_job, next_index, total, next_job
                        )
                        futures[future] = (kind, next_index, next_job)
                        if kind.startswith("scene"):
                            scene_inflight += 1
                            if kind == "scene_heavy":
                                heavy_inflight += 1
                        return True

                    def fill_scene_thread_slots() -> None:
                        nonlocal heavy_exhausted, normal_exhausted
                        while scene_inflight < scene_thread_workers:
                            selected_kind = ""
                            if not heavy_exhausted and heavy_inflight < heavy_slot_limit:
                                selected_kind = "scene_heavy"
                            elif not normal_exhausted:
                                selected_kind = "scene_normal"
                            elif not heavy_exhausted:
                                selected_kind = "scene_heavy"
                            if not selected_kind:
                                break
                            if submit_next_thread(selected_kind):
                                continue
                            if selected_kind == "scene_heavy":
                                heavy_exhausted = True
                            else:
                                normal_exhausted = True

                    for _ in range(regular_thread_workers):
                        submit_next_thread("regular")
                    fill_scene_thread_slots()

                    while futures:
                        if self.cancelled:
                            for pending_future in futures:
                                pending_future.cancel()
                            break
                        done, _pending = wait(
                            set(futures.keys()),
                            timeout=0.1,
                            return_when=FIRST_COMPLETED,
                        )
                        if not done:
                            continue
                        for future in done:
                            kind, index, job = futures.pop(future)
                            path = str(job.get("path", "") or "")
                            try:
                                parsed = future.result()
                            except Exception as exc:
                                process_error = process_parse_failures.get(int(index), "")
                                detail = str(exc)
                                if process_error:
                                    detail = f"{process_error}; thread retry: {detail}"
                                errors.append(f"{Path(path).name}: {detail}")
                                completed_parses += 1
                                emit_progress(
                                    completed_parses,
                                    total,
                                    tr("modrepo.run.text_e044aede61", value1=completed_parses, value2=total, value3=Path(path).name),
                                    "parse",
                                    force=True,
                                )
                                if kind == "regular":
                                    submit_next_thread(kind)
                                else:
                                    scene_inflight -= 1
                                    if kind == "scene_heavy":
                                        heavy_inflight -= 1
                                    fill_scene_thread_slots()
                                continue
                            completed_parses += 1
                            parsed_by_index[int(index)] = parsed
                            parse_seconds += float(parsed.get("parse_seconds") or 0.0)
                            if kind.startswith("scene"):
                                record = self._scene_cache_record(
                                    path,
                                    "scene",
                                    list(parsed.get("required") or []),
                                    expected_signature=scene_job_signatures.get(int(index), ""),
                                )
                                if record is not None:
                                    scene_cache_records.append(record)
                                    if len(scene_cache_records) >= 64:
                                        flush_scene_cache()
                            else:
                                record = self._regular_cache_record(
                                    path,
                                    str(job.get("file_type", "") or ""),
                                    list(parsed.get("required") or []),
                                    list(parsed.get("shader_requirements") or []),
                                )
                                if record is not None:
                                    regular_cache_records.append(record)
                                    if len(regular_cache_records) >= 128:
                                        flush_regular_cache()
                            emit_progress(
                                completed_parses,
                                total,
                                tr("modrepo.run.text_24a25b793d", value1=completed_parses, value2=total, value3=Path(path).name),
                                "parse",
                                force=completed_parses >= total,
                            )
                            if kind == "regular":
                                submit_next_thread(kind)
                            else:
                                scene_inflight -= 1
                                if kind == "scene_heavy":
                                    heavy_inflight -= 1
                                fill_scene_thread_slots()
                            if completed_parses % progress_step == 0:
                                time.sleep(0.001)
                flush_scene_cache()
                flush_regular_cache()

            parse_wall_seconds = time.perf_counter() - parse_wall_started
            for index in sorted(parsed_by_index):
                prepared = parsed_by_index[index]
                game = str(prepared.get("game", "") or "kk")
                mods = str(prepared.get("mods", "") or "")
                repo = str(prepared.get("repo", "") or "")
                guid_set = set(prepared.get("guids") or set())
                shader_requirements = list(prepared.get("shader_requirements") or [])
                prepared_jobs.append(prepared)
                if mods:
                    source_guids.setdefault((f"{game}_mods", mods), set()).update(
                        guid_set
                    )
                    if shader_requirements:
                        source_needs_full.add((f"{game}_mods", mods))
                repo_sources = list(prepared.get("repo_sources") or [])
                if not repo_sources and repo:
                    repo_sources = [
                        {
                            "source_key": "mod_repository",
                            "source_label": tr("modrepo.parsed_card_job.text_2be34e432b"),
                            "root": repo,
                        }
                    ]
                for repo_source in repo_sources:
                    repo_source_key = str(
                        repo_source.get("source_key", "") or ""
                    ).strip()
                    repo_root = str(repo_source.get("root", "") or "").strip()
                    if not repo_source_key or not repo_root:
                        continue
                    source_guids.setdefault((repo_source_key, repo_root), set()).update(
                        guid_set
                    )
                    if shader_requirements:
                        source_needs_full.add((repo_source_key, repo_root))

            for key in source_needs_full:
                source_guids.setdefault(key, set())

            if not self.cancelled:
                total_sources = max(len(source_guids), 1)
                for source_index, ((source_key, root), guids) in enumerate(
                    source_guids.items(), 1
                ):
                    if self.cancelled:
                        break
                    label = (
                        _repository_source_label(source_key)
                        if source_key.startswith("mod_repository")
                        else source_key
                    )
                    full_scan = (source_key, root) in source_needs_full
                    action = (
                        tr("modrepo.run.text_d86793757e") if full_scan else tr("modrepo.run.text_2032f4335f")
                    )
                    self.progress.emit(
                        total + source_index - 1,
                        overall_total,
                        f"{action}：{source_index}/{total_sources}\n{label}",
                    )
                    phase_started = time.perf_counter()
                    if full_scan:
                        self._scan_full_source(root, source_key, scan_cache)
                    else:
                        self._scan_for_guids(root, source_key, guids, scan_cache)
                    index_seconds += time.perf_counter() - phase_started

            loaded_scans: dict[tuple[str, str], object] = {}
            for source_key, root in source_guids:
                cache_key = (
                    source_key,
                    str(Path(root).resolve(strict=False))
                    .replace("\\", "/")
                    .rstrip("/")
                    .lower(),
                )
                loaded_scans[(source_key, root)] = scan_cache.get(cache_key)
            merged_repo_scans: dict[tuple[tuple[str, str], ...], object] = {}
            report_resolver = ZipmodDependencyResolver()
            report_shader_resolver = MaterialShaderResolver()
            resolution_cache: dict[tuple, DependencyResolution] = {}
            shader_resolution_cache: dict[tuple, object] = {}

            for index, job in enumerate(prepared_jobs, 1):
                if self.cancelled:
                    break
                path = str(job.get("path", "") or "")
                game = str(job.get("game", "") or "kk")
                card_type = str(job.get("file_type", "") or "")
                mods = str(job.get("mods", "") or "")
                repo = str(job.get("repo", "") or "")
                repo_sources = list(job.get("repo_sources") or [])
                if not repo_sources and repo:
                    repo_sources = [
                        {
                            "source_key": "mod_repository",
                            "source_label": tr("modrepo.parsed_card_job.text_2be34e432b"),
                            "root": repo,
                        }
                    ]
                emit_progress(
                    index - 1,
                    total,
                    tr("modrepo.run.text_0cd2b250e1", value1=index, value2=total, value3=Path(path).name),
                    "check",
                    force=index == 1,
                )
                game_scan = loaded_scans.get((f"{game}_mods", mods)) if mods else None
                repo_source_pairs: list[tuple[str, str]] = []
                for repo_source in repo_sources:
                    repo_source_key = str(
                        repo_source.get("source_key", "") or ""
                    ).strip()
                    repo_root = str(repo_source.get("root", "") or "").strip()
                    if not repo_source_key or not repo_root:
                        continue
                    repo_source_pairs.append((repo_source_key, repo_root))
                repo_combo = tuple(repo_source_pairs)
                if repo_combo not in merged_repo_scans:
                    merged_repo_scans[repo_combo] = _merge_zipmod_scans(
                        [
                            loaded_scans.get(pair)
                            for pair in repo_combo
                            if loaded_scans.get(pair) is not None
                        ],
                        root=";".join(root for _source_key, root in repo_combo),
                    )
                repo_scan = merged_repo_scans.get(repo_combo)
                phase_started = time.perf_counter()
                report = self._build_report(
                    path=path,
                    game=game,
                    card_type=str(job.get("file_type", "") or ""),
                    mods=mods,
                    repo=repo,
                    required=list(job.get("required") or []),
                    plugin_records=list(job.get("plugin_records") or []),
                    shader_requirements=list(job.get("shader_requirements") or []),
                    game_scan=game_scan,
                    repo_scan=repo_scan,
                    resolver=report_resolver,
                    shader_resolver=report_shader_resolver,
                    resolution_cache=resolution_cache,
                    shader_resolution_cache=shader_resolution_cache,
                )
                report_seconds += time.perf_counter() - phase_started
                key = _path_match_key(path)
                reports[key] = report
                usage_rows.extend(
                    _build_mod_usage_rows_from_reports(self, [path], {key: report})
                )
                if self.collect_report_logs:
                    report_logs.append(dependency_report_to_text(report))
                total_required += len(report.required)
                total_missing += len(report.missing)
                total_available += len(report.available)
                total_not_found += len(report.not_found)
                guid_only_count = sum(
                    1
                    for req in report.not_found
                    if getattr(
                        report.resolution_for(getattr(req, "guid", "")), "status", ""
                    )
                    == "guid_only"
                )
                mismatch_count = sum(
                    1
                    for req in report.not_found
                    if getattr(
                        report.resolution_for(getattr(req, "guid", "")), "status", ""
                    )
                    == "mismatch"
                )
                missing_count = len(report.not_found) - guid_only_count - mismatch_count
                shader_unmatched = sum(
                    1
                    for item in getattr(report, "shader_resolutions", {}).values()
                    if item.status == "not_found"
                )
                if index <= MOD_CHECK_REPORT_DETAIL_LIMIT:
                    lines.append(
                        f"[{game.upper()}][{_mod_check_queue_card_type_label(card_type)}] {Path(path).name}"
                    )
                    lines.append(
                        tr("modrepo.run.text_340e90db83", value1=len(report.required), value2=len(report.missing), value3=len(report.available), value4=guid_only_count, value5=mismatch_count, value6=missing_count, value7=len(getattr(report, 'shader_required', []) or []), value8=shader_unmatched)
                    )
                    _append_mod_check_queue_guid_section(
                        lines, tr("modrepo.run.text_aab67e3418"), list(report.available), report
                    )
                    _append_mod_check_queue_guid_section(
                        lines, tr("modrepo.run.text_ddfc07f821"), list(report.not_found), report
                    )
                    if getattr(report, "warnings", None):
                        lines.extend(
                            f"  - {warning}" for warning in list(report.warnings)[:5]
                        )
                    lines.append("")
                processed += 1
                emit_progress(
                    index,
                    total,
                    tr("modrepo.run.text_3653bc5c1b", value1=index, value2=total, value3=Path(path).name),
                    "check",
                    force=index >= len(prepared_jobs),
                )
            elapsed_seconds = time.perf_counter() - started_at
            omitted_details = max(0, processed - MOD_CHECK_REPORT_DETAIL_LIMIT)
            if omitted_details:
                lines.append(
                    tr("modrepo.run.report_details_omitted", value1=omitted_details)
                )
                lines.append("")
            executor_parts = []
            effective_regular_workers = (
                regular_workers if use_process_parser else regular_thread_workers
            )
            if effective_regular_workers:
                executor_parts.append(tr("modrepo.run.text_6c08d881c6", value1=effective_regular_workers))
            if scene_workers:
                effective_scene_workers = (
                    scene_workers
                    if use_process_parser
                    else min(scene_workers, MOD_CHECK_SCENE_THREAD_FALLBACK_MAX)
                )
                executor_parts.append(tr("modrepo.run.text_053e4f226b", value1=effective_scene_workers))
            parse_executor_text = (
                f"{parse_execution_mode} " + " / ".join(executor_parts)
            ).rstrip()
            lines.extend(
                [
                    tr("modrepo.run.text_d5e41dc6cb"),
                    tr("modrepo.run.text_30efbc7245", value1=elapsed_seconds),
                    tr("modrepo.run.text_bb4a2fada5", value1=parse_wall_seconds, value2=parse_seconds, value3=parse_executor_text),
                    *(
                        [tr("modrepo.run.text_e0a6932022", value1=regular_limit_text)]
                        if regular_limit_text
                        else []
                    ),
                    *([tr("modrepo.run.text_678d4c09b3", value1=scene_limit_text)] if scene_limit_text else []),
                    tr("modrepo.run.text_cbd6c904bf", value1=index_seconds),
                    tr("modrepo.run.text_3158818a1c", value1=report_seconds),
                    tr("modrepo.run.text_bdd7623867"),
                    "",
                ]
            )
            self.finished.emit(
                {
                    "reports": reports,
                    "usage_rows": usage_rows,
                    "report_logs": report_logs,
                    "errors": errors,
                    "processed": processed,
                    "total": total,
                    "cancelled": bool(self.cancelled),
                    "total_required": total_required,
                    "total_missing": total_missing,
                    "total_available": total_available,
                    "total_not_found": total_not_found,
                    "lines": lines,
                }
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodModCheckQueueUiBridge(QObject):
    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread
        self.pending_result = None
        self.pending_error = ""
        self._last_progress_ui_at = 0.0

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, message: str):
        total = max(int(total or 0), 1)
        current = min(max(int(current or 0), 0), total)
        now = time.perf_counter()
        if current < total and now - self._last_progress_ui_at < 0.08:
            return
        self._last_progress_ui_at = now
        self.progress.setRange(0, total)
        self.progress.setValue(current)
        self.progress.setLabelText(str(message or tr("modrepo.on_progress.text_9fa0843c85")))

    @Slot(object)
    def on_finished(self, payload):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(
                self.page,
                False,
                refresh_queue_status=False,
            )
            result = dict(payload or {}) if isinstance(payload, dict) else payload
            if isinstance(result, dict):
                result["queue_paths"] = list(
                    getattr(self.page, "koi_zipmod_mod_check_active_paths", None)
                    or []
                )
            self.pending_result = result
        finally:
            self.thread.quit()

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            self.pending_error = str(error or tr("modrepo.on_failed.text_daf4d45b03"))
        finally:
            self.thread.quit()

    @Slot()
    def on_thread_finished(self):
        page = self.page
        result = self.pending_result
        error = self.pending_error
        thread = self.thread
        _cleanup_mod_check_queue_thread(page, thread)
        try:
            thread.deleteLater()
        except RuntimeError:
            pass
        if error:
            QTimer.singleShot(
                0,
                lambda target=page, message=error: QMessageBox.warning(
                    target, tr("modrepo.on_thread_finished.text_9fe494e79c"), message
                ),
            )
        elif result is not None:
            QTimer.singleShot(
                0,
                lambda target=page, payload=result: _apply_mod_check_queue_result(
                    target, payload
                ),
            )
        self.deleteLater()


def create_mod_check_queue_worker(source, jobs: list[dict[str, str]]):
    """Create a queue worker with the concurrency settings owned by ``source``."""
    return _ZipmodModCheckQueueWorker(
        jobs,
        parse_workers=mod_check_queue_parse_workers(source),
        scene_parse_workers=mod_check_queue_scene_parse_workers(source),
    )


ModCheckQueueWorker = _ZipmodModCheckQueueWorker
