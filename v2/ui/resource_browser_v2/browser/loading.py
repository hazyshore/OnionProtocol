# 卡片浏览器加载流程：从报告或缓存构造初始条目集合。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.card_item_filter import item_is_ordinary_png, item_should_show_in_card_browser
from ui.resource_browser_v2.shared import _type_label_for_item
from ui.resource_browser_v2.browser.auto_tags import build_resource_auto_tags
from ui.resource_browser_v2.browser.image_utils import _entry_title, _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


_REPORT_ENTRIES_CACHE = "_resource_browser_entries_cache"
_REPORT_INDEX_CACHE = "_resource_browser_index_cache"
_REPORT_INDEX_CACHE_VERSION = 2


# 这个函数块负责处理报告文件夹缓存键，服务浏览器网格、侧栏或详情的当前运行路径。
def _report_folder_cache_key(folder: str) -> str:
    if not folder:
        return ""
    try:
        return _path_key(Path(folder).resolve(strict=False))
    except Exception:
        return _path_key(folder)


# 这个函数块负责处理资源浏览器条目isordinarypng，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_browser_item_is_ordinary_png(item: object) -> bool:
    return item_is_ordinary_png(item)


# 这个函数块负责处理资源浏览器dict条目，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_browser_dict_item(raw: dict) -> object:
    data = dict(raw or {})
    return SimpleNamespace(**data)


# 这个函数块负责处理资源浏览器条目来源条目，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_browser_entry_from_item(item: object, conn=None) -> ResourceBrowserEntry | None:
    path = str(getattr(item, "path", "") or "")
    if not path or not Path(path).is_file():
        return None
    if _resource_browser_item_is_ordinary_png(item):
        return None
    file_type = str(getattr(item, "file_type", "") or "")
    if not item_should_show_in_card_browser(item):
        return None
    cached = None
    if conn is not None:
        try:
            cached = rb_cache.get_file_record(conn, path)
        except Exception:
            cached = None
    game = str(getattr(item, "game", "") or "").strip().lower()
    label = _type_label_for_item(item)
    title = _entry_title(item)
    missing = int(getattr(item, "missing_count", 0) or 0)
    available = int(getattr(item, "available_count", 0) or 0)
    not_found = int(getattr(item, "not_found_count", 0) or 0)
    mod_count = len(getattr(item, "available_mod_paths", []) or [])
    return ResourceBrowserEntry(
        path=path,
        title=title,
        subtitle=" / ".join([label]),
        game=game,
        file_type=file_type,
        item=item,
        linked_role="",
        link_note="",
        coordinate_count=0,
        mod_count=mod_count,
        missing_count=missing,
        available_count=available,
        not_found_count=not_found,
        image_size=cached.image_size if cached else "",
        image_width=cached.width if cached else 0,
        image_height=cached.height if cached else 0,
        palette_hex=list(cached.palette or []) if cached else [],
        cached_resource_type=cached.resource_type if cached else "",
        auto_tags=build_resource_auto_tags(item, game=game, file_type=file_type),
        tags=[str(value).strip() for value in list(getattr(item, "tags", []) or []) if str(value).strip()],
    )


# 这个函数块负责处理资源浏览器加载snapshot，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_browser_load_snapshot(report, folder: str, conn, signature: str, progress_callback=None) -> dict | None:
    if report is None or conn is None or not signature:
        return None
    try:
        snapshot = rb_cache.get_browser_snapshot(conn, folder, signature)
    except Exception:
        return None
    if not isinstance(snapshot, dict):
        return None
    item_by_path = {
        _path_key(getattr(item, "path", "")): item
        for item in list(getattr(report, "items", []) or [])
        if getattr(item, "path", "")
    }
    raw_entries = list(snapshot.get("entries") or [])
    total = len(raw_entries)
    entries: list[ResourceBrowserEntry] = []
    for index, raw in enumerate(raw_entries, 1):
        if not isinstance(raw, dict):
            return None
        path = str(raw.get("path", "") or "")
        if progress_callback and (index == 1 or index % 100 == 0 or index == total):
            if progress_callback(index, max(total, 1), path or tr("card_browser.resource_browser_load_snapshot.text_63db762270")) is False:
                return {"cancelled": True}
        if not path or not Path(path).is_file():
            return None
        item = item_by_path.get(_path_key(path))
        if item is None:
            return None
        if _resource_browser_item_is_ordinary_png(item):
            return None
        cached = None
        try:
            cached = rb_cache.get_file_record(conn, path)
        except Exception:
            cached = None
        game = str(raw.get("game", "") or "")
        file_type = str(raw.get("file_type", "") or "")
        entries.append(ResourceBrowserEntry(
            path=path,
            title=str(raw.get("title", "") or ""),
            subtitle=str(raw.get("subtitle", "") or ""),
            game=game,
            file_type=file_type,
            item=item,
            linked_role="",
            link_note="",
            coordinate_count=0,
            mod_count=int(raw.get("mod_count", 0) or 0),
            missing_count=int(raw.get("missing_count", 0) or 0),
            available_count=int(raw.get("available_count", 0) or 0),
            not_found_count=int(raw.get("not_found_count", 0) or 0),
            image_size=cached.image_size if cached else str(raw.get("image_size", "") or ""),
            image_width=cached.width if cached else int(raw.get("image_width", 0) or 0),
            image_height=cached.height if cached else int(raw.get("image_height", 0) or 0),
            palette_hex=list(cached.palette or []) if cached else [str(value) for value in list(raw.get("palette_hex") or [])],
            cached_resource_type=cached.resource_type if cached else str(raw.get("cached_resource_type", "") or ""),
            auto_tags=build_resource_auto_tags(item, game=game, file_type=file_type),
            tags=[str(value).strip() for value in list(raw.get("tags") or []) if str(value).strip()],
        ))
    if len(entries) != total:
        return None
    return {
        "entries": entries,
        "category_counts": {
            str(key): int(value or 0)
            for key, value in dict(snapshot.get("category_counts") or {}).items()
        },
        "folder_paths_by_key": {
            str(key): Path(str(value))
            for key, value in dict(snapshot.get("folder_paths_by_key") or {}).items()
        },
        "folder_counts_by_key": {
            str(key): int(value or 0)
            for key, value in dict(snapshot.get("folder_counts_by_key") or {}).items()
        },
        "loaded_snapshot": True,
    }


# 这个函数块负责处理资源浏览器构建条目，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_browser_build_entries(report, conn, progress_callback=None) -> list[ResourceBrowserEntry] | None:
    if report is None:
        return []
    items = list(getattr(report, "items", []) or [])

    entries: list[ResourceBrowserEntry] = []
    total = len(items)
    for index, item in enumerate(items, 1):
        path = str(getattr(item, "path", "") or "")
        if progress_callback and (index == 1 or index % 100 == 0 or index == total):
            if progress_callback(index, max(total, 1), path or tr("card_browser.resource_browser_build_entries.text_b85e433f9f")) is False:
                return None
        entry = _resource_browser_entry_from_item(item, conn)
        if entry is not None:
            entries.append(entry)
    return entries


# 这个函数块负责处理资源浏览器构建fastindexes，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_browser_build_fast_indexes(entries: list[ResourceBrowserEntry], folder: str, progress_callback=None) -> tuple[dict, dict[str, Path], dict[str, int]] | None:
    category_counts = {
        "all": len(entries),
        "kk": 0,
        "kks": 0,
        "character": 0,
        "coordinate": 0,
        "scene": 0,
        "missing": 0,
        "available": 0,
        "not_found": 0,
    }
    folder_paths: dict[str, Path] = {}
    folder_counts: dict[str, int] = {}
    root = Path(folder).resolve(strict=False) if folder else None
    if root is not None:
        folder_paths[""] = root
        folder_counts[""] = 0

    total = len(entries)
    for index, entry in enumerate(entries, 1):
        if progress_callback and (index == 1 or index % 100 == 0 or index == total):
            if progress_callback(index, max(total, 1), entry.path or tr("card_browser.resource_browser_build_fast_indexes.text_d95c129bbd")) is False:
                return None
        if entry.game in {"kk", "kks"}:
            category_counts[entry.game] = category_counts.get(entry.game, 0) + 1
        if entry.file_type in {"character", "coordinate", "scene"}:
            category_counts[entry.file_type] = category_counts.get(entry.file_type, 0) + 1
        if entry.missing_count > 0:
            category_counts["missing"] += 1
        if entry.available_count > 0:
            category_counts["available"] += 1
        if entry.not_found_count > 0:
            category_counts["not_found"] += 1
        current_folder = Path(entry.path).parent
        direct_counted = False
        while True:
            try:
                resolved = current_folder.resolve(strict=False)
            except Exception:
                resolved = current_folder
            if root is not None:
                try:
                    if resolved != root and root not in resolved.parents:
                        break
                except Exception:
                    break
            key = "" if root is not None and resolved == root else _path_key(current_folder)
            folder_paths[key] = current_folder
            if not direct_counted:
                folder_counts[key] = folder_counts.get(key, 0) + 1
                direct_counted = True
            else:
                folder_counts.setdefault(key, 0)
            if root is not None and resolved == root:
                break
            parent = current_folder.parent
            if parent == current_folder:
                break
            current_folder = parent
    return category_counts, folder_paths, folder_counts


# 这个类块封装资源浏览器初始加载worker，集中维护浏览器 UI 核心的状态和回调。
class _ResourceBrowserInitialLoadWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, *, report, folder: str):
        super().__init__()
        self.report = report
        self.folder = folder
        self._cancelled = False

    # 这个函数块负责请求cancel动作，把 UI 入口转换为宿主或后台调用。
    def request_cancel(self) -> None:
        self._cancelled = True

    # 这个函数块负责处理进度，服务浏览器网格、侧栏或详情的当前运行路径。
    def _progress(self, current: int, total: int, path: str) -> bool:
        self.progress.emit(int(current), int(total), str(path))
        return not self._cancelled

    # 这个函数块负责处理run，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot()
    def run(self) -> None:
        ctx = None
        try:
            ctx = rb_cache.connect_for_folder(self.folder)
            signature = rb_cache.report_snapshot_signature(
                self.report,
                self.folder,
                progress_callback=lambda current, total, path: self._progress(current, total, path),
            )
            if self._cancelled or not signature:
                self.cancelled.emit()
                return

            self._progress(0, 1, tr("card_browser.run.text_7afa233b99"))
            payload = _resource_browser_load_snapshot(
                self.report,
                self.folder,
                ctx.conn,
                signature,
                progress_callback=lambda current, total, path: self._progress(current, total, path),
            )
            if self._cancelled or (isinstance(payload, dict) and payload.get("cancelled")):
                self.cancelled.emit()
                return

            if not isinstance(payload, dict):
                entries = _resource_browser_build_entries(
                    self.report,
                    ctx.conn,
                    progress_callback=lambda current, total, path: self._progress(current, total, path),
                )
                if self._cancelled or entries is None:
                    self.cancelled.emit()
                    return
                indexed = _resource_browser_build_fast_indexes(
                    entries,
                    self.folder,
                    progress_callback=lambda current, total, path: self._progress(current, total, path),
                )
                if self._cancelled or indexed is None:
                    self.cancelled.emit()
                    return
                category_counts, folder_paths_by_key, folder_counts_by_key = indexed
                payload = {
                    "entries": entries,
                    "category_counts": category_counts,
                    "folder_paths_by_key": folder_paths_by_key,
                    "folder_counts_by_key": folder_counts_by_key,
                    "loaded_snapshot": False,
                }
                try:
                    rb_cache.put_browser_snapshot(
                        ctx.conn,
                        self.folder,
                        signature,
                        entries=[
                            {
                                "path": entry.path,
                                "title": entry.title,
                                "subtitle": entry.subtitle,
                                "game": entry.game,
                                "file_type": entry.file_type,
                                "linked_role": entry.linked_role,
                                "link_note": entry.link_note,
                                "coordinate_count": entry.coordinate_count,
                                "mod_count": entry.mod_count,
                                "missing_count": entry.missing_count,
                                "available_count": entry.available_count,
                                "not_found_count": entry.not_found_count,
                                "image_size": entry.image_size,
                                "image_width": entry.image_width,
                                "image_height": entry.image_height,
                                "palette_hex": list(entry.palette_hex or []),
                                "cached_resource_type": entry.cached_resource_type,
                                "auto_tags": list(entry.auto_tags or []),
                                "tags": list(entry.tags or []),
                            }
                            for entry in entries
                        ],
                        category_counts=category_counts,
                        folder_paths_by_key=folder_paths_by_key,
                        folder_counts_by_key=folder_counts_by_key,
                    )
                    rb_cache.write_scan_manifest(self.folder, signature, entry_count=len(entries))
                except Exception:
                    pass
            self.finished.emit(payload)
        except Exception as exc:
            if self._cancelled:
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
        finally:
            if ctx is not None:
                try:
                    ctx.conn.close()
                except Exception:
                    pass
