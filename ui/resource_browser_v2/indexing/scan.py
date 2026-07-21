# 卡片浏览器管理扫描：迁移旧卡片管理扫描、最近路径和缓存命中逻辑。
from __future__ import annotations


from app.i18n import tr
import json
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QThread, QTimer, Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QComboBox

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_tools import BatchKoiItem, BatchKoiReport
from ui.resource_browser_v2.embed import _refresh_manage_embedded_resource_browser
from ui.resource_browser_v2.indexing.scan_bridge import _BatchScanUiBridge
from ui.resource_browser_v2.shared import (
    _manage_folder_text,
    _paths_for_game,
    _selected_game,
    _set_manage_folder_text,
    _set_auto_game_label,
    update_manage_organize_button_state,
)
from ui.resource_browser_v2.indexing.scan_cache import (
    _load_manage_scan_cache,
    _load_manage_incremental_reusable_items,
    _manage_resource_index_stats,
    _scan_dependency_signature,
    _store_manage_scan_cache,
    _streaming_scan_cache_keys,
)
from ui.resource_browser_v2.indexing.scan_filters import (
    _apply_manage_report_filters,
    _prune_missing_manage_report_items,
    _refresh_manage_report_counts,
    _userdata_filter_mode_label,
)
from ui.resource_browser_v2.indexing.scan_progress import (
    _set_manage_scan_progress,
    _show_manage_scan_message,
)
from ui.resource_browser_v2.indexing.table_bridge import populate_card_table
from ui.resource_browser_v2.indexing.scan_worker import _BatchScanWorker
from ui.resource_browser_v2.settings import resource_browser_scan_workers


_USERDATA_CARD_FILTERS = {
    tr("card_browser.make_tag_manager_tree.text_778fc8f994"): "all",
    tr("card_browser.organize_current_manage_folder.text_5faece5e08"): "character",
    tr("card_browser.organize_current_manage_folder.text_65bef0dc74"): "coordinate",
    tr("card_browser.organize_current_manage_folder.text_f02fb4430f"): "scene",
}
_MANAGE_RECENT_FOLDERS_LIMIT = 10


# 这个函数块负责处理管理页最近路径文件夹路径，保持旧扫描数据和 v2 索引服务一致。
def _manage_recent_folders_path() -> Path:
    root = rb_cache.default_cache_root()
    root.mkdir(parents=True, exist_ok=True)
    return root / "card_manage_recent_folders.json"


# 这个函数块负责标准化管理页最近路径文件夹输入，统一路径、文本或缓存键的比较口径。 这里兼容旧卡片管理扫描入口。
def _normalize_manage_recent_folder(folder: str) -> str:
    text = str(folder or "").strip().strip('"')
    if not text:
        return ""
    try:
        return str(Path(text).resolve(strict=False))
    except Exception:
        return text


# 这个函数块负责加载管理页最近路径文件夹数据，优先复用缓存并隔离读取细节。 这里兼容旧卡片管理扫描入口。
def _load_manage_recent_folders(*, include_missing: bool = False) -> list[str]:
    try:
        path = _manage_recent_folders_path()
        if not path.is_file():
            return []
        raw = json.loads(path.read_text(encoding="utf-8") or "[]")
    except Exception:
        return []
    values = raw.get("folders", []) if isinstance(raw, dict) else raw
    out: list[str] = []
    seen: set[str] = set()
    for value in list(values or []):
        folder = _normalize_manage_recent_folder(str(value or ""))
        key = _resource_browser_folder_key(folder)
        if not folder or key in seen or (not include_missing and not Path(folder).is_dir()):
            continue
        out.append(folder)
        seen.add(key)
        if len(out) >= _MANAGE_RECENT_FOLDERS_LIMIT:
            break
    return out


# 这个函数块负责保存管理页最近路径文件夹数据，统一落盘格式和异常边界。 这里兼容旧卡片管理扫描入口。
def _save_manage_recent_folders(folders: list[str]) -> None:
    try:
        path = _manage_recent_folders_path()
        clean: list[str] = []
        seen: set[str] = set()
        for value in folders:
            folder = _normalize_manage_recent_folder(value)
            key = _resource_browser_folder_key(folder)
            if not folder or key in seen:
                continue
            clean.append(folder)
            seen.add(key)
            if len(clean) >= _MANAGE_RECENT_FOLDERS_LIMIT:
                break
        path.write_text(
            json.dumps({"folders": clean}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


# 这个函数块负责处理资源浏览器文件夹键，保持旧扫描数据和 v2 索引服务一致。
def _resource_browser_folder_key(folder: str) -> str:
    if not folder:
        return ""
    try:
        return str(Path(folder).resolve(strict=False)).replace("\\", "/").rstrip("/").lower()
    except Exception:
        return str(folder or "").replace("\\", "/").rstrip("/").lower()


# 这个函数块负责处理管理页扫描缓存选项，保持旧扫描数据和 v2 索引服务一致。
def _manage_scan_cache_options(self, folder: str, check_dependencies: bool) -> dict:
    game = _selected_game(self, folder=folder)
    mods, repo = _paths_for_game(self, game)
    cfg = getattr(self, "koi_paths", {}) or {}
    mods_by_game = {
        key: str(cfg.get(f"{key}_mods", "") or "")
        for key in ("kk", "kks")
        if str(cfg.get(f"{key}_mods", "") or "").strip()
    }
    return {
        "folder": folder,
        "recursive": bool(self.koi_manage_recursive_check.isChecked()),
        "game": game,
        "mods": mods,
        "repo": repo,
        "check_dependencies": bool(check_dependencies),
        "mods_by_game": mods_by_game,
        "filter_ordinary_png": True,
        "card_type_filter": str(getattr(self, "_koi_manage_card_type_filter", "all") or "all"),
    }


# 这个函数块负责记住管理页扫描选项状态，供后续恢复和最近路径使用。 这里兼容旧卡片管理扫描入口。
def _remember_manage_scan_options(self, options: dict) -> None:
    try:
        if not options:
            self._koi_manage_last_scan_options = {}
            self._koi_manage_last_scan_folder_token = ()
            return
        remembered = {
            key: options.get(key)
            for key in (
                "folder",
                "recursive",
                "game",
                "mods",
                "repo",
                "check_dependencies",
                "mods_by_game",
                "filter_ordinary_png",
                "card_type_filter",
            )
        }
        self._koi_manage_last_scan_options = remembered
        if options.get("streaming_index"):
            self._koi_manage_last_scan_folder_token = ("streaming-index",)
        else:
            self._koi_manage_last_scan_folder_token = _manage_folder_change_token(
                str(options.get("folder", "") or ""),
                bool(options.get("recursive", True)),
            )
    except Exception:
        pass


# 这个函数块负责处理相同管理页扫描选项，保持旧扫描数据和 v2 索引服务一致。
def _same_manage_scan_options(left: dict | None, right: dict | None) -> bool:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    keys = (
        "folder",
        "recursive",
        "game",
        "mods",
        "repo",
        "check_dependencies",
        "mods_by_game",
        "filter_ordinary_png",
        "card_type_filter",
    )
    for key in keys:
        a = left.get(key)
        b = right.get(key)
        if key == "folder":
            a = _resource_browser_folder_key(str(a or ""))
            b = _resource_browser_folder_key(str(b or ""))
        if a != b:
            return False
    return True


# 这个函数块负责处理管理页文件夹changetoken，保持旧扫描数据和 v2 索引服务一致。
def _manage_folder_change_token(folder: str, recursive: bool) -> tuple[str, ...]:
    root = Path(folder)
    if not root.is_dir():
        return ("missing", _resource_browser_folder_key(folder))
    rows: list[str] = []
    try:
        directories = [root]
        if recursive:
            directories.extend(
                path for path in root.rglob("*")
                if path.is_dir() and not any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts)
            )
        for directory in directories:
            try:
                stat = directory.stat()
                try:
                    rel = str(directory.resolve(strict=False).relative_to(root.resolve(strict=False))).replace("\\", "/").lower()
                except Exception:
                    rel = str(directory.resolve(strict=False)).replace("\\", "/").lower()
                rows.append(f"{rel}\t{int(stat.st_mtime_ns)}")
            except Exception:
                continue
    except Exception:
        return ()
    rows.sort()
    return tuple(rows)


# 这个函数块负责处理reuse当前管理页扫描if可行性，保持旧扫描数据和 v2 索引服务一致。
def _reuse_current_manage_scan_if_possible(self, options: dict, check_dependencies: bool) -> bool:
    if not _same_manage_scan_options(getattr(self, "_koi_manage_last_scan_options", None), options):
        return False
    if options.get("streaming_index"):
        return False
    previous_token = getattr(self, "_koi_manage_last_scan_folder_token", ())
    current_token = _manage_folder_change_token(str(options.get("folder", "") or ""), bool(options.get("recursive", True)))
    if previous_token != current_token:
        return False
    report = getattr(self, "koi_manage_last_report", None)
    if report is None:
        return False
    if _prune_missing_manage_report_items(report):
        self._koi_manage_last_scan_options = {}
        self._koi_manage_last_scan_folder_token = ()
        return False
    self.koi_manage_selected_dependency_report = None
    self._koi_manage_check_dependencies = bool(check_dependencies)
    populate_card_table(self, report)
    _refresh_manage_embedded_resource_browser(self)
    if hasattr(self, "log"):
        self.log(tr("card_browser.reuse_current_manage_scan_if_possible.text_394d98acd2", value1=getattr(report, 'root', options.get('folder', ''))))
    log_manage_batch_summary(self, report, bool(check_dependencies))
    return True


# 这个函数块负责尝试应用管理页资源索引缓存流程，失败时允许上层回退到完整路径。 这里兼容旧卡片管理扫描入口。
def _try_apply_manage_resource_index_cache(self, options: dict, check_dependencies: bool) -> bool:
    if bool(options.get("force_refresh")) or bool(check_dependencies):
        return False
    if not rb_cache.resource_index_manifest_is_fresh(
        options.get("folder", ""),
        recursive=bool(options.get("recursive", True)),
    ):
        return False
    stats = _manage_resource_index_stats(options)
    total = int(stats.get("total", 0) or 0)
    if total <= 0:
        return False

    start_task = getattr(self, "start_card_browser_title_task", None)
    finish_task = getattr(self, "finish_card_browser_title_task", None)
    if callable(start_task) and callable(finish_task):
        token = start_task(
            "resource_cache_load",
            text=tr("card_browser.try_start_index_mode.text_1c690a54fc"),
            state="cache",
            priority=80,
            role="foreground",
        )
        if token:
            QTimer.singleShot(1600, lambda task_token=token: finish_task(task_token))
    else:
        status = getattr(self, "set_card_browser_title_status", None)
        clear_status = getattr(self, "clear_card_browser_title_status", None)
        if callable(status):
            status(tr("card_browser.try_start_index_mode.text_1c690a54fc"), "cache", source="scan", priority=80)
            if callable(clear_status):
                QTimer.singleShot(1600, lambda: clear_status(source="scan"))

    self.koi_manage_last_report = None
    self.koi_manage_selected_dependency_report = None
    self._koi_manage_check_dependencies = bool(check_dependencies)
    _remember_manage_scan_options(self, options)
    populate_card_table(self, None)
    _refresh_manage_embedded_resource_browser(self)
    if hasattr(self, "log"):
        self.log(
            tr("card_browser.try_apply_manage_resource_index_cache.text_6d31b4755e", value1=options.get('folder', ''), value2=total, value3=int(stats.get('character', 0) or 0), value4=int(stats.get('coordinate', 0) or 0), value5=int(stats.get('scene', 0) or 0))
        )
    return True


# 这个函数块负责应用缓存管理页扫描报告结果，把后台数据转换为当前 UI 状态。 这里兼容旧卡片管理扫描入口。
def _apply_cached_manage_scan_report(self, report: BatchKoiReport, check_dependencies: bool, cache_options: dict | None = None) -> None:
    _apply_manage_report_filters(report, {
        "filter_ordinary_png": True,
        "card_type_filter": getattr(self, "_koi_manage_card_type_filter", "all"),
    })
    if cache_options:
        _remember_manage_scan_options(self, cache_options)
    self.koi_manage_last_report = report
    self.koi_manage_selected_dependency_report = None
    self._koi_manage_check_dependencies = bool(check_dependencies)
    populate_card_table(self, report)
    _refresh_manage_embedded_resource_browser(self)
    if hasattr(self, "log"):
        self.log(tr("card_browser.apply_cached_manage_scan_report.text_899b57bea9", value1=report.root))
    log_manage_batch_summary(self, report, bool(check_dependencies))
    _notify_empty_manage_scan(self, report)


# 这个函数块负责处理notify空结果管理页扫描，保持旧扫描数据和 v2 索引服务一致。
def _notify_empty_manage_scan(parent, report: BatchKoiReport) -> None:
    userdata_mode = str(getattr(parent, "_koi_manage_card_type_filter", "all") or "all").strip().lower() != "all"
    raw_card_count = int(getattr(report, "_manage_raw_card_files", getattr(report, "_manage_userdata_card_files", getattr(report, "card_files", 0))) or 0)
    raw_png_count = int(getattr(report, "_manage_raw_png_files", getattr(report, "scanned_files", 0)) or 0)
    type_filter = str(getattr(parent, "_koi_manage_card_type_filter", "all") or "all").strip().lower()

    if userdata_mode:
        if raw_card_count <= 0:
            _show_manage_scan_message(
                parent,
                tr("card_browser.notify_empty_manage_scan.text_936420feb0"),
                tr("card_browser.notify_empty_manage_scan.text_c6c08af640"),
            )
            return
        if type_filter != "all" and not getattr(report, "items", None):
            _show_manage_scan_message(
                parent,
                tr("card_browser.notify_empty_manage_scan.text_936420feb0"),
                tr("card_browser.notify_empty_manage_scan.text_b69efeb6b7", value1=_userdata_filter_mode_label(type_filter)),
            )
            return

    if getattr(report, "scanned_files", 0) <= 0:
        if raw_png_count > 0:
            _show_manage_scan_message(
                parent,
                tr("card_browser.notify_empty_manage_scan.text_936420feb0"),
                tr("card_browser.notify_empty_manage_scan.text_fa5c75a037"),
            )
            return
        _show_manage_scan_message(
            parent,
            tr("card_browser.notify_empty_manage_scan.text_936420feb0"),
            tr("card_browser.notify_empty_manage_scan.text_cf9a49d1ef"),
        )
        return
    if not getattr(report, "items", None):
        _show_manage_scan_message(parent, tr("card_browser.notify_empty_manage_scan.text_936420feb0"), tr("card_browser.notify_empty_manage_scan.text_fa5c75a037"))


# 这个函数块负责应用completed管理页扫描报告结果，把后台数据转换为当前 UI 状态。 这里兼容旧卡片管理扫描入口。
def _apply_completed_manage_scan_report(page, report, cache_options: dict) -> None:
    _prune_missing_manage_report_items(report)
    if cache_options:
        _store_manage_scan_cache(cache_options, report)
    _apply_manage_report_filters(report, cache_options)
    page.koi_manage_last_report = report
    page.koi_manage_selected_dependency_report = None
    if cache_options:
        _remember_manage_scan_options(page, cache_options)
    populate_card_table(page, report)
    _refresh_manage_embedded_resource_browser(page)
    log_manage_batch_summary(page, report, getattr(page, "_koi_manage_check_dependencies", False))
    _notify_empty_manage_scan(page, report)


# 这个函数块负责刷新管理页最近路径文件夹combo视图或缓存，保持当前筛选和选择语义。 这里兼容旧卡片管理扫描入口。
def _refresh_manage_recent_folder_combo(self, current_text: str = "") -> None:
    combo = getattr(self, "koi_manage_folder_line", None)
    if not isinstance(combo, QComboBox):
        return
    current = str(current_text or combo.currentText() or "").strip()
    folders = _load_manage_recent_folders()
    blocker = QSignalBlocker(combo)
    try:
        combo.clear()
        combo.addItems(folders)
        if current:
            index = combo.findText(current)
            if index >= 0:
                combo.setCurrentIndex(index)
            elif combo.lineEdit() is not None:
                combo.lineEdit().setText(current)
        elif combo.lineEdit() is not None:
            combo.lineEdit().clear()
    finally:
        del blocker


# 这个函数块负责记住管理页最近路径文件夹状态，供后续恢复和最近路径使用。 这里兼容旧卡片管理扫描入口。
def _remember_manage_recent_folder(self, folder: str) -> None:
    folder = _normalize_manage_recent_folder(folder)
    if not folder or not Path(folder).is_dir():
        return
    recent = _load_manage_recent_folders()
    key = _resource_browser_folder_key(folder)
    recent = [value for value in recent if _resource_browser_folder_key(value) != key]
    recent.insert(0, folder)
    _save_manage_recent_folders(recent)
    _refresh_manage_recent_folder_combo(self, folder)


# 这个函数块负责忘记管理页最近路径文件夹状态，把用户移除动作同步到缓存。 这里兼容旧卡片管理扫描入口。
def _forget_manage_recent_folder(self, folder: str) -> None:
    folder = _normalize_manage_recent_folder(folder)
    key = _resource_browser_folder_key(folder)
    if not key:
        return
    recent = [
        value
        for value in _load_manage_recent_folders()
        if _resource_browser_folder_key(value) != key
    ]
    _save_manage_recent_folders(recent)
    combo = getattr(self, "koi_manage_folder_line", None)
    current = ""
    if isinstance(combo, QComboBox):
        current_text = str(combo.currentText() or "").strip()
        if _resource_browser_folder_key(current_text) != key:
            current = current_text
    _refresh_manage_recent_folder_combo(self, current)


# 这个函数块负责处理replace管理页最近路径文件夹，保持旧扫描数据和 v2 索引服务一致。
def _replace_manage_recent_folder(self, old_folder: str, new_folder: str) -> bool:
    old_folder = _normalize_manage_recent_folder(old_folder)
    new_folder = _normalize_manage_recent_folder(new_folder)
    old_key = _resource_browser_folder_key(old_folder)
    new_key = _resource_browser_folder_key(new_folder)
    if not old_key or not new_key or old_key == new_key:
        return False
    changed = False
    next_recent: list[str] = []
    seen: set[str] = set()
    for value in _load_manage_recent_folders(include_missing=True):
        key = _resource_browser_folder_key(value)
        folder = value
        if key == old_key or key.startswith(old_key + "/"):
            try:
                rel = Path(value).resolve(strict=False).relative_to(Path(old_folder).resolve(strict=False))
                folder = str((Path(new_folder).resolve(strict=False) / rel).resolve(strict=False))
            except Exception:
                suffix = key[len(old_key):].lstrip("/")
                folder = str((Path(new_folder).resolve(strict=False) / Path(*suffix.split("/"))).resolve(strict=False)) if suffix else new_folder
            key = _resource_browser_folder_key(folder)
            changed = True
        if key and key not in seen:
            next_recent.append(folder)
            seen.add(key)
    if changed:
        _save_manage_recent_folders(next_recent)
        _refresh_manage_recent_folder_combo(self, new_folder)
    return changed


# 这个函数块负责处理激活最近路径管理页文件夹，保持旧扫描数据和 v2 索引服务一致。
def _activate_recent_manage_folder(self, folder: str) -> None:
    folder = _normalize_manage_recent_folder(folder)
    if not folder:
        return
    self._koi_manage_filter_ordinary_png = True
    self._koi_manage_card_type_filter = "all"
    _set_manage_folder_text(self, folder)
    _remember_manage_recent_folder(self, folder)
    update_manage_organize_button_state(self)
    scan_manage_folder(self, check_dependencies=False)


# 这个函数块负责处理扫描管理页dropped文件夹，保持旧扫描数据和 v2 索引服务一致。
def _scan_manage_dropped_folder(self, folder: str) -> None:
    folder = _normalize_manage_recent_folder(folder)
    if not folder or not Path(folder).is_dir():
        return
    self._koi_manage_filter_ordinary_png = True
    self._koi_manage_card_type_filter = "all"
    _set_manage_folder_text(self, folder)
    _remember_manage_recent_folder(self, folder)
    if hasattr(self, "koi_manage_recursive_check"):
        self.koi_manage_recursive_check.setChecked(True)
    update_manage_organize_button_state(self)
    scan_manage_folder(self, check_dependencies=False, force_refresh=True)


# 这个函数块负责处理choose管理页文件夹，保持旧扫描数据和 v2 索引服务一致。
def choose_manage_folder(self):
    folder = QFileDialog.getExistingDirectory(self, tr("card_browser.choose_manage_folder.text_73d6411f2c"), str(Path.home()))
    if not folder:
        return
    self._koi_manage_filter_ordinary_png = True
    self._koi_manage_card_type_filter = "all"
    _set_manage_folder_text(self, folder)
    update_manage_organize_button_state(self)
    scan_manage_folder(self, check_dependencies=False)


# 这个函数块负责处理游戏UserData根目录，保持旧扫描数据和 v2 索引服务一致。
def _game_userdata_root(self, game: str) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    game_root = Path(str(cfg.get(f"{game}_root", "") or ""))
    userdata = game_root / "UserData"
    if userdata.is_dir():
        return str(userdata)

    for key in ("female", "male", "coordinate", "scene"):
        raw = str(cfg.get(f"{game}_{key}", "") or "").strip()
        if not raw:
            continue
        path = Path(raw)
        candidates = [path, *path.parents]
        for candidate in candidates:
            if candidate.name.lower() == "userdata" and candidate.is_dir():
                return str(candidate)
    return ""


# 这个函数块负责处理choose游戏UserData文件夹，保持旧扫描数据和 v2 索引服务一致。
def choose_game_userdata_folder(self, game: str):
    userdata = _game_userdata_root(self, game)
    if not userdata:
        QMessageBox.information(
            self,
            tr("card_browser.organize_current_manage_folder.text_ab3656a956"),
            tr("card_browser.choose_game_userdata_folder.text_99fa2e3ddd", value1=game.upper()),
        )
        return
    labels = list(_USERDATA_CARD_FILTERS.keys())
    selected, ok = QInputDialog.getItem(
        self,
        tr("card_browser.choose_game_userdata_folder.text_310a7ac399", value1=game.upper()),
        tr("card_browser.choose_game_userdata_folder.text_4ff067db0f"),
        labels,
        0,
        False,
    )
    if not ok:
        return
    self.koi_manage_current_game = game
    self._koi_manage_filter_ordinary_png = True
    self._koi_manage_card_type_filter = _USERDATA_CARD_FILTERS.get(selected, "all")
    _set_auto_game_label(self, game, tr("card_browser.choose_game_userdata_folder.text_3902cc6a40"))
    _set_manage_folder_text(self, userdata)
    _remember_manage_recent_folder(self, userdata)
    self.koi_manage_recursive_check.setChecked(True)
    update_manage_organize_button_state(self)
    scan_manage_folder(self, check_dependencies=False)


# 这个函数块负责处理扫描管理页文件夹，保持旧扫描数据和 v2 索引服务一致。
def scan_manage_folder(self, check_dependencies: bool, force_refresh: bool = False):
    folder = _manage_folder_text(self)
    if not folder:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.scan_manage_folder.text_d4dcdcb76e"))
        return
    if not Path(folder).is_dir():
        QMessageBox.warning(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.perform_scan_folder_from_sidebar.text_fd0596055a"))
        update_manage_organize_button_state(self)
        return
    _remember_manage_recent_folder(self, folder)
    update_manage_organize_button_state(self)
    cache_options = _manage_scan_cache_options(self, folder, check_dependencies)
    cache_options["streaming_index"] = True
    game = cache_options["game"]
    mods = cache_options["mods"]
    repo = cache_options["repo"]
    options_key, signature = _streaming_scan_cache_keys(cache_options)
    cache_options["options_key"] = options_key
    cache_options["signature"] = signature
    cache_options["dependency_signature"] = _scan_dependency_signature(cache_options)
    cache_options["force_refresh"] = bool(force_refresh)
    if check_dependencies and not mods:
        ret = QMessageBox.question(
            self,
            tr("card_browser.scan_manage_folder.text_37b5ec3078"),
            tr("card_browser.scan_manage_folder.text_367121d820"),
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

    if _try_apply_manage_resource_index_cache(self, cache_options, check_dependencies):
        return

    reusable_items: dict[str, BatchKoiItem] = _load_manage_incremental_reusable_items(cache_options)

    _set_manage_scan_progress(self, 0, 1, tr("card_browser.scan_manage_folder.text_e19c0569b1"))

    thread = QThread(self)
    bridge = _BatchScanUiBridge(
        self,
        thread,
        cache_options=cache_options,
        complete_callback=_apply_completed_manage_scan_report,
    )
    paths_cfg = getattr(self, "koi_paths", {}) or {}
    worker = _BatchScanWorker(
        folder=folder,
        recursive=bool(self.koi_manage_recursive_check.isChecked()),
        game=game,
        mods=mods,
        repo=repo,
        check_dependencies=check_dependencies,
        mods_by_game=cache_options["mods_by_game"],
        reusable_items=reusable_items,
        filter_ordinary_png=bool(cache_options.get("filter_ordinary_png", True)),
        card_type_filter=str(cache_options.get("card_type_filter", "all") or "all"),
        scan_workers=resource_browser_scan_workers(self),
        cache_base=str(paths_cfg.get("resource_browser_cache_dir", "") or ""),
        thumbnail_status_callback=bridge.emit_thumbnail_status,
    )
    worker.moveToThread(thread)

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_manage_thread = thread
    self.koi_manage_worker = worker
    self.koi_manage_ui_bridge = bridge
    self._koi_manage_check_dependencies = bool(check_dependencies)


# 这个函数块负责处理log管理页batchsummary，保持旧扫描数据和 v2 索引服务一致。
def log_manage_batch_summary(self, report, check_dependencies: bool):
    lines = [
        tr("card_browser.log_manage_batch_summary.text_f663740ecd", value1=report.root),
        tr("card_browser.log_manage_batch_summary.text_348cd11d08", value1=report.game.upper(), value2=tr("card_browser.log_card_path_detail.text_30160a21b9") if report.recursive else tr("card_browser.log_card_path_detail.text_8bf5c10ad9"), value3=tr("card_browser.log_card_path_detail.text_30160a21b9") if check_dependencies else tr("card_browser.log_card_path_detail.text_8bf5c10ad9")),
        tr("card_browser.log_manage_batch_summary.text_86d4e8b234", value1=report.scanned_files, value2=report.card_files, value3=report.character_cards, value4=report.coordinate_cards, value5=report.scene_cards),
        tr("card_browser.log_manage_batch_summary.text_3cb5b4b1bd", value1=report.total_required, value2=report.total_missing, value3=report.total_available, value4=report.total_not_found),
    ]
    if report.warnings:
        lines.append(tr("card_browser.log_manage_batch_summary.text_5a1327e3b5"))
        lines.extend(f"  - {w}" for w in report.warnings[:10])
    if hasattr(self, "log"):
        self.log("\n".join(lines))
