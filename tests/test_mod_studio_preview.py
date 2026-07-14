import hashlib
import base64
import json
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from core.koi_mod_studio import create_mod_project, export_imported_bundle_preview
from core.koi_preview_engine.scene import load_glb_preview_scene


class _FakeMeshData:
    m_Name = "Preview Mesh"
    m_Vertices = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    m_SubMeshes = [types.SimpleNamespace(indexCount=3)]

    def export(self):
        return "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"


class _FakeMeshObject:
    type = types.SimpleNamespace(name="Mesh")
    path_id = 42

    def read(self):
        return _FakeMeshData()


class _FakePointer:
    def __init__(self, reader):
        self.reader = reader
        self.path_id = reader.path_id

    def deref(self):
        return self.reader

    def read(self):
        return self.reader.read()


class _FakeReader:
    def __init__(self, type_name, path_id, data):
        self.type = types.SimpleNamespace(name=type_name)
        self.path_id = path_id
        self.data = data

    def read(self):
        return self.data


class ModStudioPreviewTests(unittest.TestCase):
    def test_gltf_preview_applies_node_transform_and_resolves_owned_texture(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            values = struct.pack("<9f3H", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 2)
            encoded = base64.b64encode(values).decode("ascii")
            (root / "diffuse.png").write_bytes(b"png")
            gltf = {
                "asset": {"version": "2.0"},
                "scene": 0,
                "scenes": [{"nodes": [0]}],
                "nodes": [{"name": "Moved", "mesh": 0, "translation": [2, 3, 4]}],
                "meshes": [
                    {
                        "name": "Triangle",
                        "primitives": [
                            {
                                "attributes": {"POSITION": 0},
                                "indices": 1,
                                "material": 0,
                            }
                        ],
                    }
                ],
                "materials": [
                    {
                        "name": "Mat",
                        "pbrMetallicRoughness": {
                            "baseColorFactor": [1, 0, 0, 1],
                            "baseColorTexture": {"index": 0},
                        },
                    }
                ],
                "textures": [{"source": 0}],
                "images": [{"uri": "diffuse.png"}],
                "buffers": [
                    {
                        "byteLength": len(values),
                        "uri": f"data:application/octet-stream;base64,{encoded}",
                    }
                ],
                "bufferViews": [
                    {"buffer": 0, "byteOffset": 0, "byteLength": 36},
                    {"buffer": 0, "byteOffset": 36, "byteLength": 6},
                ],
                "accessors": [
                    {
                        "bufferView": 0,
                        "componentType": 5126,
                        "count": 3,
                        "type": "VEC3",
                    },
                    {
                        "bufferView": 1,
                        "componentType": 5123,
                        "count": 3,
                        "type": "SCALAR",
                    },
                ],
            }
            path = root / "model.gltf"
            path.write_text(json.dumps(gltf), encoding="utf-8")

            scene = load_glb_preview_scene(path)

            self.assertEqual(scene.meshes[0].name, "Moved")
            self.assertEqual(scene.meshes[0].positions[:3], [2.0, 3.0, 4.0])
            self.assertEqual(
                Path(scene.meshes[0].material_texture_path).resolve(),
                (root / "diffuse.png").resolve(),
            )

    def test_gltf_preview_rejects_escaping_texture_path(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            values = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
            gltf = {
                "asset": {"version": "2.0"},
                "meshes": [
                    {"primitives": [{"attributes": {"POSITION": 0}, "material": 0}]}
                ],
                "materials": [
                    {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
                ],
                "textures": [{"source": 0}],
                "images": [{"uri": "../outside.png"}],
                "buffers": [
                    {
                        "byteLength": len(values),
                        "uri": "data:application/octet-stream;base64,"
                        + base64.b64encode(values).decode("ascii"),
                    }
                ],
                "bufferViews": [{"buffer": 0, "byteLength": len(values)}],
                "accessors": [
                    {
                        "bufferView": 0,
                        "componentType": 5126,
                        "count": 3,
                        "type": "VEC3",
                    }
                ],
            }
            path = root / "model.gltf"
            path.write_text(json.dumps(gltf), encoding="utf-8")
            scene = load_glb_preview_scene(path)
            self.assertTrue(any("逃逸" in item for item in scene.warnings))

    def test_imported_bundle_exports_mesh_preview_without_touching_source(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project = create_mod_project(Path(raw_tmp) / "project")
            bundle = project.root / "Imported" / "abdata" / "sample.unity3d"
            bundle.parent.mkdir(parents=True, exist_ok=True)
            bundle.write_bytes(b"read-only-source")
            before = hashlib.sha256(bundle.read_bytes()).hexdigest()
            loads = []
            fake_unitypy = types.SimpleNamespace(
                load=lambda raw: (
                    loads.append(raw)
                    or types.SimpleNamespace(objects=[_FakeMeshObject()])
                )
            )
            with patch.dict(sys.modules, {"UnityPy": fake_unitypy}):
                first = export_imported_bundle_preview(project, bundle)
                second = export_imported_bundle_preview(project, bundle)

            self.assertTrue(first.ok)
            self.assertEqual(first.exported_count, 1)
            self.assertTrue(Path(first.obj_paths[0]).is_file())
            self.assertEqual(hashlib.sha256(bundle.read_bytes()).hexdigest(), before)
            self.assertTrue(second.cached)
            self.assertEqual(len(loads), 1)

    def test_bundle_preview_rejects_paths_outside_imported(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project = create_mod_project(Path(raw_tmp) / "project")
            outside = Path(raw_tmp) / "outside.unity3d"
            outside.write_bytes(b"bundle")
            with self.assertRaisesRegex(ValueError, "Imported"):
                export_imported_bundle_preview(project, outside)

    def test_main_data_filters_preview_to_referenced_renderer_meshes(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project = create_mod_project(Path(raw_tmp) / "project")
            bundle = project.root / "Imported" / "sample.unity3d"
            bundle.write_bytes(b"bundle")

            included_mesh = _FakeReader("Mesh", 42, _FakeMeshData())
            excluded_data = _FakeMeshData()
            excluded_data.m_Name = "Other Mesh"
            excluded_mesh = _FakeReader("Mesh", 43, excluded_data)
            renderer = _FakeReader(
                "SkinnedMeshRenderer",
                52,
                types.SimpleNamespace(m_Mesh=_FakePointer(included_mesh)),
            )
            child_game = _FakeReader(
                "GameObject",
                62,
                types.SimpleNamespace(
                    m_Name="Renderer Node",
                    m_Component=[
                        types.SimpleNamespace(component=_FakePointer(renderer))
                    ],
                ),
            )
            child_transform = _FakeReader(
                "Transform",
                72,
                types.SimpleNamespace(
                    m_GameObject=_FakePointer(child_game), m_Children=[]
                ),
            )
            root_transform_data = types.SimpleNamespace(
                m_Children=[_FakePointer(child_transform)]
            )
            root_transform = _FakeReader("Transform", 71, root_transform_data)
            root_game_data = types.SimpleNamespace(
                m_Name="p_example",
                m_Component=[
                    types.SimpleNamespace(component=_FakePointer(root_transform))
                ],
            )
            root_game = _FakeReader("GameObject", 61, root_game_data)
            root_transform_data.m_GameObject = _FakePointer(root_game)
            fake_unitypy = types.SimpleNamespace(
                load=lambda _raw: types.SimpleNamespace(
                    objects=[
                        root_game,
                        root_transform,
                        child_game,
                        child_transform,
                        renderer,
                        included_mesh,
                        excluded_mesh,
                    ]
                )
            )
            with patch.dict(sys.modules, {"UnityPy": fake_unitypy}):
                result = export_imported_bundle_preview(
                    project, bundle, root_name="p_example"
                )

            self.assertTrue(result.ok)
            self.assertEqual(result.renderer_count, 1)
            self.assertEqual(result.mesh_count, 1)
            self.assertEqual(result.exported_count, 1)
            self.assertIn("Preview_Mesh", Path(result.obj_paths[0]).name)


if __name__ == "__main__":
    unittest.main()
