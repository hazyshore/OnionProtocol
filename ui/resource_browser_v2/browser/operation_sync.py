# 卡片浏览器操作同步：把删除、重命名和移动结果应用到当前数据源。
from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.path_utils import resolved_path_key


# 这个类块封装资源浏览器操作同步，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserOperationSync:
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, browser, *, sync_storage: bool = True) -> None:
        self.browser = browser
        self.sync_storage = bool(sync_storage)

    # 这个函数块负责同步completed文件操作状态，保持浏览器视图和索引缓存一致。
    def sync_completed_file_operation(self, source: Path, target: Path, *, is_dir: bool, mode: str) -> None:
        if is_dir:
            self._sync_folder(source, target, mode=mode)
        else:
            self._sync_file(source, target, mode=mode)

    # 这个函数块负责同步deleted路径状态，保持浏览器视图和索引缓存一致。
    def sync_deleted_paths(self, paths: list[str | Path], *, folders: list[str | Path] | None = None) -> None:
        deleted_paths = [str(Path(path)) for path in paths if str(path or "").strip()]
        if not deleted_paths:
            return
        self._sync_deleted_entries(deleted_paths)
        self._sync_deleted_folders([Path(path) for path in list(folders or []) if str(path or "").strip()])
        self._store_browser_state()

    # 这个函数块负责处理索引pasted文件，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_pasted_file(self, path: Path, fallback_entry=None) -> bool:
        if not self.sync_storage:
            return False
        try:
            return bool(self.browser._upsert_index_file(path, fallback_entry=fallback_entry))
        except Exception:
            return False

    # 这个函数块负责处理索引pasted文件夹文件，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_pasted_folder_files(self, folder: Path) -> None:
        if not self.sync_storage or self.browser._index_cache_conn is None or not folder.is_dir():
            return
        for path in folder.rglob("*.png"):
            if path.is_file():
                self._index_pasted_file(path)

    # 这个函数块负责处理根目录键用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _root_key_for_path(self, path: Path) -> str:
        root_getter = getattr(self.browser, "_folder_tree_root_key_for_path", None)
        if callable(root_getter):
            try:
                return str(root_getter(path) or "")
            except Exception:
                return ""
        return ""

    # 这个函数块负责处理相同树根目录，服务浏览器网格、侧栏或详情的当前运行路径。
    def _same_tree_root(self, source: Path, target: Path) -> bool:
        source_root = self._root_key_for_path(source)
        target_root = self._root_key_for_path(target)
        if not source_root and not target_root:
            return True
        return source_root == target_root

    # 这个函数块负责处理markrootsdirty用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _mark_roots_dirty_for_paths(self, paths: list[str | Path], *, reason: str) -> None:
        if not self.sync_storage:
            return
        marker = getattr(self.browser, "_mark_resource_index_roots_dirty", None)
        if not callable(marker):
            return
        roots: set[str] = set()
        for path in paths:
            try:
                root, _recursive = self.browser._root_for_path(path)
            except Exception:
                root = ""
            if root:
                roots.add(root)
        marker(roots, reason=reason)

    # 这个函数块负责处理child路径after文件夹操作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _child_path_after_folder_operation(self, path: str | Path, source: Path, target: Path) -> Path | None:
        current = Path(path)
        try:
            rel = current.resolve(strict=False).relative_to(source.resolve(strict=False))
        except Exception:
            current_key = resolved_path_key(current)
            source_key = resolved_path_key(source)
            if current_key != source_key and not current_key.startswith(source_key + "/"):
                return None
            rel_text = current_key[len(source_key):].lstrip("/")
            rel = Path(*rel_text.split("/")) if rel_text else Path()
        return target / rel

    # 这个函数块负责处理移动缓存文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _move_cache_folder(self, cache: dict, source_key: str, target_key: str) -> None:
        mover = getattr(self.browser, "_move_memory_cache_folder", None)
        if callable(mover):
            try:
                mover(cache, source_key, target_key)
                return
            except Exception:
                pass
        prefix = source_key + "/"
        for key in list(cache.keys()):
            if not isinstance(key, str):
                continue
            if key == source_key:
                cache[target_key] = cache.pop(key)
            elif key.startswith(prefix):
                cache[target_key + key[len(source_key):]] = cache.pop(key)

    # 这个函数块负责处理复制缓存文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_cache_folder(self, cache: dict, source_key: str, target_key: str) -> None:
        prefix = source_key + "/"
        additions = {}
        for key, value in list(cache.items()):
            if not isinstance(key, str):
                continue
            if key == source_key:
                additions[target_key] = value
            elif key.startswith(prefix):
                additions[target_key + key[len(source_key):]] = value
        cache.update(additions)

    # 这个函数块负责处理rewrite键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rewrite_key(self, key: str, source_key: str, target_key: str) -> str:
        if key == source_key:
            return target_key
        if key.startswith(source_key + "/"):
            return target_key + key[len(source_key):]
        return key

    # 这个函数块负责处理移动浏览器文件夹状态，服务浏览器网格、侧栏或详情的当前运行路径。
    def _move_browser_folder_state(self, source: Path, target: Path) -> None:
        source_key = _path_key(source)
        target_key = _path_key(target)
        if not source_key or not target_key:
            return

        seen_entries: set[int] = set()
        for entry in [*getattr(self.browser, "entries", []), *getattr(self.browser, "filtered_entries", [])]:
            if id(entry) in seen_entries:
                continue
            seen_entries.add(id(entry))
            moved = self._child_path_after_folder_operation(getattr(entry, "path", ""), source, target)
            if moved is None:
                continue
            new_path_text = str(moved.resolve(strict=False))
            entry.path = new_path_text
            entry.title = moved.name
            item = getattr(entry, "item", None)
            if item is not None:
                for attr, value in (("path", new_path_text), ("file_name", moved.name)):
                    try:
                        setattr(item, attr, value)
                    except Exception:
                        pass

        self.browser.selected_entry_keys = {
            self._rewrite_key(str(key), source_key, target_key)
            for key in getattr(self.browser, "selected_entry_keys", set())
        }
        self.browser.selected_entry_order = [
            self._rewrite_key(str(key), source_key, target_key)
            for key in getattr(self.browser, "selected_entry_order", [])
        ]
        self.browser.selection_anchor_key = self._rewrite_key(
            str(getattr(self.browser, "selection_anchor_key", "") or ""),
            source_key,
            target_key,
        )

        selected_folder = getattr(self.browser, "selected_folder_path", None)
        if selected_folder is not None:
            moved_folder = self._child_path_after_folder_operation(selected_folder, source, target)
            if moved_folder is not None:
                self.browser.selected_folder_path = moved_folder.resolve(strict=False)
                self.browser.selected_folder_key = _path_key(moved_folder)

        self._move_cache_folder(getattr(self.browser, "_thumb_cache", {}), source_key, target_key)
        self._move_cache_folder(getattr(self.browser, "_palette_cache", {}), source_key, target_key)
        tag_metadata = getattr(self.browser, "_tag_metadata", {})
        for key in list(tag_metadata.keys()):
            new_key = self._rewrite_key(str(key), source_key, target_key)
            if new_key != key:
                tag_metadata[new_key] = tag_metadata.pop(key)

        apply_tags = getattr(self.browser, "_apply_tag_metadata_to_entries", None)
        if callable(apply_tags):
            apply_tags()
        save_tags = getattr(self.browser, "_save_tag_metadata", None)
        if callable(save_tags):
            save_tags()

    # 这个函数块负责处理clone条目用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _clone_entry_for_path(self, entry, source_path: Path, target_path: Path):
        item = copy.copy(getattr(entry, "item", None))
        target_text = str(target_path.resolve(strict=False))
        if item is not None:
            for attr, value in (("path", target_text), ("file_name", target_path.name)):
                try:
                    setattr(item, attr, value)
                except Exception:
                    pass
        try:
            return replace(
                entry,
                path=target_text,
                title=target_path.name,
                item=item,
                palette_hex=list(getattr(entry, "palette_hex", []) or []),
                auto_tags=list(getattr(entry, "auto_tags", []) or []),
                tags=list(getattr(entry, "tags", []) or []),
            )
        except Exception:
            return None

    # 这个函数块负责处理append条目复制，服务浏览器网格、侧栏或详情的当前运行路径。
    def _append_entry_copy(self, source_path: Path, target_path: Path) -> None:
        entries = self.browser._paths_to_entries([source_path])
        if not entries:
            return
        new_entry = self._clone_entry_for_path(entries[0], source_path, target_path)
        if new_entry is None:
            return
        existing = {_path_key(getattr(entry, "path", "")) for entry in getattr(self.browser, "entries", [])}
        if _path_key(new_entry.path) not in existing:
            self.browser.entries.append(new_entry)

    # 这个函数块负责处理append文件夹条目copies，服务浏览器网格、侧栏或详情的当前运行路径。
    def _append_folder_entry_copies(self, source: Path, target: Path) -> None:
        source_key = resolved_path_key(source)
        existing = {_path_key(getattr(entry, "path", "")) for entry in getattr(self.browser, "entries", [])}
        additions = []
        for entry in list(getattr(self.browser, "entries", [])):
            entry_key = resolved_path_key(getattr(entry, "path", ""))
            if entry_key != source_key and not entry_key.startswith(source_key + "/"):
                continue
            copied_path = self._child_path_after_folder_operation(getattr(entry, "path", ""), source, target)
            if copied_path is None or not copied_path.is_file():
                continue
            copied_key = _path_key(copied_path)
            if copied_key in existing:
                continue
            new_entry = self._clone_entry_for_path(entry, Path(getattr(entry, "path", "")), copied_path)
            if new_entry is not None:
                existing.add(copied_key)
                additions.append(new_entry)
        if additions:
            self.browser.entries.extend(additions)

    # 这个函数块负责处理复制浏览器文件夹状态，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_browser_folder_state(self, source: Path, target: Path) -> None:
        source_key = _path_key(source)
        target_key = _path_key(target)
        self._append_folder_entry_copies(source, target)
        if source_key and target_key:
            self._copy_cache_folder(getattr(self.browser, "_thumb_cache", {}), source_key, target_key)
            self._copy_cache_folder(getattr(self.browser, "_palette_cache", {}), source_key, target_key)
            tag_metadata = getattr(self.browser, "_tag_metadata", {})
            prefix = source_key + "/"
            for key, values in list(tag_metadata.items()):
                if key == source_key:
                    tag_metadata[target_key] = list(values)
                elif isinstance(key, str) and key.startswith(prefix):
                    tag_metadata[target_key + key[len(source_key):]] = list(values)
            save_tags = getattr(self.browser, "_save_tag_metadata", None)
            if callable(save_tags):
                save_tags()

    # 这个函数块负责保存浏览器状态结果，便于索引或缩略图后续复用。
    def _store_browser_state(self) -> None:
        store_entries = getattr(self.browser, "_store_report_entries", None)
        if callable(store_entries):
            try:
                store_entries(getattr(self.browser, "report", None), getattr(self.browser, "entries", []))
            except Exception:
                pass
        store_snapshot = getattr(self.browser, "_store_persistent_browser_snapshot", None)
        if callable(store_snapshot):
            try:
                store_snapshot()
            except Exception:
                pass

    # 这个函数块负责处理复制用户标签between路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_user_tags_between_paths(self, source: Path, target: Path) -> None:
        if not self.sync_storage or self.browser._index_cache_conn is None:
            return
        try:
            tags = rb_cache.get_resource_user_tags(self.browser._index_cache_conn, source)
            if tags:
                rb_cache.set_resource_user_tags(self.browser._index_cache_conn, target, tags)
        except Exception:
            pass

    # 这个函数块负责处理复制用户标签between文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_user_tags_between_folders(self, source: Path, target: Path) -> None:
        if not self.sync_storage or self.browser._index_cache_conn is None:
            return
        try:
            source_root = source.resolve(strict=False)
            for path in source.rglob("*"):
                if not path.is_file():
                    continue
                rel = path.resolve(strict=False).relative_to(source_root)
                self._copy_user_tags_between_paths(path, target / rel)
        except Exception:
            pass

    # 这个函数块负责处理移动manual文件夹路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _move_manual_folder_paths(self, source: Path, target: Path) -> None:
        old_key = resolved_path_key(source)
        moved_paths: set[str] = set()
        for raw in list(getattr(self.browser, "_manual_folder_paths", set()) or set()):
            raw_key = resolved_path_key(raw)
            if raw_key != old_key and not raw_key.startswith(old_key + "/"):
                moved_paths.add(raw)
                continue
            try:
                rel = Path(raw).resolve(strict=False).relative_to(source.resolve(strict=False))
            except Exception:
                rel_text = raw_key[len(old_key):].lstrip("/")
                rel = Path(*rel_text.split("/")) if rel_text else Path()
            moved_paths.add(str((target / rel).resolve(strict=False)))
        self.browser._manual_folder_paths = moved_paths

    # 这个函数块负责同步deleted条目状态，保持浏览器视图和索引缓存一致。
    def _sync_deleted_entries(self, deleted_paths: list[str]) -> None:
        keys = {resolved_path_key(path) for path in deleted_paths}
        keys.discard("")
        if not keys:
            return
        # 这个函数块负责判断deleted条件，给调用方提供布尔决策。
        def is_deleted(path: str | Path) -> bool:
            key = resolved_path_key(path)
            return any(key == deleted_key or key.startswith(deleted_key + "/") for deleted_key in keys)

        self.browser.entries = [
            entry for entry in self.browser.entries
            if not is_deleted(getattr(entry, "path", ""))
        ]
        self.browser.filtered_entries = [
            entry for entry in self.browser.filtered_entries
            if not is_deleted(getattr(entry, "path", ""))
        ]
        self.browser.selected_entry_keys = {
            key for key in self.browser.selected_entry_keys
            if not is_deleted(key)
        }
        self.browser.selected_entry_order = [
            key for key in self.browser.selected_entry_order
            if not is_deleted(key)
        ]
        if (
            self.browser.selected_entry is not None
            and is_deleted(getattr(self.browser.selected_entry, "path", ""))
        ):
            self.browser.selected_entry = None
            if self.sync_storage and self.browser._index_cache_conn is not None:
                try:
                    rb_cache.delete_resource_index_paths(self.browser._index_cache_conn, deleted_paths)
                    rb_cache.delete_resource_user_tags_for_paths(self.browser._index_cache_conn, deleted_paths)
                    self._mark_roots_dirty_for_paths(deleted_paths, reason="delete")
                except Exception:
                    pass

    # 这个函数块负责同步deleted文件夹状态，保持浏览器视图和索引缓存一致。
    def _sync_deleted_folders(self, folders: list[Path]) -> None:
        for folder in folders:
            folder_key = self.browser._folder_selection_key_for_path(folder)
            if self.sync_storage and self.browser._index_cache_conn is not None:
                try:
                    rb_cache.delete_resource_index_folder(self.browser._index_cache_conn, folder)
                    rb_cache.delete_resource_user_tags_for_folder(self.browser._index_cache_conn, folder)
                    self._mark_roots_dirty_for_paths([folder], reason="folder-delete")
                except Exception:
                    pass
            if self.browser._is_folder_tree_root_key(folder_key):
                self.browser._remove_index_root_from_view(folder)
            deleted_folder_key = resolved_path_key(folder)
            self.browser._manual_folder_paths = {
                raw for raw in self.browser._manual_folder_paths
                if not (
                    resolved_path_key(raw) == deleted_folder_key
                    or resolved_path_key(raw).startswith(deleted_folder_key + "/")
                )
            }

    # 这个函数块负责同步文件夹状态，保持浏览器视图和索引缓存一致。
    def _sync_folder(self, source: Path, target: Path, *, mode: str) -> None:
        if mode == "move":
            same_root = self._same_tree_root(source, target)
            if self.sync_storage and self.browser._index_cache_conn is not None:
                try:
                    rb_cache.rename_resource_user_tag_folder(self.browser._index_cache_conn, source, target)
                    if same_root:
                        rb_cache.rename_resource_index_folder(self.browser._index_cache_conn, source, target)
                    else:
                        rb_cache.delete_resource_index_folder(self.browser._index_cache_conn, source)
                        self._index_pasted_folder_files(target)
                    self._mark_roots_dirty_for_paths([source, target], reason="folder-move")
                except Exception:
                    pass
            if self.sync_storage and self.browser._resource_cache_conn is not None:
                try:
                    rb_cache.rename_cached_resource_folder(self.browser._resource_cache_conn, source, target, folder=self.browser.folder)
                except Exception:
                    pass
            old_key = self.browser._folder_selection_key_for_path(source)
            if self.browser._is_folder_tree_root_key(old_key):
                self.browser._replace_index_root(source, target)
            self._move_manual_folder_paths(source, target)
            self._move_browser_folder_state(source, target)
            self._store_browser_state()
            return

        self._copy_user_tags_between_folders(source, target)
        self._index_pasted_folder_files(target)
        self._copy_browser_folder_state(source, target)
        self.browser._manual_folder_paths.add(str(target.resolve(strict=False)))
        self._store_browser_state()

    # 这个函数块负责同步文件状态，保持浏览器视图和索引缓存一致。
    def _sync_file(self, source: Path, target: Path, *, mode: str) -> None:
        if mode == "move":
            entries = self.browser._paths_to_entries([source])
            if entries:
                entry = entries[0]
                if self.sync_storage:
                    self.browser._sync_moved_entry_to_index(entry, source, target)
                self.browser._update_entry_after_path_change(entry, source, target)
                self._store_browser_state()
                return

            if self.sync_storage and self.browser._resource_cache_conn is not None:
                try:
                    rb_cache.rename_cached_resource_path(self.browser._resource_cache_conn, source, target, folder=self.browser.folder)
                except Exception:
                    pass
            if self.sync_storage and self.browser._index_cache_conn is not None:
                try:
                    self._copy_user_tags_between_paths(source, target)
                    rb_cache.delete_resource_index_paths(self.browser._index_cache_conn, [source])
                    rb_cache.delete_resource_user_tags_for_paths(self.browser._index_cache_conn, [source])
                    self._mark_roots_dirty_for_paths([source, target], reason="file-move")
                except Exception:
                    pass
            self._index_pasted_file(target)
            self._store_browser_state()
            return

        self._copy_user_tags_between_paths(source, target)
        entries = self.browser._paths_to_entries([source])
        self._index_pasted_file(target, fallback_entry=entries[0] if entries else None)
        self._append_entry_copy(source, target)
        self._store_browser_state()
