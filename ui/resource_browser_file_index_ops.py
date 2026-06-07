from __future__ import annotations

from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.card_detector import detect_card
from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_index_personality import apply_fast_character_personality
from ui.resource_browser_loading import _resource_browser_entry_from_item
from ui.resource_browser_models import ResourceBrowserEntry


class ResourceBrowserFileIndexOpsMixin:

    def _paths_to_entries(self, paths: list[str | Path]) -> list[ResourceBrowserEntry]:
        by_key = {_path_key(entry.path): entry for entry in [*self.entries, *self.filtered_entries]}
        out: list[ResourceBrowserEntry] = []
        seen: set[str] = set()
        for raw in paths:
            key = _path_key(raw)
            entry = by_key.get(key)
            if entry is not None and key not in seen:
                out.append(entry)
                seen.add(key)
        return out

    def _root_for_path(self, path: str | Path) -> tuple[str, bool]:
        target = Path(path).resolve(strict=False)
        candidates = self._index_query_roots() or ([self.folder] if self.folder else [])
        best = ""
        for raw in candidates:
            root = Path(str(raw)).resolve(strict=False)
            try:
                if target == root or root in target.parents:
                    if not best or len(str(root)) > len(best):
                        best = str(root)
            except Exception:
                continue
        if best:
            return best, True
        return str(target.parent), True

    def _entry_item_dict(self, entry: ResourceBrowserEntry, path: Path) -> dict:
        item = getattr(entry, "item", None)
        if hasattr(item, "to_dict"):
            data = dict(item.to_dict())
        elif isinstance(item, dict):
            data = dict(item)
        else:
            data = {}
        if not data and self._index_cache_conn is not None:
            try:
                data = dict(rb_cache.get_resource_index_item(self._index_cache_conn, entry.path) or {})
            except Exception:
                data = {}
        data["path"] = str(path.resolve(strict=False))
        data["file_name"] = path.name
        if entry.tags:
            data["tags"] = list(entry.tags)
        return data

    def _file_index_item_dict(self, path: Path, fallback_entry: ResourceBrowserEntry | None = None) -> dict | None:
        if not path.is_file():
            return None
        try:
            card = detect_card(
                path,
                use_optional_kkloader=False,
                compute_sha256=False,
                extract_dependencies=False,
            )
        except Exception:
            return self._entry_item_dict(fallback_entry, path) if fallback_entry is not None else None
        file_type = {
            "kk_character": "character",
            "kk_character_sp": "character",
            "kk_character_steam": "character",
            "kks_character": "character",
            "clothes": "coordinate",
            "scene": "scene",
        }.get(str(card.card_type or ""), "png")
        game = "kks" if str(card.card_type or "") == "kks_character" else str(getattr(fallback_entry, "game", "") or "kk").lower()
        status = "\u5df2\u8bc6\u522b"
        error = ""
        if not bool(card.is_png):
            file_type = "error"
            status = "\u4e0d\u662f PNG"
            error = str(card.note or "")
        elif not bool(card.is_card):
            status = "\u666e\u901a PNG" if str(card.card_label or "") == "\u666e\u901a PNG" else "\u672a\u77e5\u9644\u52a0\u6570\u636e"
        if file_type == "png" and status == "\u666e\u901a PNG":
            return None
        data = {
            "path": str(path.resolve(strict=False)),
            "file_name": path.name,
            "game": game,
            "game_mods_path": "",
            "file_type": file_type,
            "label": str(card.card_label or "\u672a\u77e5"),
            "marker": str(card.marker or ""),
            "is_card": bool(card.is_card),
            "is_png": bool(card.is_png),
            "file_size": int(card.file_size or 0),
            "png_size": int(card.png_size or 0),
            "extra_size": int(card.extra_size or 0),
            "sha256": str(card.sha256 or ""),
            "name": str(card.character_name or ""),
            "nickname": str(card.nickname or ""),
            "personality": str(getattr(card, "personality", "") or ""),
            "personality_id": getattr(card, "personality_id", None),
            "personality_name": str(getattr(card, "personality_name", "") or ""),
            "version": str(card.version or ""),
            "product_no": str(card.product_no or ""),
            "has_kkex": bool(card.has_kkex),
            "has_about": bool(card.has_about),
            "status": status,
            "error": error,
        }
        if fallback_entry is not None and fallback_entry.tags:
            data["tags"] = list(fallback_entry.tags)
        apply_fast_character_personality(data, path)
        return data

    def _upsert_index_file(self, path: Path, fallback_entry: ResourceBrowserEntry | None = None) -> bool:
        if self._index_cache_conn is None or not path.is_file():
            return False
        item = self._file_index_item_dict(path, fallback_entry)
        if not item:
            return False
        root, recursive = self._root_for_path(path)
        try:
            rb_cache.put_resource_index_items(
                self._index_cache_conn,
                root=root,
                recursive=recursive,
                items=[item],
                replace_root=False,
            )
            rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=root)
            self._mark_resource_index_roots_dirty({root}, reason="file-upsert")
            return True
        except Exception:
            return False

    def _repair_folder_index_from_disk(self, folder: str | Path) -> int:
        if self._index_cache_conn is None:
            return 0
        root = Path(folder)
        if not root.is_dir():
            return 0
        repaired = 0
        for path in root.glob("*.png"):
            if not path.is_file():
                continue
            try:
                if rb_cache.get_resource_index_item(self._index_cache_conn, path) is not None:
                    continue
            except Exception:
                pass
            if self._upsert_index_file(path):
                repaired += 1
        return repaired

    def _indexed_paths_in_folder(self, folder: str | Path) -> dict[str, tuple[str, int, int]]:
        if self._index_cache_conn is None:
            return {}
        folder_key = _path_key(Path(folder).resolve(strict=False))
        if not folder_key:
            return {}
        try:
            rows = self._index_cache_conn.execute(
                """
                SELECT path_key, path, file_size, mtime_ns
                FROM resource_index_entries
                WHERE folder_key=?
                """,
                (folder_key,),
            ).fetchall()
        except Exception:
            return {}
        return {
            str(path_key or ""): (str(path or ""), int(file_size or 0), int(mtime_ns or 0))
            for path_key, path, file_size, mtime_ns in rows
            if str(path_key or "")
        }

    def _mark_resource_index_roots_dirty(self, roots: set[str] | list[str] | tuple[str, ...], *, reason: str = "incremental") -> None:
        for root in roots:
            if not root:
                continue
            try:
                rb_cache.mark_resource_index_manifest_dirty(root, reason=reason)
            except Exception:
                pass

    def _refresh_folder_index_from_disk(self, folder: str | Path, *, recursive: bool = False) -> int:
        if self._index_cache_conn is None:
            return 0
        target = Path(folder)
        if not target.is_dir():
            return 0

        folders = [target]
        if recursive:
            try:
                folders.extend(
                    path
                    for path in target.rglob("*")
                    if path.is_dir() and not any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts)
                )
            except Exception:
                pass
        indexed: dict[str, tuple[str, int, int]] = {}
        for folder_path in folders:
            indexed.update(self._indexed_paths_in_folder(folder_path))
        iterator = target.rglob("*.png") if recursive else target.glob("*.png")
        disk_files = [
            path
            for path in iterator
            if path.is_file() and not any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts)
        ]
        disk_keys = {_path_key(path.resolve(strict=False)) for path in disk_files}
        stale_paths = [
            path
            for key, (path, _size, _mtime) in indexed.items()
            if key and key not in disk_keys
        ]
        changed = 0
        if stale_paths:
            try:
                changed += rb_cache.delete_resource_index_paths(self._index_cache_conn, stale_paths)
            except Exception:
                pass

        for path in disk_files:
            key = _path_key(path.resolve(strict=False))
            cached = indexed.get(key)
            try:
                stat = path.stat()
                size = int(stat.st_size)
                mtime_ns = int(stat.st_mtime_ns)
            except Exception:
                size = 0
                mtime_ns = 0
            if cached is not None and int(cached[1]) == size and int(cached[2]) == mtime_ns:
                continue
            if self._upsert_index_file(path):
                changed += 1

        touched_roots: set[str] = set()
        for raw in [*stale_paths, *(str(path) for path in disk_files)]:
            root, _recursive = self._root_for_path(raw)
            if root:
                touched_roots.add(root)
        for root in touched_roots:
            try:
                rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=root)
            except Exception:
                pass
        if changed > 0:
            self._mark_resource_index_roots_dirty(touched_roots, reason="folder-diff")
        return changed

    def _refresh_index_view_after_diff(self, previous_filter: tuple[str, object] | None = None) -> None:
        try:
            current_filter = previous_filter or self._current_filter_data()
        except Exception:
            current_filter = ("category", "all")
        self._load_index_sidebars()
        self._populate_categories()
        if isinstance(current_filter, tuple) and len(current_filter) == 2:
            self._set_current_filter((str(current_filter[0]), str(current_filter[1] or "")))
        self._apply_filters()
        self._update_folder_watcher()

    def _update_entry_after_path_change(self, entry: ResourceBrowserEntry, old_path: Path, new_path: Path) -> None:
        old_key = _path_key(old_path)
        new_key = _path_key(new_path)
        new_path_text = str(new_path.resolve(strict=False))
        entry.path = new_path_text
        entry.title = new_path.name
        item = getattr(entry, "item", None)
        if item is not None:
            for attr, value in (("path", new_path_text), ("file_name", new_path.name)):
                try:
                    setattr(item, attr, value)
                except Exception:
                    pass
        if old_key in self.selected_entry_keys:
            self.selected_entry_keys.remove(old_key)
            self.selected_entry_keys.add(new_key)
        self.selected_entry_order = [new_key if key == old_key else key for key in self.selected_entry_order]
        if self.selection_anchor_key == old_key:
            self.selection_anchor_key = new_key
        if old_key in self._tag_metadata:
            self._tag_metadata[new_key] = self._tag_metadata.pop(old_key)
            entry.tags = list(self._tag_metadata.get(new_key, []))
            self._save_tag_metadata()
        if self._index_cache_conn is not None:
            try:
                rb_cache.rename_resource_user_tag_path(self._index_cache_conn, old_path, new_path)
            except Exception:
                pass
        self._move_memory_cache_key(self._thumb_cache, old_key, new_key)
        self._move_memory_cache_key(self._palette_cache, old_key, new_key)

    def _sync_moved_entry_to_index(self, entry: ResourceBrowserEntry, old_path: Path, new_path: Path) -> None:
        if self._index_cache_conn is None:
            return
        old_root = ""
        try:
            record = rb_cache.get_resource_index_item_root(self._index_cache_conn, old_path)
            if record is not None:
                _item, old_root, _recursive = record
        except Exception:
            old_root = ""
        root, recursive = self._root_for_path(new_path)
        try:
            rb_cache.delete_resource_index_paths(self._index_cache_conn, [old_path])
            rb_cache.put_resource_index_items(
                self._index_cache_conn,
                root=root,
                recursive=recursive,
                items=[self._entry_item_dict(entry, new_path)],
                replace_root=False,
            )
            if old_root and _path_key(old_root) != _path_key(root):
                rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=old_root)
            if not old_root or _path_key(old_root) != _path_key(root):
                rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=root)
            self._mark_resource_index_roots_dirty({old_root, root}, reason="file-move")
        except Exception:
            pass

