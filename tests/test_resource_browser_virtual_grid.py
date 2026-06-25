from ui.resource_browser_v2.browser.virtual_grid import GridScrollAnchor, scroll_value_for_anchor, visible_grid_window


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


def test_visible_grid_window_clamps_to_row_count():
    window = visible_grid_window(
        scroll_y=950,
        viewport_height=200,
        row_height=100,
        row_count=10,
        buffer_rows=2,
        thumb_buffer_rows=1,
    )

    assert window.start == 7
    assert window.end == 10
    assert window.thumb_start == 8
    assert window.thumb_end == 10
