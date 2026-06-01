from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox

from core.koi_tools import detect_card


def _safe_resolve(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except Exception:
        return path


def _path_contains(parent: Path, child: Path) -> bool:
    try:
        parent_resolved = _safe_resolve(parent)
        child_resolved = _safe_resolve(child)
        return child_resolved == parent_resolved or child_resolved.is_relative_to(parent_resolved)
    except Exception:
        parent_text = str(parent).replace("\\", "/").rstrip("/").lower()
        child_text = str(child).replace("\\", "/").rstrip("/").lower()
        return bool(parent_text) and (child_text == parent_text or child_text.startswith(parent_text + "/"))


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


def update_manage_organize_button_state(self) -> None:
    button = getattr(self, "koi_manage_organize_folder_button", None)
    folder = _manage_folder_text(self)
    is_game_folder = bool(folder and _is_configured_game_folder(self, folder))
    selected_count = 0
    table = getattr(self, "koi_manage_table", None)
    if table is not None:
        selection = table.selectionModel()
        if selection is not None:
            selected_count = len(selection.selectedRows())

    if button is not None:
        enabled = bool(folder and Path(folder).is_dir() and not is_game_folder)
        button.setEnabled(enabled)
        if enabled:
            button.setToolTip("将当前非游戏文件夹整理为 KK/KKS 分类包，只复制不移动源文件")
        else:
            button.setToolTip("整理当前文件夹只对非游戏文件夹可用；选择游戏目录时不可使用")

    import_button = getattr(self, "koi_manage_import_game_button", None)
    if import_button is not None:
        import_button.setEnabled(selected_count > 0 and not is_game_folder)
        if is_game_folder:
            import_button.setToolTip("当前选择的是游戏目录或其子目录，不能重复导入到游戏")
        elif selected_count <= 0:
            import_button.setToolTip("请先在表格中选择要导入到游戏的卡片")
        else:
            import_button.setToolTip("将表格中选中的卡片导入到对应游戏目录")


def _game_from_configured_path(self, raw_path: str | Path) -> str:
    if not raw_path:
        return ""
    path = Path(raw_path)
    for game in ("kks", "kk"):
        for root in _configured_paths_for_game(self, game):
            if _path_contains(root, path):
                return game
    return ""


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


def _set_auto_game_label(self, game: str, source: str = "") -> None:
    """Keep game auto-detection as internal state only; do not show it in the UI."""
    return

def _selected_game(self, path: str = "", folder: str = "") -> str:
    game = ""
    source = ""
    if path:
        game = _game_from_card_marker(path)
        if game:
            source = "卡片标记"
    if not game and path:
        game = _game_from_configured_path(self, path)
        if game:
            source = "配置路径"
    if not game and folder:
        game = _game_from_configured_path(self, folder)
        if game:
            source = "配置路径"
    # 不再在主线程里递归翻文件夹来猜 KK/KKS。
    # 混合文件夹可能同时包含 KK/KKS 卡片，真正的游戏归属由后台扫描时逐卡识别。
    if not game:
        game = str(getattr(self, "koi_manage_current_game", "kk") or "kk")
        source = "默认 KK" if game == "kk" else "上次选择"
    self.koi_manage_current_game = game
    _set_auto_game_label(self, game, source)
    return game


def _paths_for_game(self, game: str) -> tuple[str, str]:
    cfg = getattr(self, "koi_paths", {}) or {}
    return str(cfg.get(f"{game}_mods", "") or ""), str(cfg.get("mod_repository", "") or "")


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


