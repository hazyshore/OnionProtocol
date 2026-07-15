from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.koi_mod_studio import (
    CURRENT_PROJECT_SCHEMA,
    create_mod_project,
    load_mod_project,
)


class ModStudioProjectV4Tests(unittest.TestCase):
    def test_new_template_project_uses_template_first_step(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(
                Path(raw) / "project", workflow_mode="template_retarget"
            )
            self.assertEqual(project.schema_version, 5)
            self.assertEqual(project.workflow.mode, "template_retarget")
            self.assertEqual(project.workflow.current_step, "template_source")

    def test_v3_migration_keeps_existing_mode_and_unknown_fields(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "project"
            project = create_mod_project(root, workflow_mode="rebuild_imported")
            payload = project.to_dict()
            payload["schema_version"] = 3
            payload.pop("template_source", None)
            payload.pop("template_targets", None)
            payload["future_extension"] = {"kept": True}
            project.metadata_path.write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8"
            )
            loaded = load_mod_project(root)
            self.assertEqual(loaded.schema_version, CURRENT_PROJECT_SCHEMA)
            self.assertEqual(loaded.workflow.mode, "rebuild_imported")
            self.assertEqual(loaded.unknown_fields["future_extension"], {"kept": True})
            self.assertTrue(any((root / ".backups").glob("project-*.json")))


if __name__ == "__main__":
    unittest.main()
