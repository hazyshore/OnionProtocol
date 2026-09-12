import inspect
import struct
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.koi_loader import scene_data
from ui.pages import koi_scene_page


def _scene_blob() -> bytes:
    return bytes([3]) + b"1.0" + struct.pack("<i", 0)


def test_scene_progress_uses_themed_task_progress_style():
    source = inspect.getsource(koi_scene_page.setup_koi_scene_page)
    assert 'setObjectName("TaskProgressBar")' in source
    assert "KoiSceneAnalysisProgress" not in source


def test_lightweight_scene_validation_reads_only_the_header():
    payload = SimpleNamespace(is_png=True, extra_bytes=_scene_blob())

    with patch.object(scene_data, "read_png_payload", return_value=payload) as read_payload:
        assert scene_data.is_scene_card_file(r"D:\cards\large_scene.png")

    read_payload.assert_called_once_with(
        Path(r"D:\cards\large_scene.png"),
        keep_png_bytes=False,
        extra_read_limit=64,
    )


def test_scene_inspection_reports_ordered_analysis_stages():
    blob = _scene_blob()
    payload = SimpleNamespace(
        is_png=True,
        extra_bytes=blob,
        png_size=128,
        extra_size=len(blob),
    )
    updates: list[tuple[int, str]] = []

    with patch.object(scene_data, "read_png_payload", return_value=payload) as read_payload:
        info = scene_data.inspect_scene_card(
            r"D:\cards\scene.png",
            progress_callback=lambda value, stage: updates.append((value, stage)),
        )

    read_payload.assert_called_once_with(
        Path(r"D:\cards\scene.png"),
        keep_png_bytes=False,
    )
    assert info.is_scene
    assert [value for value, _stage in updates] == sorted(value for value, _stage in updates)
    assert updates[0] == (2, "reading")
    assert (38, "timeline") in updates
    assert (68, "dependencies") in updates
    assert updates[-1] == (100, "complete")


def test_scene_inspection_can_skip_mod_dependency_scan():
    blob = _scene_blob()
    payload = SimpleNamespace(is_png=True, extra_bytes=blob, png_size=128, extra_size=len(blob))
    with (
        patch.object(scene_data, "read_png_payload", return_value=payload),
        patch.object(scene_data, "extract_requirements_from_bytes") as extract,
    ):
        info = scene_data.inspect_scene_card(r"D:\cards\scene.png", include_dependencies=False)

    extract.assert_not_called()
    assert info.dependencies_analyzed is False
    assert info.required_mod_count == 0


def test_scene_analysis_worker_forwards_progress_and_result():
    expected = object()
    progress: list[tuple[int, str]] = []
    results: list[object] = []
    failures: list[str] = []

    messages: list[tuple] = []

    class FakeReceiver:
        def poll(self, _timeout=None):
            return bool(messages)

        def recv(self):
            return messages.pop(0)

        def close(self):
            pass

    class FakeSender:
        def send(self, message):
            messages.append(message)

        def close(self):
            pass

    class FakeProcess:
        exitcode = 0

        def __init__(self, *, target, args, daemon):
            self.target = target
            self.args = args
            self.daemon = daemon

        def start(self):
            self.target(*self.args)

        def is_alive(self):
            return False

        def join(self):
            pass

        def terminate(self):
            raise AssertionError("completed fake process must not be terminated")

    class FakeContext:
        def Pipe(self, *, duplex):
            assert duplex is False
            return FakeReceiver(), FakeSender()

        def Process(self, **kwargs):
            return FakeProcess(**kwargs)

    def fake_process_job(path, sender, include_dependencies):
        assert path == r"D:\cards\scene.png"
        assert include_dependencies is False
        sender.send(("progress", 38, "timeline"))
        sender.send(("finished", expected))

    worker = koi_scene_page._SceneAnalysisWorker(r"D:\cards\scene.png")
    worker.progress.connect(lambda value, stage: progress.append((value, stage)))
    worker.finished.connect(results.append)
    worker.failed.connect(failures.append)

    with (
        patch.object(koi_scene_page.multiprocessing, "get_context", return_value=FakeContext()),
        patch.object(koi_scene_page, "inspect_scene_card_process_job", side_effect=fake_process_job),
    ):
        worker.run()

    assert progress == [(38, "timeline")]
    assert results == [expected]
    assert failures == []
