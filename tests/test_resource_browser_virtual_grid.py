from ui.resource_browser_virtual_grid import GridScrollAnchor, scroll_value_for_anchor


def test_scroll_value_for_anchor_uses_new_row_index():
    anchor = GridScrollAnchor(key="card-b", row_index=10, offset_px=35, scroll_value=2035)

    value = scroll_value_for_anchor(anchor, {"card-b": 14}, 200, 5000)

    assert value == 2835


def test_scroll_value_for_anchor_falls_back_to_scroll_value_when_key_missing():
    anchor = GridScrollAnchor(key="missing", row_index=10, offset_px=35, scroll_value=2035)

    value = scroll_value_for_anchor(anchor, {"card-b": 14}, 200, 5000)

    assert value == 2035


def test_scroll_value_for_anchor_clamps_to_maximum():
    anchor = GridScrollAnchor(key="card-b", row_index=10, offset_px=35, scroll_value=2035)

    value = scroll_value_for_anchor(anchor, {"card-b": 14}, 200, 2400)

    assert value == 2400
