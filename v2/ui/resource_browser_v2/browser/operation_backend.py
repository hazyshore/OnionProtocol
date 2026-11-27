# 卡片浏览器操作后端：把文件操作结果写回索引和视图状态。
from __future__ import annotations

from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.index_sync import default_card_item_for_index
from ui.resource_browser_v2.browser.operation_models import ResourceOperationStorageResult, ResourceOperationSyncConfig
from ui.resource_browser_v2.browser.path_utils import resolved_path_key


# 这个函数块负责处理connect索引，服务浏览器网格、侧栏或详情的当前运行路径。
def _connect_index():
    try:
        return rb_cache.connect_resource_index()
    except Exception:
        return None


# 这个函数块负责处理connect文件夹缓存，服务浏览器网格、侧栏或详情的当前运行路径。
def _connect_folder_cache(config: ResourceOperationSyncConfig):
    if not str(config.folder or "").strip():
        return None


# 这个函数块负责处理configure缓存base，服务浏览器网格、侧栏或详情的当前运行路径。
def _configure_cache_base(config: ResourceOperationSyncConfig) -> None:
    try:
        rb_cache.configure_resource_browser_cache_dir(config.cache_base or None)
    except Exception:
        pass
    try:
        return rb_cache.connect_for_folder(config.folder, cache_base=config.cache_base or None)
    except Exception:
        return None


# 这个函数块负责处理复制用户标签，服务浏览器网格、侧栏或详情的当前运行路径。
def _copy_user_tags(conn, source: Path, target: Path) -> None:
    try:
        tags = rb_cache.get_resource_user_tags(conn, source)
        if tags:
            rb_cache.set_resource_user_tags(conn, target, tags)
    except Exception:
        pass


# 这个函数块负责处理复制用户标签用于文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
def _copy_user_tags_for_folder(conn, source: Path, target: Path) -> None:
    try:
        source_root = source.resolve(strict=False)
        for path in source.rglob("*"):
            if not path.is_file():
                continue
            rel = path.resolve(strict=False).relative_to(source_root)
            _copy_user_tags(conn, path, target / rel)
    except Exception:
        pass


# 这个函数块负责处理upsert索引文件，服务浏览器网格、侧栏或详情的当前运行路径。
def _upsert_index_file(conn, config: ResourceOperationSyncConfig, path: Path) -> int:
    if not path.is_file():
        return 0
    item = default_card_item_for_index(path)
    if not item:
        return 0
    root, recursive = config.root_for_path(path)
    changed = int(
        rb_cache.put_resource_index_items(
            conn,
            root=root,
            recursive=recursive,
            items=[item],
            replace_root=False,
        )
        or 0
    )
    try:
        rb_cache.refresh_resource_index_root_count(conn, root=root)
    except Exception:
        pass
    return changed


# 这个函数块负责处理upsert索引文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
def _upsert_index_folder(conn, config: ResourceOperationSyncConfig, folder: Path) -> int:
    if not folder.is_dir():
        return 0
    changed = 0
    for path in folder.rglob("*.png"):
        changed += _upsert_index_file(conn, config, path)
    return changed


# 这个函数块负责处理相同索引根目录，服务浏览器网格、侧栏或详情的当前运行路径。
def _same_index_root(config: ResourceOperationSyncConfig, source: Path, target: Path) -> bool:
    source_root, _ = config.root_for_path(source)
    target_root, _ = config.root_for_path(target)
    if not source_root and not target_root:
        return True
    return resolved_path_key(source_root) == resolved_path_key(target_root)


# 这个函数块负责同步completed文件操作storage状态，保持浏览器视图和索引缓存一致。
def sync_completed_file_operation_storage(
    config: ResourceOperationSyncConfig,
    source: str | Path,
    target: str | Path,
    *,
    is_dir: bool,
    mode: str,
) -> ResourceOperationStorageResult:
    source_path = Path(source)
    target_path = Path(target)
    mode = "move" if str(mode or "").lower() == "move" else "copy"
    dirty_roots: set[str] = set()
    errors: list[str] = []
    changed = 0

    _configure_cache_base(config)
    index_ctx = _connect_index()
    folder_ctx = _connect_folder_cache(config)
    try:
        if folder_ctx is not None and mode == "move":
            try:
                if is_dir:
                    rb_cache.rename_cached_resource_folder(folder_ctx.conn, source_path, target_path, folder=config.folder)
                else:
                    rb_cache.rename_cached_resource_path(folder_ctx.conn, source_path, target_path, folder=config.folder)
            except Exception as exc:
                errors.append(f"folder cache: {exc}")

        if index_ctx is None:
            return ResourceOperationStorageResult(changed_index=changed, dirty_roots=tuple(), errors=tuple(errors))

        conn = index_ctx.conn
        try:
            if is_dir and mode == "move":
                try:
                    rb_cache.rename_resource_user_tag_folder(conn, source_path, target_path)
                except Exception:
                    pass
                if _same_index_root(config, source_path, target_path):
                    changed += int(rb_cache.rename_resource_index_folder(conn, source_path, target_path) or 0)
                else:
                    changed += int(rb_cache.delete_resource_index_folder(conn, source_path) or 0)
                    changed += _upsert_index_folder(conn, config, target_path)
            elif is_dir:
                _copy_user_tags_for_folder(conn, source_path, target_path)
                changed += _upsert_index_folder(conn, config, target_path)
            elif mode == "move":
                try:
                    rb_cache.rename_resource_user_tag_path(conn, source_path, target_path)
                except Exception:
                    pass
                changed += int(rb_cache.delete_resource_index_paths(conn, [source_path]) or 0)
                changed += _upsert_index_file(conn, config, target_path)
            else:
                _copy_user_tags(conn, source_path, target_path)
                changed += _upsert_index_file(conn, config, target_path)
        except Exception as exc:
            errors.append(f"index: {exc}")

        for path in (source_path, target_path):
            root, _recursive = config.root_for_path(path)
            if root:
                dirty_roots.add(root)
        # Manifest re-stamp is deferred to the UI-side debounced refresh (keyed
        # on the returned dirty_roots) so a batch of ops walks each tree once,
        # not once per operation.
    finally:
        for ctx in (index_ctx, folder_ctx):
            if ctx is None:
                continue
            try:
                ctx.conn.close()
            except Exception:
                pass
    return ResourceOperationStorageResult(changed_index=changed, dirty_roots=tuple(sorted(dirty_roots)), errors=tuple(errors))


# 这个函数块负责同步deleted路径storage状态，保持浏览器视图和索引缓存一致。
def sync_deleted_paths_storage(
    config: ResourceOperationSyncConfig,
    paths: list[str | Path],
    *,
    folders: list[str | Path] | None = None,
) -> ResourceOperationStorageResult:
    dirty_roots: set[str] = set()
    errors: list[str] = []
    changed = 0
    _configure_cache_base(config)
    index_ctx = _connect_index()
    try:
        if index_ctx is None:
            return ResourceOperationStorageResult()
        conn = index_ctx.conn
        deleted_paths = [Path(path) for path in paths if str(path or "").strip()]
        deleted_folders = [Path(path) for path in list(folders or []) if str(path or "").strip()]
        try:
            if deleted_paths:
                changed += int(rb_cache.delete_resource_index_paths(conn, deleted_paths) or 0)
                rb_cache.delete_resource_user_tags_for_paths(conn, deleted_paths)
            for folder in deleted_folders:
                changed += int(rb_cache.delete_resource_index_folder(conn, folder) or 0)
                rb_cache.delete_resource_user_tags_for_folder(conn, folder)
        except Exception as exc:
            errors.append(f"index delete: {exc}")
        for path in [*deleted_paths, *deleted_folders]:
            root, _recursive = config.root_for_path(path)
            if root:
                dirty_roots.add(root)
        # Manifest re-stamp is deferred to the UI-side debounced refresh (keyed
        # on the returned dirty_roots) so a batch of deletes walks each tree once.
    finally:
        if index_ctx is not None:
            try:
                index_ctx.conn.close()
            except Exception:
                pass
    return ResourceOperationStorageResult(changed_index=changed, dirty_roots=tuple(sorted(dirty_roots)), errors=tuple(errors))


# 这个函数块负责处理mergestorage结果，服务浏览器网格、侧栏或详情的当前运行路径。
def merge_storage_results(results: list[ResourceOperationStorageResult]) -> ResourceOperationStorageResult:
    dirty: set[str] = set()
    errors: list[str] = []
    changed = 0
    for result in results:
        changed += int(result.changed_index or 0)
        dirty.update(str(root) for root in result.dirty_roots if str(root or "").strip())
        errors.extend(str(error) for error in result.errors if str(error or "").strip())
    return ResourceOperationStorageResult(changed_index=changed, dirty_roots=tuple(sorted(dirty)), errors=tuple(errors))
