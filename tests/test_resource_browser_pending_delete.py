from ui.resource_browser_v2.browser.path_utils import path_key
from ui.resource_browser_v2.browser.pending_delete import (
    merge_pending_delete_scope,
    path_is_pending_delete,
    pending_delete_scope_for_paths,
    subtract_pending_delete_scope,
)


def test_pending_delete_scope_matches_exact_file():
    scope = pending_delete_scope_for_paths([r"D:\cards\a.png"])

    assert path_is_pending_delete(r"D:\cards\a.png", scope)
    assert not path_is_pending_delete(r"D:\cards\b.png", scope)


def test_pending_delete_scope_matches_folder_children(tmp_path):
    folder = tmp_path / "cards"
    child = folder / "sub" / "a.png"
    child.parent.mkdir(parents=True)
    child.write_text("card", encoding="utf-8")

    scope = pending_delete_scope_for_paths([folder])

    assert path_is_pending_delete(folder, scope)
    assert path_is_pending_delete(child, scope)
    assert not path_is_pending_delete(tmp_path / "other.png", scope)


def test_pending_delete_scope_can_merge_and_subtract():
    first = pending_delete_scope_for_paths([r"D:\cards\a.png"])
    second = pending_delete_scope_for_paths([r"D:\cards\b.png"])

    merged = merge_pending_delete_scope(first, second)
    remaining = subtract_pending_delete_scope(merged, first)

    assert path_key(r"D:\cards\a.png") not in remaining.file_keys
    assert path_key(r"D:\cards\b.png") in remaining.file_keys
