from __future__ import annotations

import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtWidgets import QApplication

from core.koi_mod_studio import (
    BuildDiagnostic,
    ImportedBundleAnalysis,
    ImportedObjectRecord,
    ModListEntry,
    TemplateBundleContract,
    TemplateMaterialOverride,
    TextureAssetRef,
    ModAsset,
    create_mod_project,
    decode_texture_preview,
    index_project_textures,
)
from core.koi_preview_engine.scene import PreviewScene, PreviewSceneMesh
from ui.mod_studio.texture_widgets import TexturePreviewPanel
from ui.mod_studio.workspace import ModStudioWorkspace


class _Owner:
    def __init__(self):
        self.koi_paths = {}
        self.tool_paths = {}

    def save_config(self):
        pass

    def log(self, _text):
        pass


class UnityWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_opening_project_is_lazy_but_shows_dense_unity_docks(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(
                Path(raw) / "project", workflow_mode="template_retarget"
            )
            with patch(
                "ui.mod_studio.workspace.index_all_project_textures"
            ) as texture_scan:
                workspace.set_project(project)
            self.assertFalse(texture_scan.called)
            self.assertIsNone(workspace.viewer)
            self.assertGreaterEqual(workspace.minimumWidth(), 1180)
            self.assertGreaterEqual(workspace.minimumHeight(), 720)
            self.assertFalse(workspace.hierarchy_dock.isHidden())
            self.assertFalse(workspace.mod_structure_dock.isHidden())
            self.assertFalse(workspace.inspector_dock.isHidden())
            self.assertTrue(workspace.texture_dock.isHidden())
            self.assertEqual(workspace.editor_tabs.count(), 8)
            self.assertEqual(len(set(workspace._studio_docks())), 3)
            self.assertTrue(workspace.lock_layout_action.isChecked())
            workspace.close()

    def test_material_step_requests_texture_index_without_creating_viewer(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(
                Path(raw) / "project", workflow_mode="template_retarget"
            )
            workspace.set_project(project)
            with patch.object(workspace, "ensure_texture_index_async") as ensure:
                workspace.workflow_shell.go_to_step("template_material")
            ensure.assert_called_once_with()
            self.assertIsNone(workspace.viewer)
            workspace.close()

    def test_project_texture_binds_to_explicit_confirmed_material_slot(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            source = project.root / "Textures" / "alpha.png"
            Image.new("RGBA", (8, 8), (20, 40, 60, 100)).save(source)
            material = TemplateMaterialOverride(
                renderer_path="hair/N_move/n_c",
                slot_index=0,
                template_material="n_c_mat",
                shader="Shader Forge/KK Main",
            )
            target = TemplateBundleContract(
                bundle_path="Imported/TemplateSource/moban.unity3d",
                main_data="hair",
                material_overrides=[material],
            )
            project.template_targets = [target]
            workspace.set_project(project)
            texture = index_project_textures(project)[0]
            workspace.select_material_override(material.override_id)
            with patch.object(workspace, "ensure_texture_index_async"):
                workspace.bind_texture_to_current_material(texture, "_MainTex")
            self.assertEqual(material.texture_slots["_MainTex"], "Textures/alpha.png")
            self.assertFalse(target.artifact.verified)
            self.assertIsNone(workspace.viewer)
            workspace.close()

    def test_texture_preview_supports_channels_checkerboard_and_zoom(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            source = project.root / "Textures" / "channels.png"
            Image.new("RGBA", (12, 6), (10, 80, 180, 90)).save(source)
            texture = index_project_textures(project)[0]
            result = decode_texture_preview(project, texture)
            panel = TexturePreviewPanel()
            panel.resize(640, 400)
            panel.set_preview(texture, result)
            panel.channel.setCurrentText("A")
            panel.color_mode.setCurrentIndex(1)
            self.app.processEvents()
            self.assertIsNotNone(panel.canvas.item)
            self.assertIn("Alpha 是", panel.info.text())
            self.assertFalse(panel.canvas.backgroundBrush().texture().isNull())
            panel.canvas.actual_size()
            self.assertEqual(panel.zoom.text(), "100%")
            panel.close()

    def test_manifest_fields_only_appear_in_final_build_context(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            project.workflow.mode = "safe_edit"
            project.workflow.current_step = "package"
            workspace.set_project(project)
            workspace.show()
            self.app.processEvents()
            self.assertFalse(workspace.guid_edit.isVisible())
            self.assertFalse(workspace.author_edit.isVisible())
            self.assertEqual(workspace.inspector_tabs.tabText(0), "对象 Object")

            workspace.workflow_shell.go_to_step("build")
            self.app.processEvents()
            self.assertTrue(workspace.guid_edit.isVisible())
            self.assertTrue(workspace.author_edit.isVisible())
            self.assertEqual(workspace.inspector_tabs.tabText(0), "包信息 Package")
            workspace.close()

    def test_asset_properties_only_appear_for_selected_project_asset(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            project.assets.append(
                ModAsset(
                    kind="model",
                    source_path="Source/body.fbx",
                    name="Body",
                )
            )
            (project.root / "Source" / "body.fbx").write_bytes(b"fbx")
            workspace.set_project(project)
            workspace.show()
            self.app.processEvents()
            self.assertFalse(workspace.asset_bundle_edit.isVisible())
            asset_item = workspace.project_tree.topLevelItem(0).child(0)
            workspace.project_tree.setCurrentItem(asset_item)
            self.app.processEvents()
            self.assertTrue(workspace.asset_bundle_edit.isVisible())
            self.assertEqual(workspace.inspector_tabs.tabText(0), "资源 Asset")
            workspace.close()

    def test_floating_panel_can_always_be_restored_and_layout_relocks(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            workspace.set_project(project)
            workspace.show()
            workspace.set_layout_locked(False)
            workspace.inspector_dock.setFloating(True)
            self.app.processEvents()
            self.assertTrue(workspace.inspector_dock.isFloating())

            workspace.reset_dock_layout()
            self.app.processEvents()
            self.assertFalse(workspace.inspector_dock.isFloating())
            self.assertTrue(workspace.lock_layout_action.isChecked())
            self.assertFalse(
                workspace.inspector_dock.features()
                & workspace.inspector_dock.DockWidgetFeature.DockWidgetFloatable
            )
            workspace.close()

    def test_single_object_tree_replaces_duplicate_left_navigation(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            project.list_entries = [
                ModListEntry(
                    "gloves",
                    100,
                    "Gloves",
                    "chara/gloves.unity3d",
                    "p_gloves",
                )
            ]
            workspace.set_project(project)
            self.assertEqual(workspace.left_tabs.count(), 1)
            self.assertEqual(workspace.left_tabs.tabText(0), "对象树 Object Tree")
            frames = workspace.hierarchy_tree.topLevelItem(0)
            self.assertEqual(frames.text(0), "节点 Frames")
            self.assertIn("尚未导入模型", frames.child(0).text(0))
            self.assertEqual(
                workspace.left_tabs.indexOf(workspace.mod_structure_panel), -1
            )

            mesh = PreviewSceneMesh(
                "Body",
                positions=[0, 0, 0, 1, 0, 0, 0, 1, 0],
                indices=[0, 1, 2],
                source_path="Build/Preview/body.obj",
            )
            scene = PreviewScene([mesh], title="p_gloves")
            workspace.viewer = types.SimpleNamespace(
                _scene=scene,
                isolate_mesh=lambda _mesh: None,
                dispose=lambda: None,
            )
            workspace.current_preview_root_name = "p_gloves"
            page = workspace.workflow_shell.model_page
            self.assertEqual(workspace.left_tabs.indexOf(page.scene_objects_panel), -1)
            page.refresh()
            self.assertEqual(page.tree.topLevelItemCount(), 1)
            self.assertEqual(page.tree.topLevelItem(0).child(0).text(0), "Body")
            self.assertNotEqual(page.tree.topLevelItem(0).text(0), "Gloves")
            page.tree.setCurrentItem(page.tree.topLevelItem(0).child(0))
            self.assertIn("顶点：3", page.detail.toPlainText())
            workspace.close()

    def test_deep_bundle_analysis_populates_true_unity_hierarchy(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            workspace.set_project(project)
            workspace.current_preview_root_name = "hair"
            workspace.current_bundle_analysis = ImportedBundleAnalysis(
                source_path="abdata/chara/hair.unity3d",
                source_sha256="a" * 64,
                objects=[
                    ImportedObjectRecord(
                        "GameObject", 1, "hair", hierarchy_path="hair"
                    ),
                    ImportedObjectRecord(
                        "GameObject", 2, "N_move", hierarchy_path="hair/N_move"
                    ),
                    ImportedObjectRecord(
                        "SkinnedMeshRenderer",
                        3,
                        "Renderer",
                        hierarchy_path="hair/N_move",
                        references=[4, 5],
                    ),
                    ImportedObjectRecord("Mesh", 4, "HairMesh"),
                    ImportedObjectRecord("Material", 5, "HairMat"),
                ],
            )
            workspace.refresh_project_views()
            frames = workspace.hierarchy_tree.topLevelItem(0)
            renderers = workspace.hierarchy_tree.topLevelItem(1)
            meshes = workspace.hierarchy_tree.topLevelItem(2)
            materials = workspace.hierarchy_tree.topLevelItem(5)
            references = workspace.hierarchy_tree.topLevelItem(9)
            hair = frames.child(0)
            move = hair.child(0)
            renderer = renderers.child(0)
            self.assertEqual(hair.text(0), "hair")
            self.assertEqual(move.text(0), "N_move")
            self.assertEqual(renderer.text(1), "SkinnedMeshRenderer")
            self.assertEqual(meshes.child(0).text(0), "HairMesh")
            self.assertEqual(materials.child(0).text(0), "HairMat")
            self.assertEqual(references.child(0).text(2), "3")
            workspace.hierarchy_tree.setCurrentItem(renderer)
            self.assertIn(
                "PathID：3", workspace.workflow_shell.model_page.detail.toPlainText()
            )
            workspace.close()

    def test_diagnostics_is_summary_while_problems_keeps_full_rows(self):
        workspace = ModStudioWorkspace(_Owner())
        diagnostics = [
            BuildDiagnostic("warning", "legacy", "旧 GUID", step="project"),
            BuildDiagnostic("warning", "category", "旧类别", step="list"),
            BuildDiagnostic("error", "missing", "资源缺失", step="source"),
        ]
        workspace._show_diagnostics(diagnostics)
        self.assertEqual(workspace.validation_table.rowCount(), 3)
        self.assertEqual(workspace.diagnostics_tree.topLevelItemCount(), 2)
        summary_text = " ".join(
            workspace.diagnostics_tree.topLevelItem(index).text(0)
            for index in range(workspace.diagnostics_tree.topLevelItemCount())
        )
        self.assertIn("阻断", summary_text)
        self.assertIn("警告", summary_text)
        self.assertNotIn("旧 GUID", summary_text)
        workspace._diagnostic_item_activated(
            workspace.diagnostics_tree.topLevelItem(0), 0
        )
        self.assertIs(workspace.bottom_tabs.currentWidget(), workspace.validation_table)
        workspace.close()

    def test_safe_edit_analyze_resolves_selected_chalist_bundle_without_preview(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            project.workflow.mode = "safe_edit"
            project.workflow.current_step = "package"
            project.list_entries = [
                ModListEntry(
                    "gloves",
                    100,
                    "Gloves",
                    "chara/gloves.unity3d",
                    "p_gloves",
                )
            ]
            bundle = project.root / "Imported" / "chara" / "gloves.unity3d"
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"bundle")
            workspace.set_project(project)
            workspace.current_list_entry_index = 0
            self.assertIsNone(workspace.current_preview_bundle_path)
            with patch.object(workspace, "analyze_bundle") as analyze:
                workspace._analyze_current_context()
            analyze.assert_called_once_with(bundle)
            self.assertEqual(workspace.current_preview_root_name, "p_gloves")
            self.assertEqual(workspace.current_preview_bundle_path, bundle)
            workspace.close()

    def test_scene_objects_and_object_info_are_moved_out_of_scene_canvas(self):
        workspace = ModStudioWorkspace(_Owner())
        page = workspace.workflow_shell.model_page
        self.assertEqual(workspace.left_tabs.count(), 1)
        self.assertEqual(workspace.left_tabs.indexOf(page.scene_objects_panel), -1)
        label = workspace.object_inspector_form.labelForField(page.detail)
        self.assertIs(label.parentWidget(), workspace.inspector_tabs.widget(0))
        self.assertEqual(page.layout().count(), 2)
        workspace.close()

    def test_workflow_target_selector_replaces_mod_structure_double_click(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            project.workflow.mode = "safe_edit"
            project.workflow.current_step = "package"
            project.list_entries = [
                ModListEntry("gloves", 1, "Gloves", "a.unity3d", "p_gloves"),
                ModListEntry("top", 2, "Top", "b.unity3d", "p_top"),
            ]
            for name in ("a.unity3d", "b.unity3d"):
                (project.root / "Imported" / name).write_bytes(b"bundle")
            workspace.set_project(project)
            page = workspace.workflow_shell.model_page
            self.assertEqual(page.target_combo.count(), 2)
            self.assertEqual(workspace.current_list_entry_index, 0)
            page.target_combo.setCurrentIndex(1)
            self.assertEqual(workspace.current_list_entry_index, 1)
            with patch.object(workspace, "_start_bundle_preview") as preview:
                workspace.preview_current_bundle()
            preview.assert_called_once_with(
                project.root / "Imported" / "b.unity3d", root_name="p_top"
            )
            self.assertTrue(workspace.resource_tabs.tabBar().isHidden())
            workspace.workflow_shell.show_task("运行", running=True)
            self.assertFalse(workspace.workflow_shell.drawer.isHidden())
            workspace.workflow_shell.show_task("完成", running=False)
            self.assertTrue(workspace.workflow_shell.drawer.isHidden())
            workspace.close()

    def test_package_step_hides_unrelated_editor_and_toolbar_controls(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            project.workflow.mode = "safe_edit"
            project.workflow.current_step = "package"
            project.list_entries = [
                ModListEntry("top", 1, "Top", "top.unity3d", "p_top")
            ]
            (project.root / "Imported" / "top.unity3d").write_bytes(b"bundle")
            workspace.set_project(project)
            self.assertTrue(workspace.bottom_dock.isHidden())
            self.assertTrue(
                workspace.editor_tabs.isTabVisible(
                    workspace.editor_tabs.indexOf(workspace.texture_preview)
                )
            )
            self.assertFalse(
                workspace.editor_tabs.isTabVisible(
                    workspace.editor_tabs.indexOf(workspace.mapping_view)
                )
            )
            self.assertFalse(
                workspace.editor_tabs.isTabVisible(
                    workspace.editor_tabs.indexOf(workspace.diff_view)
                )
            )
            self.assertFalse(
                workspace.primary_toolbar.widgetForAction(
                    workspace.scene_overlay_action
                ).isVisible()
            )
            self.assertFalse(
                workspace.primary_toolbar.widgetForAction(
                    workspace.build_action
                ).isVisible()
            )
            workspace.close()

    def test_single_texture_selection_opens_preview_without_double_click(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            source = project.root / "Textures" / "main.png"
            Image.new("RGBA", (4, 4), (1, 2, 3, 100)).save(source)
            workspace.set_project(project)
            texture = index_project_textures(project)[0]
            with patch.object(workspace, "open_texture_asset") as opened:
                workspace._texture_browser_selected(texture)
            opened.assert_called_once_with(texture)
            self.assertIs(workspace.current_texture, texture)
            workspace.close()

    def test_bundle_tree_selection_opens_the_exact_texture_after_indexing(self):
        with tempfile.TemporaryDirectory() as raw:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw) / "project")
            workspace.set_project(project)
            selected = TextureAssetRef(
                resource_id="bundle-texture-42",
                origin="imported_bundle",
                name="Clicked_MainTex",
                source_path="Imported/abdata/chara/body.unity3d",
                bundle_path="Imported/abdata/chara/body.unity3d",
                path_id=42,
                read_only=True,
            )
            with (
                patch.object(workspace, "ensure_texture_index_async") as ensure,
                patch.object(workspace, "_start_texture_thumbnail_task"),
                patch.object(workspace, "open_texture_asset") as opened,
            ):
                workspace._open_or_queue_bundle_texture("abdata/chara/body.unity3d", 42)
                ensure.assert_called_once_with()
                workspace._texture_index_finished([selected])
            opened.assert_called_once_with(selected)
            self.assertIsNone(workspace._pending_texture_locator)
            workspace.close()


if __name__ == "__main__":
    unittest.main()
