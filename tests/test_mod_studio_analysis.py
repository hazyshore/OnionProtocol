import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from core.koi_mod_studio import analyze_imported_bundle, create_mod_project


class _Pointer:
    def __init__(self, path_id: int, file_id: int = 0):
        self.path_id = path_id
        self.file_id = file_id


class _Object:
    def __init__(self, type_name: str, path_id: int, data):
        self.type = types.SimpleNamespace(name=type_name)
        self.path_id = path_id
        self._data = data

    def read(self):
        return self._data


class ModStudioAnalysisTests(unittest.TestCase):
    def test_resource_graph_contains_hierarchy_references_and_dependencies(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project = create_mod_project(Path(raw_tmp) / "project")
            bundle = project.root / "Imported" / "abdata" / "item.unity3d"
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"bundle")
            root_go = _Object(
                "GameObject",
                1,
                types.SimpleNamespace(
                    m_Name="p_item",
                    m_Component=[types.SimpleNamespace(component=_Pointer(2))],
                ),
            )
            root_transform = _Object(
                "Transform",
                2,
                types.SimpleNamespace(
                    m_GameObject=_Pointer(1),
                    m_Father=_Pointer(0),
                    m_Children=[_Pointer(4)],
                ),
            )
            child_go = _Object(
                "GameObject",
                3,
                types.SimpleNamespace(
                    m_Name="Body",
                    m_Component=[
                        types.SimpleNamespace(component=_Pointer(4)),
                        types.SimpleNamespace(component=_Pointer(5)),
                    ],
                ),
            )
            child_transform = _Object(
                "Transform",
                4,
                types.SimpleNamespace(
                    m_GameObject=_Pointer(3),
                    m_Father=_Pointer(2),
                    m_Children=[],
                ),
            )
            renderer = _Object(
                "SkinnedMeshRenderer",
                5,
                types.SimpleNamespace(
                    m_GameObject=_Pointer(3),
                    m_Mesh=_Pointer(6),
                    m_Materials=[_Pointer(7)],
                    m_Bones=[_Pointer(2)],
                    m_RootBone=_Pointer(2),
                ),
            )
            mesh = _Object(
                "Mesh",
                6,
                types.SimpleNamespace(
                    m_Name="BodyMesh", m_VertexCount=3, m_SubMeshes=[object()]
                ),
            )
            material = _Object(
                "Material",
                7,
                types.SimpleNamespace(
                    m_Name="BodyMat",
                    m_Shader=_Pointer(88, file_id=1),
                    m_SavedProperties=types.SimpleNamespace(m_TexEnvs=[]),
                ),
            )
            environment_file = types.SimpleNamespace(
                version_engine="5.6.2f1",
                externals=[types.SimpleNamespace(path="shared/shaders.assets")],
            )
            environment = types.SimpleNamespace(
                files={"main": environment_file},
                objects=[
                    root_go,
                    root_transform,
                    child_go,
                    child_transform,
                    renderer,
                    mesh,
                    material,
                ],
            )
            fake_unitypy = types.SimpleNamespace(load=lambda _raw: environment)

            with patch.dict(sys.modules, {"UnityPy": fake_unitypy}):
                result = analyze_imported_bundle(project, "abdata/item.unity3d")

            self.assertTrue(result.ok)
            self.assertEqual(result.unity_versions, ["5.6.2f1"])
            self.assertEqual(result.dependencies, ["shared/shaders.assets"])
            self.assertEqual(result.top_level_assets, [1])
            records = {item.path_id: item for item in result.objects}
            self.assertEqual(records[3].hierarchy_path, "p_item/Body")
            self.assertEqual(records[5].hierarchy_path, "p_item/Body")
            self.assertIn(6, records[5].references)
            self.assertIn(5, records[6].referenced_by)
            self.assertIn("shared/shaders.assets:88", result.unresolved_references)

            cached = analyze_imported_bundle(project, "abdata/item.unity3d")
            self.assertTrue(cached.cached)


if __name__ == "__main__":
    unittest.main()
