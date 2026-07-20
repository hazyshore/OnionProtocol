"""Card dependency check queue orchestration and workers."""

from __future__ import annotations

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
    parse_card_mod_requirements_fast,
    parse_card_mod_requirements_fast_batch,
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


from ui.mod_repository.common import (
    _append_mod_check_queue_guid_section,
    _fit_zipmod_badge_label,
    _log_zipmod_report,
    _show_zipmod_mod_usage_table,
)

from ui.mod_repository.dependency_table import (
    COPYABLE_LOCAL_STATUSES,
    SCENE_AUTHOR_ORGANIZE_FOLDER,
    _build_mod_usage_rows_from_reports,
    _merge_zipmod_scans,
    _mod_check_queue_card_type_label,
    _mod_usage_rows_for_current_scope,
    _target_folder_for_mod_requirement,
    refresh_mod_usage_table,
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

_MOD_CHECK_CARD_DEP_CACHE: dict[str, dict[str, object]] = {}

_MOD_CHECK_CARD_DEP_CACHE_LIMIT = 2048

_MOD_CHECK_CARD_DEP_CACHE_LOCK = threading.Lock()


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
        return False, "文件不存在", {}
    if p.suffix.lower() != ".png":
        return False, "只支持 PNG 卡片", {}
    try:
        info = detect_card(
            p,
            use_optional_kkloader=False,
            compute_sha256=False,
            extract_dependencies=False,
        )
    except Exception as exc:
        return False, f"卡片识别失败：{exc}", {}
    if not bool(getattr(info, "is_card", False)):
        return False, "不是 KK/KKS 卡片", {}
    card_type = str(getattr(info, "card_type", "") or "").strip().lower()
    if card_type not in _MOD_CHECK_QUEUE_ALLOWED_CARD_TYPES:
        return False, "不是角色卡、服装卡或场景卡", {}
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


def add_cards_to_mod_check_queue(
    self,
    paths,
    source_label: str = "外部",
    card_metadata: dict[str, dict[str, object]] | None = None,
    trusted_existing: bool = False,
) -> tuple[list[str], list[str]]:
    queue = getattr(self, "koi_zipmod_mod_check_queue", None)
    if queue is None:
        return [], ["卡片依赖检查队列尚未初始化"]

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
                rejected.append(f"{Path(path).name}: 只支持 PNG 卡片")
                continue
            if not _mod_check_queue_metadata_is_allowed(metadata):
                rejected.append(f"{Path(path).name}: 不是角色卡、服装卡或场景卡")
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

    really_added = queue.add_queue_paths(added)
    if really_added != len(added):
        added = []
        current_keys = {_path_match_key(path) for path in mod_check_queue_paths(self)}
        for path in accepted:
            if _path_match_key(path) in current_keys and path not in already:
                added.append(path)

    queue.ensure_placeholder()
    update_mod_check_queue_status(self)

    if accepted or rejected:
        lines = [f"来自{source_label}的卡片已发送到卡片依赖检查队列："]
        lines.append(
            f"新增：{len(added)} 张 | 已在队列：{len(already)} 张 | 未加入：{len(rejected)} 项"
        )
        if added:
            lines.extend(["", "新增卡片："])
            lines.extend(f"- {Path(path).name}" for path in added[:40])
        if already:
            lines.extend(["", "已在队列："])
            lines.extend(f"- {Path(path).name}" for path in already[:20])
        if rejected:
            lines.extend(["", "未加入："])
            lines.extend(f"- {item}" for item in rejected[:20])
        _log_zipmod_report(self, lines, "[卡片依赖检查队列]")
    return accepted, rejected


def update_mod_check_queue_status(self) -> None:
    paths = mod_check_queue_paths(self)
    label = getattr(self, "koi_zipmod_mod_check_queue_status", None)
    if label is not None:
        label.setText(f"队列：{len(paths)} 张卡片")
        _fit_zipmod_badge_label(label)
    busy = bool(getattr(self, "koi_zipmod_operation_busy", False))
    has_items = bool(paths)
    has_global_index = _global_zipmod_index_available(self)
    reports = getattr(self, "koi_zipmod_mod_check_reports", {}) or {}
    current_keys = {_path_match_key(path) for path in paths}
    has_current_reports = bool(current_keys) and all(
        key in reports for key in current_keys
    )

    check_button = getattr(self, "koi_zipmod_mod_check_button", None)
    if check_button is not None:
        check_enabled = (not busy) and has_items and has_global_index
        check_button.setEnabled(check_enabled)
        if busy:
            check_button.setToolTip("当前 Mod 仓库任务执行中")
        elif not has_items:
            check_button.setToolTip("请先把卡片加入队列")
        elif not has_global_index:
            check_button.setToolTip("请先建立全局索引")
        else:
            check_button.setToolTip("")

    copy_button = getattr(self, "koi_zipmod_mod_copy_button", None)
    if copy_button is not None:
        copy_enabled = (not busy) and has_items and has_current_reports
        copy_button.setEnabled(copy_enabled)
        if busy:
            copy_button.setToolTip("当前 Mod 仓库任务执行中")
        elif not has_items:
            copy_button.setToolTip("请先把卡片加入队列")
        elif not has_current_reports:
            copy_button.setToolTip("请先检查当前队列")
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
            button.setToolTip("当前 Mod 仓库任务执行中")
        elif roots:
            button.setToolTip(
                f"加入已配置的 {game.upper()} 女性/男性角色卡目录中的 PNG。"
            )
        else:
            button.setToolTip(f"请先到软件设置里配置 {game.upper()} 游戏根目录。")

    export_missing_button = getattr(self, "koi_zipmod_export_missing_list_button", None)
    if export_missing_button is not None:
        export_missing_button.setEnabled(
            (not busy) and has_items and has_current_reports
        )
        if busy:
            export_missing_button.setToolTip("当前 Mod 仓库任务执行中")
        elif not has_items:
            export_missing_button.setToolTip("请先把卡片加入队列")
        elif not has_current_reports:
            export_missing_button.setToolTip("请先检查当前队列")
        else:
            export_missing_button.setToolTip("导出当前队列检查后仍未找到的 GUID 清单。")

    import_missing_button = getattr(self, "koi_zipmod_import_missing_list_button", None)
    if import_missing_button is not None:
        import_missing_button.setEnabled((not busy) and has_global_index)
        if busy:
            import_missing_button.setToolTip("当前 Mod 仓库任务执行中")
        elif not has_global_index:
            import_missing_button.setToolTip("请先建立全局索引")
        else:
            import_missing_button.setToolTip(
                "先导入缺失清单，再从当前电脑的全局索引导出可提供 Mod。"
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
    _log_zipmod_report(self, "卡片依赖检查队列已清空。", "[卡片依赖检查队列]")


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


def check_mod_check_queue(self) -> None:
    paths = mod_check_queue_paths(self)
    if not paths:
        QMessageBox.information(self, "提示", "请先把卡片加入卡片依赖检查队列。")
        return
    if not _global_zipmod_index_available(self):
        update_mod_check_queue_status(self)
        QMessageBox.information(self, "提示", "请先建立全局索引，再检查 Mod 队列。")
        return
    if _zipmod_repository_busy(self):
        QMessageBox.information(
            self, "提示", "当前 Mod 仓库还有任务正在执行，请稍后再检查队列。"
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
    jobs: list[dict[str, str]] = []
    for path in paths:
        metadata = _mod_check_queue_metadata_for_path(self, path)
        game = str(metadata.get("game", "") or "").strip().lower()
        file_type = str(metadata.get("file_type", "") or "").strip().lower()
        if game not in {"kk", "kks"}:
            game = _game_from_configured_path(self, path)
        if game not in {"kk", "kks"}:
            game = ""
        jobs.append(
            {
                "path": str(path),
                "game": game,
                "file_type": file_type,
                "fallback_game": fallback_game,
                "kk_mods": kk_mods,
                "kks_mods": kks_mods,
                "mods": kk_mods if (game or fallback_game) == "kk" else kks_mods,
                "repo": primary_repo,
                "repo_sources": list(repo_sources),
            }
        )

    progress = QProgressDialog("准备检查 Mod 缺失...", "取消", 0, len(jobs), self)
    progress.setWindowTitle("卡片依赖检查队列")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()

    thread = QThread(self)
    worker = create_mod_check_queue_worker(self, jobs)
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
    self.koi_zipmod_mod_check_thread = thread
    self.koi_zipmod_mod_check_worker = worker
    self.koi_zipmod_mod_check_bridge = bridge
    self.koi_zipmod_mod_check_progress = progress
    _set_zipmod_repository_busy(self, True, "正在检查 Mod 队列，请稍候...")
    QTimer.singleShot(50, thread.start)


def _cleanup_mod_check_queue_thread(self, thread: QThread) -> None:
    if getattr(self, "koi_zipmod_mod_check_thread", None) is thread:
        self.koi_zipmod_mod_check_thread = None
        self.koi_zipmod_mod_check_worker = None
        self.koi_zipmod_mod_check_bridge = None
        self.koi_zipmod_mod_check_progress = None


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
    lines = list(data.get("lines") or ["卡片依赖检查队列报告", ""])
    self.koi_zipmod_mod_check_reports = reports
    summary = [
        f"已检查 {processed} / {total} 张卡片。"
        if not cancelled
        else f"已取消，已检查 {processed} / {total} 张卡片。",
        f"所需 {total_required}，缺失 {total_missing}，仓库可补 {total_available}，未确认/未找到 {total_not_found}。",
    ]
    if errors:
        summary.append(f"失败 {len(errors)} 项：")
        summary.extend(f"- {line}" for line in errors[:12])
    _log_zipmod_report(self, [*summary, "", *lines], "[卡片依赖检查队列]")
    paths = mod_check_queue_paths(self)
    self.koi_zipmod_mod_usage_rows = _build_mod_usage_rows_from_reports(
        self, paths, reports
    )
    refresh_mod_usage_table(self)
    _show_zipmod_mod_usage_table(self)
    logger = getattr(self, "log", None)
    if callable(logger):
        for text in list(data.get("report_logs") or []):
            logger(str(text))
    QMessageBox.information(
        self, "完成" if not cancelled else "已取消", "\n".join(summary[:4])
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
            f"- {group['label']}: {len(group['sources'])} 个 -> {group['target']}"
        )
    remaining = len(values) - limit
    if remaining > 0:
        lines.append(f"- 其余 {remaining} 个作者目录已省略")
    return lines


def copy_available_mods_from_mod_check_queue(self) -> None:
    paths = mod_check_queue_paths(self)
    reports = getattr(self, "koi_zipmod_mod_check_reports", {}) or {}
    if not paths:
        QMessageBox.information(self, "提示", "请先把卡片加入卡片依赖检查队列。")
        return
    if not reports:
        QMessageBox.information(self, "提示", "请先执行“检查队列”，再复制可补 Mod。")
        return
    current_keys = {_path_match_key(path) for path in paths}
    if not current_keys or not all(key in reports for key in current_keys):
        update_mod_check_queue_status(self)
        QMessageBox.information(self, "提示", "请先检查当前队列，再复制可补 Mod。")
        return

    scoped_rows, has_selection = _mod_usage_rows_for_current_scope(self)
    selected_copy_items_by_card: dict[str, set[tuple[str, str, str]]] = {}
    if has_selection:
        for row in scoped_rows:
            if row.get("local_status") not in COPYABLE_LOCAL_STATUSES:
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
                self, "提示", "选中行里没有可复制的部件/Shader Mod。"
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
            skipped.append(f"{Path(path).name}: 没有可补 Mod")
            continue
        game = (
            str(getattr(report, "game", "") or _queue_card_game(self, path))
            .strip()
            .lower()
        )
        mods, _repo = _paths_for_game(self, game)
        if not mods:
            missing_mods_games.add(
                game.upper() if game in {"kk", "kks"} else (game or "未知游戏")
            )
            skipped.append(
                f"{Path(path).name}: 未设置 {game.upper() if game else '对应游戏'} Mods 路径"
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
            "选中行里没有可复制的部件/Shader Mod。"
            if has_selection
            else "队列里没有可复制的部件/Shader Mod。"
        )
        if missing_mods_games:
            message = (
                "游戏 Mods 路径未配置，无法复制可补 Mod。\n\n请先到设置里配置：\n"
                + "\n".join(f"- {name} Mods" for name in sorted(missing_mods_games))
            )
        if skipped:
            message += "\n\n" + "\n".join(skipped[:12])
        QMessageBox.information(self, "提示", message)
        return

    scope_text = "选中行" if has_selection else "队列卡片"
    lines = [f"将复制{scope_text}的可补部件/Shader Mod：", ""]
    total_sources = 0
    for group in groups.values():
        total_sources += len(group["sources"])
    lines.extend(_format_copy_available_groups(groups))
    if missing_mods_games:
        lines.extend(
            [
                "",
                "未复制：",
                *[f"- 未设置 {name} Mods 路径" for name in sorted(missing_mods_games)],
            ]
        )
    if skipped:
        lines.extend(
            [
                "",
                f"无可补 / 跳过：{len(skipped)} 项",
                *[f"- {line}" for line in skipped[:8]],
            ]
        )
    lines.extend(
        [
            "",
            f"待复制 Mod：{total_sources} 个",
            f"目标规则：角色/服装与场景内嵌角色 -> Mods/{AUTHOR_ORGANIZE_FOLDER}/作者名；场景本体 -> Mods/{SCENE_AUTHOR_ORGANIZE_FOLDER}/作者名",
            "同名文件已存在时会跳过，不覆盖。",
            "",
            "是否继续？",
        ]
    )
    if (
        QMessageBox.question(
            self,
            "确认复制可补 Mod",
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
    result_lines = ["复制可补 Mod 完成", ""]
    for group in groups.values():
        group_copied, group_skipped, group_errors = _copy_files_skip_existing(
            group["sources"], group["target"]
        )
        copied += group_copied
        skipped_existing += len(group_skipped)
        errors.extend(group_errors)
        result_lines.append(
            f"- {group['label']}: 复制 {group_copied}，同名跳过 {len(group_skipped)} -> {group['target']}"
        )
    if missing_mods_games:
        result_lines.extend(
            [
                "",
                "未复制：",
                *[f"- 未设置 {name} Mods 路径" for name in sorted(missing_mods_games)],
            ]
        )
    if skipped:
        result_lines.extend(
            ["", "无可补 / 跳过：", *[f"- {line}" for line in skipped[:12]]]
        )
    if errors:
        result_lines.extend(["", "异常：", *[f"- {line}" for line in errors[:12]]])
    _log_zipmod_report(self, result_lines)
    QMessageBox.information(
        self, "完成", f"已复制 {copied} 个 Mod，同名跳过 {skipped_existing} 个。"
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
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return

    roots = _configured_character_card_roots(self, game_key)
    if not roots:
        QMessageBox.information(
            self,
            "提示",
            f"未找到已配置的 {game_key.upper()} 角色卡目录，请先到软件设置里配置游戏根目录。",
        )
        return

    paths = _character_png_paths_from_roots(roots)
    if not paths:
        QMessageBox.information(
            self, "提示", f"已配置的 {game_key.upper()} 角色卡目录中没有 PNG 卡片。"
        )
        return
    if len(paths) >= 500:
        if (
            QMessageBox.question(
                self,
                "确认加入角色卡",
                f"将把 {len(paths)} 张 {game_key.upper()} 角色卡加入检查队列。\n\n是否继续？",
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
        source_label=f"{game_key.upper()} 角色卡目录",
        card_metadata=metadata,
    )
    set_workbench_face = getattr(self, "koi_zipmod_set_workbench_face", None)
    if callable(set_workbench_face):
        set_workbench_face(0, animated=False)
    update_mod_check_queue_status(self)
    QMessageBox.information(
        self,
        "已加入队列",
        f"已处理 {len(paths)} 张角色卡。\n加入/已存在：{len(accepted)} 张\n未加入：{len(rejected)} 项",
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
            required = list(self._fast_card_data_for_card(path))
        else:
            required = list(extract_requirements_from_card(Path(path)))
        plugin_records = (
            list(extract_plugin_records_from_card(Path(path)))
            if self.collect_plugin_records
            else []
        )
        shader_requirements = list(
            extract_material_shader_requirements_from_card(Path(path))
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
                    "source_label": "Mod 仓库",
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
        try:
            return int(Path(str(job.get("path", "") or "")).stat().st_size)
        except Exception:
            return -1

    def _parse_job_order(self) -> list[tuple[int, dict[str, str]]]:
        weighted = [
            (0 if size >= 0 else 1, size, index, job)
            for index, job in enumerate(self.jobs, 1)
            for size in (self._job_file_size(job),)
        ]
        weighted.sort(key=lambda item: (item[0], item[1], item[2]))
        return [(index, job) for _missing, _size, index, job in weighted]

    def _scene_extra_size(self, job: dict[str, str]) -> int:
        path = str(job.get("path", "") or "")
        if not path:
            return 0
        try:
            payload = read_png_payload(
                Path(path), keep_png_bytes=False, extra_read_limit=0
            )
            return max(0, int(getattr(payload, "extra_size", 0) or 0))
        except Exception:
            return 0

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
        batch_count = (
            len(regular_jobs) + MOD_CHECK_REGULAR_PARSE_BATCH_SIZE - 1
        ) // MOD_CHECK_REGULAR_PARSE_BATCH_SIZE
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
                    "未找到匹配的全局 Zipmod 索引，已跳过实时目录扫描。请重新建立全局索引。"
                )
            elif not path.is_dir():
                scan.warnings.append(f"目录不存在或不可访问，已跳过：{raw}")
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
                    "未找到匹配的全局 Zipmod 索引，Shader 检查已跳过实时目录扫描。请重新建立全局索引。"
                )
            elif not path.is_dir():
                scan.warnings.append(f"目录不存在或不可访问，已跳过：{raw}")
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
    ):
        if game_scan is None:
            game_scan = ZipmodScanResult(root=str(mods or ""))
        repo_index = repo_scan.index if repo_scan else {}
        installed = []
        missing = []
        available = []
        not_found = []
        resolutions: dict[str, DependencyResolution] = {}
        resolver = ZipmodDependencyResolver()
        shader_resolver = MaterialShaderResolver()
        shader_resolutions = {}
        for req in required:
            req_key = str(getattr(req, "guid", "") or "").strip().lower()
            game_resolution = resolver.resolve(
                game_scan,
                req,
                source="game",
                confirmed_status="installed",
                allow_guid_only_installed=True,
                skip_structured_validation=True,
            )
            if game_resolution.status == "installed":
                installed.append(req)
                resolutions[req_key] = game_resolution
                continue
            missing.append(req)
            repo_resolution = resolver.resolve(
                repo_scan,
                req,
                source="repository",
                confirmed_status="available",
                allow_guid_only_installed=False,
            )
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
            game_shader = shader_resolver.resolve(
                game_scan, shader_req, source="game", confirmed_status="installed"
            )
            if game_shader.status == "installed":
                shader_resolutions[shader_key] = game_shader
                continue
            repo_shader = shader_resolver.resolve(
                repo_scan, shader_req, source="repository", confirmed_status="available"
            )
            if repo_shader.status == "not_found" and "重建全局索引" in str(
                getattr(game_shader, "diagnostic", "") or ""
            ):
                shader_resolutions[shader_key] = game_shader
            else:
                shader_resolutions[shader_key] = repo_shader
        warnings: list[str] = []
        if plugin_records:
            warnings.append(
                f"检测到 PluginListTool/BepInEx 插件记录 {len(plugin_records)} 项，已从 zipmod 缺失统计中排除。"
            )
        if not required:
            if plugin_records:
                warnings.append(
                    "未检测到可用于 zipmod 检查的 UAR/ModID 依赖，本次只发现插件列表记录。"
                )
            else:
                warnings.append("未提取到 Mod GUID。")
        if not str(mods or "").strip():
            warnings.append("未设置游戏 Mods 目录，无法判断该游戏已安装 Mod。")
        if not str(repo or "").strip():
            warnings.append("未设置 Mod 仓库目录，只能判断游戏 Mods 是否已安装。")
        for item in getattr(game_scan, "warnings", []) or []:
            warnings.append(f"游戏 Mods：{item}")
        if repo_scan:
            for item in getattr(repo_scan, "warnings", []) or []:
                warnings.append(f"Mod 仓库：{item}")
        if shader_requirements:
            missing_shader_count = sum(
                1 for item in shader_resolutions.values() if item.status == "not_found"
            )
            warnings.append(
                f"检测到 MaterialEditor Shader 记录 {len(shader_requirements)} 项，缺失 {missing_shader_count} 项；"
                "shader 依赖本轮只扫描提示，不参与自动复制。"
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
        report_logs: list[str] = []
        errors: list[str] = []
        total_required = total_missing = total_available = total_not_found = 0
        lines = ["卡片依赖检查队列报告", ""]
        processed = 0
        parse_seconds = 0.0
        index_seconds = 0.0
        report_seconds = 0.0
        try:
            persistent_cache = load_cached_full_card_dependencies_many(
                (
                    (
                        str(job.get("path", "") or ""),
                        str(job.get("file_type", "") or "").strip().lower(),
                    )
                    for job in self.jobs
                    if str(job.get("path", "") or "").strip()
                )
            )
            for job in self.jobs:
                path = str(job.get("path", "") or "")
                file_type = str(job.get("file_type", "") or "").strip().lower()
                key = str(Path(path).resolve(strict=False)).lower() if path else ""
                if key not in persistent_cache:
                    continue
                shader_requirements = (
                    []
                    if file_type == "scene"
                    else list(
                        extract_material_shader_requirements_from_card(Path(path))
                    )
                )
                self._cache_requirements_for_card(
                    path,
                    persistent_cache[key],
                    [],
                    shader_requirements,
                    plugin_records_collected=False,
                    file_type=file_type,
                )
            prepared_jobs: list[dict[str, object]] = []
            source_guids: dict[tuple[str, str], set[str]] = {}
            source_needs_full: set[tuple[str, str]] = set()
            parse_wall_started = time.perf_counter()
            ordered_jobs = self._parse_job_order()
            regular_jobs = [
                (index, job)
                for index, job in ordered_jobs
                if str(job.get("file_type", "") or "").strip().lower() != "scene"
            ]
            scene_jobs = [
                (index, job)
                for index, job in ordered_jobs
                if str(job.get("file_type", "") or "").strip().lower() == "scene"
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
            progress_state: dict[str, tuple[int, float]] = {}
            progress_step = self._progress_emit_step(total)
            use_process_parser = bool(
                total
                and self.use_process_parser
                and (
                    not regular_jobs
                    or (
                        self.use_fast_requirements
                        and not self.collect_plugin_records
                    )
                )
            )
            parse_execution_mode = "进程" if use_process_parser else "线程"

            def format_memory(value: int) -> str:
                if int(value or 0) <= 0:
                    return "未知"
                return f"{int(value) / (1024**3):.1f} GiB"

            regular_limit_text = ""
            if regular_limit is not None:
                reason = "、".join(regular_limit.reasons) or "未触发限流"
                regular_limit_text = (
                    f"普通卡并发请求 {regular_limit.requested} / "
                    f"批量进程实际 {regular_limit.actual}；"
                    f"逻辑 CPU {regular_limit.cpu_limit}，"
                    f"普通卡批次 {regular_limit.batch_count}；{reason}"
                )

            scene_limit_text = ""
            if scene_limit is not None:
                reason = "、".join(scene_limit.reasons) or "未触发限流"
                scene_limit_text = (
                    f"场景进程请求 {scene_limit.requested} / 实际 {scene_limit.actual}；"
                    f"总内存 {format_memory(scene_limit.memory_info.total_bytes)}，"
                    f"可用 {format_memory(scene_limit.memory_info.available_bytes)}；"
                    f"最大场景附加数据 {scene_limit.largest_scene_extra_bytes / (1024**2):.1f} MiB，"
                    f"单进程估算 {scene_limit.estimated_per_worker_bytes / (1024**2):.1f} MiB；"
                    f"{reason}"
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
                self.progress.emit(current, total_count, message)

            if total > 0:
                if use_process_parser:
                    parse_label = "正在进程解析卡片依赖"
                    worker_parts = []
                    if regular_workers:
                        worker_parts.append(f"普通卡 {regular_workers}")
                    if scene_workers:
                        worker_parts.append(f"场景卡 {scene_workers}")
                    parse_worker_text = "进程：" + " / ".join(worker_parts)
                else:
                    parse_label = (
                        "正在并行解析卡片依赖"
                        if max(regular_thread_workers, min(scene_workers, 4)) > 1
                        else "正在解析卡片依赖"
                    )
                    worker_parts = []
                    if regular_thread_workers:
                        worker_parts.append(f"普通卡 {regular_thread_workers}")
                    if scene_workers:
                        worker_parts.append(
                            f"场景卡 {min(scene_workers, MOD_CHECK_SCENE_THREAD_FALLBACK_MAX)}"
                        )
                    parse_worker_text = "线程：" + " / ".join(worker_parts)
                emit_progress(
                    0,
                    total,
                    f"{parse_label}：0/{total}\n{parse_worker_text}"
                    + (f"\n{regular_limit_text}" if regular_limit_text else "")
                    + (f"\n{scene_limit_text}" if scene_limit_text else ""),
                    "parse",
                    force=True,
                )
            if use_process_parser:
                completed_parses = 0
                jobs_by_index = {index: job for index, job in ordered_jobs}
                try:
                    regular_batches = [
                        [
                            (
                                index,
                                str(job.get("path", "") or ""),
                                bool(self.use_structured_fast_fallback),
                            )
                            for index, job in regular_jobs[
                                offset : offset + MOD_CHECK_REGULAR_PARSE_BATCH_SIZE
                            ]
                        ]
                        for offset in range(
                            0,
                            len(regular_jobs),
                            MOD_CHECK_REGULAR_PARSE_BATCH_SIZE,
                        )
                    ]
                    regular_iter = iter(regular_batches)
                    scene_iter = iter(scene_jobs)
                    futures: dict[object, str] = {}
                    pool_workers = max(regular_workers, scene_workers, 1)
                    with ProcessPoolExecutor(max_workers=pool_workers) as executor:

                        def submit_next_regular() -> bool:
                            try:
                                batch = next(regular_iter)
                            except StopIteration:
                                return False
                            futures[
                                executor.submit(
                                    parse_card_mod_requirements_fast_batch, batch
                                )
                            ] = "regular"
                            return True

                        def submit_next_scene() -> bool:
                            try:
                                index, job = next(scene_iter)
                            except StopIteration:
                                return False
                            path = str(job.get("path", "") or "")
                            futures[
                                executor.submit(
                                    parse_scene_zipmod_requirements_job, (index, path)
                                )
                            ] = "scene"
                            return True

                        for _ in range(min(regular_workers, len(regular_batches))):
                            submit_next_regular()
                        for _ in range(min(scene_workers, len(scene_jobs))):
                            submit_next_scene()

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
                                results = (
                                    future.result()
                                    if kind == "regular"
                                    else [future.result()]
                                )
                                for (
                                    index,
                                    path,
                                    required,
                                    elapsed,
                                    error,
                                ) in results:
                                    job = jobs_by_index.get(int(index), {"path": path})
                                    if error:
                                        errors.append(f"{Path(path).name}: {error}")
                                    job_file_type = (
                                        str(job.get("file_type", "") or "")
                                        .strip()
                                        .lower()
                                    )
                                    self._cache_requirements_for_card(
                                        str(path),
                                        list(required or []),
                                        [],
                                        plugin_records_collected=False,
                                        file_type=job_file_type,
                                    )
                                    parsed = self._parsed_card_job(
                                        int(index),
                                        total,
                                        job,
                                        list(required or []),
                                        [],
                                        float(elapsed or 0.0),
                                        shader_requirements=(
                                            [] if job_file_type == "scene" else None
                                        ),
                                    )
                                    completed_parses += 1
                                    parsed_by_index[int(index)] = parsed
                                    parse_seconds += float(elapsed or 0.0)
                                    emit_progress(
                                        completed_parses,
                                        total,
                                        f"正在进程解析卡片依赖：{completed_parses}/{total}\n{Path(path).name}",
                                        "parse",
                                        force=completed_parses >= total,
                                    )
                                if kind == "regular":
                                    submit_next_regular()
                                else:
                                    submit_next_scene()
                                time.sleep(0.001)
                except Exception as exc:
                    errors.append(f"进程解析不可用，已回退到后台线程解析：{exc}")
                    parsed_by_index.clear()
                    parse_seconds = 0.0
                    use_process_parser = False
                    parse_execution_mode = "线程回退"
                    scene_thread_workers = min(
                        scene_workers, MOD_CHECK_SCENE_THREAD_FALLBACK_MAX
                    )
                    emit_progress(
                        0,
                        total,
                        "进程解析不可用，正在回退后台线程\n"
                        f"线程：普通卡 {regular_thread_workers} / 场景卡 {scene_thread_workers}",
                        "parse",
                        force=True,
                    )

            if not use_process_parser and total > 0 and not self.cancelled:
                scene_thread_workers = min(
                    scene_workers, MOD_CHECK_SCENE_THREAD_FALLBACK_MAX
                )
                thread_pool_workers = max(
                    regular_thread_workers, scene_thread_workers, 1
                )
                with ThreadPoolExecutor(
                    max_workers=thread_pool_workers, thread_name_prefix="mod-card-parse"
                ) as executor:
                    regular_iter = iter(regular_jobs)
                    scene_iter = iter(scene_jobs)
                    futures: dict[object, tuple[str, int, dict[str, str]]] = {}
                    completed_parses = 0

                    def submit_next_thread(kind: str) -> bool:
                        job_iter = scene_iter if kind == "scene" else regular_iter
                        try:
                            next_index, next_job = next(job_iter)
                        except StopIteration:
                            return False
                        future = executor.submit(
                            self._parse_card_job, next_index, total, next_job
                        )
                        futures[future] = (kind, next_index, next_job)
                        return True

                    for _ in range(regular_thread_workers):
                        submit_next_thread("regular")
                    for _ in range(scene_thread_workers):
                        submit_next_thread("scene")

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
                                errors.append(f"{Path(path).name}: {exc}")
                                completed_parses += 1
                                emit_progress(
                                    completed_parses,
                                    total,
                                    f"解析失败：{completed_parses}/{total}\n{Path(path).name}",
                                    "parse",
                                    force=True,
                                )
                                submit_next_thread(kind)
                                continue
                            completed_parses += 1
                            parsed_by_index[int(index)] = parsed
                            parse_seconds += float(parsed.get("parse_seconds") or 0.0)
                            emit_progress(
                                completed_parses,
                                total,
                                f"正在并行解析卡片依赖：{completed_parses}/{total}\n{Path(path).name}",
                                "parse",
                                force=completed_parses >= total,
                            )
                            submit_next_thread(kind)
                            if completed_parses % progress_step == 0:
                                time.sleep(0.001)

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
                            "source_label": "Mod 仓库",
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
                        "正在查询完整索引缓存" if full_scan else "正在按需查询索引缓存"
                    )
                    self.progress.emit(
                        source_index - 1,
                        total_sources,
                        f"{action}：{source_index}/{total_sources}\n{label}",
                    )
                    phase_started = time.perf_counter()
                    if full_scan:
                        self._scan_full_source(root, source_key, scan_cache)
                    else:
                        self._scan_for_guids(root, source_key, guids, scan_cache)
                    index_seconds += time.perf_counter() - phase_started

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
                            "source_label": "Mod 仓库",
                            "root": repo,
                        }
                    ]
                emit_progress(
                    index - 1,
                    total,
                    f"正在检查：{index}/{total}\n{Path(path).name}",
                    "check",
                    force=index == 1,
                )
                game_scan = (
                    scan_cache.get(
                        (
                            f"{game}_mods",
                            str(Path(mods).resolve(strict=False))
                            .replace("\\", "/")
                            .rstrip("/")
                            .lower(),
                        )
                    )
                    if mods
                    else None
                )
                repo_scans = []
                for repo_source in repo_sources:
                    repo_source_key = str(
                        repo_source.get("source_key", "") or ""
                    ).strip()
                    repo_root = str(repo_source.get("root", "") or "").strip()
                    if not repo_source_key or not repo_root:
                        continue
                    repo_scan = scan_cache.get(
                        (
                            repo_source_key,
                            str(Path(repo_root).resolve(strict=False))
                            .replace("\\", "/")
                            .rstrip("/")
                            .lower(),
                        )
                    )
                    if repo_scan is not None:
                        repo_scans.append(repo_scan)
                repo_scan = _merge_zipmod_scans(
                    repo_scans,
                    root=";".join(
                        str(item.get("root", "") or "") for item in repo_sources
                    ),
                )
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
                )
                report_seconds += time.perf_counter() - phase_started
                key = _path_match_key(path)
                reports[key] = report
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
                shader_missing = sum(
                    1
                    for item in getattr(report, "shader_resolutions", {}).values()
                    if item.status == "not_found"
                )
                lines.append(
                    f"[{game.upper()}][{_mod_check_queue_card_type_label(card_type)}] {Path(path).name}"
                )
                lines.append(
                    f"  所需 {len(report.required)} | 缺失 {len(report.missing)} | "
                    f"仓库可补 {len(report.available)} | 需确认 {guid_only_count} | "
                    f"版本不匹配 {mismatch_count} | 未找到 {missing_count} | "
                    f"Shader {len(getattr(report, 'shader_required', []) or [])}/{shader_missing} 缺失"
                )
                _append_mod_check_queue_guid_section(
                    lines, "仓库可补 GUID", list(report.available), report
                )
                _append_mod_check_queue_guid_section(
                    lines, "未确认/未找到 GUID", list(report.not_found), report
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
                    f"已检查：{index}/{total}\n{Path(path).name}",
                    "check",
                    force=index >= len(prepared_jobs),
                )
            elapsed_seconds = time.perf_counter() - started_at
            executor_parts = []
            effective_regular_workers = (
                regular_workers if use_process_parser else regular_thread_workers
            )
            if effective_regular_workers:
                executor_parts.append(f"普通卡 {effective_regular_workers}")
            if scene_workers:
                effective_scene_workers = (
                    scene_workers
                    if use_process_parser
                    else min(scene_workers, MOD_CHECK_SCENE_THREAD_FALLBACK_MAX)
                )
                executor_parts.append(f"场景卡 {effective_scene_workers}")
            parse_executor_text = (
                f"{parse_execution_mode} " + " / ".join(executor_parts)
            ).rstrip()
            lines.extend(
                [
                    "耗时统计：",
                    f"- 总耗时：{elapsed_seconds:.2f} 秒",
                    f"- 解析卡片依赖：墙钟 {parse_wall_seconds:.2f} 秒 / 累计 {parse_seconds:.2f} 秒 / {parse_executor_text}",
                    *(
                        [f"- 普通卡并行：{regular_limit_text}"]
                        if regular_limit_text
                        else []
                    ),
                    *([f"- 场景并行：{scene_limit_text}"] if scene_limit_text else []),
                    f"- 查询索引缓存：{index_seconds:.2f} 秒",
                    f"- 生成检查结果：{report_seconds:.2f} 秒",
                    "- 快速模式：小文件优先解析卡片以尽快反馈进度；普通卡按 CPU 与批次数、场景卡按内存、CPU 与卡片数量自动降低并发，两类任务共享进程池；场景卡继续跳过 PluginListTool/BepInEx 插件诊断，未命中全局索引时不做实时全目录扫描。",
                    "",
                ]
            )
            self.finished.emit(
                {
                    "reports": reports,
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
        self.progress.setLabelText(str(message or "正在检查 Mod 缺失..."))

    @Slot(object)
    def on_finished(self, payload):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            self.pending_result = payload
        finally:
            self.thread.quit()

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            self.pending_error = str(error or "卡片依赖检查队列执行失败。")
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
                    target, "检查失败", message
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
