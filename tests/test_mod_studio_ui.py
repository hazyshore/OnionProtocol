import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QInputDialog, QWidget

from app.main_window import (
    AutoUnpackerApp,
    DEVELOPER_USER_MODE,
    DEFAULT_USER_MODE,
    should_hide_mod_maker_page,
)
from core.koi_mod_studio import (
    BuildDiagnostic,
    BundlePreviewResult,
    ComponentDecision,
    ImportedSceneDocument,
    ModListEntry,
    RendererEditOperation,
    TemplateBundleContract,
    TemplateNodeDecision,
    create_mod_project,
)
from core.koi_preview_engine.scene import PreviewScene, PreviewSceneMesh
from ui.mod_studio import ModStudioWorkspace
from ui.mod_studio.dark_style import MOD_STUDIO_DARK_STYLESHEET
from ui.mod_studio.dialogs import NewModProjectDialog
from ui.pages.koi_mod_maker_page import setup_koi_mod_maker_page
from ui.preview_scene_view.native_surface import _NativePreviewSurface
from ui.preview_scene_view.viewer import Enhanced3DViewer


class _Owner:
    koi_paths = {}
    tool_paths = {}

    def save_config(self):
        pass

    def log(self, _text):
        pass


class ModStudioUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_developer_visibility_gate(self):
        self.assertFalse(should_hide_mod_maker_page(DEVELOPER_USER_MODE))
        self.assertTrue(should_hide_mod_maker_page(DEFAULT_USER_MODE))

    def test_user_mode_does_not_block_programmatic_mod_maker_page_switch(self):
        window = AutoUnpackerApp.__new__(AutoUnpackerApp)
        window._hide_mod_maker_page = True
        window.content_stack = type(
            "Stack",
            (),
            {"setCurrentIndex": lambda self, index: setattr(self, "index", index)},
        )()
        window.page_title = None
        window.page_subtitle = None
        # Keep this focused on the former early-return gate; all optional UI
        # attributes are intentionally absent, as switch_page guards them.
        AutoUnpackerApp.switch_page(window, 7)
        self.assertEqual(window.content_stack.index, 7)

    def test_workspace_has_functional_primary_menus_and_docks(self):
        workspace = ModStudioWorkspace(_Owner())
        menus = [action.text() for action in workspace.menuBar().actions()]
        self.assertEqual(menus, ["文件", "资源", "Mod", "编辑", "视图", "帮助"])
        self.assertIsNotNone(workspace.project_dock)
        self.assertIsNotNone(workspace.workflow_shell)
        self.assertIsNotNone(workspace.inspector_dock)
        self.assertIsNotNone(workspace.bottom_dock)
        self.assertFalse(workspace.build_action.isEnabled())
        self.assertIsNone(workspace.viewer)
        self.assertTrue(workspace.project_dock.isHidden())
        workspace.close()

    def test_project_opens_in_unity_workspace_and_advanced_assets_are_integrated(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw_tmp), name="Workflow", author="A")
            workspace.set_project(project)
            self.assertIs(
                workspace.central_stack.currentWidget(), workspace.editor_tabs
            )
            self.assertIs(
                workspace.editor_tabs.currentWidget(), workspace.workflow_shell
            )
            self.assertEqual(len(workspace.workflow_shell.step_buttons), 8)
            self.assertFalse(workspace.advanced_mode)
            self.assertTrue(workspace.project_dock.isHidden())
            self.assertFalse(workspace.hierarchy_dock.isHidden())
            self.assertFalse(workspace.inspector_dock.isHidden())
            self.assertIsNone(workspace.viewer)

            workspace.set_advanced_mode(True)
            self.app.processEvents()
            self.assertTrue(workspace.advanced_mode)
            self.assertFalse(workspace.project_dock.isHidden())
            self.assertIs(
                workspace.resource_tabs.currentWidget(), workspace.low_level_tree
            )
            self.assertEqual(workspace.left_tabs.count(), 1)
            self.assertIs(
                workspace.left_tabs.currentWidget(), workspace.hierarchy_panel
            )
            self.assertEqual(
                workspace.left_tabs.tabText(0), "对象树 Object Tree"
            )
            self.assertIsNone(workspace.viewer)
            workspace.close()

    def test_safe_edit_project_uses_package_workflow_and_steps_remain_navigable(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw_tmp), name="Imported", author="A")
            project.source_zipmod = str(Path(raw_tmp) / "source.zipmod")
            project.workflow.mode = "safe_edit"
            project.workflow.current_step = "package"
            workspace.set_project(project)
            self.assertIn("package", workspace.workflow_shell.step_buttons)
            self.assertEqual(
                workspace.workflow_shell.stack.currentWidget(),
                workspace.workflow_shell.model_page,
            )
            workspace.workflow_shell.go_to_step("scope")
            self.assertEqual(workspace.workflow_shell.current_step, "scope")
            workspace.close()

    def test_rebuild_workflow_stages_dragged_fbx_and_component_decision(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(root / "project", name="Rebuild", author="A")
            project.workflow.mode = "rebuild_imported"
            project.list_entries = [
                ModListEntry(
                    "accessory_head",
                    7,
                    "Hat",
                    "chara/hat.unity3d",
                    "p_hat",
                )
            ]
            bundle = project.root / "Imported" / "chara" / "hat.unity3d"
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"bundle")
            workspace.set_project(project)
            workspace.create_rebuild_target(0)
            target = workspace.current_rebuild_target()
            target.component_decisions = [
                ComponentDecision("p_hat", "DynamicBone", "block", "")
            ]
            dropped = root / "编辑 模型.fbx"
            dropped.write_bytes(b"fbx")

            workspace.stage_dropped_fbx("p_hat/Mesh", str(dropped))
            workspace.update_component_decision(
                "p_hat", "DynamicBone", "drop", "由模板中等价组件替代"
            )

            self.assertEqual(
                [item.key for item in workspace.workflow_shell.steps],
                [
                    "rebuild_target",
                    "rebuild_dependencies",
                    "rebuild_roundtrip",
                    "rebuild_mapping",
                    "rebuild_transfer",
                    "material",
                    "rebuild_compare",
                    "build",
                ],
            )
            self.assertEqual(target.operations[0].target_renderer_path, "p_hat/Mesh")
            self.assertTrue(project.owned_path(project.assets[0].source_path).is_file())
            self.assertEqual(target.component_decisions[0].action, "drop")
            self.assertEqual(
                target.component_decisions[0].reason, "由模板中等价组件替代"
            )
            mapping = workspace.workflow_shell.page_by_name["rebuild_mapping"]
            mapping.refresh()
            mapping.operations.setCurrentItem(mapping.operations.topLevelItem(0))
            self.assertEqual(mapping.target_renderer.currentText(), "p_hat/Mesh")
            workspace.close()

    def test_advanced_bundle_tabs_expose_objects_and_cross_references(self):
        workspace = ModStudioWorkspace(_Owner())
        record_mesh = types.SimpleNamespace(
            path_id=1,
            type_name="Mesh",
            name="Body",
            hierarchy_path="p_body/Body",
            details={"vertex_count": 3, "submesh_count": 1},
            references=[],
            referenced_by=[2],
        )
        record_renderer = types.SimpleNamespace(
            path_id=2,
            type_name="SkinnedMeshRenderer",
            name="BodyRenderer",
            hierarchy_path="p_body/Body",
            details={},
            references=[1],
            referenced_by=[],
        )
        analysis = types.SimpleNamespace(
            objects=[record_mesh, record_renderer],
            source_path="abdata/body.unity3d",
        )
        workspace.current_bundle_analysis = analysis
        workspace._refresh_bundle_resource_tabs(analysis)
        self.assertEqual(workspace.bundle_mesh_tree.topLevelItemCount(), 1)
        self.assertGreaterEqual(workspace.bundle_reference_tree.topLevelItemCount(), 1)
        workspace.bundle_mesh_tree.setCurrentItem(
            workspace.bundle_mesh_tree.topLevelItem(0)
        )
        self.assertIn("PathID 1", workspace.selected_asset_label.text())
        self.assertIsNone(workspace.viewer)
        workspace.close()

    def test_preview_cache_is_hidden_until_advanced_internal_files_are_enabled(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw_tmp), name="Cache", author="A")
            cache = project.root / "Build" / "PreviewCache" / "signature" / "mesh.obj"
            cache.parent.mkdir(parents=True)
            cache.write_text("v 0 0 0\n", encoding="utf-8")
            workspace.set_project(project)
            workspace.set_advanced_mode(True)

            labels = [
                workspace.project_tree.topLevelItem(index).text(0)
                for index in range(workspace.project_tree.topLevelItemCount())
            ]
            self.assertNotIn("派生文件 / PreviewCache", labels)
            workspace._set_internal_files_visible(True)
            labels = [
                workspace.project_tree.topLevelItem(index).text(0)
                for index in range(workspace.project_tree.topLevelItemCount())
            ]
            self.assertIn("派生文件 / PreviewCache", labels)
            workspace.close()

    def test_validation_table_uses_high_contrast_text_and_status_cell(self):
        workspace = ModStudioWorkspace(_Owner())
        page = workspace.workflow_shell.validation_page
        page.show_diagnostics(
            [BuildDiagnostic("error", "manifest", "GUID 无效", step="project")]
        )
        self.assertEqual(page.table.item(0, 3).foreground().color().name(), "#edf2f7")
        self.assertEqual(page.table.item(0, 0).background().color().name(), "#5a2630")
        self.assertEqual(page.table.item(0, 0).text(), "阻断")
        self.assertGreaterEqual(page.table.verticalHeader().defaultSectionSize(), 36)
        self.assertIn("QTableWidget::item", workspace.styleSheet())
        workspace.close()

    def test_safe_edit_compatibility_warnings_do_not_lock_build(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(
                root / "project", name="Legacy", author="A", mod_type="clothing"
            )
            source = root / "legacy.zipmod"
            source.write_bytes(b"source")
            project.source_zipmod = str(source)
            project.workflow.mode = "safe_edit"
            project.manifest.guid = "[moonlight]legacy-[2026.06.10]"
            project.list_entries = [
                ModListEntry(
                    "accessory_head", 7, "Mixed", "chara/legacy.unity3d", "p_legacy"
                )
            ]
            bundle = project.root / "Imported" / "abdata" / "chara" / "legacy.unity3d"
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"bundle")
            workspace.set_project(project)

            diagnostics = workspace.readiness_diagnostics(include_conflicts=False)
            workspace.workflow_shell.page_by_name["build"].refresh()

            self.assertEqual(sum(item.severity == "error" for item in diagnostics), 0)
            self.assertGreaterEqual(
                sum(item.severity == "warning" for item in diagnostics), 2
            )
            self.assertTrue(
                workspace.workflow_shell.page_by_name["build"].build_button.isEnabled()
            )
            self.assertIn("兼容校验", workspace.workflow_shell.mode_label.text())
            workspace.close()

    def test_native_scene_reset_uses_z_up_front_view(self):
        surface = _NativePreviewSurface()
        scene = PreviewScene(
            title="Z Up",
            meshes=[
                PreviewSceneMesh(
                    name="triangle",
                    positions=[0, 0, 0, 1, 0, 0, 0, 0, 1],
                    indices=[0, 1, 2],
                )
            ],
        )
        surface.resize(800, 600)
        surface.load_scene(scene)
        center, radius = surface._scene_center_radius()
        origin = surface._project(center[0], center[1], center[2], center, radius)
        z_high = surface._project(center[0], center[1], center[2] + 1, center, radius)
        y_deep = surface._project(center[0], center[1] + 1, center[2], center, radius)
        self.assertLess(z_high[1], origin[1])
        self.assertAlmostEqual(y_deep[1], origin[1])
        self.assertEqual(
            (surface.rotation_x, surface.rotation_y, surface.rotation_z),
            (0.0, 0.0, 0.0),
        )
        surface.close()

    def test_review_presentation_isolates_mesh_and_can_restore_all(self):
        viewer = Enhanced3DViewer(prefer_pyvista=False)
        small = PreviewSceneMesh(
            name="small",
            positions=[0, 0, 0, 1, 0, 0, 0, 0, 1],
            indices=[0, 1, 2],
        )
        large = PreviewSceneMesh(
            name="large",
            positions=[0, 0, 0, 2, 0, 0, 0, 0, 2, 2, 0, 2],
            indices=[0, 1, 2, 1, 3, 2],
        )
        viewer.load_scene(PreviewScene(title="Review", meshes=[small, large]))
        viewer.set_review_presentation(True)
        viewer.isolate_mesh(large)

        self.assertFalse(small.visible)
        self.assertTrue(large.visible)
        self.assertTrue(viewer.view._review_presentation)
        self.assertFalse(viewer.view.show_grid)
        self.assertFalse(viewer.view.show_wireframe)
        self.assertEqual(viewer.view._background_color, "#090b2d")

        viewer.show_all_meshes()
        self.assertTrue(all(mesh.visible for mesh in (small, large)))
        viewer.close()

    def test_bundle_preview_defaults_to_largest_mesh_review(self):
        class _Viewer:
            def __init__(self, scene):
                self.scene = scene
                self.isolated = None

            def load_obj_paths(self, _paths, *, title):
                self.scene.title = title
                return self.scene

            def isolate_mesh(self, mesh):
                self.isolated = mesh

        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw_tmp), name="Review", author="A")
            workspace.set_project(project)
            small = PreviewSceneMesh(
                name="small", positions=[0, 0, 0] * 3, indices=[0, 1, 2]
            )
            large = PreviewSceneMesh(
                name="large", positions=[0, 0, 0] * 9, indices=[0, 1, 2] * 3
            )
            fake_viewer = _Viewer(PreviewScene(meshes=[small, large]))
            result = BundlePreviewResult(
                source_path=str(project.root / "Imported" / "sample.unity3d"),
                output_dir=str(project.root / "Build" / "PreviewCache"),
                exported_count=2,
                obj_paths=["small.obj", "large.obj"],
                root_name="p_review",
            )

            with patch.object(workspace, "_show_viewer", return_value=fake_viewer):
                workspace._bundle_preview_finished(result)

            self.assertIs(fake_viewer.isolated, large)
            self.assertEqual(workspace.current_review_mesh_key, "large")
            self.assertEqual(workspace.current_preview_root_name, "p_review")
            workspace.close()

    def test_workspace_is_a_separate_top_level_editor_window(self):
        workspace = ModStudioWorkspace(_Owner())
        workspace.show()
        self.app.processEvents()
        self.assertTrue(workspace.isWindow())
        self.assertTrue(workspace.isVisible())
        self.assertTrue(workspace.menuBar().isVisible())
        self.assertTrue(workspace.welcome_page.isVisible())
        self.assertIn("Mod 制作工作台", workspace.windowTitle())
        workspace.close()

    def test_workspace_and_dialogs_use_fixed_dark_style(self):
        parent = QWidget()
        parent.setStyleSheet("QWidget { background: #ffffff; color: #000000; }")
        workspace = ModStudioWorkspace(_Owner(), parent)
        self.assertEqual(workspace.styleSheet(), MOD_STUDIO_DARK_STYLESHEET)
        self.assertEqual(workspace.palette().window().color().name(), "#2b2b2b")
        dialog = NewModProjectDialog(workspace)
        self.assertEqual(dialog.styleSheet(), MOD_STUDIO_DARK_STYLESHEET)
        self.assertEqual(dialog.palette().window().color().name(), "#2b2b2b")
        dialog.close()
        workspace.close()

    def test_new_project_dialog_defaults_to_bundle_retarget(self):
        dialog = NewModProjectDialog()
        self.assertEqual(dialog.values()["workflow_mode"], "bundle_retarget")
        self.assertIn("Bundle 换芯", dialog.mode_combo.currentText())
        dialog.close()

    def test_bundle_retarget_has_eight_no_unity_steps(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(
                Path(raw_tmp), workflow_mode="bundle_retarget"
            )
            workspace.set_project(project)
            self.assertEqual(
                [item.key for item in workspace.workflow_shell.steps],
                [
                    "builtin_template",
                    "model_import",
                    "object_mapping",
                    "renderer_mesh",
                    "material_texture",
                    "patch_preview",
                    "metadata",
                    "bundle_output",
                ],
            )
            self.assertFalse(workspace.import_template_action.isVisible())
            self.assertIn("无需 Unity", workspace.workflow_shell.unity_label.text())
            workspace.close()

    def test_template_project_has_eight_task_pages_and_lazy_viewer(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(
                Path(raw_tmp), workflow_mode="template_retarget"
            )
            project.template_targets = [
                TemplateBundleContract(
                    main_data="hair",
                    root_path="hair",
                    merge_parent="hair/N_move",
                    node_decisions=[
                        TemplateNodeDecision(
                            hierarchy_path="hair",
                            action="protect",
                            protected=True,
                        ),
                        TemplateNodeDecision(
                            hierarchy_path="hair/N_move/n_c", action="replace"
                        ),
                    ],
                )
            ]
            workspace.set_project(project)
            self.assertEqual(len(workspace.workflow_shell.steps), 8)
            self.assertEqual(workspace.workflow_shell.steps[0].key, "template_source")
            self.assertEqual(workspace.workflow_shell.steps[-1].key, "template_build")
            self.assertIsNone(workspace.viewer)
            workspace.workflow_shell.go_to_step("template_contract")
            page = workspace.workflow_shell.page_by_name["template_contract"]
            root_item = page.tree.topLevelItem(0)
            page.tree.setCurrentItem(root_item)
            self.app.processEvents()
            self.assertFalse(page.action.isEnabled())
            self.assertIsNone(workspace.viewer)
            workspace.close()

    def test_main_page_is_launcher_with_only_three_actions(self):
        class LauncherOwner(QWidget):
            pass

        owner = LauncherOwner()
        owner.tab_koi_mod_maker = QWidget(owner)
        setup_koi_mod_maker_page(owner)
        self.assertFalse(hasattr(owner, "mod_studio_workspace"))
        self.assertEqual(
            [button.text() for button in owner.mod_studio_launcher_buttons],
            ["新建 Mod 项目", "打开 Mod 项目", "导入既有 zipmod"],
        )
        self.assertEqual(owner.mod_studio_windows, [])
        owner.close()

    def test_workspace_undo_redo_restores_project_metadata(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw_tmp), name="Before", author="A")
            workspace.set_project(project)
            workspace._push_undo()
            project.manifest.name = "After"
            project.imported_scenes = [ImportedSceneDocument(resource_id="scene")]
            project.renderer_operations = [
                RendererEditOperation(source_scene_id="scene", confirmed=True)
            ]
            workspace.name_edit.setText("After")
            workspace.undo_project_change()
            self.assertEqual(project.manifest.name, "Before")
            self.assertEqual(project.imported_scenes, [])
            self.assertEqual(project.renderer_operations, [])
            workspace.redo_project_change()
            self.assertEqual(project.manifest.name, "After")
            self.assertEqual(project.imported_scenes[0].resource_id, "scene")
            self.assertEqual(project.renderer_operations[0].source_scene_id, "scene")
            workspace.close()

    def test_bundle_editor_uses_one_categorized_object_tree_and_scene_tabs(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(
                Path(raw_tmp), workflow_mode="bundle_retarget"
            )
            project.imported_scenes = [
                ImportedSceneDocument(
                    resource_id="scene",
                    source_path="Imported/Models/model.fbx",
                    nodes=[
                        {"id": 1, "name": "Bone", "path": "Root/Bone"},
                        {"id": 2, "name": "Body", "path": "Root/Body"},
                    ],
                    renderers=[
                        {
                            "id": "renderer:2",
                            "name": "Body",
                            "path": "Root/Body",
                            "mesh_name": "BodyMesh",
                        }
                    ],
                    skins=[
                        {
                            "renderer_id": "renderer:2",
                            "joints": [1],
                            "max_weights_per_vertex": 4,
                        }
                    ],
                    morphs=[
                        {
                            "renderer_id": "renderer:2",
                            "channels": [
                                {
                                    "id": "blend:1",
                                    "name": "Smile",
                                    "frames": [
                                        {"name": "Smile_100", "full_weight": 100.0}
                                    ],
                                }
                            ],
                        }
                    ],
                    materials=[{"id": 3, "name": "BodyMat"}],
                    textures=[{"id": 4, "name": "MainTex"}],
                    animations=[
                        {
                            "id": 5,
                            "name": "Idle",
                            "time_begin": 0.0,
                            "time_end": 1.0,
                            "layers": [],
                        }
                    ],
                )
            ]
            workspace.set_project(project)
            categories = {
                workspace.hierarchy_tree.topLevelItem(index).text(0):
                workspace.hierarchy_tree.topLevelItem(index).childCount()
                for index in range(workspace.hierarchy_tree.topLevelItemCount())
            }
            self.assertGreater(categories["节点 Frames"], 0)
            self.assertEqual(categories["渲染器 Renderers"], 1)
            self.assertEqual(categories["骨骼 Bones"], 1)
            self.assertEqual(categories["形变 Morphs"], 1)
            self.assertEqual(categories["动画 Animations"], 1)
            self.assertEqual(workspace.morph_view.rowCount(), 1)
            self.assertEqual(workspace.animation_view.topLevelItemCount(), 1)
            workspace.workflow_shell.go_to_step("renderer_mesh")
            self.assertTrue(
                workspace.editor_tabs.isTabVisible(
                    workspace.editor_tabs.indexOf(workspace.bone_weight_view)
                )
            )
            self.assertTrue(
                workspace.editor_tabs.isTabVisible(
                    workspace.editor_tabs.indexOf(workspace.morph_panel)
                )
            )
            workspace.set_bundle_bone_mapping("Root/Bone", "hair/N_move")
            self.assertEqual(project.bone_operations[0].source_bone_path, "Root/Bone")
            self.assertTrue(project.bone_operations[0].confirmed)
            workspace.morph_view.selectRow(0)
            workspace._append_morph_operation(
                "delete", workspace._selected_morph_payload()
            )
            self.assertEqual(project.morph_operations[0].channel_name, "Smile")
            renderer_operation = RendererEditOperation(
                source_scene_id="scene", confirmed=False
            )
            project.renderer_operations = [renderer_operation]
            workspace.toggle_template_operation_confirmed(
                renderer_operation.operation_id
            )
            self.assertTrue(renderer_operation.confirmed)
            workspace.toggle_template_operation_enabled(
                renderer_operation.operation_id
            )
            self.assertFalse(renderer_operation.enabled)
            workspace.animation_view.setCurrentItem(
                workspace.animation_view.topLevelItem(0)
            )
            workspace.current_bundle_record = types.SimpleNamespace(
                type_name="AnimationClip", path_id=74
            )
            with patch.object(
                QInputDialog, "getDouble", return_value=(30.0, True)
            ):
                workspace.import_selected_fbx_animation_to_clip()
            self.assertEqual(
                project.asset_operations[-1].operation_type,
                "import_fbx_animation",
            )
            self.assertEqual(project.asset_operations[-1].target_path_id, 74)
            workspace.close()

    def test_selecting_imported_bundle_requests_scene_preview(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            workspace = ModStudioWorkspace(_Owner())
            project = create_mod_project(Path(raw_tmp) / "project")
            bundle = project.root / "Imported" / "sample.unity3d"
            bundle.write_bytes(b"bundle")
            workspace.set_project(project)
            workspace.refresh_project_views()
            bundle_item = None
            iterator = workspace.project_tree.invisibleRootItem()
            for row in range(iterator.childCount()):
                root = iterator.child(row)
                for child_row in range(root.childCount()):
                    child = root.child(child_row)
                    if child.data(0, Qt.ItemDataRole.UserRole) == str(bundle):
                        bundle_item = child
                        break
            self.assertIsNotNone(bundle_item)
            with patch.object(workspace, "_start_bundle_preview") as start_preview:
                workspace.project_tree.setCurrentItem(bundle_item)
                self.app.processEvents()
                start_preview.assert_called_once_with(bundle, root_name="")
            workspace.close()


if __name__ == "__main__":
    unittest.main()
