import unittest

from ui import mod_repository
from ui import mod_completion


class ModRepositoryPackageTests(unittest.TestCase):
    def test_public_api_is_explicit_and_callable(self):
        expected = {
            "auto_load_zipmod_index_on_startup",
            "global_zipmod_index_available",
            "setup_koi_zipmod_page",
            "zipmod_repository_busy",
        }

        self.assertEqual(set(mod_repository.__all__), expected)
        for name in expected:
            self.assertTrue(callable(getattr(mod_repository, name)))

    def test_mod_completion_public_api_is_explicit_and_callable(self):
        expected = {
            "ModCheckQueueWorker",
            "add_cards_to_mod_check_queue",
            "create_mod_check_queue_worker",
            "open_mod_completion_page",
            "setup_mod_completion_page",
        }

        self.assertEqual(set(mod_completion.__all__), expected)
        for name in expected:
            self.assertTrue(callable(getattr(mod_completion, name)))


if __name__ == "__main__":
    unittest.main()
