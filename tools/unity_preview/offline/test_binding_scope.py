"""Regression coverage for large bundles, without a game install."""
from types import SimpleNamespace as Data
import unittest
from unittest.mock import patch

import bindings


def link(path, kind, value=None, file=0):
    return Data(path_id=path, file_id=file, type=Data(name=kind), read=lambda: value,
                assetsfile=Data(name="CAB-A"))


def scene():
    root=link(40,"Transform",Data(m_Father=link(0,"Transform")))
    child=link(41,"Transform",Data(m_Father=link(40,"Transform")))
    other=link(42,"Transform",Data(m_Father=link(43,"Transform")))
    prefab=link(1,"GameObject",Data(m_Component=[Data(component=root)]))
    foreign=link(2,"GameObject",Data(m_Component=[Data(component=link(40,"Transform",file=1))]))
    return Data(container={"pack/abc.prefab":prefab,"pack/other.prefab":foreign}),{40:root,41:child,42:other}


class ScopeTest(unittest.TestCase):
    def test_selection_is_exact_and_local(self):
        bundle,objects=scene()
        selected=bindings.selected_transforms(bundle,["AbC"])
        self.assertEqual(selected,{("CAB-A",40)})
        self.assertTrue(bindings.in_prefab("CAB-A",objects,objects[41],selected))
        self.assertFalse(bindings.in_prefab("CAB-B",objects,objects[41],selected))
        self.assertFalse(bindings.in_prefab("CAB-A",objects,objects[42],selected))
        for wrong in (["ab"],["other"],None,["abc"]*513):
            self.assertEqual(bindings.selected_transforms(bundle,wrong),set())

    def test_existing_bundles_are_unchanged(self):
        bundle,_=scene()
        with patch.object(bindings.UnityPy,"load",return_value=bundle), patch.object(bindings,"collect_roots",return_value=[1]) as collect:
            self.assertEqual(bindings.read_roots(b"UnityFS\0",["abc"]),[1])
            collect.assert_called_once_with(bundle)

    def test_filtered_retry_keeps_budget_and_does_not_guess(self):
        bundle,_=scene()
        with patch.object(bindings.UnityPy,"load",return_value=bundle), patch.object(bindings,"collect_roots",side_effect=bindings.RootLimit) as collect:
            with self.assertRaises(bindings.RootLimit):bindings.read_roots(b"UnityFS\0",["abc"])
            self.assertEqual(collect.call_count,2)
            collect.assert_called_with(bundle,{("CAB-A",40)})
            with self.assertRaises(bindings.RootLimit):bindings.read_roots(b"UnityFS\0",["missing"])
            self.assertEqual(collect.call_count,3)


if __name__=="__main__":
    unittest.main()
