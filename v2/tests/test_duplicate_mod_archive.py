from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from core.koi_loader.chalist_parser import ChaListEntry
from core.koi_loader.duplicate_mod_archive import (
    DuplicateModArchiveError,
    DuplicateModArchiveRequest,
    archive_duplicate_mods,
    list_duplicate_archive_batches,
    recommend_duplicate_mod,
    restore_duplicate_archive_batch,
    zipmod_content_fingerprint,
)
from core.koi_loader.models import ZipmodInfo
from core.koi_loader.sideloader_cache import GameProcessCheck
from core.koi_loader.zipmod_reader import iter_zipmod_files


def _write_zipmod(path: Path, payload: bytes, compression: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=compression) as archive:
        archive.writestr("manifest.xml", b"<manifest><guid>com.example.test</guid></manifest>")
        archive.writestr("abdata/example.unity3d", payload)


def _info(path: Path, *, version: str = "1.0") -> ZipmodInfo:
    return ZipmodInfo(
        guid="com.example.test",
        name="Example",
        version=version,
        author="Tester",
        description="",
        game="KK",
        schema_ver="1",
        path=str(path),
        relative_path=path.name,
        file_name=path.name,
        file_size=path.stat().st_size,
        enabled=True,
        source_root=str(path.parent),
    )


def _entry(entry_id: int, name: str) -> ChaListEntry:
    return ChaListEntry(
        list_name="example",
        id=entry_id,
        category_no=105,
        name=name,
        main_ab=f"abdata/{name}.unity3d",
        main_data=name,
    )


def _request(source: Path, source_root: Path) -> DuplicateModArchiveRequest:
    stat = source.stat()
    return DuplicateModArchiveRequest(
        source_key="mod_repository_2",
        source_label="Repository 2",
        game="repository",
        source_root=str(source_root),
        source_path=str(source),
        relative_path=str(source.relative_to(source_root)),
        file_size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        guid="com.example.test",
        name="Example",
        version="1.0",
    )


def test_compression_only_difference_is_an_exact_duplicate_recommendation():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        stored = root / "stored.zipmod"
        compressed = root / "compressed.zipmod"
        payload = b"same-content" * 20000
        _write_zipmod(stored, payload, zipfile.ZIP_STORED)
        _write_zipmod(compressed, payload, zipfile.ZIP_DEFLATED)

        assert zipmod_content_fingerprint(stored) == zipmod_content_fingerprint(compressed)
        left = _info(stored)
        right = _info(compressed)
        recommendation = recommend_duplicate_mod(left, right)

        assert recommendation.confidence == "exact"
        expected = "left" if left.file_size > right.file_size else "right"
        assert recommendation.archive_side == expected
        assert recommendation.reason == "identical_contents"


def test_lower_version_with_chalist_subset_is_likely_old():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        newer = root / "newer.zipmod"
        older = root / "older.zipmod"
        _write_zipmod(newer, b"new-model", zipfile.ZIP_DEFLATED)
        _write_zipmod(older, b"old-model", zipfile.ZIP_DEFLATED)

        recommendation = recommend_duplicate_mod(
            _info(newer, version="1.3"),
            _info(older, version="1.0"),
            [_entry(1, "boots"), _entry(2, "glasses")],
            [_entry(1, "boots")],
        )

        assert recommendation.archive_side == "right"
        assert recommendation.confidence == "likely"
        assert recommendation.reason == "older_chalist_subset"


def test_same_chalist_with_different_archive_content_has_no_recommendation():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        left_path = root / "left.zipmod"
        right_path = root / "right.zipmod"
        _write_zipmod(left_path, b"full-model", zipfile.ZIP_DEFLATED)
        _write_zipmod(right_path, b"reduced-model", zipfile.ZIP_DEFLATED)
        entries = [_entry(0, "body")]

        recommendation = recommend_duplicate_mod(
            _info(left_path),
            _info(right_path),
            entries,
            entries,
        )

        assert recommendation.archive_side == ""
        assert recommendation.reason == "same_chalist_content_differs"


def test_duplicate_archive_moves_out_of_scan_and_can_restore():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        source_root = root / "mods"
        repository = root / "repository"
        repository.mkdir()
        source = source_root / "Author" / "example.zipmod"
        _write_zipmod(source, b"payload", zipfile.ZIP_DEFLATED)
        stat = source.stat()
        request = DuplicateModArchiveRequest(
            source_key="mod_repository_2",
            source_label="Repository 2",
            game="repository",
            source_root=str(source_root),
            source_path=str(source),
            relative_path="Author/example.zipmod",
            file_size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            guid="com.example.test",
            name="Example",
            version="1.0",
        )

        with (
            patch("core.koi_loader.duplicate_mod_archive._remove_index_path") as remove_index,
            patch("core.koi_loader.duplicate_mod_archive._add_index_path") as add_index,
            patch("core.koi_loader.duplicate_mod_archive.refresh_global_zipmod_compatibility"),
        ):
            batch = archive_duplicate_mods([request], repository)
            assert batch.status == "complete"
            assert batch.archived_count == 1
            assert not source.exists()
            archived = Path(batch.items[0].archive_path)
            assert archived.is_file()
            assert Path(batch.manifest_path).is_file()
            remove_index.assert_called_once()
            assert list(iter_zipmod_files(repository)) == []
            assert list_duplicate_archive_batches(repository)[0].batch_id == batch.batch_id

            restored = restore_duplicate_archive_batch(
                batch,
                {"mod_repository_2": source_root},
            )
            assert restored.status == "restored"
            assert restored.restored_count == 1
            assert source.is_file()
            assert not archived.exists()
            add_index.assert_called_once()


def test_game_source_archive_refuses_to_run_while_game_is_open():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        source_root = root / "mods"
        repository = root / "repository"
        repository.mkdir()
        source = source_root / "example.zipmod"
        _write_zipmod(source, b"payload", zipfile.ZIP_DEFLATED)
        stat = source.stat()
        request = DuplicateModArchiveRequest(
            source_key="kk_mods",
            source_label="KK Mods",
            game="kk",
            source_root=str(source_root),
            source_path=str(source),
            relative_path=source.name,
            file_size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            guid="com.example.test",
            name="Example",
            version="1.0",
        )

        with pytest.raises(DuplicateModArchiveError) as raised:
            archive_duplicate_mods(
                [request],
                repository,
                process_check=GameProcessCheck(running_processes=("Koikatu.exe",)),
            )
        assert raised.value.code == "game_running"
        assert source.is_file()


def test_cancelled_archive_keeps_completed_item_and_persisted_batch():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        source_root = root / "mods"
        repository = root / "repository"
        repository.mkdir()
        first = source_root / "first.zipmod"
        second = source_root / "second.zipmod"
        _write_zipmod(first, b"first", zipfile.ZIP_DEFLATED)
        _write_zipmod(second, b"second", zipfile.ZIP_DEFLATED)

        def cancel_on_second_hash(stage: str, _current: int, _total: int, detail: str) -> bool:
            return not (stage == "hash" and Path(detail).name == second.name)

        with (
            patch("core.koi_loader.duplicate_mod_archive._remove_index_path"),
            patch("core.koi_loader.duplicate_mod_archive.refresh_global_zipmod_compatibility"),
        ):
            batch = archive_duplicate_mods(
                [_request(first, source_root), _request(second, source_root)],
                repository,
                progress_callback=cancel_on_second_hash,
            )

        assert batch.status == "cancelled"
        assert [item.status for item in batch.items] == ["archived", "cancelled"]
        assert not first.exists()
        assert second.is_file()
        persisted = list_duplicate_archive_batches(repository)[0]
        assert [item.status for item in persisted.items] == ["archived", "cancelled"]


def test_cancelled_restore_can_be_retried():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        source_root = root / "mods"
        repository = root / "repository"
        repository.mkdir()
        source = source_root / "example.zipmod"
        _write_zipmod(source, b"payload", zipfile.ZIP_DEFLATED)

        with (
            patch("core.koi_loader.duplicate_mod_archive._remove_index_path"),
            patch("core.koi_loader.duplicate_mod_archive._add_index_path"),
            patch("core.koi_loader.duplicate_mod_archive.refresh_global_zipmod_compatibility"),
        ):
            batch = archive_duplicate_mods([_request(source, source_root)], repository)
            cancelled = restore_duplicate_archive_batch(
                batch,
                {"mod_repository_2": source_root},
                progress_callback=lambda *_args: False,
            )
            assert cancelled.status == "restore_cancelled"
            assert cancelled.items[0].status == "restore_cancelled"
            assert not source.exists()

            restored = restore_duplicate_archive_batch(
                Path(batch.manifest_path),
                {"mod_repository_2": source_root},
            )

        assert restored.status == "restored"
        assert restored.items[0].status == "restored"
        assert source.is_file()


def test_restore_conflict_is_preserved_and_can_be_retried():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        source_root = root / "mods"
        repository = root / "repository"
        repository.mkdir()
        source = source_root / "example.zipmod"
        _write_zipmod(source, b"original", zipfile.ZIP_DEFLATED)

        with (
            patch("core.koi_loader.duplicate_mod_archive._remove_index_path"),
            patch("core.koi_loader.duplicate_mod_archive._add_index_path"),
            patch("core.koi_loader.duplicate_mod_archive.refresh_global_zipmod_compatibility"),
        ):
            batch = archive_duplicate_mods([_request(source, source_root)], repository)
            archived = Path(batch.items[0].archive_path)
            _write_zipmod(source, b"conflict", zipfile.ZIP_DEFLATED)

            conflicted = restore_duplicate_archive_batch(
                batch,
                {"mod_repository_2": source_root},
            )
            assert conflicted.status == "restore_partial"
            assert conflicted.items[0].status == "restore_conflict"
            assert archived.is_file()

            source.unlink()
            restored = restore_duplicate_archive_batch(
                Path(batch.manifest_path),
                {"mod_repository_2": source_root},
            )

        assert restored.status == "restored"
        assert source.is_file()
        assert not archived.exists()
