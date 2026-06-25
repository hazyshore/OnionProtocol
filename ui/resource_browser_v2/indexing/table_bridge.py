from __future__ import annotations


def populate_card_table(page, report) -> None:
    """Compatibility no-op: v2 renders from report/index, not the hidden table."""
    del report
    try:
        page.koi_manage_selected_dependency_report = None
    except Exception:
        pass
