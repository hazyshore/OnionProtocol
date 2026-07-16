from __future__ import annotations

import json
import uuid
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.koi_mod_studio import safe_template_bundle_name
from .workflow import _Panel


def _button(text: str, callback) -> QPushButton:
    value = QPushButton(text)
    value.clicked.connect(callback)
    return value


class TemplateSourcePage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        source = _Panel("模板来源")
        self.summary = QLabel("尚未导入模板")
        self.summary.setWordWrap(True)
        source.body.addWidget(self.summary)
        self.select_archive = _button(
            "选择 RAR / ZIP / zipmod / Bundle",
            workspace.import_template_source_dialog,
        )
        source.body.addWidget(self.select_archive)
        self.select_folder = _button(
            "选择已解包文件夹",
            lambda: workspace.import_template_source_dialog(True),
        )
        source.body.addWidget(self.select_folder)
        self.companions = _button(
            "追加配套 CSV / XML / 缩略图",
            workspace.import_template_companions_dialog,
        )
        source.body.addWidget(self.companions)
        self.donor = _button("选择同类组件供体", workspace.import_component_donor_dialog)
        source.body.addWidget(self.donor)
        source.body.addStretch(1)
        split.addWidget(source)
        files = _Panel("模板文件与选中资源")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["路径", "角色", "状态"])
        files.body.addWidget(self.tree)
        split.addWidget(files)
        policy = _Panel("只读与环境")
        self.policy = QLabel(
            "来源模板和压缩包永不修改。所有文件先进入 Imported/TemplateSource，Unity 只读取带哈希的 Baseline 快照。"
        )
        self.policy.setWordWrap(True)
        self.environment = QLabel()
        self.environment.setWordWrap(True)
        policy.body.addWidget(self.policy)
        policy.body.addWidget(self.environment)
        policy.body.addStretch(1)
        split.addWidget(policy)
        split.setSizes([330, 650, 330])

    def refresh(self):
        project = self.workspace.project
        if project is None:
            return
        source = project.template_source
        bundle_mode = project.workflow.mode == "bundle_retarget"
        self.select_archive.setVisible(not bundle_mode)
        self.select_folder.setVisible(not bundle_mode)
        self.companions.setVisible(not bundle_mode)
        self.donor.setVisible(
            bundle_mode and bool(project.build_options.get("component_donor_required"))
        )
        if bundle_mode:
            builtin = project.builtin_template
            donor = project.component_donor
            self.summary.setText(
                f"内置模板：{builtin.template_id} v{builtin.version}\n"
                f"Bundle：{builtin.bundle_path}\n"
                f"SHA-256：{builtin.bundle_sha256}\n"
                f"组件供体：{donor.bundle_path or ('需要选择' if project.build_options.get('component_donor_required') else '饰品内置组件')}"
            )
            self.policy.setText(
                "内置 template.zip、组件供体和 Imported 永远只读。预览与保存每次都从 Baseline 重新应用操作，不需要 Unity。"
            )
            self.environment.setText(
                f"Unity：无需配置\nBlender：{project.blender_path or '未配置；可直接导入 GLB/glTF'}"
            )
        else:
            self.summary.setText(
                f"类型：{source.source_kind or '未选择'}\n"
                f"来源：{source.source_path or '无'}\n"
                f"SHA-256：{source.source_sha256 or '无'}\n"
                f"Unity：{source.unity_version or '等待检测'}"
            )
        self.tree.clear()
        roles = {
            source.bundle_path: "选中 Bundle",
            source.csv_path: "ChaListData",
            source.manifest_path: "manifest",
            **{item: "缩略图" for item in source.thumbnail_paths},
        }
        prefix = source.imported_root.rstrip("/") + "/"
        for name in source.archive_entries:
            relative = prefix + name if prefix and not name.startswith(prefix) else name
            role = roles.get(relative, "")
            item = QTreeWidgetItem([relative, role, "只读副本"])
            if role == "选中 Bundle":
                item.setForeground(0, QBrush(QColor("#65d58b")))
            self.tree.addTopLevelItem(item)
        if not bundle_mode:
            from core.koi_mod_studio import validate_unity_environment

            status = validate_unity_environment(project, probe_editor=False)
            self.environment.setText(
                "Unity 环境：已就绪"
                if status.ok
                else "Unity 环境：" + "；".join(status.messages)
            )


class TemplateContractPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        tree_panel = _Panel("MainData 对象树")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["节点", "决策", "原因"])
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        tree_panel.body.addWidget(self.tree)
        split.addWidget(tree_panel)
        contract = _Panel("模板契约")
        form_host = QWidget()
        form = QFormLayout(form_host)
        self.main_data = QLineEdit()
        self.merge_parent = QLineEdit()
        self.layer = QLineEdit()
        self.action = QComboBox()
        self.action.addItem("保护", "protect")
        self.action.addItem("替换候选", "replace")
        self.action.addItem("删除", "delete")
        self.action.addItem("骨架合并目标", "merge_target")
        form.addRow("MainData", self.main_data)
        form.addRow("N_move / 合并父节点", self.merge_parent)
        form.addRow("Layer", self.layer)
        form.addRow("选中节点决策", self.action)
        contract.body.addWidget(form_host)
        contract.body.addWidget(_button("应用契约字段", self.apply_contract))
        contract.body.addWidget(_button("应用节点决策", self.apply_decision))
        contract.body.addWidget(
            _button("用 Unity 权威检查", workspace.inspect_template_with_unity)
        )
        contract.body.addStretch(1)
        split.addWidget(contract)
        diagnostics = _Panel("组件与保护规则")
        self.components = QLabel()
        self.components.setWordWrap(True)
        diagnostics.body.addWidget(self.components)
        diagnostics.body.addStretch(1)
        split.addWidget(diagnostics)
        split.setSizes([650, 350, 330])

    def refresh(self):
        target = self.workspace.current_template_target()
        self.tree.clear()
        if target is None:
            self.components.setText("尚未生成模板契约。请返回第一步导入模板。")
            return
        self.main_data.setText(target.main_data)
        self.merge_parent.setText(target.merge_parent)
        self.layer.setText(target.layer)
        parent_items: dict[str, QTreeWidgetItem] = {}
        for decision in sorted(
            target.node_decisions, key=lambda item: item.hierarchy_path.casefold()
        ):
            path = decision.hierarchy_path
            item = QTreeWidgetItem([Path(path).name, decision.action, decision.reason])
            item.setData(0, Qt.ItemDataRole.UserRole, path)
            item.setData(1, Qt.ItemDataRole.UserRole, decision.protected)
            color = (
                "#61d78a"
                if decision.protected
                else "#e7aa52"
                if decision.action in {"replace", "delete"}
                else "#c9d2df"
            )
            item.setForeground(0, QBrush(QColor(color)))
            parent = parent_items.get(path.rsplit("/", 1)[0])
            (parent.addChild(item) if parent else self.tree.addTopLevelItem(item))
            parent_items[path] = item
        self.tree.expandAll()
        self.components.setText(
            "必须保留的组件\n"
            + (
                "\n".join(f"• {item}" for item in target.required_components)
                or "未从快速分析识别；请运行 Unity 权威检查"
            )
            + f"\n\n组件引用待映射：{sum(item.status != 'mapped' for item in target.component_bindings)}"
        )

    def _selection_changed(self):
        item = self.tree.currentItem()
        if item is None:
            return
        action = item.text(1)
        index = self.action.findData(action)
        if index >= 0:
            self.action.setCurrentIndex(index)
        self.action.setEnabled(not bool(item.data(1, Qt.ItemDataRole.UserRole)))

    def apply_contract(self):
        target = self.workspace.current_template_target()
        if target is None:
            return
        self.workspace._push_undo()
        target.main_data = self.main_data.text().strip()
        target.root_path = target.main_data
        target.merge_parent = self.merge_parent.text().strip()
        target.layer = self.layer.text().strip()
        self.workspace.project_changed("模板契约字段已更新。")

    def apply_decision(self):
        item = self.tree.currentItem()
        if item is not None:
            self.workspace.set_template_node_action(
                str(item.data(0, Qt.ItemDataRole.UserRole)),
                str(self.action.currentData()),
            )


class TemplateFbxPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        models = _Panel("已导入 FBX / GLB / glTF")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["模型", "路径", "状态"])
        models.body.addWidget(self.tree)
        models.body.addWidget(_button("导入 FBX / GLB / glTF", workspace.import_fbx))
        self.unity_analysis = _button("使用匹配 Unity 分析", workspace.analyze_template_fbx)
        models.body.addWidget(self.unity_analysis)
        layout.addWidget(models, 2)
        analysis = _Panel("Renderer / Mesh / 骨骼诊断")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        analysis.body.addWidget(self.summary)
        analysis.body.addStretch(1)
        layout.addWidget(analysis, 3)
        policy = _Panel("输入规则")
        label = QLabel(
            "工具不自动绑骨。重复骨名、零权重、非法索引和材质槽不一致会阻止构建；命名习惯问题只提示。"
        )
        label.setWordWrap(True)
        policy.body.addWidget(label)
        policy.body.addStretch(1)
        layout.addWidget(policy, 2)

    def refresh(self):
        project = self.workspace.project
        if project is None:
            return
        self.tree.clear()
        bundle_mode = project.workflow.mode == "bundle_retarget"
        self.unity_analysis.setVisible(not bundle_mode)
        if bundle_mode:
            for document in project.imported_models:
                path = project.owned_path(document.source_path)
                self.tree.addTopLevelItem(
                    QTreeWidgetItem(
                        [
                            Path(document.source_path).stem,
                            document.source_path,
                            "存在" if path.is_file() else "缺失",
                        ]
                    )
                )
            renderers = [
                renderer
                for document in project.imported_models
                for renderer in document.renderers
            ]
            bones = [bone for document in project.imported_models for bone in document.bones]
            self.summary.setText(
                f"Renderer：{len(renderers)}\n骨骼：{len(bones)}\n\n"
                + (
                    "、".join(str(item.get('name') or '') for item in bones[:40])
                    if bones
                    else "静态模型或尚未导入骨骼。"
                )
            )
            return
        for asset in project.assets:
            if asset.kind == "model":
                path = project.owned_path(asset.source_path)
                self.tree.addTopLevelItem(
                    QTreeWidgetItem(
                        [
                            asset.name,
                            asset.source_path,
                            "存在" if path.is_file() else "缺失",
                        ]
                    )
                )
        target = self.workspace.current_template_target()
        report = (
            (project.build_options.get("template_fbx_analysis") or {}).get(
                target.target_id, {}
            )
            if target
            else {}
        )
        bones = list(report.get("importedBones", []) or [])
        renderers = list(report.get("renderers", []) or [])
        self.summary.setText(
            f"Renderer：{len(renderers)}\n骨骼：{len(bones)}\n\n"
            + ("、".join(bones[:40]) if bones else "尚未运行 Unity FBX 分析。")
        )


class TemplateSkeletonPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        trees = QSplitter(Qt.Orientation.Horizontal)
        template = _Panel("模板骨架 / 节点")
        self.template_tree = QTreeWidget()
        self.template_tree.setHeaderLabels(["模板路径", "决策"])
        template.body.addWidget(self.template_tree)
        trees.addWidget(template)
        imported = _Panel("导入骨架")
        self.imported_tree = QTreeWidget()
        self.imported_tree.setHeaderLabels(["来源骨骼", "目标骨骼", "方式", "状态"])
        imported.body.addWidget(self.imported_tree)
        trees.addWidget(imported)
        layout.addWidget(trees, 2)
        bone_buttons = QHBoxLayout()
        bone_buttons.addWidget(_button("建立人工映射", self.map_selected_bone))
        bone_buttons.addWidget(_button("移除人工映射", self.clear_selected_bone))
        bone_buttons.addStretch(1)
        layout.addLayout(bone_buttons)
        bindings = _Panel("组件引用迁移")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["组件", "字段", "旧目标", "新目标", "状态"]
        )
        self.table.itemSelectionChanged.connect(self._load_binding)
        bindings.body.addWidget(self.table)
        row = QHBoxLayout()
        self.new_target = QLineEdit()
        self.new_target.setPlaceholderText("导入骨骼在结果层级中的完整路径或唯一骨名")
        row.addWidget(self.new_target, 1)
        row.addWidget(_button("保存映射", self.apply_binding))
        bindings.body.addLayout(row)
        layout.addWidget(bindings, 1)

    def refresh(self):
        project = self.workspace.project
        target = self.workspace.current_template_target()
        self.template_tree.clear()
        self.imported_tree.clear()
        self.table.setRowCount(0)
        if project is None or target is None:
            return
        for decision in target.node_decisions:
            if any(
                token in decision.hierarchy_path.casefold()
                for token in ("bone", "骨架", "armature", "n_move")
            ):
                item = QTreeWidgetItem([decision.hierarchy_path, decision.action])
                item.setData(0, Qt.ItemDataRole.UserRole, decision.hierarchy_path)
                self.template_tree.addTopLevelItem(item)
        report = (project.build_options.get("template_fbx_analysis") or {}).get(
            target.target_id, {}
        )
        mappings = target.bone_mappings
        if mappings:
            for mapping in mappings:
                self.imported_tree.addTopLevelItem(
                    QTreeWidgetItem(
                        [
                            mapping.source_path or mapping.source_name,
                            mapping.target_path or mapping.target_name,
                            mapping.method,
                            mapping.status,
                        ]
                    )
                )
        elif project.workflow.mode == "bundle_retarget":
            manual = {
                item.source_bone_path.casefold(): item.target_bone_path
                for item in project.bone_operations
                if item.enabled and item.operation_type in {"map", "set_bone"}
            }
            for document in project.imported_models:
                for bone in document.bones:
                    source_path = str(bone.get("path") or bone.get("name") or "")
                    mapped = manual.get(source_path.casefold(), "")
                    item = QTreeWidgetItem(
                        [
                            source_path,
                            mapped or f"{target.merge_parent}/{bone.get('name') or ''}",
                            "人工" if mapped else "路径/名称",
                            "manual" if mapped else "auto",
                        ]
                    )
                    item.setData(0, Qt.ItemDataRole.UserRole, source_path)
                    self.imported_tree.addTopLevelItem(item)
        else:
            for bone in report.get("importedBones", []) or []:
                self.imported_tree.addTopLevelItem(
                    QTreeWidgetItem([str(bone), "", "待生成", "pending"])
                )
        for binding in target.component_bindings:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                binding.component_type,
                binding.property_path,
                binding.old_target_path,
                binding.new_target_path,
                binding.status,
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.ItemDataRole.UserRole, binding.binding_id)
                self.table.setItem(row, column, item)

    def _load_binding(self):
        row = self.table.currentRow()
        if row >= 0:
            self.new_target.setText(self.table.item(row, 3).text())

    def apply_binding(self):
        row = self.table.currentRow()
        if row < 0:
            return
        binding_id = str(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
        self.workspace.set_template_component_binding(
            binding_id, self.new_target.text()
        )

    def map_selected_bone(self):
        source = self.imported_tree.currentItem()
        target = self.template_tree.currentItem()
        if source is None or target is None:
            QMessageBox.information(
                self, "骨骼映射", "请分别选择一个来源骨骼和模板目标节点。"
            )
            return
        self.workspace.set_bundle_bone_mapping(
            str(source.data(0, Qt.ItemDataRole.UserRole) or source.text(0)),
            str(target.data(0, Qt.ItemDataRole.UserRole) or target.text(0)),
        )

    def clear_selected_bone(self):
        source = self.imported_tree.currentItem()
        if source is None:
            return
        self.workspace.clear_bundle_bone_mapping(
            str(source.data(0, Qt.ItemDataRole.UserRole) or source.text(0))
        )


class TemplateRendererPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        table_panel = _Panel("Renderer / Mesh 换芯操作")
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["操作", "模板目标", "FBX", "源 Renderer", "目标槽", "来源槽", "确认", "启用"]
        )
        table_panel.body.addWidget(self.table)
        layout.addWidget(table_panel, 2)
        scene = _Panel("Scene · 原始 / 结果 / 半透明叠加")
        scene_bar = QHBoxLayout()
        scene_bar.addWidget(
            _button("生成结果预览", workspace._refresh_current_preview)
        )
        scene_bar.addWidget(_button("显示全部", workspace.viewer_show_all))
        scene_bar.addWidget(_button("重置视角", workspace.viewer_reset))
        scene_bar.addStretch(1)
        scene.body.addLayout(scene_bar)
        self.scene_host = QWidget()
        self.scene_layout = QVBoxLayout(self.scene_host)
        self.scene_layout.setContentsMargins(0, 0, 0, 0)
        self.placeholder = QLabel("Viewer 会在首次生成或打开预览时延迟创建。")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scene_layout.addWidget(self.placeholder)
        scene.body.addWidget(self.scene_host, 1)
        layout.addWidget(scene, 3)
        editor = _Panel("添加明确操作")
        form_host = QWidget()
        form = QFormLayout(form_host)
        self.operation = QComboBox()
        self.operation.addItem("合并骨架到 N_move", "merge_skeleton")
        self.operation.addItem("替换模板 Renderer Mesh", "replace_renderer_mesh")
        self.operation.addItem("替换模板子网格", "replace_submesh")
        self.operation.addItem("合并为额外 Renderer", "merge_renderer")
        self.operation.addItem("合并子网格", "merge_submeshes")
        self.operation.addItem("新增 Renderer", "add_renderer")
        self.operation.addItem("删除 Renderer", "remove_renderer")
        self.target_path = QComboBox()
        self.target_path.setEditable(True)
        self.asset = QComboBox()
        self.source_renderer = QLineEdit()
        self.source_renderer.setPlaceholderText("留空仅允许 FBX 中只有一个 Renderer")
        self.target_slot = QSpinBox()
        self.target_slot.setRange(-1, 255)
        self.target_slot.setSpecialValueText("自动")
        self.source_slot = QSpinBox()
        self.source_slot.setRange(-1, 255)
        self.source_slot.setSpecialValueText("自动")
        form.addRow("操作", self.operation)
        form.addRow("模板目标路径", self.target_path)
        form.addRow("来源 FBX", self.asset)
        form.addRow("来源 Renderer 路径", self.source_renderer)
        form.addRow("目标子网格", self.target_slot)
        form.addRow("来源子网格", self.source_slot)
        editor.body.addWidget(form_host)
        buttons = QHBoxLayout()
        buttons.addWidget(_button("加入并确认", self.add_operation))
        buttons.addWidget(_button("确认/取消确认", self.toggle_confirmed))
        buttons.addWidget(_button("启用/禁用", self.toggle_enabled))
        buttons.addWidget(_button("移除选中操作", self.remove_operation))
        buttons.addStretch(1)
        buttons.addWidget(_button("生成差异预览", workspace._refresh_current_preview))
        editor.body.addLayout(buttons)
        layout.addWidget(editor, 1)

    def attach_viewer(self, viewer):
        self.placeholder.hide()
        if self.scene_layout.indexOf(viewer) < 0:
            self.scene_layout.addWidget(viewer)
        viewer.show()

    def refresh(self):
        project = self.workspace.project
        target = self.workspace.current_template_target()
        self.table.setRowCount(0)
        self.target_path.clear()
        self.asset.clear()
        if project is None or target is None:
            return
        self.target_path.addItem(target.merge_parent)
        for decision in target.node_decisions:
            if decision.action in {"replace", "merge_target"}:
                self.target_path.addItem(decision.hierarchy_path)
        for asset in project.assets:
            if asset.kind == "model":
                self.asset.addItem(asset.name, asset.resource_id)
        if project.workflow.mode == "bundle_retarget":
            for document in project.imported_models:
                self.asset.addItem(Path(document.source_path).stem, document.resource_id)
            for operation in project.renderer_operations:
                row = self.table.rowCount()
                self.table.insertRow(row)
                values = [
                    operation.operation_type,
                    operation.target_renderer_path,
                    operation.source_scene_id,
                    operation.source_renderer_id,
                    operation.target_submesh,
                    operation.source_submesh,
                    "是" if operation.confirmed else "否",
                    "是" if operation.enabled else "否",
                ]
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    item.setData(Qt.ItemDataRole.UserRole, operation.operation_id)
                    self.table.setItem(row, column, item)
            return
        for operation in target.operations:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                operation.operation_type,
                operation.target_path,
                operation.source_asset_id,
                operation.source_renderer_path,
                operation.target_slot,
                operation.source_slot,
                "是" if operation.confirmed else "否",
                "是" if operation.enabled else "否",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.ItemDataRole.UserRole, operation.operation_id)
                self.table.setItem(row, column, item)

    def add_operation(self):
        if (
            self.operation.currentData() != "remove_renderer"
            and self.asset.currentData() is None
        ):
            QMessageBox.information(self, "缺少 FBX", "请先导入 FBX。")
            return
        self.workspace.add_template_operation(
            str(self.operation.currentData()),
            self.target_path.currentText(),
            str(self.asset.currentData() or ""),
            self.source_renderer.text(),
            confirmed=True,
            target_slot=self.target_slot.value(),
            source_slot=self.source_slot.value(),
        )

    def remove_operation(self):
        row = self.table.currentRow()
        if row >= 0:
            self.workspace.remove_template_operation(
                str(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
            )

    def toggle_confirmed(self):
        row = self.table.currentRow()
        if row >= 0:
            self.workspace.toggle_template_operation_confirmed(
                str(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
            )

    def toggle_enabled(self):
        row = self.table.currentRow()
        if row >= 0:
            self.workspace.toggle_template_operation_enabled(
                str(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
            )


class TemplateMaterialPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        panel = _Panel("模板材质克隆与覆盖")
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Renderer", "槽位", "模板材质", "Shader", "贴图", "RenderQueue"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setAcceptDrops(True)
        self.table.installEventFilter(workspace.texture_drop_filter)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        panel.body.addWidget(self.table)
        layout.addWidget(panel, 2)
        editor = _Panel("新增克隆规则（不会修改模板 Material）")
        form_host = QWidget()
        form = QFormLayout(form_host)
        self.renderer = QLineEdit()
        self.slot = QSpinBox()
        self.slot.setRange(0, 255)
        self.material = QLineEdit()
        self.shader = QLineEdit()
        self.keywords = QLineEdit()
        self.keywords.setPlaceholderText("多个 Keyword 用逗号分隔")
        self.queue = QSpinBox()
        self.queue.setRange(-1, 5000)
        self.queue.setValue(-1)
        self.floats = QLineEdit()
        self.floats.setPlaceholderText('{"_Glossiness": 0.5}')
        self.colors = QLineEdit()
        self.colors.setPlaceholderText('{"_Color": [1,1,1,1]}')
        self.texture_property = QLineEdit("_MainTex")
        self.texture = QComboBox()
        form.addRow("Renderer 路径", self.renderer)
        form.addRow("材质槽", self.slot)
        form.addRow("模板材质名", self.material)
        form.addRow("Shader", self.shader)
        form.addRow("Keyword", self.keywords)
        form.addRow("RenderQueue", self.queue)
        form.addRow("Float JSON", self.floats)
        form.addRow("Color JSON", self.colors)
        form.addRow("贴图属性", self.texture_property)
        form.addRow("项目贴图", self.texture)
        editor.body.addWidget(form_host)
        editor.body.addWidget(_button("添加材质克隆规则", self.add_override))
        editor.body.addWidget(_button("导入贴图资源", workspace.import_texture))
        editor.body.addWidget(_button("绑定贴图到选中规则", self.bind_texture))
        layout.addWidget(editor, 1)

    def refresh(self):
        target = self.workspace.current_template_target()
        selected_override = self.workspace.current_material_override_id
        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self.texture.clear()
        project = self.workspace.project
        if project is not None:
            for asset in project.assets:
                if asset.kind == "texture":
                    self.texture.addItem(asset.name, asset.source_path)
        if target is None:
            return
        for override in target.material_overrides:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                override.renderer_path,
                override.slot_index,
                override.template_material,
                override.shader,
                ", ".join(override.texture_slots),
                override.render_queue,
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.ItemDataRole.UserRole, override.override_id)
                self.table.setItem(row, column, item)
            if override.override_id == selected_override:
                self.table.selectRow(row)
        self.table.setSortingEnabled(sorting)

    def _selection_changed(self):
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        if item is not None:
            self.workspace.select_material_override(
                str(item.data(Qt.ItemDataRole.UserRole) or "")
            )

    def add_override(self):
        try:
            floats = json.loads(self.floats.text() or "{}")
            colors = json.loads(self.colors.text() or "{}")
        except Exception as exc:
            QMessageBox.warning(self, "属性 JSON 无效", str(exc))
            return
        self.workspace.add_template_material_override(
            self.renderer.text(),
            self.slot.value(),
            self.material.text(),
            self.shader.text(),
        )
        target = self.workspace.current_template_target()
        if target and target.material_overrides:
            override = target.material_overrides[-1]
            override.keywords = [
                item.strip() for item in self.keywords.text().split(",") if item.strip()
            ]
            override.render_queue = self.queue.value()
            override.float_properties = {
                str(key): float(value) for key, value in floats.items()
            }
            override.color_properties = {
                str(key): [float(item) for item in value]
                for key, value in colors.items()
            }
            self.workspace.project_changed("材质数值属性已保存。")

    def bind_texture(self):
        row = self.table.currentRow()
        if row < 0 or self.texture.currentData() is None:
            QMessageBox.information(self, "缺少选择", "请先选择材质规则和项目贴图。")
            return
        self.workspace.set_template_material_texture(
            str(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)),
            self.texture_property.text(),
            str(self.texture.currentData()),
        )


class TemplateMetadataPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QHBoxLayout(self)
        manifest = _Panel("manifest")
        form_host = QWidget()
        form = QFormLayout(form_host)
        self.guid = QLineEdit()
        self.name = QLineEdit()
        self.author = QLineEdit()
        self.version = QLineEdit()
        self.game = QLineEdit()
        self.legacy = QCheckBox("明确保留模板不规范 GUID / game（仅警告）")
        for label, widget in (
            ("GUID", self.guid),
            ("名称", self.name),
            ("作者", self.author),
            ("版本", self.version),
            ("game", self.game),
        ):
            form.addRow(label, widget)
        manifest.body.addWidget(form_host)
        manifest.body.addWidget(self.legacy)
        manifest.body.addWidget(_button("应用 manifest", self.apply_manifest))
        manifest.body.addWidget(_button("生成新的 Onion GUID", self.generate_guid))
        manifest.body.addStretch(1)
        layout.addWidget(manifest, 2)
        lists = _Panel("ChaListData")
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["类别", "ID", "Name", "MainAB", "MainData", "Parent", "ThumbAB"]
        )
        lists.body.addWidget(self.table)
        actions = QHBoxLayout()
        actions.addWidget(_button("编辑列表", workspace.edit_chalist))
        actions.addWidget(_button("创建默认条目", workspace.ensure_template_list_entry))
        actions.addWidget(_button("设置缩略图", workspace.import_thumbnail))
        actions.addStretch(1)
        lists.body.addLayout(actions)
        layout.addWidget(lists, 4)

    def refresh(self):
        project = self.workspace.project
        if project is None:
            return
        manifest = project.manifest
        self.guid.setText(manifest.guid)
        self.name.setText(manifest.name)
        self.author.setText(manifest.author)
        self.version.setText(manifest.version)
        self.game.setText(manifest.game)
        self.legacy.setChecked(
            bool(project.build_options.get("preserve_template_identity"))
        )
        self.table.setRowCount(0)
        for entry in project.list_entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                entry.category,
                entry.item_id,
                entry.name,
                entry.main_ab,
                entry.main_data,
                entry.extra.get("Parent", ""),
                entry.thumb_ab,
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))

    def apply_manifest(self):
        project = self.workspace.project
        if project is None:
            return
        self.workspace._push_undo()
        project.manifest.guid = self.guid.text().strip()
        project.manifest.name = self.name.text().strip()
        project.manifest.author = self.author.text().strip()
        project.manifest.version = self.version.text().strip()
        project.manifest.game = self.game.text().strip()
        project.build_options["preserve_template_identity"] = self.legacy.isChecked()
        self.workspace.project_changed("模板 manifest 设置已更新。")

    def generate_guid(self):
        project = self.workspace.project
        if project is None:
            return
        slug = "".join(
            ch.lower() if ch.isalnum() else "."
            for ch in (self.name.text().strip() or project.manifest.name or "mod")
        ).strip(".")
        self.guid.setText(f"onion.{slug or 'mod'}.{uuid.uuid4().hex[:8]}")


class TemplateBuildPage(QWidget):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        title = QLabel("模板换芯预览、构建与安装")
        title.setStyleSheet("font-size: 22px; font-weight: 600;")
        layout.addWidget(title)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        buttons = QHBoxLayout()
        self.preview = _button(
            "1. 刷新换芯差异预览", workspace._refresh_current_preview
        )
        self.build = _button(
            "2. 构建 Bundle 与 zipmod", workspace.build_current_project
        )
        self.install = _button("3. 安装副本", workspace.install_current_build)
        buttons.addWidget(self.preview)
        buttons.addWidget(self.build)
        buttons.addWidget(self.install)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.changes = QLabel()
        self.changes.setWordWrap(True)
        layout.addWidget(self.changes)
        layout.addStretch(1)

    def refresh(self):
        project = self.workspace.project
        target = self.workspace.current_template_target()
        if project is None or target is None:
            self.summary.setText("尚未建立模板目标。")
            return
        diagnostics = self.workspace.readiness_diagnostics(include_conflicts=False)
        errors = [item for item in diagnostics if item.severity == "error"]
        warnings = [item for item in diagnostics if item.severity == "warning"]
        bundle_mode = project.workflow.mode == "bundle_retarget"
        output_bundle = (
            str(project.build_options.get("bundle_retarget_output_main_ab") or "")
            if bundle_mode
            else safe_template_bundle_name(target)
        )
        verified = (
            project.bundle_patch_artifact.verified
            if bundle_mode
            else target.artifact.verified
        )
        self.summary.setText(
            f"构建就绪：阻断 {len(errors)} · 警告 {len(warnings)}\n"
            f"输出 Bundle：{output_bundle}\n"
            f"独立回读：{'通过' if verified else '尚未通过'}"
        )
        self.build.setEnabled(not errors and not self.workspace.task_running())
        last = project.build_options.get("last_successful_build") or {}
        self.install.setEnabled(
            bool(last.get("output_path"))
            and verified
            and not self.workspace.task_running()
        )
        if bundle_mode:
            diff = project.expected_bundle_diff
            self.changes.setText(
                f"结构操作 {len(project.structural_operations)} · 新增对象 {len(diff.added_path_ids)} · "
                f"删除对象 {len(diff.removed_path_ids)} · 修改对象 {len(diff.changed_path_ids)}"
            )
        else:
            protected = sum(item.protected for item in target.node_decisions)
            deleted = sum(item.action == "delete" for item in target.node_decisions)
            self.changes.setText(
                f"保护节点 {protected} · 删除节点 {deleted} · 换芯操作 {len(target.operations)} · 组件引用映射 {sum(item.status == 'mapped' for item in target.component_bindings)}/{len(target.component_bindings)}"
            )
