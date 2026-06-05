from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QApplication,
    QVBoxLayout,
    QComboBox,
    QScrollArea,
    QWidget,
    QFrame,
)

from core.koi_tools import (
    unitypy_status,
    parse_character_card_ids,
    resolve_character_card_resources,
    character_resource_report_to_text,
    save_character_resource_report,
    locate_character_base_assets,
    precise_bundle_locate_report_to_text,
    save_precise_bundle_locate_report,
    precise_asset_export_report_to_text,
    save_precise_asset_export_report,
    character_preview_report_to_text,
    save_character_preview_report,
    character_preview_assembly_report_to_text,
    save_character_preview_assembly_report,
)
from core.koi_preview_engine import (
    KoiPreviewContext,
    assemble_preview_scene as engine_assemble_preview_scene,
    build_preview_manifest,
    default_output_dir as engine_default_output_dir,
    export_precise_assets as engine_export_precise_assets,
    run_one_click_preview,
)
from core.koi_preview_engine.context import (
    default_chara_asset_index_path,
    default_characustom_index_path,
)
from core.koi_preview_engine.data import choose_preview_coordinate_index

from core.koi_loader.precise_chara_index import (
    build_precise_card_asset_report,
    precise_card_asset_report_to_text,
)
from ui.preview_dock_editor import get_or_create_preview_dock_editor_window


def _compact_action_button(text: str, callback=None, primary: bool = False) -> QPushButton:
    button = QPushButton(text)
    if primary:
        button.setObjectName("PrimaryActionButton")
    button.setFixedHeight(32)
    button.setMinimumWidth(112)
    button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    if callback is not None:
        button.clicked.connect(callback)
    return button


def _add_button_grid(parent_layout, buttons, columns: int = 4):
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(6)
    for index, button in enumerate(buttons):
        row = index // columns
        col = index % columns
        grid.addWidget(button, row, col)
    parent_layout.addLayout(grid)


def setup_koi_model_page(window):
    self = window

    # 模型预览页内容远多于其它页面，只给这一页单独启用纵向滚动。
    # 其它页面继续保持当前固定/缩放布局，避免全局变成长卷轴。
    outer_layout = QVBoxLayout(self.tab_koi_model)
    outer_layout.setContentsMargins(0, 0, 0, 0)
    outer_layout.setSpacing(0)

    self.koi_model_scroll_area = QScrollArea()
    self.koi_model_scroll_area.setObjectName("KoiModelScrollArea")
    self.koi_model_scroll_area.setWidgetResizable(True)
    self.koi_model_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
    self.koi_model_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    self.koi_model_scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    self.koi_model_scroll_content = QWidget()
    self.koi_model_scroll_content.setObjectName("KoiModelScrollContent")
    layout = QVBoxLayout(self.koi_model_scroll_content)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_precise, precise_layout = self.create_card("角色卡真实 ID / ChaListData 映射验证")
    group_precise.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    precise_hint = QLabel(
        "修正版主线：先验证角色卡 Custom / Coordinate 是否能读出真实发型、服装、鞋袜 ID，再用 ChaListData 查 MainAB / MainData。这里不会自动导出 Mesh，也不会启动 3D 预览，避免展示层把底层问题盖住。"
    )
    precise_hint.setObjectName("ToolHintLabel")
    precise_hint.setWordWrap(True)
    precise_layout.addWidget(precise_hint)

    mapping_row = QHBoxLayout()
    self.koi_model_link_game_combo = QComboBox()
    self.koi_model_link_game_combo.setFixedHeight(32)
    self.koi_model_link_game_combo.addItem("KK", "kk")
    self.koi_model_link_game_combo.addItem("KKS", "kks")
    btn_mapping_verify = _compact_action_button("验证 ID 映射", lambda: build_precise_resource_report(self), primary=True)
    btn_mapping_verify.setMinimumWidth(180)
    btn_mapping_verify.setFixedHeight(40)
    mapping_row.addWidget(QLabel("游戏："))
    mapping_row.addWidget(self.koi_model_link_game_combo)
    mapping_row.addWidget(_compact_action_button("选择角色卡", lambda: select_link_card(self), primary=True))
    mapping_row.addWidget(btn_mapping_verify)
    mapping_row.addWidget(_compact_action_button("选择 ChaListData", lambda: select_chalist_source(self)))
    mapping_row.addWidget(_compact_action_button("导出映射报告", lambda: export_precise_resource_report(self)))
    mapping_row.addStretch(1)
    precise_layout.addLayout(mapping_row)

    self.koi_model_card_path_label = QLabel("未选择角色卡。")
    self.koi_model_card_path_label.setObjectName("ToolHintLabel")
    self.koi_model_card_path_label.setWordWrap(True)
    precise_layout.addWidget(self.koi_model_card_path_label)

    precise_debug_buttons = [
        _compact_action_button("解析角色真实 ID", lambda: parse_real_card_ids(self)),
        _compact_action_button("本体索引命中报告", lambda: build_precise_card_asset_hit_report(self)),
        _compact_action_button("定位本体对象", lambda: locate_precise_bundle_objects(self)),
        _compact_action_button("导出真实部件", lambda: export_precise_base_preview_assets(self)),
        _compact_action_button("实验性一键预览", lambda: build_precise_one_click_preview(self)),
        _compact_action_button("装配预览场景", lambda: assemble_precise_preview_scene(self)),
        _compact_action_button("导出对象定位报告", lambda: export_precise_bundle_report(self)),
        _compact_action_button("导出部件报告", lambda: export_precise_asset_export_report(self)),
        _compact_action_button("导出预览清单", lambda: export_precise_preview_manifest(self)),
        _compact_action_button("导出装配报告", lambda: export_precise_assembly_manifest(self)),
    ]
    _add_button_grid(precise_layout, precise_debug_buttons, columns=4)
    self.koi_model_chalist_label = QLabel("ChaListData：优先使用游戏根目录下的 abdata/list/characustom，也可手动选择 TextAsset.zip / .bytes。")
    self.koi_model_chalist_label.setObjectName("ToolHintLabel")
    self.koi_model_chalist_label.setWordWrap(True)
    precise_layout.addWidget(self.koi_model_chalist_label)
    self.koi_model_precise_label = QLabel("?????????????????????? hair/clothes/accessory ? MainAB/MainData ????? 3D ???")
    self.koi_model_precise_label.setObjectName("ToolHintLabel")
    self.koi_model_precise_label.setWordWrap(True)
    precise_layout.addWidget(self.koi_model_precise_label)
    layout.addWidget(group_precise)

    group_enhanced, enhanced_layout = self.create_card("独立 PyVistaQt 增强 3D 预览窗口（VTK / OBJ / GLB）")
    group_enhanced.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    group_enhanced.setMinimumHeight(130)
    enhanced_hint = QLabel(
        "增强 3D 预览不再嵌入主窗口卡片，而是弹出独立普通窗口。这样可以避开主窗口无边框、透明背景和整体缩放对 VTK/OpenGL 画布的影响。"
    )
    enhanced_hint.setObjectName("ToolHintLabel")
    enhanced_hint.setWordWrap(True)
    enhanced_layout.addWidget(enhanced_hint)
    self.koi_enhanced_preview_window = None
    enhanced_buttons = [
        _compact_action_button("保存截图", lambda: save_enhanced_view_screenshot(self)),
        _compact_action_button("重置视角", lambda: reset_enhanced_view(self)),
    ]
    _add_button_grid(enhanced_layout, enhanced_buttons, columns=2)
    self.koi_enhanced_viewer_label = QLabel("独立增强预览：未打开。点击“实验性一键预览”后会弹出单独窗口。")
    self.koi_enhanced_viewer_label.setObjectName("ToolHintLabel")
    self.koi_enhanced_viewer_label.setWordWrap(True)
    enhanced_layout.addWidget(self.koi_enhanced_viewer_label)
    layout.addWidget(group_enhanced)

    group_result, result_layout = self.create_card("资源读取 / 导出结果")
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    group_result.setMinimumHeight(260)
    self.koi_model_result = QTextEdit()
    self.koi_model_result.setReadOnly(True)
    self.koi_model_result.setMinimumHeight(180)
    self.koi_model_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_model_result.setPlaceholderText("读取结果会显示在这里。")
    result_layout.addWidget(self.koi_model_result)
    layout.addWidget(group_result, 1)
    layout.addStretch(1)

    self.koi_model_scroll_area.setWidget(self.koi_model_scroll_content)
    outer_layout.addWidget(self.koi_model_scroll_area, 1)


def _unity_status_text() -> str:
    available, message = unitypy_status()
    if available:
        return "UnityPy 状态：可用，可以读取 AssetBundle 内部对象，并导出贴图/Sprite 缓存或 Mesh OBJ。"
    return f"UnityPy 状态：不可用。{message}。深度读取与导出需要该可选依赖。"


def _clear_precise_pipeline_cache(self):
    for name in (
        "koi_model_parsed_real_ids",
        "koi_model_precise_report",
        "koi_model_precise_asset_hit_report",
        "koi_model_precise_bundle_report",
        "koi_model_precise_asset_export_report",
        "koi_model_precise_preview_report",
        "koi_model_precise_assembly_report",
    ):
        if hasattr(self, name):
            try:
                delattr(self, name)
            except Exception:
                pass


def _one_click_status(self, text: str):
    if hasattr(self, "koi_model_precise_label"):
        self.koi_model_precise_label.setText(text)
    if hasattr(self, "log"):
        self.log(f"[模型预览] {text}")
    try:
        QApplication.processEvents()
    except Exception:
        pass


def _select_best_game_for_one_click(self) -> str:
    game = _selected_link_game(self)
    if _selected_game_root(self, game):
        return game
    cfg = getattr(self, "koi_paths", {}) or {}
    combo = getattr(self, "koi_model_link_game_combo", None)
    for candidate in ("kk", "kks"):
        root = str(cfg.get(f"{candidate}_root", "") or "")
        if root and Path(root).exists():
            if combo is not None:
                index = combo.findData(candidate)
                if index >= 0:
                    combo.setCurrentIndex(index)
            return candidate
    return game


def _ensure_one_click_card_path(self) -> str:
    path = getattr(self, "koi_model_link_card_path", "")
    if path and Path(path).is_file():
        return path
    path, _ = QFileDialog.getOpenFileName(
        self,
        "选择角色卡后验证 ID 映射",
        "",
        "KK/KKS 角色卡 PNG (*.png);;所有文件 (*.*)",
    )
    if not path:
        return ""
    self.koi_model_link_card_path = path
    _clear_precise_pipeline_cache(self)
    if hasattr(self, "koi_model_card_path_label"):
        self.koi_model_card_path_label.setText(path)
    if hasattr(self, "log"):
        self.log(f"[模型预览] 已选择角色卡：{path}")
    return path


def _ensure_one_click_game_root(self, game: str) -> str:
    root = _selected_game_root(self, game)
    if root and Path(root).exists():
        return root
    directory = QFileDialog.getExistingDirectory(
        self,
        f"选择 {_link_game_label(game)} 游戏根目录（包含 abdata 的那一级）",
        root or "",
    )
    if not directory:
        return ""
    game_root = Path(directory)
    if not (game_root / "abdata").exists():
        reply = QMessageBox.question(
            self,
            "游戏根目录可能不正确",
            f"这个目录下没有找到 abdata：\n{directory}\n\n仍然继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return ""
    cfg = getattr(self, "koi_paths", {}) or {}
    if isinstance(cfg, dict):
        cfg[f"{game}_root"] = directory
        self.koi_paths = cfg
    return directory


def _ensure_one_click_chalist_source(self, game: str, game_root: str) -> str:
    source = getattr(self, "koi_model_chalist_source", "")
    if source and Path(source).exists():
        return source
    default_source = Path(game_root) / "abdata" / "list" / "characustom"
    if default_source.exists():
        self.koi_model_chalist_source = str(default_source)
        if hasattr(self, "koi_model_chalist_label"):
            self.koi_model_chalist_label.setText(f"ChaListData：{default_source}")
        return str(default_source)
    path, _ = QFileDialog.getOpenFileName(
        self,
        "未找到 abdata/list/characustom，请选择 TextAsset.zip 或 ChaListData .bytes",
        game_root or "",
        "ChaListData / TextAsset (*.zip *.bytes *.dat *.txt);;所有文件 (*.*)",
    )
    if not path:
        directory = QFileDialog.getExistingDirectory(self, "或选择 abdata/list/characustom 目录", game_root or "")
        if not directory:
            return ""
        path = directory
    self.koi_model_chalist_source = path
    if hasattr(self, "koi_model_chalist_label"):
        self.koi_model_chalist_label.setText(f"ChaListData：{path}")
    return path


def _ensure_one_click_inputs(self):
    card_path = _ensure_one_click_card_path(self)
    if not card_path:
        return None
    game = _select_best_game_for_one_click(self)
    game_root = _ensure_one_click_game_root(self, game)
    if not game_root:
        return None
    characustom_index = _default_precise_characustom_index_path()
    chara_asset_index = _default_precise_chara_asset_index_path()
    if not characustom_index.exists():
        QMessageBox.information(self, "提示", f"一键预览需要 characustom 索引：\n{characustom_index}")
        return None
    if not chara_asset_index.exists():
        QMessageBox.information(self, "提示", f"一键预览需要 chara asset 索引：\n{chara_asset_index}")
        return None
    return card_path, game, game_root


def select_link_card(self):
    path, _ = QFileDialog.getOpenFileName(
        self,
        "选择 KK/KKS 角色卡或坐标卡",
        "",
        "PNG 卡片 (*.png);;所有文件 (*.*)",
    )
    if not path:
        return
    self.koi_model_link_card_path = path
    _clear_precise_pipeline_cache(self)
    if hasattr(self, "koi_model_card_path_label"):
        self.koi_model_card_path_label.setText(path)
    if hasattr(self, "log"):
        self.log(f"[模型预览] 已选择卡片用于关联资源：{path}")


def _selected_link_game(self) -> str:
    combo = getattr(self, "koi_model_link_game_combo", None)
    if combo is None:
        return "kk"
    data = combo.currentData()
    return str(data or "kk")


def _link_game_label(game: str) -> str:
    return "KKS" if str(game).lower() == "kks" else "KK"


def _default_chalist_source(self, game: str) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    root = cfg.get(f"{game}_root", "")
    if not root:
        return ""
    path = Path(root) / "abdata" / "list" / "characustom"
    return str(path) if path.exists() else ""


def select_chalist_source(self):
    path, _ = QFileDialog.getOpenFileName(
        self,
        "选择 TextAsset.zip 或 ChaListData .bytes",
        "",
        "ChaListData / TextAsset (*.zip *.bytes *.dat *.txt);;所有文件 (*.*)",
    )
    if not path:
        directory = QFileDialog.getExistingDirectory(self, "或选择 abdata/list/characustom 目录", "")
        if not directory:
            return
        path = directory
    self.koi_model_chalist_source = path
    if hasattr(self, "koi_model_chalist_label"):
        self.koi_model_chalist_label.setText(f"ChaListData：{path}")
    if hasattr(self, "log"):
        self.log(f"[模型预览] 已选择 ChaListData 来源：{path}")


def parse_real_card_ids(self):
    path = getattr(self, "koi_model_link_card_path", "")
    if not path:
        QMessageBox.information(self, "提示", "请先选择一张角色卡。")
        return
    try:
        parsed = parse_character_card_ids(path, game=_selected_link_game(self))
        self.koi_model_parsed_real_ids = parsed
        hair = parsed.custom.hair.part_ids
        coord = parsed.coordinate.sets[0] if parsed.coordinate.sets else None
        clothes = coord.clothes_part_ids if coord else []
        lines = [
            "# 角色卡真实 ID 解析",
            "",
            f"角色卡：{path}",
            f"游戏类型：{parsed.profile_title} ({parsed.profile_key})",
            f"Header：{parsed.header}",
            f"Version：{parsed.version}",
            "",
            "## Custom / Hair",
            "hair parts：" + (", ".join(str(v) for v in hair) if hair else "未识别"),
            "",
            "## Coordinate 0 / Clothes",
            "clothes parts：" + (", ".join(str(v) for v in clothes) if clothes else "未识别"),
        ]
        if coord and coord.sub_part_ids:
            lines.append("subPartsId：" + ", ".join(str(v) for v in coord.sub_part_ids))
        warnings = list(parsed.warnings) + list(parsed.custom.warnings) + list(parsed.custom.hair.warnings)
        if parsed.coordinate.warnings:
            warnings.extend(parsed.coordinate.warnings)
        if coord:
            warnings.extend(coord.warnings)
        if warnings:
            lines.extend(["", "## 警告"])
            lines.extend(f"- {item}" for item in warnings)
        self.koi_model_result.setPlainText("\n".join(lines))
        if hasattr(self, "koi_model_precise_label"):
            self.koi_model_precise_label.setText(f"已解析真实 ID：Hair {hair or '未识别'} / Clothes {clothes or '未识别'}")
        if hasattr(self, "log"):
            self.log(f"[模型预览] 角色卡真实 ID 解析完成：Hair {hair or '未识别'}")
    except Exception as exc:
        QMessageBox.warning(self, "真实 ID 解析失败", f"无法解析角色卡 Custom / Coordinate：\n{exc}")


def _selected_or_default_chalist_source(self) -> str:
    source = getattr(self, "koi_model_chalist_source", "")
    if source:
        return source
    return _default_chalist_source(self, _selected_link_game(self))


def _default_precise_characustom_index_path() -> Path:
    return default_characustom_index_path(Path.cwd())


def _default_precise_chara_asset_index_path() -> Path:
    return default_chara_asset_index_path(Path.cwd())


def build_precise_card_asset_hit_report(self):
    path = getattr(self, "koi_model_link_card_path", "")
    if not path:
        QMessageBox.information(self, "提示", "请先选择一张角色卡。")
        return
    characustom_index = _default_precise_characustom_index_path()
    chara_asset_index = _default_precise_chara_asset_index_path()
    if not characustom_index.exists():
        QMessageBox.information(self, "提示", f"未找到 characustom 索引：\n{characustom_index}")
        return
    if not chara_asset_index.exists():
        QMessageBox.information(self, "提示", f"未找到 chara asset 索引：\n{chara_asset_index}")
        return
    try:
        game = _selected_link_game(self)
        game_root = _selected_game_root(self, game) or ""
        context = _preview_context(path, game, game_root)
        report = build_precise_card_asset_report(
            path,
            characustom_index,
            chara_asset_index,
            game=game,
            coordinate_index=choose_preview_coordinate_index(context),
            mods_root=context.mods_root,
        )
        self.koi_model_precise_asset_hit_report = report
        self.koi_model_result.setPlainText(precise_card_asset_report_to_text(report))
        if hasattr(self, "koi_model_precise_label"):
            self.koi_model_precise_label.setText(
                f"本体索引命中：resolved={report.resolved_count}，missing={report.missing_count}，Mesh={report.mesh_count}"
            )
        if hasattr(self, "log"):
            self.log(
                f"[模型预览] 本体索引命中报告完成：resolved={report.resolved_count}，missing={report.missing_count}，Mesh={report.mesh_count}"
            )
    except Exception as exc:
        QMessageBox.warning(self, "本体索引命中失败", f"无法生成本体索引命中报告：\n{exc}")


def build_precise_resource_report(self):
    path = getattr(self, "koi_model_link_card_path", "")
    if not path:
        QMessageBox.information(self, "提示", "请先选择一张角色卡。")
        return
    source = _selected_or_default_chalist_source(self)
    if not source:
        QMessageBox.information(self, "提示", "请先选择 TextAsset.zip / .bytes / characustom 目录，或在设置里配置 KK/KKS 根目录。")
        return
    try:
        game = _selected_link_game(self)
        game_root = _selected_game_root(self, game) or ""
        coordinate_index = choose_preview_coordinate_index(_preview_context(path, game, game_root))
        report = resolve_character_card_resources(path, source, game=game, coordinate_index=coordinate_index)
        self.koi_model_precise_report = report
        text = character_resource_report_to_text(report)
        self.koi_model_result.setPlainText(text)
        if hasattr(self, "koi_model_precise_label"):
            self.koi_model_precise_label.setText(f"精准映射完成：resolved={report.resolved_count}，missing/dummy={report.missing_count}")
        if hasattr(self, "koi_model_chalist_label"):
            self.koi_model_chalist_label.setText(f"ChaListData：{source}")
        if hasattr(self, "log"):
            self.log(f"[模型预览] 精准资源映射完成：resolved={report.resolved_count}，missing/dummy={report.missing_count}")
    except Exception as exc:
        QMessageBox.warning(self, "精准资源映射失败", f"无法生成角色资源映射报告：\n{exc}")


def export_precise_resource_report(self):
    report = getattr(self, "koi_model_precise_report", None)
    if report is None:
        QMessageBox.information(self, "提示", "请先生成精准映射报告。")
        return
    path, _ = QFileDialog.getSaveFileName(
        self,
        "导出精准资源映射报告",
        "koi_precise_resource_report.md",
        "Markdown (*.md);;JSON (*.json);;所有文件 (*.*)",
    )
    if not path:
        return
    try:
        save_character_resource_report(report, path)
        if hasattr(self, "log"):
            self.log(f"[模型预览] 已导出精准资源映射报告：{path}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", f"无法导出精准资源映射报告：\n{exc}")


def _selected_game_root(self, game: str) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    return str(cfg.get(f"{game}_root", "") or "")


def locate_precise_bundle_objects(self):
    report = getattr(self, "koi_model_precise_report", None)
    if report is None:
        # 让按钮更像“一步到位”：没有映射报告时先自动生成。
        build_precise_resource_report(self)
        report = getattr(self, "koi_model_precise_report", None)
        if report is None:
            return
    game = _selected_link_game(self)
    game_root = _selected_game_root(self, game)
    if not game_root:
        QMessageBox.information(self, "提示", "请先在设置里配置 KK/KKS 游戏根目录，或先在设置页选择游戏根目录。")
        return
    try:
        bundle_report = locate_character_base_assets(report, game_root, game=game)
        self.koi_model_precise_bundle_report = bundle_report
        text = precise_bundle_locate_report_to_text(bundle_report)
        self.koi_model_result.setPlainText(text)
        if hasattr(self, "koi_model_precise_label"):
            self.koi_model_precise_label.setText(
                f"本体对象定位完成：bundles={bundle_report.bundle_found_count}，read={bundle_report.bundle_read_count}，exact={bundle_report.exact_match_count}，related={bundle_report.related_object_count}"
            )
        if hasattr(self, "log"):
            self.log(
                f"[模型预览] 本体对象定位完成：bundles={bundle_report.bundle_found_count}，read={bundle_report.bundle_read_count}，exact={bundle_report.exact_match_count}"
            )
    except Exception as exc:
        QMessageBox.warning(self, "本体对象定位失败", f"无法按 MainAB / MainData 定位 AssetBundle 对象：\n{exc}")


def export_precise_bundle_report(self):
    report = getattr(self, "koi_model_precise_bundle_report", None)
    if report is None:
        QMessageBox.information(self, "提示", "请先点击“定位本体对象”生成报告。")
        return
    path, _ = QFileDialog.getSaveFileName(
        self,
        "导出本体对象定位报告",
        "koi_precise_bundle_object_report.md",
        "Markdown (*.md);;JSON (*.json);;所有文件 (*.*)",
    )
    if not path:
        return
    try:
        save_precise_bundle_locate_report(report, path)
        if hasattr(self, "log"):
            self.log(f"[模型预览] 已导出本体对象定位报告：{path}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", f"无法导出本体对象定位报告：\n{exc}")




def _default_precise_asset_export_dir(self) -> Path:
    card_path = getattr(self, "koi_model_link_card_path", "")
    return engine_default_output_dir(card_path)


def _preview_context(
    card_path: str | Path,
    game: str,
    game_root: str | Path,
    *,
    output_dir: str | Path | None = None,
) -> KoiPreviewContext:
    return KoiPreviewContext(
        card_path=Path(card_path),
        game=game,
        game_root=Path(game_root),
        output_dir=Path(output_dir) if output_dir else None,
        project_root=Path.cwd(),
        status=None,
    )


def export_precise_base_preview_assets(self):
    report = getattr(self, "koi_model_precise_asset_hit_report", None)
    if report is None:
        build_precise_card_asset_hit_report(self)
        report = getattr(self, "koi_model_precise_asset_hit_report", None)
        if report is None:
            return
    game = _selected_link_game(self)
    game_root = _selected_game_root(self, game)
    if not game_root:
        QMessageBox.information(self, "提示", "请先在设置里配置 KK/KKS 游戏根目录。")
        return
    default_dir = getattr(self, "koi_model_precise_export_dir", "") or str(_default_precise_asset_export_dir(self))
    directory = QFileDialog.getExistingDirectory(self, "选择真实部件导出目录", default_dir)
    if not directory:
        return
    try:
        bundle_report = getattr(self, "koi_model_precise_bundle_report", None)
        context = _preview_context(
            getattr(self, "koi_model_link_card_path", ""),
            game,
            game_root,
            output_dir=directory,
        )
        export_report = engine_export_precise_assets(
            context,
            report,
            locate_report=bundle_report,
            max_meshes_per_target=8,
            max_textures_per_target=12,
            max_materials_per_target=8,
        )
        self.koi_model_precise_asset_export_report = export_report
        self.koi_model_precise_export_dir = str(directory)
        self.koi_model_result.setPlainText(precise_asset_export_report_to_text(export_report))
        if hasattr(self, "koi_model_precise_label"):
            self.koi_model_precise_label.setText(
                f"真实部件导出完成：Mesh={export_report.exported_mesh_count}，Texture={export_report.exported_texture_count}，失败={export_report.failed_count}"
            )
        if hasattr(self, "log"):
            self.log(
                f"[模型预览] 真实部件导出完成：Mesh {export_report.exported_mesh_count}，Texture {export_report.exported_texture_count}，目录：{directory}"
            )
    except Exception as exc:
        QMessageBox.warning(self, "真实部件导出失败", f"无法按 MainAB / MainData 导出真实部件：\n{exc}")


def build_precise_one_click_preview(self):
    """One user action: card -> precise resources -> export -> assemble -> 3D preview."""
    inputs = _ensure_one_click_inputs(self)
    if inputs is None:
        return
    card_path, game, game_root = inputs
    directory = str(_default_precise_asset_export_dir(self))
    try:
        context = _preview_context(card_path, game, game_root, output_dir=directory)
        context.status = lambda text: _one_click_status(self, text)
        result = run_one_click_preview(context)
        report = result.asset_report
        export_report = result.export_report
        preview_report = result.preview_report
        assembly_report = result.assembly_report

        self.koi_model_precise_asset_export_report = export_report
        self.koi_model_precise_asset_hit_report = report
        self.koi_model_precise_preview_report = preview_report
        self.koi_model_precise_assembly_report = assembly_report
        self.koi_model_precise_export_dir = str(directory)
        self.koi_model_result.setPlainText(character_preview_assembly_report_to_text(assembly_report))

        load_paths = result.visible_obj_paths
        if load_paths:
            load_paths = load_paths[:96]
            enhanced_note = ""
            stats = result.stats
            mesh_count = stats.mesh_count
            vertex_count = stats.vertex_count
            triangle_count = stats.triangle_count
            try:
                win = _enhanced_preview_window(self)
                scene = win.load_obj_paths(load_paths, title=f"OnionKoi 一键预览 - {Path(card_path).stem}")
                mesh_count = scene.mesh_count
                vertex_count = scene.vertex_count
                triangle_count = scene.triangle_count
                self.koi_enhanced_viewer_label.setText(
                    f"增强预览已加载一键模型：Mesh {scene.mesh_count} | 顶点 {scene.vertex_count} | 三角面 {scene.triangle_count}。"
                )
                enhanced_note = "，增强 3D 窗口已打开"
            except Exception as enhanced_exc:
                enhanced_note = f"，增强 3D 窗口未打开：{enhanced_exc}"

            _one_click_status(
                self,
                f"一键模型预览完成：visible={assembly_report.visible_count}，Mesh={mesh_count}，顶点={vertex_count}，三角面={triangle_count}，目录={assembly_report.assembly_dir}{enhanced_note}",
            )
        else:
            _one_click_status(
                self,
                f"一键模型预览未生成可加载 OBJ：resolved={report.resolved_count}，exported_mesh={export_report.exported_mesh_count}，failed={export_report.failed_count}",
            )
            QMessageBox.information(self, "一键模型预览", "流程已跑完，但没有生成可加载的 OBJ。请查看右侧报告中的失败项。")
        if hasattr(self, "log"):
            self.log(f"[模型预览] 一键模型预览流程结束，缓存目录：{directory}")
    except Exception as exc:
        QMessageBox.warning(self, "一键模型预览失败", f"无法完成一键模型预览：\n{exc}")



def assemble_precise_preview_scene(self):
    """Normalize an existing precise preview manifest and load the assembled OBJ scene."""
    preview_report = getattr(self, "koi_model_precise_preview_report", None)
    if preview_report is None:
        export_report = getattr(self, "koi_model_precise_asset_export_report", None)
        if export_report is None:
            QMessageBox.information(self, "提示", "请先点击“导出真实部件”，或选择一个已生成的真实部件导出目录。")
            return
        directory = getattr(self, "koi_model_precise_export_dir", "") or str(_default_precise_asset_export_dir(self))
        try:
            context = _preview_context(
                getattr(self, "koi_model_link_card_path", "") or Path(directory).name,
                _selected_link_game(self),
                _selected_game_root(self, _selected_link_game(self)) or Path.cwd(),
                output_dir=directory,
            )
            preview_report = build_preview_manifest(context, export_report)
            self.koi_model_precise_preview_report = preview_report
        except Exception as exc:
            QMessageBox.warning(self, "装配失败", f"无法先生成预览清单：\n{exc}")
            return
    try:
        context = _preview_context(
            getattr(self, "koi_model_link_card_path", "") or Path(preview_report.preview_dir).name,
            _selected_link_game(self),
            _selected_game_root(self, _selected_link_game(self)) or Path.cwd(),
            output_dir=Path(preview_report.preview_dir).parent,
        )
        assembly_report = engine_assemble_preview_scene(context, preview_report)
        self.koi_model_precise_assembly_report = assembly_report
        self.koi_model_result.setPlainText(character_preview_assembly_report_to_text(assembly_report))
        load_paths = [Path(p) for p in (assembly_report.visible_obj_paths or assembly_report.obj_paths) if p and Path(p).exists()]
        if load_paths:
            try:
                win = _enhanced_preview_window(self)
                scene = win.load_obj_paths(load_paths[:96], title="OnionKoi 装配预览")
                self.koi_enhanced_viewer_label.setText(
                    f"增强预览已加载装配结果：Mesh {scene.mesh_count} | 顶点 {scene.vertex_count} | 三角面 {scene.triangle_count}。"
                )
            except Exception as enhanced_exc:
                self.koi_enhanced_viewer_label.setText(f"增强 3D 窗口未打开：{enhanced_exc}")
        if hasattr(self, "koi_model_precise_label"):
            self.koi_model_precise_label.setText(
                f"装配预览完成：assembled={assembly_report.assembled_count}，visible={assembly_report.visible_count}，目录={assembly_report.assembly_dir}"
            )
        if hasattr(self, "log"):
            self.log(f"[模型预览] 装配预览场景完成：{assembly_report.assembly_dir}")
    except Exception as exc:
        QMessageBox.warning(self, "装配失败", f"无法生成角色卡装配预览场景：\n{exc}")


def export_precise_assembly_manifest(self):
    report = getattr(self, "koi_model_precise_assembly_report", None)
    if report is None:
        QMessageBox.information(self, "提示", "请先点击“一键真实预览”或“装配预览场景”。")
        return
    path, _ = QFileDialog.getSaveFileName(
        self,
        "导出真实装配预览报告",
        "koi_precise_character_assembly_manifest.md",
        "Markdown (*.md);;JSON (*.json);;所有文件 (*.*)",
    )
    if not path:
        return
    try:
        save_character_preview_assembly_report(report, path)
        if hasattr(self, "log"):
            self.log(f"[模型预览] 已导出真实装配预览报告：{path}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", f"无法导出真实装配预览报告：\n{exc}")

def export_precise_preview_manifest(self):
    report = getattr(self, "koi_model_precise_preview_report", None)
    if report is None:
        QMessageBox.information(self, "提示", "请先点击“一键真实预览”生成预览清单。")
        return
    path, _ = QFileDialog.getSaveFileName(
        self,
        "导出一键真实预览清单",
        "koi_precise_character_preview_manifest.md",
        "Markdown (*.md);;JSON (*.json);;所有文件 (*.*)",
    )
    if not path:
        return
    try:
        save_character_preview_report(report, path)
        if hasattr(self, "log"):
            self.log(f"[模型预览] 已导出一键真实预览清单：{path}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", f"无法导出一键真实预览清单：\n{exc}")

def export_precise_asset_export_report(self):
    report = getattr(self, "koi_model_precise_asset_export_report", None)
    if report is None:
        QMessageBox.information(self, "提示", "请先点击“导出真实部件”生成报告。")
        return
    path, _ = QFileDialog.getSaveFileName(
        self,
        "导出真实部件报告",
        "koi_precise_asset_export_report.md",
        "Markdown (*.md);;JSON (*.json);;所有文件 (*.*)",
    )
    if not path:
        return
    try:
        save_precise_asset_export_report(report, path)
        if hasattr(self, "log"):
            self.log(f"[模型预览] 已导出真实部件报告：{path}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", f"无法导出真实部件报告：\n{exc}")



def _enhanced_preview_window(self):
    win = get_or_create_preview_dock_editor_window(self)
    if hasattr(self, "koi_enhanced_viewer_label"):
        self.koi_enhanced_viewer_label.setText("Preview Dock Editor 已打开：中心为 Scene View，左右/下方为 Unity 风格停靠面板。")
    return win


def save_enhanced_view_screenshot(self):
    default_dir = getattr(self, "koi_model_export_dir", "") or str(Path.home())
    path, _ = QFileDialog.getSaveFileName(self, "保存增强预览截图", str(Path(default_dir) / "enhanced_preview.png"), "PNG 图片 (*.png);;所有文件 (*.*)")
    if not path:
        return
    if not path.lower().endswith(".png"):
        path += ".png"
    try:
        win = _enhanced_preview_window(self)
        ok = win.save_screenshot(path)
        if not ok:
            raise RuntimeError("截图保存失败。")
        if hasattr(self, "log"):
            self.log(f"[模型预览] 已保存增强预览截图：{path}")
    except Exception as exc:
        QMessageBox.warning(self, "保存截图失败", f"无法保存增强预览截图：\n{exc}")


def reset_enhanced_view(self):
    win = _enhanced_preview_window(self)
    win.reset_view()
