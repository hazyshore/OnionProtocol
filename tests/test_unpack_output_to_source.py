import tempfile
import unittest
from pathlib import Path

from workers.unpack_worker import UnpackWorker


class UnpackOutputToSourceTests(unittest.TestCase):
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
