from ui.resource_browser_v2.browser.operation_view import affected_keys_for_paths, key_is_affected
from ui.resource_browser_v2.browser.path_utils import path_key


def test_affected_keys_can_force_deleted_folder_paths():
    deleted_folder = r"D:\cards\folder"
    child = r"D:\cards\folder\card.png"

    file_keys, folder_keys = affected_keys_for_paths([], folder_paths=[deleted_folder])

    assert file_keys == frozenset()
    assert folder_keys == frozenset({path_key(deleted_folder)})
    assert key_is_affected(path_key(child), file_keys, folder_keys)


def test_affected_keys_distinguishes_files_from_forced_folders():
    card = r"D:\cards\card.png"
    folder = r"D:\cards\folder"

    file_keys, folder_keys = affected_keys_for_paths([card, folder], folder_paths=[folder])

    assert path_key(card) in file_keys
    assert path_key(folder) in folder_keys
    assert not key_is_affected(path_key(r"D:\cards\other.png"), file_keys, folder_keys)
