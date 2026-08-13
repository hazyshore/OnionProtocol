from __future__ import annotations

import base64
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import core.koi_loader.resource_cleanup as cleanup_module
from app.i18n import configure_i18n, current_locale, tr_for_locale
from core.koi_loader.resource_cleanup import (
    CleanupEntry,
    CleanupOptions,
    cleanup_plan_from_manifest,
    execute_cleanup,
    scan_cleanup,
    validate_cleanup_paths,
)


def _options(root: Path, **kwargs) -> CleanupOptions:
    values = dict(
        source_root=str(root),
        output_root=str(root.parent / "out"),
    )
    values.update(kwargs)
    return CleanupOptions(**values)


def _zipmod(path: Path, *, guid: str = "com.test.mod", author: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    xml = f"<manifest><guid>{guid}</guid><name>Test Mod</name><author>{author}</author><version>1</version></manifest>"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.xml", xml)
        archive.writestr("abdata/test.bytes", b"mod")


def test_cleanup_output_path_boundaries(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()

    assert validate_cleanup_paths(_options(source, output_root=str(source)))
    assert validate_cleanup_paths(_options(source, output_root=str(source / "nested")))
    assert not validate_cleanup_paths(
        _options(source, output_root=str(tmp_path))
    )


def test_default_output_uses_source_folder_name(tmp_path: Path) -> None:
    source = tmp_path / "Downloads"
    source.mkdir()

    output = Path(CleanupOptions(source_root=str(source)).normalized().output_root)

    assert output.parent == tmp_path
    assert output.name.startswith("Downloads_整理_")
    assert "OnionProtocol_整理_" not in output.name


def test_cleanup_safe_default_options() -> None:
    options = CleanupOptions(source_root="Downloads")

    assert options.recursive is True
    assert options.normalize_mods is False
    assert options.split_generations is True
    assert options.remove_invalid_layers is True
    assert options.flatten_generations is False
    assert options.clean_garbage is False
    assert options.strict_duplicate_check is True


def test_cleanup_path_errors_are_translated_for_all_locales(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    keys = (
        "share.cleanup.output_inside_source",
        "share.cleanup.index_source_label",
    )
    for locale in ("zh-CN", "zh-TW", "en-US", "ja-JP", "ko-KR", "ru-RU"):
        for key in keys:
            value = tr_for_locale(locale, key)
            assert value and not value.startswith("[["), (locale, key, value)

    assert "大幅增加整理时间" in tr_for_locale("zh-CN", "share.cleanup.tip.normalize_mods")
    assert "significantly increase cleanup time" in tr_for_locale("en-US", "share.cleanup.tip.normalize_mods")

    previous_locale = current_locale()
    try:
        configure_i18n("zh-CN")
        output_error = validate_cleanup_paths(
            _options(source, output_root=str(source / "nested"))
        )
        assert output_error == tr_for_locale(
            "zh-CN", "share.cleanup.output_inside_source"
        )
    finally:
        configure_i18n(previous_locale)


def test_scan_classifies_files_and_preserves_relative_path(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "nested").mkdir(parents=True)
    (source / "nested" / "texture_skin.png").write_bytes(b"texture")
    (source / "notes.txt").write_text("hello", encoding="utf-8")
    plan = scan_cleanup(_options(source))
    categories = {entry.category for entry in plan.entries}
    assert "贴图" in categories
    assert any(entry.relative_source == "nested/texture_skin.png" for entry in plan.entries)
    assert "其他文件" in categories


def test_character_cards_are_flat_in_output(tmp_path: Path) -> None:
    entry = CleanupEntry(
        source=str(tmp_path / "Some Character.png"),
        relative_source="Some Character.png",
        kind="card",
        game="kk",
        category="角色卡",
        name="Some Character",
    )
    assert cleanup_module._target_relative(entry) == "KK/角色卡/Some Character.png"


def test_scene_cards_are_grouped_by_timeline_mode_not_author(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII="
    )
    (source / "[Author A] static.png").write_bytes(png)
    timeline = b'KStudio timeline\x01sceneInfo\xd8<root name="Timeline" duration="8"><interpolable guideObjectPath="/character/body"><keyframe/><keyframe/></interpolable></root>'
    (source / "[Author B] dynamic.png").write_bytes(png + timeline)

    def fake_detect(path, **_kwargs):
        return SimpleNamespace(
            is_card=True,
            card_type="kk_scene",
            character_name="",
            scene_author="Scene Author",
            author="",
        )

    monkeypatch.setattr(cleanup_module, "detect_card", fake_detect)
    plan = scan_cleanup(_options(source))
    static = next(item for item in plan.entries if item.source.endswith("static.png"))
    dynamic = next(item for item in plan.entries if item.source.endswith("dynamic.png"))

    assert static.target == "场景卡/静态/[Author A] static.png"
    assert dynamic.target == "场景卡/动态/[Author B] dynamic.png"
    assert static.scene_timeline_present is False
    assert dynamic.scene_timeline_present is True
    assert dynamic.scene_timeline_classification == "dynamic"
    assert "/Scene Author/" not in dynamic.target


def test_short_ks_keyword_does_not_match_inside_unrelated_words() -> None:
    generation, marker = cleanup_module._generation_for_path(
        Path("assets/tasks/latest.json"), ("kk", "koikatu"), ("kks", "sunshine", "ks")
    )
    assert (generation, marker) == ("unknown", "")


def test_program_files_are_ignored_and_other_files_are_grouped(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "installer.exe").write_bytes(b"program")
    (source / "archive.rar").write_bytes(b"archive")
    (source / "manual.pdf").write_bytes(b"document")
    (source / "latest-alpha.json").write_text('{"version": 1}', encoding="utf-8")
    with zipfile.ZipFile(source / "ordinary.zip", "w") as archive_file:
        archive_file.writestr("readme.txt", "ordinary archive")
    plan = scan_cleanup(_options(source))
    assert "installer.exe" in plan.skipped_paths
    archive = next(item for item in plan.entries if item.source.endswith("archive.rar"))
    manual = next(item for item in plan.entries if item.source.endswith("manual.pdf"))
    metadata = next(item for item in plan.entries if item.source.endswith("latest-alpha.json"))
    ordinary_zip = next(item for item in plan.entries if item.source.endswith("ordinary.zip"))
    assert archive.target.startswith("其他文件/压缩包/")
    assert manual.target.startswith("其他文件/文档/")
    assert metadata.category == "其他文件"
    assert metadata.target.startswith("其他文件/文档/")
    assert ordinary_zip.category == "其他文件"
    assert ordinary_zip.target.startswith("其他文件/压缩包/")


def test_unknown_generic_resources_are_shared_and_preview_images_stay_together(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "Package" / "5 PREVIEW").mkdir(parents=True)
    (source / "Package" / "Overlays").mkdir(parents=True)
    (source / "Package" / "5 PREVIEW" / "render.png").write_bytes(b"png")
    (source / "Package" / "5 PREVIEW" / "render.jpg").write_bytes(b"jpg")
    (source / "Package" / "Overlays" / "face.png").write_bytes(b"texture")
    (source / "Package" / "heels.txt").write_text("heel", encoding="utf-8")
    plan = scan_cleanup(_options(source))
    preview_png = next(item for item in plan.entries if item.source.endswith("render.png"))
    preview_jpg = next(item for item in plan.entries if item.source.endswith("render.jpg"))
    texture = next(item for item in plan.entries if item.source.endswith("face.png"))
    highheel = next(item for item in plan.entries if item.source.endswith("heels.txt"))
    assert preview_png.target.startswith("其他文件/图片/")
    assert preview_jpg.target.startswith("其他文件/图片/")
    assert texture.target == "贴图/Package/Overlays/face.png"
    assert highheel.target == "高跟/Package/heels.txt"
    assert not texture.error
    assert not highheel.error


def test_missing_mod_version_is_warning_not_review_block(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    with zipfile.ZipFile(source / "no-version.zipmod", "w") as archive:
        archive.writestr("manifest.xml", "<manifest><guid>com.test.mod</guid><name>Test Mod</name></manifest>")
        archive.writestr("abdata/test.bytes", b"mod")
    entry = next(item for item in scan_cleanup(_options(source)).entries if item.kind == "mod")
    assert entry.status == "pending"
    assert entry.reason.endswith("manifest:version_missing")
    assert not entry.error


def test_archive_with_nested_zipmod_is_marked_for_followup(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    with zipfile.ZipFile(source / "bundle.zip", "w") as archive:
        archive.writestr("package/mod.zipmod", b"not a standalone manifest")
    entry = next(item for item in scan_cleanup(_options(source)).entries)
    assert entry.reason == "archive:nested_zipmod"
    assert entry.target.startswith("其他文件/压缩包/")


def test_strict_duplicate_check_skips_same_hash_with_different_names(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "first.bin").write_bytes(b"same content")
    (source / "second.bin").write_bytes(b"same content")
    plan = scan_cleanup(_options(source))
    result = execute_cleanup(plan)
    assert result.copied == 1
    assert result.skipped == 1
    assert any("duplicate_hash:" in entry.reason for entry in plan.entries if entry.status == "skipped")
    assert cleanup_plan_from_manifest(result.manifest_path).entries == []


def test_other_files_have_program_and_media_buckets(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "tool.py").write_text("print('ok')", encoding="utf-8")
    (source / "clip.mp4").write_bytes(b"video")
    plan = scan_cleanup(_options(source))
    program = next(item for item in plan.entries if item.source.endswith("tool.py"))
    media = next(item for item in plan.entries if item.source.endswith("clip.mp4"))
    assert program.target.startswith("其他文件/程序与源码/")
    assert media.target.startswith("其他文件/媒体/")


def test_author_package_context_classifies_texture_preview_and_highheel(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "1" / "2 KKS CARD").mkdir(parents=True)
    (source / "5 PREVIEW").mkdir()
    (source / "6 BepInEx_config_Stiletto_Heels").mkdir()
    (source / "1" / "2 KKS CARD" / "body_overlay.png").write_bytes(b"not a card")
    (source / "5 PREVIEW" / "CharaStudio-Render.jpg").write_bytes(b"preview")
    (source / "6 BepInEx_config_Stiletto_Heels" / "[Alice]_shoes.txt").write_text("heel", encoding="utf-8")

    plan = scan_cleanup(_options(source))
    texture = next(item for item in plan.entries if item.source.endswith("body_overlay.png"))
    preview = next(item for item in plan.entries if item.source.endswith("CharaStudio-Render.jpg"))
    highheel = next(item for item in plan.entries if item.source.endswith("[Alice]_shoes.txt"))
    assert (texture.category, texture.game, texture.generation) == ("贴图", "kks", "gen2")
    assert texture.target.startswith("KKS/贴图/gen2/")
    assert preview.kind == "preview"
    assert preview.target.startswith("其他文件/图片/")
    assert highheel.category == "高跟"
    assert highheel.author == "Alice"
    assert "BepInEx_config_Stiletto_Heels" in highheel.context


def test_zipmod_normalization_and_author_fallback(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    _zipmod(source / "KKS [Alice].zipmod", author="")
    plan = scan_cleanup(_options(source, normalize_mods=True))
    entry = next(item for item in plan.entries if item.kind == "mod")
    assert entry.author == "Alice"
    result = execute_cleanup(plan)
    target = Path(result.output_root) / entry.target
    assert target.suffix == ".zipmod"
    assert target.is_file()
    assert target.read_bytes() == (source / "KKS [Alice].zipmod").read_bytes()
    assert entry.game == ""
    assert entry.generation == "shared"
    assert entry.target.startswith("Mod/")
    assert entry.target.count("/") == 1
    assert result.normalized == 1
    assert result.mod_standardized == 1
    assert (Path(result.output_root) / "onion_cleanup_manifest.json").is_file()


def test_raw_mod_directory_is_packed(tmp_path: Path) -> None:
    source = tmp_path / "source"
    mod = source / "nested" / "RawMod"
    (mod / "abdata").mkdir(parents=True)
    (mod / "abdata" / "x.bytes").write_bytes(b"x")
    (mod / "manifest.xml").write_text(
        "<manifest><guid>com.raw.mod</guid><author>Bob</author><version>1</version></manifest>",
        encoding="utf-8",
    )
    plan = scan_cleanup(_options(source, normalize_mods=True))
    raw_entry = next(entry for entry in plan.entries if entry.kind == "mod_dir")
    assert raw_entry.target.startswith("Mod/")
    assert raw_entry.target.count("/") == 1
    result = execute_cleanup(plan)
    assert list(Path(result.output_root).rglob("*.zipmod"))
    assert result.mod_packed == 1


def test_same_hash_is_skipped_and_manifest_can_resume(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    item = source / "file.bin"
    item.write_bytes(b"same")
    plan = scan_cleanup(_options(source))
    first = execute_cleanup(plan)
    second_plan = cleanup_plan_from_manifest(first.manifest_path)
    assert second_plan.entries == []
    payload = json.loads(Path(first.manifest_path).read_text(encoding="utf-8"))
    assert payload["stage"] == "completed"


def test_legacy_manifest_backup_options_are_ignored(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    item = source / "file.bin"
    item.write_bytes(b"data")
    plan = scan_cleanup(_options(source))
    result = execute_cleanup(plan)
    payload = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    payload["plan"]["options"].update(
        {
            "backup_root": str(tmp_path / "legacy-backup"),
            "backup_enabled": True,
            "move_sources": True,
        }
    )
    payload["plan"]["entries"][0]["backup_mode"] = "hardlink"
    Path(result.manifest_path).write_text(json.dumps(payload), encoding="utf-8")

    restored = cleanup_plan_from_manifest(result.manifest_path)

    assert not hasattr(restored.options, "backup_enabled")
    assert not hasattr(restored.options, "move_sources")


def test_single_file_failure_does_not_abort_batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.bin").write_bytes(b"a")
    (source / "b.bin").write_bytes(b"b")
    plan = scan_cleanup(_options(source))
    import core.koi_loader.resource_cleanup as module

    original = module.shutil.copy2
    def fail_once(src, dst):
        if Path(src).name == "a.bin":
            raise OSError("injected")
        return original(src, dst)
    monkeypatch.setattr(module.shutil, "copy2", fail_once)
    result = execute_cleanup(plan)
    assert result.errors == 1
    assert any(entry.status == "copied" for entry in plan.entries)


def test_garbage_is_review_only_by_default(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "desktop.ini").write_bytes(b"junk")
    (source / "asset_KKS_KK.bin").write_bytes(b"data")
    plan = scan_cleanup(_options(source))
    garbage = next(item for item in plan.entries if item.reason == "garbage_name")
    assert garbage.status == "review"
    result = execute_cleanup(plan)
    assert result.awaiting_review == 1
    assert (source / "asset_KKS_KK.bin").is_file()


def test_different_content_gets_collision_suffix(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_text("one", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / "其他文件" / "文档").mkdir(parents=True)
    (out / "其他文件" / "文档" / "a.txt").write_text("two", encoding="utf-8")
    plan = scan_cleanup(_options(source, output_root=str(out)))
    result = execute_cleanup(plan)
    assert list((out / "其他文件" / "文档").glob("a_2.txt"))
    assert result.copied == 1
