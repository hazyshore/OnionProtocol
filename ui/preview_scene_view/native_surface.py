from __future__ import annotations


from app.i18n import tr

import math
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from core.koi_preview_engine.scene import PreviewScene, PreviewSceneMesh

from .runtime import _NATIVE_SURFACE_BACKEND

class _NativePreviewSurface(QWidget):
    """Native preview surface used instead of QWebEngine/WebGL.

    The previous enhanced viewer embedded HTML/JavaScript into QtWebEngine. On
    some systems the page failed before WebGL or Canvas could start, leaving a
    black rectangle. A direct QOpenGLWidget backend then conflicted with the
    app's translucent frameless window and appeared transparent. This surface
    keeps rendering fully inside Qt/PySide with an explicitly opaque QWidget
    canvas and QPainter software projection. It is not a shader/game-engine
    renderer yet, but it is deterministic, easy to package, and avoids both JS
    path escaping issues and transparent OpenGL composition holes.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NativeOpenGLPreviewSurface")
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self.scene = PreviewScene(title=tr("ui.init.text_15606ce968"))
        self.rotation_x = 0.0
        self.rotation_y = 0.0
        self.rotation_z = 0.0
        self._focus_center = None
        self._focus_radius = None
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.show_faces = True
        self.show_wireframe = True
        self._review_presentation = False
        self._background_color = "#10131c"
        self._scene_tool = "view"
        self.show_grid = True
        self.show_axes = True
        self._selected_mesh_key = ""
        self._last_pos = QPoint()
        self._drag_button = None
        self._max_draw_triangles = 12_000
        self._last_drawn_triangles = 0
        self._last_available_triangles = 0
        self._last_error = ""
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAutoFillBackground(True)
        self.setStyleSheet(
            "#NativeOpenGLPreviewSurface { "
            f"background-color: {self._background_color}; "
            "border: 1px solid #313244; "
            "border-radius: 8px; "
            "}"
        )

    # ------------------------------------------------------------------
    # QOpenGLWidget hooks / QWidget software surface
    # ------------------------------------------------------------------
    def initializeGL(self):  # pragma: no cover - visual runtime path
        # No manual GL state needed.  QPainter draws into the OpenGL-backed FBO.
        pass

    def resizeGL(self, width: int, height: int):  # pragma: no cover - visual runtime path
        pass

    def paintGL(self):  # pragma: no cover - visual runtime path
        self._paint_surface()

    def paintEvent(self, event):
        self._paint_surface()

    # ------------------------------------------------------------------
    # Scene API
    # ------------------------------------------------------------------
    def load_scene(self, scene: PreviewScene):
        self.scene = scene or PreviewScene(title=tr("ui.init.text_15606ce968"))
        self.reset_view(update=False)
        self.update()

    def sync_scene_edits(self) -> None:
        self.update()

    def reset_view(self, *, update: bool = True):
        # Front view: X is screen-horizontal, Z is screen-vertical and Y is
        # depth. Orbiting may tilt it, while every reset returns to Z-up.
        self.rotation_x = 0.0
        self.rotation_y = 0.0
        self.rotation_z = 0.0
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._focus_center = None
        self._focus_radius = None
        if update:
            self.update()

    def focus_mesh(self, mesh: PreviewSceneMesh | None):
        bounds = self._mesh_bounds(mesh) if mesh is not None else None
        if bounds is None:
            return
        lo, hi = bounds
        self._focus_center = (
            (lo[0] + hi[0]) / 2.0,
            (lo[1] + hi[1]) / 2.0,
            (lo[2] + hi[2]) / 2.0,
        )
        self._focus_radius = max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1e-6) / 2.0
        self.rotation_x = 0.0
        self.rotation_y = 0.0
        self.rotation_z = 0.0
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.update()

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------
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
            self.rotation_y += dx * 0.010
            self.rotation_x += dy * 0.010
        else:
            self.pan_x += dx
            self.pan_y += dy
        self.update()

    def mouseReleaseEvent(self, event):
        self._drag_button = None

    def mouseDoubleClickEvent(self, event):
        self.reset_view()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta > 0:
            self.zoom *= 1.10
        elif delta < 0:
            self.zoom /= 1.10
        self.zoom = max(0.05, min(self.zoom, 40.0))
        self.update()

    # ------------------------------------------------------------------
    # Drawing
    # ------------------------------------------------------------------
    def _paint_surface(self):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(self._background_color))
        if self.show_grid:
            self._draw_grid(painter)
        if not self.scene or not self.scene.meshes:
            self._draw_center_text(painter, "No model loaded. Load an OBJ set or GLB.")
            self._draw_status(painter, mode=_NATIVE_SURFACE_BACKEND, extra="empty")
            painter.end()
            return
        try:
            self._draw_scene(painter)
            self._last_error = ""
        except Exception as exc:
            self._last_error = str(exc)
            self._draw_center_text(painter, f"Native preview draw failed:\n{exc}")
        if not self._review_presentation:
            self._draw_status(painter, mode=_NATIVE_SURFACE_BACKEND)
        painter.end()

    def _draw_grid(self, painter: QPainter):
        rect = self.rect()
        pen = QPen(QColor(137, 180, 250, 34), 1)
        painter.setPen(pen)
        step = max(34, min(rect.width(), rect.height()) // 9)
        cx = rect.center().x() + int(self.pan_x)
        cy = rect.center().y() + int(self.pan_y)
        x = cx % step
        while x < rect.width():
            painter.drawLine(x, 0, x, rect.height())
            x += step
        y = cy % step
        while y < rect.height():
            painter.drawLine(0, y, rect.width(), y)
            y += step

    def _draw_center_text(self, painter: QPainter, text: str):
        painter.setPen(QColor("#cdd6f4"))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, text)

    def _draw_status(self, painter: QPainter, *, mode: str, extra: str = ""):
        scene = self.scene or PreviewScene(title="Native Preview")
        warnings = list(scene.warnings or [])
        if self._last_error:
            warnings.insert(0, self._last_error)
        lines = [
            scene.title or "Native Preview",
            f"Mode: {mode}" + (f" | {extra}" if extra else ""),
            f"Meshes: {scene.mesh_count} | Vertices: {scene.vertex_count} | Triangles: {scene.triangle_count}",
            f"Zoom: {self.zoom:.2f}x | Left drag orbit / wheel zoom / right drag pan / double-click reset",
        ]
        if warnings:
            lines.append("Notes: " + " | ".join(str(item) for item in warnings[:3]))
        text = "\n".join(lines)
        painter.save()
        painter.setPen(QColor("#d7e1f2"))
        painter.setBrush(QColor(12, 15, 24, 218))
        fm = painter.fontMetrics()
        width = min(max(fm.horizontalAdvance(max(lines, key=len)) + 24, 260), max(260, self.width() - 26))
        height = fm.lineSpacing() * len(lines) + 18
        painter.drawRoundedRect(12, 10, width, height, 10, 10)
        painter.drawText(24, 22, width - 20, height - 14, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, text)
        painter.restore()

    def _scene_center_radius(self):
        if self._focus_center is not None and self._focus_radius is not None:
            return self._focus_center, max(float(self._focus_radius), 1e-6)
        try:
            center, radius = self.scene.center_radius()
            return center, max(float(radius), 1e-6)
        except Exception:
            return (0.0, 0.0, 0.0), 1.0

    def _project(self, x: float, y: float, z: float, center, radius: float):
        x -= center[0]
        y -= center[1]
        z -= center[2]
        # Camera basis for the authoring view: world X -> screen X,
        # world Z -> screen Y, and world -Y -> camera depth.
        y, z = z, -y
        cx = math.cos(self.rotation_x)
        sx = math.sin(self.rotation_x)
        cy = math.cos(self.rotation_y)
        sy = math.sin(self.rotation_y)
        cz = math.cos(self.rotation_z)
        sz = math.sin(self.rotation_z)
        y1 = y * cx - z * sx
        z1 = y * sx + z * cx
        x2 = x * cy + z1 * sy
        z2 = -x * sy + z1 * cy
        x3 = x2 * cz - y1 * sz
        y3 = x2 * sz + y1 * cz
        scale = min(max(self.width(), 1), max(self.height(), 1)) * 0.42 * self.zoom / radius
        persp = 1.0 if self._review_presentation else 1.0 / max(0.22, 1.0 + z2 * 0.12 / radius)
        sx2 = self.width() / 2.0 + self.pan_x + x3 * scale * persp
        sy2 = self.height() / 2.0 + self.pan_y - y3 * scale * persp
        return sx2, sy2, z2

    def _triangle_count(self, mesh: PreviewSceneMesh) -> int:
        indices = mesh.indices or []
        if len(indices) >= 3:
            return len(indices) // 3
        return len(mesh.positions or []) // 9

    def _triangle_at(self, mesh: PreviewSceneMesh, triangle_index: int) -> tuple[int, int, int] | None:
        indices = mesh.indices or []
        if len(indices) >= 3:
            base = triangle_index * 3
            if base + 2 >= len(indices):
                return None
            return int(indices[base]), int(indices[base + 1]), int(indices[base + 2])
        vertex_count = len(mesh.positions) // 3
        base = triangle_index * 3
        if base + 2 >= vertex_count:
            return None
        return base, base + 1, base + 2

    def _triangle_budgets(self, meshes: list[PreviewSceneMesh]) -> dict[str, int]:
        counts = [(mesh, self._triangle_count(mesh)) for mesh in meshes]
        available = sum(count for _, count in counts)
        self._last_available_triangles = available
        if available <= self._max_draw_triangles:
            return {self._mesh_key(mesh): count for mesh, count in counts}
        target = max(1, self._max_draw_triangles)
        budgets: dict[str, int] = {}
        for mesh, count in counts:
            if count <= 0:
                continue
            share = int(target * (count / max(available, 1)))
            budget = max(8, share)
            if self._is_selected_mesh(mesh):
                budget = int(budget * 1.35)
            budgets[self._mesh_key(mesh)] = min(count, budget)
        total_budget = sum(budgets.values())
        if total_budget > target:
            scale = target / max(total_budget, 1)
            for key, value in list(budgets.items()):
                budgets[key] = max(4, int(value * scale))
        return budgets

    def _draw_scene(self, painter: QPainter):
        center, radius = self._scene_center_radius()
        draw_items: list[tuple[float, list[tuple[float, float]], QColor, QColor, bool]] = []
        visible_meshes = [mesh for mesh in self.scene.meshes if getattr(mesh, "visible", True) and len(mesh.positions or []) >= 9]
        budgets = self._triangle_budgets(visible_meshes)
        total_triangles = 0
        for mesh in visible_meshes:
            positions = mesh.positions or []
            mesh_triangle_count = self._triangle_count(mesh)
            budget = budgets.get(self._mesh_key(mesh), 0)
            if mesh_triangle_count <= 0 or budget <= 0:
                continue
            color = (0.84, 0.86, 0.90, 1.0) if self._review_presentation else (
                _profile_color(mesh) or mesh.color or (0.54, 0.70, 0.98, 1.0)
            )
            try:
                r = int(max(0, min(255, float(color[0]) * 255)))
                g = int(max(0, min(255, float(color[1]) * 255)))
                b = int(max(0, min(255, float(color[2]) * 255)))
                alpha_limit = 245 if self._review_presentation else 150
                a = int(max(45, min(245, float(color[3] if len(color) > 3 else 1.0) * alpha_limit)))
            except Exception:
                r, g, b, a = 137, 180, 250, 120
            selected = self._is_selected_mesh(mesh) and not self._review_presentation
            fill = QColor(255, 159, 42, 82) if selected else QColor(r, g, b, a)
            stroke = QColor(255, 159, 42, 255) if selected else QColor(r, g, b, 224)
            step = max(1, math.ceil(mesh_triangle_count / max(budget, 1)))
            drawn_for_mesh = 0
            for tri_index in range(0, mesh_triangle_count, step):
                if drawn_for_mesh >= budget:
                    break
                tri = self._triangle_at(mesh, tri_index)
                if tri is None:
                    continue
                pts: list[tuple[float, float]] = []
                vertices: list[tuple[float, float, float]] = []
                zsum = 0.0
                ok = True
                for vi in tri:
                    base = int(vi) * 3
                    if base + 2 >= len(positions):
                        ok = False
                        break
                    vertex = (float(positions[base]), float(positions[base + 1]), float(positions[base + 2]))
                    vertices.append(vertex)
                    px, py, pz = self._project(*vertex, center, radius)
                    pts.append((px, py))
                    zsum += pz
                if ok and len(pts) == 3:
                    triangle_fill = fill
                    if self._review_presentation:
                        shade = self._triangle_light(vertices)
                        triangle_fill = QColor(
                            int(max(0, min(255, r * shade))),
                            int(max(0, min(255, g * shade))),
                            int(max(0, min(255, b * shade))),
                            a,
                        )
                    draw_items.append((zsum / 3.0, pts, triangle_fill, stroke, selected))
                    total_triangles += 1
                    drawn_for_mesh += 1
        self._last_drawn_triangles = total_triangles
        draw_items.sort(key=lambda item: item[0], reverse=True)
        for _, pts, fill, stroke, selected in draw_items:
            poly = QPolygonF()
            for x, y in pts:
                poly.append(QPointF(x, y))
            if self.show_faces:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawPolygon(poly)
            if self.show_wireframe:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(stroke, 2 if selected else 1))
                painter.drawPolygon(poly)
        self._draw_selection_overlay(painter, center, radius)
        if self._last_available_triangles > self._last_drawn_triangles:
            painter.setPen(QColor("#f9e2af"))
            painter.drawText(
                14,
                self.height() - 16,
                f"Software preview LOD: {self._last_drawn_triangles}/{self._last_available_triangles} triangles. "
                "Install PyVistaQt/VTK for full-detail rendering.",
            )

    @staticmethod
    def _triangle_light(vertices: list[tuple[float, float, float]]) -> float:
        if len(vertices) != 3:
            return 1.0
        a, b, c = vertices
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if length <= 1e-12:
            return 0.6
        # Two-sided Lambert lighting keeps imported meshes readable even when
        # triangle winding differs between exporters.
        dot = abs((nx * 0.35 + ny * -0.55 + nz * 0.76) / length)
        return 0.38 + 0.62 * max(0.0, min(1.0, dot))

    def _mesh_key(self, mesh: PreviewSceneMesh) -> str:
        return (mesh.source_path or mesh.name or "").strip().lower()

    def _is_selected_mesh(self, mesh: PreviewSceneMesh) -> bool:
        return bool(self._selected_mesh_key and self._mesh_key(mesh) == self._selected_mesh_key)

    def _selected_mesh(self) -> PreviewSceneMesh | None:
        if not self._selected_mesh_key:
            return None
        for mesh in self.scene.meshes:
            if getattr(mesh, "visible", True) and self._mesh_key(mesh) == self._selected_mesh_key:
                return mesh
        return None

    def _mesh_bounds(self, mesh: PreviewSceneMesh) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        positions = mesh.positions or []
        if len(positions) < 3:
            return None
        xs: list[float] = []
        ys: list[float] = []
        zs: list[float] = []
        for index in range(0, len(positions) - 2, 3):
            try:
                xs.append(float(positions[index]))
                ys.append(float(positions[index + 1]))
                zs.append(float(positions[index + 2]))
            except Exception:
                continue
        if not xs:
            return None
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def _draw_selection_overlay(self, painter: QPainter, scene_center, scene_radius: float) -> None:
        if self._review_presentation:
            return
        mesh = self._selected_mesh()
        if mesh is None:
            return
        bounds = self._mesh_bounds(mesh)
        if bounds is None:
            return
        lo, hi = bounds
        corners = [
            (lo[0], lo[1], lo[2]),
            (hi[0], lo[1], lo[2]),
            (hi[0], hi[1], lo[2]),
            (lo[0], hi[1], lo[2]),
            (lo[0], lo[1], hi[2]),
            (hi[0], lo[1], hi[2]),
            (hi[0], hi[1], hi[2]),
            (lo[0], hi[1], hi[2]),
        ]
        projected = [self._project(x, y, z, scene_center, scene_radius) for x, y, z in corners]
        edges = (
            (0, 1), (1, 2), (2, 3), (3, 0),
            (4, 5), (5, 6), (6, 7), (7, 4),
            (0, 4), (1, 5), (2, 6), (3, 7),
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#ff9f2a"), 2))
        for a, b in edges:
            painter.drawLine(QPointF(projected[a][0], projected[a][1]), QPointF(projected[b][0], projected[b][1]))

        center = ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0)
        pivot_x, pivot_y, _ = self._project(center[0], center[1], center[2], scene_center, scene_radius)
        painter.setBrush(QColor("#ff9f2a"))
        painter.setPen(QPen(QColor("#242424"), 1))
        painter.drawEllipse(QPointF(pivot_x, pivot_y), 5, 5)

        if self._scene_tool != "view":
            span = max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1e-6)
            axis_len = max(span * 0.42, scene_radius * 0.08)
            for delta, color in (
                ((axis_len, 0.0, 0.0), "#f45f56"),
                ((0.0, axis_len, 0.0), "#8bd450"),
                ((0.0, 0.0, axis_len), "#67a9ff"),
            ):
                end = (center[0] + delta[0], center[1] + delta[1], center[2] + delta[2])
                end_x, end_y, _ = self._project(end[0], end[1], end[2], scene_center, scene_radius)
                painter.setPen(QPen(QColor(color), 4))
                painter.drawLine(QPointF(pivot_x, pivot_y), QPointF(end_x, end_y))
                painter.setBrush(QColor(color))
                painter.setPen(QPen(QColor("#242424"), 1))
                painter.drawEllipse(QPointF(end_x, end_y), 5, 5)
        painter.restore()

    def set_selected_mesh(self, mesh: PreviewSceneMesh | None) -> None:
        key = self._mesh_key(mesh) if mesh is not None else ""
        if self._selected_mesh_key == key:
            return
        self._selected_mesh_key = key
        self.update()

    def set_scene_tool(self, tool: str) -> None:
        tool = str(tool or "view")
        if tool not in {"view", "move", "rotate", "scale", "rect"}:
            tool = "view"
        if self._scene_tool == tool:
            return
        self._scene_tool = tool
        self.update()

    def set_display_mode(self, mode: str) -> None:
        mode = str(mode or "solid_wire")
        self.show_faces = mode != "wireframe"
        self.show_wireframe = mode != "solid"
        self.update()

    def set_review_presentation(self, enabled: bool = True) -> None:
        self._review_presentation = bool(enabled)
        self._background_color = "#090b2d" if enabled else "#10131c"
        self.show_faces = True
        self.show_wireframe = not enabled
        self.show_grid = not enabled
        self.show_axes = not enabled
        self.setStyleSheet(
            "#NativeOpenGLPreviewSurface { "
            f"background-color: {self._background_color}; "
            "border: 1px solid #313244; border-radius: 8px; }"
        )
        self.reset_view()

    def set_grid_visible(self, visible: bool) -> None:
        self.show_grid = bool(visible)
        self.update()

    def set_axes_visible(self, visible: bool) -> None:
        self.show_axes = bool(visible)
        self.update()


def _profile_color(mesh: PreviewSceneMesh) -> tuple[float, float, float, float] | None:
    shader_info = getattr(mesh, "shader_info", None)
    if not isinstance(shader_info, dict):
        return None
    properties = shader_info.get("properties")
    if not isinstance(properties, dict):
        return None
    colors = properties.get("colors")
    if not isinstance(colors, dict):
        return None
    for key in ("_Color", "_MainColor", "_BaseColor", "_TintColor"):
        value = colors.get(key)
        if not isinstance(value, (list, tuple)) or len(value) < 3:
            continue
        try:
            alpha = float(value[3]) if len(value) > 3 else 1.0
            return (float(value[0]), float(value[1]), float(value[2]), alpha)
        except Exception:
            continue
    return None
