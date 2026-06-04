from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QFileDialog, QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_tools import (
    configure_zipmod_cache_dir,
    default_cache_path,
    derive_game_paths,
    detect_game_type,
    path_status,
    validate_game_root_pair,
    validate_mod_repository,
)


def setup_settings_page(window):
    self = window
    self.tab_settings.setObjectName("SettingsPage")
    layout = QVBoxLayout(self.tab_settings)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_koi, koi_layout = self.create_card("恋活路径设置", "KoiSharePanel")
    _apply_settings_card_layout(koi_layout)
    koi_hint = QLabel("只需要选择 KK / KKS 游戏根目录，软件会自动推导 Mods、角色卡、坐标卡、场景卡和 BepInEx 目录。特殊目录后续可再做手动覆盖。")
    koi_hint.setObjectName("ToolHintLabel")
    koi_hint.setWordWrap(True)
    koi_layout.addWidget(koi_hint)

    self.koi_kk_root_line = _path_row(self, koi_layout, "KK 游戏根目录", lambda: choose_game_root(self, "kk"), lambda: open_koi_path(self, "kk_root", "KK 游戏根目录"))
    self.koi_kks_root_line = _path_row(self, koi_layout, "KKS 游戏根目录", lambda: choose_game_root(self, "kks"), lambda: open_koi_path(self, "kks_root", "KKS 游戏根目录"))
    self.koi_repo_line = _path_row(self, koi_layout, "Mod 仓库目录", lambda: choose_mod_repository(self), lambda: open_koi_path(self, "mod_repository", "Mod 仓库目录"))

    self.koi_paths_status_label = QLabel("未加载路径设置。")
    self.koi_paths_status_label.setObjectName("ToolDetailLabel")
    self.koi_paths_status_label.setWordWrap(True)
    koi_layout.addWidget(self.koi_paths_status_label)
    layout.addWidget(group_koi)

    group_index, index_layout = self.create_card("Mod 索引缓存", "KoiSharePanel")
    _apply_settings_card_layout(index_layout)
    index_hint = QLabel("Mod 仓库、卡片浏览器、分享包和场景卡工具会共用这里的全局 GUID 索引缓存。更换目录后，需要在 Mod 仓库菜单重新建立一次全局索引。")
    index_hint.setObjectName("ToolHintLabel")
    index_hint.setWordWrap(True)
    index_layout.addWidget(index_hint)
    self.koi_zipmod_index_line = _path_row(self, index_layout, "Mod 索引目录", lambda: choose_zipmod_index_dir(self), lambda: open_zipmod_index_dir(self))
    layout.addWidget(group_index)

    group_resource_cache, resource_cache_layout = self.create_card("资源浏览器缓存", "KoiSharePanel")
    _apply_settings_card_layout(resource_cache_layout)
    resource_cache_hint = QLabel("可把资源浏览器的索引库和缩略图缓存放到固态盘。留空时继续使用所选文件夹下的 .onion_resource_cache。")
    resource_cache_hint.setObjectName("ToolHintLabel")
    resource_cache_hint.setWordWrap(True)
    resource_cache_layout.addWidget(resource_cache_hint)
    self.resource_browser_cache_line = _path_row(
        self,
        resource_cache_layout,
        "缓存目录",
        lambda: choose_resource_browser_cache_dir(self),
        lambda: open_resource_browser_cache_dir(self),
    )
    layout.addWidget(group_resource_cache)

    layout.addStretch(1)
    refresh_koi_path_settings(self)


def _apply_settings_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(7)


def _path_row(self, parent_layout, label_text, choose_callback, open_callback):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(label_text)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(96)
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText("未设置")
    btn_choose = QPushButton("选择")
    btn_choose.setObjectName("SettingsPathButton")
    btn_choose.clicked.connect(choose_callback)
    btn_open = QPushButton("打开")
    btn_open.setObjectName("SettingsPathButton")
    btn_open.clicked.connect(open_callback)
    for button in (btn_choose, btn_open):
        button.setFixedHeight(30)
    row.addWidget(label)
    row.addWidget(line, 1)
    row.addWidget(btn_choose)
    row.addWidget(btn_open)
    parent_layout.addLayout(row)
    return line


def choose_game_root(self, game_key: str):
    title = "选择 KK 游戏根目录" if game_key == "kk" else "选择 KKS 游戏根目录"
    path = QFileDialog.getExistingDirectory(self, title, "")
    if not path:
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    ok, message = validate_game_root_pair(path, game_key, cfg)
    if not ok:
        QMessageBox.warning(self, "路径选择错误", message)
        if hasattr(self, "log"):
            self.log(f"[恋活路径] {game_key.upper()} 根目录无效：{message}")
        return
    self.koi_paths = cfg
    self.koi_paths.update(derive_game_paths(path, game_key))
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[恋活路径] 已设置 {game_key.upper()} 根目录：{path}")


def choose_mod_repository(self):
    path = QFileDialog.getExistingDirectory(self, "选择 Mod 仓库目录", "")
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    ok, message = validate_mod_repository(path, self.koi_paths)
    if not ok:
        QMessageBox.warning(self, "路径选择错误", message)
        if hasattr(self, "log"):
            self.log(f"[恋活路径] Mod 仓库目录无效：{message}")
        return
    self.koi_paths["mod_repository"] = path
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[恋活路径] 已设置 Mod 仓库目录：{path}")


def choose_zipmod_index_dir(self):
    start = str(default_cache_path().parent)
    path = QFileDialog.getExistingDirectory(self, "选择 Mod 索引目录", start)
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    self.koi_paths["zipmod_index_dir"] = path
    configure_zipmod_cache_dir(path)
    self.save_config()
    refresh_koi_path_settings(self)
    try:
        from ui.pages.koi_zipmod_page import auto_load_zipmod_index_on_startup
        auto_load_zipmod_index_on_startup(self, force=True)
    except Exception:
        pass
    if hasattr(self, "log"):
        self.log(f"[恋活路径] 已设置 Mod 索引目录：{path}")


def choose_resource_browser_cache_dir(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    current = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    start = current or str(rb_cache.default_cache_root())
    path = QFileDialog.getExistingDirectory(self, "选择资源浏览器缓存目录", start)
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    self.koi_paths["resource_browser_cache_dir"] = path
    rb_cache.configure_resource_browser_cache_dir(path)
    self.save_config()
    refresh_koi_path_settings(self)
    if hasattr(self, "log"):
        self.log(f"[资源浏览器] 已设置缓存目录：{path}")


def open_koi_path(self, key: str, label: str):
    path = (getattr(self, "koi_paths", {}) or {}).get(key, "")
    if not path:
        return self.open_path_in_explorer("", label)
    return self.open_path_in_explorer(path, label)


def open_zipmod_index_dir(self):
    self.open_path_in_explorer(str(default_cache_path().parent), "Mod 索引目录")


def open_resource_browser_cache_dir(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    path = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    if not path:
        path = str(rb_cache.default_cache_root())
    self.open_path_in_explorer(path, "资源浏览器缓存目录")


def refresh_koi_path_settings(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    if hasattr(self, "koi_kk_root_line"):
        self.koi_kk_root_line.setText(cfg.get("kk_root", ""))
    if hasattr(self, "koi_kks_root_line"):
        self.koi_kks_root_line.setText(cfg.get("kks_root", ""))
    if hasattr(self, "koi_repo_line"):
        self.koi_repo_line.setText(cfg.get("mod_repository", ""))
    if hasattr(self, "koi_zipmod_index_line"):
        self.koi_zipmod_index_line.setText(str(default_cache_path().parent))
    if hasattr(self, "resource_browser_cache_line"):
        self.resource_browser_cache_line.setText(str(cfg.get("resource_browser_cache_dir", "") or ""))

    lines = []
    for game_key, game_label in (("kk", "KK"), ("kks", "KKS")):
        root = cfg.get(f"{game_key}_root", "")
        if root:
            ok, message = validate_game_root_pair(root, game_key, cfg)
            game_status = detect_game_type(root) if ok else message
        else:
            game_status = "未设置"
        lines.append(f"{game_label}：{game_status}")
        for key, label in (
            ("mods", "Mods"),
            ("bepinex", "BepInEx"),
            ("female", "女性角色卡"),
            ("male", "男性角色卡"),
            ("coordinate", "服装卡"),
            ("scene", "场景卡"),
        ):
            full_key = f"{game_key}_{key}"
            path = cfg.get(full_key, "")
            lines.append(f"  - {label}：{path_status(path)} | {path or '未设置'}")
    repo = cfg.get("mod_repository", "")
    if repo:
        ok, message = validate_mod_repository(repo, cfg)
        repo_status = path_status(repo) if ok else message
    else:
        repo_status = path_status(repo)
    lines.append(f"Mod 仓库：{repo_status} | {repo or '未设置'}")
    index_dir = str(default_cache_path().parent)
    lines.append(f"Mod 索引目录：{path_status(index_dir)} | {index_dir}")
    resource_cache_dir = str(cfg.get("resource_browser_cache_dir", "") or "").strip()
    if resource_cache_dir:
        lines.append(f"资源浏览器缓存目录：{path_status(resource_cache_dir)} | {resource_cache_dir}")
    else:
        lines.append("资源浏览器缓存目录：默认 | 所选文件夹下 .onion_resource_cache")
    if hasattr(self, "koi_paths_status_label"):
        self.koi_paths_status_label.setText("\n".join(lines))
    try:
        from ui.pages.koi_card_page import refresh_koi_import_targets
        refresh_koi_import_targets(self)
    except Exception:
        pass
    try:
        from ui.pages.koi_coordinate_page import refresh_coordinate_targets
        refresh_coordinate_targets(self)
    except Exception:
        pass
