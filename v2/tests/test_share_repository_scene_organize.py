from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import ui.pages.koi_share_organize_utils as organize_utils
from core.koi_loader.share_package import _organized_card_subdir
from core.koi_loader.scene_timeline import SceneTimelineInfo


@pytest.mark.parametrize(
    ("timeline_present", "expected"),
    [(False, "场景卡/静态"), (True, "场景卡/动态")],
)
def test_repository_scan_groups_scene_cards_by_timeline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    timeline_present: bool,
    expected: str,
) -> None:
    scene = tmp_path / "scene.png"
    scene.write_bytes(b"\x89PNG\r\n\x1a\nscene")
    monkeypatch.setattr(
        organize_utils,
        "_detect_card_info",
        lambda _path: SimpleNamespace(
            is_card=True,
            card_type="scene",
            character_name="Scene",
            scene_author="Author",
        ),
    )
    monkeypatch.setattr(
        organize_utils,
        "inspect_scene_timeline",
        lambda _path: SceneTimelineInfo(
            classification="dynamic" if timeline_present else "static",
            timeline_present=timeline_present,
        ),
    )

    row = organize_utils.classify_mixed_file(scene, tmp_path, str(tmp_path / "out"), "centralized")

    assert row is not None
    assert row["target_subdir"] == expected
    assert row["scene_timeline_present"] is timeline_present
    assert row["scene_timeline_classification"] == ("dynamic" if timeline_present else "static")


def test_grouped_repository_layout_also_uses_scene_timeline_folder() -> None:
    target, _action, subdir = organize_utils.mixed_target_label(
        "card",
        "D:/output",
        "grouped",
        "Scene Name",
        "scene",
        "Author",
        True,
    )
    assert subdir == "场景卡/动态"
    assert target.endswith(str(Path("场景卡") / "动态"))


def test_repository_scan_detects_dynamic_pose_without_timeline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = tmp_path / "dynamic pose.png"
    scene.write_bytes(b"\x89PNG\r\n\x1a\nscene")
    monkeypatch.setattr(
        organize_utils,
        "_detect_card_info",
        lambda _path: SimpleNamespace(
            is_card=True, card_type="scene", character_name="Scene", scene_author="Author",
        ),
    )
    monkeypatch.setattr(
        organize_utils,
        "inspect_scene_timeline",
        lambda _path: SceneTimelineInfo(classification="static", timeline_present=False),
    )
    monkeypatch.setattr(
        organize_utils,
        "inspect_scene_auto_motion",
        lambda _path: SimpleNamespace(present=True),
    )

    row = organize_utils.classify_mixed_file(
        scene, tmp_path, str(tmp_path / "out"), "centralized"
    )

    assert row is not None
    assert row["target_subdir"] == "场景卡/动态姿势"
    assert row["scene_timeline_classification"] == "dynamic_pose"


def test_repository_package_path_uses_timeline_metadata() -> None:
    assert _organized_card_subdir(
        {
            "file_type": "scene",
            "organize_scene_by_timeline": True,
            "scene_timeline_present": False,
            "scene_author": "Author",
        }
    ) == "场景卡/静态"
    assert _organized_card_subdir(
        {
            "file_type": "scene",
            "organize_scene_by_timeline": True,
            "scene_timeline_present": True,
            "scene_author": "Author",
        }
    ) == "场景卡/动态"
    assert _organized_card_subdir(
        {
            "file_type": "scene",
            "organize_scene_by_timeline": True,
            "scene_timeline_present": False,
            "scene_timeline_classification": "dynamic_pose",
        }
    ) == "场景卡/动态姿势"


def test_repository_layout_supports_dynamic_pose_folder() -> None:
    target, _action, subdir = organize_utils.mixed_target_label(
        "card",
        "D:/output",
        "centralized",
        "Scene Name",
        "scene",
        "Author",
        False,
        "dynamic_pose",
    )

    assert subdir == "场景卡/动态姿势"
    assert target.endswith(str(Path("场景卡") / "动态姿势"))
