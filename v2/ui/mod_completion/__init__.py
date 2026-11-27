"""Public entry points for the Mod completion workflow."""

from ui.mod_completion.check_queue import (
    ModCheckQueueWorker,
    add_cards_to_mod_check_queue,
    create_mod_check_queue_worker,
)


def setup_mod_completion_page(window):
    from ui.mod_completion.page import setup_mod_completion_page as setup_page

    return setup_page(window)


def open_mod_completion_page(window):
    from ui.mod_completion.page import open_mod_completion_page as open_page

    return open_page(window)

__all__ = [
    "ModCheckQueueWorker",
    "add_cards_to_mod_check_queue",
    "create_mod_check_queue_worker",
    "open_mod_completion_page",
    "setup_mod_completion_page",
]
