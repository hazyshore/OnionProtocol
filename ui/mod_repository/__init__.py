"""Stable public entry points for the Mod repository UI."""


def setup_koi_zipmod_page(window):
    from ui.mod_repository.page import setup_koi_zipmod_page as setup_page

    return setup_page(window)


def auto_load_zipmod_index_on_startup(window, force=False):
    from ui.mod_repository.preview import auto_load_zipmod_index_on_startup as load

    return load(window, force=force)


def global_zipmod_index_available(window, force=False):
    from ui.mod_repository.state import global_zipmod_index_available as available

    return available(window, force=force)


def zipmod_repository_busy(window):
    from ui.mod_repository.state import zipmod_repository_busy as busy

    return busy(window)


__all__ = [
    "auto_load_zipmod_index_on_startup",
    "global_zipmod_index_available",
    "setup_koi_zipmod_page",
    "zipmod_repository_busy",
]
