from __future__ import annotations

import math
import unittest

from core.koi_mod_studio import (
    ImportedSceneDocument,
    apply_imported_animation_to_clip_tree,
)


def _keys(values):
    return [
        {"time": float(index), "value": float(value), "interpolation": "LINEAR"}
        for index, value in enumerate(values)
    ]


class AnimationClipEncodingTests(unittest.TestCase):
    def setUp(self):
        self.scene = ImportedSceneDocument(
            resource_id="scene",
            nodes=[{"id": 1, "name": "Bone", "path": "Root/Bone"}],
            renderers=[
                {"id": "renderer:2", "name": "Body", "path": "Root/Body"}
            ],
            morphs=[
                {
                    "renderer_id": "renderer:2",
                    "channels": [{"id": "blend:9", "name": "Smile", "frames": []}],
                }
            ],
        )
        self.animation = {
            "id": 10,
            "name": "Take",
            "layers": [
                {
                    "name": "Base",
                    "properties": [
                        {
                            "element_id": 1,
                            "element_name": "Bone",
                            "property": "Lcl Translation",
                            "curves": [_keys([0, 1]), _keys([0, 2]), _keys([0, 3])],
                        },
                        {
                            "element_id": 1,
                            "element_name": "Bone",
                            "property": "Lcl Rotation",
                            "curves": [_keys([0, 0]), _keys([0, 0]), _keys([350, 10])],
                        },
                        {
                            "element_id": 1,
                            "element_name": "Bone",
                            "property": "Lcl Scaling",
                            "curves": [_keys([1, 2]), _keys([1, 2]), _keys([1, 2])],
                        },
                        {
                            "element_id": 9,
                            "element_name": "Smile",
                            "property": "DeformPercent",
                            "curves": [_keys([0, 100])],
                        },
                    ],
                }
            ],
        }

    def test_transform_and_blendshape_curves_are_encoded_deterministically(self):
        baseline = {
            "m_Name": "Old",
            "m_Compressed": True,
            "m_CompressedRotationCurves": [{"keep": "old"}],
            "m_PositionCurves": [],
            "m_RotationCurves": [],
            "m_ScaleCurves": [],
            "m_EulerCurves": [],
            "m_FloatCurves": [],
            "m_SampleRate": 60.0,
        }
        first = apply_imported_animation_to_clip_tree(
            baseline,
            self.scene,
            self.animation,
            path_mapping={"Root/Bone": "hair/N_move/Bone"},
            sample_rate=30.0,
        )
        second = apply_imported_animation_to_clip_tree(
            baseline,
            self.scene,
            self.animation,
            path_mapping={"Root/Bone": "hair/N_move/Bone"},
            sample_rate=30.0,
        )
        self.assertEqual(first, second)
        self.assertEqual(first["m_Name"], "Take")
        self.assertFalse(first["m_Compressed"])
        self.assertEqual(first["m_CompressedRotationCurves"], [])
        self.assertEqual(first["m_SampleRate"], 30.0)
        position = first["m_PositionCurves"][0]
        self.assertEqual(position["path"], "hair/N_move/Bone")
        self.assertEqual(
            position["curve"]["m_Curve"][-1]["value"],
            {"x": 1.0, "y": 2.0, "z": -3.0},
        )
        self.assertEqual(
            first["m_ScaleCurves"][0]["curve"]["m_Curve"][-1]["value"],
            {"x": 2.0, "y": 2.0, "z": 2.0},
        )
        quaternion = first["m_RotationCurves"][0]["curve"]["m_Curve"][-1][
            "value"
        ]
        self.assertAlmostEqual(
            math.sqrt(sum(float(value) ** 2 for value in quaternion.values())),
            1.0,
            places=5,
        )
        blendshape = first["m_FloatCurves"][0]
        self.assertEqual(blendshape["path"], "Root/Body")
        self.assertEqual(blendshape["attribute"], "blendShape.Smile")
        self.assertEqual(blendshape["classID"], 137)
        self.assertEqual(
            blendshape["curve"]["m_Curve"][-1]["value"], 100.0
        )

    def test_empty_animation_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "不包含可写入"):
            apply_imported_animation_to_clip_tree(
                {"m_Name": "Old"},
                self.scene,
                {"name": "Empty", "layers": []},
            )

    def test_gltf_quaternion_curve_is_normalized_and_converted(self):
        animation = {
            "name": "Quaternion",
            "layers": [
                {
                    "properties": [
                        {
                            "element_id": 1,
                            "property": "Lcl Quaternion",
                            "curves": [
                                _keys([0.0, 0.2]),
                                _keys([0.0, 0.4]),
                                _keys([0.0, 0.0]),
                                _keys([1.0, 0.8]),
                            ],
                        }
                    ]
                }
            ],
        }
        output = apply_imported_animation_to_clip_tree(
            {"m_Name": "Old"}, self.scene, animation
        )
        quaternion = output["m_RotationCurves"][0]["curve"]["m_Curve"][-1][
            "value"
        ]
        self.assertLess(quaternion["x"], 0.0)
        self.assertLess(quaternion["y"], 0.0)
        self.assertAlmostEqual(
            math.sqrt(sum(float(value) ** 2 for value in quaternion.values())),
            1.0,
            places=5,
        )


if __name__ == "__main__":
    unittest.main()
