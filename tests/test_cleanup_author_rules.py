from __future__ import annotations

import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.koi_loader.author_rules import match_author, parse_author_rules
from core.koi_loader.resource_cleanup import CleanupOptions, scan_cleanup, execute_cleanup, cleanup_plan_from_manifest


@pytest.mark.parametrize(("filename", "expected"), [
    ("[Yimeng]百合园圣娅（泳装） (5).png", "一萌"),
    ("[Numb]ChenXing-Full Bloom 2.png", "Numb"),
    ("【NUMB】card.png", "Numb"),
    ("card (Numb).png", "Numb"),
    ("card（ Numb ）.png", "Numb"),
    ("Decopong_配布_妹ねこ_佐藤妹子_ヤニねこ_card_149302915_p13.png", "Decopong"),
    ("card_AdmiraL_01.png", "AdmiraL"),
    ("Numb/pack/card.png", "Numb"),
    ("folder_(Yimeng)/texture/eye.png", "一萌"),
    ("[KK][card][2026.05.31]角色（泳装） (5).png", ""),
    ("Number_card.png", ""),
    ("RandomDecopong_card.png", ""),
    ("card_admiralty.png", ""),
])
def test_known_author_matching(filename, expected):
    rules = "一萌 | Yimeng\nNumb\nDecopong\nAdmiraL"
    author, _ = match_author(Path(filename), rules)
    assert author == expected


def test_conflicts_and_manifest_precedence():
    rules = "一萌 | Yimeng\nNumb"
    assert match_author(Path("[Numb][Yimeng].png"), rules) == ("", "conflict")
    assert match_author(Path("Yimeng/[Numb].png"), rules) == ("Numb", "filename")
    assert match_author(Path("[Numb].zipmod"), rules, manifest_author="Yimeng") == ("一萌", "manifest")
    assert match_author(Path("[Numb].zipmod"), rules, manifest_author="Actual Mod Author") == ("Actual Mod Author", "manifest")
    assert match_author(Path("card.png"), "") == ("", "")


@pytest.mark.parametrize("rules", ["A | same\nB | SAME", "../outside | A", "NUL", "A |", "| A"])
def test_invalid_rules(rules):
    with pytest.raises(ValueError):
        parse_author_rules(rules)


def test_legacy_options_and_exclusive_modes():
    assert CleanupOptions(source_root="source", preserve_top_level_folders=True).normalized().author_grouping == "preserve"
    for mode in ("none", "rules"):
        options = CleanupOptions(source_root="source", preserve_top_level_folders=True, author_grouping=mode).normalized()
        assert options.author_grouping == mode
        assert not options.preserve_top_level_folders


def test_author_card_targets_and_unmatched_files(tmp_path, monkeypatch):
    import core.koi_loader.resource_cleanup as cleanup
    source = tmp_path / "downloads"
    source.mkdir()
    names = ["[Yimeng]card.png", "[Numb]card.png", "Decopong_card.png", "[KK]unknown.png", "[Numb][Yimeng].png"]
    for name in names:
        (source / name).write_bytes(b"card")
    monkeypatch.setattr(cleanup, "detect_card", lambda *args, **kwargs: SimpleNamespace(
        is_card=True, card_type="kk_character", character_name="Character"))
    plan = scan_cleanup(CleanupOptions(source_root=str(source), author_grouping="rules", split_scene_timeline=False))
    entries = {Path(entry.source).name: entry for entry in plan.entries}
    for name, group in zip(names, ["Yimeng", "Numb", "Decopong", "", ""]):
        assert entries[name].source_group == group
        assert entries[name].target == (Path(group) / "KK" / "角色卡" / name).as_posix()


def test_grouping_execution_and_manifest_recovery(tmp_path):
    source = tmp_path / "downloads"
    source.mkdir()
    # Equal bytes must survive in each author's independent output group.
    for name in ("[Yimeng]eye.png", "[Numb]eye.png", "eye.png"):
        (source / name).write_bytes(b"texture")
    nested = source / "Numb"
    nested.mkdir()
    (nested / "body_overlay.png").write_bytes(b"other texture")
    mod = source / "[Numb]mod.zipmod"
    with zipfile.ZipFile(mod, "w") as archive:
        archive.writestr("manifest.xml", "<manifest><guid>test.mod</guid><author>Yimeng</author><version>1</version></manifest>")
        archive.writestr("abdata/test", b"mod")
    options = CleanupOptions(source_root=str(source), author_grouping="rules", author_rules="一萌 | Yimeng\nNumb")
    plan = scan_cleanup(options)
    by_name = {Path(entry.source).name: entry for entry in plan.entries}
    assert by_name[mod.name].target == "一萌/Mod/[Numb]mod.zipmod"
    assert by_name["body_overlay.png"].target == "Numb/贴图/body_overlay.png"
    result = execute_cleanup(plan)
    assert result.errors == 0
    assert all((Path(result.output_root) / entry.target).is_file() for entry in plan.entries)
    assert len({entry.target for entry in plan.entries}) == 5
    assert all(Path(entry.source).is_file() for entry in plan.entries)
    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["plan"]["options"]["author_rules"] == options.author_rules
    restored = cleanup_plan_from_manifest(result.manifest_path)
    assert restored.options.author_grouping == "rules"
    assert restored.options.author_rules == options.author_rules
    missing = Path(result.output_root) / by_name[mod.name].target
    missing.unlink()
    resumed = cleanup_plan_from_manifest(result.manifest_path)
    assert len(resumed.entries) == 1
    assert resumed.entries[0].source_group == "一萌"
    assert resumed.entries[0].target == "一萌/Mod/[Numb]mod.zipmod"
    assert execute_cleanup(resumed).errors == 0
    assert missing.is_file()
