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
from core.koi_loader.models import PngPayload
from core.koi_loader.png_reader import extend_png_payload_extra


@pytest.fixture(autouse=True)
def isolate_cleanup_records(tmp_path, monkeypatch):
    monkeypatch.setattr(cleanup_module, "cleanup_records_root", lambda: tmp_path / "task_records")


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


def test_records_stay_internal_and_output_directory_can_resume(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "asset.txt").write_text("resource", encoding="utf-8")
    plan = scan_cleanup(_options(source))
    records = cleanup_module.cleanup_records_root()
    assert not records.exists()  # Read-only scanning does not create history.
    result = execute_cleanup(plan)
    manifest = Path(result.manifest_path)
    assert manifest.is_relative_to(records)
    assert not list(Path(result.output_root).glob("onion_cleanup_*.json*"))
    assert cleanup_module.cleanup_manifest_path(result.output_root) == manifest
    assert cleanup_plan_from_manifest(result.output_root).entries == []
    target = Path(result.output_root) / plan.entries[0].target
    target.unlink()
    resumed = cleanup_plan_from_manifest(result.output_root)
    assert len(resumed.entries) == 1
    assert execute_cleanup(resumed).errors == 0
    assert target.read_text(encoding="utf-8") == "resource"


def test_legacy_output_records_remain_readable(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "asset.txt").write_text("resource", encoding="utf-8")
    result = execute_cleanup(scan_cleanup(_options(source)))
    internal = Path(result.manifest_path)
    legacy = Path(result.output_root) / internal.name
    internal.replace(legacy)
    assert cleanup_module.cleanup_manifest_path(result.output_root) == legacy
    assert cleanup_plan_from_manifest(legacy).entries == []
    assert cleanup_plan_from_manifest(result.output_root).entries == []


def test_record_initialization_failure_never_moves_sources(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    asset = source / "asset.txt"
    asset.write_text("resource", encoding="utf-8")
    blocked = tmp_path / "not_a_directory"
    blocked.write_bytes(b"blocked")
    monkeypatch.setattr(cleanup_module, "cleanup_records_root", lambda: blocked)
    plan = scan_cleanup(_options(source, move_source_files=True))
    with pytest.raises(OSError):
        execute_cleanup(plan)
    assert asset.read_text(encoding="utf-8") == "resource"
    assert not (Path(plan.options.output_root) / plan.entries[0].target).exists()


def test_record_locations_distinguish_equal_output_names(tmp_path):
    first = cleanup_module._cleanup_record_directory(tmp_path / "one" / "result")
    second = cleanup_module._cleanup_record_directory(tmp_path / "two" / "result")
    assert first != second
    assert first.parent == second.parent == cleanup_module.cleanup_records_root()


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


def test_selected_output_is_parent_of_timestamped_task_folder(tmp_path: Path) -> None:
    source = tmp_path / "Downloads"
    output_parent = tmp_path / "整理结果"
    source.mkdir()
    output_parent.mkdir()
    (source / "notes.txt").write_text("hello", encoding="utf-8")

    plan = scan_cleanup(CleanupOptions(
        source_root=str(source), output_parent=str(output_parent),
    ))
    output = Path(plan.options.output_root)
    result = execute_cleanup(plan)

    assert output.parent == output_parent
    assert output.name.startswith("Downloads_整理_")
    assert Path(plan.options.normalized().output_root) == output
    assert Path(result.output_root) == output
    assert (output / plan.entries[0].target).read_text(encoding="utf-8") == "hello"


def test_cleanup_safe_default_options() -> None:
    options = CleanupOptions(source_root="Downloads")

    assert options.recursive is True
    assert options.normalize_mods is False
    assert options.split_scene_timeline is True
    assert options.skip_unrelated_archives is True
    assert options.skip_unrelated_resources is False
    assert options.preserve_top_level_folders is False
    assert options.split_generations is True
    assert options.remove_invalid_layers is True
    assert options.flatten_generations is False
    assert options.clean_garbage is False
    assert options.strict_duplicate_check is True
    assert options.move_source_files is False


def test_cleanup_path_errors_are_translated_for_all_locales(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    keys = (
        "share.cleanup.output_inside_source",
        "share.cleanup.index_source_label",
        "share.cleanup.skip_unrelated_resources",
        "share.cleanup.tip.skip_unrelated_resources",
        "share.cleanup.preserve_top_level_folders",
        "share.cleanup.tip.preserve_top_level_folders",
        "share.cleanup.move_sources",
        "share.cleanup.tip.move_sources",
        "share.cleanup.move_confirm_title",
        "share.cleanup.move_confirm_text",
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

    original_detect_with_payload = cleanup_module.detect_card_and_payload

    def fake_detect_with_payload(path, **kwargs):
        _info, payload = original_detect_with_payload(path, **kwargs)
        return fake_detect(path), payload

    monkeypatch.setattr(cleanup_module, "detect_card_and_payload", fake_detect_with_payload)
    plan = scan_cleanup(_options(source))
    static = next(item for item in plan.entries if item.source.endswith("static.png"))
    dynamic = next(item for item in plan.entries if item.source.endswith("dynamic.png"))

    assert static.target == "场景卡/静态/[Author A] static.png"
    assert dynamic.target == "场景卡/动态/[Author B] dynamic.png"
    assert static.scene_timeline_present is False
    assert dynamic.scene_timeline_present is True
    assert dynamic.scene_timeline_classification == "dynamic"
    assert "/Scene Author/" not in dynamic.target


def test_scene_card_without_timeline_uses_dynamic_pose_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    scene = source / "auto motion.png"
    scene.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII="
    ))
    original_detect_with_payload = cleanup_module.detect_card_and_payload

    def fake_detect_with_payload(path, **kwargs):
        _info, payload = original_detect_with_payload(path, **kwargs)
        return SimpleNamespace(
            is_card=True, card_type="scene", character_name="", scene_author="", author="",
        ), payload

    monkeypatch.setattr(cleanup_module, "detect_card_and_payload", fake_detect_with_payload)
    monkeypatch.setattr(
        cleanup_module,
        "inspect_scene_auto_motion",
        lambda *_args, **_kwargs: SimpleNamespace(
            present=True, sources=["character_animation"], parse_error="",
        ),
    )

    entry = scan_cleanup(_options(source)).entries[0]

    assert entry.target == "场景卡/动态姿势/auto motion.png"
    assert entry.scene_timeline_present is False
    assert entry.scene_auto_motion_present is True
    assert entry.scene_timeline_classification == "dynamic_pose"


def test_scene_timeline_split_can_be_disabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    scene = source / "scene.png"
    scene.write_bytes(b"scene")

    monkeypatch.setattr(
        cleanup_module,
        "detect_card",
        lambda *_args, **_kwargs: SimpleNamespace(
            is_card=True,
            card_type="scene",
            character_name="",
            scene_author="Author",
            author="",
        ),
    )

    def fail_timeline(*_args, **_kwargs):
        raise AssertionError("Timeline inspection must be skipped")

    monkeypatch.setattr(cleanup_module, "inspect_scene_timeline_stream", fail_timeline)
    plan = scan_cleanup(_options(source, split_scene_timeline=False))
    entry = plan.entries[0]

    assert entry.target == "场景卡/scene.png"
    assert "scene_timeline:disabled" in entry.reason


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
    plan = scan_cleanup(_options(source, skip_unrelated_archives=False))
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


def test_plugin_binaries_and_configs_are_classified_separately(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "BepInEx" / "plugins").mkdir(parents=True)
    (source / "BepInEx" / "config").mkdir(parents=True)
    (source / "BepInEx" / "plugins" / "Example.Plugin.dll").write_bytes(b"dll")
    (source / "BepInEx" / "plugins" / "Example.Plugin.dll.disabled").write_bytes(b"disabled")
    (source / "BepInEx" / "config" / "Example.Plugin.cfg").write_text("enabled=true", encoding="utf-8")
    (source / "random.dll").write_bytes(b"not a plugin")

    plan = scan_cleanup(_options(source))

    plugin_entries = [entry for entry in plan.entries if entry.category == "插件"]
    assert {Path(entry.source).name for entry in plugin_entries} == {
        "Example.Plugin.dll", "Example.Plugin.dll.disabled", "Example.Plugin.cfg",
    }
    assert all(entry.target.startswith("插件/BepInEx/") for entry in plugin_entries)
    assert "random.dll" in plan.skipped_paths


def test_plugin_config_keeps_post_processing_category_when_named_as_ppe(tmp_path: Path) -> None:
    source = tmp_path / "source"
    config_dir = source / "BepInEx" / "config" / "PostProcessingEffects"
    config_dir.mkdir(parents=True)
    config = config_dir / "PostProcessingEffectsV3.cfg"
    config.write_text("[Bloom]\nintensity=1", encoding="utf-8")

    plan = scan_cleanup(_options(source))
    entry = plan.entries[0]

    assert entry.category == "后处理配置"


def test_post_processing_config_is_classified_and_keeps_author_folder(tmp_path: Path) -> None:
    source = tmp_path / "source"
    config = source / "配色文件" / "两仪" / "org.bepinex.plugins.PostProcessingEffectsV3.cfg"
    config.parent.mkdir(parents=True)
    config.write_text("[Bloom]\nEnabled = true\n", encoding="utf-8")

    plan = scan_cleanup(_options(source))
    entry = next(item for item in plan.entries if item.source == str(config))

    assert entry.kind == "post_processing_config"
    assert entry.category == "后处理配置"
    assert entry.author == "两仪"
    assert entry.target == "后处理配置/两仪/org.bepinex.plugins.PostProcessingEffectsV3.cfg"
    result = execute_cleanup(plan)
    assert (Path(result.output_root) / entry.target).read_text(encoding="utf-8").startswith("[Bloom]")


def test_post_processing_config_can_be_detected_from_content(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    config = source / "visual-preset.cfg"
    config.write_text("[Bloom]\nEnabled = true\n[Color Grading]\nEnabled = true\n", encoding="utf-8")

    entry = next(item for item in scan_cleanup(_options(source)).entries)

    assert entry.category == "后处理配置"
    assert entry.target == "后处理配置/visual-preset.cfg"
    assert entry.reason.startswith("post_processing_config:content:")


def test_generic_plugin_config_is_not_misclassified_as_post_processing(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    config = source / "org.example.gameplay.cfg"
    config.write_text("[General]\nEnabled = true\n", encoding="utf-8")

    entry = next(item for item in scan_cleanup(_options(source)).entries)

    assert entry.category == "其他文件"
    assert entry.target == "其他文件/未识别/org.example.gameplay.cfg"


def test_unrelated_archives_are_skipped_but_kk_archives_are_kept(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    with zipfile.ZipFile(source / "ordinary.zip", "w") as archive:
        archive.writestr("readme.txt", "ordinary")
    (source / "ordinary.7z").write_bytes(b"archive")
    (source / "KKS cards.7z").write_bytes(b"archive")
    with zipfile.ZipFile(source / "bundle.zip", "w") as archive:
        archive.writestr("mods/item.zipmod", b"nested")

    plan = scan_cleanup(_options(source))
    names = {Path(entry.source).name for entry in plan.entries}

    assert "ordinary.zip" not in names
    assert "ordinary.7z" not in names
    assert "KKS cards.7z" in names
    assert "bundle.zip" in names
    assert "ordinary.zip" in plan.skipped_paths
    assert "ordinary.7z" in plan.skipped_paths


def test_unrelated_resource_filter_keeps_only_high_confidence_kk_resources(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "brand-guidelines.png").write_bytes(b"ordinary image")
    (source / "manual.pdf").write_bytes(b"ordinary document")
    (source / "clip.mp4").write_bytes(b"ordinary media")
    (source / "KK notes.txt").write_text("related notes", encoding="utf-8")
    (source / "unknown.zipmod").write_bytes(b"broken mod")
    (source / "face_overlay.png").write_bytes(b"texture")
    _zipmod(source / "shared-mod.zipmod")
    with zipfile.ZipFile(source / "KK bundle.zipmod", "w") as archive:
        archive.writestr("2/inner.zipmod", b"nested mod")
        archive.writestr("2/card.png", b"card")

    plan = scan_cleanup(_options(
        source,
        skip_unrelated_archives=False,
        skip_unrelated_resources=True,
    ))
    names = {Path(entry.source).name for entry in plan.entries}

    assert names == {
        "unknown.zipmod", "face_overlay.png", "shared-mod.zipmod",
    }
    assert {
        "brand-guidelines.png", "manual.pdf", "clip.mp4", "KK notes.txt", "KK bundle.zipmod",
    }.issubset(
        {Path(path).name for path in plan.skipped_paths}
    )


def test_invalid_or_mod_shaped_archives_are_not_hidden(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "broken.zip").write_bytes(b"broken")
    with zipfile.ZipFile(source / "unknown.zipmod", "w") as archive:
        archive.writestr("readme.txt", "missing manifest")

    plan = scan_cleanup(_options(source))
    entries = {Path(entry.source).name: entry for entry in plan.entries}

    assert entries["broken.zip"].status == "review"
    assert "unknown.zipmod" in entries


def test_archive_matching_ignores_source_parent_names(tmp_path: Path) -> None:
    source = tmp_path / "KK Backup" / "Downloads"
    source.mkdir(parents=True)
    with zipfile.ZipFile(source / "ordinary.zip", "w") as archive:
        archive.writestr("readme.txt", "ordinary")

    plan = scan_cleanup(_options(source))

    assert not plan.entries
    assert plan.skipped_paths == ["ordinary.zip"]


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


def test_preserve_top_level_author_folders_wraps_cleaned_targets(tmp_path: Path) -> None:
    source = tmp_path / "source"
    author = source / "Alucid" / "2026" / "Character Pack"
    author.mkdir(parents=True)
    (author / "face_overlay.png").write_bytes(b"texture")
    _zipmod(author / "required.zipmod", author="Mod Author")
    (source / "loose.txt").write_text("root file", encoding="utf-8")

    plan = scan_cleanup(_options(source, preserve_top_level_folders=True))
    texture = next(entry for entry in plan.entries if entry.kind == "texture")
    mod = next(entry for entry in plan.entries if entry.kind == "mod")
    loose = next(entry for entry in plan.entries if entry.source.endswith("loose.txt"))

    assert texture.source_group == "Alucid"
    assert texture.author == "Alucid"
    assert texture.target.startswith("Alucid/贴图/")
    assert "/Alucid/" not in texture.target
    assert mod.target == "Alucid/Mod/required.zipmod"
    assert mod.author == "Mod Author"
    assert not loose.source_group
    assert loose.target.startswith("其他文件/")


def test_preserved_author_groups_are_not_deduplicated_across_authors(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "Alucid").mkdir(parents=True)
    (source / "RINU").mkdir(parents=True)
    (source / "Alucid" / "first.bin").write_bytes(b"same content")
    (source / "RINU" / "second.bin").write_bytes(b"same content")

    plan = scan_cleanup(_options(source, preserve_top_level_folders=True))
    result = execute_cleanup(plan)

    assert result.copied == 2
    assert result.skipped == 0
    assert (Path(result.output_root) / "Alucid").is_dir()
    assert (Path(result.output_root) / "RINU").is_dir()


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


def test_material_terms_and_chinese_texture_folders_survive_kk_filter(tmp_path: Path) -> None:
    source = tmp_path / "source"
    texture_folder = source / "As@hi" / "衣柜" / "婚" / "纹"
    eye_folder = source / "Alucid" / "服装眼睛"
    texture_folder.mkdir(parents=True)
    eye_folder.mkdir(parents=True)
    (texture_folder / "正常1.png").write_bytes(b"texture")
    (texture_folder / "NormalMap_cf_m_panst_02.png").write_bytes(b"normal")
    (texture_folder / "AnotherRamp_cf_m_panst_02.png").write_bytes(b"ramp")
    (eye_folder / "以骸绿.png").write_bytes(b"eye texture")
    (source / "another_eyeover 拷贝.png").write_bytes(b"overlay")
    (source / "免责声明.png").write_bytes(b"notice")
    (texture_folder / "屏幕截图 2025-07-16.png").write_bytes(b"screenshot")

    plan = scan_cleanup(_options(
        source,
        skip_unrelated_resources=True,
        preserve_top_level_folders=True,
    ))
    texture_names = {
        Path(entry.source).name
        for entry in plan.entries
        if entry.kind == "texture"
    }

    assert texture_names == {
        "正常1.png",
        "NormalMap_cf_m_panst_02.png",
        "AnotherRamp_cf_m_panst_02.png",
        "以骸绿.png",
        "another_eyeover 拷贝.png",
    }
    skipped_names = {Path(path).name for path in plan.skipped_paths}
    assert {"免责声明.png", "屏幕截图 2025-07-16.png"}.issubset(skipped_names)


def test_eye_clothing_names_and_top_folder_are_precise_texture_hints(tmp_path: Path) -> None:
    source = tmp_path / "source"
    top = source / "琴觞" / "2025.09Cyrene" / "top2"
    top.mkdir(parents=True)
    for name in (
        "eye.png",
        "eye_L.png",
        "eye_R.png",
        "Cyrene_eyeleft.png",
        "Cyrene_eyeright.png",
        "coat.png",
        "coat1.png",
    ):
        (source / "琴觞" / name).write_bytes(b"texture")
    (top / "1.png").write_bytes(b"top texture one")
    (top / "2.png").write_bytes(b"top texture two")
    (source / "琴觞" / "HoneyEyeCharacter.png").write_bytes(b"ordinary image")

    plan = scan_cleanup(_options(source, skip_unrelated_resources=True))
    names = {Path(entry.source).name for entry in plan.entries if entry.kind == "texture"}

    assert names == {
        "eye.png",
        "eye_L.png",
        "eye_R.png",
        "Cyrene_eyeleft.png",
        "Cyrene_eyeright.png",
        "coat.png",
        "coat1.png",
        "1.png",
        "2.png",
    }
    assert "HoneyEyeCharacter.png" in {Path(path).name for path in plan.skipped_paths}


def test_real_author_texture_names_and_material_folders_are_recognized(tmp_path: Path) -> None:
    source = tmp_path / "source"
    rat = source / "RAT" / "角色"
    graph = source / "グラフ" / "服装" / "Cyber Cat_配布用"
    higashi = source / "ひがし" / "角色"
    eye_folder = rat / "eye"
    for folder in (rat, graph, higashi, eye_folder):
        folder.mkdir(parents=True, exist_ok=True)

    rat_names = (
        "Jinxi_eyebase.png", "Jinxi_eyeold.png", "eye_01.png", "chun_neck.png",
        "chun_uv.png", "ear_down.png", "hitomi.png", "Jingxi_ME.png", "face.psd", "耳朵.psd",
    )
    graph_names = (
        "cloth.png", "cloth_norm2.png", "Bra A.png", "Bra B2.png", "AO.png", "N.png", "1.png",
    )
    higashi_names = (
        "face_01.png", "s_face_03.png", "Avatar_Robin_00_Hair_Color.png",
        "Avatar_Robin_00_Body_Color_A.png", "swim_bra.png", "bunnysuit.png", "bunny.png",
        "robin_swim.png", "_Export_2025-09-30_BodyOver.png", "Pumpkin Ass.png",
    )
    for name in rat_names:
        (rat / name).write_bytes(b"texture")
    for name in graph_names:
        (graph / name).write_bytes(b"texture")
    for name in higashi_names:
        (higashi / name).write_bytes(b"texture")
    for name in ("L.png", "L1.png", "R.png", "R2.png"):
        (eye_folder / name).write_bytes(b"eye texture")

    plan = scan_cleanup(_options(source, skip_unrelated_resources=True))
    texture_names = {Path(entry.source).name for entry in plan.entries if entry.kind == "texture"}

    assert texture_names == set(rat_names + graph_names + higashi_names + ("L.png", "L1.png", "R.png", "R2.png"))


def test_texture_context_still_excludes_instructions_and_mod_thumbnails(tmp_path: Path) -> None:
    source = tmp_path / "source"
    texture = source / "作者" / "服装"
    thumbnail = source / "作者" / "mods" / "abdata" / "thumb"
    texture.mkdir(parents=True)
    thumbnail.mkdir(parents=True)
    for name in (
        "read me.png", "how to change screen face.png", "setting guide.png",
        "使用教學.png", "新手导引.png", "免责声明.png",
    ):
        (texture / name).write_bytes(b"instructions")
    (thumbnail / "p_cf_top_example.png").write_bytes(b"thumbnail")
    (source / "HoneyEyeCharacter.png").write_bytes(b"ordinary image")
    (source / "read me.txt").write_text("instructions", encoding="utf-8")
    (source / "top40.jpg").write_bytes(b"character preview")
    (source / "if have problem with female cloth hair.jpg").write_bytes(b"guide")

    plan = scan_cleanup(_options(source, skip_unrelated_resources=True))

    assert not [entry for entry in plan.entries if entry.kind == "texture"]
    skipped_names = {Path(path).name for path in plan.skipped_paths}
    assert skipped_names == {
        "read me.png", "how to change screen face.png", "setting guide.png",
        "使用教學.png", "新手导引.png", "免责声明.png", "p_cf_top_example.png",
        "HoneyEyeCharacter.png", "read me.txt", "top40.jpg",
        "if have problem with female cloth hair.jpg",
    }
    assert not any(entry.kind == "texture" for entry in plan.entries if entry.source.endswith("read me.txt"))


def test_hashed_transparent_square_png_is_texture_but_opaque_or_rectangular_is_not(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()

    def png_header(width: int, height: int, color_type: int) -> bytes:
        return (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            + width.to_bytes(4, "big")
            + height.to_bytes(4, "big")
            + bytes((8, color_type))
        )

    transparent = source / "5c81f45bb0688010b2f2e35ab779280c.png"
    opaque = source / "6c81f45bb0688010b2f2e35ab779280c.png"
    rectangular = source / "7c81f45bb0688010b2f2e35ab779280c.png"
    transparent.write_bytes(png_header(1024, 1024, 6))
    opaque.write_bytes(png_header(1024, 1024, 2))
    rectangular.write_bytes(png_header(1024, 512, 6))

    plan = scan_cleanup(_options(source, skip_unrelated_resources=True))

    assert {Path(entry.source).name for entry in plan.entries if entry.kind == "texture"} == {transparent.name}
    assert {Path(path).name for path in plan.skipped_paths} == {opaque.name, rectangular.name}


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
    assert Path(result.manifest_path).is_file()
    assert not (Path(result.output_root) / "onion_cleanup_manifest.json").exists()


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
    assert restored.options.move_source_files is False


def test_move_source_files_removes_verified_files_and_duplicates(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    first = source / "first.bin"
    second = source / "second.bin"
    first.write_bytes(b"same content")
    second.write_bytes(b"same content")

    plan = scan_cleanup(_options(source, move_source_files=True))
    result = execute_cleanup(plan)

    assert result.copied == 1
    assert result.skipped == 1
    assert result.moved == 2
    assert not first.exists()
    assert not second.exists()
    assert all(entry.status == "moved" for entry in plan.entries)
    assert (Path(result.output_root) / plan.entries[0].target).read_bytes() == b"same content"


def test_move_source_files_preserves_source_when_verification_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    item = source / "item.bin"
    item.write_bytes(b"data")
    plan = scan_cleanup(_options(source, move_source_files=True))
    monkeypatch.setattr(cleanup_module, "_same_volume", lambda *_args: False)
    monkeypatch.setattr(cleanup_module, "_move_target_verified", lambda *_args, **_kwargs: False)

    result = execute_cleanup(plan)
    entry = plan.entries[0]

    assert item.exists()
    assert (Path(result.output_root) / entry.target).is_file()
    assert entry.status == "move_failed"
    assert "target verification failed" in entry.error
    assert result.moved == 0
    assert result.errors == 1


def test_move_source_uses_atomic_rename_on_same_volume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    item = source / "item.bin"
    item.write_bytes(b"atomic move")
    plan = scan_cleanup(_options(source, move_source_files=True))
    monkeypatch.setattr(cleanup_module, "_same_volume", lambda *_args: True)

    def unexpected_copy(*_args, **_kwargs):
        raise AssertionError("same-volume move must not copy file contents")

    monkeypatch.setattr(cleanup_module, "_copy_file_with_sha256", unexpected_copy)
    result = execute_cleanup(plan)

    assert result.moved == 1
    assert not item.exists()
    assert (Path(result.output_root) / plan.entries[0].target).read_bytes() == b"atomic move"


def test_cross_volume_move_uses_small_journal_and_periodic_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    for index in range(5):
        (source / f"item-{index}.bin").write_bytes(bytes([index]) * (index + 1))
    plan = scan_cleanup(_options(source, move_source_files=True))
    monkeypatch.setattr(cleanup_module, "_same_volume", lambda *_args: False)
    manifest_writes = 0
    original_write = cleanup_module._write_json_atomic

    def count_manifest_writes(path, value):
        nonlocal manifest_writes
        manifest_writes += 1
        return original_write(path, value)

    monkeypatch.setattr(cleanup_module, "_write_json_atomic", count_manifest_writes)
    result = execute_cleanup(plan)

    assert result.moved == 5
    assert manifest_writes == 2
    journal = Path(result.manifest_path).parent / "onion_cleanup_move_journal.jsonl"
    assert not (Path(result.output_root) / journal.name).exists()
    records = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 5
    assert all(record["status"] == "move_verified" for record in records)

    # Simulate a crash leaving the old full manifest behind.  The compact
    # journal must still prove that the now-missing sources were moved safely.
    payload = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    for entry in payload["plan"]["entries"]:
        entry["status"] = "pending"
    Path(result.manifest_path).write_text(json.dumps(payload), encoding="utf-8")
    assert cleanup_plan_from_manifest(result.manifest_path).entries == []


def test_move_source_mod_directory_after_verified_pack(tmp_path: Path) -> None:
    source = tmp_path / "source"
    mod = source / "RawMod"
    (mod / "abdata").mkdir(parents=True)
    (mod / "abdata" / "x.bytes").write_bytes(b"x")
    (mod / "manifest.xml").write_text(
        "<manifest><guid>com.raw.move</guid><author>Bob</author><version>1</version></manifest>",
        encoding="utf-8",
    )

    plan = scan_cleanup(_options(
        source,
        normalize_mods=True,
        move_source_files=True,
    ))
    result = execute_cleanup(plan)
    entry = next(item for item in plan.entries if item.kind == "mod_dir")

    assert not mod.exists()
    assert entry.status == "moved"
    assert result.moved == 1
    assert zipfile.is_zipfile(Path(result.output_root) / entry.target)


def test_move_source_files_prunes_empty_folders_and_known_garbage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source"
    clean = source / "clean" / "nested"
    keep = source / "keep"
    clean.mkdir(parents=True)
    keep.mkdir(parents=True)
    (clean / "face_overlay.png").write_bytes(b"texture")
    (clean / "desktop.ini").write_text("system", encoding="utf-8")
    (keep / "body_overlay.png").write_bytes(b"texture")
    (keep / "manual.pdf").write_bytes(b"important unrelated document")

    def recycle(path: Path) -> str:
        Path(path).unlink()
        return "recycle_bin"

    monkeypatch.setattr(cleanup_module, "_move_to_recycle_bin", recycle)
    plan = scan_cleanup(_options(
        source,
        move_source_files=True,
        skip_unrelated_resources=True,
    ))
    result = execute_cleanup(plan)

    assert not (source / "clean").exists()
    assert keep.is_dir()
    assert (keep / "manual.pdf").is_file()
    assert not (keep / "body_overlay.png").exists()
    assert result.source_garbage_recycled == 1
    assert result.empty_directories_removed == 2


def test_single_file_failure_does_not_abort_batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.bin").write_bytes(b"a")
    (source / "b.bin").write_bytes(b"b")
    plan = scan_cleanup(_options(source))
    import core.koi_loader.resource_cleanup as module

    original = module._copy_file_with_sha256
    def fail_once(src, dst, progress=None):
        if Path(src).name == "a.bin":
            raise OSError("injected")
        return original(src, dst, progress)
    monkeypatch.setattr(module, "_copy_file_with_sha256", fail_once)
    result = execute_cleanup(plan)
    assert result.errors == 1
    assert any(entry.status == "copied" for entry in plan.entries)


def test_copy_hash_is_calculated_during_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    payload = b"payload" * 1024
    (source / "item.bin").write_bytes(payload)
    plan = scan_cleanup(_options(source))

    def fail_target_hash(*_args, **_kwargs):
        raise AssertionError("Copied target must not be read again for hashing")

    monkeypatch.setattr(cleanup_module, "_sha256", fail_target_hash)
    result = execute_cleanup(plan)
    entry = plan.entries[0]

    assert result.errors == 0
    assert entry.source_sha256 == cleanup_module.hashlib.sha256(payload).hexdigest()
    assert (Path(result.output_root) / entry.target).read_bytes() == payload


def test_cancelled_copy_removes_partial_target(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "large.bin").write_bytes(b"x" * (cleanup_module._COPY_CHUNK_SIZE + 1))
    plan = scan_cleanup(_options(source))
    calls = 0

    def cancel_copy(_delta: int) -> bool:
        nonlocal calls
        calls += 1
        return False

    target = Path(plan.options.output_root) / plan.entries[0].target
    with pytest.raises(cleanup_module._CleanupCancelled):
        cleanup_module._copy_file_with_sha256(Path(plan.entries[0].source), target, cancel_copy)

    assert calls == 1
    assert not target.exists()
    assert not list(target.parent.glob(f".{target.name}.*.tmp"))


def test_png_payload_extension_reads_only_remaining_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "scene.png"
    path.write_bytes(b"0123456789")
    payload = PngPayload(
        path=str(path),
        is_png=True,
        png_size=4,
        extra_size=6,
        extra_bytes=b"45",
    )

    extended = extend_png_payload_extra(path, payload, 6)

    assert extended.extra_bytes == b"456789"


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
