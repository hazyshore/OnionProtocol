from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QColorDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.koi_preview_engine.document import (
    PreviewDocument,
    PreviewDocumentSelection,
    document_from_scene,
    first_scene_mesh,
    infer_mesh_role,
)
from core.koi_preview_engine.scene import PreviewScene, PreviewSceneMesh


_ROLE_ORDER = (
    "body",
    "head",
    "face",
    "hair_front",
    "hair_back",
    "hair_side",
    "hair",
    "clothes_top",
    "clothes_bottom",
    "underwear",
    "legwear",
    "shoes",
    "accessory",
)


class InspectorPanel(QWidget):
    edit_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewDockInspectorPanel")
        self._selection: PreviewDocumentSelection | None = None
        self._updating_controls = False
        self.setMinimumWidth(340)
        self.setMaximumWidth(560)
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setObjectName("PreviewInspectorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        root_layout.addWidget(scroll, 1)

        content = QWidget(scroll)
        content.setObjectName("PreviewInspectorContent")
        content.setMinimumWidth(0)
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        scroll.setWidget(content)

        self._add_object_header(layout)
        self._add_transform_editor_group(layout)
        self.mesh_labels = self._add_group(
            layout,
            "Mesh",
            ("Mesh", "Vertices", "Triangles", "Renderer", "Center", "Size", "Bounds Min", "Bounds Max"),
        )
        self.transform_labels = {key: self.mesh_labels[key] for key in ("Center", "Size", "Bounds Min", "Bounds Max")}
        self.source_labels = self._add_group(
            layout,
            "Source",
            ("Type", "PathID", "File", "Folder", "Full Path"),
        )

        self.notes = QPlainTextEdit(content)
        self.notes.setObjectName("PreviewInspectorNotes")
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(96)
        self.notes.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.notes.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.notes.setPlaceholderText("Select a mesh in Hierarchy")
        layout.addWidget(self.notes)
        self.material_labels = self._add_material_group(layout)
        layout.addStretch(1)
        self.clear()

    def _add_object_header(self, layout: QVBoxLayout) -> None:
        header = QWidget(self)
        header.setObjectName("PreviewInspectorObjectHeader")
        row = QHBoxLayout(header)
        row.setContentsMargins(6, 5, 6, 5)
        row.setSpacing(6)

        self.enabled_check = QCheckBox(header)
        self.enabled_check.setObjectName("PreviewInspectorObjectToggle")
        self.enabled_check.setToolTip("Active")
        self.enabled_check.stateChanged.connect(self._emit_renderer_enabled)
        row.addWidget(self.enabled_check, 0)

        self.object_name_edit = QLineEdit(header)
        self.object_name_edit.setObjectName("PreviewInspectorObjectName")
        self.object_name_edit.setReadOnly(True)
        self.object_name_edit.setText("-")
        self.object_name_edit.setMinimumWidth(0)
        self.object_name_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row.addWidget(self.object_name_edit, 1)

        layout.addWidget(header)

    def _add_transform_editor_group(self, layout: QVBoxLayout) -> None:
        group = QGroupBox("Transform")
        group.setObjectName("PreviewInspectorGroup")
        grid = QGridLayout(group)
        grid.setContentsMargins(8, 8, 8, 8)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        self.position_spins = self._add_vec3_row(grid, 0, "Position")
        self.rotation_spins = self._add_vec3_row(grid, 1, "Rotation")
        self.scale_spins = self._add_vec3_row(grid, 2, "Scale", minimum=0.001, default=1.0)
        for col in (2, 4, 6):
            grid.setColumnStretch(col, 1)
            grid.setColumnMinimumWidth(col, 82)
        for spin in self.position_spins + self.rotation_spins + self.scale_spins:
            spin.editingFinished.connect(self._apply_transform)
        layout.addWidget(group)

    def _add_material_group(self, layout: QVBoxLayout) -> dict[str, QLabel]:
        group = QGroupBox("Material")
        group.setObjectName("PreviewInspectorGroup")
        group.setCheckable(True)
        group.setChecked(False)
        outer = QVBoxLayout(group)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)
        body = QWidget(group)
        body_layout = QFormLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setHorizontalSpacing(8)
        body_layout.setVerticalSpacing(6)
        body_layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        body_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        body_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        labels: dict[str, QLabel] = {}
        for field in ("Preview Color", "Material", "Shader", "Alpha", "Render Queue", "MTL", "Texture", "Texture Path", "Texture Slots", "Keywords"):
            label = QLabel("-")
            label.setObjectName("PreviewInspectorValue")
            label.setWordWrap(True)
            label.setMinimumWidth(0)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body_layout.addRow(field, label)
            labels[field] = label
        color_row = QHBoxLayout()
        color_row.setContentsMargins(0, 0, 0, 0)
        color_row.setSpacing(4)
        self.color_button = QPushButton("", group)
        self.color_button.setFixedSize(30, 24)
        self.color_button.clicked.connect(self._choose_color)
        color_row.addWidget(self.color_button, 0)
        self.color_spins = [self._make_unit_spin(group) for _ in range(4)]
        for spin in self.color_spins:
            color_row.addWidget(spin, 1)
        self.apply_color_button = QPushButton("Apply", group)
        self.apply_color_button.clicked.connect(self._apply_color)
        color_row.addWidget(self.apply_color_button, 0)
        body_layout.addRow("RGBA", color_row)

        texture_row = QHBoxLayout()
        texture_row.setContentsMargins(0, 0, 0, 0)
        texture_row.setSpacing(4)
        self.texture_edit = QLineEdit(group)
        self.texture_edit.setObjectName("PreviewInspectorEdit")
        self.texture_edit.setPlaceholderText("Texture path")
        self.texture_edit.setMinimumWidth(0)
        texture_row.addWidget(self.texture_edit, 1)
        self.texture_browse_button = QPushButton("...", group)
        self.texture_browse_button.setFixedWidth(28)
        self.texture_browse_button.clicked.connect(self._browse_texture)
        texture_row.addWidget(self.texture_browse_button, 0)
        self.apply_texture_button = QPushButton("Apply", group)
        self.apply_texture_button.clicked.connect(self._apply_texture)
        texture_row.addWidget(self.apply_texture_button, 0)
        body_layout.addRow("Texture", texture_row)
        outer.addWidget(body)
        body.setVisible(False)
        group.toggled.connect(body.setVisible)
        layout.addWidget(group)
        return labels

    def _make_float_spin(self, parent: QWidget, *, minimum: float = -100000.0, maximum: float = 100000.0, default: float = 0.0) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(parent)
        spin.setObjectName("PreviewInspectorSpin")
        spin.setRange(minimum, maximum)
        spin.setDecimals(4)
        spin.setSingleStep(0.05)
        spin.setValue(default)
        spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        spin.setMinimumWidth(82)
        spin.setMaximumWidth(122)
        spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return spin

    def _make_unit_spin(self, parent: QWidget) -> QDoubleSpinBox:
        spin = self._make_float_spin(parent, minimum=0.0, maximum=1.0, default=1.0)
        spin.setSingleStep(0.02)
        return spin

    def _add_vec3_row(
        self,
        layout: QGridLayout,
        row: int,
        label: str,
        *,
        minimum: float = -100000.0,
        default: float = 0.0,
    ) -> list[QDoubleSpinBox]:
        row_label = QLabel(label)
        row_label.setObjectName("PreviewInspectorAxisLabel")
        layout.addWidget(row_label, row, 0)
        spins = [self._make_float_spin(self, minimum=minimum, default=default) for _ in range(3)]
        for index, spin in enumerate(spins):
            axis = QLabel(("X", "Y", "Z")[index])
            axis.setObjectName("PreviewInspectorAxisLabel")
            layout.addWidget(axis, row, 1 + index * 2)
            layout.addWidget(spin, row, 2 + index * 2)
        return spins

    def _add_group(self, layout: QVBoxLayout, title: str, fields: tuple[str, ...]) -> dict[str, QLabel]:
        group = QGroupBox(title)
        group.setObjectName("PreviewInspectorGroup")
        form = QFormLayout(group)
        form.setContentsMargins(8, 8, 8, 8)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(5)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        labels: dict[str, QLabel] = {}
        for field in fields:
            label = QLabel("-")
            label.setObjectName("PreviewInspectorValue")
            label.setWordWrap(True)
            label.setMinimumWidth(0)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(field, label)
            labels[field] = label
        layout.addWidget(group)
        return labels

    def set_scene(self, scene: PreviewScene | None):
        document = document_from_scene(scene) if scene else None
        self.set_document(document)

    def _set_object_header(self, name: str | None, enabled: bool, can_toggle: bool) -> None:
        self.object_name_edit.setText(name or "-")
        blocked = self.enabled_check.blockSignals(True)
        try:
            self.enabled_check.setChecked(enabled)
        finally:
            self.enabled_check.blockSignals(blocked)
        self.enabled_check.setEnabled(can_toggle)

    def set_document(self, document: PreviewDocument | None):
        mesh = first_scene_mesh(document)
        if mesh is not None:
            self.set_mesh(mesh)
        else:
            self.clear()

    def set_selection(self, selection: PreviewDocumentSelection | PreviewSceneMesh | None):
        self._selection = selection if isinstance(selection, PreviewDocumentSelection) else None
        if isinstance(selection, PreviewSceneMesh):
            self.set_mesh(selection)
            return
        if not isinstance(selection, PreviewDocumentSelection):
            self.clear()
            return

        if selection.scene_mesh is not None:
            self.set_mesh(selection.scene_mesh)
            self._selection = selection
        else:
            self.clear()
            self._selection = selection

        node = selection.node
        renderer = selection.renderer
        mesh_asset = selection.mesh
        material = selection.material
        texture = selection.texture
        ref = (node.source_ref if node else None) or (mesh_asset.source_ref if mesh_asset else None)

        if node is not None:
            bounds_min = tuple(float(v) for v in node.transform.bounds_min)
            bounds_max = tuple(float(v) for v in node.transform.bounds_max)
            center = tuple((bounds_min[i] + bounds_max[i]) / 2.0 for i in range(3))
            size = tuple(bounds_max[i] - bounds_min[i] for i in range(3))
            self.transform_labels["Center"].setText(_fmt_vec(center))
            self.transform_labels["Size"].setText(_fmt_vec(size))
            self.transform_labels["Bounds Min"].setText(_fmt_vec(bounds_min))
            self.transform_labels["Bounds Max"].setText(_fmt_vec(bounds_max))
        if renderer is not None:
            self.mesh_labels["Renderer"].setText(renderer.renderer_type or "-")
        if mesh_asset is not None:
            self.mesh_labels["Mesh"].setText(mesh_asset.name or "-")
            self.mesh_labels["Vertices"].setText(str(mesh_asset.vertex_count))
            self.mesh_labels["Triangles"].setText(str(mesh_asset.triangle_count))
        if material is not None:
            shader_info = getattr(material, "shader_info", {}) or {}
            self.material_labels["Material"].setText(material.name or "-")
            self.material_labels["Preview Color"].setText(", ".join(f"{float(v):.3f}" for v in material.color))
            self.material_labels["Shader"].setText(_shader_label(shader_info))
            self.material_labels["Alpha"].setText(_alpha_label(shader_info))
            self.material_labels["Render Queue"].setText(_render_queue_label(shader_info))
            self.material_labels["MTL"].setText(material.mtllib or "-")
            self.material_labels["Texture Slots"].setText(_texture_slots_label(shader_info))
            self.material_labels["Keywords"].setText(_keywords_label(shader_info))
            if material.texture_ids:
                texture = selection.document.textures.get(material.texture_ids[0]) or texture
        if texture is not None:
            self.material_labels["Texture"].setText(texture.name or "-")
            self.material_labels["Texture Path"].setText(texture.path or "-")
            self.material_labels["Texture Path"].setToolTip(texture.path or "")
        if ref is not None:
            source_path = Path(ref.source_path) if ref.source_path else None
            self.source_labels["Type"].setText(ref.type_name or "-")
            self.source_labels["PathID"].setText(ref.path_id or "-")
            self.source_labels["File"].setText(source_path.name if source_path else "-")
            self.source_labels["Folder"].setText(source_path.parent.name if source_path and source_path.parent else "-")
            self.source_labels["Full Path"].setText(str(source_path) if source_path else "-")
            self.source_labels["Full Path"].setToolTip(str(source_path) if source_path else "")

        self.notes.setPlainText(
            "\n".join(
                (
                    f"document={selection.document.title}",
                    f"node={node.id if node else '-'}",
                    f"renderer={renderer.id if renderer else '-'}",
                    f"mesh={mesh_asset.id if mesh_asset else '-'}",
                    f"material={material.id if material else '-'}",
                    f"texture={texture.id if texture else '-'}",
                    f"source_type={ref.type_name if ref else '-'}",
                    f"path_id={ref.path_id if ref else '-'}",
                )
            )
        )
        self._sync_edit_controls(selection)

    def set_mesh(self, mesh: PreviewSceneMesh):
        self._selection = None
        source_path = Path(mesh.source_path) if mesh.source_path else None
        bounds_min, bounds_max = _mesh_bounds(mesh)
        center = tuple((bounds_min[i] + bounds_max[i]) / 2.0 for i in range(3))
        size = tuple(bounds_max[i] - bounds_min[i] for i in range(3))
        role = _infer_role(mesh)
        mtl_path = None
        if mesh.mtllib and source_path:
            candidate = source_path.parent / mesh.mtllib
            if candidate.exists():
                mtl_path = candidate
        texture_path = Path(mesh.texture_path) if mesh.texture_path else None
        if texture_path is not None and not texture_path.exists():
            texture_path = None
        if texture_path is None and mesh.material_texture_path:
            candidate = Path(mesh.material_texture_path)
            if candidate.exists():
                texture_path = candidate

        self._set_object_header(mesh.name, True, False)
        self.transform_labels["Center"].setText(_fmt_vec(center))
        self.transform_labels["Size"].setText(_fmt_vec(size))
        self.transform_labels["Bounds Min"].setText(_fmt_vec(bounds_min))
        self.transform_labels["Bounds Max"].setText(_fmt_vec(bounds_max))

        self.mesh_labels["Mesh"].setText(mesh.name or "-")
        self.mesh_labels["Vertices"].setText(str(mesh.vertex_count))
        self.mesh_labels["Triangles"].setText(str(mesh.triangle_count))
        self.mesh_labels["Renderer"].setText("MeshRenderer")

        self.material_labels["Preview Color"].setText(", ".join(f"{float(v):.3f}" for v in mesh.color))
        self.material_labels["Material"].setText(mesh.material_name or "-")
        self.material_labels["Shader"].setText(_shader_label(mesh.shader_info))
        self.material_labels["Alpha"].setText(_alpha_label(mesh.shader_info))
        self.material_labels["Render Queue"].setText(_render_queue_label(mesh.shader_info))
        self.material_labels["MTL"].setText(mesh.mtllib or "-")
        self.material_labels["MTL"].setToolTip(str(mtl_path) if mtl_path else "")
        self.material_labels["Texture"].setText(mesh.material_texture or "-")
        self.material_labels["Texture Path"].setText(str(texture_path) if texture_path else (mesh.material_texture_path or "-"))
        self.material_labels["Texture Path"].setToolTip(str(texture_path) if texture_path else "")
        self.material_labels["Texture Slots"].setText(_texture_slots_label(mesh.shader_info))
        self.material_labels["Keywords"].setText(_keywords_label(mesh.shader_info))

        self.source_labels["Type"].setText("Mesh")
        self.source_labels["PathID"].setText("-")
        self.source_labels["File"].setText(source_path.name if source_path else "-")
        self.source_labels["Folder"].setText(source_path.parent.name if source_path else "-")
        self.source_labels["Full Path"].setText(str(source_path) if source_path else "-")
        self.source_labels["Full Path"].setToolTip(str(source_path) if source_path else "")

        self.notes.setPlainText(
            f"role={role}\n"
            f"source={source_path or '-'}\n"
            f"mtl={mtl_path or '-'}\n"
            f"material={mesh.material_name or '-'}\n"
            f"shader={_shader_label(mesh.shader_info)}\n"
            f"alpha={_alpha_label(mesh.shader_info)}\n"
            f"texture={mesh.material_texture or '-'}\n"
            f"texture_path={texture_path or mesh.material_texture_path or '-'}"
        )
        self._set_edit_controls_enabled(False)

    def clear(self):
        self._selection = None
        for labels in (self.transform_labels, self.mesh_labels, self.material_labels, self.source_labels):
            for label in labels.values():
                label.setText("-")
                label.setToolTip("")
        self.mesh_labels["Vertices"].setText("0")
        self.mesh_labels["Triangles"].setText("0")
        self.mesh_labels["Renderer"].setText("-")
        self._set_object_header(None, False, False)
        self.notes.clear()
        self._set_edit_controls_enabled(False)

    def _sync_edit_controls(self, selection: PreviewDocumentSelection) -> None:
        self._updating_controls = True
        try:
            node = selection.node
            renderer = selection.renderer
            material = selection.material
            texture = selection.texture
            if material is not None and material.texture_ids:
                texture = selection.document.textures.get(material.texture_ids[0]) or texture

            header_name = (node.name if node and node.name else None) or (
                selection.scene_mesh.name if selection.scene_mesh else None
            ) or (selection.mesh.name if selection.mesh else None)
            self._set_object_header(header_name, bool(renderer.enabled) if renderer else False, renderer is not None)
            color = tuple(material.color) if material else (0.54, 0.70, 0.98, 1.0)
            for spin, value in zip(self.color_spins, color):
                spin.setValue(float(value))
            self._update_color_button(color)
            self.texture_edit.setText(texture.path if texture else "")
            if node is not None:
                for spin, value in zip(self.position_spins, node.transform.local_position):
                    spin.setValue(float(value))
                for spin, value in zip(self.rotation_spins, node.transform.local_rotation):
                    spin.setValue(float(value))
                for spin, value in zip(self.scale_spins, node.transform.local_scale):
                    spin.setValue(float(value))
            self.apply_color_button.setEnabled(material is not None)
            self.color_button.setEnabled(material is not None)
            for spin in self.color_spins:
                spin.setEnabled(material is not None)
            texture_enabled = material is not None
            self.texture_edit.setEnabled(texture_enabled)
            self.texture_browse_button.setEnabled(texture_enabled)
            self.apply_texture_button.setEnabled(texture_enabled)
            transform_enabled = node is not None
            for spin in self.position_spins + self.rotation_spins + self.scale_spins:
                spin.setEnabled(transform_enabled)
        finally:
            self._updating_controls = False

    def _set_edit_controls_enabled(self, enabled: bool) -> None:
        for widget in (
            self.enabled_check,
            self.color_button,
            self.apply_color_button,
            self.texture_edit,
            self.texture_browse_button,
            self.apply_texture_button,
        ):
            widget.setEnabled(enabled)
        for spin in self.color_spins + self.position_spins + self.rotation_spins + self.scale_spins:
            spin.setEnabled(enabled)

    def _emit_renderer_enabled(self, *_) -> None:
        if self._updating_controls or self._selection is None:
            return
        self.edit_requested.emit({"kind": "renderer_enabled", "selection": self._selection, "enabled": self.enabled_check.isChecked()})

    def _choose_color(self) -> None:
        color = QColor.fromRgbF(*(spin.value() for spin in self.color_spins))
        chosen = QColorDialog.getColor(color, self, "Material Color", QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if not chosen.isValid():
            return
        for spin, value in zip(self.color_spins, chosen.getRgbF()):
            spin.setValue(float(value))
        self._update_color_button(chosen.getRgbF())
        self._apply_color()

    def _apply_color(self) -> None:
        if self._selection is None:
            return
        color = tuple(spin.value() for spin in self.color_spins)
        self._update_color_button(color)
        self.edit_requested.emit({"kind": "material_color", "selection": self._selection, "color": color})

    def _browse_texture(self) -> None:
        start = self.texture_edit.text().strip()
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Texture",
            str(Path(start).parent if start else Path.home()),
            "Images (*.png *.jpg *.jpeg *.tga *.bmp *.webp);;All Files (*.*)",
        )
        if path:
            self.texture_edit.setText(path)
            self._apply_texture()

    def _apply_texture(self) -> None:
        if self._selection is None:
            return
        self.edit_requested.emit({"kind": "texture_path", "selection": self._selection, "path": self.texture_edit.text().strip()})

    def _apply_transform(self) -> None:
        if self._selection is None:
            return
        self.edit_requested.emit(
            {
                "kind": "transform",
                "selection": self._selection,
                "position": tuple(spin.value() for spin in self.position_spins),
                "rotation": tuple(spin.value() for spin in self.rotation_spins),
                "scale": tuple(spin.value() for spin in self.scale_spins),
            }
        )

    def _update_color_button(self, color: tuple[float, ...]) -> None:
        r, g, b, a = (max(0, min(255, int(float(value) * 255))) for value in color[:4])
        self.color_button.setStyleSheet(f"background-color: rgba({r}, {g}, {b}, {a}); border: 1px solid #6b7280;")


def _mesh_bounds(mesh: PreviewSceneMesh) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    positions = mesh.positions or []
    if len(positions) < 3:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    xs = [float(v) for v in positions[0::3]]
    ys = [float(v) for v in positions[1::3]]
    zs = [float(v) for v in positions[2::3]]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _fmt_vec(values: tuple[float, float, float]) -> str:
    return "(" + ", ".join(f"{value:.4f}" for value in values) + ")"


def _infer_role(mesh: PreviewSceneMesh) -> str:
    return infer_mesh_role(mesh)


def _find_mtl_path(source_path: Path | None) -> Path | None:
    if not source_path:
        return None
    candidate = source_path.with_suffix(".mtl")
    if candidate.exists():
        return candidate
    try:
        with source_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped.startswith("mtllib "):
                    continue
                name = stripped.split(maxsplit=1)[1].strip().strip('"')
                mtl = source_path.parent / name
                return mtl if mtl.exists() else None
    except Exception:
        return None
    return None


def _texture_hint(mtl_path: Path | None) -> str:
    if not mtl_path:
        return "No MTL"
    try:
        with mtl_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped.startswith(("map_Kd ", "map_d ", "map_Bump ", "bump ")):
                    return stripped.split(maxsplit=1)[1].strip() if len(stripped.split(maxsplit=1)) > 1 else "Referenced"
    except Exception:
        return "Unreadable MTL"
    return "No texture reference"


def _shader_label(shader_info: dict | None) -> str:
    if not isinstance(shader_info, dict):
        return "-"
    return str(shader_info.get("shader_name") or shader_info.get("shader") or "-")


def _alpha_label(shader_info: dict | None) -> str:
    if not isinstance(shader_info, dict):
        return "-"
    mode = str(shader_info.get("alpha_mode") or "-")
    opacity = shader_info.get("opacity")
    try:
        return f"{mode} / opacity={float(opacity):.2f}"
    except Exception:
        return mode


def _render_queue_label(shader_info: dict | None) -> str:
    if not isinstance(shader_info, dict):
        return "-"
    value = shader_info.get("render_queue")
    return str(value) if value not in (None, "") else "-"


def _texture_slots_label(shader_info: dict | None) -> str:
    if not isinstance(shader_info, dict):
        return "-"
    slots = shader_info.get("texture_slots") or []
    values: list[str] = []
    if isinstance(slots, list):
        for slot in slots[:8]:
            if isinstance(slot, dict):
                prop = str(slot.get("property") or "")
                role = str(slot.get("role") or "")
                name = str(slot.get("name") or "")
                label = prop or role or name
                if name and name != label:
                    label = f"{label}: {Path(name).name}"
                if label:
                    values.append(label)
            elif slot:
                values.append(str(slot))
    if len(slots) > len(values):
        values.append(f"+{len(slots) - len(values)}")
    return "\n".join(values) if values else "-"


def _keywords_label(shader_info: dict | None) -> str:
    if not isinstance(shader_info, dict):
        return "-"
    props = shader_info.get("properties") if isinstance(shader_info.get("properties"), dict) else {}
    keywords = props.get("keywords") if isinstance(props, dict) else {}
    if isinstance(keywords, dict):
        active = [str(key) for key, enabled in keywords.items() if enabled]
        return ", ".join(active[:8]) if active else "-"
    raw = shader_info.get("shader_keywords") or shader_info.get("keywords") or []
    if isinstance(raw, str):
        raw = [item for item in raw.replace(";", " ").split() if item]
    if isinstance(raw, list):
        return ", ".join(str(item) for item in raw[:8]) if raw else "-"
    return "-"
