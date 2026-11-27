import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workers.unpack_worker import UnpackWorker


class UnpackOutputToSourceTests(unittest.TestCase):
    def test_folder_drop_relative_groups_preserve_parent_hierarchy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloads = root / "Downloads"
            nested = downloads / "Alucid" / "Alucid(1)" / "25"
            nested.mkdir(parents=True)
            archive = nested / "1.mp4"
            archive.write_bytes(b"test")
            direct = root / "direct.zip"
            direct.write_bytes(b"test")
            output = root / "output"

            worker = UnpackWorker(
                "WinRAR.exe",
                [str(archive), str(direct)],
                str(output),
                [],
                False,
                False,
                "7z.exe",
                relative_output_paths={
                    str(archive): str(Path("Alucid") / "Alucid(1)" / "25"),
                },
            )

            groups = worker.relative_output_groups()

            self.assertEqual(groups[0]["output_dir"], (output / "Alucid" / "Alucid(1)" / "25").resolve())
            self.assertEqual(groups[0]["files"], [str(archive)])
            self.assertEqual(groups[1]["output_dir"], output.resolve())
            self.assertEqual(groups[1]["files"], [str(direct)])

    def test_relative_output_group_rejects_parent_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "archive.zip"
            archive.write_bytes(b"test")
            output = root / "output"
            worker = UnpackWorker(
                "WinRAR.exe",
                [str(archive)],
                str(output),
                [],
                False,
                False,
                "7z.exe",
                relative_output_paths={str(archive): str(Path("..") / "outside")},
            )

            self.assertEqual(worker.relative_output_groups()[0]["output_dir"], output.resolve())

    def test_run_uses_relative_batches_when_folder_metadata_exists(self):
        worker = UnpackWorker(
            "WinRAR.exe",
            [r"D:\Downloads\Alucid\archive.mp4"],
            r"D:\output",
            [],
            False,
            False,
            "7z.exe",
            relative_output_paths={
                r"D:\Downloads\Alucid\archive.mp4": "Alucid",
            },
        )

        with patch.object(worker, "run_relative_output_batches") as run_batches:
            worker.run()

        run_batches.assert_called_once_with()

    def test_source_output_groups_keep_inputs_with_their_parent_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first_dir = root / "first"
            second_dir = root / "second"
            first_dir.mkdir()
            second_dir.mkdir()
            files = [
                first_dir / "a.zip",
                second_dir / "b.zip",
                first_dir / "c.7z",
            ]
            for file_path in files:
                file_path.write_bytes(b"test")

            worker = UnpackWorker(
                "WinRAR.exe",
                [str(path) for path in files],
                str(root / "configured-output"),
                [],
                False,
                False,
                "7z.exe",
                output_to_source=True,
            )

            groups = worker.source_output_groups()

            self.assertEqual(
                [group["output_dir"] for group in groups],
                [first_dir.resolve(), second_dir.resolve()],
            )
            self.assertEqual(groups[0]["files"], [str(files[0]), str(files[2])])
            self.assertEqual(groups[1]["files"], [str(files[1])])

    def test_source_batch_worker_uses_source_directory_without_recursing(self):
        worker = UnpackWorker(
            "WinRAR.exe",
            [r"D:\source\archive.zip"],
            r"D:\configured-output",
            ["pw"],
            False,
            True,
            "7z.exe",
            image_key_path=r"D:\key.png",
            output_to_source=True,
        )

        child = worker.create_source_batch_worker(worker.file_queue, Path(r"D:\source"))

        self.assertEqual(Path(child.output_dir), Path(r"D:\source"))
        self.assertFalse(child.output_to_source)
        self.assertEqual(child.passwords, ["pw"])
        self.assertTrue(child.keep_temp)
        self.assertEqual(child.image_key_path, r"D:\key.png")


if __name__ == "__main__":
    unittest.main()
