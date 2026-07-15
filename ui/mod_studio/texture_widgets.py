from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageQt
from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QMimeData,
    QModelIndex,
    QObject,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QImage,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QComboBox,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.koi_mod_studio import TextureAssetRef, TextureOrigin, TexturePreviewResult


TEXTURE_MIME = "application/x-onion-texture-resource"
TEXTURE_ROLE = Qt.ItemDataRole.UserRole + 40


@dataclass(frozen=True)
class StudioSelection:
    kind: str = ""
    resource_id: str = ""
    hierarchy_path: str = ""
    renderer_path: str = ""
    material_slot: int = -1
    texture_id: str = ""
    display_name: str = ""


class StudioSelectionController(QObject):
    selectionChanged = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current = StudioSelection()

    def select(self, selection: StudioSelection) -> None:
        if selection == self.current:
            return
        self.current = selection
        self.selectionChanged.emit(selection)


class TextureListModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.assets: list[TextureAssetRef] = []
        self.icons: OrderedDict[str, QIcon] = OrderedDict()
        self.max_icons = 128

    def rowCount(self, _parent=QModelIndex()) -> int:
        return len(self.assets)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.assets)):
            return None
        asset = self.assets[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return f"{asset.name}\n{asset.dimensions} · {asset.texture_format or '未知格式'}"
        if role == Qt.ItemDataRole.DecorationRole:
            return self.icons.get(asset.resource_id, QIcon())
        if role == Qt.ItemDataRole.ToolTipRole:
            origin = origin_label(asset.origin)
            return (
                f"{asset.name}\n来源：{origin}\n尺寸：{asset.dimensions}\n"
                f"格式：{asset.texture_format or '未知'}\nPathID：{asset.path_id or '-'}"
            )
        if role == TEXTURE_ROLE:
            return asset
        if role == Qt.ItemDataRole.UserRole:
            return asset.resource_id
        return None

    def flags(self, index: QModelIndex):
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsDragEnabled if index.isValid() else flags

    def mimeTypes(self) -> list[str]:
        return [TEXTURE_MIME]

    def mimeData(self, indexes: list[QModelIndex]) -> QMimeData:
        mime = QMimeData()
        if indexes:
            asset = self.data(indexes[0], TEXTURE_ROLE)
            if asset is not None:
                mime.setData(TEXTURE_MIME, asset.resource_id.encode("utf-8"))
        return mime

    def set_assets(self, assets: list[TextureAssetRef]) -> None:
        self.beginResetModel()
        self.assets = list(assets)
        self.endResetModel()

    def set_thumbnail(self, resource_id: str, path: str) -> None:
        pixmap = QPixmap(path)
        if pixmap.isNull():
            return
        icon = QIcon(pixmap)
        self.icons[resource_id] = icon
        self.icons.move_to_end(resource_id)
        while len(self.icons) > self.max_icons:
            self.icons.popitem(last=False)
        for row, asset in enumerate(self.assets):
            if asset.resource_id == resource_id:
                index = self.index(row, 0)
                self.dataChanged.emit(index, index, [Qt.ItemDataRole.DecorationRole])
                break


def origin_label(origin: str) -> str:
    return {
        TextureOrigin.PROJECT_FILE: "项目文件",
        TextureOrigin.TEMPLATE_BUNDLE: "模板 Bundle",
        TextureOrigin.IMPORTED_BUNDLE: "Imported Bundle",
        TextureOrigin.UNITY_PREVIEW: "Unity 预览",
        TextureOrigin.BUILD_OUTPUT: "构建输出",
    }.get(origin, origin)


class TextureBrowserWidget(QWidget):
    textureSelected = Signal(object)
    textureActivated = Signal(object)
    scanRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.all_assets: list[TextureAssetRef] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(3)
        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索纹理...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        self.origin = QComboBox()
        self.origin.addItem("全部来源", "")
        for value in TextureOrigin:
            self.origin.addItem(origin_label(str(value)), str(value))
        self.origin.currentIndexChanged.connect(self._apply_filter)
        self.renderer_filter = QComboBox()
        self.renderer_filter.addItem("全部 Renderer", "")
        self.renderer_filter.currentIndexChanged.connect(self._apply_filter)
        self.material_filter = QComboBox()
        self.material_filter.addItem("全部 Material", "")
        self.material_filter.currentIndexChanged.connect(self._apply_filter)
        self.property_filter = QComboBox()
        self.property_filter.addItem("全部属性", "")
        self.property_filter.currentIndexChanged.connect(self._apply_filter)
        self.status_filter = QComboBox()
        self.status_filter.addItem("全部状态", "")
        self.status_filter.addItem("项目可编辑", "editable")
        self.status_filter.addItem("来源只读", "readonly")
        self.status_filter.currentIndexChanged.connect(self._apply_filter)
        self.view_button = QToolButton()
        self.view_button.setText("列表")
        self.view_button.setCheckable(True)
        self.view_button.toggled.connect(self._toggle_view)
        scan = QToolButton()
        scan.setText("刷新")
        scan.clicked.connect(self.scanRequested)
        toolbar.addWidget(self.search, 1)
        toolbar.addWidget(self.origin)
        toolbar.addWidget(self.renderer_filter)
        toolbar.addWidget(self.material_filter)
        toolbar.addWidget(self.property_filter)
        toolbar.addWidget(self.status_filter)
        toolbar.addWidget(self.view_button)
        toolbar.addWidget(scan)
        layout.addLayout(toolbar)
        self.model = TextureListModel(self)
        self.view = QListView()
        self.view.setModel(self.model)
        self.view.setViewMode(QListView.ViewMode.IconMode)
        self.view.setResizeMode(QListView.ResizeMode.Adjust)
        self.view.setMovement(QListView.Movement.Static)
        self.view.setIconSize(QSize(96, 96))
        self.view.setGridSize(QSize(150, 132))
        self.view.setWordWrap(True)
        self.view.setDragEnabled(True)
        self.view.selectionModel().currentChanged.connect(self._selected)
        self.view.doubleClicked.connect(self._activated)
        layout.addWidget(self.view, 1)
        self.summary = QLabel("尚未索引纹理")
        layout.addWidget(self.summary)

    def set_assets(self, assets: list[TextureAssetRef]) -> None:
        self.all_assets = list(assets)
        self._populate_link_filters()
        self._apply_filter()

    def _populate_link_filters(self) -> None:
        values = (
            (
                self.renderer_filter,
                sorted(
                    {
                        link.renderer_path
                        for item in self.all_assets
                        for link in item.links
                        if link.renderer_path
                    },
                    key=str.casefold,
                ),
                "全部 Renderer",
            ),
            (
                self.material_filter,
                sorted(
                    {
                        link.material_name
                        for item in self.all_assets
                        for link in item.links
                        if link.material_name
                    },
                    key=str.casefold,
                ),
                "全部 Material",
            ),
            (
                self.property_filter,
                sorted(
                    {
                        link.property_name
                        for item in self.all_assets
                        for link in item.links
                        if link.property_name
                    },
                    key=str.casefold,
                ),
                "全部属性",
            ),
        )
        for combo, items, label in values:
            current = str(combo.currentData() or "")
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(label, "")
            for item in items:
                combo.addItem(item, item)
            combo.setCurrentIndex(max(0, combo.findData(current)))
            combo.blockSignals(False)

    def set_thumbnail(self, resource_id: str, path: str) -> None:
        self.model.set_thumbnail(resource_id, path)

    def asset_by_id(self, resource_id: str) -> TextureAssetRef | None:
        return next(
            (item for item in self.all_assets if item.resource_id == resource_id),
            None,
        )

    def filter_links(self, renderer: str = "", material: str = "") -> None:
        self.renderer_filter.setCurrentIndex(
            max(0, self.renderer_filter.findData(renderer))
        )
        self.material_filter.setCurrentIndex(
            max(0, self.material_filter.findData(material))
        )

    def _apply_filter(self):
        text = self.search.text().strip().casefold()
        origin = str(self.origin.currentData() or "")
        renderer = str(self.renderer_filter.currentData() or "")
        material = str(self.material_filter.currentData() or "")
        property_name = str(self.property_filter.currentData() or "")
        status = str(self.status_filter.currentData() or "")
        filtered = []
        for asset in self.all_assets:
            if origin and asset.origin != origin:
                continue
            if status == "readonly" and not asset.read_only:
                continue
            if status == "editable" and asset.read_only:
                continue
            if renderer and not any(
                link.renderer_path == renderer for link in asset.links
            ):
                continue
            if material and not any(
                link.material_name == material for link in asset.links
            ):
                continue
            if property_name and not any(
                link.property_name == property_name for link in asset.links
            ):
                continue
            haystack = " ".join(
                [
                    asset.name,
                    asset.source_path,
                    *(link.renderer_path for link in asset.links),
                    *(link.material_name for link in asset.links),
                    *(link.property_name for link in asset.links),
                ]
            ).casefold()
            if text and text not in haystack:
                continue
            filtered.append(asset)
        self.model.set_assets(filtered)
        self.summary.setText(f"纹理 {len(filtered)} / {len(self.all_assets)}")

    def _toggle_view(self, list_mode: bool):
        self.view_button.setText("缩略图" if list_mode else "列表")
        self.view.setViewMode(
            QListView.ViewMode.ListMode if list_mode else QListView.ViewMode.IconMode
        )
        self.view.setIconSize(QSize(32, 32) if list_mode else QSize(96, 96))
        self.view.setGridSize(QSize() if list_mode else QSize(150, 132))

    def _selected(self, current: QModelIndex, _previous: QModelIndex):
        asset = self.model.data(current, TEXTURE_ROLE)
        if asset is not None:
            self.textureSelected.emit(asset)

    def _activated(self, index: QModelIndex):
        asset = self.model.data(index, TEXTURE_ROLE)
        if asset is not None:
            self.textureActivated.emit(asset)


class TextureCanvas(QGraphicsView):
    zoomChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene_graph = QGraphicsScene(self)
        self.setScene(self.scene_graph)
        self.item: QGraphicsPixmapItem | None = None
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setBackgroundBrush(QBrush(self._checkerboard()))

    @staticmethod
    def _checkerboard() -> QPixmap:
        pixmap = QPixmap(24, 24)
        painter = QPainter(pixmap)
        colors = (QColor("#555555"), QColor("#707070"))
        for y in range(2):
            for x in range(2):
                painter.fillRect(x * 12, y * 12, 12, 12, colors[(x + y) % 2])
        painter.end()
        return pixmap

    def set_image(self, image: QImage) -> None:
        self.scene_graph.clear()
        self.item = self.scene_graph.addPixmap(QPixmap.fromImage(image))
        self.scene_graph.setSceneRect(self.item.boundingRect())
        self.fit_image()

    def fit_image(self):
        if self.item is not None:
            self.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)
            self.zoomChanged.emit(round(self.transform().m11() * 100))

    def actual_size(self):
        self.resetTransform()
        self.zoomChanged.emit(100)

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)
        self.zoomChanged.emit(round(self.transform().m11() * 100))


def _display_image(path: str, channel: str, color_mode: str) -> QImage:
    with Image.open(path) as source:
        rgba = source.convert("RGBA")
        if color_mode == "linear":
            lookup = [round(((value / 255.0) ** 2.2) * 255) for value in range(256)]
            red, green, blue, alpha = rgba.split()
            rgba = Image.merge(
                "RGBA",
                (red.point(lookup), green.point(lookup), blue.point(lookup), alpha),
            )
        if channel == "RGB":
            red, green, blue, _alpha = rgba.split()
            rgba = Image.merge(
                "RGBA", (red, green, blue, Image.new("L", rgba.size, 255))
            )
        elif channel in {"R", "G", "B", "A"}:
            band = rgba.getchannel(channel)
            rgba = Image.merge(
                "RGBA", (band, band, band, Image.new("L", rgba.size, 255))
            )
        return QImage(ImageQt.ImageQt(rgba)).copy()


class TexturePreviewPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.result: TexturePreviewResult | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(3)
        toolbar = QHBoxLayout()
        self.channel = QComboBox()
        self.channel.addItems(["RGBA", "RGB", "R", "G", "B", "A"])
        self.channel.currentTextChanged.connect(self._refresh_image)
        self.color_mode = QComboBox()
        self.color_mode.addItem("sRGB", "srgb")
        self.color_mode.addItem("Linear 预览", "linear")
        self.color_mode.currentIndexChanged.connect(self._refresh_image)
        fit = QToolButton()
        fit.setText("适应")
        fit.clicked.connect(lambda: self.canvas.fit_image())
        actual = QToolButton()
        actual.setText("1:1")
        actual.clicked.connect(lambda: self.canvas.actual_size())
        self.zoom = QLabel("100%")
        self.title = QLabel("未选择纹理")
        toolbar.addWidget(self.title, 1)
        toolbar.addWidget(QLabel("通道"))
        toolbar.addWidget(self.channel)
        toolbar.addWidget(self.color_mode)
        toolbar.addWidget(fit)
        toolbar.addWidget(actual)
        toolbar.addWidget(self.zoom)
        layout.addLayout(toolbar)
        self.canvas = TextureCanvas()
        self.canvas.zoomChanged.connect(lambda value: self.zoom.setText(f"{value}%"))
        layout.addWidget(self.canvas, 1)
        self.info = QLabel("选择 Texture2D 或项目贴图即可查看。")
        layout.addWidget(self.info)

    def set_preview(
        self, texture: TextureAssetRef, result: TexturePreviewResult
    ) -> None:
        self.result = result
        self.title.setText(f"{texture.name} · {origin_label(texture.origin)}")
        self.info.setText(
            f"{result.width} × {result.height} · {texture.texture_format or result.mode} · "
            f"Alpha {'是' if result.has_alpha else '否'} · {'缓存' if result.cached else '已解码'}"
            if result.ok
            else "；".join(result.errors)
        )
        self._refresh_image()

    def _refresh_image(self):
        if (
            self.result is None
            or not self.result.ok
            or not Path(self.result.image_path).is_file()
        ):
            return
        image = _display_image(
            self.result.image_path,
            self.channel.currentText(),
            str(self.color_mode.currentData()),
        )
        self.canvas.set_image(image)


class TextureInspectorWidget(QWidget):
    extractRequested = Signal(object)
    bindRequested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.texture: TextureAssetRef | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        self.title = QLabel("未选择 Texture")
        self.title.setObjectName("InspectorHeading")
        layout.addWidget(self.title)
        self.properties = QTreeWidget()
        self.properties.setHeaderLabels(["属性", "值"])
        self.properties.setRootIsDecorated(False)
        layout.addWidget(self.properties, 1)
        self.links = QTableWidget(0, 4)
        self.links.setHorizontalHeaderLabels(["Renderer", "槽", "Material", "属性"])
        self.links.setMaximumHeight(180)
        layout.addWidget(self.links)
        buttons = QHBoxLayout()
        self.extract = QPushButton("提取副本到 Textures")
        self.extract.clicked.connect(
            lambda: self.texture and self.extractRequested.emit(self.texture)
        )
        self.bind = QPushButton("绑定到当前材质槽")
        self.bind.clicked.connect(
            lambda: self.texture and self.bindRequested.emit(self.texture)
        )
        buttons.addWidget(self.extract)
        buttons.addWidget(self.bind)
        layout.addLayout(buttons)

    def set_texture(self, texture: TextureAssetRef) -> None:
        self.texture = texture
        self.title.setText(texture.name)
        self.properties.clear()
        values = (
            ("来源 Origin", origin_label(texture.origin)),
            ("路径 Path", texture.source_path),
            ("PathID", texture.path_id or "-"),
            ("尺寸 Size", texture.dimensions),
            ("格式 Format", texture.texture_format or "未知"),
            ("Mip Count", texture.mip_count or "-"),
            ("Alpha", "是" if texture.has_alpha else "否/待解码"),
            ("文件大小", texture.file_size),
            ("SHA-256", texture.source_sha256 or "待索引"),
            ("状态", "只读" if texture.read_only else "可绑定"),
        )
        for name, value in values:
            self.properties.addTopLevelItem(QTreeWidgetItem([str(name), str(value)]))
        self.links.setRowCount(0)
        for link in texture.links:
            row = self.links.rowCount()
            self.links.insertRow(row)
            for column, value in enumerate(
                (
                    link.renderer_path,
                    link.material_slot,
                    link.material_name,
                    link.property_name,
                )
            ):
                self.links.setItem(row, column, QTableWidgetItem(str(value)))
        self.extract.setEnabled(texture.read_only)
        self.bind.setEnabled(not texture.read_only and not texture.bundle_path)


class TextureDropFilter(QObject):
    textureDropped = Signal(str)

    def eventFilter(self, _watched, event):
        if event.type() in {QEvent.Type.DragEnter, QEvent.Type.DragMove}:
            if event.mimeData().hasFormat(TEXTURE_MIME):
                event.acceptProposedAction()
                return True
        if event.type() == QEvent.Type.Drop and event.mimeData().hasFormat(
            TEXTURE_MIME
        ):
            resource_id = bytes(event.mimeData().data(TEXTURE_MIME)).decode(
                "utf-8", errors="replace"
            )
            self.textureDropped.emit(resource_id)
            event.acceptProposedAction()
            return True
        return False
