import unittest

from ui.pages.settings_page import _mod_repository_risky_location_reason


class ModRepositoryLocationWarningTests(unittest.TestCase):
    def test_warns_for_common_user_folders(self):
        self.assertEqual(_mod_repository_risky_location_reason(r"D:\桌面"), "desktop")
        self.assertEqual(_mod_repository_risky_location_reason(r"C:\Users\Example\Desktop"), "desktop")
        self.assertEqual(_mod_repository_risky_location_reason(r"C:\Users\Example\Downloads"), "downloads")
        self.assertEqual(_mod_repository_risky_location_reason(r"C:\Users\Example\Documents"), "documents")

    def test_allows_dedicated_folder_under_desktop(self):
        self.assertEqual(_mod_repository_risky_location_reason(r"D:\桌面\仓库"), "")

    def test_warns_for_drive_root(self):
        self.assertEqual(_mod_repository_risky_location_reason(r"D:\\"), "drive_root")


if __name__ == "__main__":
    unittest.main()
