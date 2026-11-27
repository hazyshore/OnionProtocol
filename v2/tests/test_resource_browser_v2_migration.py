import unittest
from pathlib import Path

from ui.resource_browser_v2.browser.action_host import ResourceBrowserActionHost
from ui.resource_browser_v2.shared import selected_card_paths


class _Browser:
    def _selected_action_paths(self):
        return ["D:/Cards/A.png", "d:/cards/a.png", "D:/Cards/B.png"]


class _Table:
    def selectionModel(self):
        raise AssertionError("hidden table selection must not be consulted")


class _Owner:
    pass


class ResourceBrowserV2MigrationTests(unittest.TestCase):
    def test_action_host_dispatches_to_v2_operations(self):
        host = ResourceBrowserActionHost(_Owner())

        callback = host._callback_for_name("import_selected_cards_to_game")

        self.assertEqual(callback.__module__, "ui.resource_browser_v2.operations.import_share")

    def test_selection_provider_ignores_hidden_table(self):
        owner = _Owner()
        owner.koi_manage_embedded_resource_browser = _Browser()
        owner.koi_manage_table = _Table()

        self.assertEqual(selected_card_paths(owner), ["D:/Cards/A.png", "D:/Cards/B.png"])

    def test_v2_runtime_does_not_import_old_manage_forwarders(self):
        root = Path(__file__).resolve().parents[1]
        v2_root = root / "ui" / "resource_browser_v2"
        forbidden = "ui.pages." + "koi_card_manage_"
        offenders = []
        for path in v2_root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if forbidden in text:
                offenders.append(str(path.relative_to(root)).replace("\\", "/"))

        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
