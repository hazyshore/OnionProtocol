# 卡片浏览器加文件夹预检：扫描前判断缓存、父索引和移动目录复用。
from __future__ import annotations


from app.i18n import tr
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_tools import BatchKoiItem
from ui.resource_browser_v2.browser.moved_folder import MovedFolderCandidate, find_moved_folder_candidate


CancelCallback = Callable[[], bool]
ProgressCallback = Callable[[str, str], None]


# 这个类块封装添加文件夹预检结果，集中维护浏览器 UI 核心的状态和回调。
@dataclass
class AddFolderPreflightResult:
    folder: str
    recursive: bool
    usable_cache: bool
    stale_cache: bool
    stale_reason: str
    index_count: int
    cache_root: str
    moved_candidate: MovedFolderCandidate | None
    options: dict
    reusable_items: dict[str, BatchKoiItem]
    should_scan: bool
    verify_cache: bool = False


# 这个函数块负责处理cancelled，服务浏览器网格、侧栏或详情的当前运行路径。
def _cancelled(callback: CancelCallback | None) -> bool:
    if callback is None:
        return False
    try:
        return bool(callback())
    except Exception:
        return False


# 这个函数块负责处理emit进度，服务浏览器网格、侧栏或详情的当前运行路径。
def _emit_progress(callback: ProgressCallback | None, stage: str, text: str) -> None:
    if callback is None:
        return
    try:
        callback(str(stage or ""), str(text or ""))
    except Exception:
        pass


# 这个函数块负责处理缓存文件夹manifest状态，服务浏览器网格、侧栏或详情的当前运行路径。
def _cached_folder_manifest_state(
    folder: str,
    *,
    recursive: bool,
    validate_signature: bool = True,
) -> tuple[bool, bool, str]:
    try:
        manifest = rb_cache.get_resource_index_manifest(folder)
    except Exception as exc:
        return True, True, f"manifest read failed: {exc}"
    if not manifest:
        return True, True, "manifest missing"
    if bool(manifest.get("dirty", False)):
        return True, True, f"manifest dirty: {manifest.get('dirty_reason', '')}"
    version = int(manifest.get("version", 0) or 0)
    if version != rb_cache.RESOURCE_INDEX_VERSION:
        return False, False, f"manifest version mismatch: manifest={version} current={rb_cache.RESOURCE_INDEX_VERSION}"
    manifest_recursive = bool(manifest.get("recursive", True))
    if manifest_recursive != bool(recursive):
        return False, False, f"recursive mismatch: manifest={manifest_recursive} current={bool(recursive)}"
    index_count = int(manifest.get("index_count", 0) or 0)
    if index_count <= 0:
        return True, True, f"manifest index_count invalid: {index_count}"
    if not bool(validate_signature):
        return True, False, "manifest quick check"
    try:
        current_signature = rb_cache.resource_index_signature(folder, recursive=bool(recursive))
    except Exception as exc:
        return True, True, f"manifest signature failed: {exc}"
    manifest_signature = str(manifest.get("signature", "") or "")
    if manifest_signature != str(current_signature or ""):
        return True, True, "manifest signature mismatch"
    return True, False, "manifest is clean"


# 这个函数块负责处理路径contains，服务浏览器网格、侧栏或详情的当前运行路径。
def _path_contains(parent: str | Path, child: str | Path) -> bool:
    try:
        parent_path = Path(parent).resolve(strict=False)
        child_path = Path(child).resolve(strict=False)
        return child_path == parent_path or parent_path in child_path.parents
    except Exception:
        return False


# 这个函数块负责处理findcovering缓存索引根目录，服务浏览器网格、侧栏或详情的当前运行路径。
def _find_covering_cached_index_root(conn, folder: str, *, recursive: bool) -> tuple[str, int, bool, str]:
    folder_text = str(folder or "").strip()
    if not folder_text:
        return "", 0, False, ""
    candidates: list[tuple[int, str, int, bool, str]] = []
    for row in rb_cache.list_resource_index_roots(conn):
        root = str(row.get("root_path") or "").strip()
        if not root or not _path_contains(root, folder_text):
            continue
        root_recursive = bool(row.get("recursive", True))
        if Path(root).resolve(strict=False) != Path(folder_text).resolve(strict=False) and not root_recursive:
            continue
        try:
            count = int(
                rb_cache.count_resource_index(
                    conn,
                    root=root,
                    folder=folder_text,
                    folder_recursive=bool(recursive),
                )
                or 0
            )
        except Exception:
            count = 0
        if count <= 0:
            continue
        usable, stale, reason = _cached_folder_manifest_state(
            root,
            recursive=root_recursive,
            validate_signature=False,
        )
        if not usable:
            continue
        try:
            distance = len(Path(folder_text).resolve(strict=False).relative_to(Path(root).resolve(strict=False)).parts)
        except Exception:
            distance = 9999
        candidates.append((distance, root, count, stale, reason))
    if not candidates:
        return "", 0, False, ""
    candidates.sort(key=lambda item: (item[0], -item[2], item[1].lower()))
    _distance, root, count, stale, reason = candidates[0]
    return root, count, stale, reason


# 这个函数块负责处理prepare添加文件夹预检，服务浏览器网格、侧栏或详情的当前运行路径。
def prepare_add_folder_preflight(
    *,
    folder: str,
    recursive: bool,
    options: dict,
    detect_moved_folder: bool = True,
    load_reusable_items: bool = True,
    should_cancel: CancelCallback | None = None,
    progress_callback: ProgressCallback | None = None,
) -> AddFolderPreflightResult:
    folder_text = str(folder or "").strip()
    if not folder_text:
        raise ValueError(tr("card_browser.prepare_add_folder_preflight.text_bdc9c258bc"))
    if not Path(folder_text).is_dir():
        raise ValueError(tr("card_browser.perform_scan_folder_from_sidebar.text_fd0596055a"))

    _emit_progress(progress_callback, "cache", tr("card_browser.prepare_add_folder_preflight.text_946d4b1fe7"))
    usable_cache, stale_cache, stale_reason = _cached_folder_manifest_state(
        folder_text,
        recursive=bool(recursive),
        validate_signature=False,
    )
    if _cancelled(should_cancel):
        raise RuntimeError("cancelled")

    index_count = 0
    cache_root = folder_text
    moved_candidate: MovedFolderCandidate | None = None
    ctx = None
    try:
        ctx = rb_cache.connect_resource_index()
        try:
            index_count = int(rb_cache.count_resource_index(ctx.conn, root=folder_text) or 0)
        except Exception:
            index_count = 0
        if index_count <= 0 and usable_cache and not _cancelled(should_cancel):
            parent_root, parent_count, parent_stale, parent_reason = _find_covering_cached_index_root(
                ctx.conn,
                folder_text,
                recursive=bool(recursive),
            )
            if parent_root and parent_count > 0:
                cache_root = parent_root
                index_count = int(parent_count)
                stale_cache = bool(parent_stale)
                stale_reason = f"parent-index: {parent_reason or 'covered folder'}"
        if (
            detect_moved_folder
            and index_count <= 0
            and usable_cache
            and not _cancelled(should_cancel)
        ):
            _emit_progress(progress_callback, "move", tr("card_browser.prepare_add_folder_preflight.text_1dbb7b8167"))
            moved_candidate = find_moved_folder_candidate(ctx.conn, new_root=folder_text, recursive=bool(recursive))
    finally:
        if ctx is not None:
            try:
                ctx.conn.close()
            except Exception:
                pass
    if _cancelled(should_cancel):
        raise RuntimeError("cancelled")

    scan_options = dict(options or {})
    scan_options["folder"] = folder_text
    scan_options["recursive"] = bool(recursive)
    scan_options["streaming_index"] = True
    should_scan = not (usable_cache and index_count > 0)
    verify_cache = False
    reusable_items: dict[str, BatchKoiItem] = {}
    if should_scan:
        try:
            from ui.resource_browser_v2.indexing.scan import (
                _load_manage_incremental_reusable_items,
                _scan_dependency_signature,
                _streaming_scan_cache_keys,
            )

            _emit_progress(progress_callback, "scan", tr("card_browser.prepare_add_folder_preflight.text_405d98f37d"))
            options_key, signature = _streaming_scan_cache_keys(scan_options)
            scan_options["options_key"] = options_key
            scan_options["signature"] = signature
            scan_options["dependency_signature"] = _scan_dependency_signature(scan_options)
            if load_reusable_items and not _cancelled(should_cancel):
                reusable_items = _load_manage_incremental_reusable_items(scan_options)
        except Exception as exc:
            raise RuntimeError(tr("card_browser.perform_scan_folder_from_sidebar.text_6a761040e2", value1=exc)) from exc

    return AddFolderPreflightResult(
        folder=folder_text,
        recursive=bool(recursive),
        usable_cache=bool(usable_cache),
        stale_cache=bool(stale_cache),
        stale_reason=str(stale_reason or ""),
        index_count=int(index_count or 0),
        cache_root=str(cache_root or folder_text),
        moved_candidate=moved_candidate,
        options=scan_options,
        reusable_items=reusable_items,
        should_scan=bool(should_scan),
        verify_cache=bool(verify_cache),
    )


# 这个类块封装添加文件夹预检worker，集中维护浏览器 UI 核心的状态和回调。
class AddFolderPreflightWorker(QObject):
    progress = Signal(str, str)
    finished = Signal(object)
    failed = Signal(str)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        *,
        folder: str,
        recursive: bool,
        options: dict,
        detect_moved_folder: bool = True,
        load_reusable_items: bool = True,
    ) -> None:
        super().__init__()
        self.folder = str(folder or "")
        self.recursive = bool(recursive)
        self.options = dict(options or {})
        self.detect_moved_folder = bool(detect_moved_folder)
        self.load_reusable_items = bool(load_reusable_items)
        self._cancelled = False

    # 这个函数块负责请求cancel动作，把 UI 入口转换为宿主或后台调用。
    def request_cancel(self) -> None:
        self._cancelled = True

    # 这个函数块负责判断cancel是否需要执行，集中保留策略条件。
    def _should_cancel(self) -> bool:
        return bool(self._cancelled)

    # 这个函数块负责处理emit进度，服务浏览器网格、侧栏或详情的当前运行路径。
    def _emit_progress(self, stage: str, text: str) -> None:
        self.progress.emit(str(stage or ""), str(text or ""))

    # 这个函数块负责处理run，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot()
    def run(self) -> None:
        try:
            result = prepare_add_folder_preflight(
                folder=self.folder,
                recursive=self.recursive,
                options=self.options,
                detect_moved_folder=self.detect_moved_folder,
                load_reusable_items=self.load_reusable_items,
                should_cancel=self._should_cancel,
                progress_callback=self._emit_progress,
            )
            if self._cancelled:
                self.failed.emit("cancelled")
                return
            self.finished.emit(result)
        except RuntimeError as exc:
            if str(exc) == "cancelled":
                self.failed.emit("cancelled")
                return
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(str(exc))
