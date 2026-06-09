from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.koi_preview_engine.document import (
    PreviewDocument,
    PreviewDocumentSelection,
    document_from_scene,
    infer_mesh_role,
)
from core.koi_preview_engine.scene import PreviewScene, PreviewSceneMesh


class HierarchyPanel(QWidget):
    mesh_selected = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewDockHierarchyPanel")
        self._scene: PreviewScene | None = None
        self._document: PreviewDocument | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(4)
        self.search = QLineEdit(self)
        self.search.setObjectName("PreviewDockSearch")
        self.search.setPlaceholderText("Search Hierarchy")
        self.search.textChanged.connect(self._apply_filter)
        self.clear_button = QPushButton("×", self)
        self.clear_button.setObjectName("PreviewDockClearButton")
        self.clear_button.setFixedWidth(22)
        self.clear_button.setText("x")
        self.clear_button.setToolTip("Clear search")
        self.clear_button.clicked.connect(self.search.clear)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.clear_button, 0)
        layout.addLayout(bar)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.itemSelectionChanged.connect(self._emit_selected_mesh)
        layout.addWidget(self.tree, 1)
        self._root_item: QTreeWidgetItem | None = None

    def set_scene(self, scene: PreviewScene | None):
        self._scene = scene
        self.set_document(document_from_scene(scene) if scene else None)

    def set_document(self, document: PreviewDocument | None):
        self._document = document
        self.tree.clear()
        root = QTreeWidgetItem([getattr(document, "title", "Preview Scene") or "Preview Scene"])
        root.setData(0, Qt.ItemDataRole.UserRole, None)
        self.tree.addTopLevelItem(root)
        self._root_item = root
        if not document or not document.nodes:
            self._expand_default_level()
            return

        for node_id in document.root_ids:
            node = document.nodes.get(node_id)
            if node is None:
                continue
            if node.role == "scene":
                for child_id in node.children:
                    self._add_node_item(root, document, child_id)
            else:
                self._add_node_item(root, document, node_id)
        self._expand_default_level()
        self._apply_filter(self.search.text())

    def _expand_default_level(self) -> None:
        if self._root_item is None:
            return
        self.tree.collapseAll()
        self._root_item.setExpanded(True)

    def select_selection(self, selection: PreviewDocumentSelection | None) -> bool:
        if selection is None or self._root_item is None:
            return False
        item = self._find_selection_item(self._root_item, selection)
        if item is None:
            return False
        parent = item.parent()
        while parent is not None:
            parent.setExpanded(True)
            parent = parent.parent()
        blocker = QSignalBlocker(self.tree)
        try:
            self.tree.clearSelection()
            self.tree.setCurrentItem(item)
            item.setSelected(True)
            self.tree.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)
        finally:
            del blocker
        return True

    def _find_selection_item(
        self,
        item: QTreeWidgetItem,
        target: PreviewDocumentSelection,
    ) -> QTreeWidgetItem | None:
        selection = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(selection, PreviewDocumentSelection) and self._selection_matches(selection, target):
            return item
        for index in range(item.childCount()):
            found = self._find_selection_item(item.child(index), target)
            if found is not None:
                return found
        return None

    @staticmethod
    def _selection_matches(candidate: PreviewDocumentSelection, target: PreviewDocumentSelection) -> bool:
        target_kind = getattr(target, "hierarchy_item_kind", "")
        if target_kind and getattr(candidate, "hierarchy_item_kind", "") != target_kind:
            return False
        for field in ("node_id", "renderer_id", "mesh_id", "material_id", "texture_id"):
            value = getattr(target, field)
            if value and getattr(candidate, field) != value:
                return False
        return bool(target.node_id or target.renderer_id or target.mesh_id or target.material_id or target.texture_id)

    def _add_node_item(self, parent: QTreeWidgetItem, document: PreviewDocument, node_id: str):
        node = document.nodes.get(node_id)
        if node is None:
            return
        item = QTreeWidgetItem([node.name])
        selection = PreviewDocumentSelection(document=document, node_id=node.id)
        setattr(selection, "hierarchy_item_kind", "node")
        renderer = document.renderer_for_node(node.id)
        if renderer is not None:
            selection.renderer_id = renderer.id
            selection.mesh_id = renderer.mesh_id
            selection.material_id = renderer.material_ids[0] if renderer.material_ids else ""
            selection.scene_mesh = document.scene_mesh_for_asset(renderer.mesh_id)
            mesh_asset = document.meshes.get(renderer.mesh_id)
            if mesh_asset is not None:
                item.setText(0, f"{node.name}  ({mesh_asset.vertex_count}v / {mesh_asset.triangle_count}t)")
        item.setData(0, Qt.ItemDataRole.UserRole, selection)
        parent.addChild(item)

        if renderer is not None:
            renderer_selection = PreviewDocumentSelection(
                document=document,
                node_id=node.id,
                renderer_id=renderer.id,
                mesh_id=renderer.mesh_id,
                material_id=renderer.material_ids[0] if renderer.material_ids else "",
                scene_mesh=selection.scene_mesh,
            )
            setattr(renderer_selection, "hierarchy_item_kind", "renderer")
            mesh_asset = document.meshes.get(renderer.mesh_id)
            renderer_label = renderer.renderer_type
            if renderer.source_ref.path_id:
                renderer_label = f"{renderer_label} #{renderer.source_ref.path_id}"
            if mesh_asset is not None:
                renderer_label = f"{renderer_label}: {mesh_asset.name}"
            renderer_item = QTreeWidgetItem([renderer_label])
            renderer_item.setData(0, Qt.ItemDataRole.UserRole, renderer_selection)
            item.addChild(renderer_item)
            for material_id in renderer.material_ids:
                material = document.materials.get(material_id)
                if material is None:
                    continue
                material_selection = PreviewDocumentSelection(
                    document=document,
                    node_id=node.id,
                    renderer_id=renderer.id,
                    mesh_id=renderer.mesh_id,
                    material_id=material.id,
                    scene_mesh=selection.scene_mesh,
                )
                setattr(material_selection, "hierarchy_item_kind", "material")
                material_label = f"Material: {material.name}"
                if material.source_ref.path_id:
                    material_label = f"{material_label} #{material.source_ref.path_id}"
                material_item = QTreeWidgetItem([material_label])
                material_item.setData(0, Qt.ItemDataRole.UserRole, material_selection)
                renderer_item.addChild(material_item)

        for child_id in node.children:
            self._add_node_item(item, document, child_id)

    def _emit_selected_mesh(self):
        items = self.tree.selectedItems()
        selection = items[0].data(0, Qt.ItemDataRole.UserRole) if items else None
        if isinstance(selection, PreviewDocumentSelection):
            self.mesh_selected.emit(selection)
        elif isinstance(selection, PreviewSceneMesh):
            self.mesh_selected.emit(selection)

    def _apply_filter(self, text: str):
        query = (text or "").strip().lower()
        if not self._root_item:
            return

        def match_item(item: QTreeWidgetItem) -> bool:
            item_text = item.text(0).lower()
            if not query:
                hidden = False
            else:
                hidden = query not in item_text
            child_match = False
            for index in range(item.childCount()):
                child = item.child(index)
                if match_item(child):
                    child_match = True
            visible = not hidden or child_match
            item.setHidden(not visible)
            if visible:
                item.setExpanded(bool(query))
            return visible

        match_item(self._root_item)
        self._root_item.setHidden(False)

    @staticmethod
    def _role_from_mesh(mesh: PreviewSceneMesh) -> str:
        return infer_mesh_role(mesh)
