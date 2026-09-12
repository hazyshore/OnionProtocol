import tempfile
import unittest
from pathlib import Path

from core.koi_loader.scene_timeline import SceneTimelineInfo
from core.koi_loader.timeline_organizer import (
    TimelineRenameOptions,
    apply_timeline_rename_plan,
    build_timeline_rename_plan,
    load_timeline_rename_manifest,
    render_timeline_filename,
    undo_timeline_rename_manifest,
)


def animation(*, duration=8.05, known=True, sfx=False):
    return SceneTimelineInfo(
        classification="animation",
        timeline_present=True,
        duration_seconds=duration,
        duration_known=known,
        sfx_detected=sfx,
    )


class TimelineOrganizerTests(unittest.TestCase):
    def test_updates_compatible_name_and_preserves_metadata(self):
        options = TimelineRenameOptions(tags=["favorite"])
        name = render_timeline_filename(
            Path("D:/cards/[作者] Scene (dynamic;0m03) [SFX][old].png"),
            animation(sfx=False),
            options,
        )
        self.assertEqual(name, "[作者] Scene (0m08) [SFX][favorite][old].png")

    def test_custom_author_replace_tags_and_missing_duration(self):
        options = TimelineRenameOptions(
            author_mode="custom",
            author="新作者",
            tag_mode="replace",
            tags=["动画"],
        )
        name = render_timeline_filename(Path("Scene.png"), animation(known=False), options)
        self.assertEqual(name, "[新作者] Scene (animation) [动画].png")

    def test_rejects_unknown_invalid_and_overlong_names(self):
        with self.assertRaises(ValueError):
            render_timeline_filename(Path("Scene.png"), SceneTimelineInfo(classification="unknown"), TimelineRenameOptions())
        with self.assertRaises(ValueError):
            render_timeline_filename(Path("Scene.png"), animation(), TimelineRenameOptions(author_mode="custom", author="bad/name"))
        with self.assertRaises(ValueError):
            render_timeline_filename(Path(("x" * 235) + ".png"), animation(), TimelineRenameOptions())

    def test_plan_is_idempotent_and_skips_existing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "Scene.png"
            source.write_bytes(b"scene")
            target = root / "Scene (0m08).png"
            target.write_bytes(b"other")
            plan = build_timeline_rename_plan([(source, animation())], root=root)
            self.assertEqual(plan.entries[0].status, "skipped")
            target.unlink()
            source.rename(root / "Scene (0m08).png")
            source = root / "Scene (0m08).png"
            plan = build_timeline_rename_plan([(source, animation())], root=root)
            self.assertEqual(plan.entries[0].reason, "unchanged")

    def test_apply_and_undo_use_hash_verified_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "Scene.png"
            source.write_bytes(b"scene-content")
            plan = build_timeline_rename_plan([(source, animation(sfx=True))], root=root)
            applied = apply_timeline_rename_plan(plan)
            self.assertEqual(len(applied.completed), 1)
            target = Path(applied.completed[0]["target"])
            self.assertTrue(target.is_file())
            self.assertFalse(source.exists())
            manifest = load_timeline_rename_manifest(applied.manifest_path)
            self.assertEqual(manifest.status, "applied")
            undone = undo_timeline_rename_manifest(applied.manifest_path)
            self.assertEqual(len(undone.completed), 1)
            self.assertTrue(source.is_file())
            self.assertFalse(target.exists())

    def test_modified_file_is_not_undone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "Scene.png"
            source.write_bytes(b"before")
            plan = build_timeline_rename_plan([(source, animation())], root=root)
            applied = apply_timeline_rename_plan(plan)
            target = Path(applied.completed[0]["target"])
            target.write_bytes(b"after")
            undone = undo_timeline_rename_manifest(applied.manifest_path)
            self.assertFalse(undone.completed)
            self.assertEqual(len(undone.skipped), 1)
            self.assertTrue(target.exists())

    def test_cancel_rolls_back_staged_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "Scene.png"
            source.write_bytes(b"content")
            plan = build_timeline_rename_plan([(source, animation())], root=root)
            calls = 0

            def canceled():
                nonlocal calls
                calls += 1
                return calls > 1

            result = apply_timeline_rename_plan(plan, cancel_check=canceled)
            self.assertTrue(result.canceled)
            self.assertTrue(result.rolled_back)
            self.assertTrue(source.is_file())


if __name__ == "__main__":
    unittest.main()
