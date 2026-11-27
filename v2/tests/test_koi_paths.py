import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.koi_loader.paths import validate_game_root, validate_game_root_pair, validate_mod_repository


def _make_game_root(root: Path, executable: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / executable).write_text("", encoding="utf-8")
    for name in ("UserData", "abdata", "BepInEx", "mods"):
        (root / name).mkdir()
    return root


class KoiGamePathValidationTests(unittest.TestCase):
    def test_kk_root_requires_koikatu_exe(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            for name in ("UserData", "abdata", "BepInEx", "mods"):
                (root / name).mkdir()

            ok, message = validate_game_root(root, "kk")
            self.assertFalse(ok)
            self.assertIn("Koikatu.exe", message)

            (root / "Koikatu.exe").write_text("", encoding="utf-8")
            ok, message = validate_game_root(root, "kk")
            self.assertTrue(ok)
            self.assertEqual(message, "")

    def test_kks_root_requires_sunshine_exe(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "Koikatu"
            _make_game_root(root, "Koikatu.exe")

            ok, message = validate_game_root(root, "kks")
            self.assertFalse(ok)
            self.assertIn("KK", message)

            kks_root = _make_game_root(Path(raw_tmp) / "KKS", "KoikatsuSunshine.exe")
            ok, message = validate_game_root(kks_root, "kks")
            self.assertTrue(ok)
            self.assertEqual(message, "")

    def test_game_root_rejects_mixed_kk_and_kks_executables(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = _make_game_root(Path(raw_tmp), "Koikatu.exe")
            (root / "KoikatsuSunshine.exe").write_text("", encoding="utf-8")

            ok, message = validate_game_root(root, "kk")

            self.assertFalse(ok)
            self.assertIn("其他游戏启动文件", message)

    def test_game_root_rejects_common_subdirectory(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = _make_game_root(Path(raw_tmp) / "Koikatu", "Koikatu.exe")

            ok, message = validate_game_root(root / "UserData", "kk")

            self.assertFalse(ok)
            self.assertIn("子目录", message)

    def test_game_root_requires_expected_structure(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            (root / "Koikatu.exe").write_text("", encoding="utf-8")
            (root / "UserData").mkdir()
            (root / "abdata").mkdir()

            ok, message = validate_game_root(root, "kk")

            self.assertFalse(ok)
            self.assertIn("BepInEx", message)
            self.assertIn("mods", message)

    def test_game_roots_cannot_use_same_path(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = _make_game_root(Path(raw_tmp) / "Koikatu", "Koikatu.exe")

            ok, message = validate_game_root_pair(root, "kk", {"kks_root": str(root)})

            self.assertFalse(ok)
            self.assertIn("不能设置为同一个路径", message)

    def test_unreadable_game_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = _make_game_root(Path(raw_tmp), "Koikatu.exe")

            with patch("core.koi_loader.paths._can_read_directory", return_value=False):
                ok, message = validate_game_root(root, "kk")

            self.assertFalse(ok)
            self.assertIn("无法读取", message)

    def test_mod_repository_cannot_be_inside_game_root(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = _make_game_root(Path(raw_tmp) / "Koikatu", "Koikatu.exe")
            repo = root / "mods"

            ok, message = validate_mod_repository(repo, {"kk_root": str(root)})

            self.assertFalse(ok)
            self.assertIn("游戏目录内部", message)

    def test_mod_repository_cannot_duplicate_other_repository(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            repo = Path(raw_tmp) / "repo"
            repo.mkdir()

            ok, message = validate_mod_repository(
                repo,
                {"mod_repository": str(repo)},
                repository_key="mod_repository_2",
            )

            self.assertFalse(ok)
            self.assertIn("不能和主 Mod 仓库目录相同", message)

    def test_mod_repository_validation_infers_current_repository_key(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            repo = Path(raw_tmp) / "repo"
            repo.mkdir()

            ok, message = validate_mod_repository(repo, {"mod_repository": str(repo)})

            self.assertTrue(ok, message)


if __name__ == "__main__":
    unittest.main()
