from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from app.i18n import tr
from core.koi_tools import (
    DEFAULT_TIMELINE_FILENAME_TEMPLATE,
    TimelineRenameOptions,
    TimelineRenameResult,
    apply_timeline_rename_plan,
    recover_timeline_rename_manifest,
    undo_timeline_rename_manifest,
)


class TimelineOrganizerOptionsDialog(QDialog):
    def __init__(self, *, saved: dict | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("timeline.organizer.options.title"))
        self.resize(680, 360)
        saved = dict(saved or {})

        layout = QVBoxLayout(self)
        hint = QLabel(tr("timeline.organizer.options.hint"))
        hint.setObjectName("ToolHintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        self.author_mode = QComboBox(self)
        for key in ("preserve", "parent", "custom", "remove"):
            self.author_mode.addItem(tr(f"timeline.organizer.author.{key}"), key)
        self.author_mode.setCurrentIndex(max(0, self.author_mode.findData(saved.get("author_mode", "preserve"))))
        self.author = QLineEdit(str(saved.get("author", "") or ""), self)
        self.author.setPlaceholderText(tr("timeline.organizer.author.placeholder"))

        self.tag_mode = QComboBox(self)
        for key in ("merge", "replace"):
            self.tag_mode.addItem(tr(f"timeline.organizer.tags.{key}"), key)
        self.tag_mode.setCurrentIndex(max(0, self.tag_mode.findData(saved.get("tag_mode", "merge"))))
        tags = saved.get("tags", [])
        self.tags = QLineEdit(", ".join(tags) if isinstance(tags, list) else str(tags or ""), self)
        self.tags.setPlaceholderText(tr("timeline.organizer.tags.placeholder"))

        self.sfx_mode = QComboBox(self)
        for key in ("add_only", "synchronize"):
            self.sfx_mode.addItem(tr(f"timeline.organizer.sfx.{key}"), key)
        self.sfx_mode.setCurrentIndex(max(0, self.sfx_mode.findData(saved.get("sfx_mode", "add_only"))))
        self.template = QLineEdit(
            str(saved.get("filename_template", DEFAULT_TIMELINE_FILENAME_TEMPLATE) or DEFAULT_TIMELINE_FILENAME_TEMPLATE),
            self,
        )

        form.addRow(tr("timeline.organizer.author.mode"), self.author_mode)
        form.addRow(tr("timeline.organizer.author.value"), self.author)
        form.addRow(tr("timeline.organizer.tags.mode"), self.tag_mode)
        form.addRow(tr("timeline.organizer.tags.value"), self.tags)
        form.addRow(tr("timeline.organizer.sfx.mode"), self.sfx_mode)
        form.addRow(tr("timeline.organizer.template"), self.template)
        layout.addLayout(form)

        tokens = QLabel(tr("timeline.organizer.template.tokens"))
        tokens.setObjectName("ToolHintLabel")
        tokens.setWordWrap(True)
        layout.addWidget(tokens)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def options(self) -> TimelineRenameOptions:
        tags = [value.strip() for value in self.tags.text().replace("，", ",").split(",") if value.strip()]
        return TimelineRenameOptions(
            author_mode=str(self.author_mode.currentData() or "preserve"),
            author=self.author.text().strip(),
            tag_mode=str(self.tag_mode.currentData() or "merge"),
            tags=tags,
            sfx_mode=str(self.sfx_mode.currentData() or "add_only"),
            filename_template=self.template.text().strip() or DEFAULT_TIMELINE_FILENAME_TEMPLATE,
        )


class TimelineOrganizerWorker(QObject):
    ready = Signal(int)
    progress = Signal(int, int, str)
    finished = Signal(object)

    def __init__(self, *, plan=None, undo_manifest: str = "", recover_manifest: str = "") -> None:
        super().__init__()
        self.plan = plan
        self.undo_manifest = str(undo_manifest or "")
        self.recover_manifest = str(recover_manifest or "")
        self._canceled = False

    @Slot()
    def cancel(self) -> None:
        self._canceled = True

    @Slot()
    def run(self) -> None:
        total = 1
        if self.plan is not None:
            total = max(1, sum(1 for item in self.plan.entries if item.status == "ready") * 2)
        self.ready.emit(total)
        def callback(done: int, count: int, text: str) -> None:
            self.progress.emit(done, count, text)
        try:
            if self.recover_manifest:
                result = recover_timeline_rename_manifest(self.recover_manifest)
            elif self.undo_manifest:
                result = undo_timeline_rename_manifest(
                    self.undo_manifest,
                    cancel_check=lambda: self._canceled,
                    progress=callback,
                )
            else:
                result = apply_timeline_rename_plan(
                    self.plan,
                    cancel_check=lambda: self._canceled,
                    progress=callback,
                )
        except Exception as exc:
            result = TimelineRenameResult(errors=[str(exc)], canceled=self._canceled)
        self.finished.emit(result)


def latest_timeline_manifest(root: str | Path) -> Path | None:
    folder = Path(root)
    if not folder.is_dir():
        return None
    manifests = sorted(
        folder.glob("OnionProtocol_Timeline重命名记录_*.json"),
        key=lambda path: path.stat().st_mtime_ns,
        reverse=True,
    )
    return manifests[0] if manifests else None


__all__ = [
    "TimelineOrganizerOptionsDialog",
    "TimelineOrganizerWorker",
    "latest_timeline_manifest",
]
