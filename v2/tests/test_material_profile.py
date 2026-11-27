import json
import tempfile
import unittest
from pathlib import Path

from core.koi_loader.obj_preview import load_obj_mesh
from core.koi_preview_engine.document import document_from_scene
from core.koi_preview_engine.project_io import load_preview_project, save_preview_project
from core.koi_preview_engine.scene import preview_scene_from_obj_paths


class MaterialProfileTests(unittest.TestCase):
    def test_obj_loader_builds_material_editor_style_profile(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            tex = root / "cloth.png"
            tex.write_bytes(b"fake")
            obj = root / "cloth.obj"
            obj.write_text(
                "\n".join(
                    [
                        "mtllib cloth.mtl",
                        "usemtl cloth_mat",
                        "v 0 0 0",
                        "v 1 0 0",
                        "v 0 1 0",
                        "vt 0 0",
                        "vt 1 0",
                        "vt 0 1",
                        "f 1/1 2/2 3/3",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "cloth.mtl").write_text(
                "\n".join(
                    [
                        "newmtl cloth_mat",
                        "Kd 0.25 0.50 0.75",
                        "d 0.60",
                        "Ns 42",
                        "map_Kd cloth.png",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "cloth.kkshader.json").write_text(
                json.dumps(
                    {
                        "shader_name": "HS2/ClothesAlpha",
                        "render_queue": 3001,
                        "shader_keywords": ["_ALPHABLEND_ON"],
                        "texture_slots": ["_MainTex", "_AlphaMask"],
                    }
                ),
                encoding="utf-8",
            )

            mesh = load_obj_mesh(obj)

            self.assertEqual(mesh.material_texture, "cloth.png")
            self.assertEqual(Path(mesh.material_texture_path).resolve(), tex.resolve())
            self.assertEqual(mesh.shader_info["schema"], "onion-koi-material-profile-v1")
            self.assertEqual(mesh.shader_info["shader_name"], "HS2/ClothesAlpha")
            self.assertEqual(mesh.shader_info["alpha_mode"], "blend")
            self.assertEqual(mesh.shader_info["render_queue"], 3001)
            self.assertIn("_MainTex", mesh.shader_info["properties"]["textures"])
            self.assertIn("_Color", mesh.shader_info["properties"]["colors"])
            self.assertIn("_ALPHABLEND_ON", mesh.shader_info["properties"]["keywords"])

    def test_preview_document_and_project_round_trip_material_profile(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            obj = root / "mesh.obj"
            obj.write_text(
                "\n".join(
                    [
                        "mtllib mesh.mtl",
                        "usemtl mat",
                        "v 0 0 0",
                        "v 1 0 0",
                        "v 0 1 0",
                        "f 1 2 3",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "mesh.mtl").write_text("newmtl mat\nKd 0.1 0.2 0.3\n", encoding="utf-8")
            scene = preview_scene_from_obj_paths([obj], title="profile round trip")
            document = document_from_scene(scene)
            material = next(iter(document.materials.values()))

            self.assertEqual(material.shader_info["schema"], "onion-koi-material-profile-v1")

            project_dir = save_preview_project(document, root / ".onion_preview_project")
            loaded, _manifest = load_preview_project(project_dir)
            loaded_material = next(iter(loaded.materials.values()))

            self.assertEqual(loaded_material.shader_info["schema"], "onion-koi-material-profile-v1")
            self.assertEqual(loaded.scene.meshes[0].shader_info["schema"], "onion-koi-material-profile-v1")


if __name__ == "__main__":
    unittest.main()
