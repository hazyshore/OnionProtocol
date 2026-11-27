from __future__ import annotations


from app.i18n import tr

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from core.koi_loader.obj_preview import ObjMesh, load_obj_mesh


@dataclass
class PreviewMeshItem:
    """A mesh item inside the lightweight software preview scene."""

    mesh: ObjMesh
    name: str = ""
    visible: bool = True
    source_path: str = ""
    color_index: int = 0

    @property
    def display_name(self) -> str:
        return self.name or self.mesh.name or Path(self.source_path or self.mesh.path).stem or "OBJ Mesh"


class MeshPreviewWidget(QWidget):
    """Small built-in software 3D OBJ previewer.

    It deliberately avoids OpenGL/Qt3D so the main application keeps running on
    systems without extra graphics modules.  Stage 2 adds a *scene* mode: the
    viewer can keep multiple OBJ meshes in the same coordinate space, toggle
    each one on/off, and rotate/zoom/pan them together.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("MeshPreviewWidget")
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self.mesh: ObjMesh | None = None  # Backward-compatible pointer to the first/last mesh.
        self.mesh_items: list[PreviewMeshItem] = []
        self.rotation_x = -18.0
        self.rotation_y = 28.0
        self.rotation_z = 0.0
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.show_wireframe = True
        self.show_faces = True
        self._last_pos = QPoint()
        self._drag_button = None
        self._max_draw_faces = 9000
        self._max_draw_points = 7000
        self._palette = [
            QColor(137, 180, 250),
            QColor(166, 227, 161),
            QColor(249, 226, 175),
            QColor(245, 194, 231),
            QColor(148, 226, 213),
            QColor(250, 179, 135),
            QColor(203, 166, 247),
        ]

    # ------------------------------------------------------------------
    # Mesh/scene API
    # ------------------------------------------------------------------
    def load_obj(self, path: str) -> ObjMesh:
        """Load a single OBJ and replace the current scene."""
        mesh = load_obj_mesh(path)
        self.set_mesh(mesh)
        return mesh

    def add_obj(self, path: str | Path, *, name: str = "", visible: bool = True) -> ObjMesh:
        """Load an OBJ and append it to the current preview scene."""
        mesh = load_obj_mesh(path)
        self.add_mesh(mesh, name=name, visible=visible, source_path=str(path))
        return mesh

    def load_objs(self, paths: list[str | Path], *, replace: bool = True) -> list[ObjMesh]:
        """Load multiple OBJ files into the preview scene."""
        if replace:
            self.clear_meshes(reset_view=False)
        loaded: list[ObjMesh] = []
        for path in paths:
            mesh = load_obj_mesh(path)
            self.add_mesh(mesh, source_path=str(path), visible=True, reset_view=False)
            loaded.append(mesh)
        if loaded:
            self.mesh = loaded[0]
            self.reset_view()
        else:
            self.update()
        return loaded

    def set_mesh(self, mesh: ObjMesh | None):
        if mesh is None:
            self.mesh = None
            self.mesh_items = []
        else:
            self.mesh = mesh
            self.mesh_items = [PreviewMeshItem(mesh=mesh, name=mesh.name, source_path=mesh.path, color_index=0)]
        self.reset_view()
        self.update()

    def set_meshes(self, meshes: list[ObjMesh]):
        self.mesh_items = []
        for index, mesh in enumerate(meshes):
            self.mesh_items.append(PreviewMeshItem(mesh=mesh, name=mesh.name, source_path=mesh.path, color_index=index))
        self.mesh = meshes[0] if meshes else None
        self.reset_view()
        self.update()

    def add_mesh(
        self,
        mesh: ObjMesh,
        *,
        name: str = "",
        visible: bool = True,
        source_path: str = "",
        reset_view: bool = True,
    ):
        self.mesh_items.append(
            PreviewMeshItem(
                mesh=mesh,
                name=name or mesh.name,
                visible=visible,
                source_path=source_path or mesh.path,
                color_index=len(self.mesh_items),
            )
        )
        self.mesh = self.mesh_items[0].mesh if self.mesh_items else None
        if reset_view:
            self.reset_view()
        self.update()

    def clear_meshes(self, *, reset_view: bool = True):
        self.mesh = None
        self.mesh_items = []
        if reset_view:
            self.reset_view()
        self.update()

    def set_mesh_visible(self, index: int, visible: bool):
        if 0 <= index < len(self.mesh_items):
            self.mesh_items[index].visible = bool(visible)
            self.update()

    def set_all_visible(self, visible: bool):
        for item in self.mesh_items:
            item.visible = bool(visible)
        self.update()

    def visible_items(self) -> list[PreviewMeshItem]:
        return [item for item in self.mesh_items if item.visible and not item.mesh.is_empty]

    def scene_summary(self) -> dict:
        total_vertices = sum(item.mesh.vertex_count for item in self.mesh_items)
        total_faces = sum(item.mesh.face_count for item in self.mesh_items)
        visible = self.visible_items()
        return {
            "mesh_count": len(self.mesh_items),
            "visible_count": len(visible),
            "vertex_count": total_vertices,
            "face_count": total_faces,
            "visible_vertex_count": sum(item.mesh.vertex_count for item in visible),
            "visible_face_count": sum(item.mesh.face_count for item in visible),
        }

    # ------------------------------------------------------------------
    # View controls
    # ------------------------------------------------------------------
    def reset_view(self):
        self.rotation_x = -18.0
        self.rotation_y = 28.0
        self.rotation_z = 0.0
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.update()

    def toggle_wireframe(self):
        self.show_wireframe = not self.show_wireframe
        self.update()

    def toggle_faces(self):
        self.show_faces = not self.show_faces
        self.update()

    def mousePressEvent(self, event):
        self._last_pos = event.position().toPoint()
        self._drag_button = event.button()
        self.setFocus(Qt.FocusReason.MouseFocusReason)

    def mouseMoveEvent(self, event):
        if not self._drag_button:
            return
        pos = event.position().toPoint()
        dx = pos.x() - self._last_pos.x()
        dy = pos.y() - self._last_pos.y()
        self._last_pos = pos
        if self._drag_button == Qt.MouseButton.LeftButton:
            self.rotation_y += dx * 0.45
            self.rotation_x += dy * 0.45
        else:
            self.pan_x += dx
            self.pan_y += dy
        self.update()

    def mouseReleaseEvent(self, event):
        self._drag_button = None

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta > 0:
            self.zoom *= 1.10
        elif delta < 0:
            self.zoom /= 1.10
        self.zoom = max(0.08, min(self.zoom, 25.0))
        self.update()

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#10131c"))
        self._draw_grid(painter)
        visible_items = self.visible_items()
        if not self.mesh_items or not visible_items:
            self._draw_empty(painter, tr("ui.paintevent.text_5bad61c948"))
            painter.end()
            return
        try:
            self._draw_scene(painter, visible_items)
        except Exception as exc:
            self._draw_empty(painter, tr("ui.paintevent.text_5f5565e61a", value1=exc))
        painter.end()

    def _draw_empty(self, painter: QPainter, text: str):
        painter.setPen(QColor("#8d96aa"))
        font = QFont()
        font.setPointSize(10)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, text)

    def _draw_grid(self, painter: QPainter):
        w = self.width()
        h = self.height()
        center_x = w / 2 + self.pan_x
        center_y = h / 2 + self.pan_y
        painter.setPen(QPen(QColor(255, 255, 255, 18), 1))
        step = 32
        for x in range(int(center_x) % step, w, step):
            painter.drawLine(x, 0, x, h)
        for y in range(int(center_y) % step, h, step):
            painter.drawLine(0, y, w, y)
        painter.setPen(QPen(QColor(137, 180, 250, 70), 1))
        painter.drawLine(int(center_x), 0, int(center_x), h)
        painter.drawLine(0, int(center_y), w, int(center_y))

    def _rotate_vertex(self, x: float, y: float, z: float) -> Tuple[float, float, float]:
        rx = math.radians(self.rotation_x)
        ry = math.radians(self.rotation_y)
        rz = math.radians(self.rotation_z)
        cosx, sinx = math.cos(rx), math.sin(rx)
        cosy, siny = math.cos(ry), math.sin(ry)
        cosz, sinz = math.cos(rz), math.sin(rz)

        # X rotation
        y, z = y * cosx - z * sinx, y * sinx + z * cosx
        # Y rotation
        x, z = x * cosy + z * siny, -x * siny + z * cosy
        # Z rotation
        x, y = x * cosz - y * sinz, x * sinz + y * cosz
        return x, y, z

    def _project(self, x: float, y: float, z: float, scale: float) -> Tuple[float, float, float]:
        # Mild perspective: enough depth cue without needing a full camera stack.
        camera = 4.2
        depth = max(0.18, camera - z * 0.42)
        factor = camera / depth
        sx = self.width() / 2 + self.pan_x + x * scale * factor
        sy = self.height() / 2 + self.pan_y - y * scale * factor
        return sx, sy, z

    def _scene_bounds(self, items: list[PreviewMeshItem]):
        xs: list[float] = []
        ys: list[float] = []
        zs: list[float] = []
        for item in items:
            for x, y, z in item.mesh.vertices:
                xs.append(x)
                ys.append(y)
                zs.append(z)
        if not xs:
            return (0.0, 0.0, 0.0), 1.0
        lo = (min(xs), min(ys), min(zs))
        hi = (max(xs), max(ys), max(zs))
        center = ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0)
        max_dist = 0.0
        cx, cy, cz = center
        for item in items:
            for x, y, z in item.mesh.vertices:
                dx, dy, dz = x - cx, y - cy, z - cz
                max_dist = max(max_dist, (dx * dx + dy * dy + dz * dz) ** 0.5)
        return center, max(max_dist, 1e-6)

    def _prepare_vertices(self, mesh: ObjMesh, scene_center: tuple[float, float, float], scene_radius: float):
        cx, cy, cz = scene_center
        scale = min(self.width(), self.height()) * 0.38 * self.zoom / max(scene_radius, 1e-6)
        prepared = []
        for x, y, z in mesh.vertices:
            rx, ry, rz = self._rotate_vertex(x - cx, y - cy, z - cz)
            sx, sy, depth = self._project(rx, ry, rz, scale)
            prepared.append((sx, sy, depth, rx, ry, rz))
        return prepared

    def _face_normal_z(self, prepared, indices: Tuple[int, ...]) -> float:
        if len(indices) < 3:
            return 0.0
        try:
            _, _, _, ax, ay, az = prepared[indices[0]]
            _, _, _, bx, by, bz = prepared[indices[1]]
            _, _, _, cx, cy, cz = prepared[indices[2]]
            ux, uy, uz = bx - ax, by - ay, bz - az
            vx, vy, vz = cx - ax, cy - ay, cz - az
            nx = uy * vz - uz * vy
            ny = uz * vx - ux * vz
            nz = ux * vy - uy * vx
            length = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
            return nz / length
        except Exception:
            return 0.0

    def _mesh_color(self, item: PreviewMeshItem) -> QColor:
        color = getattr(item.mesh, "diffuse_color", None)
        if color:
            try:
                r, g, b = color
                return QColor(int(max(0, min(1, r)) * 255), int(max(0, min(1, g)) * 255), int(max(0, min(1, b)) * 255))
            except Exception:
                pass
        return self._palette[item.color_index % len(self._palette)]

    def _draw_scene(self, painter: QPainter, items: list[PreviewMeshItem]):
        scene_center, scene_radius = self._scene_bounds(items)
        prepared_by_index = [self._prepare_vertices(item.mesh, scene_center, scene_radius) for item in items]
        drawable_faces = []
        drawable_points = []

        remaining_faces = self._max_draw_faces
        remaining_points = self._max_draw_points
        for item_index, item in enumerate(items):
            mesh = item.mesh
            prepared = prepared_by_index[item_index]
            color = self._mesh_color(item)
            if mesh.faces and remaining_faces > 0:
                faces = mesh.faces[:remaining_faces]
                remaining_faces -= len(faces)
                for face in faces:
                    valid = [idx for idx in face.indices if 0 <= idx < len(prepared)]
                    if len(valid) < 3:
                        continue
                    avg_z = sum(prepared[idx][2] for idx in valid) / len(valid)
                    normal_z = self._face_normal_z(prepared, tuple(valid))
                    drawable_faces.append((avg_z, normal_z, valid, prepared, color))
            elif remaining_points > 0:
                pts = prepared[:remaining_points]
                remaining_points -= len(pts)
                drawable_points.extend((sx, sy, color) for sx, sy, *_ in pts)

        drawable_faces.sort(key=lambda item: item[0])

        if self.show_faces:
            painter.setPen(QPen(QColor(180, 210, 255, 36), 1))
            for avg_z, normal_z, indices, prepared, base_color in drawable_faces:
                brightness = max(32, min(115, int(58 + normal_z * 48)))
                brush = QColor(base_color)
                brush.setAlpha(brightness)
                poly = QPolygonF([QPointF(prepared[idx][0], prepared[idx][1]) for idx in indices])
                painter.setBrush(brush)
                painter.drawPolygon(poly)

        if self.show_wireframe:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for _, _, indices, prepared, base_color in drawable_faces:
                pen_color = QColor(base_color)
                pen_color.setAlpha(135)
                painter.setPen(QPen(pen_color, 1))
                points = [QPointF(prepared[idx][0], prepared[idx][1]) for idx in indices]
                if len(points) >= 2:
                    painter.drawPolygon(QPolygonF(points))

        if drawable_points:
            for sx, sy, color in drawable_points:
                point_color = QColor(color)
                point_color.setAlpha(180)
                painter.setPen(QPen(point_color, 2))
                painter.drawPoint(QPointF(sx, sy))

        self._draw_overlay(painter)

    def _draw_overlay(self, painter: QPainter):
        painter.setPen(QColor("#cfd3e6"))
        font = QFont()
        font.setPointSize(9)
        painter.setFont(font)
        summary = self.scene_summary()
        first_name = self.mesh_items[0].display_name if self.mesh_items else "OBJ Mesh"
        title = first_name if summary["mesh_count"] == 1 else tr("ui.draw_overlay.text_881f6de681", value1=summary['visible_count'], value2=summary['mesh_count'])
        lines = [
            title,
            tr("ui.draw_overlay.text_7897cb9f79", value1=summary['visible_vertex_count'], value2=summary['vertex_count'], value3=summary['visible_face_count'], value4=summary['face_count']),
            tr("ui.draw_overlay.text_135340b089", value1=self.rotation_x, value2=self.rotation_y, value3=self.zoom),
            tr("ui.draw_overlay.text_35d778f828"),
        ]
        if summary["visible_face_count"] > self._max_draw_faces:
            lines.append(tr("ui.draw_overlay.text_2167a4dc02", value1=self._max_draw_faces))
        text = "\n".join(lines)
        rect = self.rect().adjusted(12, 10, -12, -10)
        painter.setPen(QColor(0, 0, 0, 120))
        painter.drawText(rect.adjusted(1, 1, 1, 1), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, text)
        painter.setPen(QColor("#d7e1f2"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, text)
