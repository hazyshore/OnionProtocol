import unittest

from ui import mod_repository


class ModRepositoryPackageTests(unittest.TestCase):
    def test_public_api_is_explicit_and_callable(self):
        expected = {
            "ModCheckQueueWorker",
            "add_cards_to_mod_check_queue",
            "auto_load_zipmod_index_on_startup",
            "create_mod_check_queue_worker",
            "global_zipmod_index_available",
            "setup_koi_zipmod_page",
            "zipmod_repository_busy",
        }

        self.assertEqual(set(mod_repository.__all__), expected)
        for name in expected:
            self.assertTrue(callable(getattr(mod_repository, name)))


if __name__ == "__main__":
    unittest.main()
