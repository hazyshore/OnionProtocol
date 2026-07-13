from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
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
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.koi_mod_studio import CATEGORY_PROFILES, MaterialBinding, project_input_fingerprint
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


class _Panel(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("WorkflowPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        heading = QLabel(title)
        heading.setObjectName("WorkflowPanelTitle")
        layout.addWidget(heading)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 4, 0, 0)
        layout.addLayout(self.body, 1)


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
        mode = {"new_build": "新建并构建", "safe_edit": "既有 Mod 安全编辑", "rebuild_imported": "既有 Mod Unity 重建"}.get(project.workflow.mode, project.workflow.mode)
        self.identity.setText(f"{manifest.name}\n\n{project.target_game.upper()} · {project.mod_type}\n{mode}")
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
        project.manifest.migration_guids = [item.strip() for item in self.migrations.text().split(",") if item.strip()]
        project.target_game = str(self.game.currentData())
        project.mod_type = str(self.mod_type.currentData())
        project.manifest.game = "KoikatsuSunshine" if project.target_game == "kks" else "Koikatu"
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
            bundles = [path for path in imported.rglob("*") if path.is_file() and path.suffix.casefold() in {".unity3d", ".bundle", ".assetbundle", ".assets"}]
            bundle_root = QTreeWidgetItem(["Imported Bundle", "只读来源", str(len(bundles))])
            self.tree.addTopLevelItem(bundle_root)
            for path in sorted(bundles, key=lambda item: item.as_posix().casefold()):
                item = QTreeWidgetItem([path.relative_to(imported).as_posix(), "Bundle", "可分析"])
                item.setData(0, Qt.ItemDataRole.UserRole, str(path))
                bundle_root.addChild(item)
            bundle_root.setExpanded(True)
            self.summary.setText(f"安全编辑来源\n{Path(project.source_zipmod).name}\n\nBundle：{len(bundles)}\n列表：{len(project.list_entries)}")
        asset_root = QTreeWidgetItem(["项目资源", "工作区", str(len(project.assets))])
        self.tree.addTopLevelItem(asset_root)
        for asset in project.assets:
            path = project.owned_path(asset.source_path)
            item = QTreeWidgetItem([asset.name or path.name, asset.kind, "存在" if path.is_file() else "缺失"])
            item.setData(0, Qt.ItemDataRole.UserRole + 1, asset.resource_id)
            asset_root.addChild(item)
        asset_root.setExpanded(True)
        if not project.source_zipmod:
            self.summary.setText(f"模型与贴图必须复制到隔离工作区。\n当前资源：{len(project.assets)}")
        self._refresh_environment()

    def _refresh_environment(self):
        project = self.workspace.project
        if project is None:
            return
        from core.koi_mod_studio import validate_unity_environment
        status = validate_unity_environment(project)
        self.detail.setText(
            f"期望 Unity：{status.expected_version}\n检测版本：{status.detected_version or '未知'}\n"
            f"Editor：{status.editor_path or '未配置'}\n模板：{status.template_path or '未配置'}\n\n"
            + ("环境检查通过。" if status.ok else "\n".join(status.messages))
        )

    def _selection_changed(self):
        item = self.tree.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        if value:
            self.detail.setText(f"选中 Bundle\n{value}\n\n来源保持只读；深度分析结果写入 Build/Analysis。")

    def _analyze_bundle(self):
        item = self.tree.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        if value:
            self.workspace.analyze_bundle(Path(str(value)))


class WorkflowModelPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        objects = _Panel("模型对象")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["对象", "类型"])
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        objects.body.addWidget(self.tree)
        analyze = QPushButton("重新分析")
        analyze.clicked.connect(workspace.analyze_models)
        objects.body.addWidget(analyze)
        deep = QPushButton("深度分析选中 Bundle")
        deep.clicked.connect(self._analyze_selected_bundle)
        objects.body.addWidget(deep)
        split.addWidget(objects)

        scene = _Panel("Scene · Z-up")
        toolbar = QHBoxLayout()
        for text, callback in (("聚焦全部", workspace.viewer_reset), ("聚焦选中", workspace.viewer_focus_selected), ("截图", workspace.save_scene_screenshot)):
            button = QPushButton(text)
            button.clicked.connect(callback)
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        scene.body.addLayout(toolbar)
        self.scene_host = QWidget()
        self.scene_layout = QVBoxLayout(self.scene_host)
        self.scene_layout.setContentsMargins(0, 0, 0, 0)
        self.placeholder = QLabel("选择 Imported Bundle 或使用匹配 Unity 分析 FBX 后显示场景。")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.scene_layout.addWidget(self.placeholder)
        scene.body.addWidget(self.scene_host, 1)
        split.addWidget(scene)

        diagnostics = _Panel("模型诊断")
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        diagnostics.body.addWidget(self.detail)
        split.addWidget(diagnostics)
        split.setSizes([270, 700, 330])

    def attach_viewer(self, viewer):
        if self.placeholder is not None:
            self.placeholder.hide()
        if self.scene_layout.indexOf(viewer) < 0:
            self.scene_layout.addWidget(viewer)
        viewer.show()

    def refresh(self):
        self.tree.clear()
        project = self.workspace.project
        if project is None:
            return
        analysis = self.workspace.current_analysis or {}
        models = analysis.get("models") or []
        for asset in project.assets:
            if asset.kind != "model":
                continue
            root = QTreeWidgetItem([asset.name or Path(asset.source_path).stem, "模型"])
            root.setData(0, Qt.ItemDataRole.UserRole, asset.resource_id)
            self.tree.addTopLevelItem(root)
            model = next((item for item in models if item.get("assetName") == asset.name), None)
            if model:
                for renderer in model.get("renderers") or []:
                    renderer_item = QTreeWidgetItem([renderer.get("path", ""), renderer.get("rendererType", "Renderer")])
                    renderer_item.setData(0, Qt.ItemDataRole.UserRole + 2, renderer.get("meshName", ""))
                    root.addChild(renderer_item)
                for bone in model.get("bones") or []:
                    root.addChild(QTreeWidgetItem([str(bone), "Bone"]))
            root.setExpanded(True)
        if not project.assets and project.list_entries:
            for index, entry in enumerate(project.list_entries):
                item = QTreeWidgetItem([entry.name, entry.category])
                item.setData(0, Qt.ItemDataRole.UserRole + 1, index)
                self.tree.addTopLevelItem(item)
        self._show_analysis_summary()

    def _show_analysis_summary(self):
        analysis = self.workspace.current_analysis or {}
        lines = []
        for model in analysis.get("models") or []:
            lines.append(f"{model.get('assetName', '模型')}")
            lines.append(f"  Renderer：{len(model.get('renderers') or [])}")
            lines.append(f"  Mesh：{len(model.get('meshes') or [])}")
            lines.append(f"  骨骼：{len(model.get('bones') or [])}")
            for mesh in model.get("meshes") or []:
                lines.append(
                    f"  {mesh.get('name')}: {mesh.get('vertexCount', 0)} 顶点 / {mesh.get('triangleCount', 0)} 三角面 / {mesh.get('subMeshCount', 0)} 子网格"
                )
        self.detail.setPlainText("\n".join(lines) or "尚无结构化模型分析。")

    def _selection_changed(self):
        project = self.workspace.project
        item = self.tree.currentItem()
        entry_index = item.data(0, Qt.ItemDataRole.UserRole + 1) if item else None
        mesh_name = str(item.data(0, Qt.ItemDataRole.UserRole + 2) or "") if item else ""
        if mesh_name:
            self.workspace.viewer_focus_name(mesh_name)
            return
        if project is not None and entry_index is not None:
            try:
                entry = project.list_entries[int(entry_index)]
            except (ValueError, IndexError, TypeError):
                return
            bundle = self.workspace._bundle_path_for_list_entry(entry)
            if bundle is not None:
                self.workspace._start_bundle_preview(bundle, root_name=entry.main_data)

    def _analyze_selected_bundle(self):
        project = self.workspace.project
        item = self.tree.currentItem()
        entry_index = item.data(0, Qt.ItemDataRole.UserRole + 1) if item else None
        if project is None or entry_index is None:
            return
        try:
            entry = project.list_entries[int(entry_index)]
        except (ValueError, IndexError, TypeError):
            return
        bundle = self.workspace._bundle_path_for_list_entry(entry)
        if bundle is not None:
            self.workspace.analyze_bundle(bundle)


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
        for label, widget in (("Bundle", self.bundle), ("MainData / Prefab", self.prefab), ("Layer", self.layer), ("饰品挂点", self.attachment), ("必需骨骼", self.bones), ("Position", self.position), ("Rotation", self.rotation), ("Scale", self.scale)):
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
            item.addChild(QTreeWidgetItem(["N_move" if project.mod_type == "accessory" else asset.name, "生成节点"]))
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
        return next((asset for asset in project.assets if asset.resource_id == resource_id), None) if project else None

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
        asset.required_bones = [item.strip() for item in self.bones.text().split(",") if item.strip()]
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
        self.table.setHorizontalHeaderLabels(["Renderer", "槽", "源材质", "Shader", "贴图属性", "贴图"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.itemSelectionChanged.connect(self._load_binding)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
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
        for label, widget in (("Renderer 路径", self.renderer), ("槽索引", self.slot), ("源材质", self.material), ("Shader", self.shader), ("贴图属性", self.property_name), ("贴图", self.texture), ("Float 属性", self.float_properties), ("Color 属性", self.color_properties)):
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
        selected = self.assets.currentItem().data(0, Qt.ItemDataRole.UserRole) if self.assets.currentItem() else ""
        self.assets.clear()
        self.texture.clear()
        self.texture.addItem("不设置", "")
        project = self.workspace.project
        if project is None:
            return
        for asset in project.assets:
            if asset.kind == "texture":
                self.texture.addItem(asset.name or Path(asset.source_path).name, asset.source_path)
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
        return next((asset for asset in project.assets if asset.resource_id == resource_id), None) if project else None

    def refresh_bindings(self):
        self.table.setRowCount(0)
        asset = self._asset()
        if asset is None:
            return
        for binding in asset.material_bindings:
            texture_property, texture_path = next(iter(binding.texture_slots.items()), ("", ""))
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = (binding.renderer_path, binding.slot_index, binding.source_material, binding.shader, texture_property, texture_path)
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
        property_name, texture_path = next(iter(binding.texture_slots.items()), ("_MainTex", ""))
        self.property_name.setText(property_name)
        self.float_properties.setText("; ".join(f"{key}={value}" for key, value in binding.float_properties.items()))
        self.color_properties.setText("; ".join(f"{key}={','.join(str(item) for item in value)}" for key, value in binding.color_properties.items()))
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
            texture_slots={self.property_name.text().strip() or "_MainTex": str(self.texture.currentData())} if self.texture.currentData() else {},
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
        if project is None or asset is None or not (0 <= row < len(asset.material_bindings)):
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
        self.table.setHorizontalHeaderLabels(["类别", "ID", "名称", "MainAB", "MainData", "ThumbAB", "ThumbTex"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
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
            values = (entry.category, entry.item_id, entry.name, entry.main_ab, entry.main_data, entry.thumb_ab, entry.thumb_tex)
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))
        self.thumbnail.setText("未设置缩略图")
        if project.thumbnail_path:
            path = project.owned_path(project.thumbnail_path)
            if path.is_file():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    self.thumbnail.setPixmap(pixmap.scaled(240, 240, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        allowed = [profile.label for key, profile in CATEGORY_PROFILES.items() if self._category_allowed(key, project.mod_type)]
        self.summary.setText(f"条目：{len(project.list_entries)}\n允许类别：{'、'.join(allowed)}\n\nMainAB/MainData 必须指向项目内实际 Bundle 和 Prefab。")

    @staticmethod
    def _category_allowed(category: str, mod_type: str) -> bool:
        if mod_type == "accessory":
            return category.startswith("accessory_")
        if mod_type == "hair":
            return category.startswith("hair_")
        return category in {"top", "bottom", "bra", "shorts", "gloves", "pantyhose", "socks", "shoes"}


class WorkflowScopePage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(90, 50, 90, 50)
        title = QLabel("选择既有 Mod 的编辑路线")
        title.setStyleSheet("font-size: 22px; font-weight: 600;")
        layout.addWidget(title)
        safe = QLabel("安全编辑：manifest、ChaListData、缩略图、已有 Material 属性和 Texture2D。不会修改 Mesh、Shader、对象表或 PathID。")
        safe.setWordWrap(True)
        layout.addWidget(safe)
        keep = QPushButton("继续安全编辑")
        keep.clicked.connect(lambda: self._set_mode("safe_edit"))
        layout.addWidget(keep)
        rebuild = QLabel("Unity 重建：将来源资源导出到工作区，通过匹配 Unity 和合法模板重新构建目标 Bundle。")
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
        project.workflow.current_step = "source" if mode == "rebuild_imported" else "scope"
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
        self.table.setHorizontalHeaderLabels(["状态", "Bundle", "类型", "对象", "PathID", "属性/替换"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        left.body.addWidget(self.table)
        split.addWidget(left)
        right = _Panel("安全编辑")
        info = QLabel("仅允许修改已有 Material 属性或替换已有 Texture2D。操作先进入清单，应用后写到 Build/Edited 并重新打开验证。")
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
            values = ("已应用" if operation.applied else "待处理", operation.bundle_path, operation.object_type, operation.object_name, operation.path_id, target)
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))
        analysis = getattr(self.workspace, "current_bundle_analysis", None)
        if analysis is not None:
            for record in analysis.objects:
                if record.type_name not in {"Material", "Texture2D"}:
                    continue
                item = QTreeWidgetItem([record.type_name, record.name, str(record.path_id)])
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


class WorkflowValidationPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        self.summary = QLabel("尚未校验")
        header.addWidget(self.summary)
        header.addStretch(1)
        run = QPushButton("运行完整校验")
        run.clicked.connect(workspace.validate_current_project)
        header.addWidget(run)
        fix = QPushButton("转到并修复")
        fix.clicked.connect(self._fix)
        header.addWidget(fix)
        layout.addLayout(header)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["级别", "步骤", "代码", "说明", "对象/路径", "字段"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

    def show_diagnostics(self, diagnostics):
        self.table.setRowCount(0)
        errors = warnings = 0
        for diagnostic in diagnostics:
            row = self.table.rowCount()
            self.table.insertRow(row)
            severity_text = {"error": "阻断", "warning": "警告", "info": "提示"}.get(diagnostic.severity, diagnostic.severity)
            values = (severity_text, diagnostic.step, diagnostic.code, diagnostic.message, diagnostic.path or diagnostic.resource_id, diagnostic.field)
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.ItemDataRole.UserRole, diagnostic.fix_target or diagnostic.step)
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
            self.workspace.workflow_shell.go_to_step(str(item.data(Qt.ItemDataRole.UserRole) or "validation"))

    def refresh(self):
        self.show_diagnostics(self.workspace.last_diagnostics)


class WorkflowBuildPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(70, 34, 70, 34)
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
            "构建就绪校验通过。" if not errors else f"当前有 {len(errors)} 个阻断项，构建已锁定。请到“校验”页逐项修复。"
        )
        last = project.build_options.get("last_successful_build") or {}
        path = str(last.get("output_path") or "")
        output_hash = str(last.get("output_sha256") or "")
        current = project_input_fingerprint(project)
        fresh = bool(path and Path(path).is_file() and last.get("input_fingerprint") == current)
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
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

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
        self.step_layout.setContentsMargins(6, 5, 6, 5)
        layout.addWidget(self.step_bar)

        self.stack = QStackedWidget()
        pages = {
            "project": WorkflowProjectPage(workspace),
            "source": WorkflowSourcePage(workspace),
            "model": WorkflowModelPage(workspace),
            "prefab": WorkflowPrefabPage(workspace),
            "material": WorkflowMaterialPage(workspace),
            "list": WorkflowListPage(workspace),
            "scope": WorkflowScopePage(workspace),
            "safe_edit": WorkflowSafeEditPage(workspace),
            "validation": WorkflowValidationPage(workspace),
            "build": WorkflowBuildPage(workspace),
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
        return self.page_by_name["model"]  # type: ignore[return-value]

    @property
    def validation_page(self) -> WorkflowValidationPage:
        return self.page_by_name["validation"]  # type: ignore[return-value]

    def set_project(self, project):
        self.project = project
        self.steps = SAFE_EDIT_STEPS if project.workflow.mode == "safe_edit" else NEW_BUILD_STEPS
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
            button.clicked.connect(lambda _checked=False, key=definition.key: self.go_to_step(key))
            self.step_layout.addWidget(button, 1)
            self.step_buttons[definition.key] = button

    def go_to_step(self, key: str, *, save: bool = True):
        definition = next((item for item in self.steps if item.key == key or item.page == key), None)
        if definition is None:
            definition = next((item for item in self.steps if item.key == "validation"), self.steps[0])
        self.current_step = definition.key
        for step_key, button in self.step_buttons.items():
            button.setChecked(step_key == definition.key)
        page = self.page_by_name[definition.page]
        self.stack.setCurrentWidget(page)
        if hasattr(page, "refresh"):
            page.refresh()
        if self.project is not None and save:
            self.project.workflow.current_step = definition.key
            save_mod_project(self.project)
        self.refresh_header()

    def previous(self):
        index = next((i for i, item in enumerate(self.steps) if item.key == self.current_step), 0)
        self.go_to_step(self.steps[max(0, index - 1)].key)

    def next(self):
        self.validate_current()
        index = next((i for i, item in enumerate(self.steps) if item.key == self.current_step), 0)
        self.go_to_step(self.steps[min(len(self.steps) - 1, index + 1)].key)

    def validate_current(self):
        diagnostics = self.workspace.readiness_diagnostics(include_conflicts=False)
        relevant = [item for item in diagnostics if item.step in {self.current_step, self._current_page_name()}]
        self.workspace.last_diagnostics = diagnostics
        self.validation_page.show_diagnostics(diagnostics)
        self.footer_issue.setText(f"当前步骤阻断 {sum(item.severity == 'error' for item in relevant)}")
        self.refresh_header()

    def _current_page_name(self) -> str:
        return next((item.page for item in self.steps if item.key == self.current_step), self.current_step)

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
        mode = {"new_build": "新建构建", "safe_edit": "安全编辑", "rebuild_imported": "Unity 重建"}.get(project.workflow.mode, project.workflow.mode)
        self.mode_label.setText(f"{project.target_game.upper()} · {project.mod_type} · {mode}")
        from core.koi_mod_studio import validate_unity_environment
        needs_unity = project.workflow.mode != "safe_edit" and any(asset.kind == "model" for asset in project.assets)
        environment = validate_unity_environment(project) if needs_unity else None
        self.unity_label.setText("Unity ✓" if environment is None or environment.ok else "Unity 未就绪")
        self.issue_label.setText(f"阻断 {errors} · 警告 {warnings}")
        self.footer_issue.setText(f"阻断 {errors}")
        for definition in self.steps:
            button = self.step_buttons.get(definition.key)
            if button is None:
                continue
            step_errors = sum(item.severity == "error" and item.step in {definition.key, definition.page} for item in diagnostics)
            base = definition.label
            button.setText(f"{base}  !{step_errors}" if step_errors else f"{base}  ✓")
        build_page: WorkflowBuildPage = self.page_by_name["build"]  # type: ignore[assignment]
        build_page.refresh()

    def show_task(self, message: str, *, running: bool = True):
        self.drawer.show()
        self.task_status.setText(message)
        self.cancel_button.setEnabled(running)
        self.progress.setRange(0, 0 if running else 1)
        if not running:
            self.progress.setValue(1)

    def append_log(self, message: str):
        self.console.appendPlainText(message)
