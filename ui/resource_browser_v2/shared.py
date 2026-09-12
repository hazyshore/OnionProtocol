# 卡片浏览器 v2 共享 helper：提供选择、路径、标签和旧管理页兼容查询。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from core.koi_loader.batch_tools import BATCH_STATUS_COMPLETE, BATCH_STATUS_MISSING, BATCH_STATUS_NO_DEPENDENCIES

from PySide6.QtWidgets import QComboBox

from core.koi_tools import detect_card


_TYPE_LABELS = {
    "character": tr("card_browser.organize_current_manage_folder.text_5faece5e08"),
    "coordinate": tr("card_browser.organize_current_manage_folder.text_65bef0dc74"),
    "scene": tr("card_browser.organize_current_manage_folder.text_f02fb4430f"),
    "png": "PNG",
    "unknown": tr("batch.label.unknown"),
    "error": tr("batch.label.error"),
}


# 这个函数块负责处理safe解析，供卡片浏览器 v2 调用链复用。
def _safe_resolve(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except Exception:
        return path


# 这个函数块负责处理路径contains，供卡片浏览器 v2 调用链复用。
def _path_contains(parent: Path, child: Path) -> bool:
    try:
        parent_resolved = _safe_resolve(parent)
        child_resolved = _safe_resolve(child)
        return child_resolved == parent_resolved or child_resolved.is_relative_to(parent_resolved)
    except Exception:
        parent_text = str(parent).replace("\\", "/").rstrip("/").lower()
        child_text = str(child).replace("\\", "/").rstrip("/").lower()
        return bool(parent_text) and (child_text == parent_text or child_text.startswith(parent_text + "/"))


# 这个函数块负责处理游戏来源卡片marker，供卡片浏览器 v2 调用链复用。
def _game_from_card_marker(path: str | Path) -> str:
    try:
        info = detect_card(
            Path(path),
            use_optional_kkloader=False,
            compute_sha256=False,
            extract_dependencies=False,
        )
    except Exception:
        return ""
    if info.card_type == "kks_character":
        return "kks"
    if info.card_type in {"kk_character", "kk_character_sp", "kk_character_steam"}:
        return "kk"
    return ""


# 这个函数块负责处理管理页文件夹文本，供卡片浏览器 v2 调用链复用。
def _manage_folder_text(self) -> str:
    widget = getattr(self, "koi_manage_folder_line", None)
    if isinstance(widget, QComboBox):
        return str(widget.currentText() or "").strip()
    if widget is not None and hasattr(widget, "text"):
        try:
            return str(widget.text() or "").strip()
        except RuntimeError:
            return ""
    return ""


# 这个函数块负责设置管理页文件夹文本状态，确保相关控件和缓存同步变化。
def _set_manage_folder_text(self, folder: str) -> None:
    text = str(folder or "")
    widget = getattr(self, "koi_manage_folder_line", None)
    if isinstance(widget, QComboBox):
        try:
            widget.setEditText(text)
            line_edit = widget.lineEdit()
            if line_edit is not None:
                line_edit.setText(text)
        except RuntimeError:
            pass
        return
    if widget is not None and hasattr(widget, "setText"):
        try:
            widget.setText(text)
        except RuntimeError:
            pass


# 这个函数块负责处理配置路径用于游戏，供卡片浏览器 v2 调用链复用。
def _configured_paths_for_game(self, game: str) -> list[Path]:
    cfg = getattr(self, "koi_paths", {}) or {}
    keys = (
        f"{game}_root",
        f"{game}_mods",
        f"{game}_female",
        f"{game}_male",
        f"{game}_coordinate",
        f"{game}_scene",
    )
    paths: list[Path] = []
    for key in keys:
        raw = str(cfg.get(key, "") or "").strip()
        if not raw:
            continue
        p = Path(raw)
        paths.append(p)
        if key.endswith(("_female", "_male")):
            parent = p.parent
            if parent.name.lower() == "chara":
                paths.append(parent)
    return paths


# 这个函数块负责判断配置游戏文件夹条件，给调用方提供布尔决策。
def _is_configured_game_folder(self, raw_path: str | Path) -> bool:
    if not raw_path:
        return False
    path = Path(raw_path)
    cfg = getattr(self, "koi_paths", {}) or {}
    configured: list[Path] = []
    for game in ("kk", "kks"):
        for key in ("root", "mods", "female", "male", "coordinate", "scene"):
            raw = str(cfg.get(f"{game}_{key}", "") or "").strip()
            if raw:
                configured.append(Path(raw))
        root = _game_card_root(self, game)
        if root:
            configured.append(Path(root))
    for root in configured:
        if _path_contains(root, path):
            return True
    return False


# 这个函数块负责更新管理页organize按钮状态状态，避免调用方直接改多个控件。
def update_manage_organize_button_state(self) -> None:
    button = getattr(self, "koi_manage_organize_folder_button", None)
    folder = _manage_folder_text(self)
    is_game_folder = bool(folder and _is_configured_game_folder(self, folder))
    selected_count = len(selected_card_paths(self))

    if button is not None:
        enabled = bool(folder and Path(folder).is_dir() and not is_game_folder)
        button.setEnabled(enabled)
        if enabled:
            button.setToolTip(tr("card_browser.update_manage_organize_button_state.text_caeea778b7"))
        else:
            button.setToolTip(tr("card_browser.update_manage_organize_button_state.text_443335f0c7"))

    import_button = getattr(self, "koi_manage_import_game_button", None)
    if import_button is not None:
        import_button.setEnabled(selected_count > 0 and not is_game_folder)
        if is_game_folder:
            import_button.setToolTip(tr("card_browser.update_manage_organize_button_state.text_b19d73cde7"))
        elif selected_count <= 0:
            import_button.setToolTip(tr("card_browser.update_manage_organize_button_state.text_61a640ff24"))
        else:
            import_button.setToolTip(tr("card_browser.update_manage_organize_button_state.text_cc535c8d54"))


# 这个函数块负责处理游戏来源配置路径，供卡片浏览器 v2 调用链复用。
def _game_from_configured_path(self, raw_path: str | Path) -> str:
    if not raw_path:
        return ""
    path = Path(raw_path)
    for game in ("kks", "kk"):
        for root in _configured_paths_for_game(self, game):
            if _path_contains(root, path):
                return game
    return ""


# 这个函数块负责处理游戏来源文件夹卡片，供卡片浏览器 v2 调用链复用。
def _game_from_folder_cards(folder: str | Path, recursive: bool) -> str:
    """Best-effort folder game guess without sorting the whole tree.

    This helper is deliberately bounded: it stops after sampling a small number
    of PNG files.  It must never become a pre-scan of a mixed folder on the GUI
    thread.
    """
    p = Path(folder)
    if not p.is_dir():
        return ""
    counts = {"kk": 0, "kks": 0}
    try:
        iterator = p.rglob("*.png") if recursive else p.glob("*.png")
        sampled = 0
        for file in iterator:
            if not file.is_file():
                continue
            sampled += 1
            game = _game_from_card_marker(file)
            if game in counts:
                counts[game] += 1
            if sampled >= 32 or counts["kk"] >= 8 or counts["kks"] >= 8:
                break
    except Exception:
        return ""
    if counts["kks"] > counts["kk"]:
        return "kks"
    if counts["kk"] > counts["kks"]:
        return "kk"
    return ""


# 这个函数块负责设置auto游戏标签文本状态，确保相关控件和缓存同步变化。
def _set_auto_game_label(self, game: str, source: str = "") -> None:
    """Keep game auto-detection as internal state only; do not show it in the UI."""
    return

# 这个函数块负责处理已选游戏，供卡片浏览器 v2 调用链复用。
def _selected_game(self, path: str = "", folder: str = "") -> str:
    game = ""
    source = ""
    if path:
        game = _game_from_card_marker(path)
        if game:
            source = tr("card_browser.selected_game.text_5b64b707db")
    if not game and path:
        game = _game_from_configured_path(self, path)
        if game:
            source = tr("card_browser.choose_game_userdata_folder.text_3902cc6a40")
    if not game and folder:
        game = _game_from_configured_path(self, folder)
        if game:
            source = tr("card_browser.choose_game_userdata_folder.text_3902cc6a40")
    # 不再在主线程里递归翻文件夹来猜 KK/KKS。
    # 混合文件夹可能同时包含 KK/KKS 卡片，真正的游戏归属由后台扫描时逐卡识别。
    if not game:
        cfg = getattr(self, "koi_paths", {}) or {}
        current = str(getattr(self, "koi_manage_current_game", "kk") or "kk").strip().lower()
        kk_mods = str(cfg.get("kk_mods", "") or "").strip()
        kks_mods = str(cfg.get("kks_mods", "") or "").strip()
        if current in {"kk", "kks"} and str(cfg.get(f"{current}_mods", "") or "").strip():
            game = current
            source = tr("card_browser.selected_game.text_68ed0e38c1")
        elif kks_mods and not kk_mods:
            game = "kks"
            source = tr("card_browser.selected_game.text_a6ef7c578b")
        elif kk_mods and not kks_mods:
            game = "kk"
            source = tr("card_browser.selected_game.text_2ea89ed7bc")
        else:
            game = current if current in {"kk", "kks"} else "kk"
            source = tr("card_browser.selected_game.text_cb8a239c1a") if game == "kk" else tr("card_browser.selected_game.text_68ed0e38c1")
    self.koi_manage_current_game = game
    _set_auto_game_label(self, game, source)
    return game


# 这个函数块负责处理路径用于游戏，供卡片浏览器 v2 调用链复用。
def _paths_for_game(self, game: str) -> tuple[str, str]:
    cfg = getattr(self, "koi_paths", {}) or {}
    game_key = str(game or "").strip().lower()
    mods = str(cfg.get(f"{game_key}_mods", "") or "").strip()
    # KKS can load KK zipmods.  When only a KKS Mods directory is configured,
    # use it as the compatible target for KK cards as well.
    if game_key == "kk" and not mods:
        mods = str(cfg.get("kks_mods", "") or "").strip()
    return mods, str(cfg.get("mod_repository", "") or "")


# 这个函数块负责处理游戏卡片根目录，供卡片浏览器 v2 调用链复用。
def _game_card_root(self, game: str) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    female = cfg.get(f"{game}_female", "") or ""
    male = cfg.get(f"{game}_male", "") or ""
    for raw in (female, male):
        p = Path(str(raw))
        if p.is_dir():
            parent = p.parent
            if parent.name.lower() == "chara":
                return str(parent)
            return str(p)
    return ""


# 这个函数块负责处理路径match键，供卡片浏览器 v2 调用链复用。
def _path_match_key(path: str | Path) -> str:
    return str(path or "").replace("\\", "/").rstrip("/").lower()


# 这个函数块负责处理type标签文本用于条目，供卡片浏览器 v2 调用链复用。
def _type_label_for_item(item) -> str:
    file_type = str(getattr(item, "file_type", "") or "")
    base = _TYPE_LABELS.get(file_type, file_type or tr("batch.label.unknown"))
    game = str(getattr(item, "game", "") or "").strip().lower()
    if game not in {"kk", "kks"}:
        return base
    prefix = game.upper()
    if file_type == "character":
        return tr("card_browser.type_label_for_item.text_4df17d5be0", value1=prefix)
    if file_type == "coordinate":
        return tr("card_browser.type_label_for_item.text_7adcd34471", value1=prefix)
    if file_type == "scene":
        return tr("card_browser.type_label_for_item.text_941732619b", value1=prefix)
    return base


# 这个函数块负责去重路径集合，保留用户原始顺序并避免重复操作。
def _dedupe_paths(paths: list[str] | tuple[str, ...]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in list(paths or []):
        path = str(raw or "").strip()
        key = _path_match_key(path)
        if path and key not in seen:
            seen.add(key)
            out.append(path)
    return out


# 这个函数块负责处理已选卡片路径，供卡片浏览器 v2 调用链复用。
def selected_card_paths(owner) -> list[str]:
    browser = getattr(owner, "koi_manage_embedded_resource_browser", None)
    if browser is None:
        return []
    try:
        method = getattr(browser, "_selected_action_paths", None)
        if callable(method):
            return _dedupe_paths([str(path or "") for path in method()])
    except RuntimeError:
        return []
    except Exception:
        return []
    return []


# 这个函数块负责处理已选卡片路径，供卡片浏览器 v2 调用链复用。
def selected_card_path(owner) -> str:
    paths = selected_card_paths(owner)
    return paths[-1] if paths else ""


# 这个函数块负责处理batch条目来源dict，供卡片浏览器 v2 调用链复用。
def batch_item_from_dict(raw: dict | None):
    if not isinstance(raw, dict):
        return None
    from dataclasses import fields

    from core.koi_tools import BatchKoiItem

    item_fields = {field.name for field in fields(BatchKoiItem)}
    data = {key: value for key, value in raw.items() if key in item_fields}
    path = str(data.get("path", "") or raw.get("path", "") or "").strip()
    if not path:
        return None
    data["path"] = path
    data["file_name"] = str(data.get("file_name", "") or Path(path).name)
    try:
        return BatchKoiItem(**data)
    except Exception:
        return None


# 这个函数块负责处理find条目按路径，供卡片浏览器 v2 调用链复用。
def find_item_by_path(owner, path: str | Path):
    target = _path_match_key(path)
    if not target:
        return None
    report = getattr(owner, "koi_manage_last_report", None)
    for item in list(getattr(report, "items", []) or []):
        if _path_match_key(getattr(item, "path", "")) == target:
            return item

    context = None
    try:
        from core.koi_loader import resource_browser_cache as rb_cache

        context = rb_cache.connect_resource_index()
        return batch_item_from_dict(rb_cache.get_resource_index_item(context.conn, path))
    except Exception:
        return None
    finally:
        if context is not None:
            try:
                context.conn.close()
            except Exception:
                pass


# 这个函数块负责处理已选条目，供卡片浏览器 v2 调用链复用。
def selected_item(owner):
    path = selected_card_path(owner)
    return find_item_by_path(owner, path) if path else None


# 这个函数块负责同步条目到索引状态，保持浏览器视图和索引缓存一致。
def sync_item_to_index(owner, item, *, previous_path: str | Path | None = None) -> None:
    if item is None or not getattr(item, "path", ""):
        return
    context = None
    try:
        from core.koi_loader import resource_browser_cache as rb_cache

        context = rb_cache.connect_resource_index()
        root = ""
        recursive = True
        old_path = str(previous_path or getattr(item, "path", "") or "")
        root_record = rb_cache.get_resource_index_item_root(context.conn, old_path)
        if root_record is not None:
            _old_item, root, recursive = root_record
        if not root:
            folder = getattr(owner, "koi_manage_folder_line", None)
            root = folder.text().strip() if folder is not None and hasattr(folder, "text") else ""
        if not root:
            root = str(Path(getattr(item, "path", "")).parent)
        if previous_path and _path_match_key(previous_path) != _path_match_key(getattr(item, "path", "")):
            rb_cache.rename_resource_user_tag_path(context.conn, previous_path, getattr(item, "path", ""))
            rb_cache.delete_resource_index_paths(context.conn, [previous_path])
        rb_cache.put_resource_index_items(
            context.conn,
            root=root,
            recursive=recursive,
            items=[item],
            replace_root=False,
        )
        try:
            rb_cache.refresh_resource_index_root_count(context.conn, root=root)
        except Exception:
            pass
        try:
            rb_cache.refresh_resource_index_manifest(root, recursive=recursive, conn=context.conn)
        except Exception:
            pass
    except Exception:
        return
    finally:
        if context is not None:
            try:
                context.conn.close()
            except Exception:
                pass


# 这个函数块负责更新路径依赖counts状态，避免调用方直接改多个控件。
def update_path_dependency_counts(owner, path: str | Path, report) -> None:
    item = find_item_by_path(owner, path)
    if item is None or report is None:
        return
    try:
        item.required_count = len(getattr(report, "required", []) or [])
        item.installed_count = len(getattr(report, "installed", []) or [])
        item.missing_count = len(getattr(report, "missing", []) or [])
        item.available_count = len(getattr(report, "available", []) or [])
        item.not_found_count = len(getattr(report, "not_found", []) or [])
        item.status = BATCH_STATUS_MISSING if item.missing_count else (BATCH_STATUS_COMPLETE if item.required_count else BATCH_STATUS_NO_DEPENDENCIES)
        sync_item_to_index(owner, item)
    except Exception:
        return


# 这个函数块负责处理已选卡片元数据，供卡片浏览器 v2 调用链复用。
def selected_card_metadata(owner, paths: list[str]) -> dict[str, dict[str, object]]:
    metadata: dict[str, dict[str, object]] = {}
    for path in paths:
        item = find_item_by_path(owner, path)
        if item is None:
            continue
        row = {
            "game": str(getattr(item, "game", "") or "").strip().lower(),
            "file_type": str(getattr(item, "file_type", "") or "").strip().lower(),
        }
        path_text = str(Path(path))
        metadata[path_text] = row
        metadata[path_text.lower()] = row
        metadata[Path(path_text).name] = row
    return metadata
