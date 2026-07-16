from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.koi_mod_studio import (
    CATEGORY_PROFILES,
    MaterialBinding,
    project_input_fingerprint,
)
from core.koi_mod_studio.project import save_mod_project


@dataclass(frozen=True)
class StepDefinition:
    key: str
    label: str
    page: str


NEW_BUILD_STEPS = (
    StepDefinition("project", "项目", "project"),
    StepDefinition("source", "来源", "source"),
    StepDefinition("model", "模型/骨骼", "model"),
    StepDefinition("prefab", "Prefab", "prefab"),
    StepDefinition("material", "材质", "material"),
    StepDefinition("list", "列表/缩略图", "list"),
    StepDefinition("validation", "校验", "validation"),
    StepDefinition("build", "构建/安装", "build"),
)

SAFE_EDIT_STEPS = (
    StepDefinition("package", "包分析", "model"),
    StepDefinition("scope", "编辑范围", "scope"),
    StepDefinition("metadata", "元数据/列表", "project"),
    StepDefinition("thumbnail", "缩略图", "list"),
    StepDefinition("safe_resources", "资源安全编辑", "safe_edit"),
    StepDefinition("compare", "变更对照", "safe_edit"),
    StepDefinition("validation", "校验/打包", "validation"),
    StepDefinition("build", "安装/验证", "build"),
)

REBUILD_STEPS = (
    StepDefinition("rebuild_target", "目标/MainData", "rebuild_target"),
    StepDefinition("rebuild_dependencies", "依赖/组件", "rebuild_dependencies"),
    StepDefinition("rebuild_roundtrip", "glTF/FBX", "rebuild_roundtrip"),
    StepDefinition("rebuild_mapping", "Replace/Merge", "rebuild_mapping"),
    StepDefinition("rebuild_transfer", "骨骼/法线", "rebuild_transfer"),
    StepDefinition("material", "材质/贴图", "material"),
    StepDefinition("rebuild_compare", "Prefab/对照", "rebuild_compare"),
    StepDefinition("build", "校验/构建", "build"),
)

TEMPLATE_RETARGET_STEPS = (
    StepDefinition("template_source", "选择模板", "template_source"),
    StepDefinition("template_contract", "MainData/契约", "template_contract"),
    StepDefinition("template_fbx", "导入 FBX", "template_fbx"),
    StepDefinition("template_skeleton", "骨架/节点", "template_skeleton"),
    StepDefinition("template_renderer", "Renderer/Mesh", "template_renderer"),
    StepDefinition("template_material", "材质/贴图", "template_material"),
    StepDefinition("template_metadata", "CSV/XML/缩略图", "template_metadata"),
    StepDefinition("template_build", "预览/构建", "template_build"),
)

BUNDLE_RETARGET_STEPS = (
    StepDefinition("builtin_template", "内置模板/供体", "template_source"),
    StepDefinition("model_import", "导入 FBX/GLB", "template_fbx"),
    StepDefinition("object_mapping", "对象/骨骼", "template_skeleton"),
    StepDefinition("renderer_mesh", "Renderer/Mesh", "template_renderer"),
    StepDefinition("material_texture", "材质/贴图", "template_material"),
    StepDefinition("patch_preview", "预览/差异", "rebuild_compare"),
    StepDefinition("metadata", "CSV/manifest", "template_metadata"),
    StepDefinition("bundle_output", "保存/打包", "template_build"),
)


class _Panel(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("WorkflowPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 3, 4, 4)
        layout.setSpacing(3)
        heading = QLabel(title)
        heading.setObjectName("WorkflowPanelTitle")
        layout.addWidget(heading)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 2, 0, 0)
        self.body.setSpacing(3)
        layout.addLayout(self.body, 1)


class _RendererDropTree(QTreeWidget):
    """Accept a local FBX on a concrete Renderer mapping target."""

    fbxDropped = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if any(
            url.isLocalFile() and url.toLocalFile().lower().endswith(".fbx")
            for url in urls
        ):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        item = self.itemAt(event.position().toPoint()) or self.currentItem()
        if item is None:
            event.ignore()
            return
        renderer_path = str(item.data(0, Qt.ItemDataRole.UserRole) or item.text(0))
        for url in event.mimeData().urls():
            path = url.toLocalFile() if url.isLocalFile() else ""
            if path.lower().endswith(".fbx"):
                self.fbxDropped.emit(renderer_path, path)
                event.acceptProposedAction()
                return
        event.ignore()


class WorkflowProjectPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        split = QSplitter(Qt.Orientation.Horizontal, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(split)

        overview = _Panel("项目身份")
        self.identity = QLabel("未打开项目")
        self.identity.setWordWrap(True)
        overview.body.addWidget(self.identity)
        overview.body.addStretch(1)
        split.addWidget(overview)

        editor = _Panel("Manifest")
        form_host = QWidget()
        form = QFormLayout(form_host)
        self.guid = QLineEdit()
        self.name = QLineEdit()
        self.author = QLineEdit()
        self.version = QLineEdit()
        self.description = QPlainTextEdit()
        self.description.setMaximumHeight(100)
        self.migrations = QLineEdit()
        self.migrations.setPlaceholderText("多个旧 GUID 用逗号分隔")
        self.game = QComboBox()
        self.game.addItem("Koikatu / KK", "kk")
        self.game.addItem("Koikatsu Sunshine / KKS（实验）", "kks")
        self.mod_type = QComboBox()
        self.mod_type.addItem("饰品", "accessory")
        self.mod_type.addItem("服装 / 鞋袜", "clothing")
        self.mod_type.addItem("发型", "hair")
        form.addRow("GUID", self.guid)
        form.addRow("名称", self.name)
        form.addRow("作者", self.author)
        form.addRow("版本", self.version)
        form.addRow("描述", self.description)
        form.addRow("migrationInfo", self.migrations)
        form.addRow("目标游戏", self.game)
        form.addRow("Mod 类型", self.mod_type)
        editor.body.addWidget(form_host)
        apply_button = QPushButton("应用项目信息")
        apply_button.clicked.connect(self.apply)
        editor.body.addWidget(apply_button)
        split.addWidget(editor)

        status = _Panel("身份与来源")
        self.details = QLabel()
        self.details.setWordWrap(True)
        status.body.addWidget(self.details)
        status.body.addStretch(1)
        split.addWidget(status)
        split.setSizes([250, 620, 320])

    def refresh(self):
        project = self.workspace.project
        if project is None:
            return
        manifest = project.manifest
        self.guid.setText(manifest.guid)
        self.name.setText(manifest.name)
        self.author.setText(manifest.author)
        self.version.setText(manifest.version)
        self.description.setPlainText(manifest.description)
        self.migrations.setText(", ".join(manifest.migration_guids))
        game_index = self.game.findData(project.target_game)
        type_index = self.mod_type.findData(project.mod_type)
        self.game.setCurrentIndex(max(0, game_index))
        self.mod_type.setCurrentIndex(max(0, type_index))
        mode = {
            "new_build": "新建并构建",
            "safe_edit": "既有 Mod 安全编辑（兼容校验）",
            "rebuild_imported": "既有 Mod Unity 重建",
            "template_retarget": "模板换芯式制作",
            "bundle_retarget": "内置模板 Bundle 换芯",
        }.get(project.workflow.mode, project.workflow.mode)
        self.identity.setText(
            f"{manifest.name}\n\n{project.target_game.upper()} · {project.mod_type}\n{mode}"
        )
        self.details.setText(
            f"工作区\n{project.root}\n\n来源 zipmod\n{project.source_zipmod or '无'}\n\n来源 SHA-256\n{project.source_sha256 or '无'}"
        )

    def apply(self):
        project = self.workspace.project
        if project is None:
            return
        self.workspace._push_undo()
        project.manifest.guid = self.guid.text().strip()
        project.manifest.name = self.name.text().strip()
        project.manifest.author = self.author.text().strip()
        project.manifest.version = self.version.text().strip()
        project.manifest.description = self.description.toPlainText().strip()
        project.manifest.migration_guids = [
            item.strip() for item in self.migrations.text().split(",") if item.strip()
        ]
        project.target_game = str(self.game.currentData())
        project.mod_type = str(self.mod_type.currentData())
        project.manifest.game = (
            "KoikatsuSunshine" if project.target_game == "kks" else "Koikatu"
        )
        save_mod_project(project)
        self.workspace._sync_advanced_manifest()
        self.workspace.refresh_project_views()
        self.workspace.workflow_shell.refresh()


class WorkflowSourcePage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        objects = _Panel("来源资源")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["资源", "类型", "状态"])
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        objects.body.addWidget(self.tree)
        split.addWidget(objects)

        actions = _Panel("导入与分析")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        actions.body.addWidget(self.summary)
        for text, callback in (
            ("导入 FBX", workspace.import_fbx),
            ("导入贴图", workspace.import_texture),
            ("设置缩略图", workspace.import_thumbnail),
            ("分析选中 Bundle", self._analyze_bundle),
            ("使用匹配 Unity 分析模型", workspace.analyze_models),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            actions.body.addWidget(button)
        actions.body.addStretch(1)
        split.addWidget(actions)

        environment = _Panel("环境与详情")
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        environment.body.addWidget(self.detail)
        check = QPushButton("检查 Unity 环境")
        check.clicked.connect(workspace.show_unity_environment)
        environment.body.addWidget(check)
        environment.body.addStretch(1)
        split.addWidget(environment)
        split.setSizes([390, 460, 350])

    def refresh(self):
        self.tree.clear()
        project = self.workspace.project
        if project is None:
            return
        if project.source_zipmod:
            imported = project.root / "Imported"
            bundles = [
                path
                for path in imported.rglob("*")
                if path.is_file()
                and path.suffix.casefold()
                in {".unity3d", ".bundle", ".assetbundle", ".assets"}
            ]
            bundle_root = QTreeWidgetItem(
                ["Imported Bundle", "只读来源", str(len(bundles))]
            )
            self.tree.addTopLevelItem(bundle_root)
            for path in sorted(bundles, key=lambda item: item.as_posix().casefold()):
                item = QTreeWidgetItem(
                    [path.relative_to(imported).as_posix(), "Bundle", "可分析"]
                )
                item.setData(0, Qt.ItemDataRole.UserRole, str(path))
                bundle_root.addChild(item)
            bundle_root.setExpanded(True)
            self.summary.setText(
                f"安全编辑来源\n{Path(project.source_zipmod).name}\n\nBundle：{len(bundles)}\n列表：{len(project.list_entries)}"
            )
        asset_root = QTreeWidgetItem(["项目资源", "工作区", str(len(project.assets))])
        self.tree.addTopLevelItem(asset_root)
        for asset in project.assets:
            path = project.owned_path(asset.source_path)
            item = QTreeWidgetItem(
                [
                    asset.name or path.name,
                    asset.kind,
                    "存在" if path.is_file() else "缺失",
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole + 1, asset.resource_id)
            asset_root.addChild(item)
        asset_root.setExpanded(True)
        if not project.source_zipmod:
            self.summary.setText(
                f"模型与贴图必须复制到隔离工作区。\n当前资源：{len(project.assets)}"
            )
        self._refresh_environment()

    def _refresh_environment(self):
        project = self.workspace.project
        if project is None:
            return
        from core.koi_mod_studio import validate_unity_environment

        status = validate_unity_environment(project, probe_editor=False)
        self.detail.setText(
            f"期望 Unity：{status.expected_version}\n检测版本：{status.detected_version or '未知'}\n"
            f"Editor：{status.editor_path or '未配置'}\n模板：{status.template_path or '未配置'}\n\n"
            + ("环境检查通过。" if status.ok else "\n".join(status.messages))
        )

    def _selection_changed(self):
        item = self.tree.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        if value:
            self.detail.setText(
                f"选中 Bundle\n{value}\n\n来源保持只读；深度分析结果写入 Build/Analysis。"
            )

    def _analyze_bundle(self):
        item = self.tree.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        if value:
            self.workspace.analyze_bundle(Path(str(value)))


class WorkflowModelPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.target_bar = QFrame()
        self.target_bar.setObjectName("WorkflowPanel")
        target_layout = QHBoxLayout(self.target_bar)
        target_layout.setContentsMargins(6, 4, 6, 4)
        target_layout.setSpacing(4)
        target_layout.addWidget(QLabel("当前制作目标 Target"))
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(360)
        self.target_combo.currentIndexChanged.connect(self._target_changed)
        target_layout.addWidget(self.target_combo, 1)
        self.target_status = QLabel("尚未选择 MainData")
        target_layout.addWidget(self.target_status)
        self.preview_target_button = QPushButton("加载预览 Preview")
        self.preview_target_button.clicked.connect(workspace.preview_current_bundle)
        target_layout.addWidget(self.preview_target_button)
        self.analyze_target_button = QPushButton("解析层级 Analyze")
        self.analyze_target_button.clicked.connect(workspace.analyze_current_bundle)
        target_layout.addWidget(self.analyze_target_button)
        layout.addWidget(self.target_bar)
        self.scene_objects_panel = _Panel("场景对象 Scene Objects")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["对象 Object", "场景指标"])
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.scene_objects_panel.body.addWidget(self.tree)

        scene = _Panel("Scene · Z-up")
        toolbar = QHBoxLayout()
        for text, callback in (
            ("单件审阅", workspace.viewer_review_current),
            ("显示全部", workspace.viewer_show_all),
            ("重置视角", workspace.viewer_reset),
            ("截图", workspace.save_scene_screenshot),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            toolbar.addWidget(button)
        self.edges_button = QPushButton("显示边线")
        self.edges_button.setCheckable(True)
        self.edges_button.toggled.connect(
            lambda checked: workspace._ensure_viewer().set_display_mode(
                "solid_wire" if checked else "solid"
            )
        )
        toolbar.addWidget(self.edges_button)
        self.grid_button = QPushButton("显示网格")
        self.grid_button.setCheckable(True)
        self.grid_button.toggled.connect(
            lambda checked: workspace._ensure_viewer().set_grid_visible(bool(checked))
        )
        toolbar.addWidget(self.grid_button)
        toolbar.addStretch(1)
        scene.body.addLayout(toolbar)
        self.scene_host = QWidget()
        self.scene_layout = QVBoxLayout(self.scene_host)
        self.scene_layout.setContentsMargins(0, 0, 0, 0)
        self.placeholder = QLabel(
            "在左侧 Mod 结构中选择 MainData，然后点击“刷新预览 Preview”。"
        )
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.scene_layout.addWidget(self.placeholder)
        scene.body.addWidget(self.scene_host, 1)
        layout.addWidget(scene, 1)

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMinimumHeight(150)
        self.detail.setPlainText("未选择场景或 Unity 层级对象。")

    def attach_viewer(self, viewer):
        if self.placeholder is not None:
            self.placeholder.hide()
        if self.scene_layout.indexOf(viewer) < 0:
            self.scene_layout.addWidget(viewer)
        viewer.show()

    def refresh(self):
        self.tree.clear()
        if self.workspace.project is None:
            return
        self._refresh_targets()
        scene = (
            getattr(self.workspace.viewer, "_scene", None)
            if self.workspace.viewer is not None
            else None
        )
        if scene is None or not scene.meshes:
            empty = QTreeWidgetItem(["尚未加载 Scene", "选择 Bundle 或生成预览"])
            empty.setDisabled(True)
            self.tree.addTopLevelItem(empty)
            self.detail.setPlainText(
                "未选择场景对象。\n\n这里仅显示当前 Scene 中实际加载的 Mesh；"
                "项目资源和 ChaListData 不在此处重复显示。"
            )
            return
        root_name = self.workspace.current_preview_root_name or scene.title or "Scene"
        root = QTreeWidgetItem(
            [root_name, f"{scene.mesh_count} Mesh · {scene.vertex_count} 顶点"]
        )
        self.tree.addTopLevelItem(root)
        for mesh in scene.meshes:
            item = QTreeWidgetItem(
                [
                    mesh.name,
                    f"{mesh.vertex_count} 顶点 · {mesh.triangle_count} 三角面",
                ]
            )
            item.setData(
                0,
                Qt.ItemDataRole.UserRole + 3,
                self.workspace._scene_mesh_key(mesh),
            )
            root.addChild(item)
        root.setExpanded(True)
        self.detail.setPlainText(
            f"Scene：{root_name}\nMesh：{scene.mesh_count}\n"
            f"顶点：{scene.vertex_count}\n三角面：{scene.triangle_count}\n\n"
            "选择左侧 Mesh 查看局部指标。"
        )

    def _refresh_targets(self):
        project = self.workspace.project
        if project is None:
            return
        selected = self.workspace.current_list_entry_index
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for index, entry in enumerate(project.list_entries):
            self.target_combo.addItem(
                f"{entry.name} · {entry.category} · {entry.main_data or '(无 MainData)'}",
                index,
            )
        if self.target_combo.count():
            wanted = self.target_combo.findData(selected)
            self.target_combo.setCurrentIndex(wanted if wanted >= 0 else 0)
            self.workspace.select_workflow_target(
                int(self.target_combo.currentData()), update_combo=False
            )
        else:
            self.target_combo.addItem("尚未建立 ChaListData / MainData", None)
            self.target_status.setText("请先完成列表或模板目标")
        self.target_combo.blockSignals(False)
        enabled = bool(project.list_entries)
        self.preview_target_button.setEnabled(enabled)
        self.analyze_target_button.setEnabled(enabled)

    def _target_changed(self, _index: int):
        value = self.target_combo.currentData()
        if value is not None:
            self.workspace.select_workflow_target(int(value), update_combo=False)

    def _selection_changed(self):
        item = self.tree.currentItem()
        scene_mesh_key = (
            str(item.data(0, Qt.ItemDataRole.UserRole + 3) or "") if item else ""
        )
        if scene_mesh_key:
            self.workspace.review_scene_mesh(scene_mesh_key)
            scene = getattr(self.workspace.viewer, "_scene", None)
            mesh = next(
                (
                    value
                    for value in (scene.meshes if scene is not None else [])
                    if self.workspace._scene_mesh_key(value) == scene_mesh_key
                ),
                None,
            )
            if mesh is not None:
                self.detail.setPlainText(
                    f"名称：{mesh.name}\n类型：Scene Mesh\n"
                    f"顶点：{mesh.vertex_count}\n三角面：{mesh.triangle_count}\n"
                    f"来源：{mesh.source_path or '-'}\n\n"
                    "这是当前预览对象的局部信息，不包含项目级构建诊断。"
                )

    def _analyze_selected_bundle(self):
        self.workspace._analyze_current_context()

    def show_object_record(self, record, source_path: str = ""):
        details = [
            f"名称：{record.name or '(未命名)'}",
            f"类型：{record.type_name}",
            f"PathID：{record.path_id}",
            f"层级：{record.hierarchy_path or '-'}",
        ]
        for key, value in sorted((record.details or {}).items()):
            if isinstance(value, (str, int, float, bool)):
                details.append(f"{key}：{value}")
        if source_path:
            details.append(f"Bundle：{source_path}")
        details.append("\n这里是当前对象的只读局部信息。")
        self.detail.setPlainText("\n".join(details))


class WorkflowPrefabPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        left = _Panel("Prefab / Hierarchy")
        self.assets = QTreeWidget()
        self.assets.setHeaderLabels(["节点", "类型"])
        self.assets.itemSelectionChanged.connect(self._load)
        left.body.addWidget(self.assets)
        split.addWidget(left)
        center = _Panel("Prefab 设置")
        host = QWidget()
        form = QFormLayout(host)
        self.bundle = QLineEdit()
        self.prefab = QLineEdit()
        self.layer = QLineEdit("Chara")
        self.attachment = QLineEdit()
        self.bones = QLineEdit()
        self.position = QLineEdit("0, 0, 0")
        self.rotation = QLineEdit("0, 0, 0")
        self.scale = QLineEdit("1, 1, 1")
        for label, widget in (
            ("Bundle", self.bundle),
            ("MainData / Prefab", self.prefab),
            ("Layer", self.layer),
            ("饰品挂点", self.attachment),
            ("必需骨骼", self.bones),
            ("Position", self.position),
            ("Rotation", self.rotation),
            ("Scale", self.scale),
        ):
            form.addRow(label, widget)
        center.body.addWidget(host)
        apply_button = QPushButton("应用 Prefab 设置")
        apply_button.clicked.connect(self.apply)
        center.body.addWidget(apply_button)
        center.body.addStretch(1)
        split.addWidget(center)
        right = _Panel("生成结构")
        self.contract = QLabel()
        self.contract.setWordWrap(True)
        right.body.addWidget(self.contract)
        right.body.addStretch(1)
        split.addWidget(right)
        split.setSizes([330, 560, 330])

    def refresh(self):
        self.assets.clear()
        project = self.workspace.project
        if project is None:
            return
        for asset in project.assets:
            if asset.kind != "model":
                continue
            item = QTreeWidgetItem([asset.prefab_name or asset.name, "Prefab"])
            item.setData(0, Qt.ItemDataRole.UserRole, asset.resource_id)
            item.addChild(
                QTreeWidgetItem(
                    [
                        "N_move" if project.mod_type == "accessory" else asset.name,
                        "生成节点",
                    ]
                )
            )
            self.assets.addTopLevelItem(item)
            item.setExpanded(True)
        self.contract.setText(
            "饰品：Prefab 根节点 → N_move → 静态模型；Parent 写入 ChaListData 挂点。"
            if project.mod_type == "accessory"
            else "服装/发型：保留 FBX 骨骼和 SkinnedMeshRenderer；Prefab 根节点与 MainData 一致，Layer 递归设置为 Chara。"
        )

    def _selected_asset(self):
        project = self.workspace.project
        item = self.assets.currentItem()
        resource_id = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        return (
            next(
                (asset for asset in project.assets if asset.resource_id == resource_id),
                None,
            )
            if project
            else None
        )

    @staticmethod
    def _vector(text: str, default: list[float]) -> list[float]:
        try:
            values = [float(item.strip()) for item in text.split(",")]
            return values if len(values) == 3 else list(default)
        except ValueError:
            return list(default)

    def _load(self):
        asset = self._selected_asset()
        if asset is None:
            return
        self.bundle.setText(asset.bundle_name)
        self.prefab.setText(asset.prefab_name)
        self.layer.setText(asset.prefab.layer)
        self.attachment.setText(asset.attachment_point)
        self.bones.setText(", ".join(asset.required_bones))
        self.position.setText(", ".join(str(item) for item in asset.prefab.position))
        self.rotation.setText(", ".join(str(item) for item in asset.prefab.rotation))
        self.scale.setText(", ".join(str(item) for item in asset.prefab.scale))

    def apply(self):
        project = self.workspace.project
        asset = self._selected_asset()
        if project is None or asset is None:
            return
        self.workspace._push_undo()
        asset.bundle_name = self.bundle.text().strip().replace("\\", "/")
        asset.prefab_name = self.prefab.text().strip()
        asset.prefab.root_name = asset.prefab_name
        asset.prefab.layer = self.layer.text().strip() or "Chara"
        asset.attachment_point = self.attachment.text().strip()
        asset.required_bones = [
            item.strip() for item in self.bones.text().split(",") if item.strip()
        ]
        asset.prefab.position = self._vector(self.position.text(), [0, 0, 0])
        asset.prefab.rotation = self._vector(self.rotation.text(), [0, 0, 0])
        asset.prefab.scale = self._vector(self.scale.text(), [1, 1, 1])
        for entry in project.list_entries:
            if entry.asset_id == asset.resource_id:
                entry.main_ab = asset.bundle_name
                entry.main_data = asset.prefab_name
                if project.mod_type == "accessory" and asset.attachment_point:
                    entry.extra["Parent"] = asset.attachment_point
        save_mod_project(project)
        self.workspace.refresh_project_views()
        self.workspace.workflow_shell.refresh()


class WorkflowMaterialPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        left = _Panel("模型")
        self.assets = QTreeWidget()
        self.assets.setHeaderLabels(["资源", "绑定"])
        self.assets.itemSelectionChanged.connect(self.refresh_bindings)
        left.body.addWidget(self.assets)
        split.addWidget(left)
        center = _Panel("Renderer / 材质槽")
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Renderer", "槽", "源材质", "Shader", "贴图属性", "贴图"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.itemSelectionChanged.connect(self._load_binding)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        center.body.addWidget(self.table)
        split.addWidget(center)
        right = _Panel("材质绑定")
        host = QWidget()
        form = QFormLayout(host)
        self.renderer = QLineEdit("*")
        self.slot = QLineEdit("-1")
        self.material = QLineEdit("*")
        self.shader = QLineEdit()
        self.property_name = QLineEdit("_MainTex")
        self.texture = QComboBox()
        self.float_properties = QLineEdit()
        self.float_properties.setPlaceholderText("_Glossiness=0.5; _Metallic=0")
        self.color_properties = QLineEdit()
        self.color_properties.setPlaceholderText("_Color=1,1,1,1")
        for label, widget in (
            ("Renderer 路径", self.renderer),
            ("槽索引", self.slot),
            ("源材质", self.material),
            ("Shader", self.shader),
            ("贴图属性", self.property_name),
            ("贴图", self.texture),
            ("Float 属性", self.float_properties),
            ("Color 属性", self.color_properties),
        ):
            form.addRow(label, widget)
        right.body.addWidget(host)
        update = QPushButton("新增 / 更新绑定")
        update.clicked.connect(self.apply_binding)
        remove = QPushButton("删除选中绑定")
        remove.clicked.connect(self.remove_binding)
        right.body.addWidget(update)
        right.body.addWidget(remove)
        right.body.addStretch(1)
        split.addWidget(right)
        split.setSizes([260, 690, 350])

    def refresh(self):
        selected = (
            self.assets.currentItem().data(0, Qt.ItemDataRole.UserRole)
            if self.assets.currentItem()
            else ""
        )
        self.assets.clear()
        self.texture.clear()
        self.texture.addItem("不设置", "")
        project = self.workspace.project
        if project is None:
            return
        for asset in project.assets:
            if asset.kind == "texture":
                self.texture.addItem(
                    asset.name or Path(asset.source_path).name, asset.source_path
                )
            elif asset.kind == "model":
                item = QTreeWidgetItem([asset.name, str(len(asset.material_bindings))])
                item.setData(0, Qt.ItemDataRole.UserRole, asset.resource_id)
                self.assets.addTopLevelItem(item)
                if asset.resource_id == selected:
                    self.assets.setCurrentItem(item)
        if self.assets.currentItem() is None and self.assets.topLevelItemCount():
            self.assets.setCurrentItem(self.assets.topLevelItem(0))
        self.refresh_bindings()

    def _asset(self):
        project = self.workspace.project
        item = self.assets.currentItem()
        resource_id = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        return (
            next(
                (asset for asset in project.assets if asset.resource_id == resource_id),
                None,
            )
            if project
            else None
        )

    def refresh_bindings(self):
        self.table.setRowCount(0)
        asset = self._asset()
        if asset is None:
            return
        for binding in asset.material_bindings:
            texture_property, texture_path = next(
                iter(binding.texture_slots.items()), ("", "")
            )
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = (
                binding.renderer_path,
                binding.slot_index,
                binding.source_material,
                binding.shader,
                texture_property,
                texture_path,
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))

    def _load_binding(self):
        row = self.table.currentRow()
        asset = self._asset()
        if row < 0 or asset is None or row >= len(asset.material_bindings):
            return
        binding = asset.material_bindings[row]
        self.renderer.setText(binding.renderer_path)
        self.slot.setText(str(binding.slot_index))
        self.material.setText(binding.source_material)
        self.shader.setText(binding.shader)
        property_name, texture_path = next(
            iter(binding.texture_slots.items()), ("_MainTex", "")
        )
        self.property_name.setText(property_name)
        self.float_properties.setText(
            "; ".join(
                f"{key}={value}" for key, value in binding.float_properties.items()
            )
        )
        self.color_properties.setText(
            "; ".join(
                f"{key}={','.join(str(item) for item in value)}"
                for key, value in binding.color_properties.items()
            )
        )
        index = self.texture.findData(texture_path)
        self.texture.setCurrentIndex(max(0, index))

    def apply_binding(self):
        project = self.workspace.project
        asset = self._asset()
        if project is None or asset is None:
            return
        try:
            slot = int(self.slot.text().strip())
        except ValueError:
            slot = -1
        floats: dict[str, float] = {}
        colors: dict[str, list[float]] = {}
        try:
            for chunk in self.float_properties.text().split(";"):
                if chunk.strip():
                    key, value = chunk.split("=", 1)
                    floats[key.strip()] = float(value.strip())
            for chunk in self.color_properties.text().split(";"):
                if chunk.strip():
                    key, value = chunk.split("=", 1)
                    channels = [float(item.strip()) for item in value.split(",")]
                    if len(channels) not in {3, 4}:
                        raise ValueError("颜色必须包含 3 或 4 个分量")
                    colors[key.strip()] = channels
        except (ValueError, TypeError) as exc:
            self.workspace._log(f"材质属性格式无效：{exc}")
            return
        binding = MaterialBinding(
            renderer_path=self.renderer.text().strip() or "*",
            slot_index=slot,
            source_material=self.material.text().strip() or "*",
            shader=self.shader.text().strip(),
            texture_slots={
                self.property_name.text().strip() or "_MainTex": str(
                    self.texture.currentData()
                )
            }
            if self.texture.currentData()
            else {},
            float_properties=floats,
            color_properties=colors,
        )
        self.workspace._push_undo()
        row = self.table.currentRow()
        if 0 <= row < len(asset.material_bindings):
            asset.material_bindings[row] = binding
        else:
            asset.material_bindings.append(binding)
        save_mod_project(project)
        self.refresh()
        self.workspace.workflow_shell.refresh_header()

    def remove_binding(self):
        project = self.workspace.project
        asset = self._asset()
        row = self.table.currentRow()
        if (
            project is None
            or asset is None
            or not (0 <= row < len(asset.material_bindings))
        ):
            return
        self.workspace._push_undo()
        del asset.material_bindings[row]
        save_mod_project(project)
        self.refresh()


class WorkflowListPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        left = _Panel("ChaListData")
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["类别", "ID", "名称", "MainAB", "MainData", "ThumbAB", "ThumbTex"]
        )
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        left.body.addWidget(self.table)
        edit = QPushButton("编辑列表条目")
        edit.clicked.connect(workspace.edit_chalist)
        left.body.addWidget(edit)
        split.addWidget(left)
        right = _Panel("缩略图与引用")
        self.thumbnail = QLabel("未设置缩略图")
        self.thumbnail.setMinimumSize(240, 240)
        self.thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbnail.setScaledContents(False)
        right.body.addWidget(self.thumbnail)
        choose = QPushButton("导入 / 替换缩略图")
        choose.clicked.connect(workspace.import_thumbnail)
        right.body.addWidget(choose)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        right.body.addWidget(self.summary)
        right.body.addStretch(1)
        split.addWidget(right)
        split.setSizes([850, 350])

    def refresh(self):
        self.table.setRowCount(0)
        project = self.workspace.project
        if project is None:
            return
        for entry in project.list_entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = (
                entry.category,
                entry.item_id,
                entry.name,
                entry.main_ab,
                entry.main_data,
                entry.thumb_ab,
                entry.thumb_tex,
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))
        self.thumbnail.setText("未设置缩略图")
        if project.thumbnail_path:
            path = project.owned_path(project.thumbnail_path)
            if path.is_file():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    self.thumbnail.setPixmap(
                        pixmap.scaled(
                            240,
                            240,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                    )
        allowed = [
            profile.label
            for key, profile in CATEGORY_PROFILES.items()
            if self._category_allowed(key, project.mod_type)
        ]
        self.summary.setText(
            f"条目：{len(project.list_entries)}\n允许类别：{'、'.join(allowed)}\n\nMainAB/MainData 必须指向项目内实际 Bundle 和 Prefab。"
        )

    @staticmethod
    def _category_allowed(category: str, mod_type: str) -> bool:
        if mod_type == "accessory":
            return category.startswith("accessory_")
        if mod_type == "hair":
            return category.startswith("hair_")
        return category in {
            "top",
            "bottom",
            "bra",
            "shorts",
            "gloves",
            "pantyhose",
            "socks",
            "shoes",
        }


class WorkflowScopePage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        title = QLabel("选择既有 Mod 的编辑路线")
        title.setStyleSheet("font-size: 22px; font-weight: 600;")
        layout.addWidget(title)
        safe = QLabel(
            "安全编辑：manifest、ChaListData、缩略图、已有 Material 属性和 Texture2D。不会修改 Mesh、Shader、对象表或 PathID。"
        )
        safe.setWordWrap(True)
        layout.addWidget(safe)
        keep = QPushButton("继续安全编辑")
        keep.clicked.connect(lambda: self._set_mode("safe_edit"))
        layout.addWidget(keep)
        rebuild = QLabel(
            "Unity 重建：将来源资源导出到工作区，通过匹配 Unity 和合法模板重新构建目标 Bundle。"
        )
        rebuild.setWordWrap(True)
        layout.addWidget(rebuild)
        switch = QPushButton("转入 Unity 重建路线")
        switch.clicked.connect(lambda: self._set_mode("rebuild_imported"))
        layout.addWidget(switch)
        layout.addStretch(1)

    def _set_mode(self, mode: str):
        project = self.workspace.project
        if project is None:
            return
        project.workflow.mode = mode
        project.workflow.current_step = (
            "source" if mode == "rebuild_imported" else "scope"
        )
        save_mod_project(project)
        self.workspace.workflow_shell.set_project(project)

    def refresh(self):
        pass


class WorkflowSafeEditPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        left = _Panel("待应用操作")
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["状态", "Bundle", "类型", "对象", "PathID", "属性/替换"]
        )
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        left.body.addWidget(self.table)
        split.addWidget(left)
        right = _Panel("安全编辑")
        info = QLabel(
            "仅允许修改已有 Material 属性或替换已有 Texture2D。操作先进入清单，应用后写到 Build/Edited 并重新打开验证。"
        )
        info.setWordWrap(True)
        right.body.addWidget(info)
        self.inventory = QTreeWidget()
        self.inventory.setHeaderLabels(["类型", "对象", "PathID"])
        right.body.addWidget(self.inventory, 1)
        material = QPushButton("添加 Material 属性操作")
        material.clicked.connect(workspace.stage_material_edit)
        texture = QPushButton("添加 Texture2D 替换操作")
        texture.clicked.connect(workspace.stage_texture_edit)
        apply_button = QPushButton("应用全部待处理操作")
        apply_button.clicked.connect(workspace.apply_staged_edits)
        right.body.addWidget(material)
        right.body.addWidget(texture)
        right.body.addWidget(apply_button)
        right.body.addStretch(1)
        split.addWidget(right)
        split.setSizes([850, 350])

    def refresh(self):
        self.table.setRowCount(0)
        self.inventory.clear()
        project = self.workspace.project
        if project is None:
            return
        for operation in project.safe_edit_operations:
            row = self.table.rowCount()
            self.table.insertRow(row)
            target = operation.property_name or operation.replacement_path
            values = (
                "已应用" if operation.applied else "待处理",
                operation.bundle_path,
                operation.object_type,
                operation.object_name,
                operation.path_id,
                target,
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))
        analysis = getattr(self.workspace, "current_bundle_analysis", None)
        if analysis is not None:
            for record in analysis.objects:
                if record.type_name not in {"Material", "Texture2D"}:
                    continue
                item = QTreeWidgetItem(
                    [record.type_name, record.name, str(record.path_id)]
                )
                item.setData(0, Qt.ItemDataRole.UserRole, analysis.source_path)
                item.setData(0, Qt.ItemDataRole.UserRole + 1, record.type_name)
                item.setData(0, Qt.ItemDataRole.UserRole + 2, record.name)
                item.setData(0, Qt.ItemDataRole.UserRole + 3, record.path_id)
                self.inventory.addTopLevelItem(item)

    def selected_object(self, expected_type: str):
        item = self.inventory.currentItem()
        if item is None or item.data(0, Qt.ItemDataRole.UserRole + 1) != expected_type:
            return None
        return (
            str(item.data(0, Qt.ItemDataRole.UserRole) or ""),
            str(item.data(0, Qt.ItemDataRole.UserRole + 2) or ""),
            int(item.data(0, Qt.ItemDataRole.UserRole + 3) or 0),
        )


class WorkflowRebuildTargetPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        left = _Panel("ChaListData / MainData")
        self.entries = QTreeWidget()
        self.entries.setHeaderLabels(["条目", "MainAB", "MainData"])
        left.body.addWidget(self.entries)
        create = QPushButton("创建或选择重建目标")
        create.clicked.connect(self._create)
        left.body.addWidget(create)
        split.addWidget(left)
        right = _Panel("重建目标")
        self.targets = QTreeWidget()
        self.targets.setHeaderLabels(["目标", "输出策略", "操作"])
        self.targets.itemSelectionChanged.connect(self._select_target)
        right.body.addWidget(self.targets)
        self.output_strategy = QComboBox()
        self.output_strategy.addItem("安全拆分 Bundle", "safe_split")
        self.output_strategy.addItem("同路径完整重建", "replace_bundle")
        right.body.addWidget(self.output_strategy)
        apply_button = QPushButton("应用输出策略")
        apply_button.clicked.connect(self._apply_strategy)
        right.body.addWidget(apply_button)
        inspect = QPushButton("使用匹配 Unity 检查目标")
        inspect.clicked.connect(workspace.inspect_rebuild_target)
        right.body.addWidget(inspect)
        split.addWidget(right)
        split.setSizes([760, 440])

    def refresh(self):
        self.entries.clear()
        self.targets.clear()
        project = self.workspace.project
        if project is None:
            return
        for index, entry in enumerate(project.list_entries):
            item = QTreeWidgetItem([entry.name, entry.main_ab, entry.main_data])
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            self.entries.addTopLevelItem(item)
        for target in project.rebuild_targets:
            item = QTreeWidgetItem(
                [target.main_data, target.output_strategy, str(len(target.operations))]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, target.target_id)
            self.targets.addTopLevelItem(item)

    def _create(self):
        item = self.entries.currentItem()
        if item is not None:
            self.workspace.create_rebuild_target(
                int(item.data(0, Qt.ItemDataRole.UserRole))
            )

    def _select_target(self):
        item = self.targets.currentItem()
        if item is not None:
            self.workspace.current_rebuild_target_id = str(
                item.data(0, Qt.ItemDataRole.UserRole) or ""
            )
            target = self.workspace.current_rebuild_target()
            if target is not None:
                self.output_strategy.setCurrentIndex(
                    max(0, self.output_strategy.findData(target.output_strategy))
                )

    def _apply_strategy(self):
        target = self.workspace.current_rebuild_target()
        if target is not None:
            target.output_strategy = str(self.output_strategy.currentData())
            self.workspace.project_changed("已更新 Bundle 输出策略。")


class WorkflowRebuildDependenciesPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        left = _Panel("Bundle 依赖")
        self.dependencies = QTreeWidget()
        self.dependencies.setHeaderLabels(["相对路径", "SHA-256"])
        left.body.addWidget(self.dependencies)
        add = QPushButton("添加 Imported 依赖 Bundle")
        add.clicked.connect(workspace.add_rebuild_dependency)
        left.body.addWidget(add)
        snapshot = QPushButton("刷新只读输入快照")
        snapshot.clicked.connect(workspace.snapshot_rebuild_target)
        left.body.addWidget(snapshot)
        layout.addWidget(left, 1)
        right = _Panel("组件兼容")
        self.components = QTreeWidget()
        self.components.setHeaderLabels(["节点", "组件", "决定", "原因"])
        self.components.itemSelectionChanged.connect(self._load_decision)
        right.body.addWidget(self.components)
        decision_host = QWidget()
        decision_form = QFormLayout(decision_host)
        self.component_action = QComboBox()
        for label, value in (
            ("阻断（尚未决定）", "block"),
            ("保留原组件", "preserve"),
            ("由合法模板处理", "template_handler"),
            ("明确删除", "drop"),
        ):
            self.component_action.addItem(label, value)
        self.component_reason = QLineEdit()
        self.component_reason.setPlaceholderText("删除时必须填写原因")
        decision_form.addRow("处理方式", self.component_action)
        decision_form.addRow("原因/说明", self.component_reason)
        right.body.addWidget(decision_host)
        apply_decision = QPushButton("应用到选中组件")
        apply_decision.clicked.connect(self._apply_decision)
        right.body.addWidget(apply_decision)
        info = QLabel(
            "Transform、MeshFilter、MeshRenderer、SkinnedMeshRenderer 原生支持。未知组件必须保留、由模板处理或逐项说明删除；默认阻断。"
        )
        info.setWordWrap(True)
        right.body.addWidget(info)
        layout.addWidget(right, 1)

    def refresh(self):
        self.dependencies.clear()
        self.components.clear()
        target = self.workspace.current_rebuild_target()
        if target is None:
            return
        for path in [target.bundle_path, *target.dependency_paths]:
            self.dependencies.addTopLevelItem(
                QTreeWidgetItem(
                    [
                        path,
                        target.dependency_hashes.get(
                            path.removeprefix("Imported/"), "待快照"
                        ),
                    ]
                )
            )
        for decision in target.component_decisions:
            item = QTreeWidgetItem(
                [
                    decision.component_path,
                    decision.type_name,
                    decision.action,
                    decision.reason,
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, decision.component_path)
            item.setData(0, Qt.ItemDataRole.UserRole + 1, decision.type_name)
            self.components.addTopLevelItem(item)

    def _load_decision(self):
        item = self.components.currentItem()
        target = self.workspace.current_rebuild_target()
        if item is None or target is None:
            return
        path = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        type_name = str(item.data(0, Qt.ItemDataRole.UserRole + 1) or "")
        decision = next(
            (
                value
                for value in target.component_decisions
                if value.component_path == path and value.type_name == type_name
            ),
            None,
        )
        if decision is None:
            return
        self.component_action.setCurrentIndex(
            max(0, self.component_action.findData(decision.action))
        )
        self.component_reason.setText(decision.reason)

    def _apply_decision(self):
        item = self.components.currentItem()
        if item is None:
            return
        self.workspace.update_component_decision(
            str(item.data(0, Qt.ItemDataRole.UserRole) or ""),
            str(item.data(0, Qt.ItemDataRole.UserRole + 1) or ""),
            str(self.component_action.currentData() or "block"),
            self.component_reason.text(),
        )


class WorkflowRebuildRoundtripPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        title = QLabel("绑骨模型 glTF / FBX 往返")
        title.setStyleSheet("font-size: 22px; font-weight: 600;")
        layout.addWidget(title)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        buttons = QHBoxLayout()
        export_gltf = QPushButton("从目标导出 glTF")
        export_gltf.clicked.connect(workspace.export_rebuild_gltf)
        convert = QPushButton("使用 Blender 转换为 FBX")
        convert.clicked.connect(workspace.convert_rebuild_gltf_to_fbx)
        import_fbx = QPushButton("导入编辑后的 FBX")
        import_fbx.clicked.connect(workspace.import_fbx)
        buttons.addWidget(export_gltf)
        buttons.addWidget(convert)
        buttons.addWidget(import_fbx)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.files = QTreeWidget()
        self.files.setHeaderLabels(["文件", "用途", "状态"])
        layout.addWidget(self.files, 1)

    def refresh(self):
        self.files.clear()
        project = self.workspace.project
        target = self.workspace.current_rebuild_target()
        if project is None or target is None:
            self.summary.setText("请先选择重建目标。")
            return
        self.summary.setText(
            f"MainData：{target.main_data}\nBlender：{project.blender_path or '未配置（仍可导出 glTF）'}"
        )
        preview = project.root / "Build" / "Rebuild" / target.target_id / "Preview"
        for path in sorted(preview.glob("*")) if preview.is_dir() else []:
            self.files.addTopLevelItem(
                QTreeWidgetItem([str(path), "派生交换文件", "存在"])
            )


class WorkflowRebuildMappingPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        left = _Panel("Replace / Merge 操作")
        self.renderers = _RendererDropTree()
        self.renderers.setHeaderLabels(["目标 Renderer（可拖入 FBX）", "类型", "Mesh"])
        self.renderers.fbxDropped.connect(workspace.stage_dropped_fbx)
        self.renderers.itemSelectionChanged.connect(self._select_renderer)
        left.body.addWidget(self.renderers)
        self.operations = QTreeWidget()
        self.operations.setHeaderLabels(["类型", "目标 Renderer", "来源模型", "状态"])
        self.operations.itemSelectionChanged.connect(self._load)
        left.body.addWidget(self.operations)
        layout.addWidget(left, 1)
        right = _Panel("操作映射")
        form_host = QWidget()
        form = QFormLayout(form_host)
        self.operation_type = QComboBox()
        for label, value in (
            ("替换完整 Mesh", "replace_full"),
            ("替换子网格", "replace_submesh"),
            ("合并 Renderer", "merge_renderer"),
            ("合并子网格", "merge_submeshes"),
        ):
            self.operation_type.addItem(label, value)
        self.target_renderer = QComboBox()
        self.target_renderer.setEditable(True)
        self.source_asset = QComboBox()
        self.source_renderer = QLineEdit()
        self.target_submesh = QSpinBox()
        self.target_submesh.setRange(-1, 999)
        self.target_submesh.setValue(-1)
        self.source_submesh = QSpinBox()
        self.source_submesh.setRange(-1, 999)
        self.source_submesh.setValue(-1)
        for label, widget in (
            ("操作", self.operation_type),
            ("目标 Renderer 路径", self.target_renderer),
            ("来源 FBX", self.source_asset),
            ("来源 Renderer 路径", self.source_renderer),
            ("目标子网格", self.target_submesh),
            ("来源子网格", self.source_submesh),
        ):
            form.addRow(label, widget)
        right.body.addWidget(form_host)
        add = QPushButton("添加操作")
        add.clicked.connect(self._add)
        remove = QPushButton("删除选中操作")
        remove.clicked.connect(self._remove)
        right.body.addWidget(add)
        right.body.addWidget(remove)
        right.body.addStretch(1)
        layout.addWidget(right, 1)

    def refresh(self):
        self.renderers.clear()
        self.operations.clear()
        self.source_asset.clear()
        self.target_renderer.clear()
        project = self.workspace.project
        target = self.workspace.current_rebuild_target()
        if project is None or target is None:
            return
        inspection = project.build_options.get("rebuild_inspections", {}).get(
            target.target_id, {}
        )
        for renderer in inspection.get("renderers", []) or []:
            path = str(renderer.get("path") or "").strip()
            if path and self.target_renderer.findText(path) < 0:
                self.target_renderer.addItem(path)
                item = QTreeWidgetItem(
                    [
                        path,
                        str(renderer.get("rendererType") or ""),
                        str(renderer.get("meshName") or ""),
                    ]
                )
                item.setData(0, Qt.ItemDataRole.UserRole, path)
                self.renderers.addTopLevelItem(item)
        for asset in project.assets:
            if asset.kind == "model":
                self.source_asset.addItem(
                    asset.name or Path(asset.source_path).stem, asset.resource_id
                )
        for operation in target.operations:
            item = QTreeWidgetItem(
                [
                    operation.operation_type,
                    operation.target_renderer_path,
                    operation.source_asset_id,
                    "启用" if operation.enabled else "禁用",
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, operation.operation_id)
            self.operations.addTopLevelItem(item)

    def _add(self):
        self.workspace.add_mesh_operation(
            str(self.operation_type.currentData()),
            self.target_renderer.currentText(),
            str(self.source_asset.currentData() or ""),
            self.source_renderer.text(),
            self.target_submesh.value(),
            self.source_submesh.value(),
        )

    def _remove(self):
        item = self.operations.currentItem()
        if item is not None:
            self.workspace.remove_mesh_operation(
                str(item.data(0, Qt.ItemDataRole.UserRole) or "")
            )

    def _select_renderer(self):
        item = self.renderers.currentItem()
        if item is not None:
            self.target_renderer.setCurrentText(
                str(item.data(0, Qt.ItemDataRole.UserRole) or item.text(0))
            )

    def _load(self):
        item = self.operations.currentItem()
        target = self.workspace.current_rebuild_target()
        if item is None or target is None:
            return
        operation_id = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        operation = next(
            (
                value
                for value in target.operations
                if value.operation_id == operation_id
            ),
            None,
        )
        if operation is None:
            return
        self.operation_type.setCurrentIndex(
            max(0, self.operation_type.findData(operation.operation_type))
        )
        self.target_renderer.setCurrentText(operation.target_renderer_path)
        source_index = self.source_asset.findData(operation.source_asset_id)
        if source_index >= 0:
            self.source_asset.setCurrentIndex(source_index)
        self.source_renderer.setText(operation.source_renderer_path)
        self.target_submesh.setValue(operation.target_submesh)
        self.source_submesh.setValue(operation.source_submesh)


class WorkflowRebuildTransferPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        left = _Panel("操作")
        self.operations = QTreeWidget()
        self.operations.setHeaderLabels(["类型", "Renderer"])
        self.operations.itemSelectionChanged.connect(self._load)
        left.body.addWidget(self.operations)
        layout.addWidget(left, 1)
        right = _Panel("迁移策略")
        host = QWidget()
        form = QFormLayout(host)
        self.normals = QComboBox()
        for label, value in (
            ("使用导入值", "source"),
            ("最近顶点复制", "target_nearest"),
            ("按顺序复制", "target_order"),
            ("重新计算", "recalculate"),
        ):
            self.normals.addItem(label, value)
        self.bones = QComboBox()
        for label, value in (
            ("按骨名使用导入权重", "source_by_name"),
            ("最近顶点复制", "target_nearest"),
            ("按顺序复制", "target_order"),
        ):
            self.bones.addItem(label, value)
        self.blend = QComboBox()
        for label, value in (
            ("发现目标 BlendShape 时阻断", "block"),
            ("使用来源 BlendShape", "source"),
            ("同拓扑保留目标", "preserve_target_order"),
        ):
            self.blend.addItem(label, value)
        self.distance = QDoubleSpinBox()
        self.distance.setDecimals(6)
        self.distance.setRange(0.0, 100000.0)
        form.addRow("法线/切线", self.normals)
        form.addRow("骨骼/权重", self.bones)
        form.addRow("BlendShape", self.blend)
        form.addRow("最近迁移最大距离（0=不限）", self.distance)
        right.body.addWidget(host)
        apply_button = QPushButton("应用迁移策略")
        apply_button.clicked.connect(self._apply)
        right.body.addWidget(apply_button)
        right.body.addStretch(1)
        layout.addWidget(right, 1)
        self.current_operation_id = ""

    def refresh(self):
        self.operations.clear()
        target = self.workspace.current_rebuild_target()
        if target is None:
            return
        for operation in target.operations:
            item = QTreeWidgetItem(
                [operation.operation_type, operation.target_renderer_path]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, operation.operation_id)
            self.operations.addTopLevelItem(item)

    def _load(self):
        item = self.operations.currentItem()
        target = self.workspace.current_rebuild_target()
        if item is None or target is None:
            return
        self.current_operation_id = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        operation = next(
            (
                value
                for value in target.operations
                if value.operation_id == self.current_operation_id
            ),
            None,
        )
        if operation is None:
            return
        self.normals.setCurrentIndex(
            max(0, self.normals.findData(operation.transfer.normal_strategy))
        )
        self.bones.setCurrentIndex(
            max(0, self.bones.findData(operation.transfer.bone_strategy))
        )
        self.blend.setCurrentIndex(
            max(0, self.blend.findData(operation.transfer.blend_shape_policy))
        )
        self.distance.setValue(operation.transfer.nearest_max_distance)

    def _apply(self):
        self.workspace.update_transfer_policy(
            self.current_operation_id,
            str(self.normals.currentData()),
            str(self.bones.currentData()),
            str(self.blend.currentData()),
            self.distance.value(),
        )


class WorkflowRebuildComparePage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        buttons = QHBoxLayout()
        analyze = QPushButton("生成 Replace/Merge 差异预览")
        analyze.clicked.connect(workspace.analyze_rebuild_replacement)
        original = QPushButton("查看原始")
        original.clicked.connect(lambda: workspace.show_rebuild_preview("original"))
        result = QPushButton("查看结果")
        result.clicked.connect(lambda: workspace.show_rebuild_preview("result"))
        overlay = QPushButton("叠加对照")
        overlay.clicked.connect(lambda: workspace.show_rebuild_preview("overlay"))
        for button in (analyze, original, result, overlay):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        layout.addWidget(self.report, 1)

    def refresh(self):
        target = self.workspace.current_rebuild_target()
        if target is None:
            self.report.setPlainText("请先选择重建目标。")
            return
        self.report.setPlainText(
            f"目标：{target.main_data}\n操作：{len(target.operations)}\n输入指纹：{target.artifact.input_fingerprint or '尚未预览'}\n"
            f"预览报告：{target.artifact.preview_report or '无'}\n输出：{target.artifact.output_bundle or '尚未构建'}\n验证：{'通过' if target.artifact.verified else '未通过'}"
        )


class WorkflowValidationPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        self.summary = QLabel("尚未校验")
        header.addWidget(self.summary)
        self.policy = QLabel()
        self.policy.setStyleSheet("color: #9fb3ca;")
        header.addWidget(self.policy)
        header.addStretch(1)
        run = QPushButton("运行完整校验")
        run.clicked.connect(workspace.validate_current_project)
        header.addWidget(run)
        fix = QPushButton("转到并修复")
        fix.clicked.connect(self._fix)
        header.addWidget(fix)
        layout.addLayout(header)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["级别", "步骤", "代码", "说明", "对象/路径", "字段"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

    def show_diagnostics(self, diagnostics):
        self.table.setRowCount(0)
        errors = warnings = 0
        for diagnostic in diagnostics:
            row = self.table.rowCount()
            self.table.insertRow(row)
            severity_text = {"error": "阻断", "warning": "警告", "info": "提示"}.get(
                diagnostic.severity, diagnostic.severity
            )
            values = (
                severity_text,
                diagnostic.step,
                diagnostic.code,
                diagnostic.message,
                diagnostic.path or diagnostic.resource_id,
                diagnostic.field,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(
                    Qt.ItemDataRole.UserRole, diagnostic.fix_target or diagnostic.step
                )
                item.setForeground(QBrush(QColor("#edf2f7")))
                if column == 0 and diagnostic.severity == "error":
                    item.setBackground(QBrush(QColor("#5a2630")))
                elif column == 0 and diagnostic.severity == "warning":
                    item.setBackground(QBrush(QColor("#59491f")))
                self.table.setItem(row, column, item)
            errors += diagnostic.severity == "error"
            warnings += diagnostic.severity == "warning"
        self.summary.setText(f"阻断 {errors} · 警告 {warnings}")

    def _fix(self):
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        if item is not None:
            self.workspace.workflow_shell.go_to_step(
                str(item.data(Qt.ItemDataRole.UserRole) or "validation")
            )

    def refresh(self):
        project = self.workspace.project
        self.policy.setText(
            "兼容校验：旧格式和混合类别只提示，不阻止重新打包。"
            if project is not None and project.workflow.mode == "safe_edit"
            else "损坏导向校验：模板旧 GUID/ID 等不规范内容只警告；保护节点、引用、骨骼和回读失败才阻断。"
            if project is not None and project.workflow.mode == "template_retarget"
            else "严格校验：用于新建和 Unity 重建项目。"
        )
        self.show_diagnostics(self.workspace.last_diagnostics)


class WorkflowBuildPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        title = QLabel("构建、安装与游戏验证")
        title.setStyleSheet("font-size: 22px; font-weight: 600;")
        layout.addWidget(title)
        self.readiness = QLabel()
        self.readiness.setWordWrap(True)
        layout.addWidget(self.readiness)
        self.build_button = QPushButton("开始构建 zipmod")
        self.build_button.setMinimumHeight(46)
        self.build_button.clicked.connect(workspace.build_current_project)
        layout.addWidget(self.build_button)
        self.output = QLabel()
        self.output.setWordWrap(True)
        layout.addWidget(self.output)
        buttons = QHBoxLayout()
        self.install_button = QPushButton("安装构建副本")
        self.install_button.clicked.connect(workspace.install_current_build)
        verify = QPushButton("读取 Sideloader 日志")
        verify.clicked.connect(workspace.validate_game_logs)
        buttons.addWidget(self.install_button)
        buttons.addWidget(verify)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(1)

    def refresh(self):
        project = self.workspace.project
        if project is None:
            return
        diagnostics = self.workspace.readiness_diagnostics(include_conflicts=False)
        errors = [item for item in diagnostics if item.severity == "error"]
        self.build_button.setEnabled(not errors and not self.workspace.task_running())
        self.readiness.setText(
            "构建就绪校验通过。"
            if not errors
            else f"当前有 {len(errors)} 个阻断项，构建已锁定。请到“校验”页逐项修复。"
        )
        last = project.build_options.get("last_successful_build") or {}
        path = str(last.get("output_path") or "")
        output_hash = str(last.get("output_sha256") or "")
        current = project_input_fingerprint(project)
        fresh = bool(
            path and Path(path).is_file() and last.get("input_fingerprint") == current
        )
        self.install_button.setEnabled(fresh and not self.workspace.task_running())
        self.output.setText(
            f"最后成功产物\n{path}\n\nSHA-256\n{output_hash or '无记录'}\n\n状态：{'可安装' if fresh else '无产物或项目已在构建后发生变化'}"
        )


class WorkflowShell(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.project = None
        self.steps: tuple[StepDefinition, ...] = NEW_BUILD_STEPS
        self.step_buttons: dict[str, QPushButton] = {}
        self.page_by_name: dict[str, QWidget] = {}
        self.current_step = "project"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(3)

        header = QFrame()
        header.setObjectName("WorkflowHeader")
        header_layout = QHBoxLayout(header)
        self.project_label = QLabel("未打开项目")
        self.project_label.setObjectName("WorkflowProjectTitle")
        self.mode_label = QLabel()
        self.unity_label = QLabel()
        self.issue_label = QLabel()
        header_layout.addWidget(self.project_label)
        header_layout.addWidget(self.mode_label)
        header_layout.addStretch(1)
        header_layout.addWidget(self.unity_label)
        header_layout.addWidget(self.issue_label)
        layout.addWidget(header)

        self.step_bar = QFrame()
        self.step_bar.setObjectName("WorkflowStepBar")
        self.step_layout = QHBoxLayout(self.step_bar)
        self.step_layout.setContentsMargins(2, 2, 2, 2)
        self.step_layout.setSpacing(2)
        layout.addWidget(self.step_bar)

        self.stack = QStackedWidget()
        from .template_workflow import (
            TemplateBuildPage,
            TemplateContractPage,
            TemplateFbxPage,
            TemplateMaterialPage,
            TemplateMetadataPage,
            TemplateRendererPage,
            TemplateSkeletonPage,
            TemplateSourcePage,
        )

        pages = {
            "project": WorkflowProjectPage(workspace),
            "source": WorkflowSourcePage(workspace),
            "model": WorkflowModelPage(workspace),
            "prefab": WorkflowPrefabPage(workspace),
            "material": WorkflowMaterialPage(workspace),
            "list": WorkflowListPage(workspace),
            "scope": WorkflowScopePage(workspace),
            "safe_edit": WorkflowSafeEditPage(workspace),
            "rebuild_target": WorkflowRebuildTargetPage(workspace),
            "rebuild_dependencies": WorkflowRebuildDependenciesPage(workspace),
            "rebuild_roundtrip": WorkflowRebuildRoundtripPage(workspace),
            "rebuild_mapping": WorkflowRebuildMappingPage(workspace),
            "rebuild_transfer": WorkflowRebuildTransferPage(workspace),
            "rebuild_compare": WorkflowRebuildComparePage(workspace),
            "validation": WorkflowValidationPage(workspace),
            "build": WorkflowBuildPage(workspace),
            "template_source": TemplateSourcePage(workspace),
            "template_contract": TemplateContractPage(workspace),
            "template_fbx": TemplateFbxPage(workspace),
            "template_skeleton": TemplateSkeletonPage(workspace),
            "template_renderer": TemplateRendererPage(workspace),
            "template_material": TemplateMaterialPage(workspace),
            "template_metadata": TemplateMetadataPage(workspace),
            "template_build": TemplateBuildPage(workspace),
        }
        self.page_by_name = pages
        for page in pages.values():
            self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)

        footer = QFrame()
        footer.setObjectName("WorkflowFooter")
        footer_layout = QHBoxLayout(footer)
        self.previous_button = QPushButton("‹ 上一步")
        self.previous_button.clicked.connect(self.previous)
        save_button = QPushButton("保存")
        save_button.clicked.connect(workspace.save_project)
        validate_button = QPushButton("校验当前步骤")
        validate_button.clicked.connect(self.validate_current)
        self.footer_issue = QLabel("阻断 0")
        self.next_button = QPushButton("下一步 ›")
        self.next_button.clicked.connect(self.next)
        footer_layout.addWidget(self.previous_button)
        footer_layout.addWidget(save_button)
        footer_layout.addWidget(validate_button)
        footer_layout.addStretch(1)
        footer_layout.addWidget(self.footer_issue)
        footer_layout.addWidget(self.next_button)
        layout.addWidget(footer)

        self.drawer = QFrame()
        self.drawer.setObjectName("WorkflowTaskDrawer")
        drawer_layout = QVBoxLayout(self.drawer)
        drawer_header = QHBoxLayout()
        self.task_status = QLabel("无正在运行的任务")
        self.cancel_button = QPushButton("取消任务")
        self.cancel_button.clicked.connect(workspace.cancel_task)
        self.cancel_button.setEnabled(False)
        self.collapse_button = QPushButton("收起")
        self.collapse_button.clicked.connect(lambda: self.drawer.setVisible(False))
        drawer_header.addWidget(self.task_status)
        drawer_header.addStretch(1)
        drawer_header.addWidget(self.cancel_button)
        drawer_header.addWidget(self.collapse_button)
        drawer_layout.addLayout(drawer_header)
        self.progress = QProgressBar()
        drawer_layout.addWidget(self.progress)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumHeight(150)
        drawer_layout.addWidget(self.console)
        self.drawer.hide()
        layout.addWidget(self.drawer)

    @property
    def model_page(self) -> WorkflowModelPage:
        if (
            self.project is not None
            and self.project.workflow.mode in {"template_retarget", "bundle_retarget"}
        ):
            return self.page_by_name["template_renderer"]  # type: ignore[return-value]
        return self.page_by_name["model"]  # type: ignore[return-value]

    @property
    def validation_page(self) -> WorkflowValidationPage:
        return self.page_by_name["validation"]  # type: ignore[return-value]

    def set_project(self, project):
        self.project = project
        self.steps = (
            TEMPLATE_RETARGET_STEPS
            if project.workflow.mode == "template_retarget"
            else BUNDLE_RETARGET_STEPS
            if project.workflow.mode == "bundle_retarget"
            else SAFE_EDIT_STEPS
            if project.workflow.mode == "safe_edit"
            else REBUILD_STEPS
            if project.workflow.mode == "rebuild_imported"
            else NEW_BUILD_STEPS
        )
        self._rebuild_steps()
        wanted = project.workflow.current_step
        if wanted not in {item.key for item in self.steps}:
            wanted = self.steps[0].key
        self.go_to_step(wanted, save=False)
        self.refresh()

    def _rebuild_steps(self):
        while self.step_layout.count():
            item = self.step_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.step_buttons.clear()
        for definition in self.steps:
            button = QPushButton(definition.label)
            button.setCheckable(True)
            button.clicked.connect(
                lambda _checked=False, key=definition.key: self.go_to_step(key)
            )
            self.step_layout.addWidget(button, 1)
            self.step_buttons[definition.key] = button

    def go_to_step(self, key: str, *, save: bool = True):
        definition = next(
            (item for item in self.steps if item.key == key or item.page == key), None
        )
        if definition is None:
            definition = next(
                (item for item in self.steps if item.key == "validation"), self.steps[0]
            )
        self.current_step = definition.key
        for step_key, button in self.step_buttons.items():
            button.setChecked(step_key == definition.key)
        page = self.page_by_name[definition.page]
        self.stack.setCurrentWidget(page)
        self.workspace.update_inspector_context(definition.page)
        self.workspace.update_step_context(definition.key, definition.page)
        editor_tabs = getattr(self.workspace, "editor_tabs", None)
        if editor_tabs is not None:
            editor_tabs.setCurrentWidget(self)
        if hasattr(page, "refresh"):
            page.refresh()
        if definition.page in {"template_material", "material"}:
            self.workspace.ensure_texture_index_async()
            bottom_dock = getattr(self.workspace, "bottom_dock", None)
            bottom_tabs = getattr(self.workspace, "bottom_tabs", None)
            texture_browser = getattr(self.workspace, "texture_browser", None)
            if bottom_dock is not None:
                bottom_dock.show()
                bottom_dock.raise_()
            if bottom_tabs is not None and texture_browser is not None:
                bottom_tabs.setCurrentWidget(texture_browser)
        elif definition.page in {"validation", "template_build", "build"}:
            bottom_dock = getattr(self.workspace, "bottom_dock", None)
            bottom_tabs = getattr(self.workspace, "bottom_tabs", None)
            if bottom_dock is not None:
                bottom_dock.show()
                bottom_dock.raise_()
            if bottom_tabs is not None:
                bottom_tabs.setCurrentWidget(
                    self.workspace.validation_table
                    if definition.page == "validation"
                    else self.workspace.build_page
                )
        if self.project is not None and save:
            self.project.workflow.current_step = definition.key
            save_mod_project(self.project)
        self.refresh_header()

    def previous(self):
        index = next(
            (i for i, item in enumerate(self.steps) if item.key == self.current_step), 0
        )
        self.go_to_step(self.steps[max(0, index - 1)].key)

    def next(self):
        self.validate_current()
        index = next(
            (i for i, item in enumerate(self.steps) if item.key == self.current_step), 0
        )
        self.go_to_step(self.steps[min(len(self.steps) - 1, index + 1)].key)

    def validate_current(self):
        diagnostics = self.workspace.readiness_diagnostics(include_conflicts=False)
        relevant = [
            item
            for item in diagnostics
            if item.step in {self.current_step, self._current_page_name()}
        ]
        self.workspace.last_diagnostics = diagnostics
        self.validation_page.show_diagnostics(diagnostics)
        self.footer_issue.setText(
            f"当前步骤阻断 {sum(item.severity == 'error' for item in relevant)}"
        )
        self.refresh_header()

    def _current_page_name(self) -> str:
        return next(
            (item.page for item in self.steps if item.key == self.current_step),
            self.current_step,
        )

    def refresh(self):
        if self.project is None:
            return
        for page in self.page_by_name.values():
            if hasattr(page, "refresh"):
                page.refresh()
        self.refresh_header()

    def refresh_header(self):
        project = self.project
        if project is None:
            return
        diagnostics = self.workspace.readiness_diagnostics(include_conflicts=False)
        errors = sum(item.severity == "error" for item in diagnostics)
        warnings = sum(item.severity == "warning" for item in diagnostics)
        self.project_label.setText(project.manifest.name or "未命名 Mod")
        mode = {
            "new_build": "新建构建",
            "safe_edit": "安全编辑·兼容校验",
            "rebuild_imported": "Unity 重建",
            "template_retarget": "模板换芯",
            "bundle_retarget": "无 Unity Bundle 换芯",
        }.get(project.workflow.mode, project.workflow.mode)
        self.mode_label.setText(
            f"{project.target_game.upper()} · {project.mod_type} · {mode}"
        )
        from core.koi_mod_studio import validate_unity_environment

        needs_unity = project.workflow.mode == "template_retarget" or (
            project.workflow.mode != "safe_edit"
            and project.workflow.mode != "bundle_retarget"
            and any(asset.kind == "model" for asset in project.assets)
        )
        environment = (
            validate_unity_environment(project, probe_editor=False)
            if needs_unity
            else None
        )
        self.unity_label.setText(
            "无需 Unity"
            if project.workflow.mode == "bundle_retarget"
            else ("Unity ✓" if environment is None or environment.ok else "Unity 未就绪")
        )
        self.issue_label.setText(f"阻断 {errors} · 警告 {warnings}")
        self.footer_issue.setText(f"阻断 {errors}")
        for definition in self.steps:
            button = self.step_buttons.get(definition.key)
            if button is None:
                continue
            step_errors = sum(
                item.severity == "error"
                and item.step in {definition.key, definition.page}
                for item in diagnostics
            )
            step_warnings = sum(
                item.severity == "warning"
                and item.step in {definition.key, definition.page}
                for item in diagnostics
            )
            base = definition.label
            button.setText(
                f"{base}  !{step_errors}"
                if step_errors
                else (f"{base}  ~{step_warnings}" if step_warnings else f"{base}  ✓")
            )
        build_page = (
            self.page_by_name["template_build"]
            if project.workflow.mode == "template_retarget"
            else self.page_by_name["build"]
        )
        build_page.refresh()
        update_status = getattr(self.workspace, "_update_workspace_status", None)
        if callable(update_status):
            update_status(diagnostics, environment)

    def show_task(self, message: str, *, running: bool = True):
        self.drawer.setVisible(running)
        self.task_status.setText(message)
        self.cancel_button.setEnabled(running)
        self.progress.setRange(0, 0 if running else 1)
        if not running:
            self.progress.setValue(1)

    def append_log(self, message: str):
        self.console.appendPlainText(message)
