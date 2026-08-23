import base64
import msgpack
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.i18n import configure_i18n
import core.koi_loader.scene_timeline as scene_timeline_module
from core.koi_loader.scene_timeline import (
    analyze_scene_auto_motion,
    analyze_scene_timeline_bytes,
    format_timeline_duration,
    inspect_scene_timeline,
    inspect_scene_timeline_stream,
    timeline_filename_token,
)


ROOT = Path(__file__).resolve().parents[1]
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII="
)


def timeline_blob(*, duration="8.05", tracks=3, keyframes=3, marker=True):
    duration_attr = "" if duration is None else f' duration="{duration}"'
    children = []
    for index in range(tracks):
        keys = "".join(f'<keyframe time="{key}" />' for key in range(keyframes))
        children.append(
            f'<interpolable guideObjectPath="/character/{index}/body" id="guideObject">{keys}</interpolable>'
        )
    name = ' name="Timeline"' if marker else ""
    xml = f"<root{name}{duration_attr}>{''.join(children)}</root>"
    return b"KStudio timeline\x01sceneInfo\xd8" + xml.encode("utf-8")


class SceneTimelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_i18n("en-US", ROOT)

    @classmethod
    def tearDownClass(cls):
        configure_i18n("zh-CN", ROOT)

    def test_classifies_character_animation_and_counts_tracks(self):
        info = analyze_scene_timeline_bytes(timeline_blob())
        self.assertEqual(info.classification, "animation")
        self.assertTrue(info.timeline_present)
        self.assertTrue(info.duration_known)
        self.assertEqual(info.duration_seconds, 8.05)
        self.assertEqual(info.interpolable_count, 3)
        self.assertEqual(info.keyframe_count, 9)
        self.assertEqual(info.character_motion_track_count, 3)

    def test_short_or_camera_only_timeline_is_dynamic(self):
        short = analyze_scene_timeline_bytes(timeline_blob(tracks=2, keyframes=2))
        self.assertEqual(short.classification, "dynamic")
        camera = timeline_blob(tracks=3).replace(b"/character/", b"/camera/")
        self.assertEqual(analyze_scene_timeline_bytes(camera).classification, "dynamic")

    def test_timeline_without_root_name_is_detected_when_window_was_hidden(self):
        filler = "".join('<interpolableGroup name="A1" />' for _ in range(3000))
        xml = (
            '<root duration="27" blockLength="1" divisions="8" timeScale="1">'
            + filler
            + '<interpolable enabled="true" owner="Timeline" id="guideObjectPos">'
              '<keyframe time="0" /><keyframe time="1" />'
              '</interpolable></root>'
        )
        info = analyze_scene_timeline_bytes(
            b"timeline\x92\x00\x81\xa9sceneInfo" + xml.encode("utf-8")
        )

        self.assertTrue(info.timeline_present)
        self.assertEqual(info.classification, "dynamic")
        self.assertEqual(info.duration_seconds, 27)

    def test_absent_timeline_is_static_but_sfx_is_independent(self):
        info = analyze_scene_timeline_bytes(b"KStudio\x00 sound \x00")
        self.assertEqual(info.classification, "static")
        self.assertFalse(info.timeline_present)
        self.assertTrue(info.sfx_detected)

    def test_plugin_list_and_vmd_regions_do_not_create_sfx_false_positive(self):
        blob = b"KStudio PluginListTool\x00 sound \x00PNG\x00 <VMDPlaySaveData> voice </VMDPlaySaveData>"
        self.assertFalse(analyze_scene_timeline_bytes(blob).sfx_detected)

    def test_missing_duration_is_distinct_from_zero(self):
        missing = analyze_scene_timeline_bytes(timeline_blob(duration=None))
        zero = analyze_scene_timeline_bytes(timeline_blob(duration="0"))
        self.assertFalse(missing.duration_known)
        self.assertEqual(timeline_filename_token(missing), "animation")
        self.assertTrue(zero.duration_known)
        self.assertEqual(timeline_filename_token(zero), "0m00")

    def test_malformed_xml_is_unknown_without_raising(self):
        info = analyze_scene_timeline_bytes(b"KStudio timeline\x01sceneInfo\xd8<root name=\"Timeline\">")
        self.assertEqual(info.classification, "unknown")
        self.assertTrue(info.parse_error)

    def test_preset_reference_warns_without_changing_timeline_semantics(self):
        scene_object = SimpleNamespace(fields={"anime_info": {"group": 1, "category": 2, "no": 3}})
        info = analyze_scene_timeline_bytes(b"KStudio", scene_objects=[scene_object])
        self.assertEqual(info.classification, "static")
        self.assertEqual(info.studio_animation_reference_count, 1)
        self.assertTrue(info.warnings)

    def test_detects_non_timeline_character_and_item_playback(self):
        objects = [
            SimpleNamespace(fields={"character": {
                "anime_info": {"group": 4, "category": 148, "no": 14},
                "anime_speed": 0.8,
                "anime_normalized_time": 12.5,
                "is_anime_force_loop": True,
            }}),
            SimpleNamespace(fields={"item": {
                "group": 10,
                "category": 3,
                "no": 675,
                "anime_speed": 4.0,
                "anime_normalized_time": 200.0,
            }}),
        ]

        info = analyze_scene_auto_motion(objects)

        self.assertTrue(info.present)
        self.assertEqual(info.character_animation_count, 1)
        self.assertEqual(info.animated_item_count, 1)
        self.assertEqual(info.sources, ["character_animation", "animated_item"])

    def test_detects_enabled_vmd_but_not_disabled_vmd(self):
        disabled = analyze_scene_auto_motion(
            [], extra_bytes=b'<VMDCharaData VMDAnimEnabled="False" />'
        )
        enabled = analyze_scene_auto_motion(
            [], extra_bytes=b'<VMDCharaData VMDAnimEnabled="True" />'
        )

        self.assertFalse(disabled.present)
        self.assertTrue(enabled.present)
        self.assertEqual(enabled.sources, ["vmd"])

    def test_inspect_reads_png_appended_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.png"
            path.write_bytes(PNG_1X1 + timeline_blob())
            info = inspect_scene_timeline(path)
            self.assertEqual(info.classification, "animation")

    def test_stream_inspection_only_analyzes_timeline_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "large-scene.png"
            path.write_bytes(PNG_1X1 + (b"\x00" * (12 * 1024 * 1024)) + timeline_blob(tracks=2, keyframes=2))
            analyzed_sizes = []
            original = scene_timeline_module.analyze_scene_timeline_bytes

            def record_size(data, **kwargs):
                analyzed_sizes.append(len(data))
                return original(data, **kwargs)

            with patch.object(scene_timeline_module, "analyze_scene_timeline_bytes", side_effect=record_size):
                info = inspect_scene_timeline_stream(path)

            self.assertTrue(info.timeline_present)
            self.assertEqual(info.classification, "dynamic")
            self.assertTrue(analyzed_sizes)
            self.assertLess(max(analyzed_sizes), 1024 * 1024)

    def test_stream_inspection_can_cancel_between_bounded_chunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "large-static.png"
            path.write_bytes(PNG_1X1 + (b"\x00" * (12 * 1024 * 1024)))
            checks = 0

            def cancel():
                nonlocal checks
                checks += 1
                return checks >= 2

            info = inspect_scene_timeline_stream(path, cancel=cancel)

            self.assertEqual(info.classification, "unknown")
            self.assertEqual(info.parse_error, "cancelled")
            self.assertGreaterEqual(checks, 2)

    def test_stream_inspection_uses_kkex_index_and_skips_large_static_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "large-indexed-static.png"
            plugin_data = msgpack.packb(
                {"rendererEditor": [1, {"xml": b"not timeline"}]},
                use_bin_type=True,
            )
            kkex = b"\x04KKEx" + struct.pack("<ii", 3, len(plugin_data)) + plugin_data
            path.write_bytes(PNG_1X1 + (b"\x00" * (12 * 1024 * 1024)) + kkex)

            with patch.object(
                scene_timeline_module,
                "TIMELINE_KKEX_SEARCH_CHUNK_BYTES",
                1024,
            ):
                info = inspect_scene_timeline_stream(path)

            self.assertEqual(info.classification, "static")
            self.assertFalse(info.timeline_present)

    def test_stream_inspection_reads_timeline_value_from_kkex_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "indexed-dynamic.png"
            xml_blob = timeline_blob(tracks=2, keyframes=2)
            xml = xml_blob[xml_blob.find(b"<root") :]
            plugin_data = msgpack.packb(
                {
                    "largeAudioPlugin": [0, {"audio": b"\x7f" * (2 * 1024 * 1024)}],
                    "timeline": [0, {"sceneInfo": xml.decode("utf-8")}],
                },
                use_bin_type=True,
            )
            kkex = b"\x04KKEx" + struct.pack("<ii", 3, len(plugin_data)) + plugin_data
            path.write_bytes(PNG_1X1 + kkex)

            info = inspect_scene_timeline_stream(path)

            self.assertEqual(info.classification, "dynamic")
            self.assertTrue(info.timeline_present)

    def test_disabled_timeline_plugin_with_structural_xml_is_still_dynamic(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "hidden-timeline-window.png"
            xml = (
                '<root duration="27"><interpolableGroup name="A1" />'
                '<interpolable enabled="true" owner="Timeline" id="guideObjectPos">'
                '<keyframe time="0" /><keyframe time="1" />'
                '</interpolable></root>'
            )
            plugin_data = msgpack.packb(
                {"timeline": [0, {"sceneInfo": xml}]},
                use_bin_type=True,
            )
            kkex = b"\x04KKEx" + struct.pack("<ii", 3, len(plugin_data)) + plugin_data
            path.write_bytes(PNG_1X1 + kkex)

            info = inspect_scene_timeline_stream(path)

            self.assertTrue(info.timeline_present)
            self.assertEqual(info.classification, "dynamic")
            self.assertEqual(info.duration_seconds, 27)

    def test_duration_formatter_floors_fractional_seconds(self):
        self.assertEqual(format_timeline_duration(70.99), "1m10")
        self.assertEqual(format_timeline_duration(0, known=False), "-")


if __name__ == "__main__":
    unittest.main()
