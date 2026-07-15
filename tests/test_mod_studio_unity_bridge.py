import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.koi_mod_studio import (
    MeshOperation,
    ModAsset,
    RebuildTarget,
    TemplateBundleContract,
    TemplateNodeDecision,
    TemplateRetargetOperation,
    create_mod_project,
)
from core.koi_mod_studio.project import save_mod_project
from core.koi_mod_studio.unity_bridge import (
    UNITY_COMMANDS,
    detect_unity_version,
    prepare_unity_project,
    run_unity_analysis,
    run_unity_build,
    run_unity_rebuild_command,
    validate_unity_environment,
)


class _FakeStdout:
    def __init__(self, lines=()):
        self.lines = list(lines)

    def __iter__(self):
        return iter(self.lines)


class _FakeProcess:
    def __init__(self, lines=(), *, running=False):
        self.stdout = _FakeStdout(lines)
        self.returncode = None if running else 0
        self.running = running
        self.terminated = False
        self.killed = False

    def poll(self):
        return (
            None
            if self.running and not (self.terminated or self.killed)
            else (self.returncode or 0)
        )

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        self.running = False
        return self.returncode or 0


class ModStudioUnityBridgeTests(unittest.TestCase):
    def _fake_environment(self, root: Path):
        editor = root / "Unity" / "5.6.2f1" / "Editor" / "Unity.exe"
        editor.parent.mkdir(parents=True)
        editor.write_bytes(b"")
        template = root / "template"
        (template / "Assets").mkdir(parents=True)
        (template / "ProjectSettings").mkdir()
        (template / "ProjectSettings" / "ProjectVersion.txt").write_text(
            "m_EditorVersion: 5.6.2f1\n", encoding="utf-8"
        )
        bridge = root / "OnionModBuilder.cs"
        bridge.write_text("// bridge", encoding="utf-8")
        return editor, template, bridge

    def test_version_can_be_inferred_without_launching_editor(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            editor, _, _ = self._fake_environment(Path(raw_tmp))
            self.assertEqual(detect_unity_version(editor, timeout=0.01), "5.6.2f1")

    def test_wrong_template_version_blocks_build(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            editor, template, _ = self._fake_environment(root)
            (template / "ProjectSettings" / "ProjectVersion.txt").write_text(
                "m_EditorVersion: 2022.3.22f1\n", encoding="utf-8"
            )
            project = create_mod_project(root / "project", name="x", author="a")
            project.unity_editor = str(editor)
            project.unity_template = str(template)
            status = validate_unity_environment(project)
            self.assertFalse(status.ok)
            self.assertTrue(any("模板工程" in item for item in status.messages))

    def test_prepare_copies_only_owned_inputs_and_writes_unicode_json(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            editor, template, bridge = self._fake_environment(root)
            (template / "Library").mkdir()
            (template / "Library" / "skip.txt").write_text("skip")
            project = create_mod_project(root / "中文项目", name="帽子", author="作者")
            model = project.root / "Source" / "帽子.fbx"
            model.write_bytes(b"fbx")
            texture = project.root / "Textures" / "颜色.png"
            texture.write_bytes(b"png")
            project.assets.append(
                ModAsset(
                    "model",
                    "Source/帽子.fbx",
                    name="帽子",
                    bundle_name="chara/onion/hat.unity3d",
                    material_slots={"Hat": "Textures/颜色.png"},
                )
            )
            project.unity_editor = str(editor)
            project.unity_template = str(template)
            save_mod_project(project)
            prepared = prepare_unity_project(project, bridge)
            self.assertEqual(prepared["request"]["schemaVersion"], 3)
            self.assertEqual(prepared["request"]["command"], "build")
            self.assertTrue(prepared["request_path"].is_file())
            self.assertIn("帽子", prepared["request_path"].read_text(encoding="utf-8"))
            self.assertEqual(
                prepared["request"]["assets"][0]["materialSlots"][0]["materialName"],
                "Hat",
            )
            self.assertIn(
                "颜色.png",
                prepared["request"]["assets"][0]["materialSlots"][0][
                    "textureAssetPath"
                ],
            )
            self.assertFalse((project.root / "UnityProject" / "Library").exists())
            self.assertTrue(
                (
                    project.root
                    / "UnityProject"
                    / "Assets"
                    / "Editor"
                    / "OnionModBuilder.cs"
                ).is_file()
            )

    def test_run_bridge_uses_argument_array_and_collects_structured_progress(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root / "中文项目", name="帽子", author="作者")
            request = project.root / "Build" / "unity_request.json"
            result = project.root / "Build" / "unity_result.json"
            output = project.root / "Build" / "Unity"
            bundle = output / "chara" / "onion" / "hat.unity3d"
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"bundle")
            preview = project.root / "Build" / "Preview" / "hat.obj"
            preview.parent.mkdir(parents=True)
            preview.write_text("v 0 0 0\n", encoding="utf-8")
            result_json = (
                '{"ok":true,"errors":[],"warnings":[],"bundles":["chara/onion/hat.unity3d"],"previews":["'
                + str(preview).replace("\\", "\\\\")
                + '"]}'
            )
            prepared = {
                "request_path": request,
                "result_path": result,
                "build_output": output,
                "request": {},
            }
            fake = _FakeProcess(['ONION_EVENT {"message":"正在构建 帽子"}\n'])
            progress = []

            def start_process(*_args, **_kwargs):
                result.write_text(result_json, encoding="utf-8")
                return fake

            with (
                patch(
                    "core.koi_mod_studio.unity_bridge.prepare_unity_project",
                    return_value=prepared,
                ),
                patch(
                    "core.koi_mod_studio.unity_bridge.subprocess.Popen",
                    side_effect=start_process,
                ) as popen,
            ):
                bridge_result = run_unity_build(
                    project, root / "bridge.cs", status_callback=progress.append
                )
            self.assertTrue(bridge_result.ok)
            self.assertEqual(progress, ["正在构建 帽子"])
            command = popen.call_args.args[0]
            self.assertIsInstance(command, list)
            self.assertIn(str(project.root / "UnityProject"), command)

    def test_cancel_terminates_silent_unity_process(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root / "project", name="x", author="a")
            build = project.root / "Build"
            build.mkdir(exist_ok=True)
            prepared = {
                "request_path": build / "request.json",
                "result_path": build / "result.json",
                "build_output": build / "Unity",
                "request": {},
            }
            fake = _FakeProcess(running=True)
            cancel = threading.Event()
            cancel.set()
            with (
                patch(
                    "core.koi_mod_studio.unity_bridge.prepare_unity_project",
                    return_value=prepared,
                ),
                patch(
                    "core.koi_mod_studio.unity_bridge.subprocess.Popen",
                    return_value=fake,
                ),
            ):
                result = run_unity_build(
                    project, root / "bridge.cs", cancel_event=cancel, timeout=1
                )
            self.assertTrue(result.cancelled)
            self.assertTrue(fake.terminated)

    def test_timeout_kills_silent_unity_process(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root / "project", name="x", author="a")
            build = project.root / "Build"
            build.mkdir(exist_ok=True)
            prepared = {
                "request_path": build / "request.json",
                "result_path": build / "result.json",
                "build_output": build / "Unity",
                "request": {},
            }
            fake = _FakeProcess(running=True)
            with (
                patch(
                    "core.koi_mod_studio.unity_bridge.prepare_unity_project",
                    return_value=prepared,
                ),
                patch(
                    "core.koi_mod_studio.unity_bridge.subprocess.Popen",
                    return_value=fake,
                ),
            ):
                result = run_unity_build(project, root / "bridge.cs", timeout=0.01)
            self.assertFalse(result.ok)
            self.assertTrue(fake.killed)
            self.assertIn("超时", result.errors[0])

    def test_analysis_command_returns_structured_models_and_updates_cache(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root / "project", name="Hat", author="A")
            model = project.root / "Source" / "hat.fbx"
            model.write_bytes(b"fbx")
            asset = ModAsset("model", "Source/hat.fbx", name="Hat")
            project.assets.append(asset)
            build = project.root / "Build"
            result_path = build / "unity_result.json"
            prepared = {
                "request_path": build / "request.json",
                "result_path": result_path,
                "build_output": build / "Unity",
                "request": {"command": "analyze"},
            }
            fake = _FakeProcess()

            def start_process(*_args, **_kwargs):
                result_path.write_text(
                    '{"ok":true,"analysis":{"models":[{"assetName":"Hat","renderers":[],"meshes":[],"bones":[]}]}}',
                    encoding="utf-8",
                )
                return fake

            with (
                patch(
                    "core.koi_mod_studio.unity_bridge.prepare_unity_project",
                    return_value=prepared,
                ),
                patch(
                    "core.koi_mod_studio.unity_bridge.subprocess.Popen",
                    side_effect=start_process,
                ),
            ):
                result = run_unity_analysis(project, root / "bridge.cs")
            self.assertTrue(result.ok)
            self.assertEqual(result.command, "analyze")
            self.assertEqual(result.analysis["models"][0]["assetName"], "Hat")
            self.assertEqual(
                project.analysis_cache[asset.resource_id].source_sha256,
                __import__("hashlib").sha256(b"fbx").hexdigest(),
            )

    def test_v3_rebuild_request_contains_target_operations_and_owned_bridges(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            editor, template, bridge = self._fake_environment(root)
            bridge.with_name("OnionRebuildBridge.cs").write_text(
                "// rebuild", encoding="utf-8"
            )
            project = create_mod_project(root / "项目", name="Dress", author="A")
            model = project.root / "Source" / "dress.fbx"
            model.write_bytes(b"fbx")
            asset = ModAsset("model", "Source/dress.fbx", name="Dress")
            project.assets = [asset]
            bundle = project.root / "Imported" / "abdata" / "chara" / "dress.unity3d"
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"bundle")
            target = RebuildTarget(
                bundle_path="abdata/chara/dress.unity3d",
                main_data="p_dress",
                operations=[
                    MeshOperation(
                        target_renderer_path="p_dress/Body",
                        source_asset_id=asset.resource_id,
                    )
                ],
            )
            project.rebuild_targets = [target]
            project.unity_editor = str(editor)
            project.unity_template = str(template)

            prepared = prepare_unity_project(
                project,
                bridge,
                command="analyze_replacement",
                target_id=target.target_id,
            )

            request = prepared["request"]
            self.assertEqual(request["schemaVersion"], 3)
            self.assertEqual(request["command"], "analyze_replacement")
            self.assertEqual(
                request["rebuildTargets"][0]["operations"][0]["sourceAssetId"],
                asset.resource_id,
            )
            self.assertTrue(
                (
                    project.root
                    / "UnityProject"
                    / "Assets"
                    / "Editor"
                    / "OnionRebuildBridge.cs"
                ).is_file()
            )
            self.assertEqual(
                Path(request["previewPath"]), project.root / "Build" / "Rebuild"
            )

    def test_all_v3_commands_are_public_and_wrapper_rejects_build(self):
        self.assertEqual(
            UNITY_COMMANDS,
            {
                "analyze",
                "build",
                "inspect_bundle",
                "extract_target",
                "export_gltf",
                "analyze_replacement",
                "rebuild_bundle",
                "verify_rebuild",
            },
        )
        with tempfile.TemporaryDirectory() as raw_tmp:
            project = create_mod_project(Path(raw_tmp), name="x", author="a")
            with self.assertRaisesRegex(ValueError, "不是重建命令"):
                run_unity_rebuild_command(project, "bridge.cs", "build", "target")

    def test_v4_template_request_uses_isolated_snapshot_and_structured_contract(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            editor, template, bridge = self._fake_environment(root)
            bridge.with_name("OnionTemplateRetargetBridge.cs").write_text(
                "// template", encoding="utf-8"
            )
            project = create_mod_project(
                root / "模板项目",
                name="发饰",
                author="A",
                workflow_mode="template_retarget",
            )
            bundle = (
                project.root
                / "Imported"
                / "TemplateSource"
                / "abdata"
                / "chara"
                / "moban.unity3d"
            )
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"template")
            model = project.root / "Source" / "发饰.fbx"
            model.write_bytes(b"fbx")
            asset = ModAsset("model", "Source/发饰.fbx", name="发饰")
            project.assets = [asset]
            project.template_source.source_kind = "bundle"
            project.template_source.source_path = str(bundle)
            project.template_source.source_sha256 = (
                __import__("hashlib").sha256(b"template").hexdigest()
            )
            project.template_source.bundle_path = (
                "Imported/TemplateSource/abdata/chara/moban.unity3d"
            )
            target = TemplateBundleContract(
                bundle_path=project.template_source.bundle_path,
                main_data="hair",
                root_path="hair",
                merge_parent="hair/N_move",
                node_decisions=[
                    TemplateNodeDecision(
                        hierarchy_path="hair", protected=True, action="protect"
                    )
                ],
                operations=[
                    TemplateRetargetOperation(
                        operation_type="replace_renderer_mesh",
                        target_path="hair/N_move/n_c",
                        source_asset_id=asset.resource_id,
                        source_renderer_path="发饰/Mesh",
                        confirmed=True,
                    )
                ],
            )
            project.template_targets = [target]
            project.unity_editor = str(editor)
            project.unity_template = str(template)

            prepared = prepare_unity_project(
                project,
                bridge,
                command="preview_template_retarget",
                target_id=target.target_id,
            )

            request = prepared["request"]
            self.assertEqual(request["schemaVersion"], 5)
            self.assertEqual(request["command"], "preview_template_retarget")
            payload = request["templateTargets"][0]
            self.assertEqual(payload["mainData"], "hair")
            self.assertTrue(payload["nodeDecisions"][0]["protectedNode"])
            self.assertEqual(payload["operations"][0]["sourcePath"], "发饰/Mesh")
            self.assertTrue(Path(payload["bundleSnapshotPath"]).is_file())
            self.assertTrue(
                (
                    project.root
                    / "UnityProject"
                    / "Assets"
                    / "Editor"
                    / "OnionTemplateRetargetBridge.cs"
                ).is_file()
            )


if __name__ == "__main__":
    unittest.main()
