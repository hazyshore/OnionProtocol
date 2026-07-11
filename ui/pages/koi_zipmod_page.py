from pathlib import Path
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
import json
import subprocess
import sys
import threading
import time
import zipfile

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, QThread, Signal, Qt, Slot, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QProgressDialog,
    QComboBox,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui.dialogs import ThemedDialog, configure_total_progress_dialog, fix_progress_dialog_width
from ui.floating_scrollbars import FloatingScrollBars
from ui.queue_widgets import DropListWidget
from ui.resource_browser_v2.shared import _game_from_configured_path, _paths_for_game
from ui.resource_browser_v2.dependency_report import dependency_report_to_text
from ui.resource_browser_v2.file_ops import _copy_files_skip_existing, _path_match_key
from ui.zipmod_mod_check_settings import mod_check_queue_parse_workers, normalize_mod_check_queue_parse_workers

from core.koi_tools import (
    build_global_zipmod_index,
    clear_zipmod_cache_detail,
    detect_card,
    load_global_zipmod_scan,
    load_global_zipmod_scan_for_guids,
    load_global_zipmod_status,
    load_global_zipmod_preview_rows,
    add_zipmods_to_global_index,
    move_unused_zipmods_to_repository,
    organize_zipmods_by_author_from_global_index,
    save_zipmod_index,
    scan_zipmods_result_cached,
)
from core.koi_loader.dependency_reader import (
    extract_plugin_records_from_card,
    extract_requirements_from_card,
)
from core.koi_loader.scene_data import extract_scene_zipmod_requirements
from core.koi_loader.material_shader_resolver import MaterialShaderResolver, extract_material_shader_requirements_from_card
from core.koi_loader.mod_check_parser import parse_card_mod_requirements_fast, parse_card_mod_requirements_fast_batch
from core.koi_loader.models import DependencyCheckResult, DependencyResolution, MaterialShaderResolution, ZipmodScanResult
from core.koi_loader.zipmod_cache import AUTHOR_ORGANIZE_FOLDER, _author_folder_name, lookup_zipmod_hit
from core.koi_loader.zipmod_dependency_resolver import ZipmodDependencyResolver
from core.koi_loader.zipmod_reader import read_zipmod_manifest
from core.koi_loader.cloud_mirror import CloudMirrorEntry, download_cloud_mirror_entry, normalize_cloud_config, resolve_cloud_mirror_v2


ZIPMOD_PREVIEW_LIMIT = 500
ZIPMOD_PREVIEW_PATH_ROLE = int(Qt.ItemDataRole.UserRole.value) + 1
ZIPMOD_PREVIEW_GUID_ROLE = int(Qt.ItemDataRole.UserRole.value) + 2
MOD_USAGE_CARD_PATH_ROLE = int(Qt.ItemDataRole.UserRole.value) + 3
MOD_USAGE_GUID_ROLE = int(Qt.ItemDataRole.UserRole.value) + 4
MOD_USAGE_ROW_ID_ROLE = int(Qt.ItemDataRole.UserRole.value) + 5
ZIPMOD_PREVIEW_HEADER_HEIGHT_SCALE = 0.4
MOD_CHECK_SCENE_PARSE_WORKERS_MAX = 4
MOD_USAGE_COLUMNS = ["卡片", "游戏", "GUID", "Mod 名称", "本地状态", "云端状态"]
MOD_REPOSITORY_CONFIGS = (
    ("mod_repository", "Mod 仓库"),
    ("mod_repository_2", "Mod 仓库 2"),
)


def _fit_zipmod_badge_label(label: QLabel | None) -> None:
    if label is None:
        return
    try:
        label.ensurePolished()
        label.setMinimumWidth(max(1, label.sizeHint().width()))
        label.setMaximumWidth(16777215)
        label.updateGeometry()
    except RuntimeError:
        pass
_MOD_CHECK_CARD_DEP_CACHE: dict[str, dict[str, object]] = {}
_MOD_CHECK_CARD_DEP_CACHE_LIMIT = 2048
_MOD_CHECK_CARD_DEP_CACHE_LOCK = threading.Lock()
COPYABLE_LOCAL_STATUSES = {"仓库可补", "GUID命中需确认", "Shader仓库有"}
SCENE_AUTHOR_ORGANIZE_FOLDER = "ForStudioScenesLoading"

def _mod_check_queue_req_guid(req) -> str:
    return str(getattr(req, "guid", "") or "").strip()


def _mod_check_queue_req_detail(req) -> str:
    detail: list[str] = []
    source = str(getattr(req, "source", "") or "").strip()
    if source:
        detail.append(f"source={source}")
    slot = str(getattr(req, "slot", "") or "").strip()
    if slot:
        detail.append(f"slot={slot}")
    local_slot = str(getattr(req, "local_slot", "") or "").strip()
    if local_slot:
        detail.append(f"local_slot={local_slot}")
    category = str(getattr(req, "category", "") or "").strip()
    if category:
        detail.append(f"category={category}")
    property_name = str(getattr(req, "property_name", "") or "").strip()
    if property_name:
        detail.append(f"property={property_name}")
    ext_id = str(getattr(req, "ext_id", "") or "").strip()
    if ext_id:
        detail.append(f"ext_id={ext_id}")
    return " | ".join(detail)


def _append_mod_check_queue_guid_section(lines: list[str], title: str, requirements: list, report=None) -> None:
    if not requirements:
        return
    lines.append(f"  {title}：")
    for req in requirements:
        guid = _mod_check_queue_req_guid(req) or "(empty guid)"
        parts = [f"    - {guid}"]
        detail = _mod_check_queue_req_detail(req)
        if detail:
            parts.append(detail)
        resolution = report.resolution_for(guid) if report is not None and hasattr(report, "resolution_for") else None
        if resolution is not None:
            status = str(getattr(resolution, "status", "") or "").strip()
            if status and status not in {"available", "not_found"}:
                parts.append(f"status={status}")
            mod_name = str(getattr(resolution, "mod_name", "") or "").strip()
            relative_path = str(getattr(resolution, "relative_path", "") or "").strip()
            if mod_name:
                parts.append(f"mod={mod_name}")
            if relative_path:
                parts.append(f"path={relative_path}")
            candidate_count = int(getattr(resolution, "candidate_count", 0) or 0)
            if candidate_count:
                parts.append(f"candidates={candidate_count}")
            diagnostic = str(getattr(resolution, "diagnostic", "") or "").strip()
            if diagnostic:
                parts.append(diagnostic)
        lines.append(" | ".join(parts))


def _zipmod_progress_file_name(path: str) -> str:
    text = str(path or "").strip()
    if not text:
        return "正在准备..."
    try:
        return Path(text).name or text
    except Exception:
        return text


def _zipmod_progress_text(action: str, current: int, total: int, message: str, source_label: str = "") -> str:
    lines = [line.strip() for line in str(message or "").splitlines() if line.strip()]
    source = source_label
    path = ""
    if len(lines) >= 2:
        source = lines[0]
        path = lines[-1]
    elif lines:
        path = lines[0]
    count = f"{max(int(current), 0)}/{max(int(total), 1)}" if int(total or 0) > 0 else f"已处理 {max(int(current), 0)} 个"
    name = _zipmod_progress_file_name(path)
    if source:
        return f"{action}：{source}\n{count}\n{name}"
    return f"{action}：{count}\n{name}"


def _zipmod_unused_move_progress_text(current: int, total: int, message: str) -> str:
    lines = [line.strip() for line in str(message or "").splitlines() if line.strip()]
    phase = lines[0] if lines else "正在处理无用 Mod"
    detail = lines[-1] if len(lines) >= 2 else ""
    count = f"{max(int(current), 0)}/{max(int(total), 1)}" if int(total or 0) > 0 else f"已处理 {max(int(current), 0)} 项"
    try:
        name = Path(detail).name if detail else ""
    except Exception:
        name = detail
    return f"{phase}\n{count}\n{name or detail or '准备中...'}"


def _zipmod_author_progress_text(current: int, total: int, message: str) -> str:
    lines = [line.strip() for line in str(message or "").splitlines() if line.strip()]
    source = lines[0] if lines else "按作者整理"
    path = lines[-1] if len(lines) >= 2 else ""
    count = f"{max(int(current), 0)}/{max(int(total), 1)}" if int(total or 0) > 0 else f"已处理 {max(int(current), 0)} 项"
    try:
        name = Path(path).name if path else ""
    except Exception:
        name = path
    return f"{source}\n{count}\n{name or '准备中...'}"


def _set_zipmod_preview_info(self, text: str, compact: str | None = None) -> None:
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is None:
        return
    full_text = str(text or "")
    display_text = str(compact if compact is not None else full_text)
    label.setText(display_text)
    label.setToolTip(full_text if full_text and full_text != display_text else "")


def _log_zipmod_report(self, lines, prefix: str = "[Mod 仓库]") -> None:
    logger = getattr(self, "log", None)
    if not callable(logger):
        return
    if isinstance(lines, str):
        text = lines
    else:
        text = "\n".join(str(line) for line in (lines or []))
    if not text.strip():
        return
    logger(f"{prefix}\n{text}")


def _show_zipmod_mod_usage_table(self) -> None:
    stack = getattr(self, "koi_zipmod_result_stack", None)
    if stack is not None and stack.count() > 0:
        stack.setCurrentIndex(0)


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


def _remember_mod_check_queue_metadata(self, path: str | Path, metadata: dict[str, object] | None) -> None:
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


_MOD_CHECK_QUEUE_ALLOWED_CARD_TYPES = {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character", "clothes", "scene"}
_MOD_CHECK_QUEUE_ALLOWED_FILE_TYPES = {"character", "coordinate", "scene"}


def _mod_check_queue_file_type_from_card_type(card_type: str) -> str:
    value = str(card_type or "").strip().lower()
    if value == "scene":
        return "scene"
    if value == "clothes":
        return "coordinate"
    if value in {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character"}:
        return "character"
    return ""


def _mod_check_queue_metadata_is_allowed(metadata: dict[str, object] | None) -> bool:
    file_type = str((metadata or {}).get("file_type", "") or "").strip().lower()
    return not file_type or file_type in _MOD_CHECK_QUEUE_ALLOWED_FILE_TYPES


def _mod_check_queue_card_metadata(path: str | Path) -> tuple[bool, str, dict[str, str]]:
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
    return True, "", {
        "file_type": _mod_check_queue_file_type_from_card_type(card_type),
        "card_type": card_type,
    }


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
            metadata = card_metadata.get(path) or card_metadata.get(path.lower()) or card_metadata.get(Path(path).name) or {}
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
        lines.append(f"新增：{len(added)} 张 | 已在队列：{len(already)} 张 | 未加入：{len(rejected)} 项")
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
    has_current_reports = bool(current_keys) and all(key in reports for key in current_keys)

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
            button.setToolTip(f"加入已配置的 {game.upper()} 女性/男性角色卡目录中的 PNG。")
        else:
            button.setToolTip(f"请先到软件设置里配置 {game.upper()} 游戏根目录。")

    export_missing_button = getattr(self, "koi_zipmod_export_missing_list_button", None)
    if export_missing_button is not None:
        export_missing_button.setEnabled((not busy) and has_items and has_current_reports)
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
            import_missing_button.setToolTip("先导入缺失清单，再从当前电脑的全局索引导出可提供 Mod。")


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
        QMessageBox.information(self, "提示", "当前 Mod 仓库还有任务正在执行，请稍后再检查队列。")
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
        jobs.append({
            "path": str(path),
            "game": game,
            "file_type": file_type,
            "fallback_game": fallback_game,
            "kk_mods": kk_mods,
            "kks_mods": kks_mods,
            "mods": kk_mods if (game or fallback_game) == "kk" else kks_mods,
            "repo": primary_repo,
            "repo_sources": list(repo_sources),
        })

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
    worker = _ZipmodModCheckQueueWorker(jobs, parse_workers=mod_check_queue_parse_workers(self))
    worker.moveToThread(thread)
    bridge = _ZipmodModCheckQueueUiBridge(self, progress, thread)
    progress.canceled.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(bridge.on_thread_finished, Qt.ConnectionType.QueuedConnection)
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


def _queue_report_local_status(report, req) -> tuple[str, str, str]:
    guid = _mod_check_queue_req_guid(req)
    resolution = report.resolution_for(guid) if report is not None and hasattr(report, "resolution_for") else None
    status = str(getattr(resolution, "status", "") or "").strip().lower()
    if status == "installed":
        label = "已安装"
    elif status == "available":
        label = "仓库可补"
    elif status == "guid_only":
        label = "GUID命中需确认"
    elif status == "mismatch":
        label = "版本不匹配"
    else:
        label = "仓库未找到"
    mod_name = str(getattr(resolution, "mod_name", "") or "")
    path = str(getattr(resolution, "path", "") or getattr(resolution, "relative_path", "") or "")
    return label, mod_name, path


def _queue_report_shader_status(report, shader_req) -> tuple[str, str, str, str]:
    shader_name = str(getattr(shader_req, "shader_name", "") or "").strip()
    resolution = report.shader_resolution_for(shader_name) if report is not None and hasattr(report, "shader_resolution_for") else None
    status = str(getattr(resolution, "status", "") or "").strip().lower()
    if status == "installed":
        label = "Shader已安装"
    elif status == "available":
        label = "Shader仓库有"
    else:
        label = "Shader缺失"
    mod_name = str(getattr(resolution, "mod_name", "") or "")
    path = str(getattr(resolution, "path", "") or getattr(resolution, "relative_path", "") or "")
    diagnostic = str(getattr(resolution, "diagnostic", "") or "")
    return label, mod_name, path, diagnostic


def _mod_check_queue_card_type_label(card_type: str) -> str:
    value = str(card_type or "").strip().lower()
    if value == "scene":
        return "场景卡"
    if value == "coordinate":
        return "服装卡"
    return "角色卡"


def _target_folder_for_mod_requirement(card_type: str, source: str) -> str:
    card_type = str(card_type or "").strip().lower()
    source = str(source or "").strip().lower()
    if card_type == "scene" and source.startswith("scene_modid"):
        return SCENE_AUTHOR_ORGANIZE_FOLDER
    return AUTHOR_ORGANIZE_FOLDER


def _mod_requirement_source_label(card_type: str, source: str) -> str:
    source = str(source or "").strip().lower()
    if str(card_type or "").strip().lower() == "scene":
        if source.startswith("scene_modid"):
            return "场景本体"
        if source.startswith("scene_embedded_kkex"):
            return "内嵌角色"
    return ""


def _configured_mod_repositories(cfg: dict[str, object] | None) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    cfg = cfg or {}
    for source_key, source_label in MOD_REPOSITORY_CONFIGS:
        root = str(cfg.get(source_key, "") or "").strip()
        if not root:
            continue
        root_key = _path_match_key(root)
        if root_key in seen:
            continue
        seen.add(root_key)
        items.append({
            "source_key": source_key,
            "source_label": source_label,
            "game": "repository",
            "root": root,
        })
    return items


def _repository_source_label(source_key: str) -> str:
    key = str(source_key or "").strip()
    for candidate_key, label in MOD_REPOSITORY_CONFIGS:
        if candidate_key == key:
            return label
    return key or "Mod 仓库"


def _merge_zipmod_scans(scans: list[object], *, root: str = "") -> ZipmodScanResult | None:
    usable = [scan for scan in scans if scan is not None]
    if not usable:
        return None
    merged = ZipmodScanResult(root=root or ";".join(str(getattr(scan, "root", "") or "") for scan in usable))
    for scan in usable:
        for guid, info in (getattr(scan, "index", {}) or {}).items():
            key = str(guid or "").strip().lower()
            if not key:
                continue
            if key in merged.index:
                merged.duplicates.append(info)
            else:
                merged.index[key] = info
        merged.duplicates.extend(list(getattr(scan, "duplicates", []) or []))
        merged.bad_files.extend(list(getattr(scan, "bad_files", []) or []))
        merged.warnings.extend(list(getattr(scan, "warnings", []) or []))
    return merged


def _initial_cloud_status_for_mod_usage(self, guid: str, local_status: str) -> str:
    if local_status not in {"仓库未找到", "Shader缺失"}:
        return ""
    return "未检查"


def _build_mod_usage_rows_from_reports(self, paths: list[str], reports: dict[str, object]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for path in paths:
        report = reports.get(_path_match_key(path))
        if report is None:
            continue
        card_path = str(getattr(report, "card_path", "") or path)
        card_name = Path(card_path).name
        game = str(getattr(report, "game", "") or _queue_card_game(self, path) or "").upper()
        card_type = str(getattr(report, "card_type", "") or _mod_check_queue_metadata_for_path(self, path).get("file_type", "") or "").strip().lower()
        for req in getattr(report, "required", []) or []:
            guid = _mod_check_queue_req_guid(req)
            if not guid:
                continue
            local_status, mod_name, mod_path = _queue_report_local_status(report, req)
            resolution = report.resolution_for(guid) if hasattr(report, "resolution_for") else None
            source = str(getattr(req, "source", "") or "")
            target_folder = _target_folder_for_mod_requirement(card_type, source)
            source_label = _mod_requirement_source_label(card_type, source)
            rows.append({
                "card": card_name,
                "card_path": card_path,
                "card_type": card_type,
                "game": game,
                "guid": guid,
                "shader_name": "",
                "category": str(getattr(req, "category", "") or ""),
                "slot": str(getattr(req, "slot", "") or ""),
                "property_name": str(getattr(req, "property_name", "") or ""),
                "local_status": local_status,
                "cloud_status": _initial_cloud_status_for_mod_usage(self, guid, local_status),
                "cloud_name": "",
                "mod_name": mod_name,
                "source": source,
                "source_label": source_label,
                "target_folder": target_folder,
                "detail": _mod_check_queue_req_detail(req),
                "diagnostic": str(getattr(resolution, "diagnostic", "") or ""),
                "path": mod_path,
            })
        for shader_req in getattr(report, "shader_required", []) or []:
            shader_name = str(getattr(shader_req, "shader_name", "") or "").strip()
            if not shader_name:
                continue
            local_status, mod_name, mod_path, diagnostic = _queue_report_shader_status(report, shader_req)
            samples = list(getattr(shader_req, "sample_materials", []) or [])
            detail = f"MaterialEditor Shader | materials={getattr(shader_req, 'material_count', 0) or 0}"
            if samples:
                detail += " | " + ", ".join(str(item) for item in samples[:4])
            rows.append({
                "card": card_name,
                "card_path": card_path,
                "card_type": card_type,
                "game": game,
                "guid": "",
                "shader_name": shader_name,
                "local_status": local_status,
                "cloud_status": _initial_cloud_status_for_mod_usage(self, "", local_status),
                "cloud_name": "",
                "mod_name": mod_name or shader_name,
                "source": "materialeditor_shader",
                "source_label": "",
                "target_folder": AUTHOR_ORGANIZE_FOLDER,
                "detail": detail,
                "diagnostic": diagnostic,
                "path": mod_path,
            })
    return rows


def _mod_usage_item(value: object, row: dict[str, str]) -> QTableWidgetItem:
    item = QTableWidgetItem(str(value or ""))
    item.setData(MOD_USAGE_CARD_PATH_ROLE, row.get("card_path", ""))
    item.setData(MOD_USAGE_GUID_ROLE, row.get("guid", ""))
    item.setData(MOD_USAGE_ROW_ID_ROLE, row.get("_usage_row_id", ""))
    tip_parts = [
        f"卡片：{row.get('card_path', '')}",
    ]
    if row.get("guid"):
        tip_parts.append(f"GUID：{row.get('guid', '')}")
    if row.get("shader_name"):
        tip_parts.append(f"Shader：{row.get('shader_name', '')}")
    if row.get("detail"):
        tip_parts.append(f"详情：{row.get('detail')}")
    if row.get("source_label"):
        tip_parts.append(f"来源：{row.get('source_label')}")
    if row.get("target_folder"):
        tip_parts.append(f"复制目标：Mods/{row.get('target_folder')}/作者名")
    if row.get("diagnostic"):
        tip_parts.append(f"诊断：{row.get('diagnostic')}")
    if row.get("_cloud_candidates"):
        tip_parts.append(f"云端候选：{len(row.get('_cloud_candidates') or [])} 个")
    if row.get("path"):
        tip_parts.append(f"路径：{row.get('path')}")
    item.setToolTip("\n".join(part for part in tip_parts if part))
    local_status = row.get("local_status", "")
    cloud_status = row.get("cloud_status", "")
    if cloud_status in {"云端可补", "云端Shader可补"}:
        item.setForeground(Qt.GlobalColor.darkCyan)
    elif cloud_status == "云端多候选需确认":
        item.setForeground(Qt.GlobalColor.darkMagenta)
    elif local_status == "仓库未找到":
        item.setForeground(Qt.GlobalColor.red)
    elif local_status == "仓库可补":
        item.setForeground(Qt.GlobalColor.darkYellow)
    elif local_status in {"GUID命中需确认", "版本不匹配", "Shader缺失"}:
        item.setForeground(Qt.GlobalColor.darkMagenta)
    elif local_status == "Shader仓库有":
        item.setForeground(Qt.GlobalColor.darkYellow)
    elif local_status in {"已安装", "已下载", "已下载到仓库"}:
        item.setForeground(Qt.GlobalColor.darkGreen)
    elif local_status == "Shader已安装":
        item.setForeground(Qt.GlobalColor.darkGreen)
    return item


def _mod_usage_filter_accepts(row: dict[str, str], mode: str) -> bool:
    if mode == "all":
        return True
    if mode == "installed":
        return row.get("local_status") == "已安装"
    if mode == "missing":
        return row.get("local_status") in {"仓库可补", "仓库未找到", "GUID命中需确认", "版本不匹配", "Shader仓库有", "Shader缺失"}
    if mode == "available":
        return row.get("local_status") in COPYABLE_LOCAL_STATUSES
    if mode == "not_found":
        return row.get("local_status") == "仓库未找到"
    if mode == "cloud_available":
        return row.get("cloud_status") in {"云端可补", "云端Shader可补"}
    if mode == "cloud_checked":
        return bool(row.get("cloud_status")) and row.get("cloud_status") != "未检查"
    return True


def _ensure_mod_usage_row_ids(rows: list[dict[str, str]]) -> None:
    for index, row in enumerate(rows):
        if not row.get("_usage_row_id"):
            card = _path_match_key(row.get("card_path", ""))
            guid = str(row.get("guid", "") or "").strip().lower()
            shader_name = str(row.get("shader_name", "") or "").strip().lower()
            target_folder = str(row.get("target_folder", "") or "").strip().lower()
            row["_usage_row_id"] = f"{index}:{card}:{guid or shader_name}:{target_folder}"


def _selected_mod_usage_row_ids(self) -> set[str]:
    table = getattr(self, "koi_zipmod_mod_usage_table", None)
    if table is None:
        return set()
    selection = table.selectionModel()
    selected_rows = selection.selectedRows() if selection is not None else []
    row_ids: set[str] = set()
    for index in selected_rows:
        item = table.item(int(index.row()), 0)
        if item is None:
            continue
        row_id = str(item.data(MOD_USAGE_ROW_ID_ROLE) or "").strip()
        if row_id:
            row_ids.add(row_id)
    return row_ids


def _mod_usage_rows_for_current_scope(self) -> tuple[list[dict[str, str]], bool]:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    selected_ids = _selected_mod_usage_row_ids(self)
    if not selected_ids:
        return rows, False
    return [row for row in rows if str(row.get("_usage_row_id", "") or "") in selected_ids], True


def _update_mod_usage_cloud_button_state(self) -> None:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    scoped_rows, has_selection = _mod_usage_rows_for_current_scope(self)
    scope_text = "选中行" if has_selection else "当前表格"
    busy = bool(getattr(self, "koi_zipmod_operation_busy", False))
    has_cloud_check_target = any(
        (
            row.get("local_status") == "仓库未找到"
            and bool(str(row.get("guid", "") or "").strip())
        )
        or (
            row.get("local_status") == "Shader缺失"
            and bool(str(row.get("shader_name", "") or "").strip())
            and str(row.get("card_type", "") or "").strip().lower() != "scene"
        )
        for row in scoped_rows
    )
    has_cloud_download_target = any(
        (
            row.get("cloud_status") in {"云端可补", "云端Shader可补"}
            and row.get("_cloud_entry") is not None
        )
        or (
            row.get("cloud_status") == "云端多候选需确认"
            and bool(row.get("_cloud_candidates"))
        )
        for row in scoped_rows
    )
    has_copy_target = any(row.get("local_status") in COPYABLE_LOCAL_STATUSES for row in scoped_rows)

    copy_button = getattr(self, "koi_zipmod_mod_copy_button", None)
    if copy_button is not None:
        copy_button.setEnabled((not busy) and has_copy_target)
        if busy:
            copy_button.setToolTip("当前 Mod 仓库任务执行中")
        elif has_copy_target:
            copy_button.setToolTip(f"复制{scope_text}中可补的部件/Shader Mod；选中依赖行时只复制选中的可补项。")
        else:
            copy_button.setToolTip(f"{scope_text}没有可复制的部件/Shader Mod。")

    status_button = getattr(self, "koi_zipmod_cloud_status_button", None)
    if status_button is not None:
        status_button.setEnabled((not busy) and has_cloud_check_target)
        if busy:
            status_button.setToolTip("当前 Mod 仓库任务执行中")
        elif has_cloud_check_target:
            status_button.setToolTip(f"检查{scope_text}中的缺失 GUID / Shader 是否云端可补；选中依赖行时只检查选中项。")
        else:
            status_button.setToolTip(f"{scope_text}没有需要检查云端的缺失 GUID / Shader。")

    download_button = getattr(self, "koi_zipmod_cloud_download_button", None)
    if download_button is not None:
        download_button.setEnabled((not busy) and has_cloud_download_target)
        if busy:
            download_button.setToolTip("当前 Mod 仓库任务执行中")
        elif has_cloud_download_target:
            download_button.setToolTip(f"下载{scope_text}中“云端可补”的部件/Shader Mod；多候选会先弹窗手动选择。")
        else:
            download_button.setToolTip(f"{scope_text}没有云端可补 Mod；请先检查云端状态。")


def refresh_mod_usage_table(self) -> None:
    table = getattr(self, "koi_zipmod_mod_usage_table", None)
    if table is None:
        return
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    _ensure_mod_usage_row_ids(rows)
    combo = getattr(self, "koi_zipmod_mod_usage_filter", None)
    mode = str((combo.currentData() if combo is not None else "all") or "all")
    filtered = [row for row in rows if _mod_usage_filter_accepts(row, mode)]
    table.setSortingEnabled(False)
    table.setRowCount(len(filtered))
    for index, row in enumerate(filtered):
        display_mod_name = row.get("cloud_name") if row.get("cloud_status") in {"云端可补", "云端Shader可补"} and not row.get("mod_name") else row.get("mod_name")
        values = [
            row.get("card", ""),
            row.get("game", ""),
            row.get("guid", ""),
            display_mod_name or "",
            row.get("local_status", ""),
            row.get("cloud_status", ""),
        ]
        for column, value in enumerate(values):
            table.setItem(index, column, _mod_usage_item(value, row))
        table.setRowHeight(index, 28)
    table.setSortingEnabled(True)
    label = getattr(self, "koi_zipmod_mod_usage_summary", None)
    if label is not None:
        total = len(rows)
        cloud_available = sum(1 for row in rows if row.get("cloud_status") in {"云端可补", "云端Shader可补"})
        cloud_candidates = sum(1 for row in rows if row.get("cloud_status") == "云端多候选需确认")
        suffix = ""
        if cloud_available:
            suffix += f"｜云端可补 {cloud_available}"
        if cloud_candidates:
            suffix += f"｜多候选 {cloud_candidates}"
        label.setText(f"表格：{len(filtered)} / {total} 行" + suffix)
    _update_mod_usage_cloud_button_state(self)


def toggle_zipmod_result_view(self) -> None:
    stack = getattr(self, "koi_zipmod_result_stack", None)
    if stack is None:
        return
    target = 0
    stack.setCurrentIndex(target)
    button = getattr(self, "koi_zipmod_result_view_button", None)
    if button is not None:
        button.setText("卡片依赖")
        button.setEnabled(False)


def check_mod_usage_cloud_status(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "当前 Mod 仓库任务执行中，请稍候。")
        return
    rows, has_selection = _mod_usage_rows_for_current_scope(self)
    requirements: list[dict[str, str]] = []
    seen_reqs: set[tuple[str, str, str, str]] = set()
    for row in rows:
        if row.get("local_status") != "仓库未找到":
            continue
        guid = str(row.get("guid", "") or "").strip().lower()
        if not guid:
            continue
        category = str(row.get("category", "") or "").strip()
        slot = str(row.get("slot", "") or "").strip()
        property_name = str(row.get("property_name", "") or "").strip()
        key = (guid, category, slot, property_name)
        if key in seen_reqs:
            continue
        seen_reqs.add(key)
        requirements.append({"guid": guid, "category": category, "slot": slot, "property_name": property_name})
    shaders = sorted({
        str(row.get("shader_name", "") or "").strip()
        for row in rows
        if row.get("local_status") == "Shader缺失"
        and str(row.get("card_type", "") or "").strip().lower() != "scene"
        and str(row.get("shader_name", "") or "").strip()
    }, key=str.lower)
    if not requirements and not shaders:
        scope = "选中行里" if has_selection else "当前表格"
        QMessageBox.information(self, "提示", f"{scope}没有需要查询云端的缺失 GUID / Shader。\n\n本地可补的 Mod 请使用复制可补。")
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    config = normalize_cloud_config(cfg.get("cloud_mirror", {}) if isinstance(cfg.get("cloud_mirror", {}), dict) else {})
    if not config.is_ready:
        QMessageBox.information(self, "云端补全未启用", "请先到软件设置里启用云端 Mod 补全并填写 Endpoint。")
        return
    scope_text = "选中" if has_selection else "全部"
    total_targets = len(requirements) + len(shaders)
    _set_cloud_download_progress(self, 0, max(1, (total_targets + max(1, int(config.max_guids_per_request or 80)) - 1) // max(1, int(config.max_guids_per_request or 80))), f"准备检查{scope_text} {len(requirements)} 个 GUID / {len(shaders)} 个 Shader")
    _set_zipmod_repository_busy(self, True, f"正在检查云端状态：{scope_text} {total_targets} 项")
    worker = _CloudStatusCheckWorker(requirements, shaders, config)
    self.koi_zipmod_cloud_status_worker = worker
    worker.progress.connect(lambda current, total, message: _set_cloud_download_progress(self, current, total, message))
    worker.finishedResult.connect(lambda result: _finish_cloud_status_check(self, result))
    worker.finished.connect(worker.deleteLater)
    worker.start()


def _mod_usage_cloud_scope_summary(rows: list[dict[str, str]], checked_items: int) -> list[str]:
    missing_rows = [row for row in rows if row.get("local_status") in {"仓库可补", "仓库未找到", "GUID命中需确认", "版本不匹配", "Shader缺失"}]
    repo_available_rows = [row for row in rows if row.get("local_status") == "仓库可补"]
    repo_guid_only_rows = [row for row in rows if row.get("local_status") == "GUID命中需确认"]
    repo_mismatch_rows = [row for row in rows if row.get("local_status") == "版本不匹配"]
    repo_not_found_rows = [row for row in rows if row.get("local_status") == "仓库未找到"]
    shader_not_found_rows = [row for row in rows if row.get("local_status") == "Shader缺失"]
    lines = [
        "",
        f"本地缺失表格项：{len(missing_rows)} 项",
        f"- 仓库可补：{len(repo_available_rows)} 项",
        f"- GUID 命中需确认：{len(repo_guid_only_rows)} 项",
        f"- 版本不匹配：{len(repo_mismatch_rows)} 项",
        f"- 仓库未找到：{len(repo_not_found_rows)} 项",
        f"- Shader 缺失：{len(shader_not_found_rows)} 项",
    ]
    lines.append(f"本次云端检查 GUID / Shader：{checked_items} 项")
    return lines


def _cloud_candidate_entry_from_dict(parent: object, candidate: dict[str, object]) -> CloudMirrorEntry:
    parent_kind = str(getattr(parent, "kind", "guid") or "guid").strip().lower()
    parent_guid = str(getattr(parent, "guid", "") or "").strip().lower()
    parent_shader = str(getattr(parent, "shader_name", "") or "")
    migrations = candidate.get("migration_guids") or []
    if not isinstance(migrations, list):
        migrations = []
    status = str(candidate.get("status") or "").strip().lower()
    if not status and (candidate.get("ticket") or candidate.get("download_url") or candidate.get("url") or candidate.get("sha256")):
        status = "available"
    return CloudMirrorEntry(
        guid=str(candidate.get("guid") or candidate.get("expected_guid") or parent_guid).strip().lower(),
        status=status or "not_found",
        kind=str(candidate.get("kind") or parent_kind or "guid").strip().lower(),
        shader_name=str(candidate.get("shader_name") or candidate.get("shader") or candidate.get("expected_shader") or parent_shader),
        name=str(candidate.get("name") or ""),
        version=str(candidate.get("version") or ""),
        author=str(candidate.get("author") or ""),
        size=int(candidate.get("size") or 0),
        sha256=str(candidate.get("sha256") or "").strip().lower(),
        ticket=str(candidate.get("ticket") or ""),
        download_url=str(candidate.get("download_url") or candidate.get("url") or ""),
        primary_guid=str(candidate.get("primary_guid") or candidate.get("guid") or parent_guid).strip().lower(),
        migration_guids=[str(item or "").strip().lower() for item in migrations if str(item or "").strip()],
        match_confidence=str(candidate.get("match_confidence") or candidate.get("confidence") or getattr(parent, "match_confidence", "") or "").strip().lower(),
        expected_guid=str(candidate.get("expected_guid") or parent_guid or candidate.get("guid") or "").strip().lower(),
        expected_shader=str(candidate.get("expected_shader") or parent_shader or candidate.get("shader_name") or ""),
        expires_at=float(candidate.get("expires_at") or getattr(parent, "expires_at", 0.0) or 0.0),
    )


def _cloud_candidate_entries_for_row(row: dict[str, object]) -> list[CloudMirrorEntry]:
    parent = row.get("_cloud_multi_entry") or row.get("_cloud_entry")
    entries: list[CloudMirrorEntry] = []
    for candidate in list(row.get("_cloud_candidates") or []):
        if isinstance(candidate, CloudMirrorEntry):
            entries.append(candidate)
        elif isinstance(candidate, dict):
            entries.append(_cloud_candidate_entry_from_dict(parent, candidate))
    return _dedupe_cloud_candidate_entries(entries)


def _dedupe_cloud_candidate_entries(entries: list[CloudMirrorEntry]) -> list[CloudMirrorEntry]:
    out: list[CloudMirrorEntry] = []
    by_key: dict[str, CloudMirrorEntry] = {}
    for entry in entries:
        key = str(entry.sha256 or "").strip().lower()
        if not key:
            key = "|".join([
                str(entry.guid or "").strip().lower(),
                str(entry.shader_name or "").strip().lower(),
                str(entry.name or "").strip().lower(),
                str(entry.version or "").strip().lower(),
                str(entry.author or "").strip().lower(),
            ])
        if not key:
            out.append(entry)
            continue
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = entry
            out.append(entry)
            continue
        if not existing.ticket and entry.ticket:
            existing.ticket = entry.ticket
        if not existing.download_url and entry.download_url:
            existing.download_url = entry.download_url
        for attr in ("guid", "kind", "shader_name", "name", "version", "author", "primary_guid", "match_confidence", "expected_guid", "expected_shader"):
            if not getattr(existing, attr, "") and getattr(entry, attr, ""):
                setattr(existing, attr, getattr(entry, attr))
        if not existing.size and entry.size:
            existing.size = entry.size
        if not existing.migration_guids and entry.migration_guids:
            existing.migration_guids = list(entry.migration_guids)
        if not existing.expires_at and entry.expires_at:
            existing.expires_at = entry.expires_at
    return out


def _row_cloud_available_label(row: dict[str, object]) -> str:
    return "云端Shader可补" if str(row.get("shader_name", "") or "").strip() else "云端可补"


def _finish_cloud_status_check(self, result: dict[str, object]) -> None:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    entries = list(result.get("entries") or [])
    by_guid = {str(getattr(item, "guid", "") or "").strip().lower(): item for item in entries if str(getattr(item, "kind", "guid") or "guid").lower() != "shader"}
    by_shader = {str(getattr(item, "shader_name", "") or "").strip().lower(): item for item in entries if str(getattr(item, "kind", "") or "").lower() == "shader"}
    for row in rows:
        entry = None
        if row.get("local_status") == "仓库未找到":
            guid = str(row.get("guid", "") or "").strip().lower()
            entry = by_guid.get(guid)
            available_label = "云端可补"
        elif row.get("local_status") == "Shader缺失":
            shader = str(row.get("shader_name", "") or "").strip().lower()
            entry = by_shader.get(shader)
            available_label = "云端Shader可补"
        else:
            continue
        if entry and getattr(entry, "available", False):
            row["cloud_status"] = available_label
            row["cloud_name"] = getattr(entry, "name", "") or ""
            row["_cloud_entry"] = entry
            row["_cloud_multi_entry"] = None
            row["_cloud_candidates"] = []
            if getattr(entry, "name", "") and not row.get("mod_name"):
                row["mod_name"] = getattr(entry, "name", "")
            row["diagnostic"] = str(getattr(entry, "match_confidence", "") or row.get("diagnostic", ""))
        elif entry and str(getattr(entry, "status", "") or "").lower() == "multi_candidate":
            row["cloud_status"] = "云端多候选需确认"
            row["cloud_name"] = ""
            row["_cloud_entry"] = None
            row["_cloud_multi_entry"] = entry
            row["_cloud_candidates"] = list(getattr(entry, "candidates", []) or [])
            candidate_count = len(_cloud_candidate_entries_for_row(row))
            row["diagnostic"] = f"云端候选 {candidate_count} 个，需要人工确认。"
        else:
            row["cloud_status"] = "未收录"
            row["_cloud_entry"] = None
            row["_cloud_multi_entry"] = None
            row["_cloud_candidates"] = []
    self.koi_zipmod_mod_usage_rows = rows
    refresh_mod_usage_table(self)
    available_count = sum(1 for item in entries if getattr(item, "available", False))
    total_items = int(result.get("total_items") or 0)
    errors = list(result.get("errors") or [])
    _set_cloud_download_progress(self, 1, 1, "云端检查完成")
    _set_zipmod_repository_busy(self, False)
    self.koi_zipmod_cloud_status_worker = None
    message = f"云端状态检查完成：云端可补 {available_count} / {total_items}。"
    if result.get("cancelled"):
        message = f"云端状态检查已取消：云端可补 {available_count} / {total_items}。"
    message += "\n".join(_mod_usage_cloud_scope_summary(rows, total_items))
    if errors:
        message += "\n\n异常：\n" + "\n".join(str(item) for item in errors[:6])
    if hasattr(self, "log"):
        self.log("[Mod 仓库] " + message.replace("\n", "\n  "))
    QMessageBox.information(self, "云端状态", message)


def _cloud_download_destination_for_usage_row(self, row: dict[str, str]) -> Path:
    cfg = getattr(self, "koi_paths", {}) or {}
    repos = _configured_mod_repositories(cfg)
    if repos:
        return Path(str(repos[0].get("root", "") or ""))
    game = str(row.get("game", "") or "KK").strip().lower()
    mods = str(cfg.get(f"{game}_mods", "") or "").strip()
    if mods:
        return Path(mods)
    card_path = str(row.get("card_path", "") or "").strip()
    return Path(card_path).parent if card_path else Path.cwd()


def _global_index_source_for_download_destination(self, destination: Path, row: dict[str, str]) -> tuple[str, str, str, Path] | None:
    cfg = getattr(self, "koi_paths", {}) or {}
    destination_key = _path_match_key(destination)
    candidates = [
        ("kk_mods", "KK Mods", "kk", str(cfg.get("kk_mods", "") or "")),
        ("kks_mods", "KKS Mods", "kks", str(cfg.get("kks_mods", "") or "")),
    ]
    candidates.extend(
        (
            str(repo.get("source_key", "") or ""),
            str(repo.get("source_label", "") or ""),
            "repository",
            str(repo.get("root", "") or ""),
        )
        for repo in _configured_mod_repositories(cfg)
    )
    for source_key, source_label, game, root_text in candidates:
        if not root_text:
            continue
        root = Path(root_text)
        if _path_match_key(root) == destination_key:
            return source_key, source_label, game, root
    game = str(row.get("game", "") or "").strip().lower()
    if game in {"kk", "kks"}:
        root_text = str(cfg.get(f"{game}_mods", "") or "").strip()
        if root_text:
            return f"{game}_mods", f"{game.upper()} Mods", game, Path(root_text)
    repos = _configured_mod_repositories(cfg)
    if repos:
        repo = repos[0]
        return str(repo.get("source_key", "") or "mod_repository"), str(repo.get("source_label", "") or "Mod 仓库"), "repository", Path(str(repo.get("root", "") or ""))
    return None


def _short_sha256(value: object) -> str:
    text = str(value or "").strip().lower()
    if len(text) <= 18:
        return text
    return f"{text[:12]}...{text[-6:]}"


def _choose_cloud_candidate_for_row(self, row: dict[str, object]) -> CloudMirrorEntry | list[CloudMirrorEntry] | None:
    candidates = _cloud_candidate_entries_for_row(row)
    if not candidates:
        QMessageBox.information(self, "云端候选", "这个多候选条目没有可展示的候选信息，请重新检查云端状态。")
        return None

    target_name = str(row.get("guid") or row.get("shader_name") or row.get("mod_name") or "").strip()
    dialog = ThemedDialog(self, title="选择云端候选")
    dialog.setObjectName("CloudCandidateDialog")
    dialog.resize(860, 440)

    layout = dialog.content_layout
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)

    title = QLabel(f"为 {target_name or '当前依赖'} 选择一个云端候选")
    title.setObjectName("SectionTitleLabel")
    layout.addWidget(title)

    hint = QLabel("可选择一个候选，也可下载全部唯一候选；下载后仍会校验 SHA256、manifest GUID / Shader。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    layout.addWidget(hint)

    table = QTableWidget(len(candidates), 7, dialog)
    table.setObjectName("CloudCandidateTable")
    table.setHorizontalHeaderLabels(["Mod 名称", "版本", "作者", "大小", "SHA256", "主 GUID", "置信"])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(28)
    header = table.horizontalHeader()
    for column in range(table.columnCount()):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    table.setColumnWidth(0, 220)
    table.setColumnWidth(1, 78)
    table.setColumnWidth(2, 120)
    table.setColumnWidth(3, 82)
    table.setColumnWidth(4, 145)
    table.setColumnWidth(5, 150)
    table.setColumnWidth(6, 105)

    for index, entry in enumerate(candidates):
        values = [
            entry.name or entry.primary_guid or entry.guid or entry.shader_name,
            entry.version,
            entry.author,
            _format_mod_size(entry.size),
            _short_sha256(entry.sha256),
            entry.primary_guid or entry.guid,
            entry.match_confidence,
        ]
        tip = "\n".join(
            part
            for part in [
                f"名称：{entry.name or '-'}",
                f"GUID：{entry.guid or '-'}",
                f"主 GUID：{entry.primary_guid or '-'}",
                f"Shader：{entry.shader_name or '-'}",
                f"SHA256：{entry.sha256 or '-'}",
                f"大小：{_format_mod_size(entry.size)}",
                f"状态：{'可下载' if entry.available else '缺少下载票据'}",
            ]
            if part
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value or ""))
            item.setToolTip(tip)
            table.setItem(index, column, item)
        table.setRowHeight(index, 28)

    layout.addWidget(table, 1)

    button_row = QHBoxLayout()
    button_row.addStretch(1)
    cancel_button = QPushButton("取消")
    all_button = QPushButton("下载全部候选")
    choose_button = QPushButton("选择并下载")
    choose_button.setObjectName("PrimaryActionButton")
    button_row.addWidget(cancel_button)
    button_row.addWidget(all_button)
    button_row.addWidget(choose_button)
    layout.addLayout(button_row)

    selected: dict[str, CloudMirrorEntry | list[CloudMirrorEntry] | None] = {"entry": None}

    def current_entry() -> CloudMirrorEntry | None:
        index = int(table.currentRow())
        if index < 0 or index >= len(candidates):
            return None
        return candidates[index]

    def refresh_choice_state() -> None:
        entry = current_entry()
        choose_button.setEnabled(bool(entry and entry.available))
        if entry and not entry.available:
            choose_button.setToolTip("这个候选没有下载票据，请重新检查云端状态或等待云端部署更新。")
        else:
            choose_button.setToolTip("")

    def accept_choice() -> None:
        entry = current_entry()
        if not entry:
            return
        if not entry.available:
            QMessageBox.information(dialog, "云端候选", "这个候选缺少下载票据，不能下载。请重新检查云端状态。")
            return
        selected["entry"] = entry
        dialog.accept()

    def accept_all() -> None:
        available = [entry for entry in candidates if entry.available]
        if not available:
            QMessageBox.information(dialog, "云端候选", "这些候选都缺少下载票据，不能下载。请重新检查云端状态。")
            return
        selected["entry"] = available
        dialog.accept()

    cancel_button.clicked.connect(dialog.reject)
    all_button.clicked.connect(accept_all)
    choose_button.clicked.connect(accept_choice)
    table.itemSelectionChanged.connect(refresh_choice_state)
    table.itemDoubleClicked.connect(lambda _item: accept_choice())
    first_available = next((index for index, item in enumerate(candidates) if item.available), 0)
    table.selectRow(first_available)
    refresh_choice_state()
    all_button.setEnabled(any(item.available for item in candidates))

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return selected["entry"]


def _format_mod_size(size: int | float) -> str:
    value = float(size or 0)
    if value <= 0:
        return "-"
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    if index == 0:
        return f"{int(value)} {units[index]}"
    return f"{value:.1f} {units[index]}"


def _set_cloud_download_progress(self, current: int, total: int, message: str = "") -> None:
    label = getattr(self, "koi_zipmod_cloud_download_progress_label", None)
    bar = getattr(self, "koi_zipmod_cloud_download_progress_bar", None)
    total = max(int(total or 0), 0)
    current = max(0, min(int(current or 0), total if total else current))
    if label is not None:
        label.setVisible(True)
        label.setText(f"云端任务：{current}/{total}" if total else "云端任务：准备中")
        label.setToolTip(str(message or ""))
    if bar is not None:
        bar.setVisible(True)
        bar.setMaximum(max(total, 1))
        bar.setValue(current if total else 0)
        bar.setFormat(str(message or "%p%"))


def _set_cloud_transfer_progress(
    self,
    downloaded_bytes: int,
    total_bytes: int,
    speed_bps: float,
    message: str = "",
    file_current: int = 0,
    file_total: int = 0,
) -> None:
    label = getattr(self, "koi_zipmod_cloud_download_progress_label", None)
    bar = getattr(self, "koi_zipmod_cloud_download_progress_bar", None)
    downloaded_bytes = max(int(downloaded_bytes or 0), 0)
    total_bytes = max(int(total_bytes or 0), 0)
    speed_text = f"{_format_mod_size(speed_bps)}/s" if speed_bps > 0 else "-/s"
    file_text = f"文件 {int(file_current or 0)}/{int(file_total or 0)} | " if int(file_total or 0) > 0 else ""
    if label is not None:
        label.setVisible(True)
        total_text = _format_mod_size(total_bytes) if total_bytes else "未知大小"
        label.setText(f"下载进度：{file_text}{_format_mod_size(downloaded_bytes)} / {total_text} | {speed_text}")
        label.setToolTip(str(message or ""))
    if bar is not None:
        bar.setVisible(True)
        bar.setMaximum(10000)
        value = int((downloaded_bytes / total_bytes) * 10000) if total_bytes > 0 else 0
        bar.setValue(max(0, min(value, 10000)))
        bar.setFormat(str(message or f"{file_text}{_format_mod_size(downloaded_bytes)} / {_format_mod_size(total_bytes)} | {speed_text}"))


def _finish_cloud_mod_download(self, result: dict[str, object]) -> None:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    downloaded = {
        str(key or "").strip().lower(): str(path or "")
        for key, path in dict(result.get("downloaded") or {}).items()
        if str(key or "").strip() and str(path or "").strip()
    }
    if int(result.get("indexed_files") or 0):
        _invalidate_zipmod_status_cache(self)
    repos = _configured_mod_repositories((getattr(self, "koi_paths", {}) or {}))
    repo = str(repos[0].get("root", "") or "").strip() if repos else ""
    for row in rows:
        entry = row.get("_cloud_entry")
        key = str(getattr(entry, "sha256", "") or row.get("guid", "") or row.get("shader_name", "") or "").strip().lower()
        if key in downloaded:
            row["local_status"] = "已下载到仓库" if repo else "已下载"
            row["cloud_status"] = "已下载"
            row["path"] = downloaded[key]
    self.koi_zipmod_mod_usage_rows = rows
    refresh_mod_usage_table(self)
    _set_cloud_download_progress(self, int(result.get("total") or 0), int(result.get("total") or 0), "下载完成")
    _set_zipmod_repository_busy(self, False)
    self.koi_zipmod_cloud_download_worker = None

    errors = list(result.get("errors") or [])
    index_errors = list(result.get("index_errors") or [])
    ok = int(result.get("ok") or 0)
    total = int(result.get("total") or 0)
    message = f"云端补全下载完成：成功 {ok} / {total}，失败 {len(errors)} 个。"
    if result.get("cancelled"):
        message = f"云端补全下载已取消：成功 {ok} / {total}，失败 {len(errors)} 个。"
    indexed_files = int(result.get("indexed_files") or 0)
    indexed_rows = int(result.get("indexed_rows") or 0)
    if indexed_files:
        message += f"\n已写入本地索引：文件 {indexed_files} 个，GUID 记录 {indexed_rows} 条。"
    if index_errors:
        message += "\n\n索引异常：\n" + "\n".join(str(item) for item in index_errors[:8])
    if errors:
        message += "\n\n下载异常：\n" + "\n".join(str(item) for item in errors[:8])
    if hasattr(self, "log"):
        self.log("[Mod 仓库] " + message.replace("\n", "\n  "))
    QMessageBox.information(self, "云端补全", message)


def download_mod_usage_cloud_available(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "当前 Mod 仓库任务执行中，请稍候。")
        return
    rows, has_selection = _mod_usage_rows_for_current_scope(self)
    target_rows = [
        row
        for row in rows
        if (
            row.get("cloud_status") in {"云端可补", "云端Shader可补"}
            and row.get("_cloud_entry") is not None
        )
        or (
            row.get("cloud_status") == "云端多候选需确认"
            and bool(row.get("_cloud_candidates"))
        )
    ]
    if not target_rows:
        scope = "选中的行里" if has_selection else ""
        QMessageBox.information(self, "提示", f"{scope}没有云端可补的部件/Shader Mod。请先点击“检查选中/全部云端”。")
        return
    config = normalize_cloud_config((getattr(self, "koi_paths", {}) or {}).get("cloud_mirror", {}))
    if not config.is_ready:
        QMessageBox.information(self, "云端补全未启用", "请先到软件设置里启用云端 Mod 补全并填写 Endpoint。")
        return
    available_rows: list[dict[str, object]] = []
    for row in target_rows:
        if row.get("cloud_status") == "云端多候选需确认":
            selected_entry = _choose_cloud_candidate_for_row(self, row)
            if selected_entry is None:
                return
            if isinstance(selected_entry, list):
                selected_entries = [entry for entry in selected_entry if entry.available]
                if not selected_entries:
                    return
                row["_cloud_entry"] = selected_entries[0]
                row["cloud_status"] = _row_cloud_available_label(row)
                row["cloud_name"] = f"已选择 {len(selected_entries)} 个候选"
                row["diagnostic"] = f"已选择全部云端候选：{len(selected_entries)} 个唯一文件。"
                for entry in selected_entries:
                    queued_row = dict(row)
                    queued_row["_cloud_entry"] = entry
                    queued_row["cloud_name"] = entry.name or ""
                    available_rows.append(queued_row)
                continue
            row["_cloud_entry"] = selected_entry
            row["cloud_status"] = _row_cloud_available_label(row)
            row["cloud_name"] = selected_entry.name or ""
            if selected_entry.name and not row.get("mod_name"):
                row["mod_name"] = selected_entry.name
            row["diagnostic"] = f"已选择云端候选：{selected_entry.match_confidence or 'manual'} | sha256={_short_sha256(selected_entry.sha256)}"
        available_rows.append(row)
    refresh_mod_usage_table(self)
    by_file: dict[str, dict[str, object]] = {}
    for row in available_rows:
        entry = row.get("_cloud_entry")
        key = str(getattr(entry, "sha256", "") or row.get("guid", "") or row.get("shader_name", "") or "").strip().lower()
        if key and key not in by_file:
            by_file[key] = {"row": row, "entry": entry}
    destination_counts: dict[str, int] = {}
    total_size = 0
    for item in by_file.values():
        destination = _cloud_download_destination_for_usage_row(self, item["row"])
        destination_counts[str(destination)] = destination_counts.get(str(destination), 0) + 1
        total_size += int(getattr(item.get("entry"), "size", 0) or 0)
    scope = "选中的" if has_selection else "全部"
    lines = [f"将下载{scope} {len(by_file)} 个云端可补部件/Shader Mod。", f"预计大小：{_format_mod_size(total_size)}", ""]
    for destination, count in destination_counts.items():
        lines.append(f"- {count} 个 -> {destination}")
    lines.extend(["", "下载后会校验 SHA256、manifest GUID / Shader。是否继续？"])
    if QMessageBox.question(
        self,
        "确认云端补全下载",
        "\n".join(lines),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    ) != QMessageBox.StandardButton.Yes:
        return

    jobs: list[dict[str, object]] = []
    for key, item in by_file.items():
        row = item["row"]
        entry = item["entry"]
        destination = _cloud_download_destination_for_usage_row(self, row)
        jobs.append({
            "key": key,
            "guid": str(row.get("guid", "") or "").strip().lower(),
            "shader_name": str(row.get("shader_name", "") or "").strip(),
            "entry": entry,
            "destination": str(destination),
            "index_source": _global_index_source_for_download_destination(self, destination, row),
            "size": int(getattr(entry, "size", 0) or 0),
            "total_size": total_size,
        })

    _set_cloud_download_progress(self, 0, len(jobs), f"准备下载，预计大小 {_format_mod_size(total_size)}")
    _set_zipmod_repository_busy(self, True, f"正在下载云端可补 Mod：0/{len(jobs)}")
    worker = _CloudModDownloadWorker(jobs, config)
    self.koi_zipmod_cloud_download_worker = worker
    worker.progress.connect(lambda current, total, message: _set_cloud_download_progress(self, current, total, message))
    worker.transferProgress.connect(
        lambda downloaded, total, speed, message, file_current, file_total:
            _set_cloud_transfer_progress(self, downloaded, total, speed, message, file_current, file_total)
    )
    worker.finishedResult.connect(lambda result: _finish_cloud_mod_download(self, result))
    worker.finished.connect(worker.deleteLater)
    worker.start()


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
        f"已检查 {processed} / {total} 张卡片。" if not cancelled else f"已取消，已检查 {processed} / {total} 张卡片。",
        f"所需 {total_required}，缺失 {total_missing}，仓库可补 {total_available}，未确认/未找到 {total_not_found}。",
    ]
    if errors:
        summary.append(f"失败 {len(errors)} 项：")
        summary.extend(f"- {line}" for line in errors[:12])
    _log_zipmod_report(self, [*summary, "", *lines], "[卡片依赖检查队列]")
    paths = mod_check_queue_paths(self)
    self.koi_zipmod_mod_usage_rows = _build_mod_usage_rows_from_reports(self, paths, reports)
    refresh_mod_usage_table(self)
    _show_zipmod_mod_usage_table(self)
    logger = getattr(self, "log", None)
    if callable(logger):
        for text in list(data.get("report_logs") or []):
            logger(str(text))
    QMessageBox.information(self, "完成" if not cancelled else "已取消", "\n".join(summary[:4]))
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


def _available_mod_sources_from_queue_report(report, allowed_items: set[tuple[str, str, str]] | None = None) -> list[tuple[Path, str, str]]:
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
        target_folder = _target_folder_for_mod_requirement(card_type, str(getattr(req, "source", "") or ""))
        if allowed and ("guid", req_key, target_folder) not in allowed:
            continue
        resolution = report.resolution_for(getattr(req, "guid", "")) if hasattr(report, "resolution_for") else None
        raw = str(getattr(resolution, "path", "") or "") if resolution is not None else ""
        if not raw:
            continue
        path = Path(raw)
        key = f"{_path_match_key(path)}|{target_folder}"
        if path.is_file() and key not in seen:
            seen.add(key)
            sources.append((path, _queue_report_zipmod_author(report, req, path), target_folder))
    for req in getattr(report, "not_found", []) or []:
        req_key = str(getattr(req, "guid", "") or "").strip().lower()
        target_folder = _target_folder_for_mod_requirement(card_type, str(getattr(req, "source", "") or ""))
        if allowed and ("guid", req_key, target_folder) not in allowed:
            continue
        resolution = report.resolution_for(getattr(req, "guid", "")) if hasattr(report, "resolution_for") else None
        if str(getattr(resolution, "status", "") or "").strip().lower() != "guid_only":
            continue
        raw = str(getattr(resolution, "path", "") or "") if resolution is not None else ""
        if not raw:
            continue
        path = Path(raw)
        key = f"{_path_match_key(path)}|{target_folder}"
        if path.is_file() and key not in seen:
            seen.add(key)
            sources.append((path, _queue_report_zipmod_author(report, req, path), target_folder))
    for shader_req in getattr(report, "shader_required", []) or []:
        shader_name = str(getattr(shader_req, "shader_name", "") or "").strip()
        shader_key = shader_name.lower()
        if allowed and ("shader", shader_key, AUTHOR_ORGANIZE_FOLDER) not in allowed:
            continue
        resolution = report.shader_resolution_for(shader_name) if hasattr(report, "shader_resolution_for") else None
        if str(getattr(resolution, "status", "") or "").strip().lower() != "available":
            continue
        raw = str(getattr(resolution, "path", "") or "")
        if not raw:
            continue
        path = Path(raw)
        key = f"{_path_match_key(path)}|{AUTHOR_ORGANIZE_FOLDER}"
        if path.is_file() and key not in seen:
            seen.add(key)
            sources.append((path, _zipmod_author_from_path(path), AUTHOR_ORGANIZE_FOLDER))
    return sources


def _available_mod_author_target(mods_dir: str | Path, author: str, target_folder: str = AUTHOR_ORGANIZE_FOLDER) -> Path:
    folder = str(target_folder or AUTHOR_ORGANIZE_FOLDER).strip() or AUTHOR_ORGANIZE_FOLDER
    return Path(mods_dir) / folder / _author_folder_name(author)


def _format_copy_available_groups(groups: dict[str, dict], *, limit: int = 12) -> list[str]:
    lines: list[str] = []
    values = list(groups.values())
    for group in values[:limit]:
        lines.append(f"- {group['label']}: {len(group['sources'])} 个 -> {group['target']}")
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
            target_folder = str(row.get("target_folder", "") or AUTHOR_ORGANIZE_FOLDER).strip() or AUTHOR_ORGANIZE_FOLDER
            if card_key and guid:
                selected_copy_items_by_card.setdefault(card_key, set()).add(("guid", guid, target_folder))
            elif card_key and shader_name:
                selected_copy_items_by_card.setdefault(card_key, set()).add(("shader", shader_name, target_folder))
        if not selected_copy_items_by_card:
            QMessageBox.information(self, "提示", "选中行里没有可复制的部件/Shader Mod。")
            return

    groups: dict[str, dict] = {}
    skipped: list[str] = []
    missing_mods_games: set[str] = set()
    for path in paths:
        card_key = _path_match_key(path)
        if has_selection and card_key not in selected_copy_items_by_card:
            continue
        report = reports.get(_path_match_key(path))
        allowed_items = selected_copy_items_by_card.get(card_key) if has_selection else None
        available_sources = _available_mod_sources_from_queue_report(report, allowed_items)
        if not available_sources:
            skipped.append(f"{Path(path).name}: 没有可补 Mod")
            continue
        game = str(getattr(report, "game", "") or _queue_card_game(self, path)).strip().lower()
        mods, _repo = _paths_for_game(self, game)
        if not mods:
            missing_mods_games.add(game.upper() if game in {"kk", "kks"} else (game or "未知游戏"))
            skipped.append(f"{Path(path).name}: 未设置 {game.upper() if game else '对应游戏'} Mods 路径")
            continue
        for src, author, target_folder in available_sources:
            target = _available_mod_author_target(mods, author, target_folder)
            author_folder = target.name
            label = f"{game.upper()} Mods/{target_folder}/{author_folder}"
            group_key = _path_match_key(target)
            group = groups.setdefault(group_key, {"target": target, "label": label, "sources": [], "source_keys": set()})
            src_key = _path_match_key(src)
            if src_key and src_key not in group["source_keys"]:
                group["source_keys"].add(src_key)
                group["sources"].append(src)

    if not groups:
        message = "选中行里没有可复制的部件/Shader Mod。" if has_selection else "队列里没有可复制的部件/Shader Mod。"
        if missing_mods_games:
            message = "游戏 Mods 路径未配置，无法复制可补 Mod。\n\n请先到设置里配置：\n" + "\n".join(
                f"- {name} Mods" for name in sorted(missing_mods_games)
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
        lines.extend(["", "未复制：", *[f"- 未设置 {name} Mods 路径" for name in sorted(missing_mods_games)]])
    if skipped:
        lines.extend(["", f"无可补 / 跳过：{len(skipped)} 项", *[f"- {line}" for line in skipped[:8]]])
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
    if QMessageBox.question(
        self,
        "确认复制可补 Mod",
        "\n".join(lines),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    ) != QMessageBox.StandardButton.Yes:
        return

    copied = 0
    skipped_existing = 0
    errors: list[str] = []
    result_lines = ["复制可补 Mod 完成", ""]
    for group in groups.values():
        group_copied, group_skipped, group_errors = _copy_files_skip_existing(group["sources"], group["target"])
        copied += group_copied
        skipped_existing += len(group_skipped)
        errors.extend(group_errors)
        result_lines.append(f"- {group['label']}: 复制 {group_copied}，同名跳过 {len(group_skipped)} -> {group['target']}")
    if missing_mods_games:
        result_lines.extend(["", "未复制：", *[f"- 未设置 {name} Mods 路径" for name in sorted(missing_mods_games)]])
    if skipped:
        result_lines.extend(["", "无可补 / 跳过：", *[f"- {line}" for line in skipped[:12]]])
    if errors:
        result_lines.extend(["", "异常：", *[f"- {line}" for line in errors[:12]]])
    _log_zipmod_report(self, result_lines)
    QMessageBox.information(self, "完成", f"已复制 {copied} 个 Mod，同名跳过 {skipped_existing} 个。")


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
        QMessageBox.information(self, "提示", f"未找到已配置的 {game_key.upper()} 角色卡目录，请先到软件设置里配置游戏根目录。")
        return

    paths = _character_png_paths_from_roots(roots)
    if not paths:
        QMessageBox.information(self, "提示", f"已配置的 {game_key.upper()} 角色卡目录中没有 PNG 卡片。")
        return
    if len(paths) >= 500:
        if QMessageBox.question(
            self,
            "确认加入角色卡",
            f"将把 {len(paths)} 张 {game_key.upper()} 角色卡加入检查队列。\n\n是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return

    metadata = {path: {"game": game_key, "file_type": "character"} for path in paths}
    accepted, rejected = add_cards_to_mod_check_queue(
        self,
        paths,
        source_label=f"{game_key.upper()} 角色卡目录",
        card_metadata=metadata,
    )
    _set_zipmod_workbench_face(self, 0, animated=False)
    update_mod_check_queue_status(self)
    QMessageBox.information(self, "已加入队列", f"已处理 {len(paths)} 张角色卡。\n加入/已存在：{len(accepted)} 张\n未加入：{len(rejected)} 项")


def _current_mod_check_reports_for_queue(self) -> tuple[list[str], dict[str, object]]:
    paths = [path for path in mod_check_queue_paths(self) if Path(path).is_file()]
    reports = getattr(self, "koi_zipmod_mod_check_reports", {}) or {}
    keys = [_path_match_key(path) for path in paths]
    if not paths or not keys:
        return paths, {}
    if not all(key in reports for key in keys):
        return paths, {}
    return paths, {key: reports[key] for key in keys}


def _missing_list_records_from_reports(self, paths: list[str], reports: dict[str, object]) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for path in paths:
        report = reports.get(_path_match_key(path))
        if report is None:
            continue
        card_name = Path(str(getattr(report, "card_path", "") or path)).name
        game = str(getattr(report, "game", "") or _queue_card_game(self, path) or "kk").strip().upper()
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
        QMessageBox.information(self, "提示", "请先把卡片加入卡片依赖检查队列。")
        return
    if not reports:
        QMessageBox.information(self, "提示", "请先检查当前队列，再导出缺失清单。")
        return
    records = _missing_list_records_from_reports(self, paths, reports)
    if not records:
        QMessageBox.information(self, "提示", "当前队列没有“仓库未找到”的 Mod。")
        return

    path, _ = QFileDialog.getSaveFileName(
        self,
        "导出缺失 Mod 清单",
        "missing_mod_guid_list.json",
        "JSON 文件 (*.json);;所有文件 (*.*)",
    )
    if not path:
        return
    target = Path(path)
    if target.suffix.lower() != ".json":
        target = target.with_suffix(".json")
    try:
        target.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", f"无法写入缺失清单：\n{target}\n\n{exc}")
        return

    lines = [
        "缺失 Mod 清单已导出",
        "=" * 48,
        f"文件：{target}",
        f"记录：{len(records)} 条",
        "",
        "字段：guid / card_name / game",
    ]
    for item in records[:40]:
        lines.append(f"- [{item['game']}] {item['guid']} | {item['card_name']}")
    if len(records) > 40:
        lines.append(f"... 剩余 {len(records) - 40} 条已写入文件")
    _log_zipmod_report(self, lines)
    if hasattr(self, "log"):
        self.log(f"[Mod 仓库] 已导出缺失 Mod 清单：{target}，记录 {len(records)} 条。")
    QMessageBox.information(self, "导出完成", f"已导出 {len(records)} 条缺失 GUID。")


def _load_missing_mod_list(path: str | Path) -> tuple[list[dict[str, str]], list[str]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return [], [f"读取清单失败：{exc}"]
    if isinstance(data, dict):
        if isinstance(data.get("items"), list):
            data = data.get("items")
        elif isinstance(data.get("missing"), list):
            data = data.get("missing")
    if not isinstance(data, list):
        return [], ["清单格式不正确，应为 JSON 数组。"]

    records: list[dict[str, str]] = []
    errors: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict):
            errors.append(f"第 {index} 项不是对象，已跳过。")
            continue
        guid = str(item.get("guid", "") or "").strip().lower()
        card_name = str(item.get("card_name", "") or item.get("来源卡片名", "") or "").strip()
        game = str(item.get("game", "") or item.get("游戏", "") or "").strip().upper()
        if game not in {"KK", "KKS"}:
            game = "KK" if game in {"", "KOIKATSU"} else game
        if not guid:
            errors.append(f"第 {index} 项缺少 guid，已跳过。")
            continue
        if game not in {"KK", "KKS"}:
            errors.append(f"第 {index} 项游戏不是 KK/KKS，已跳过：{game}")
            continue
        key = (guid, card_name, game)
        if key in seen:
            continue
        seen.add(key)
        records.append({"guid": guid, "card_name": card_name or "-", "game": game})
    return records, errors


def _lookup_mod_paths_for_missing_records(self, records: list[dict[str, str]]) -> tuple[list[Path], list[dict[str, str]], list[str]]:
    guids = {str(item.get("guid", "") or "").strip().lower() for item in records if str(item.get("guid", "") or "").strip()}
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
            warnings.append(f"{source.get('source_label') or source_key} 目录不可用：{root}")
            continue
        try:
            scan = load_global_zipmod_scan_for_guids(source_key, guids, root_path)
        except Exception as exc:
            warnings.append(f"{source.get('source_label') or source_key} 查询失败：{exc}")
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
    safe_name = str(path.name or "mod.zipmod").replace("\\", "_").replace("/", "_").strip(" .")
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
    raise RuntimeError(f"无法生成压缩包内不冲突的文件名：{safe_name}")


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
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in mod_paths:
            src = Path(path)
            if not src.is_file():
                errors.append(f"文件不存在：{src}")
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
        zf.writestr("export_report.json", json.dumps(report, ensure_ascii=False, indent=2))

    return written, [item["file"] for item in exported_entries], errors


def export_mods_from_missing_mod_list(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    if not _global_zipmod_index_available(self):
        QMessageBox.information(self, "提示", "请先建立全局索引，再按清单导出压缩包。")
        return
    list_path, _ = QFileDialog.getOpenFileName(
        self,
        "导入缺失 Mod 清单",
        "",
        "JSON 文件 (*.json);;所有文件 (*.*)",
    )
    if not list_path:
        return
    records, load_errors = _load_missing_mod_list(list_path)
    if not records:
        message = "清单中没有可用 GUID。"
        if load_errors:
            message += "\n\n" + "\n".join(load_errors[:8])
        QMessageBox.warning(self, "导入失败", message)
        return

    default_zip = Path(list_path).with_name(f"{Path(list_path).stem}_mods.zip")
    target_zip, _ = QFileDialog.getSaveFileName(
        self,
        "保存 Mod 压缩包",
        str(default_zip),
        "ZIP 压缩包 (*.zip);;所有文件 (*.*)",
    )
    if not target_zip:
        return
    zip_target = Path(target_zip)
    if zip_target.suffix.lower() != ".zip":
        zip_target = zip_target.with_suffix(".zip")

    found_paths, unresolved, warnings = _lookup_mod_paths_for_missing_records(self, records)
    if not found_paths:
        lines = ["按清单导出压缩包", "=" * 48, "当前全局索引没有找到可打包的 Mod。"]
        if unresolved:
            lines.extend(["", f"仍未找到：{len(unresolved)} 条"])
            lines.extend(f"- [{item['game']}] {item['guid']} | {item['card_name']}" for item in unresolved[:40])
        if warnings:
            lines.extend(["", "提示：", *[f"- {item}" for item in warnings[:12]]])
        _log_zipmod_report(self, lines)
        QMessageBox.information(self, "未找到", "当前全局索引没有找到清单中的 Mod。")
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
        QMessageBox.warning(self, "导出失败", f"无法写入 Mod 压缩包：\n{zip_target}\n\n{exc}")
        return

    lines = [
        "按清单导出压缩包完成",
        "=" * 48,
        f"清单：{list_path}",
        f"压缩包：{zip_target}",
        f"清单记录：{len(records)}",
        f"找到唯一 Mod 文件：{len(found_paths)}",
        f"已打包：{packed}",
        f"仍未找到：{len(unresolved)}",
        "压缩包内报告：export_report.json",
    ]
    if unresolved:
        lines.append("压缩包内仍缺失清单：still_missing_mod_guid_list.json")
    if warnings:
        lines.extend(["", "提示：", *[f"- {item}" for item in warnings[:12]]])
    if errors:
        lines.extend(["", "异常：", *[f"- {item}" for item in errors[:12]]])
    if zip_entries:
        lines.extend(["", "打包文件："])
        lines.extend(f"- {entry}" for entry in zip_entries[:80])
        if len(zip_entries) > 80:
            lines.append(f"... 剩余 {len(zip_entries) - 80} 个文件已省略")
    _log_zipmod_report(self, lines)
    if hasattr(self, "log"):
        self.log(f"[Mod 仓库] 按清单导出压缩包完成：打包 {packed}，仍缺失 {len(unresolved)}。")
    QMessageBox.information(self, "完成", f"已打包 {packed} 个 Mod。\n仍未找到 {len(unresolved)} 条。")


def _zipmod_bad_reason(item: object) -> str:
    text = str(item or "")
    lower = text.lower()
    if "路径含不可见字符" in text or "可疑路径字符" in text:
        return "路径含不可见字符"
    if "stat" in lower:
        return "文件状态读取失败"
    if "目录不存在" in text:
        return "目录不存在"
    if "guid" in lower and ("空" in text or "empty" in lower):
        return "GUID 为空"
    if "manifest" in lower:
        return "manifest 不可用"
    return "manifest 不可用或 GUID 为空"


def _zipmod_bad_path_text(item: object) -> str:
    text = str(item or "").strip()
    if "：" in text:
        head, tail = text.split("：", 1)
        if any(key in head for key in ("GUID", "manifest", "目录", "路径含不可见字符", "可疑路径字符")):
            text = tail.strip()
    if "|" in text:
        text = text.split("|", 1)[0].strip()
    return text


def _zipmod_bad_file_name(item: object) -> str:
    text = _zipmod_bad_path_text(item)
    return Path(text).name if text else ""


def _zipmod_bad_display_path(item: object, root: str | Path | None = None) -> str:
    text = _zipmod_bad_path_text(item)
    if not text:
        return ""
    candidate = Path(text)
    if candidate.is_absolute() or not root:
        return text
    try:
        return str((Path(root) / candidate).resolve(strict=False))
    except Exception:
        return str(Path(root) / text)



class _ZipmodScanWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, path: str):
        super().__init__()
        self.path = path

    @Slot()
    def run(self):
        def callback(current: int, total: int, path: str) -> bool:
            self.progress.emit(int(current), int(total), str(path))
            return True

        try:
            self.finished.emit(scan_zipmods_result_cached(self.path, progress_callback=callback))
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodGlobalIndexWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, sources: list[dict[str, object]]):
        super().__init__()
        self.sources = sources

    @Slot()
    def run(self):
        def callback(current: int, total: int, path: str) -> bool:
            self.progress.emit(int(current), int(total), str(path))
            return True

        try:
            self.finished.emit(build_global_zipmod_index(self.sources, progress_callback=callback))
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodAuthorOrganizeWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)
    
    def __init__(self):
        super().__init__()
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self):
        def callback(current: int, total: int, message: str) -> bool:
            self.progress.emit(int(current), int(total), str(message))
            return not bool(self.cancelled)

        try:
            self.finished.emit(organize_zipmods_by_author_from_global_index(progress_callback=callback))
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodUnusedMoveWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, sources: list[dict[str, object]], repository_path: str):
        super().__init__()
        self.sources = sources
        self.repository_path = repository_path
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self):
        def callback(current: int, total: int, message: str) -> bool:
            self.progress.emit(int(current), int(total), str(message))
            return not bool(self.cancelled)

        try:
            self.finished.emit(
                move_unused_zipmods_to_repository(
                    self.sources,
                    self.repository_path,
                    progress_callback=callback,
                )
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodModCheckQueueWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, jobs: list[dict[str, str]], parse_workers: int | None = None):
        super().__init__()
        self.jobs = list(jobs or [])
        self.cancelled = False
        self.collect_plugin_records = False
        self.collect_report_logs = False
        self.use_fast_requirements = True
        self.use_structured_fast_fallback = True
        self.use_process_parser = True
        self.parse_workers = normalize_mod_check_queue_parse_workers(parse_workers)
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
                    for key in list(_MOD_CHECK_CARD_DEP_CACHE.keys())[: max(1, _MOD_CHECK_CARD_DEP_CACHE_LIMIT // 4)]:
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
        return parse_card_mod_requirements_fast(path, use_structured_fallback=bool(self.use_structured_fast_fallback))

    def _fast_requirements_for_card(self, path: str) -> list:
        return self._fast_card_data_for_card(path)

    def _requirements_for_card(self, path: str, file_type: str = "") -> tuple[list, list, list]:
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
        plugin_records = list(extract_plugin_records_from_card(Path(path))) if self.collect_plugin_records else []
        shader_requirements = list(extract_material_shader_requirements_from_card(Path(path)))
        self._cache_requirements_for_card(
            path,
            required,
            plugin_records,
            shader_requirements,
            plugin_records_collected=bool(self.collect_plugin_records),
            file_type=file_type,
        )
        return required, plugin_records, shader_requirements

    def _parse_card_job(self, index: int, total: int, job: dict[str, str]) -> dict[str, object]:
        path = str(job.get("path", "") or "")
        file_type = str(job.get("file_type", "") or "").strip().lower()
        phase_started = time.perf_counter()
        required, plugin_records, shader_requirements = self._requirements_for_card(path, file_type)
        elapsed = time.perf_counter() - phase_started
        return self._parsed_card_job(index, total, job, required, plugin_records, elapsed, shader_requirements=shader_requirements)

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
            shader_requirements = list(extract_material_shader_requirements_from_card(Path(path)))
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
            repo_sources = [{"source_key": "mod_repository", "source_label": "Mod 仓库", "root": repo, "game": "repository"}]
        guid_set = {str(getattr(req, "guid", "") or "").strip().lower() for req in required if str(getattr(req, "guid", "") or "").strip()}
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

    def _progress_emit_step(self, total: int) -> int:
        total = max(0, int(total or 0))
        if total <= 50:
            return 5
        return max(10, min(100, total // 50 or 10))

    def _scan_for_guids(self, root: str, source_key: str, guids: set[str], cache: dict[tuple[str, str], object]):
        raw = str(root or "").strip()
        if not raw:
            return None
        if not guids:
            return ZipmodScanResult(root=raw)
        path = Path(raw)
        cache_key = (str(source_key or ""), str(path.resolve(strict=False)).replace("\\", "/").rstrip("/").lower())
        if cache_key in cache:
            return cache[cache_key]
        scan = None
        if path.is_dir() and source_key and guids:
            scan = load_global_zipmod_scan_for_guids(source_key, guids, path)
        if scan is None:
            scan = ZipmodScanResult(root=raw)
            if path.is_dir() and source_key:
                scan.warnings.append("未找到匹配的全局 Zipmod 索引，已跳过实时目录扫描。请重新建立全局索引。")
            elif not path.is_dir():
                scan.warnings.append(f"目录不存在或不可访问，已跳过：{raw}")
        setattr(scan, "_partial_guid_scan", True)
        cache[cache_key] = scan
        return scan

    def _scan_full_source(self, root: str, source_key: str, cache: dict[tuple[str, str], object]):
        raw = str(root or "").strip()
        if not raw:
            return None
        path = Path(raw)
        cache_key = (str(source_key or ""), str(path.resolve(strict=False)).replace("\\", "/").rstrip("/").lower())
        if cache_key in cache and not bool(getattr(cache[cache_key], "_partial_guid_scan", False)):
            return cache[cache_key]
        scan = None
        if path.is_dir() and source_key:
            scan = load_global_zipmod_scan(source_key, path)
        if scan is None:
            scan = ZipmodScanResult(root=raw)
            if path.is_dir() and source_key:
                scan.warnings.append("未找到匹配的全局 Zipmod 索引，Shader 检查已跳过实时目录扫描。请重新建立全局索引。")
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
            shader_key = str(getattr(shader_req, "shader_name", "") or "").strip().lower()
            game_shader = shader_resolver.resolve(game_scan, shader_req, source="game", confirmed_status="installed")
            if game_shader.status == "installed":
                shader_resolutions[shader_key] = game_shader
                continue
            repo_shader = shader_resolver.resolve(repo_scan, shader_req, source="repository", confirmed_status="available")
            if repo_shader.status == "not_found" and "重建全局索引" in str(getattr(game_shader, "diagnostic", "") or ""):
                shader_resolutions[shader_key] = game_shader
            else:
                shader_resolutions[shader_key] = repo_shader
        warnings: list[str] = []
        if plugin_records:
            warnings.append(f"检测到 PluginListTool/BepInEx 插件记录 {len(plugin_records)} 项，已从 zipmod 缺失统计中排除。")
        if not required:
            if plugin_records:
                warnings.append("未检测到可用于 zipmod 检查的 UAR/ModID 依赖，本次只发现插件列表记录。")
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
            missing_shader_count = sum(1 for item in shader_resolutions.values() if item.status == "not_found")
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
            prepared_jobs: list[dict[str, object]] = []
            source_guids: dict[tuple[str, str], set[str]] = {}
            source_needs_full: set[tuple[str, str]] = set()
            parse_wall_started = time.perf_counter()
            parse_workers = min(max(1, int(self.parse_workers or 1)), max(total, 1))
            has_scene_jobs = any(str(job.get("file_type", "") or "").strip().lower() == "scene" for job in self.jobs)
            if has_scene_jobs:
                parse_workers = min(parse_workers, MOD_CHECK_SCENE_PARSE_WORKERS_MAX)
            parsed_by_index: dict[int, dict[str, object]] = {}
            progress_state: dict[str, tuple[int, float]] = {}
            progress_step = self._progress_emit_step(total)
            use_process_parser = bool(
                self.use_process_parser
                and self.use_fast_requirements
                and not self.collect_plugin_records
                and not has_scene_jobs
            )

            def emit_progress(current: int, total_count: int, message: str, phase: str, *, force: bool = False) -> None:
                current = int(current)
                total_count = int(total_count)
                now = time.perf_counter()
                last_current, last_at = progress_state.get(phase, (-10**9, 0.0))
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
                    parse_worker_text = f"进程：{parse_workers}"
                else:
                    parse_label = "正在并行解析卡片依赖" if parse_workers > 1 else "正在解析卡片依赖"
                    parse_worker_text = f"线程：{parse_workers}"
                    if has_scene_jobs:
                        parse_worker_text += "（场景卡限流）"
                emit_progress(0, total, f"{parse_label}：0/{total}\n{parse_worker_text}", "parse", force=True)
            if use_process_parser:
                completed_parses = 0
                ordered_jobs = self._parse_job_order()
                jobs_by_index = {index: job for index, job in ordered_jobs}
                batch_size = 16
                try:
                    batches = [
                        [
                            (index, str(job.get("path", "") or ""), bool(self.use_structured_fast_fallback))
                            for index, job in ordered_jobs[offset : offset + batch_size]
                        ]
                        for offset in range(0, len(ordered_jobs), batch_size)
                    ]
                    batch_iter = iter(batches)
                    futures = {}
                    with ProcessPoolExecutor(max_workers=parse_workers) as executor:
                        def submit_next_batch() -> bool:
                            try:
                                batch = next(batch_iter)
                            except StopIteration:
                                return False
                            futures[executor.submit(parse_card_mod_requirements_fast_batch, batch)] = batch
                            return True

                        for _ in range(min(parse_workers, len(batches))):
                            submit_next_batch()

                        while futures:
                            if self.cancelled:
                                for pending_future in futures:
                                    pending_future.cancel()
                                break
                            done, _pending = wait(set(futures.keys()), timeout=0.1, return_when=FIRST_COMPLETED)
                            if not done:
                                continue
                            for future in done:
                                futures.pop(future, None)
                                for index, path, required, elapsed, error in future.result():
                                    job = jobs_by_index.get(int(index), {"path": path})
                                    if error:
                                        errors.append(f"{Path(path).name}: {error}")
                                    job_file_type = str(job.get("file_type", "") or "").strip().lower()
                                    self._cache_requirements_for_card(
                                        str(path),
                                        list(required or []),
                                        [],
                                        plugin_records_collected=False,
                                        file_type=job_file_type,
                                    )
                                    parsed = self._parsed_card_job(int(index), total, job, list(required or []), [], float(elapsed or 0.0))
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
                                submit_next_batch()
                                time.sleep(0.001)
                except Exception as exc:
                    errors.append(f"进程解析不可用，已回退到后台线程解析：{exc}")
                    parsed_by_index.clear()
                    parse_seconds = 0.0
                    use_process_parser = False

            if (not use_process_parser) and parse_workers <= 1:
                completed_parses = 0
                for index, job in self._parse_job_order():
                    if self.cancelled:
                        break
                    path = str(job.get("path", "") or "")
                    try:
                        parsed = self._parse_card_job(index, total, job)
                    except Exception as exc:
                        errors.append(f"{Path(path).name}: {exc}")
                        completed_parses += 1
                        emit_progress(completed_parses, total, f"解析失败：{completed_parses}/{total}\n{Path(path).name}", "parse", force=True)
                        continue
                    completed_parses += 1
                    parsed_by_index[int(index)] = parsed
                    parse_seconds += float(parsed.get("parse_seconds") or 0.0)
                    emit_progress(
                        completed_parses,
                        total,
                        f"正在解析卡片依赖：{completed_parses}/{total}\n{Path(path).name}",
                        "parse",
                        force=completed_parses >= total,
                    )
                    if completed_parses % progress_step == 0:
                        time.sleep(0.001)
            elif not use_process_parser:
                with ThreadPoolExecutor(max_workers=parse_workers, thread_name_prefix="mod-card-parse") as executor:
                    job_iter = iter(self._parse_job_order())
                    futures: dict[object, tuple[int, dict[str, str]]] = {}
                    completed_parses = 0

                    def submit_next() -> bool:
                        try:
                            next_index, next_job = next(job_iter)
                        except StopIteration:
                            return False
                        future = executor.submit(self._parse_card_job, next_index, total, next_job)
                        futures[future] = (next_index, next_job)
                        return True

                    for _ in range(min(max(parse_workers * 2, 1), total)):
                        submit_next()

                    while futures:
                        if self.cancelled:
                            for pending_future in futures:
                                pending_future.cancel()
                            break
                        done, _pending = wait(set(futures.keys()), timeout=0.1, return_when=FIRST_COMPLETED)
                        if not done:
                            continue
                        for future in done:
                            index, job = futures.pop(future)
                            path = str(job.get("path", "") or "")
                            try:
                                parsed = future.result()
                            except Exception as exc:
                                errors.append(f"{Path(path).name}: {exc}")
                                completed_parses += 1
                                emit_progress(completed_parses, total, f"解析失败：{completed_parses}/{total}\n{Path(path).name}", "parse", force=True)
                                submit_next()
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
                            submit_next()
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
                    source_guids.setdefault((f"{game}_mods", mods), set()).update(guid_set)
                    if shader_requirements:
                        source_needs_full.add((f"{game}_mods", mods))
                repo_sources = list(prepared.get("repo_sources") or [])
                if not repo_sources and repo:
                    repo_sources = [{"source_key": "mod_repository", "source_label": "Mod 仓库", "root": repo}]
                for repo_source in repo_sources:
                    repo_source_key = str(repo_source.get("source_key", "") or "").strip()
                    repo_root = str(repo_source.get("root", "") or "").strip()
                    if not repo_source_key or not repo_root:
                        continue
                    source_guids.setdefault((repo_source_key, repo_root), set()).update(guid_set)
                    if shader_requirements:
                        source_needs_full.add((repo_source_key, repo_root))

            for key in source_needs_full:
                source_guids.setdefault(key, set())

            if not self.cancelled:
                total_sources = max(len(source_guids), 1)
                for source_index, ((source_key, root), guids) in enumerate(source_guids.items(), 1):
                    if self.cancelled:
                        break
                    label = _repository_source_label(source_key) if source_key.startswith("mod_repository") else source_key
                    full_scan = (source_key, root) in source_needs_full
                    action = "正在查询完整索引缓存" if full_scan else "正在按需查询索引缓存"
                    self.progress.emit(source_index - 1, total_sources, f"{action}：{source_index}/{total_sources}\n{label}")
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
                    repo_sources = [{"source_key": "mod_repository", "source_label": "Mod 仓库", "root": repo}]
                emit_progress(index - 1, total, f"正在检查：{index}/{total}\n{Path(path).name}", "check", force=index == 1)
                game_scan = scan_cache.get((f"{game}_mods", str(Path(mods).resolve(strict=False)).replace("\\", "/").rstrip("/").lower())) if mods else None
                repo_scans = []
                for repo_source in repo_sources:
                    repo_source_key = str(repo_source.get("source_key", "") or "").strip()
                    repo_root = str(repo_source.get("root", "") or "").strip()
                    if not repo_source_key or not repo_root:
                        continue
                    repo_scan = scan_cache.get((repo_source_key, str(Path(repo_root).resolve(strict=False)).replace("\\", "/").rstrip("/").lower()))
                    if repo_scan is not None:
                        repo_scans.append(repo_scan)
                repo_scan = _merge_zipmod_scans(repo_scans, root=";".join(str(item.get("root", "") or "") for item in repo_sources))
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
                    if getattr(report.resolution_for(getattr(req, "guid", "")), "status", "") == "guid_only"
                )
                mismatch_count = sum(
                    1
                    for req in report.not_found
                    if getattr(report.resolution_for(getattr(req, "guid", "")), "status", "") == "mismatch"
                )
                missing_count = len(report.not_found) - guid_only_count - mismatch_count
                shader_missing = sum(1 for item in getattr(report, "shader_resolutions", {}).values() if item.status == "not_found")
                lines.append(f"[{game.upper()}][{_mod_check_queue_card_type_label(card_type)}] {Path(path).name}")
                lines.append(
                    f"  所需 {len(report.required)} | 缺失 {len(report.missing)} | "
                    f"仓库可补 {len(report.available)} | 需确认 {guid_only_count} | "
                    f"版本不匹配 {mismatch_count} | 未找到 {missing_count} | "
                    f"Shader {len(getattr(report, 'shader_required', []) or [])}/{shader_missing} 缺失"
                )
                _append_mod_check_queue_guid_section(lines, "仓库可补 GUID", list(report.available), report)
                _append_mod_check_queue_guid_section(lines, "未确认/未找到 GUID", list(report.not_found), report)
                if getattr(report, "warnings", None):
                    lines.extend(f"  - {warning}" for warning in list(report.warnings)[:5])
                lines.append("")
                processed += 1
                emit_progress(index, total, f"已检查：{index}/{total}\n{Path(path).name}", "check", force=index >= len(prepared_jobs))
            elapsed_seconds = time.perf_counter() - started_at
            parse_executor_text = f"进程 {parse_workers}" if use_process_parser else f"线程 {parse_workers}"
            lines.extend(
                [
                    "耗时统计：",
                    f"- 总耗时：{elapsed_seconds:.2f} 秒",
                    f"- 解析卡片依赖：墙钟 {parse_wall_seconds:.2f} 秒 / 累计 {parse_seconds:.2f} 秒 / {parse_executor_text}",
                    f"- 查询索引缓存：{index_seconds:.2f} 秒",
                    f"- 生成检查结果：{report_seconds:.2f} 秒",
                    "- 快速模式：小文件优先解析卡片以尽快反馈进度，普通卡默认使用独立进程纯字节 ModID 扫描；场景卡会自动降低并发，已跳过 PluginListTool/BepInEx 插件诊断，未命中全局索引时不做实时全目录扫描。",
                    "",
                ]
            )
            self.finished.emit({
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
            })
        except Exception as exc:
            self.failed.emit(str(exc))


class _CloudModDownloadWorker(QThread):
    progress = Signal(int, int, str)
    transferProgress = Signal(object, object, object, str, int, int)
    finishedResult = Signal(dict)

    def __init__(self, jobs: list[dict[str, object]], config) -> None:
        super().__init__()
        self.jobs = list(jobs or [])
        self.config = config

    def run(self) -> None:
        total = len(self.jobs)
        total_size = sum(int(job.get("size") or 0) for job in self.jobs)
        completed_size = 0
        started_at = time.monotonic()
        ok = 0
        errors: list[str] = []
        downloaded: dict[str, str] = {}
        index_jobs: dict[tuple[str, str, str, str], list[str]] = {}
        cancelled = False
        for index, job in enumerate(self.jobs, 1):
            if self.isInterruptionRequested():
                cancelled = True
                break
            job_key = str(job.get("key") or job.get("guid") or job.get("shader_name") or "").strip().lower()
            guid = str(job.get("guid", "") or "").strip().lower()
            shader_name = str(job.get("shader_name", "") or "").strip()
            entry = job.get("entry")
            destination = Path(str(job.get("destination") or ""))
            label = str(getattr(entry, "name", "") or guid or shader_name or destination.name)
            size_text = _format_mod_size(int(job.get("size") or getattr(entry, "size", 0) or 0))
            total_size_text = _format_mod_size(int(job.get("total_size") or 0))
            self.progress.emit(index - 1, total, f"正在下载：{index}/{total}  {label}（{size_text} / 合计 {total_size_text}）")
            file_progress = {"downloaded": 0}

            def on_progress(downloaded: int, _file_total: int, *, current_label: str = label) -> None:
                file_progress["downloaded"] = max(int(downloaded or 0), 0)
                overall = completed_size + file_progress["downloaded"]
                elapsed = max(time.monotonic() - started_at, 0.001)
                speed = overall / elapsed
                self.transferProgress.emit(
                    overall,
                    total_size,
                    speed,
                    f"正在下载：{index}/{total}  {current_label}",
                    index,
                    total,
                )

            result = download_cloud_mirror_entry(entry, self.config, destination, progress_callback=on_progress)
            if result.ok:
                ok += 1
                downloaded[job_key] = result.path
                completed_size += int(job.get("size") or file_progress.get("downloaded") or 0)
                index_source = job.get("index_source")
                if index_source:
                    source_key, source_label, game, root = index_source
                    index_jobs.setdefault((str(source_key), str(source_label), str(game), str(root)), []).append(result.path)
            else:
                completed_size += int(file_progress.get("downloaded") or 0)
                errors.append(f"{guid or shader_name or job_key} | {label or '-'} | {result.error}")
            self.progress.emit(index, total, f"已处理：{index}/{total}  {label}（{size_text}）")

        indexed_files = 0
        indexed_rows = 0
        index_errors: list[str] = []
        if index_jobs and not cancelled:
            self.progress.emit(total, total, "正在写入本地索引...")
        for (source_key, source_label, game, root), paths in index_jobs.items():
            if self.isInterruptionRequested():
                cancelled = True
                break
            try:
                result = add_zipmods_to_global_index(
                    paths,
                    source_key=source_key,
                    source_label=source_label,
                    game=game,
                    root=root,
                )
                indexed_files += int(result.get("indexed_files") or 0)
                indexed_rows += int(result.get("indexed_rows") or 0)
                index_errors.extend(str(item) for item in result.get("bad_files", []) or [])
            except Exception as exc:
                index_errors.append(f"{source_label} 增量索引失败：{exc}")

        self.finishedResult.emit({
            "ok": ok,
            "total": total,
            "cancelled": cancelled,
            "errors": errors,
            "downloaded": downloaded,
            "indexed_files": indexed_files,
            "indexed_rows": indexed_rows,
            "index_errors": index_errors,
        })


class _CloudStatusCheckWorker(QThread):
    progress = Signal(int, int, str)
    finishedResult = Signal(dict)

    def __init__(self, requirements: list[dict[str, str]], shaders: list[str], config) -> None:
        super().__init__()
        self.requirements = list(requirements or [])
        self.shaders = list(shaders or [])
        self.config = config

    def run(self) -> None:
        limit = max(1, min(80, int(getattr(self.config, "max_guids_per_request", 80) or 80)))
        total_items = max(len(self.requirements), len(self.shaders))
        chunks = list(range(0, total_items, limit)) or [0]
        total = len(chunks)
        entries = []
        errors: list[str] = []
        cancelled = False
        for index, start in enumerate(chunks, 1):
            if self.isInterruptionRequested():
                cancelled = True
                break
            req_chunk = self.requirements[start:start + limit]
            shader_chunk = self.shaders[start:start + limit]
            self.progress.emit(index - 1, total, f"正在检查云端：{index}/{total} 批，{len(req_chunk)} 个 GUID / {len(shader_chunk)} 个 Shader")
            result = resolve_cloud_mirror_v2(req_chunk, shader_chunk, self.config)
            entries.extend(result.entries)
            errors.extend(result.errors)
            self.progress.emit(index, total, f"已检查云端：{index}/{total} 批")
        self.finishedResult.emit({
            "entries": entries,
            "errors": errors,
            "total_items": len(self.requirements) + len(self.shaders),
            "cancelled": cancelled,
        })


class _ProgressCloseFilter(QObject):
    def __init__(self, on_close=None, parent=None):
        super().__init__(parent)
        self.on_close = on_close

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Close:
            watched.setProperty("_dismissed_by_user", True)
            if callable(self.on_close):
                self.on_close()
            watched.hide()
            event.accept()
            return True
        return super().eventFilter(watched, event)


def _allow_progress_close_without_reopen(progress: QProgressDialog, on_close=None) -> None:
    close_filter = _ProgressCloseFilter(on_close, progress)
    progress.installEventFilter(close_filter)
    progress._onion_close_filter = close_filter


class _ZipmodPreviewQueryWorker(QObject):
    finished = Signal(int, str, object, int)
    failed = Signal(int, str, str)

    def __init__(self, request_id: int, needle: str):
        super().__init__()
        self.request_id = int(request_id)
        self.needle = str(needle or "")

    @Slot()
    def run(self):
        try:
            rows, total = load_global_zipmod_preview_rows(self.needle, limit=ZIPMOD_PREVIEW_LIMIT)
            self.finished.emit(self.request_id, self.needle, rows, int(total or 0))
        except Exception as exc:
            self.failed.emit(self.request_id, self.needle, str(exc))


class _ZipmodScanUiBridge(QObject):
    """Ensure scan completion handlers run on the GUI thread."""

    def __init__(self, page, progress: QProgressDialog, thread: QThread, path: str, label: str):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread
        self.path = path
        self.label = label

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_zipmod_scan_result(self.page, result, self.path, self.label)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str):
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(_zipmod_progress_text("正在扫描", current, total, path, self.label))

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, "扫描失败", error)
        finally:
            self.thread.quit()


class _ZipmodGlobalIndexUiBridge(QObject):
    """Ensure global index completion handlers run on the GUI thread."""

    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_global_zipmod_index_result(self.page, result)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str):
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(_zipmod_progress_text("正在建立全局 Mod 索引", current, total, path))

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, "建立索引失败", error)
        finally:
            self.thread.quit()


class _ZipmodAuthorOrganizeUiBridge(QObject):
    """Ensure author-organize completion handlers run on the GUI thread."""

    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_zipmod_author_organize_result(self.page, result)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, message: str):
        if bool(self.progress.property("_dismissed_by_user")):
            return
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(_zipmod_author_progress_text(current, total, message))

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, "整理失败", error)
        finally:
            self.thread.quit()


class _ZipmodUnusedMoveUiBridge(QObject):
    """Ensure unused-mod move completion handlers run on the GUI thread."""

    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_zipmod_unused_move_result(self.page, result)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, message: str):
        if bool(self.progress.property("_dismissed_by_user")):
            return
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(_zipmod_unused_move_progress_text(current, total, message))

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, "移动失败", error)
        finally:
            self.thread.quit()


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
            QTimer.singleShot(0, lambda target=page, message=error: QMessageBox.warning(target, "检查失败", message))
        elif result is not None:
            QTimer.singleShot(0, lambda target=page, payload=result: _apply_mod_check_queue_result(target, payload))
        self.deleteLater()


class _ZipmodPreviewQueryUiBridge(QObject):
    """Apply async preview-query results only when they are still current."""

    def __init__(self, page, thread: QThread):
        super().__init__(page)
        self.page = page
        self.thread = thread

    @Slot(int, str, object, int)
    def on_finished(self, request_id: int, needle: str, rows, total: int):
        try:
            _apply_zipmod_preview_query_result(self.page, request_id, needle, list(rows or []), int(total or 0))
        finally:
            self.thread.quit()

    @Slot(int, str, str)
    def on_failed(self, request_id: int, needle: str, error: str):
        try:
            _handle_zipmod_preview_query_failed(self.page, request_id, needle, error)
        finally:
            self.thread.quit()


def _sync_zipmod_workbench_chrome(self) -> None:
    stack = getattr(self, "koi_zipmod_workbench_stack", None)
    index = int(stack.currentIndex()) if stack is not None else 0
    is_preview = index == 1

    title = getattr(self, "koi_zipmod_workbench_title", None)
    if title is not None:
        title.setText("Mod 预览表格" if is_preview else "卡片依赖检查队列")

    badge = getattr(self, "koi_zipmod_workbench_face_badge", None)
    if badge is not None:
        badge.setText("当前：索引视图" if is_preview else "当前：检查视图")
        _fit_zipmod_badge_label(badge)

    queue_status = getattr(self, "koi_zipmod_mod_check_queue_status", None)
    if queue_status is not None:
        _fit_zipmod_badge_label(queue_status)

    switch_button = getattr(self, "koi_zipmod_workbench_flip_button", None)
    if switch_button is not None:
        switch_button.setText("查看卡片依赖检查队列" if is_preview else "查看预览表格")
        switch_button.setToolTip("翻到卡片正面" if is_preview else "翻到卡片反面")
    for button in (
        getattr(self, "koi_zipmod_add_kk_cards_button", None),
        getattr(self, "koi_zipmod_add_kks_cards_button", None),
        getattr(self, "koi_zipmod_mod_check_button", None),
        getattr(self, "koi_zipmod_mod_queue_clear_button", None),
    ):
        if button is not None:
            button.setVisible(not is_preview)
    for widget in (
        getattr(self, "koi_zipmod_preview_info", None),
        getattr(self, "koi_zipmod_guid_search_label", None),
        getattr(self, "koi_zipmod_guid_search", None),
        getattr(self, "koi_zipmod_reveal_button", None),
    ):
        if widget is not None:
            widget.setVisible(is_preview)
    for widget in (
        getattr(self, "koi_zipmod_mod_check_button", None),
        getattr(self, "koi_zipmod_mod_queue_clear_button", None),
        getattr(self, "koi_zipmod_guid_search_label", None),
        getattr(self, "koi_zipmod_reveal_button", None),
    ):
        if widget is not None:
            try:
                widget.setFixedWidth(max(1, widget.sizeHint().width()))
            except RuntimeError:
                pass


def _set_zipmod_workbench_face(self, index: int, *, animated: bool = True) -> None:
    stack = getattr(self, "koi_zipmod_workbench_stack", None)
    if stack is None:
        return
    target = 1 if int(index or 0) == 1 else 0
    if stack.currentIndex() == target:
        _sync_zipmod_workbench_chrome(self)
        return

    switch_button = getattr(self, "koi_zipmod_workbench_flip_button", None)
    if not animated or not stack.isVisible() or stack.width() <= 8:
        stack.setCurrentIndex(target)
        _sync_zipmod_workbench_chrome(self)
        return

    if getattr(self, "koi_zipmod_workbench_animating", False):
        return
    self.koi_zipmod_workbench_animating = True
    if switch_button is not None:
        switch_button.setEnabled(False)

    natural_width = max(stack.width(), 320)
    stack.setMinimumWidth(0)
    stack.setMaximumWidth(natural_width)

    collapse = QPropertyAnimation(stack, b"maximumWidth", stack)
    collapse.setDuration(120)
    collapse.setStartValue(natural_width)
    collapse.setEndValue(1)
    collapse.setEasingCurve(QEasingCurve.Type.InCubic)

    expand = QPropertyAnimation(stack, b"maximumWidth", stack)
    expand.setDuration(150)
    expand.setStartValue(1)
    expand.setEndValue(natural_width)
    expand.setEasingCurve(QEasingCurve.Type.OutCubic)

    def switch_face() -> None:
        stack.setCurrentIndex(target)
        _sync_zipmod_workbench_chrome(self)
        expand.start()

    def finish() -> None:
        stack.setMaximumWidth(16777215)
        self.koi_zipmod_workbench_animating = False
        if switch_button is not None:
            switch_button.setEnabled(True)
        if target == 1:
            _update_zipmod_reveal_button_state(self)

    collapse.finished.connect(switch_face)
    expand.finished.connect(finish)
    self.koi_zipmod_workbench_collapse_animation = collapse
    self.koi_zipmod_workbench_expand_animation = expand
    collapse.start()


def toggle_zipmod_workbench_face(self) -> None:
    stack = getattr(self, "koi_zipmod_workbench_stack", None)
    if stack is None:
        return
    _set_zipmod_workbench_face(self, 0 if stack.currentIndex() == 1 else 1, animated=True)


def setup_koi_zipmod_page(window):
    self = window
    self.tab_koi_zipmod.setObjectName("KoiZipmodPage")
    layout = QVBoxLayout(self.tab_koi_zipmod)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_actions, actions_layout = self.create_card("Mod 仓库扫描", "KoiSharePanel")
    _apply_zipmod_card_layout(actions_layout)
    hint = QLabel("一键扫描 KK Mods、KKS Mods 与自定义 Mod 仓库，建立全局 GUID 索引缓存。卡片浏览器、备份分享、资源关联等模块会优先使用这个缓存，减少重复遍历大型 Mod 文件夹。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    actions_layout.addWidget(hint)
    row = QHBoxLayout()
    btn_global = QPushButton("建立全局索引")
    btn_global.setObjectName("PrimaryActionButton")
    btn_global.clicked.connect(lambda: build_global_zipmod_index_ui(self))
    btn_status = QPushButton("查看索引状态")
    btn_status.clicked.connect(lambda: show_global_zipmod_index_status(self))
    btn_author = QPushButton("按作者名整理Mod")
    btn_author.clicked.connect(lambda: organize_zipmods_by_author_ui(self))
    btn_move_unused = QPushButton("归档未引用Mod")
    btn_move_unused.clicked.connect(lambda: move_unused_zipmods_to_repository_ui(self))
    btn_cache = QPushButton("清空索引数据")
    btn_cache.clicked.connect(lambda: clear_zipmod_cache_ui(self))
    self.koi_zipmod_import_missing_list_button = QPushButton("按清单导出压缩包")
    self.koi_zipmod_import_missing_list_button.clicked.connect(lambda: export_mods_from_missing_mod_list(self))
    for button in (btn_global, btn_status, btn_author, btn_move_unused, btn_cache, self.koi_zipmod_import_missing_list_button):
        button.setFixedHeight(30)
    self.koi_zipmod_operation_busy = False
    self.koi_zipmod_busy_controls = [btn_global, btn_status, btn_cache, btn_move_unused, self.koi_zipmod_import_missing_list_button]
    self.koi_zipmod_author_sort_button = btn_author
    self.koi_zipmod_move_unused_button = btn_move_unused
    row.addWidget(btn_global)
    row.addWidget(btn_status)
    row.addWidget(btn_author)
    row.addWidget(btn_move_unused)
    row.addWidget(btn_cache)
    row.addWidget(self.koi_zipmod_import_missing_list_button)
    row.addStretch(1)
    self.koi_zipmod_workbench_flip_button = QPushButton("查看预览表格")
    self.koi_zipmod_workbench_flip_button.setObjectName("ZipmodWorkbenchFlipButton")
    self.koi_zipmod_workbench_flip_button.setFixedHeight(30)
    self.koi_zipmod_workbench_flip_button.clicked.connect(lambda: toggle_zipmod_workbench_face(self))
    row.addWidget(self.koi_zipmod_workbench_flip_button)
    actions_layout.addLayout(row)
    layout.addWidget(group_actions)

    group_workbench, workbench_layout = self.create_card("", "KoiShareQueuePanel")
    _apply_zipmod_card_layout(workbench_layout)
    workbench_layout.setSpacing(5)
    group_workbench.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    group_workbench.setMinimumHeight(320)

    workbench_header = QHBoxLayout()
    workbench_header.setContentsMargins(0, 0, 0, 0)
    workbench_header.setSpacing(8)
    self.koi_zipmod_workbench_title = QLabel("卡片依赖检查队列")
    self.koi_zipmod_workbench_title.setObjectName("CardTitle")
    self.koi_zipmod_workbench_title.setFixedHeight(26)
    self.koi_zipmod_workbench_title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    workbench_header.addWidget(self.koi_zipmod_workbench_title, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_workbench_face_badge = QLabel("当前：检查视图")
    self.koi_zipmod_workbench_face_badge.setObjectName("QueueCountBadge")
    self.koi_zipmod_workbench_face_badge.setFixedHeight(26)
    self.koi_zipmod_workbench_face_badge.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_workbench_face_badge.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    workbench_header.addWidget(self.koi_zipmod_workbench_face_badge, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_mod_check_queue_status = QLabel("队列：0 张卡片")
    self.koi_zipmod_mod_check_queue_status.setObjectName("QueueCountBadge")
    self.koi_zipmod_mod_check_queue_status.setFixedHeight(26)
    self.koi_zipmod_mod_check_queue_status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_mod_check_queue_status.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    workbench_header.addWidget(self.koi_zipmod_mod_check_queue_status, 0, Qt.AlignmentFlag.AlignVCenter)
    workbench_header.addStretch(1)

    self.koi_zipmod_add_kk_cards_button = QPushButton("加入 KK 角色卡")
    self.koi_zipmod_add_kk_cards_button.clicked.connect(lambda: add_game_character_cards_to_mod_check_queue(self, "kk"))
    self.koi_zipmod_add_kks_cards_button = QPushButton("加入 KKS 角色卡")
    self.koi_zipmod_add_kks_cards_button.clicked.connect(lambda: add_game_character_cards_to_mod_check_queue(self, "kks"))
    self.koi_zipmod_export_missing_list_button = QPushButton("导出缺失清单")
    self.koi_zipmod_export_missing_list_button.clicked.connect(lambda: export_missing_mod_list_from_queue(self))
    for button in (
        self.koi_zipmod_add_kk_cards_button,
        self.koi_zipmod_add_kks_cards_button,
    ):
        button.setFixedHeight(26)
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        workbench_header.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_export_missing_list_button.setFixedHeight(28)
    self.koi_zipmod_export_missing_list_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    self.koi_zipmod_preview_info = QLabel("暂无 Mod 预览数据。扫描或建立全局索引后会显示在这里。")
    self.koi_zipmod_preview_info.setObjectName("ToolHintLabel")
    self.koi_zipmod_preview_info.setFixedHeight(26)
    self.koi_zipmod_preview_info.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_preview_info.setWordWrap(False)
    self.koi_zipmod_preview_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    workbench_header.addWidget(self.koi_zipmod_preview_info, 1, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_mod_check_button = QPushButton("检查队列")
    self.koi_zipmod_mod_check_button.clicked.connect(lambda: check_mod_check_queue(self))
    self.koi_zipmod_mod_copy_button = QPushButton("复制选中/全部可补")
    self.koi_zipmod_mod_copy_button.clicked.connect(lambda: copy_available_mods_from_mod_check_queue(self))
    self.koi_zipmod_mod_queue_clear_button = QPushButton("清空队列")
    self.koi_zipmod_mod_queue_clear_button.clicked.connect(lambda: clear_mod_check_queue(self))
    for button in (self.koi_zipmod_mod_check_button, self.koi_zipmod_mod_queue_clear_button):
        button.setFixedHeight(26)
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        workbench_header.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_mod_copy_button.setFixedHeight(28)
    self.koi_zipmod_mod_copy_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    self.koi_zipmod_guid_search_label = QLabel("GUID/名称搜索")
    self.koi_zipmod_guid_search_label.setFixedHeight(26)
    self.koi_zipmod_guid_search_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_guid_search_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    workbench_header.addWidget(self.koi_zipmod_guid_search_label, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_guid_search = QLineEdit()
    self.koi_zipmod_guid_search.setPlaceholderText("输入 GUID 或名称查找 Mod")
    self.koi_zipmod_guid_search.setClearButtonEnabled(True)
    self.koi_zipmod_guid_search.setMinimumWidth(260)
    self.koi_zipmod_guid_search.setMaximumWidth(420)
    self.koi_zipmod_guid_search.setFixedHeight(26)
    self.koi_zipmod_guid_search.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    workbench_header.addWidget(self.koi_zipmod_guid_search, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_reveal_button = QPushButton("在文件夹中显示")
    self.koi_zipmod_reveal_button.setFixedHeight(26)
    self.koi_zipmod_reveal_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    self.koi_zipmod_reveal_button.setEnabled(False)
    self.koi_zipmod_reveal_button.clicked.connect(lambda: reveal_selected_zipmod_in_folder(self))
    workbench_header.addWidget(self.koi_zipmod_reveal_button, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_busy_controls.append(self.koi_zipmod_reveal_button)
    workbench_layout.addLayout(workbench_header)
    self.koi_zipmod_busy_controls.extend([
        self.koi_zipmod_add_kk_cards_button,
        self.koi_zipmod_add_kks_cards_button,
        self.koi_zipmod_export_missing_list_button,
    ])

    self.koi_zipmod_workbench_stack = QStackedWidget()
    self.koi_zipmod_workbench_stack.setObjectName("ZipmodWorkbenchStack")
    self.koi_zipmod_workbench_stack.setContentsMargins(0, 0, 0, 0)
    self.koi_zipmod_workbench_stack.setMinimumHeight(240)
    self.koi_zipmod_workbench_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    self.koi_zipmod_workbench_animating = False

    mod_queue_face = QWidget()
    mod_queue_face.setObjectName("ZipmodWorkbenchFace")
    mod_queue_layout = QVBoxLayout(mod_queue_face)
    mod_queue_layout.setContentsMargins(0, 0, 0, 0)
    mod_queue_layout.setSpacing(0)
    self.koi_zipmod_mod_check_queue = DropListWidget(
        self,
        placeholder_text="",
    )
    self.koi_zipmod_mod_check_queue.set_fast_plain_queue_items()
    self.koi_zipmod_mod_check_queue.setMinimumHeight(226)
    self.koi_zipmod_mod_check_queue.set_folder_drop_scan(
        True,
        recursive=True,
        file_filter=lambda path: Path(path).suffix.lower() == ".png",
    )
    self.koi_zipmod_mod_check_queue.set_drop_paths_handler(
        lambda paths: add_cards_to_mod_check_queue(self, paths, source_label="拖拽导入")
    )
    self.koi_zipmod_mod_check_queue.queueChanged.connect(lambda: update_mod_check_queue_status(self))
    self.koi_zipmod_mod_check_queue.folderScanFinished.connect(
        lambda added, scanned, folder: self.log(f"[卡片依赖检查队列] 已扫描拖入文件夹：识别 {scanned} 张 PNG，新增 {added} 张。")
    )
    self.koi_zipmod_mod_check_queue_metadata = {}
    self.koi_zipmod_mod_check_reports = {}
    self.koi_zipmod_mod_check_thread = None
    self.koi_zipmod_mod_check_worker = None
    self.koi_zipmod_mod_check_bridge = None
    self.koi_zipmod_mod_check_progress = None
    mod_queue_layout.addWidget(self.koi_zipmod_mod_check_queue)
    self.koi_zipmod_busy_controls.extend([
        self.koi_zipmod_mod_check_button,
        self.koi_zipmod_mod_copy_button,
        self.koi_zipmod_mod_queue_clear_button,
    ])
    update_mod_check_queue_status(self)

    preview_face = QWidget()
    preview_face.setObjectName("ZipmodWorkbenchFace")
    preview_layout = QVBoxLayout(preview_face)
    preview_layout.setContentsMargins(0, 0, 0, 0)
    preview_layout.setSpacing(0)

    self.koi_zipmod_preview_search_timer = QTimer(self)
    self.koi_zipmod_preview_search_timer.setSingleShot(True)
    self.koi_zipmod_preview_search_timer.setInterval(260)
    self.koi_zipmod_preview_search_timer.timeout.connect(lambda: _refresh_zipmod_preview_from_global_cache(self))
    self.koi_zipmod_guid_search.textChanged.connect(lambda text: _on_zipmod_preview_search_changed(self, text))

    self.koi_zipmod_preview_table = QTableWidget()
    self.koi_zipmod_preview_table.setObjectName("ZipmodPreviewTable")
    self.koi_zipmod_preview_table.setColumnCount(9)
    self.koi_zipmod_preview_table.setHorizontalHeaderLabels(["来源", "GUID", "名称", "版本", "作者", "状态", "文件名", "相对路径", "完整路径"])
    self.koi_zipmod_preview_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    self.koi_zipmod_preview_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    self.koi_zipmod_preview_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    self.koi_zipmod_preview_table.itemSelectionChanged.connect(lambda: _update_zipmod_reveal_button_state(self))
    self.koi_zipmod_preview_table.setAlternatingRowColors(True)
    self.koi_zipmod_preview_table.setSortingEnabled(True)
    self.koi_zipmod_preview_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    self.koi_zipmod_preview_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    self.koi_zipmod_preview_table.setMinimumHeight(190)
    self.koi_zipmod_preview_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    header = self.koi_zipmod_preview_table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setMinimumSectionSize(70)
    _apply_zipmod_preview_header_height(self)
    for column in range(8):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    self.koi_zipmod_preview_table.setColumnWidth(0, 110)
    self.koi_zipmod_preview_table.setColumnWidth(1, 150)
    self.koi_zipmod_preview_table.setColumnWidth(2, 180)
    self.koi_zipmod_preview_table.setColumnWidth(3, 110)
    self.koi_zipmod_preview_table.setColumnWidth(4, 120)
    self.koi_zipmod_preview_table.setColumnWidth(5, 90)
    self.koi_zipmod_preview_table.setColumnWidth(6, 220)
    self.koi_zipmod_preview_table.setColumnWidth(7, 420)
    self.koi_zipmod_preview_table.setColumnHidden(8, True)
    self.koi_zipmod_preview_floating_scrollbars = FloatingScrollBars(self.koi_zipmod_preview_table)
    preview_layout.addWidget(self.koi_zipmod_preview_table)
    self.koi_zipmod_preview_rows = []
    self.koi_zipmod_preview_all_rows = []
    self.koi_zipmod_preview_mode = "global_cache"
    self.koi_zipmod_preview_summary = ""
    self.koi_zipmod_preview_default_rows = []
    self.koi_zipmod_preview_default_total = 0
    self.koi_zipmod_preview_render_signature = None
    self.koi_zipmod_preview_query_seq = 0
    self.koi_zipmod_preview_query_threads = []
    self.koi_zipmod_preview_query_jobs = []
    _invalidate_zipmod_status_cache(self)
    _update_zipmod_author_organize_button_state(self)
    update_mod_check_queue_status(self)

    self.koi_zipmod_workbench_stack.addWidget(mod_queue_face)
    self.koi_zipmod_workbench_stack.addWidget(preview_face)
    self.koi_zipmod_workbench_stack.setCurrentIndex(0)
    workbench_layout.addWidget(self.koi_zipmod_workbench_stack)
    _sync_zipmod_workbench_chrome(self)
    QTimer.singleShot(0, lambda: _sync_zipmod_workbench_chrome(self))
    QTimer.singleShot(0, lambda: _apply_zipmod_preview_header_height(self))
    layout.addWidget(group_workbench)

    group_result, result_layout = self.create_card("", "KoiShareQueuePanel")
    _apply_zipmod_card_layout(result_layout)
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    result_header = QHBoxLayout()
    result_header.setContentsMargins(0, 0, 0, 0)
    result_header.setSpacing(8)
    result_title = QLabel("卡片依赖")
    result_title.setObjectName("CardTitle")
    result_header.addWidget(result_title)
    self.koi_zipmod_mod_usage_summary = QLabel("表格：0 行")
    self.koi_zipmod_mod_usage_summary.setObjectName("ToolHintLabel")
    result_header.addWidget(self.koi_zipmod_mod_usage_summary)
    result_header.addStretch(1)
    self.koi_zipmod_mod_usage_filter = QComboBox()
    self.koi_zipmod_mod_usage_filter.setObjectName("ValueComboBox")
    self.koi_zipmod_mod_usage_filter.addItem("全部", "all")
    self.koi_zipmod_mod_usage_filter.addItem("只看缺失", "missing")
    self.koi_zipmod_mod_usage_filter.addItem("仓库可补", "available")
    self.koi_zipmod_mod_usage_filter.addItem("仓库未找到", "not_found")
    self.koi_zipmod_mod_usage_filter.addItem("云端可补", "cloud_available")
    self.koi_zipmod_mod_usage_filter.addItem("云端已检查", "cloud_checked")
    self.koi_zipmod_mod_usage_filter.addItem("已安装", "installed")
    missing_filter_index = self.koi_zipmod_mod_usage_filter.findData("missing")
    if missing_filter_index >= 0:
        self.koi_zipmod_mod_usage_filter.setCurrentIndex(missing_filter_index)
    self.koi_zipmod_mod_usage_filter.currentIndexChanged.connect(lambda _index: refresh_mod_usage_table(self))
    self.koi_zipmod_mod_usage_filter.setFixedHeight(28)
    result_header.addWidget(self.koi_zipmod_mod_usage_filter, 0, Qt.AlignmentFlag.AlignVCenter)
    result_header.addWidget(self.koi_zipmod_export_missing_list_button, 0, Qt.AlignmentFlag.AlignVCenter)
    result_header.addWidget(self.koi_zipmod_mod_copy_button, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_cloud_status_button = QPushButton("检查选中/全部云端")
    self.koi_zipmod_cloud_status_button.setObjectName("PrimaryActionButton")
    self.koi_zipmod_cloud_status_button.setFixedHeight(28)
    self.koi_zipmod_cloud_status_button.clicked.connect(lambda: check_mod_usage_cloud_status(self))
    result_header.addWidget(self.koi_zipmod_cloud_status_button, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_cloud_download_button = QPushButton("下载选中/全部云端")
    self.koi_zipmod_cloud_download_button.setFixedHeight(28)
    self.koi_zipmod_cloud_download_button.clicked.connect(lambda: download_mod_usage_cloud_available(self))
    result_header.addWidget(self.koi_zipmod_cloud_download_button, 0, Qt.AlignmentFlag.AlignVCenter)
    self.koi_zipmod_result_view_button = None
    result_layout.addLayout(result_header)

    self.koi_zipmod_result_stack = QStackedWidget()
    self.koi_zipmod_result_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_zipmod_result = QTextEdit()
    self.koi_zipmod_result.setReadOnly(True)
    self.koi_zipmod_result.setMinimumHeight(180)
    self.koi_zipmod_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_zipmod_result.setPlaceholderText("扫描报告已移动到运行日志。")

    self.koi_zipmod_mod_usage_table = QTableWidget(0, len(MOD_USAGE_COLUMNS))
    self.koi_zipmod_mod_usage_table.setObjectName("ModUsageTable")
    self.koi_zipmod_mod_usage_table.setHorizontalHeaderLabels(MOD_USAGE_COLUMNS)
    self.koi_zipmod_mod_usage_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    self.koi_zipmod_mod_usage_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    self.koi_zipmod_mod_usage_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    self.koi_zipmod_mod_usage_table.setAlternatingRowColors(True)
    self.koi_zipmod_mod_usage_table.setSortingEnabled(True)
    self.koi_zipmod_mod_usage_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    self.koi_zipmod_mod_usage_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    self.koi_zipmod_mod_usage_table.verticalHeader().setDefaultSectionSize(28)
    self.koi_zipmod_mod_usage_table.verticalHeader().setMinimumSectionSize(24)
    usage_header = self.koi_zipmod_mod_usage_table.horizontalHeader()
    usage_header.setStretchLastSection(True)
    usage_header.setMinimumSectionSize(70)
    usage_header.setFixedHeight(28)
    for column in range(len(MOD_USAGE_COLUMNS)):
        usage_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    self.koi_zipmod_mod_usage_table.setColumnWidth(0, 220)
    self.koi_zipmod_mod_usage_table.setColumnWidth(1, 70)
    self.koi_zipmod_mod_usage_table.setColumnWidth(2, 230)
    self.koi_zipmod_mod_usage_table.setColumnWidth(3, 260)
    self.koi_zipmod_mod_usage_table.setColumnWidth(4, 100)
    self.koi_zipmod_mod_usage_table.setColumnWidth(5, 110)
    selection_model = self.koi_zipmod_mod_usage_table.selectionModel()
    if selection_model is not None:
        selection_model.selectionChanged.connect(lambda *_args: _update_mod_usage_cloud_button_state(self))
    self.koi_zipmod_mod_usage_rows = []
    self.koi_zipmod_result_stack.addWidget(self.koi_zipmod_mod_usage_table)
    self.koi_zipmod_result_stack.setCurrentIndex(0)
    result_layout.addWidget(self.koi_zipmod_result_stack, 1)

    download_progress_row = QHBoxLayout()
    download_progress_row.setContentsMargins(0, 0, 0, 0)
    download_progress_row.setSpacing(8)
    self.koi_zipmod_cloud_download_progress_label = QLabel("下载进度：0/0")
    self.koi_zipmod_cloud_download_progress_label.setObjectName("TaskProgressLabel")
    self.koi_zipmod_cloud_download_progress_bar = QProgressBar()
    self.koi_zipmod_cloud_download_progress_bar.setObjectName("TaskProgressBar")
    self.koi_zipmod_cloud_download_progress_bar.setTextVisible(True)
    self.koi_zipmod_cloud_download_progress_bar.setMinimum(0)
    self.koi_zipmod_cloud_download_progress_bar.setMaximum(1)
    self.koi_zipmod_cloud_download_progress_bar.setValue(0)
    self.koi_zipmod_cloud_download_progress_bar.setFixedHeight(24)
    self.koi_zipmod_cloud_download_progress_bar.setStyleSheet(
        "QProgressBar#TaskProgressBar {"
        " background-color: #171923;"
        " border: 1px solid #3b4260;"
        " border-radius: 7px;"
        " color: #f8f8f2;"
        " text-align: center;"
        " font-weight: 700;"
        " padding: 2px;"
        "}"
        "QProgressBar#TaskProgressBar::chunk {"
        " background-color: #ff79c6;"
        " border-radius: 5px;"
        " margin: 0px;"
        "}"
    )
    self.koi_zipmod_cloud_download_progress_label.setVisible(False)
    self.koi_zipmod_cloud_download_progress_bar.setVisible(False)
    download_progress_row.addWidget(self.koi_zipmod_cloud_download_progress_label)
    download_progress_row.addWidget(self.koi_zipmod_cloud_download_progress_bar, 1)
    result_layout.addLayout(download_progress_row)
    self.koi_zipmod_busy_controls.extend([
        self.koi_zipmod_cloud_status_button,
        self.koi_zipmod_cloud_download_button,
    ])
    _update_mod_usage_cloud_button_state(self)
    layout.addWidget(group_result, 1)


def _apply_zipmod_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(8)


def _source_path(self, source: str):
    cfg = getattr(self, "koi_paths", {}) or {}
    if source == "repository":
        return cfg.get("mod_repository", ""), "Mod 仓库"
    if source == "kk":
        return cfg.get("kk_mods", ""), "KK Mods"
    return cfg.get("kks_mods", ""), "KKS Mods"


def _global_zipmod_sources(self) -> list[dict[str, object]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    sources = [
        {
            "source_key": "kk_mods",
            "source_label": "KK Mods",
            "game": "kk",
            "root": str(cfg.get("kk_mods", "") or ""),
        },
        {
            "source_key": "kks_mods",
            "source_label": "KKS Mods",
            "game": "kks",
            "root": str(cfg.get("kks_mods", "") or ""),
        },
    ]
    sources.extend(_configured_mod_repositories(cfg))
    return sources


def _status_rows_from_global_index_result(result) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for source in getattr(result, "sources", []) or []:
        scan = getattr(source, "scan", None)
        if not scan:
            continue
        rows.append(
            {
                "source_key": getattr(source, "source_key", "") or "",
                "source_label": getattr(source, "source_label", "") or getattr(source, "source_key", "") or "",
                "game": getattr(source, "game", "") or "",
                "source_root": getattr(source, "root", "") or "",
                "total_valid": len(getattr(scan, "index", {}) or {}),
                "duplicate_count": len(getattr(scan, "duplicates", []) or []),
                "bad_file_count": len(getattr(scan, "bad_files", []) or []),
                "updated_at": float(getattr(result, "updated_at", 0.0) or 0.0),
            }
        )
    return rows


def _zipmod_repository_busy(self) -> bool:
    return bool(getattr(self, "koi_zipmod_operation_busy", False))


def _set_zipmod_status_cache(self, rows: list[dict[str, object]] | None):
    self.koi_zipmod_status_cache = list(rows or [])
    self.koi_zipmod_status_cache_loaded = True


def _invalidate_zipmod_status_cache(self):
    self.koi_zipmod_status_cache = []
    self.koi_zipmod_status_cache_loaded = False


def _global_zipmod_status_rows(self, *, force: bool = False) -> list[dict[str, object]]:
    if not force and bool(getattr(self, "koi_zipmod_status_cache_loaded", False)):
        return list(getattr(self, "koi_zipmod_status_cache", []) or [])
    rows = load_global_zipmod_status()
    _set_zipmod_status_cache(self, rows)
    return rows


def _global_zipmod_index_available(self, *, force: bool = False) -> bool:
    try:
        return any(int(row.get("total_valid", 0) or 0) > 0 for row in _global_zipmod_status_rows(self, force=force))
    except Exception:
        return False


def _update_zipmod_author_organize_button_state(self):
    button = getattr(self, "koi_zipmod_author_sort_button", None)
    if button is None:
        _update_zipmod_move_unused_button_state(self)
        return
    if _zipmod_repository_busy(self):
        button.setEnabled(False)
        button.setToolTip("当前 Mod 仓库任务执行中，完成后才能按作者名整理。")
        _update_zipmod_move_unused_button_state(self)
        return
    available = _global_zipmod_index_available(self)
    button.setEnabled(available)
    _update_zipmod_move_unused_button_state(self)
    if available:
        button.setToolTip("按作者名整理mod，同哈希重复文件会移动到回收站。")
    else:
        button.setToolTip("需要先建立全局索引后才能按作者整理。")


def _update_zipmod_move_unused_button_state(self):
    button = getattr(self, "koi_zipmod_move_unused_button", None)
    if button is None:
        return
    if _zipmod_repository_busy(self):
        button.setEnabled(False)
        return
    available = _global_zipmod_index_available(self)
    button.setEnabled(available)
    if available:
        button.setToolTip("扫描游戏内角色卡、服装卡、场景卡，将未被任何卡片引用的游戏 Mods 移动到 Mod 仓库。")
    else:
        button.setToolTip("需要先建立全局索引后才能移动无用 Mod。")


def _stop_zipmod_preview_timer(self):
    timer = getattr(self, "koi_zipmod_preview_search_timer", None)
    if timer is not None and timer.isActive():
        timer.stop()


def _zipmod_preview_query_needle(self, text: str | None = None) -> str:
    search = getattr(self, "koi_zipmod_guid_search", None)
    return (text if text is not None else (search.text() if search is not None else "") or "").strip().lower()


def _cleanup_zipmod_preview_query_thread(self, thread: QThread):
    threads = list(getattr(self, "koi_zipmod_preview_query_threads", []) or [])
    self.koi_zipmod_preview_query_threads = [item for item in threads if item is not thread]
    jobs = list(getattr(self, "koi_zipmod_preview_query_jobs", []) or [])
    self.koi_zipmod_preview_query_jobs = [job for job in jobs if job[0] is not thread]


def _start_zipmod_preview_query(self, needle: str):
    if _zipmod_repository_busy(self):
        return
    self.koi_zipmod_preview_query_seq = int(getattr(self, "koi_zipmod_preview_query_seq", 0) or 0) + 1
    request_id = int(self.koi_zipmod_preview_query_seq)
    thread = QThread(self)
    worker = _ZipmodPreviewQueryWorker(request_id, needle)
    worker.moveToThread(thread)
    bridge = _ZipmodPreviewQueryUiBridge(self, thread)
    thread.started.connect(worker.run)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(bridge.deleteLater)
    thread.finished.connect(lambda thread=thread: _cleanup_zipmod_preview_query_thread(self, thread))
    thread.finished.connect(thread.deleteLater)
    self.koi_zipmod_preview_query_threads = [*list(getattr(self, "koi_zipmod_preview_query_threads", []) or []), thread]
    self.koi_zipmod_preview_query_jobs = [*list(getattr(self, "koi_zipmod_preview_query_jobs", []) or []), (thread, worker, bridge)]
    thread.start()


def _set_zipmod_repository_busy(self, busy: bool, message: str = ""):
    self.koi_zipmod_operation_busy = bool(busy)
    if busy:
        self.koi_zipmod_preview_query_seq = int(getattr(self, "koi_zipmod_preview_query_seq", 0) or 0) + 1
    for widget in getattr(self, "koi_zipmod_busy_controls", []) or []:
        try:
            widget.setEnabled(not busy)
        except Exception:
            pass
    search = getattr(self, "koi_zipmod_guid_search", None)
    if search is not None:
        search.setEnabled(not busy)
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is not None:
        if busy:
            _set_zipmod_preview_info(self, message or "正在执行 Mod 仓库操作，请稍候……", "正在执行...")
        elif not getattr(self, "koi_zipmod_preview_rows", None):
            _set_zipmod_preview_info(self, "暂无 Mod 预览数据。扫描或建立全局索引后会显示在这里。", "暂无索引预览")
    _update_zipmod_author_organize_button_state(self)
    _update_zipmod_reveal_button_state(self)
    update_mod_check_queue_status(self)
    _update_mod_usage_cloud_button_state(self)




def _selected_zipmod_preview_row(self) -> int:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return -1
    selection = table.selectionModel()
    if selection is not None:
        selected_rows = selection.selectedRows()
        if selected_rows:
            return int(selected_rows[0].row())
    return int(table.currentRow()) if table.currentRow() >= 0 else -1


def _selected_zipmod_preview_path(self) -> str:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return ""
    row = _selected_zipmod_preview_row(self)
    if row < 0:
        return ""

    # Every visible cell stores the absolute zipmod path in UserRole+1.
    # This avoids relying on a hidden column or on cached row numbers, both of
    # which can drift after sorting/searching.
    for column in range(table.columnCount()):
        item = table.item(row, column)
        if item is None:
            continue
        value = item.data(ZIPMOD_PREVIEW_PATH_ROLE)
        if value:
            return str(value or "").strip().strip('"')

    path_item = table.item(row, 8)
    if path_item is not None:
        return str(path_item.text() or "").strip().strip('"')
    for column in (6, 7):
        item = table.item(row, column)
        if item is not None and item.toolTip():
            return str(item.toolTip() or "").strip().strip('"')
    return ""


def _selected_zipmod_preview_guid(self) -> str:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return ""
    row = _selected_zipmod_preview_row(self)
    if row < 0:
        return ""
    for column in range(table.columnCount()):
        item = table.item(row, column)
        if item is None:
            continue
        value = item.data(ZIPMOD_PREVIEW_GUID_ROLE)
        if value:
            return str(value or "").strip()
    guid_item = table.item(row, 1)
    return str(guid_item.text() or "").strip() if guid_item is not None else ""


def _update_zipmod_reveal_button_state(self):
    button = getattr(self, "koi_zipmod_reveal_button", None)
    if button is None:
        return
    button.setEnabled((not _zipmod_repository_busy(self)) and bool(_selected_zipmod_preview_path(self)))


def reveal_selected_zipmod_in_folder(self):
    path_text = _selected_zipmod_preview_path(self)
    guid_text = _selected_zipmod_preview_guid(self)
    if not path_text:
        QMessageBox.information(self, "提示", "请先在 Mod 预览表格中选中一个 Mod。")
        return

    cleaned = path_text.strip().strip('"')
    target = Path(cleaned).expanduser()
    if not target.exists():
        QMessageBox.warning(self, "文件不存在", f"索引中的文件路径已失效，请刷新全局索引。\n\n{cleaned}")
        return

    try:
        if target.is_dir():
            # 防御旧索引或异常行只给出了目录的情况：打开目录，但不伪装成已选中文件。
            if sys.platform.startswith("win"):
                subprocess.Popen(f'explorer.exe "{str(target.resolve())}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target.resolve())])
            else:
                subprocess.Popen(["xdg-open", str(target.resolve())])
            if hasattr(self, "log"):
                self.log(f"[Mod 仓库] 当前索引项是目录，已打开目录：{target}")
            return

        native_target = str(target.resolve())
        if sys.platform.startswith("win"):
            # explorer 的 /select 参数对引号和逗号很挑剔，用完整命令行最稳定。
            # 绝不回退到系统默认位置，路径无效时上面已经提前拦截。
            safe_target = native_target.replace('"', '')
            subprocess.Popen(f'explorer.exe /select,"{safe_target}"')
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", native_target])
        else:
            subprocess.Popen(["xdg-open", str(target.parent.resolve())])
        if hasattr(self, "log"):
            suffix = f" | GUID：{guid_text}" if guid_text else ""
            self.log(f"[Mod 仓库] 已在文件夹中显示：{native_target}{suffix}")
    except Exception as exc:
        QMessageBox.warning(self, "打开失败", f"无法在文件夹中显示该 Mod。\n\n路径：{cleaned}\n错误：{exc}")


def scan_zipmod_source(self, source: str):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    path, label = _source_path(self, source)
    if not path:
        QMessageBox.information(self, "提示", f"{label} 目录未设置，请先到软件设置里配置。")
        return
    progress = QProgressDialog(f"正在扫描 {label}...", "取消", 0, 0, self)
    progress.setWindowTitle("Mod 仓库扫描")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(self, True, f"正在扫描 {label}，请稍候……")
    thread = QThread(self)
    worker = _ZipmodScanWorker(path)
    worker.moveToThread(thread)
    bridge = _ZipmodScanUiBridge(self, progress, thread, path, label)

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_scan_thread = thread
    self.koi_zipmod_scan_worker = worker
    self.koi_zipmod_scan_bridge = bridge


def build_global_zipmod_index_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    sources = _global_zipmod_sources(self)
    configured = [item for item in sources if str(item.get("root") or "").strip()]
    if not configured:
        QMessageBox.information(self, "提示", "请先在软件设置里配置 KK Mods、KKS Mods 或 Mod 仓库目录。")
        return
    progress = QProgressDialog("正在建立全局 Mod 索引...", "取消", 0, 0, self)
    progress.setWindowTitle("全局 Mod 索引")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(self, True, "正在建立全局 Mod 索引，大型 Mods 目录可能需要一些时间……")
    thread = QThread(self)
    worker = _ZipmodGlobalIndexWorker(sources)
    worker.moveToThread(thread)
    bridge = _ZipmodGlobalIndexUiBridge(self, progress, thread)

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_global_thread = thread
    self.koi_zipmod_global_worker = worker
    self.koi_zipmod_global_bridge = bridge


def organize_zipmods_by_author_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    if not _global_zipmod_index_available(self):
        QMessageBox.information(self, "提示", "请先建立全局索引，再按作者名整理 Mod。")
        _update_zipmod_author_organize_button_state(self)
        return
    reply = QMessageBox.question(
        self,
        "按作者名整理Mod",
        "将根据全局索引里的 manifest 作者名移动 KK Mods、KKS Mods 与 Mod 仓库中的 zipmod：\n\n"
        "目标：各自 Mods 目录下的 ForCharactersLoading/作者名 文件夹。\n"
        "Mod 仓库会保留 KK / KKS 分区，分别整理到 KK/ForCharactersLoading 或 KKS/ForCharactersLoading。\n"
        "无作者名会移动到 ForCharactersLoading/Unknown。\n"
        "如果目标作者目录中已有相同哈希的文件，源文件会移入回收站。\n"
        "AdditionalPoses、BasisAndShaders、KK_-ExclusivesAndUncensors、KK_-ExtraMaps 与 Sideloader Modpack 系列顶层目录会跳过。\n\n"
        "继续吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    progress = QProgressDialog("正在按作者名整理 Mod...", "取消", 0, 0, self)
    progress.setWindowTitle("按作者名整理Mod")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(self, True, "正在按作者名整理 Mod，点击进度窗口 X 可请求取消……")
    thread = QThread(self)
    worker = _ZipmodAuthorOrganizeWorker()
    worker.moveToThread(thread)
    bridge = _ZipmodAuthorOrganizeUiBridge(self, progress, thread)
    _allow_progress_close_without_reopen(progress, worker.cancel)
    progress.show()

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_author_thread = thread
    self.koi_zipmod_author_worker = worker
    self.koi_zipmod_author_bridge = bridge


def _zipmod_unused_move_card_roots(self, game: str, label: str) -> list[dict[str, str]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    roots: list[dict[str, str]] = []
    for key, kind, name in (
        ("female", "character", "女性角色卡"),
        ("male", "character", "男性角色卡"),
        ("coordinate", "coordinate", "服装卡"),
        ("scene", "scene", "场景卡"),
    ):
        raw = str(cfg.get(f"{game}_{key}", "") or "").strip()
        if raw:
            roots.append({"path": raw, "kind": kind, "label": f"{label} {name}"})
    return roots


def _zipmod_unused_move_sources(self) -> list[dict[str, object]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    sources: list[dict[str, object]] = []
    for game, label, source_key in (("kk", "KK", "kk_mods"), ("kks", "KKS", "kks_mods")):
        mods_root = str(cfg.get(f"{game}_mods", "") or "").strip()
        card_roots = _zipmod_unused_move_card_roots(self, game, label)
        if mods_root or card_roots:
            sources.append(
                {
                    "source_key": source_key,
                    "source_label": f"{label} Mods",
                    "game": game,
                    "mods_root": mods_root,
                    "card_roots": card_roots,
                }
            )
    return sources


def move_unused_zipmods_to_repository_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    if not _global_zipmod_index_available(self):
        QMessageBox.information(self, "提示", "请先建立全局索引，再移动无用 Mod。")
        _update_zipmod_author_organize_button_state(self)
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    repository_path = str(cfg.get("mod_repository", "") or "").strip()
    if not repository_path:
        QMessageBox.information(self, "提示", "请先到软件设置里配置 Mod 仓库目录。")
        return
    if not Path(repository_path).is_dir():
        QMessageBox.warning(self, "Mod 仓库不可用", f"Mod 仓库目录不存在：\n{repository_path}")
        return
    sources = _zipmod_unused_move_sources(self)
    usable = [item for item in sources if str(item.get("mods_root") or "").strip() and list(item.get("card_roots") or [])]
    if not usable:
        QMessageBox.information(self, "提示", "请先在设置里配置 KK/KKS 游戏根目录，至少需要 Mods 目录和卡片目录。")
        return
    reply = QMessageBox.question(
        self,
        "移动无用Mod至Mod仓库",
        (
            "将扫描已配置游戏内的角色卡、服装卡、场景卡，并把游戏 Mods 目录中没有被任何卡引用的 zipmod 移动到 Mod 仓库。\n\n"
            f"目标 Mod 仓库：\n{repository_path}\n\n"
            "归档路径：KK Mod 会进入仓库下的 KK 文件夹，KKS Mod 会进入仓库下的 KKS 文件夹。\n\n"
            "该操作会移动文件，并根据移动结果同步全局索引路径。建议先确认全局索引是最新的。\n\n"
            "继续吗？"
        ),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    progress = QProgressDialog("正在扫描卡片并移动无用 Mod...", "取消", 0, 0, self)
    progress.setWindowTitle("移动无用Mod至Mod仓库")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(self, True, "正在扫描卡片并移动无用 Mod，请稍候...")
    thread = QThread(self)
    worker = _ZipmodUnusedMoveWorker(sources, repository_path)
    worker.moveToThread(thread)
    bridge = _ZipmodUnusedMoveUiBridge(self, progress, thread)
    _allow_progress_close_without_reopen(progress, worker.cancel)
    progress.show()

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(bridge.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_unused_move_thread = thread
    self.koi_zipmod_unused_move_worker = worker
    self.koi_zipmod_unused_move_bridge = bridge


def _stamp(ts: float) -> str:
    if not ts:
        return "-"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))


def _preview_item(text: object) -> QTableWidgetItem:
    item = QTableWidgetItem(str(text or ""))
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item


def _apply_zipmod_preview_header_height(self) -> None:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return
    try:
        header = table.horizontalHeader()
    except RuntimeError:
        return
    base_height = max(header.sizeHint().height(), header.height(), 1)
    target_height = max(16, int(round(base_height * ZIPMOD_PREVIEW_HEADER_HEIGHT_SCALE)))
    header.setMinimumHeight(target_height)
    header.setMaximumHeight(target_height)
    header.setFixedHeight(target_height)


def _zipmod_preview_row(source_label: str, source_key: str, guid: str, info) -> dict[str, object]:
    primary_guid = str(getattr(info, "guid", "") or guid or "").strip().lower()
    migration_guids = list(getattr(info, "migration_guids", []) or [])
    search_blob = " ".join([
        str(guid or ""),
        primary_guid,
        str(getattr(info, "name", "") or ""),
        *[str(item or "") for item in migration_guids],
    ]).lower()
    return {
        "source_label": source_label or source_key or "-",
        "source_key": source_key or "",
        "guid": str(guid or ""),
        "primary_guid": primary_guid,
        "name": getattr(info, "name", "") or "",
        "version": getattr(info, "version", "") or "",
        "author": getattr(info, "author", "") or "",
        "game": getattr(info, "game", "") or "",
        "enabled": bool(getattr(info, "enabled", False)),
        "file_name": getattr(info, "file_name", "") or Path(str(getattr(info, "path", "") or "")).name,
        "relative_path": getattr(info, "relative_path", "") or "",
        "path": getattr(info, "path", "") or "",
        "search_blob": search_blob,
    }


def _preview_rows_from_scan(scan, source_label: str, source_key: str = "") -> list[dict[str, object]]:
    if not scan:
        return []
    rows = []
    for guid, info in sorted((scan.index or {}).items()):
        rows.append(_zipmod_preview_row(source_label, source_key, guid, info))
    return rows


def _preview_rows_from_global_build_result(result) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for source in getattr(result, "sources", []) or []:
        if not getattr(source, "scan", None):
            continue
        rows.extend(_preview_rows_from_scan(source.scan, source.source_label, source.source_key))
    return rows


def _preview_rows_from_global_cache(self) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for source in _global_zipmod_sources(self):
        source_key = str(source.get("source_key") or "")
        source_label = str(source.get("source_label") or source_key or "-")
        # 状态查看应尽量展示已缓存的内容；不强制要求当前设置路径一致。
        scan = load_global_zipmod_scan(source_key)
        if scan:
            rows.extend(_preview_rows_from_scan(scan, source_label, source_key))
    return rows


def _zipmod_preview_render_signature(rows: list[dict[str, object]]):
    signature = []
    for row in rows or []:
        signature.append(
            (
                str(row.get("source_key") or ""),
                str(row.get("guid") or ""),
                str(row.get("primary_guid") or ""),
                str(row.get("name") or ""),
                str(row.get("version") or ""),
                str(row.get("author") or ""),
                bool(row.get("enabled")),
                str(row.get("file_name") or ""),
                str(row.get("relative_path") or ""),
                str(row.get("path") or ""),
            )
        )
    return tuple(signature)


def _render_zipmod_preview_table(self, rows: list[dict[str, object]]):
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return
    signature = _zipmod_preview_render_signature(rows)
    if getattr(self, "koi_zipmod_preview_render_signature", None) == signature:
        _update_zipmod_reveal_button_state(self)
        return
    self.koi_zipmod_preview_render_signature = signature
    table.setUpdatesEnabled(False)
    table.setSortingEnabled(False)
    try:
        table.setRowCount(len(rows or []))
        for row_index, row in enumerate(rows or []):
            enabled = "启用" if row.get("enabled") else "禁用"
            guid = str(row.get("guid") or "")
            values = [
                row.get("source_label") or "-",
                guid,
                row.get("name") or "-",
                row.get("version") or "-",
                row.get("author") or "-",
                enabled,
                row.get("file_name") or "-",
                row.get("relative_path") or row.get("path") or "-",
                row.get("path") or "",
            ]
            absolute_path = str(row.get("path") or "").strip()
            for column, value in enumerate(values):
                item = _preview_item(value)
                item.setData(ZIPMOD_PREVIEW_PATH_ROLE, absolute_path)
                item.setData(ZIPMOD_PREVIEW_GUID_ROLE, guid)
                if absolute_path:
                    item.setToolTip(absolute_path if column in {6, 7, 8} else item.toolTip())
                if column == 1:
                    item.setData(Qt.ItemDataRole.UserRole, row.get("search_blob") or guid.lower())
                    primary = str(row.get("primary_guid") or "")
                    if primary and primary != guid:
                        tip = f"Manifest GUID：{primary}"
                        if absolute_path:
                            tip += f"\n文件：{absolute_path}"
                        item.setToolTip(tip)
                table.setItem(row_index, column, item)
    finally:
        table.setSortingEnabled(True)
        table.setUpdatesEnabled(True)
        _update_zipmod_reveal_button_state(self)


def _set_zipmod_preview_rows(self, rows: list[dict[str, object]], summary: str = ""):
    rows = sorted(rows or [], key=lambda item: (str(item.get("source_label") or ""), str(item.get("guid") or "")))
    self.koi_zipmod_preview_mode = "memory"
    self.koi_zipmod_preview_all_rows = rows
    self.koi_zipmod_preview_summary = summary or ""
    _apply_zipmod_preview_filter(self)


def _apply_zipmod_preview_filter(self, text: str | None = None):
    search = getattr(self, "koi_zipmod_guid_search", None)
    needle = (text if text is not None else (search.text() if search is not None else "") or "").strip().lower()
    all_rows = list(getattr(self, "koi_zipmod_preview_all_rows", []) or [])
    if needle:
        matched = [row for row in all_rows if needle in str(row.get("search_blob") or "").lower()]
    else:
        matched = all_rows
    visible = matched[:ZIPMOD_PREVIEW_LIMIT]
    self.koi_zipmod_preview_rows = visible
    _render_zipmod_preview_table(self, visible)

    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is None:
        return
    total = len(all_rows)
    matched_total = len(matched)
    if not total:
        _set_zipmod_preview_info(self, "暂无 Mod 预览数据。扫描或建立全局索引后会显示在这里。", "暂无索引预览")
        return
    limit_hint = f"，表格仅显示前 {ZIPMOD_PREVIEW_LIMIT} 条" if matched_total > ZIPMOD_PREVIEW_LIMIT else ""
    if needle:
        _set_zipmod_preview_info(
            self,
            f"GUID/名称搜索：匹配 {matched_total}/{total} 条{limit_hint}。",
            f"搜索：{matched_total}/{total} 条",
        )
    elif getattr(self, "koi_zipmod_preview_summary", ""):
        extra = f"（表格仅显示前 {ZIPMOD_PREVIEW_LIMIT}/{total} 条）" if total > ZIPMOD_PREVIEW_LIMIT else ""
        _set_zipmod_preview_info(self, f"{self.koi_zipmod_preview_summary}{extra}", self.koi_zipmod_preview_summary)
    else:
        extra = f"，表格仅显示前 {ZIPMOD_PREVIEW_LIMIT} 条" if total > ZIPMOD_PREVIEW_LIMIT else ""
        _set_zipmod_preview_info(
            self,
            f"当前预览 {total} 条 Mod 索引记录{extra}。可在右侧输入 GUID 或名称过滤。",
            f"预览：{total} 条",
        )


def _restore_zipmod_preview_default(self):
    """Restore cached lightweight preview rows without touching SQLite.

    Clearing the GUID search box used to trigger a broad database query for the
    first preview page. On large caches that can make the GUI feel stuck for a
    moment. The clear action should be cheap: reuse the preview page we already
    loaded, or show an empty guidance state when no preview page is cached yet.
    """
    rows = list(getattr(self, "koi_zipmod_preview_default_rows", []) or [])
    total = int(getattr(self, "koi_zipmod_preview_default_total", 0) or 0)
    self.koi_zipmod_preview_mode = "global_cache"
    self.koi_zipmod_preview_all_rows = []
    self.koi_zipmod_preview_rows = rows
    _render_zipmod_preview_table(self, rows)
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is None:
        return
    if total:
        shown = min(len(rows), ZIPMOD_PREVIEW_LIMIT)
        _set_zipmod_preview_info(
            self,
            f"已清空 GUID/名称搜索，恢复缓存预览前 {shown}/{total} 条。",
            f"预览：{shown}/{total} 条",
        )
    else:
        _set_zipmod_preview_info(self, "已清空 GUID/名称搜索。输入 GUID 或名称可直接从全局缓存查找 Mod。", "已清空搜索")


def _on_zipmod_preview_search_changed(self, text: str):
    if getattr(self, "koi_zipmod_preview_mode", "memory") == "global_cache":
        timer = getattr(self, "koi_zipmod_preview_search_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        if str(text or "").strip():
            if timer is not None:
                timer.start()
            else:
                _refresh_zipmod_preview_from_global_cache(self, text)
        else:
            _restore_zipmod_preview_default(self)
        return
    _apply_zipmod_preview_filter(self, text)


def _refresh_zipmod_preview_from_global_cache(self, text: str | None = None):
    needle = _zipmod_preview_query_needle(self, text)
    _start_zipmod_preview_query(self, needle)


def auto_load_zipmod_index_on_startup(self, *, force: bool = False):
    if not hasattr(self, "koi_zipmod_preview_table"):
        return
    try:
        rows = _global_zipmod_status_rows(self, force=force)
    except Exception as exc:
        label = getattr(self, "koi_zipmod_preview_info", None)
        if label is not None:
            _set_zipmod_preview_info(self, f"自动加载索引失败：{exc}", "索引加载失败")
        _update_zipmod_author_organize_button_state(self)
        return

    total_valid = sum(int(row.get("total_valid", 0) or 0) for row in rows)
    label = getattr(self, "koi_zipmod_preview_info", None)
    self.koi_zipmod_preview_mode = "global_cache"
    self.koi_zipmod_preview_all_rows = []
    self.koi_zipmod_preview_default_rows = []
    self.koi_zipmod_preview_default_total = 0
    if not rows or not total_valid:
        self.koi_zipmod_preview_rows = []
        _render_zipmod_preview_table(self, [])
        if label is not None:
            _set_zipmod_preview_info(self, "未检测到可用全局索引。建立全局索引后会在启动时自动加载。", "无可用索引")
        _update_zipmod_author_organize_button_state(self)
        return

    if label is not None:
        _set_zipmod_preview_info(
            self,
            f"已自动加载索引状态：共 {total_valid} 条记录。输入 GUID 或名称可直接从缓存查找 Mod。",
            f"索引：{total_valid} 条",
        )
    _update_zipmod_author_organize_button_state(self)


def _apply_zipmod_preview_query_result(self, request_id: int, needle: str, rows: list[dict[str, object]], total: int):
    if _zipmod_repository_busy(self):
        return
    if int(request_id) != int(getattr(self, "koi_zipmod_preview_query_seq", 0) or 0):
        return
    if needle != _zipmod_preview_query_needle(self):
        return
    self.koi_zipmod_preview_mode = "global_cache"
    self.koi_zipmod_preview_all_rows = []
    self.koi_zipmod_preview_rows = rows
    if not needle:
        # Cache the default preview page so clearing the search box does not
        # perform another broad database read/count on the GUI thread.
        self.koi_zipmod_preview_default_rows = list(rows or [])
        self.koi_zipmod_preview_default_total = int(total or 0)
    _render_zipmod_preview_table(self, rows)
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is not None:
        if not total:
            if needle:
                _set_zipmod_preview_info(self, f"GUID/名称搜索：没有找到 {needle}。", f"未找到：{needle}")
            else:
                _set_zipmod_preview_info(self, "全局索引里暂无可预览记录。请先建立全局索引。", "无可预览记录")
        elif needle:
            shown = min(len(rows), ZIPMOD_PREVIEW_LIMIT)
            _set_zipmod_preview_info(
                self,
                f"GUID/名称搜索：匹配 {total} 条，显示前 {shown} 条。",
                f"搜索：{total} 条",
            )
        else:
            shown = min(len(rows), ZIPMOD_PREVIEW_LIMIT)
            _set_zipmod_preview_info(
                self,
                f"已从全局缓存读取索引状态，表格轻量预览前 {shown}/{total} 条。输入 GUID 或名称可直接从缓存查找。",
                f"预览：{shown}/{total} 条",
            )


def _handle_zipmod_preview_query_failed(self, request_id: int, needle: str, error: str):
    if _zipmod_repository_busy(self):
        return
    if int(request_id) != int(getattr(self, "koi_zipmod_preview_query_seq", 0) or 0):
        return
    if needle != _zipmod_preview_query_needle(self):
        return
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is not None:
        _set_zipmod_preview_info(self, f"读取全局索引失败：{error}", "读取索引失败")


def render_global_zipmod_index_result(self, result):
    _set_zipmod_status_cache(self, _status_rows_from_global_index_result(result))
    update_mod_check_queue_status(self)
    unique_count = int(getattr(result, "unique_guid_count", 0) or getattr(result, "unique_guids", 0) or 0)
    bad_rows = []
    duplicate_rows = []
    for source in result.sources:
        source_label = source.source_label or source.source_key or "-"
        source_root = source.root or ""
        if not source.scan:
            continue
        for item in source.scan.bad_files:
            bad_rows.append(
                [
                    _zipmod_bad_reason(item),
                    _zipmod_bad_file_name(item),
                    _zipmod_bad_path_text(item),
                    source_label,
                    _zipmod_bad_display_path(item, source_root),
                ]
            )
        for item in source.scan.duplicates:
            duplicate_rows.append(
                [
                    getattr(item, "guid", "") or "-",
                    getattr(item, "name", "") or "-",
                    getattr(item, "version", "") or "-",
                    getattr(item, "author", "") or "-",
                    getattr(item, "relative_path", "") or getattr(item, "file_name", "") or "-",
                    source_label,
                ]
            )
    lines = [
        "全局 Mod 索引已建立",
        "=" * 48,
        f"缓存文件：{getattr(result, 'cache_path', '') or '-'}",
        f"更新时间：{_stamp(getattr(result, 'updated_at', 0.0))}",
        "",
        f"来源：{result.scanned_sources}/{result.total_sources}",
        f"索引条目：{result.total_valid_entries}",
        f"合并后 GUID：{unique_count}",
        f"重复 GUID：{result.duplicate_count}",
        f"异常文件：{result.bad_file_count}",
        "",
    ]
    if bad_rows:
        lines.append("异常文件明细：")
        for reason, _name, _rel, source_label, full_path in bad_rows[:200]:
            lines.append(f"- [{source_label}] {reason} | {full_path}")
        if len(bad_rows) > 200:
            lines.append(f"... 剩余 {len(bad_rows) - 200} 项已省略")
        lines.append("")
    for source in result.sources:
        source_label = source.source_label or source.source_key or "-"
        lines.append(f"[{source.source_label}]")
        lines.append(f"source_key：{source.source_key or '-'}")
        lines.append(f"目录：{source.root or '-'}")
        if source.skipped_reason:
            lines.append(f"状态：跳过，{source.skipped_reason}")
        elif source.scan:
            lines.append("状态：已扫描")
            lines.append(f"有效：{len(source.scan.index)} | 重复：{len(source.scan.duplicates)} | 异常：{len(source.scan.bad_files)}")
            for warning in source.scan.warnings[:3]:
                lines.append(f"提示：{warning}")
        else:
            lines.append("状态：未扫描")
        lines.append("")
    if result.warnings:
        lines.append("全局提示：")
        for warning in result.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    if duplicate_rows:
        lines.append("重复 GUID 明细：")
        for guid, name, version, author, rel, source_label in duplicate_rows[:200]:
            version_text = f" v{version}" if version and version != "-" else ""
            author_text = f" | {author}" if author and author != "-" else ""
            lines.append(f"- [{source_label}] {guid} | {name}{version_text}{author_text} | {rel}")
        if len(duplicate_rows) > 200:
            lines.append(f"... 剩余 {len(duplicate_rows) - 200} 项已省略")
        lines.append("")

    lines.append("Mod 预览表格：仍保持轻量模式，只从缓存读取前几百条；输入 GUID 或名称会直接查询数据库。")
    _log_zipmod_report(self, lines)
    self.koi_zipmod_last_index = None
    self.koi_zipmod_last_label = "全局_Mod_索引"
    self.koi_zipmod_preview_mode = "global_cache"
    _refresh_zipmod_preview_from_global_cache(self)
    if hasattr(self, "log"):
        self.log(
            f"[Mod 仓库] 全局索引建立完成：来源 {result.scanned_sources}/{result.total_sources}，"
            f"合并 GUID {unique_count}，异常 {result.bad_file_count}。"
        )
    _update_zipmod_author_organize_button_state(self)


def render_zipmod_author_organize_result(self, result):
    _global_zipmod_status_rows(self, force=True)
    summary_lines = [
        f"索引文件：{getattr(result, 'scanned', 0)}",
        f"已移动：{getattr(result, 'moved', 0)}",
        f"重复文件已移入回收站：{getattr(result, 'recycled_duplicates', 0)}",
        f"已在目标位置：{getattr(result, 'skipped_existing', 0)}",
        f"跳过指定文件夹：{getattr(result, 'skipped_excluded', 0)}",
        f"路径失效或文件不存在：{getattr(result, 'skipped_missing', 0)}",
        f"不在来源目录内：{getattr(result, 'skipped_outside_root', 0)}",
    ]
    lines = [
        "按作者名整理Mod已完成",
        "=" * 48,
        *summary_lines,
        "",
    ]
    roots = list(getattr(result, "destination_roots", []) or [])
    if roots:
        lines.append("整理目标：")
        for path in roots[:12]:
            lines.append(f"- {path}")
        if len(roots) > 12:
            lines.append(f"... 剩余 {len(roots) - 12} 个目录已省略")
        lines.append("")
    warnings = list(getattr(result, "warnings", []) or [])
    if warnings:
        lines.append("提示：")
        for item in warnings[:20]:
            lines.append(f"- {item}")
        if len(warnings) > 20:
            lines.append(f"... 剩余 {len(warnings) - 20} 条提示已省略")
        lines.append("")
    errors = list(getattr(result, "errors", []) or [])
    if errors:
        lines.append("异常：")
        for item in errors[:20]:
            lines.append(f"- {item}")
        if len(errors) > 20:
            lines.append(f"... 剩余 {len(errors) - 20} 条异常已省略")
        lines.append("")
    lines.append("全局索引中的路径已同步更新；如外部手动改动了 Mods 目录，可重新建立全局索引。")
    _log_zipmod_report(self, lines)
    self.koi_zipmod_preview_mode = "global_cache"
    _refresh_zipmod_preview_from_global_cache(self)
    _update_zipmod_author_organize_button_state(self)
    if hasattr(self, "log"):
        self.log(
            f"[Mod 仓库] 按作者整理完成：移动 {getattr(result, 'moved', 0)}，"
            f"回收重复 {getattr(result, 'recycled_duplicates', 0)}，"
            f"跳过 {getattr(result, 'skipped_total', 0)}，异常 {len(errors)}。"
        )
    QMessageBox.information(self, "按作者名整理Mod已完成", "\n".join(summary_lines))

def render_zipmod_unused_move_result(self, result):
    _global_zipmod_status_rows(self, force=True)
    lines = [
        "移动无用Mod至Mod仓库已完成",
        "=" * 48,
        f"Mod 仓库：{getattr(result, 'repository_path', '') or '-'}",
        "",
        f"扫描卡片：{getattr(result, 'scanned_cards', 0)}",
        f"卡片引用 GUID：{getattr(result, 'used_guid_count', 0)}",
        f"检查游戏 Mod：{getattr(result, 'indexed_mods', 0)}",
        f"已移动：{getattr(result, 'moved', 0)}",
        f"仍被卡片引用：{getattr(result, 'skipped_used', 0)}",
        f"文件不存在：{getattr(result, 'skipped_missing', 0)}",
        f"不在 Mods 目录内：{getattr(result, 'skipped_outside_root', 0)}",
        f"未扫描到卡片而跳过：{getattr(result, 'skipped_no_cards', 0)}",
        f"仓库索引 GUID 冲突：{getattr(result, 'index_conflicts', 0)}",
        "",
    ]
    for source in list(getattr(result, "sources", []) or []):
        lines.append(f"[{getattr(source, 'source_label', '') or getattr(source, 'source_key', '') or '-'}]")
        lines.append(f"Mods：{getattr(source, 'mods_root', '') or '-'}")
        roots = list(getattr(source, "card_roots", []) or [])
        if roots:
            lines.append("卡片目录：")
            for root in roots[:8]:
                lines.append(f"- {root}")
            if len(roots) > 8:
                lines.append(f"... 剩余 {len(roots) - 8} 个目录已省略")
        lines.append(
            "统计："
            f"卡片 {getattr(source, 'scanned_cards', 0)} | "
            f"引用 GUID {getattr(source, 'used_guid_count', 0)} | "
            f"检查 Mod {getattr(source, 'indexed_mods', 0)} | "
            f"移动 {getattr(source, 'moved', 0)} | "
            f"跳过 {getattr(source, 'skipped_total', 0)}"
        )
        moved_paths = list(getattr(source, "moved_paths", []) or [])
        if moved_paths:
            lines.append("移动明细：")
            for item in moved_paths[:30]:
                lines.append(f"- {item}")
            if len(moved_paths) > 30:
                lines.append(f"... 剩余 {len(moved_paths) - 30} 条移动记录已省略")
        warnings = list(getattr(source, "warnings", []) or [])
        if warnings:
            lines.append("提示：")
            for item in warnings[:12]:
                lines.append(f"- {item}")
        errors = list(getattr(source, "errors", []) or [])
        if errors:
            lines.append("异常：")
            for item in errors[:20]:
                lines.append(f"- {item}")
            if len(errors) > 20:
                lines.append(f"... 剩余 {len(errors) - 20} 条异常已省略")
        lines.append("")
    warnings = list(getattr(result, "warnings", []) or [])
    errors = list(getattr(result, "errors", []) or [])
    if warnings:
        lines.append("全局提示：")
        for item in warnings[:12]:
            lines.append(f"- {item}")
        lines.append("")
    if errors:
        lines.append("全局异常：")
        for item in errors[:20]:
            lines.append(f"- {item}")
        lines.append("")
    lines.append("全局索引已按移动结果同步；如果手动改过 Mods 或仓库目录，建议重新建立一次全局索引。")
    _log_zipmod_report(self, lines)
    self.koi_zipmod_preview_mode = "global_cache"
    _refresh_zipmod_preview_from_global_cache(self)
    _update_zipmod_author_organize_button_state(self)
    if hasattr(self, "log"):
        self.log(
            f"[Mod 仓库] 移动无用 Mod 完成：移动 {getattr(result, 'moved', 0)}，"
            f"扫描卡片 {getattr(result, 'scanned_cards', 0)}，检查 Mod {getattr(result, 'indexed_mods', 0)}。"
        )


def show_global_zipmod_index_status(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    _stop_zipmod_preview_timer(self)
    rows = _global_zipmod_status_rows(self, force=True)
    lines = ["全局 Mod 索引状态", "=" * 48]
    if not rows:
        lines.append("尚未建立全局索引。请点击“建立全局索引”。")
        _set_zipmod_preview_rows(self, [])
    else:
        total_valid = 0
        for row in rows:
            total_valid += int(row.get('total_valid', 0) or 0)
            lines.append(f"[{row.get('source_label') or row.get('source_key')}]")
            lines.append(f"source_key：{row.get('source_key') or '-'}")
            lines.append(f"游戏：{str(row.get('game') or '-').upper()}")
            lines.append(f"目录：{row.get('source_root') or '-'}")
            lines.append(
                f"有效：{row.get('total_valid', 0)} | 重复：{row.get('duplicate_count', 0)} | 异常：{row.get('bad_file_count', 0)}"
            )
            lines.append(f"更新时间：{_stamp(float(row.get('updated_at') or 0))}")
            lines.append("")
        lines.append(f"缓存索引记录：{total_valid} 条。")
        lines.append("状态按钮只做轻量查询，不会自动重载表格；右上输入 GUID 或名称会直接查缓存。")
        self.koi_zipmod_preview_mode = "global_cache"
        label = getattr(self, "koi_zipmod_preview_info", None)
        if label is not None:
            _set_zipmod_preview_info(
                self,
                f"索引状态已读取：共 {total_valid} 条记录。输入 GUID 或名称可从缓存查找 Mod。",
                f"索引：{total_valid} 条",
            )
    _log_zipmod_report(self, lines)
    _update_zipmod_author_organize_button_state(self)

def render_zipmod_scan_result(self, result, path: str, label: str):
    index, duplicates, bad_files = result.index, result.duplicates, result.bad_files
    bad_rows = [
        [
            _zipmod_bad_reason(item),
            _zipmod_bad_file_name(item),
            _zipmod_bad_path_text(item),
            label,
            _zipmod_bad_display_path(item, path),
        ]
        for item in bad_files
    ]
    duplicate_rows = [
        [
            getattr(item, "guid", "") or "-",
            getattr(item, "name", "") or "-",
            getattr(item, "version", "") or "-",
            getattr(item, "author", "") or "-",
            getattr(item, "relative_path", "") or getattr(item, "file_name", "") or "-",
            label,
        ]
        for item in duplicates
    ]
    lines = [
        f"扫描对象：{label}",
        f"目录：{path}",
        "",
        f"有效 Mod：{len(index)}",
        f"重复 GUID：{len(duplicates)}",
        f"异常/无法索引：{len(bad_files)}",
        "",
    ]
    if bad_rows:
        lines.append("异常文件明细：")
        for reason, _name, _rel, source_label, full_path in bad_rows[:100]:
            lines.append(f"- [{source_label}] {reason} | {full_path}")
        if len(bad_rows) > 100:
            lines.append(f"... 剩余 {len(bad_rows) - 100} 项已省略")
        lines.append("")
    if result.warnings:
        lines.extend(result.warnings or [])
        lines.append("")
    if index:
        lines.append("前 200 项：")
        for i, (guid, info) in enumerate(sorted(index.items()), 1):
            if i > 200:
                lines.append(f"... 列表过长，剩余 {len(index) - 200} 项已省略")
                break
            version = f" v{info.version}" if info.version else ""
            author = f" | {info.author}" if info.author else ""
            enabled = "启用" if info.enabled else "禁用"
            assets = (
                f" | AB:{getattr(info, 'assetbundle_count', 0)}"
                f" 候选:{getattr(info, 'bundle_candidate_count', 0)}"
                f" 贴图:{getattr(info, 'texture_file_count', 0)}"
                f" 缩略:{getattr(info, 'thumbnail_count', 0)}"
                f" List:{getattr(info, 'list_file_count', 0)}"
            )
            migrations = f" | 迁移:{len(getattr(info, 'migration_guids', []) or [])}" if getattr(info, 'migration_guids', None) else ""
            total = f" | 条目:{getattr(info, 'total_entries', 0)}" if getattr(info, 'total_entries', 0) else ""
            lines.append(f"- {guid} | {info.name}{version}{author} | {enabled}{assets}{total}{migrations} | {info.relative_path}")
        lines.append("")
    if duplicates:
        lines.append("重复 GUID 明细：")
        for guid, name, version, author, rel, source_label in duplicate_rows[:100]:
            version_text = f" v{version}" if version and version != "-" else ""
            author_text = f" | {author}" if author and author != "-" else ""
            lines.append(f"- [{source_label}] {guid} | {name}{version_text}{author_text} | {rel}")
        if len(duplicate_rows) > 100:
            lines.append(f"... 剩余 {len(duplicate_rows) - 100} 项已省略")
        lines.append("")
    _log_zipmod_report(self, lines)
    self.koi_zipmod_last_index = index
    self.koi_zipmod_last_label = label
    _set_zipmod_preview_rows(self, _preview_rows_from_scan(result, label, ""))
    if hasattr(self, "log"):
        self.log(f"[Mod 仓库] {label} 扫描完成：有效 {len(index)}，异常 {len(bad_files)}。")


def export_zipmod_index(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    index = getattr(self, "koi_zipmod_last_index", None)
    if not index:
        QMessageBox.information(self, "提示", "请先扫描一个单独目录后再导出 JSON。全局索引已保存在本机缓存数据库中。")
        return
    label = getattr(self, "koi_zipmod_last_label", "mod").replace(" ", "_")
    path, _ = QFileDialog.getSaveFileName(self, "导出 Mod 索引", f"{label}_index.json", "JSON 文件 (*.json);;所有文件 (*.*)")
    if not path:
        return
    save_zipmod_index(Path(path), index)
    if hasattr(self, "log"):
        self.log(f"[Mod 仓库] 已导出索引：{path}")


def clear_zipmod_cache_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    reply = QMessageBox.question(
        self,
        "清空索引数据",
        "将清空本机 OnionProtocol 的 Mod 索引数据与 manifest 缓存。下次扫描或建立索引时会重新生成。继续吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    try:
        clear_result = clear_zipmod_cache_detail()
        _set_zipmod_status_cache(self, [])
        self.koi_zipmod_preview_default_rows = []
        self.koi_zipmod_preview_default_total = 0
        _set_zipmod_preview_rows(self, [])
        _show_zipmod_mod_usage_table(self)
        _update_zipmod_author_organize_button_state(self)
        update_mod_check_queue_status(self)
        QMessageBox.information(
            self,
            "完成",
            (
                "已清空 Mod 索引与 manifest 缓存。\n\n"
                f"全局索引记录：{clear_result.global_index_count} 条\n"
                f"来源状态记录：{clear_result.global_source_count} 条\n"
                f"manifest 缓存记录：{clear_result.manifest_cache_count} 条\n"
                f"合计清理：{clear_result.total_count} 条"
            ),
        )
        if hasattr(self, "log"):
            self.log(
                f"[Mod 仓库] 已清空索引数据：全局索引 {clear_result.global_index_count}，"
                f"来源状态 {clear_result.global_source_count}，manifest 缓存 {clear_result.manifest_cache_count}，"
                f"合计 {clear_result.total_count}。"
            )
    except Exception as exc:
        QMessageBox.warning(self, "清空失败", str(exc))
