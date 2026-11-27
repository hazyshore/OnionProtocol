from ui.resource_browser_v2.browser.path_utils import path_key
from ui.resource_browser_v2.browser.view_state import (
    OperationMutation,
    OperationPathChange,
    OperationViewPolicy,
    ResourceBrowserViewState,
    selection_after_mutation,
)


def test_selection_after_delete_removes_deleted_keys_without_changing_filter():
    deleted = r"D:\cards\a.png"
    kept = r"D:\cards\b.png"
    state = ResourceBrowserViewState(
        filter_data=("category", "all"),
        selected_keys=(path_key(deleted), path_key(kept)),
        current_key=path_key(deleted),
    )
    mutation = OperationMutation.from_deleted([deleted])

    selected, current = selection_after_mutation(state, mutation)

    assert selected == {path_key(kept)}
    assert current == ""
    assert state.filter_data == ("category", "all")


def test_selection_after_rename_remaps_selected_and_current_key():
    old = r"D:\cards\old.png"
    new = r"D:\cards\new.png"
    state = ResourceBrowserViewState(
        selected_keys=(path_key(old),),
        current_key=path_key(old),
    )
    mutation = OperationMutation(renamed_paths=(OperationPathChange(old, new),))

    selected, current = selection_after_mutation(state, mutation)

    assert selected == {path_key(new)}
    assert current == path_key(new)


def test_selection_after_copy_can_select_new_items_when_policy_requests_it():
    source = r"D:\cards\a.png"
    copied = r"D:\target\a.png"
    state = ResourceBrowserViewState(selected_keys=(), current_key="")
    mutation = OperationMutation(copied_paths=(OperationPathChange(source, copied),))

    selected, current = selection_after_mutation(state, mutation, select_new_items=True)

    assert selected == {path_key(copied)}
    assert current == path_key(copied)


def test_view_policy_factories_make_intent_explicit():
    assert OperationViewPolicy.preserve().mode == "preserve"

    select = OperationViewPolicy.select_folder(r"D:\cards")
    assert select.mode == "select_folder"
    assert select.folder == r"D:\cards"

    assert OperationViewPolicy.category_all().mode == "category_all"
