from __future__ import annotations

from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_path_utils import resolved_path_key


class ResourceBrowserOperationSync:
    def __init__(self, browser) -> None:
        self.browser = browser

    def sync_completed_file_operation(self, source: Path, target: Path, *, is_dir: bool, mode: str) -> None:
        if is_dir:
            self._sync_folder(source, target, mode=mode)
        else:
            self._sync_file(source, target, mode=mode)

    def sync_deleted_paths(self, paths: list[str | Path], *, folders: list[str | Path] | None = None) -> None:
        deleted_paths = [str(Path(path)) for path in paths if str(path or "").strip()]
        if not deleted_paths:
            return
        self._sync_deleted_entries(deleted_paths)
        self._sync_deleted_folders([Path(path) for path in list(folders or []) if str(path or "").strip()])

    def _index_pasted_file(self, path: Path, fallback_entry=None) -> bool:
        try:
            return bool(self.browser._upsert_index_file(path, fallback_entry=fallback_entry))
        except Exception:
            return False

    def _index_pasted_folder_files(self, folder: Path) -> None:
        if self.browser._index_cache_conn is None or not folder.is_dir():
            return
        for path in folder.rglob("*.png"):
            if path.is_file():
                self._index_pasted_file(path)

    def _copy_user_tags_between_paths(self, source: Path, target: Path) -> None:
        if self.browser._index_cache_conn is None:
            return
        try:
            tags = rb_cache.get_resource_user_tags(self.browser._index_cache_conn, source)
            if tags:
                rb_cache.set_resource_user_tags(self.browser._index_cache_conn, target, tags)
        except Exception:
            pass

    def _copy_user_tags_between_folders(self, source: Path, target: Path) -> None:
        if self.browser._index_cache_conn is None:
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

    def _sync_deleted_entries(self, deleted_paths: list[str]) -> None:
        keys = {resolved_path_key(path) for path in deleted_paths}
        keys.discard("")
        if not keys:
            return
        self.browser.entries = [
            entry for entry in self.browser.entries
            if resolved_path_key(getattr(entry, "path", "")) not in keys
        ]
        self.browser.filtered_entries = [
            entry for entry in self.browser.filtered_entries
            if resolved_path_key(getattr(entry, "path", "")) not in keys
        ]
        self.browser.selected_entry_keys = {
            key for key in self.browser.selected_entry_keys
            if resolved_path_key(key) not in keys
        }
        self.browser.selected_entry_order = [
            key for key in self.browser.selected_entry_order
            if resolved_path_key(key) not in keys
        ]
        if (
            self.browser.selected_entry is not None
            and resolved_path_key(getattr(self.browser.selected_entry, "path", "")) in keys
        ):
            self.browser.selected_entry = None
        if self.browser._index_cache_conn is not None:
            try:
                rb_cache.delete_resource_index_paths(self.browser._index_cache_conn, deleted_paths)
                rb_cache.delete_resource_user_tags_for_paths(self.browser._index_cache_conn, deleted_paths)
            except Exception:
                pass

    def _sync_deleted_folders(self, folders: list[Path]) -> None:
        for folder in folders:
            folder_key = self.browser._folder_selection_key_for_path(folder)
            if self.browser._index_cache_conn is not None:
                try:
                    rb_cache.delete_resource_index_folder(self.browser._index_cache_conn, folder)
                    rb_cache.delete_resource_user_tags_for_folder(self.browser._index_cache_conn, folder)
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

    def _sync_folder(self, source: Path, target: Path, *, mode: str) -> None:
        if mode == "move":
            if self.browser._index_cache_conn is not None:
                try:
                    rb_cache.rename_resource_index_folder(self.browser._index_cache_conn, source, target)
                    rb_cache.rename_resource_user_tag_folder(self.browser._index_cache_conn, source, target)
                except Exception:
                    pass
            if self.browser._resource_cache_conn is not None:
                try:
                    rb_cache.rename_cached_resource_folder(self.browser._resource_cache_conn, source, target, folder=self.browser.folder)
                except Exception:
                    pass
            old_key = self.browser._folder_selection_key_for_path(source)
            if self.browser._is_folder_tree_root_key(old_key):
                self.browser._replace_index_root(source, target)
            self._move_manual_folder_paths(source, target)
            if not self.browser._index_mode:
                self.browser._apply_renamed_folder(source, target, old_key)
            return

        self._copy_user_tags_between_folders(source, target)
        self._index_pasted_folder_files(target)
        self.browser._manual_folder_paths.add(str(target.resolve(strict=False)))

    def _sync_file(self, source: Path, target: Path, *, mode: str) -> None:
        if mode == "move":
            entries = self.browser._paths_to_entries([source])
            if entries:
                entry = entries[0]
                self.browser._sync_moved_entry_to_index(entry, source, target)
                self.browser._update_entry_after_path_change(entry, source, target)
                return

            if self.browser._resource_cache_conn is not None:
                try:
                    rb_cache.rename_cached_resource_path(self.browser._resource_cache_conn, source, target, folder=self.browser.folder)
                except Exception:
                    pass
            if self.browser._index_cache_conn is not None:
                try:
                    self._copy_user_tags_between_paths(source, target)
                    rb_cache.delete_resource_index_paths(self.browser._index_cache_conn, [source])
                    rb_cache.delete_resource_user_tags_for_paths(self.browser._index_cache_conn, [source])
                except Exception:
                    pass
            self._index_pasted_file(target)
            return

        self._copy_user_tags_between_paths(source, target)
        self._index_pasted_file(target)
