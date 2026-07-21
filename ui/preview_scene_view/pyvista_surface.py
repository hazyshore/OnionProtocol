from __future__ import annotations


from app.i18n import tr

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from core.koi_preview_engine.scene import PreviewScene, PreviewSceneMesh

from .camera import rotate_vector
from .controls import FAST_PAN_MODIFIER, FOCUS_KEY, ORBIT_BUTTON, ORBIT_MODIFIER, PAN_BUTTON
from .interactor import _UnitySceneQtInteractor
from .runtime import _PYVISTA_AVAILABLE, _PYVISTA_ERROR, _QtInteractor, _np, _pv

class _PyVistaPreviewSurface(QWidget):
    """VTK/PyVistaQt-backed preview surface.

    This is the preferred enhanced preview backend.  It avoids QtWebEngine and
    JavaScript entirely, and it also avoids nesting a raw QOpenGLWidget inside
    OnionProtocol's translucent main window.  PyVistaQt owns the VTK render
    window and gives us mature camera/lighting/interaction controls.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PyVistaPreviewSurface")
        self.setMinimumHeight(320)
        self.scene = PreviewScene(title=tr("ui.init.text_2c72d98ba4"))
        self._last_error = ""
        self._plotter = None
        self._interaction_mode = ""
        self._last_mouse_pos = QPoint()
        self._display_mode = "solid_wire"
        self._review_presentation = False
        self._background_color = "#10131c"
        self._scene_tool = "view"
        self._grid_visible = True
        self._axes_visible = True
        self._selected_mesh_key = ""
        self._texture_preview_enabled = True
        self._texture_cache: dict[str, tuple[int, int, object]] = {}
        self._mesh_actors: dict[str, object] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        if not _PYVISTA_AVAILABLE:
            self._fallback = QLabel(
                tr("ui.init.text_c6df394244", value1=_PYVISTA_ERROR)
            )
            self._fallback.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._fallback.setWordWrap(True)
            self._fallback.setStyleSheet(
                "background-color: #10131c; color: #cdd6f4; "
                "border: 1px solid #313244; border-radius: 8px; padding: 16px;"
            )
            layout.addWidget(self._fallback, 1)
            return
        try:
            if _UnitySceneQtInteractor is not None:
                self._plotter = _UnitySceneQtInteractor(self, parent=self)
            else:
                self._plotter = _QtInteractor(parent=self)
            # Keep the VTK viewport visually consistent with the app theme.
            try:
                self._plotter.set_background(self._background_color)
            except Exception:
                pass
            layout.addWidget(self._plotter, 1)
            try:
                self._plotter.installEventFilter(self)
                self._plotter.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            except Exception:
                pass
            self._draw_empty_scene(tr("ui.init.text_ffb8090061"))
        except Exception as exc:
            self._last_error = str(exc)
            self._plotter = None
            self._fallback = QLabel(
                tr("ui.init.text_61351ba83c", value1=exc)
            )
            self._fallback.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._fallback.setWordWrap(True)
            self._fallback.setStyleSheet(
                "background-color: #10131c; color: #f38ba8; "
                "border: 1px solid #313244; border-radius: 8px; padding: 16px;"
            )
            layout.addWidget(self._fallback, 1)

    @property
    def available(self) -> bool:
        return bool(_PYVISTA_AVAILABLE and self._plotter is not None)

    def _draw_empty_scene(self, message: str = tr("ui.draw_empty_scene.text_2a486fcc09")):
        if not self._plotter:
            return
        try:
            self._plotter.clear()
            self._plotter.set_background(self._background_color)
            self._plotter.add_text(message, position="upper_left", font_size=10, color="#cdd6f4")
            # A small axes/grid cue makes it obvious the viewport is alive.
            if self._grid_visible:
                try:
                    self._plotter.show_grid(color="#45475a")
                except Exception:
                    pass
            if self._axes_visible:
                try:
                    self._plotter.add_axes(line_width=1)
                except Exception:
                    pass
            else:
                try:
                    self._plotter.hide_axes()
                except Exception:
                    pass
            self._plotter.render()
        except Exception as exc:
            self._last_error = str(exc)

    def _mesh_to_polydata(self, mesh: PreviewSceneMesh):
        if _np is None or _pv is None:
            return None, False
        positions = mesh.positions or []
        if len(positions) < 9:
            return None, False
        try:
            points = _np.asarray(positions, dtype="float32").reshape((-1, 3))
        except Exception:
            return None, False
        faces_flat: list[int] = []
        indices = list(mesh.indices or [])
        if len(indices) >= 3:
            for i in range(0, len(indices) - 2, 3):
                a, b, c = int(indices[i]), int(indices[i + 1]), int(indices[i + 2])
                if 0 <= a < len(points) and 0 <= b < len(points) and 0 <= c < len(points):
                    faces_flat.extend([3, a, b, c])
        else:
            for i in range(0, len(points) - 2, 3):
                faces_flat.extend([3, i, i + 1, i + 2])
        if not faces_flat:
            return None, False
        try:
            poly = _pv.PolyData(points, _np.asarray(faces_flat, dtype="int64"))
            try:
                poly.compute_normals(
                    point_normals=True,
                    cell_normals=False,
                    split_vertices=False,
                    consistent_normals=True,
                    auto_orient_normals=False,
                    inplace=True,
                )
            except Exception:
                # PyVista releases differ slightly here. smooth_shading still
                # provides a usable fallback when explicit normals fail.
                pass
            has_texture_coordinates = False
            texcoords = list(mesh.texture_coordinates or [])
            if len(texcoords) >= len(points) * 2:
                try:
                    uv = _np.asarray(texcoords, dtype="float32").reshape((-1, 2))
                    if len(uv) == len(points):
                        poly.point_data["Texture Coordinates"] = uv
                        poly.point_data.active_texture_coordinates_name = "Texture Coordinates"
                        has_texture_coordinates = True
                except Exception:
                    pass
            return poly, has_texture_coordinates
        except Exception:
            return None, False

    def _resolve_texture_path(self, mesh: PreviewSceneMesh) -> Path | None:
        candidates = []
        if mesh.texture_path:
            candidates.append(Path(mesh.texture_path))
        if mesh.material_texture_path:
            candidates.append(Path(mesh.material_texture_path))
        if mesh.material_texture and mesh.source_path:
            candidates.append(Path(mesh.source_path).parent / mesh.material_texture)
        for candidate in candidates:
            try:
                if candidate.exists():
                    return candidate.resolve()
            except Exception:
                continue
        return None

    def _load_texture(self, mesh: PreviewSceneMesh):
        if _pv is None:
            return None
        texture_path = self._resolve_texture_path(mesh)
        if texture_path is None:
            return None
        try:
            stat = texture_path.stat()
            key = str(texture_path)
            signature = (int(stat.st_size), int(stat.st_mtime_ns))
            cached = self._texture_cache.get(key)
            if cached and cached[0] == signature[0] and cached[1] == signature[1]:
                return cached[2]
            texture = _pv.read_texture(str(texture_path))
            self._texture_cache[key] = (signature[0], signature[1], texture)
            return texture
        except Exception:
            return None

    def load_scene(self, scene: PreviewScene, *, reset_camera: bool = True):
        self.scene = scene or PreviewScene(title=tr("ui.init.text_2c72d98ba4"))
        if not self.available:
            return
        camera_snapshot = None if reset_camera else self._camera_snapshot()
        try:
            self._plotter.clear()
            self._mesh_actors.clear()
            self._plotter.set_background(self._background_color)
            self._configure_review_lighting()
            added = 0
            body_as_reference = self._scene_has_worn_parts()
            for idx, mesh in enumerate(self.scene.meshes):
                if self._add_or_update_mesh_actor(mesh, idx, body_as_reference=body_as_reference, add_missing=True):
                    added += 1
            if added <= 0:
                self._draw_empty_scene(tr("ui.load_scene.text_b0e8be0b84"))
                return
            self._draw_selection_overlay()
            if not self._review_presentation:
                try:
                    self._plotter.add_text(
                        tr("ui.load_scene.text_001ea386e1", value1=self.scene.title, value2=self.scene.mesh_count, value3=self.scene.vertex_count, value4=self.scene.triangle_count),
                        position="upper_left",
                        font_size=9,
                        color="#cdd6f4",
                    )
                except Exception:
                    pass
            if self._grid_visible:
                try:
                    self._plotter.show_grid(color="#45475a")
                except Exception:
                    pass
            if self._axes_visible:
                try:
                    self._plotter.add_axes(line_width=1)
                except Exception:
                    pass
            else:
                try:
                    self._plotter.hide_axes()
                except Exception:
                    pass
            try:
                if reset_camera:
                    self._apply_default_camera()
                elif camera_snapshot is not None:
                    self._restore_camera(camera_snapshot)
            except Exception:
                pass
            self._plotter.render()
            self._last_error = ""
        except Exception as exc:
            self._last_error = str(exc)
            self._draw_empty_scene(tr("ui.load_scene.text_c0acca41f4", value1=exc))

    def _add_or_update_mesh_actor(
        self,
        mesh: PreviewSceneMesh,
        idx: int,
        *,
        body_as_reference: bool,
        add_missing: bool,
    ) -> bool:
        key = self._mesh_key(mesh)
        actor = self._mesh_actors.get(key)
        visible = bool(getattr(mesh, "visible", True))
        if not visible:
            if actor is not None:
                self._set_actor_visible(actor, False)
            return False
        poly, has_texcoords = self._mesh_to_polydata(mesh)
        if poly is None:
            return False
        selected = self._is_selected_mesh(mesh)
        role = self._mesh_role(mesh)
        color = mesh.color or (0.54, 0.70, 0.98, 1.0)
        texture = self._load_texture(mesh) if self._texture_preview_enabled else None
        textured = texture is not None and has_texcoords
        rgb = (1.0, 1.0, 1.0) if textured else self._mesh_display_rgb(mesh, role)
        render_settings = self._mesh_render_settings(mesh, role=role, textured=textured)
        opacity = self._mesh_opacity(mesh, role=role, selected=selected, body_as_reference=body_as_reference)
        style, show_edges = self._mesh_render_options()
        if actor is not None:
            self._update_actor_geometry(actor, poly)
            self._set_actor_visible(actor, True)
            self._update_actor_appearance(actor, rgb=rgb, opacity=opacity)
            return True
        if not add_missing:
            return False
        try:
            actor = self._plotter.add_mesh(
                poly,
                color=rgb,
                opacity=opacity,
                style=style,
                show_edges=True if selected else show_edges,
                edge_color="#ff9f2a" if selected else "#313244",
                line_width=2.6 if selected else 1.0,
                texture=texture if textured else None,
                smooth_shading=not textured,
                pbr=False,
                metallic=0.0,
                roughness=render_settings["roughness"],
                ambient=render_settings["ambient"],
                diffuse=render_settings["diffuse"],
                specular=render_settings["specular"],
                specular_power=render_settings["specular_power"],
                name=f"mesh_{idx}_{mesh.name}",
            )
            self._mesh_actors[key] = actor
            return True
        except Exception as exc:
            if textured:
                try:
                    actor = self._plotter.add_mesh(
                        poly,
                        color=tuple(float(max(0.0, min(1.0, color[i]))) for i in range(3)),
                        opacity=opacity,
                        style=style,
                        show_edges=True if selected else show_edges,
                        edge_color="#ff9f2a" if selected else "#313244",
                        line_width=2.6 if selected else 1.0,
                        smooth_shading=True,
                        pbr=False,
                        metallic=0.0,
                        roughness=render_settings["roughness"],
                        ambient=render_settings["ambient"],
                        diffuse=render_settings["diffuse"],
                        specular=render_settings["specular"],
                        specular_power=render_settings["specular_power"],
                        name=f"mesh_{idx}_{mesh.name}",
                    )
                    self._mesh_actors[key] = actor
                    self.scene.warnings.append(f"PyVista textured mesh used solid fallback: {mesh.name} | {exc}")
                    return True
                except Exception as fallback_exc:
                    self.scene.warnings.append(f"PyVista solid fallback failed: {mesh.name} | {fallback_exc}")
            self.scene.warnings.append(tr("ui.add_or_update_mesh_actor.text_e96408a1cc", value1=mesh.name, value2=exc))
            return False

    def _configure_review_lighting(self) -> None:
        if not self._review_presentation or not self.available or _pv is None:
            return
        try:
            self._plotter.remove_all_lights()
            self._plotter.add_light(_pv.Light(light_type="headlight", intensity=0.82))
            self._plotter.add_light(
                _pv.Light(
                    light_type="camera light",
                    position=(-1.0, 0.5, 0.7),
                    focal_point=(0.0, 0.0, 0.0),
                    intensity=0.28,
                )
            )
        except Exception as exc:
            self.scene.warnings.append(tr("ui.configure_review_lighting.text_5a10bc3d25", value1=exc))

    def _update_actor_geometry(self, actor, poly) -> None:
        try:
            mapper = actor.mapper
            if hasattr(mapper, "SetInputData"):
                mapper.SetInputData(poly)
            elif hasattr(mapper, "dataset"):
                mapper.dataset = poly
            if hasattr(mapper, "Update"):
                mapper.Update()
        except Exception:
            pass

    def _update_actor_appearance(self, actor, *, rgb: tuple[float, float, float], opacity: float) -> None:
        try:
            prop = actor.GetProperty() if hasattr(actor, "GetProperty") else getattr(actor, "prop", None)
            if prop is None:
                return
            if hasattr(prop, "SetColor"):
                prop.SetColor(float(rgb[0]), float(rgb[1]), float(rgb[2]))
            if hasattr(prop, "SetOpacity"):
                prop.SetOpacity(float(opacity))
        except Exception:
            pass

    @staticmethod
    def _set_actor_visible(actor, visible: bool) -> None:
        try:
            if hasattr(actor, "SetVisibility"):
                actor.SetVisibility(bool(visible))
            elif hasattr(actor, "visibility"):
                actor.visibility = bool(visible)
        except Exception:
            pass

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

    def sync_scene_edits(self) -> None:
        if not self.available:
            return
        try:
            body_as_reference = self._scene_has_worn_parts()
            for idx, mesh in enumerate(self.scene.meshes):
                self._add_or_update_mesh_actor(mesh, idx, body_as_reference=body_as_reference, add_missing=True)
            self._redraw_selection_overlay()
            self._plotter.render()
        except Exception as exc:
            self._last_error = str(exc)

    def _mesh_bounds(self, mesh: PreviewSceneMesh) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        positions = mesh.positions or []
        if len(positions) < 3 or _np is None:
            return None
        try:
            points = _np.asarray(positions, dtype="float32").reshape((-1, 3))
        except Exception:
            return None
        if len(points) <= 0:
            return None
        mins = points.min(axis=0)
        maxs = points.max(axis=0)
        return (float(mins[0]), float(mins[1]), float(mins[2])), (float(maxs[0]), float(maxs[1]), float(maxs[2]))

    def _draw_selection_overlay(self) -> None:
        if self._review_presentation or not self.available or _pv is None:
            return
        mesh = self._selected_mesh()
        if mesh is None:
            return
        bounds = self._mesh_bounds(mesh)
        if bounds is None:
            return
        lo, hi = bounds
        span = (max(hi[0] - lo[0], 1e-6), max(hi[1] - lo[1], 1e-6), max(hi[2] - lo[2], 1e-6))
        center = ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0)
        size = max(span)
        axis_len = max(size * 0.42, 0.08)
        try:
            cube = _pv.Cube(bounds=(lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]))
            self._plotter.add_mesh(cube, color="#ff9f2a", style="wireframe", line_width=3.0, opacity=1.0, name="selection_bounds")
        except Exception:
            pass
        try:
            pivot_radius = max(size * 0.025, 0.012)
            self._plotter.add_mesh(_pv.Sphere(radius=pivot_radius, center=center), color="#ff9f2a", opacity=1.0, name="selection_pivot")
        except Exception:
            pass
        if self._scene_tool == "view":
            return
        axes = (
            ((axis_len, 0.0, 0.0), "#f45f56", "selection_axis_x"),
            ((0.0, axis_len, 0.0), "#8bd450", "selection_axis_y"),
            ((0.0, 0.0, axis_len), "#67a9ff", "selection_axis_z"),
        )
        tip_radius = max(size * 0.018, 0.009)
        for delta, color, name in axes:
            try:
                end = (center[0] + delta[0], center[1] + delta[1], center[2] + delta[2])
                self._plotter.add_mesh(_pv.Line(center, end), color=color, line_width=6.0, name=name)
                self._plotter.add_mesh(_pv.Sphere(radius=tip_radius, center=end), color=color, opacity=1.0, name=f"{name}_tip")
            except Exception:
                continue

    def _redraw_selection_overlay(self) -> None:
        self._clear_selection_overlay()
        self._draw_selection_overlay()

    def _clear_selection_overlay(self) -> None:
        if not self.available:
            return
        for name in (
            "selection_bounds",
            "selection_pivot",
            "selection_axis_x",
            "selection_axis_y",
            "selection_axis_z",
            "selection_axis_x_tip",
            "selection_axis_y_tip",
            "selection_axis_z_tip",
        ):
            try:
                self._plotter.remove_actor(name, render=False)
            except Exception:
                pass

    def _mesh_role(self, mesh: PreviewSceneMesh) -> str:
        text = f"{mesh.name or ''} {mesh.source_path or ''}".lower()
        for role in (
            "clothes_top",
            "clothes_bottom",
            "underwear",
            "legwear",
            "shoes",
            "eyeline",
            "eyebrow",
            "noseline",
            "hitomi",
            "pupil",
            "eye",
            "hair_front",
            "hair_back",
            "hair_side",
            "hair",
            "head",
            "face",
            "body",
        ):
            if role in text:
                return role
        return ""

    def _scene_has_worn_parts(self) -> bool:
        worn_roles = {"clothes_top", "clothes_bottom", "underwear", "legwear", "shoes"}
        return any(getattr(mesh, "visible", True) and self._mesh_role(mesh) in worn_roles for mesh in self.scene.meshes)

    def _mesh_opacity(self, mesh: PreviewSceneMesh, *, role: str, selected: bool, body_as_reference: bool) -> float:
        shader_info = self._mesh_shader_info(mesh)
        try:
            render_queue = int(shader_info.get("render_queue"))
        except Exception:
            render_queue = 0
        if render_queue >= 3000:
            return self._setting_float(shader_info, "opacity", 0.70, 0.08, 1.0)
        if role in {"body", "head", "face"}:
            return 1.0
        alpha_mode = str(shader_info.get("alpha_mode") or "").lower()
        if alpha_mode == "blend":
            return self._setting_float(shader_info, "opacity", 0.74, 0.08, 1.0)
        if alpha_mode == "cutout":
            return self._setting_float(shader_info, "opacity", 0.92, 0.08, 1.0)
        color = mesh.color or (0.54, 0.70, 0.98, 1.0)
        base = float(max(0.05, min(1.0, color[3] if len(color) > 3 else 1.0)))
        return base

    def _mesh_render_settings(self, mesh: PreviewSceneMesh, *, role: str, textured: bool) -> dict[str, float]:
        if self._review_presentation and not textured:
            return {
                "roughness": 0.78,
                "ambient": 0.16,
                "diffuse": 0.74,
                "specular": 0.12,
                "specular_power": 26.0,
            }
        shader_info = self._mesh_shader_info(mesh)
        defaults = {
            "roughness": 0.92 if textured else 0.78,
            "ambient": 0.38 if textured else 0.30,
            "diffuse": 0.90 if textured else 0.85,
            "specular": 0.18 if textured else 0.12,
            "specular_power": 28.0 if textured else 18.0,
        }
        if role in {"body", "head", "face"}:
            defaults.update({"roughness": 0.88, "ambient": 0.50, "diffuse": 0.86, "specular": 0.12, "specular_power": 22.0})
        elif role in {"eye", "hitomi", "pupil"}:
            defaults.update({"roughness": 0.46, "ambient": 0.42, "diffuse": 0.82, "specular": 0.36, "specular_power": 54.0})
        elif role in {"eyeline", "eyebrow"}:
            defaults.update({"roughness": 0.96, "ambient": 0.36, "diffuse": 0.78, "specular": 0.04, "specular_power": 12.0})
        elif role.startswith("hair"):
            defaults.update({"roughness": 0.66, "ambient": 0.40, "diffuse": 0.84, "specular": 0.22, "specular_power": 36.0})
        return {
            "roughness": self._setting_float(shader_info, "roughness", defaults["roughness"], 0.0, 1.0),
            "ambient": self._setting_float(shader_info, "ambient", defaults["ambient"], 0.0, 1.0),
            "diffuse": self._setting_float(shader_info, "diffuse", defaults["diffuse"], 0.0, 1.0),
            "specular": self._setting_float(shader_info, "specular", defaults["specular"], 0.0, 1.0),
            "specular_power": self._setting_float(shader_info, "specular_power", defaults["specular_power"], 1.0, 128.0),
        }

    @staticmethod
    def _mesh_shader_info(mesh: PreviewSceneMesh) -> dict:
        value = getattr(mesh, "shader_info", None)
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _setting_float(data: dict, key: str, default: float, minimum: float, maximum: float) -> float:
        try:
            value = float(data.get(key, default))
        except Exception:
            value = default
        return float(max(minimum, min(maximum, value)))

    def _mesh_display_rgb(self, mesh: PreviewSceneMesh, role: str) -> tuple[float, float, float]:
        if self._review_presentation:
            return (0.74, 0.77, 0.82)
        color = self._profile_color(mesh) or mesh.color or (0.54, 0.70, 0.98, 1.0)
        rgb = tuple(float(max(0.0, min(1.0, color[i]))) for i in range(3))
        if role == "body":
            return (0.94, 0.82, 0.72)
        if role in {"head", "face"}:
            return (0.94, 0.76, 0.66)
        if role in {"eye", "hitomi", "pupil"}:
            return (0.05, 0.06, 0.08)
        if role in {"eyeline", "eyebrow"}:
            return (0.03, 0.025, 0.02)
        if role == "noseline":
            return (0.42, 0.28, 0.24)
        if self._has_distinct_color(rgb):
            return rgb
        role_colors = {
            "head": (0.94, 0.76, 0.66),
            "face": (0.94, 0.76, 0.66),
            "eye": (0.05, 0.06, 0.08),
            "hitomi": (0.05, 0.06, 0.08),
            "pupil": (0.05, 0.06, 0.08),
            "eyeline": (0.03, 0.025, 0.02),
            "eyebrow": (0.03, 0.025, 0.02),
            "noseline": (0.42, 0.28, 0.24),
            "hair_front": (0.12, 0.10, 0.09),
            "hair_back": (0.12, 0.10, 0.09),
            "hair_side": (0.12, 0.10, 0.09),
            "hair": (0.12, 0.10, 0.09),
            "clothes_top": (0.25, 0.34, 0.52),
            "clothes_bottom": (0.22, 0.30, 0.46),
            "underwear": (0.90, 0.90, 0.92),
            "legwear": (0.94, 0.94, 0.94),
            "shoes": (0.22, 0.16, 0.12),
            "body": (0.94, 0.82, 0.72),
        }
        return role_colors.get(role, rgb)

    def _profile_color(self, mesh: PreviewSceneMesh) -> tuple[float, float, float, float] | None:
        shader_info = self._mesh_shader_info(mesh)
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

    @staticmethod
    def _has_distinct_color(rgb: tuple[float, float, float]) -> bool:
        r, g, b = rgb
        spread = max(rgb) - min(rgb)
        return spread >= 0.08 and max(rgb) <= 0.96

    def set_selected_mesh(self, mesh: PreviewSceneMesh | None) -> None:
        key = self._mesh_key(mesh) if mesh is not None else ""
        if self._selected_mesh_key == key:
            return
        self._selected_mesh_key = key
        if not self.available:
            return
        try:
            self._redraw_selection_overlay()
            self._plotter.render()
        except Exception as exc:
            self._last_error = str(exc)

    def _mesh_render_options(self) -> tuple[str, bool]:
        if self._display_mode == "wireframe":
            return "wireframe", False
        if self._display_mode == "solid":
            return "surface", False
        return "surface", True

    def _camera_snapshot(self):
        if not self._plotter:
            return None
        try:
            camera = self._plotter.camera
            return (tuple(camera.position), tuple(camera.focal_point), tuple(camera.view_up))
        except Exception:
            return None

    def _restore_camera(self, snapshot) -> None:
        if not self._plotter or not snapshot:
            return
        camera = self._plotter.camera
        camera.position = snapshot[0]
        camera.focal_point = snapshot[1]
        camera.view_up = snapshot[2]
        self._plotter.camera = camera
        self._plotter.reset_camera_clipping_range()

    def _reload_scene_preserving_camera(self) -> None:
        if not self.available:
            return
        self.load_scene(self.scene, reset_camera=False)

    def set_display_mode(self, mode: str) -> None:
        mode = str(mode or "solid_wire")
        if mode not in {"solid", "wireframe", "solid_wire"}:
            mode = "solid_wire"
        if self._display_mode == mode:
            return
        self._display_mode = mode
        self._reload_scene_preserving_camera()

    def set_review_presentation(self, enabled: bool = True) -> None:
        enabled = bool(enabled)
        if self._review_presentation == enabled:
            return
        self._review_presentation = enabled
        self._background_color = "#090b2d" if enabled else "#10131c"
        self._display_mode = "solid" if enabled else "solid_wire"
        self._grid_visible = not enabled
        self._axes_visible = not enabled
        if self.available:
            if enabled:
                try:
                    self._plotter.hide_axes()
                except Exception:
                    pass
            self.load_scene(self.scene, reset_camera=True)

    def set_grid_visible(self, visible: bool) -> None:
        visible = bool(visible)
        if self._grid_visible == visible:
            return
        self._grid_visible = visible
        self._reload_scene_preserving_camera()

    def set_axes_visible(self, visible: bool) -> None:
        visible = bool(visible)
        if self._axes_visible == visible:
            return
        self._axes_visible = visible
        self._reload_scene_preserving_camera()

    def set_texture_preview_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self._texture_preview_enabled == enabled:
            return
        self._texture_preview_enabled = enabled
        self._reload_scene_preserving_camera()

    def set_scene_tool(self, tool: str) -> None:
        tool = str(tool or "view")
        if tool not in {"view", "move", "rotate", "scale", "rect"}:
            tool = "view"
        if self._scene_tool == tool:
            return
        self._scene_tool = tool
        self._reload_scene_preserving_camera()

    def _apply_default_camera(self):
        if not self._plotter:
            return
        self._plotter.reset_camera()
        try:
            bounds = self._plotter.bounds
            if not bounds or len(bounds) < 6:
                return
            xmin, xmax, ymin, ymax, zmin, zmax = (float(value) for value in bounds[:6])
            cx = (xmin + xmax) / 2.0
            cy = (ymin + ymax) / 2.0
            cz = (zmin + zmax) / 2.0
            span_x = max(1e-6, xmax - xmin)
            span_y = max(1e-6, ymax - ymin)
            span_z = max(1e-6, zmax - zmin)
            distance = max(span_x, span_y, span_z) * 2.6
            camera = self._plotter.camera
            # Koikatsu/Unity authoring convention in this workbench is Z-up.
            # Look along the Y axis so screen-up and the camera view-up are Z.
            camera.position = (cx, cy - distance, cz)
            camera.focal_point = (cx, cy, cz)
            camera.view_up = (0.0, 0.0, 1.0)
            camera.parallel_projection = bool(self._review_presentation)
            if self._review_presentation:
                camera.parallel_scale = self._review_parallel_scale(span_x, span_z)
            self._plotter.camera = camera
            self._plotter.reset_camera_clipping_range()
        except Exception:
            self._plotter.reset_camera()

    def reset_view(self):
        if not self.available:
            return
        try:
            self._apply_default_camera()
            self._plotter.render()
        except Exception as exc:
            self._last_error = str(exc)

    def focus_mesh(self, mesh: PreviewSceneMesh | None):
        if not self.available or mesh is None:
            return
        bounds = self._mesh_bounds(mesh)
        if bounds is None:
            return
        lo, hi = bounds
        cx = (lo[0] + hi[0]) / 2.0
        cy = (lo[1] + hi[1]) / 2.0
        cz = (lo[2] + hi[2]) / 2.0
        span_x = max(hi[0] - lo[0], 1e-6)
        span_y = max(hi[1] - lo[1], 1e-6)
        span_z = max(hi[2] - lo[2], 1e-6)
        distance = max(span_x, span_y, span_z, 1e-4) * 2.6
        try:
            camera = self._plotter.camera
            camera.position = (cx, cy - distance, cz)
            camera.focal_point = (cx, cy, cz)
            camera.view_up = (0.0, 0.0, 1.0)
            camera.parallel_projection = bool(self._review_presentation)
            if self._review_presentation:
                camera.parallel_scale = self._review_parallel_scale(span_x, span_z)
            self._plotter.camera = camera
            self._plotter.reset_camera_clipping_range()
            self._plotter.render()
        except Exception as exc:
            self._last_error = str(exc)

    def _review_parallel_scale(self, span_x: float, span_z: float) -> float:
        width = max(float(self.width()), 1.0)
        height = max(float(self.height()), 1.0)
        aspect = width / height
        half_height = max(float(span_z) * 0.5, float(span_x) * 0.5 / max(aspect, 1e-6))
        return max(half_height * 1.16, 1e-5)

    def _begin_scene_interaction(self, event) -> bool:
        self._last_mouse_pos = event.position().toPoint()
        self._interaction_mode = ""
        if event.button() == PAN_BUTTON:
            self._interaction_mode = "pan"
        elif event.button() == ORBIT_BUTTON and event.modifiers() & ORBIT_MODIFIER:
            self._interaction_mode = "orbit"
        if not self._interaction_mode:
            return False
        self._plotter.setFocus(Qt.FocusReason.MouseFocusReason)
        event.accept()
        return True

    def _continue_scene_interaction(self, event) -> bool:
        if not self._interaction_mode:
            return False
        pos = event.position().toPoint()
        dx = pos.x() - self._last_mouse_pos.x()
        dy = pos.y() - self._last_mouse_pos.y()
        self._last_mouse_pos = pos
        try:
            if self._interaction_mode == "orbit":
                self._orbit_camera(dx, dy)
            elif self._interaction_mode == "pan":
                fast = bool(event.modifiers() & FAST_PAN_MODIFIER)
                self._pan_camera(dx, dy, speed=2.5 if fast else 1.0)
            self._plotter.render()
        except Exception as exc:
            self._last_error = str(exc)
        event.accept()
        return True

    def _end_scene_interaction(self, event) -> bool:
        if not self._interaction_mode:
            return False
        self._interaction_mode = ""
        event.accept()
        return True

    def eventFilter(self, watched, event):
        if watched is not self._plotter or not self.available:
            return super().eventFilter(watched, event)
        event_type = event.type()
        if event_type == QEvent.Type.KeyPress and event.key() == FOCUS_KEY:
            self.reset_view()
            return True
        return super().eventFilter(watched, event)

    def _camera_vectors(self):
        camera = self._plotter.camera
        position = _np.asarray(camera.position, dtype="float64")
        focal = _np.asarray(camera.focal_point, dtype="float64")
        up = _np.asarray(camera.view_up, dtype="float64")
        view = focal - position
        distance = float(_np.linalg.norm(view))
        if distance <= 1e-8:
            view = _np.asarray((0.0, 0.0, -1.0), dtype="float64")
            distance = 1.0
        forward = view / distance
        right = _np.cross(forward, up)
        right_norm = float(_np.linalg.norm(right))
        if right_norm <= 1e-8:
            right = _np.asarray((1.0, 0.0, 0.0), dtype="float64")
        else:
            right = right / right_norm
        up = _np.cross(right, forward)
        up_norm = float(_np.linalg.norm(up))
        if up_norm <= 1e-8:
            up = _np.asarray((0.0, 0.0, 1.0), dtype="float64")
        else:
            up = up / up_norm
        return camera, position, focal, forward, right, up, distance

    def _orbit_camera(self, dx: int, dy: int) -> None:
        if _np is None:
            return
        camera, position, focal, forward, right, up, distance = self._camera_vectors()
        offset = position - focal
        yaw = -float(dx) * 0.006
        pitch = -float(dy) * 0.006
        offset = rotate_vector(offset, _np.asarray((0.0, 0.0, 1.0), dtype="float64"), yaw)
        next_right = _np.cross(_np.asarray((0.0, 0.0, 1.0), dtype="float64"), offset)
        if float(_np.linalg.norm(next_right)) <= 1e-8:
            next_right = right
        offset = rotate_vector(offset, next_right, pitch)
        new_position = focal + offset
        camera.position = tuple(float(v) for v in new_position)
        camera.focal_point = tuple(float(v) for v in focal)
        camera.view_up = (0.0, 0.0, 1.0)
        self._plotter.reset_camera_clipping_range()

    def _pan_camera(self, dx: int, dy: int, *, speed: float = 1.0) -> None:
        if _np is None:
            return
        camera, position, focal, forward, right, up, distance = self._camera_vectors()
        scale = max(distance, 1.0) * 0.0015 * max(0.1, float(speed))
        delta = (-float(dx) * scale * right) + (float(dy) * scale * up)
        camera.position = tuple(float(v) for v in position + delta)
        camera.focal_point = tuple(float(v) for v in focal + delta)
        self._plotter.reset_camera_clipping_range()

    def _dolly_camera(self, wheel_delta: int) -> None:
        if _np is None:
            return
        camera, position, focal, forward, right, up, distance = self._camera_vectors()
        factor = 0.88 if wheel_delta > 0 else 1.14
        new_distance = max(0.02, distance * factor)
        new_position = focal - forward * new_distance
        camera.position = tuple(float(v) for v in new_position)
        camera.focal_point = tuple(float(v) for v in focal)
        self._plotter.reset_camera_clipping_range()

    def save_screenshot(self, path: str | Path) -> bool:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if self.available:
            try:
                self._plotter.screenshot(str(target))
                return target.exists()
            except Exception as exc:
                self._last_error = str(exc)
        pixmap = self.grab()
        return bool(pixmap.save(str(target)))

    def status_text(self) -> str:
        if self.available:
            return tr("ui.status_text.text_c36926d523")
        if _PYVISTA_AVAILABLE:
            return tr("ui.status_text.text_8580679aa0", value1=self._last_error or tr("card_browser.mark_duplicate_scan_failed.text_5f76edc5de"))
        return tr("ui.status_text.text_c4b9484baf", value1=_PYVISTA_ERROR)

    def dispose(self) -> None:
        plotter = self._plotter
        self._plotter = None
        self._texture_cache.clear()
        if not plotter:
            return
        for action in (
            lambda: plotter.clear(),
            lambda: plotter.close(),
            lambda: plotter.deleteLater(),
        ):
            try:
                action()
            except Exception:
                pass
