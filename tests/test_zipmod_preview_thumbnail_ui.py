import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QThread, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QTableWidget, QWidget

from core.koi_loader.zipmod_thumbnail import ZipmodThumbnailResult

from ui.mod_repository.preview import (
    ZIPMOD_PREVIEW_FULL_PATH_COLUMN,
    ZIPMOD_PREVIEW_GUID_COLUMN,
    ZIPMOD_PREVIEW_PATH_ROLE,
    ZIPMOD_PREVIEW_THUMBNAIL_COLUMN,
    ZIPMOD_PREVIEW_THUMBNAIL_STATUS_ROLE,
    _render_zipmod_preview_table,
    _ZipmodThumbnailService,
)


_app = QApplication.instance() or QApplication([])


class ZipmodPreviewThumbnailUiTests(unittest.TestCase):
    def test_background_result_is_applied_on_gui_thread(self):
        page = QWidget()
        loop = QEventLoop()
        callback_threads = []

        def apply_result(_page, _path, _result):
            callback_threads.append(QThread.currentThread())
            loop.quit()

        with (
            patch(
                "ui.mod_repository.preview.load_or_extract_zipmod_thumbnail",
                return_value=ZipmodThumbnailResult("example.zipmod", "no_preview"),
            ),
            patch(
                "ui.mod_repository.preview._apply_zipmod_thumbnail_result",
                side_effect=apply_result,
            ),
        ):
            service = _ZipmodThumbnailService(page)
            service.request("example.zipmod")
            QTimer.singleShot(3000, loop.quit)
            loop.exec()
            service.shutdown()

        self.assertEqual(callback_threads, [_app.thread()])

    def test_render_reserves_thumbnail_column_without_changing_path_roles(self):
        page = QWidget()
        page.koi_zipmod_preview_table = QTableWidget(0, 10, page)
        page.koi_zipmod_thumbnail_toggle = QCheckBox(page)
        page.koi_zipmod_thumbnail_toggle.setChecked(True)
        page.koi_zipmod_preview_render_signature = None
        page.koi_zipmod_thumbnail_generation = 0
        path = r"D:\Mods\example.zipmod"

        _render_zipmod_preview_table(
            page,
            [
                {
                    "source_label": "KK Mods",
                    "source_key": "kk_mods",
                    "guid": "example.guid",
                    "primary_guid": "example.guid",
                    "name": "Example",
                    "version": "1.0",
                    "author": "Author",
                    "enabled": True,
                    "file_name": "example.zipmod",
                    "relative_path": "Author/example.zipmod",
                    "path": path,
                    "search_blob": "example.guid example",
                }
            ],
        )

        table = page.koi_zipmod_preview_table
        thumbnail = table.item(0, ZIPMOD_PREVIEW_THUMBNAIL_COLUMN)
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.rowHeight(0), 58)
        self.assertEqual(
            thumbnail.data(ZIPMOD_PREVIEW_THUMBNAIL_STATUS_ROLE), "pending"
        )
        self.assertEqual(thumbnail.data(ZIPMOD_PREVIEW_PATH_ROLE), path)
        self.assertEqual(table.item(0, 1).text(), "KK Mods（游戏中）")
        self.assertEqual(table.item(0, ZIPMOD_PREVIEW_GUID_COLUMN).text(), "example.guid")
        self.assertEqual(table.item(0, ZIPMOD_PREVIEW_FULL_PATH_COLUMN).text(), path)


if __name__ == "__main__":
    unittest.main()
