from __future__ import annotations

import os
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from core.koi_loader.duplicate_mod_analysis import (
    DuplicateModDeepAnalysisError,
    analyze_duplicate_mod_deep,
    load_cached_duplicate_mod_deep_analysis,
)
from core.koi_loader.zipmod_cache import clear_zipmod_cache_detail


class _FakeType:
    def __init__(self, name: str) -> None:
        self.name = name


class _FakeObject:
    def __init__(self, path_id: int, type_name: str, raw: bytes) -> None:
        self.path_id = path_id
        self.type = _FakeType(type_name)
        self._raw = raw

    def get_raw_data(self) -> bytes:
        return self._raw


class _FakePointer:
    def __init__(self, path_id: int, type_name: str) -> None:
        self.path_id = path_id
        self.type = _FakeType(type_name)


class _FakeContainer:
    def items(self):
        return [("item", _FakePointer(1, "GameObject"))]


class _FakeEnvironment:
    def __init__(self, marker: bytes) -> None:
        self.objects = [
            _FakeObject(1, "GameObject", b"shared-object"),
            _FakeObject(2, "Mesh", marker),
        ]
        self.container = _FakeContainer()


def _png_bytes(*, optimized: bool) -> bytes:
    stream = BytesIO()
    image = Image.new("RGBA", (8, 8), (20, 80, 160, 255))
    image.save(stream, format="PNG", optimize=optimized, compress_level=9 if optimized else 1)
    return stream.getvalue()


def _write_zipmod(
    path: Path,
    *,
    bundle: bytes,
    repacked_comment: bool,
    optimized_png: bool,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    comment = "<!-- Repacked -->\n" if repacked_comment else ""
    manifest = (
        "<?xml version='1.0' encoding='utf-8'?>\n"
        f"{comment}<manifest schema-ver='1'><guid>test.deep</guid>"
        "<name>Deep</name><version>1.0</version><author>Tester</author></manifest>"
    )
    newline = "\r\n" if repacked_comment else "\n"
    csv = newline.join(("ID,Name", "1,Example", ""))
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.xml", manifest.encode("utf-8"))
        archive.writestr("abdata/list/characustom/deep.csv", csv.encode("utf-8"))
        archive.writestr("abdata/chara/thumb/deep.png", _png_bytes(optimized=optimized_png))
        archive.writestr("abdata/chara/deep.unity3d", bundle)


def _fake_loader_same(_path: Path) -> _FakeEnvironment:
    return _FakeEnvironment(b"same-mesh")


def _fake_loader_from_bundle(path: Path) -> _FakeEnvironment:
    marker = b"left-mesh" if path.read_bytes() == b"bundle-left" else b"right-mesh"
    return _FakeEnvironment(marker)


def test_deep_analysis_normalizes_bundle_compression_xml_text_and_image_encoding():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        left = root / "left.zipmod"
        right = root / "right.zipmod"
        cache = root / "cache.sqlite3"
        _write_zipmod(
            left,
            bundle=b"bundle-left",
            repacked_comment=True,
            optimized_png=False,
        )
        _write_zipmod(
            right,
            bundle=b"bundle-right" * 40,
            repacked_comment=False,
            optimized_png=True,
        )

        with patch(
            "core.koi_loader.duplicate_mod_analysis._load_unity_environment",
            side_effect=_fake_loader_same,
        ):
            result = analyze_duplicate_mod_deep(left, right, cache_path=cache)

        assert result.outcome == "logically_identical"
        assert result.reason == "deep_logically_identical"
        assert result.left.unity_object_count == 2
        assert result.right.unity_object_count == 2
        assert result.matching_entry_count == 4
        expected = "left" if left.stat().st_size > right.stat().st_size else "right"
        assert result.archive_side == expected

        cached = analyze_duplicate_mod_deep(left, right, cache_path=cache)
        assert cached.left_cache_hit is True
        assert cached.right_cache_hit is True
        assert cached.outcome == "logically_identical"


def test_deep_analysis_detects_different_unity_objects():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        left = root / "left.zipmod"
        right = root / "right.zipmod"
        _write_zipmod(left, bundle=b"bundle-left", repacked_comment=False, optimized_png=False)
        _write_zipmod(right, bundle=b"bundle-right", repacked_comment=False, optimized_png=False)

        with patch(
            "core.koi_loader.duplicate_mod_analysis._load_unity_environment",
            side_effect=_fake_loader_from_bundle,
        ):
            result = analyze_duplicate_mod_deep(
                left,
                right,
                cache_path=root / "cache.sqlite3",
            )

        assert result.outcome == "different"
        assert result.archive_side == ""
        assert result.reason == "deep_fingerprint_differs"
        assert result.different_entry_count == 1


def test_deep_analysis_cache_invalidates_when_file_changes_and_clears_with_cache():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        left = root / "left.zipmod"
        right = root / "right.zipmod"
        cache = root / "cache.sqlite3"
        _write_zipmod(left, bundle=b"left", repacked_comment=False, optimized_png=False)
        _write_zipmod(right, bundle=b"right", repacked_comment=False, optimized_png=False)

        with patch(
            "core.koi_loader.duplicate_mod_analysis._load_unity_environment",
            side_effect=_fake_loader_same,
        ):
            analyze_duplicate_mod_deep(left, right, cache_path=cache)

        assert load_cached_duplicate_mod_deep_analysis(left, right, cache_path=cache) is not None
        stat = right.stat()
        os.utime(right, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
        assert load_cached_duplicate_mod_deep_analysis(left, right, cache_path=cache) is None

        clear_result = clear_zipmod_cache_detail(cache)
        assert clear_result.duplicate_deep_analysis_count == 2


def test_deep_analysis_honors_cancellation_without_writing_cache():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        left = root / "left.zipmod"
        right = root / "right.zipmod"
        cache = root / "cache.sqlite3"
        _write_zipmod(left, bundle=b"left", repacked_comment=False, optimized_png=False)
        _write_zipmod(right, bundle=b"right", repacked_comment=False, optimized_png=False)

        with pytest.raises(DuplicateModDeepAnalysisError) as raised:
            analyze_duplicate_mod_deep(
                left,
                right,
                cache_path=cache,
                progress_callback=lambda *_args: False,
            )

        assert raised.value.code == "cancelled"
        assert load_cached_duplicate_mod_deep_analysis(left, right, cache_path=cache) is None
