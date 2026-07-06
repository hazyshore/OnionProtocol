import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.koi_loader import scene_data


def _scene_blob(extra: bytes = b"") -> bytes:
    return bytes([3]) + b"1.0" + struct.pack("<i", 0) + extra


class SceneZipmodRequirementTests(unittest.TestCase):
    def test_scene_body_modid_becomes_scene_modid_requirement(self):
        blob = _scene_blob(
            b"prefix ModID\x00yamadamod.nohairb\x00Slot "
            b"ModID\x00com.deathweasel.bepinex.materialeditor\x00Slot "
            b"ModID\x00com.deathweasel.bepinex.freehrandom\x00Slot "
            b"ModID\x00com.shallty.blendshapecreator\x00Slot "
            b"ModID\x00kkabmplugin.abmdata\x00Slot "
            b"ModID\x00kk.clothingblendshape\x00Slot "
            b"ModID\x00-com.ax_mmd.opennsfw-moanpackf-geministarsign1\x00Slot "
            b"ModID\x00!pcdude.lairddestros3dhentaix-rays\x00Slot"
        )

        with patch.object(scene_data, "read_png_payload", return_value=SimpleNamespace(is_png=True, extra_bytes=blob)) as read_payload:
            required = scene_data.extract_scene_zipmod_requirements(r"D:\cards\scene.png")

        read_payload.assert_called_once_with(scene_data.Path(r"D:\cards\scene.png"), keep_png_bytes=False)
        self.assertEqual([req.guid for req in required], ["yamadamod.nohairb"])
        self.assertEqual(required[0].source, "scene_modid")

    def test_embedded_character_guids_become_embedded_scene_requirements(self):
        blob = _scene_blob()
        embedded = SimpleNamespace(
            offset=0,
            end_offset=0,
            required_mod_guids=[
                "com.example.hair",
                "com.deathweasel.bepinex.materialeditor",
                "com.deathweasel.bepinex.forcehighpoly",
                "com.shallty.blendshapecreator",
                "kkabmplugin.abmdata",
                "kk.clothingblendshape",
            ]
        )

        with (
            patch.object(scene_data, "read_png_payload", return_value=SimpleNamespace(is_png=True, extra_bytes=blob)),
            patch.object(scene_data, "find_embedded_scene_characters", return_value=[(embedded, b"card")]),
        ):
            required = scene_data.extract_scene_zipmod_requirements(r"D:\cards\scene.png")

        self.assertEqual([req.guid for req in required], ["com.example.hair"])
        self.assertEqual(required[0].source, "scene_embedded_kkex")

    def test_embedded_character_modid_range_is_not_classified_as_scene_body(self):
        embedded_bytes = b"ModID\x00com.example.embedded\x00Slot"
        blob = _scene_blob(b"AAAA" + embedded_bytes + b"BBBB")
        embedded = SimpleNamespace(
            offset=8 + 4,
            end_offset=8 + 4 + len(embedded_bytes),
            required_mod_guids=["com.example.embedded"],
        )

        with (
            patch.object(scene_data, "read_png_payload", return_value=SimpleNamespace(is_png=True, extra_bytes=blob)),
            patch.object(scene_data, "find_embedded_scene_characters", return_value=[(embedded, b"card")]),
        ):
            required = scene_data.extract_scene_zipmod_requirements(r"D:\cards\scene.png")

        self.assertEqual([req.guid for req in required], ["com.example.embedded"])
        self.assertEqual(required[0].source, "scene_embedded_kkex")


if __name__ == "__main__":
    unittest.main()
