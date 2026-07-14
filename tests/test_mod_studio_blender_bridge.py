import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.koi_mod_studio import create_mod_project
from core.koi_mod_studio.blender_bridge import (
    BLENDER_EVENT_PREFIX,
    BlenderEnvironmentStatus,
    run_blender_conversion,
)


class _Stdout:
    def __init__(self, lines=()):
        self.lines = list(lines)

    def __iter__(self):
        return iter(self.lines)


class _Process:
    def __init__(self, lines=(), *, running=False):
        self.stdout = _Stdout(lines)
        self.returncode = None if running else 0
        self.running = running
        self.terminated = False
        self.killed = False

    def poll(self):
        return (
            None
            if self.running and not (self.terminated or self.killed)
            else self.returncode or 0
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


class ModStudioBlenderBridgeTests(unittest.TestCase):
    def _project(self, root: Path):
        project = create_mod_project(root / "中文 项目", name="衣服", author="A")
        project.blender_path = str(root / "Blender 4.2" / "blender.exe")
        source = project.root / "Build" / "Rebuild" / "target" / "Preview" / "衣服.gltf"
        source.parent.mkdir(parents=True)
        source.write_text('{"asset":{"version":"2.0"}}', encoding="utf-8")
        source.with_suffix(".onion.json").write_text("{}", encoding="utf-8")
        script = root / "onion convert.py"
        script.write_text("# script", encoding="utf-8")
        return project, source, script

    @patch(
        "core.koi_mod_studio.blender_bridge.validate_blender_environment",
        return_value=BlenderEnvironmentStatus(True, "C:/Blender/blender.exe", "4.2.0"),
    )
    def test_unicode_paths_argument_array_progress_and_sidecar(self, _environment):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project, source, script = self._project(root)
            progress = []
            fake = _Process([BLENDER_EVENT_PREFIX + '{"message":"正在转换"}\n'])

            def start(command, **_kwargs):
                request_path = Path(command[-1])
                request = json.loads(request_path.read_text(encoding="utf-8"))
                Path(request["output_path"]).write_bytes(b"fbx")
                Path(request["sidecar_path"]).write_text("{}", encoding="utf-8")
                Path(request["result_path"]).write_text(
                    '{"ok":true,"errors":[],"warnings":[]}', encoding="utf-8"
                )
                return fake

            with patch(
                "core.koi_mod_studio.blender_bridge.subprocess.Popen",
                side_effect=start,
            ) as popen:
                result = run_blender_conversion(
                    project,
                    source.relative_to(project.root),
                    "Source/衣服 往返.fbx",
                    script,
                    status_callback=progress.append,
                )
            self.assertTrue(result.ok)
            self.assertEqual(progress, ["正在转换"])
            command = popen.call_args.args[0]
            self.assertIsInstance(command, list)
            self.assertIn("--background", command)
            self.assertIn("--factory-startup", command)
            request = json.loads(Path(result.request_path).read_text(encoding="utf-8"))
            self.assertTrue(request["source_sidecar_path"].endswith("衣服.onion.json"))

    @patch(
        "core.koi_mod_studio.blender_bridge.validate_blender_environment",
        return_value=BlenderEnvironmentStatus(True, "C:/Blender/blender.exe", "4.5.0"),
    )
    def test_cancel_terminates_process(self, _environment):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project, source, script = self._project(root)
            cancel = threading.Event()
            cancel.set()
            fake = _Process(running=True)
            with patch(
                "core.koi_mod_studio.blender_bridge.subprocess.Popen",
                return_value=fake,
            ):
                result = run_blender_conversion(
                    project,
                    source.relative_to(project.root),
                    "Source/out.fbx",
                    script,
                    cancel_event=cancel,
                    timeout=1,
                )
            self.assertTrue(result.cancelled)
            self.assertTrue(fake.terminated)


if __name__ == "__main__":
    unittest.main()
