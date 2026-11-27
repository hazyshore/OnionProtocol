import csv
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QTextEdit, QWidget

from core.koi_loader.card_conversion import convert_character_card_game
from ui.pages import koi_editor_page
from ui.pages.koi_editor_page import (
    _BatchConversionDialog,
    _batch_conversion_output_parent,
    _persist_batch_conversion_output_parent,
    _validate_batch_conversion_output_parent,
)


def test_convert_character_card_game_can_save_to_new_output_without_overwrite(tmp_path):
    source = tmp_path / "source.png"
    output = tmp_path / "output" / "converted.png"
    fake_card = Mock()
    fake_result = SimpleNamespace(message="")
    fake_card.save_as.return_value = fake_result
    report = SimpleNamespace(can_convert=True, blocked=[], to_text=lambda: "conversion report")

    with (
        patch("core.koi_loader.card_conversion.KoiCharacterData.load", return_value=fake_card),
        patch("core.koi_loader.card_conversion.build_character_card_conversion_report", return_value=report),
        patch("core.koi_loader.card_conversion.apply_character_card_game_conversion") as apply_conversion,
    ):
        result = convert_character_card_game(source, "kk", output_path=output)

    apply_conversion.assert_called_once_with(fake_card, "kk")
    fake_card.save_as.assert_called_once_with(output, verify=True)
    fake_card.overwrite_with_backup.assert_not_called()
    assert result.message == "conversion report"


def test_batch_conversion_output_paths_are_remembered_separately(tmp_path):
    owner = SimpleNamespace(koi_paths={}, save_config=Mock())
    kk_output = tmp_path / "kk"
    kks_output = tmp_path / "kks"
    kk_output.mkdir()
    kks_output.mkdir()

    _persist_batch_conversion_output_parent(owner, "kk", str(kk_output))
    _persist_batch_conversion_output_parent(owner, "kks", str(kks_output))

    assert _batch_conversion_output_parent(owner, "kk") == str(kk_output)
    assert _batch_conversion_output_parent(owner, "kks") == str(kks_output)
    assert owner.save_config.call_count == 2


def test_missing_saved_batch_output_requires_reselection(tmp_path):
    app = QApplication.instance() or QApplication([])
    missing = tmp_path / "removed-output"
    owner = QWidget()
    owner.koi_paths = {"koi_editor_batch_output_kk": str(missing)}
    owner.save_config = Mock()
    entries = [{"path": str(tmp_path / "card.png"), "game": "kks", "error": ""}]

    dialog = _BatchConversionDialog(owner, "kk", entries)
    try:
        start = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
        assert dialog.path_line.text() == str(missing)
        assert not start.isEnabled()
        assert "重新选择" in dialog.browse_button.text()
        assert str(missing) in dialog.path_status.text()
    finally:
        dialog.close()
        owner.close()
        app.processEvents()


def test_existing_batch_output_is_accepted(tmp_path):
    valid, reason = _validate_batch_conversion_output_parent(str(tmp_path))
    assert valid
    assert reason == ""


def test_batch_conversion_writes_new_task_without_changing_sources(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    source_root = tmp_path / "source"
    output_parent = tmp_path / "output"
    source_root.mkdir()
    output_parent.mkdir()
    kks_card = source_root / "needs-conversion.png"
    kk_card = source_root / "already-kk.png"
    kks_card.write_bytes(b"original-kks")
    kk_card.write_bytes(b"original-kk")
    paths = [str(kks_card), str(kk_card)]
    entries = [
        {"path": str(kks_card), "game": "kks", "error": ""},
        {"path": str(kk_card), "game": "kk", "error": ""},
    ]

    class FakeDialog:
        def __init__(self, *_args, **_kwargs):
            self.output_parent = output_parent
            self.task_folder_name = "batch-task"
            self.copy_existing_check = SimpleNamespace(isChecked=lambda: True)
            self.preserve_structure_check = SimpleNamespace(isChecked=lambda: True)

        def exec(self):
            return QDialog.DialogCode.Accepted

    class FakeProgress:
        def __init__(self, *_args, **_kwargs):
            self.cancelled = False

        def setWindowTitle(self, _value):
            pass

        def setWindowModality(self, _value):
            pass

        def setMinimumDuration(self, _value):
            pass

        def setAutoClose(self, _value):
            pass

        def setAutoReset(self, _value):
            pass

        def show(self):
            pass

        def wasCanceled(self):
            return self.cancelled

        def setValue(self, _value):
            pass

        def setLabelText(self, _value):
            pass

        def close(self):
            pass

    def fake_convert(_source, _target, *, output_path=None):
        Path(output_path).write_bytes(b"converted-kk")
        return SimpleNamespace(output_path=str(output_path), backup_path="", message="")

    owner = SimpleNamespace(koi_editor_report=QTextEdit(), log=Mock())
    monkeypatch.setattr(koi_editor_page, "_editor_queue_paths", lambda _owner: paths)
    monkeypatch.setattr(koi_editor_page, "_inspect_batch_conversion_entries", lambda _paths: entries)
    monkeypatch.setattr(koi_editor_page, "_BatchConversionDialog", FakeDialog)
    monkeypatch.setattr(koi_editor_page, "QProgressDialog", FakeProgress)
    monkeypatch.setattr(koi_editor_page, "_set_editor_queue_status", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(koi_editor_page, "_show_batch_conversion_complete", lambda *_args: None)
    monkeypatch.setattr(koi_editor_page, "convert_character_card_game", fake_convert)

    koi_editor_page.batch_convert_editor_queue(owner, "kk")

    task_root = output_parent / "batch-task"
    assert kks_card.read_bytes() == b"original-kks"
    assert kk_card.read_bytes() == b"original-kk"
    assert (task_root / kks_card.name).read_bytes() == b"converted-kk"
    assert (task_root / kk_card.name).read_bytes() == b"original-kk"
    with (task_root / "conversion_record.csv").open(encoding="utf-8-sig", newline="") as handle:
        records = list(csv.DictReader(handle))
    assert [item["action"] for item in records] == ["convert", "copy"]
    assert all(item["status"] == "completed" for item in records)
    app.processEvents()
