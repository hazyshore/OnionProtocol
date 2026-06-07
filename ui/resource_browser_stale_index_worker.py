from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.card_detector import detect_card
from ui.resource_browser_index_personality import apply_fast_character_personality


class StaleResourceIndexRepairWorker(QObject):
    finished = Signal(object)

    def __init__(self, *, folder: str, recursive: bool) -> None:
        super().__init__()
        self.folder = str(folder or "")
        self.recursive = bool(recursive)

    def _item_for_path(self, path: Path) -> dict | None:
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
            return None
        file_type = {
            "kk_character": "character",
            "kk_character_sp": "character",
            "kk_character_steam": "character",
            "kks_character": "character",
            "clothes": "coordinate",
            "scene": "scene",
        }.get(str(card.card_type or ""), "png")
        game = "kks" if str(card.card_type or "") == "kks_character" else "kk"
        status = "已识别"
        error = ""
        if not bool(card.is_png):
            file_type = "error"
            status = "不是 PNG"
            error = str(card.note or "")
        elif not bool(card.is_card):
            status = "普通 PNG" if str(card.card_label or "") == "普通 PNG" else "未知附加数据"
        if file_type == "png" and status == "普通 PNG":
            return None
        data = {
            "path": str(path.resolve(strict=False)),
            "file_name": path.name,
            "game": game,
            "game_mods_path": "",
            "file_type": file_type,
            "label": str(card.card_label or "未知"),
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
        apply_fast_character_personality(data, path)
        return data

    def _disk_files(self, folder: Path) -> dict[str, tuple[Path, int, int]]:
        iterator = folder.rglob("*.png") if self.recursive else folder.glob("*.png")
        out: dict[str, tuple[Path, int, int]] = {}
        for path in iterator:
            if not path.is_file():
                continue
            if any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts):
                continue
            try:
                stat = path.stat()
            except Exception:
                continue
            key = rb_cache._folder_key(path)
            if key:
                out[key] = (path, int(stat.st_size), int(stat.st_mtime_ns))
        return out

    @Slot()
    def run(self) -> None:
        folder = Path(self.folder)
        result = {
            "folder": self.folder,
            "changed": 0,
            "stale": 0,
            "upserted": 0,
            "total": 0,
            "manifest_written": False,
            "error": "",
        }
        if not folder.is_dir():
            result["error"] = "folder does not exist"
            self.finished.emit(result)
            return
        ctx = None
        try:
            ctx = rb_cache.connect_resource_index()
            root_key = rb_cache._folder_key(folder)
            rows = ctx.conn.execute(
                """
                SELECT path_key, path, file_size, mtime_ns
                FROM resource_index_entries
                WHERE root_key=?
                """,
                (root_key,),
            ).fetchall()
            indexed = {
                str(path_key or ""): (str(path or ""), int(file_size or 0), int(mtime_ns or 0))
                for path_key, path, file_size, mtime_ns in rows
                if str(path_key or "")
            }
            disk = self._disk_files(folder)
            stale_paths = [
                path
                for key, (path, _size, _mtime) in indexed.items()
                if key and key not in disk
            ]
            changed_paths: list[Path] = []
            for key, (path, size, mtime_ns) in disk.items():
                cached = indexed.get(key)
                if cached is None or int(cached[1]) != size or int(cached[2]) != mtime_ns:
                    changed_paths.append(path)

            delete_paths = [*stale_paths, *(str(path) for path in changed_paths if rb_cache._folder_key(path) in indexed)]
            if delete_paths:
                rb_cache.delete_resource_index_paths(ctx.conn, delete_paths)

            items = []
            for path in changed_paths:
                item = self._item_for_path(path)
                if item is not None:
                    items.append(item)
                if len(items) >= 200:
                    rb_cache.put_resource_index_items(
                        ctx.conn,
                        root=folder,
                        recursive=self.recursive,
                        items=items,
                        replace_root=False,
                    )
                    result["upserted"] += len(items)
                    items = []
            if items:
                rb_cache.put_resource_index_items(
                    ctx.conn,
                    root=folder,
                    recursive=self.recursive,
                    items=items,
                    replace_root=False,
                )
                result["upserted"] += len(items)

            total = rb_cache.refresh_resource_index_root_count(ctx.conn, root=folder)
            signature = rb_cache.resource_index_signature(folder, recursive=self.recursive)
            if total > 0 and signature:
                rb_cache.write_resource_index_manifest(
                    folder,
                    recursive=self.recursive,
                    signature=signature,
                    index_count=total,
                )
                result["manifest_written"] = True
            result["stale"] = len(stale_paths)
            result["changed"] = len(stale_paths) + len(changed_paths)
            result["total"] = total
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            if ctx is not None:
                try:
                    ctx.conn.close()
                except Exception:
                    pass
        self.finished.emit(result)
