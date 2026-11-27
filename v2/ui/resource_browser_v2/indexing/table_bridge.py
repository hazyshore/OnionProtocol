# 卡片浏览器旧表格桥接：保留旧调用入口但不再填充隐藏表格。
from __future__ import annotations


# 这个函数块负责处理populate卡片table，保持旧扫描数据和 v2 索引服务一致。
def populate_card_table(page, report) -> None:
    """Compatibility no-op: v2 renders from report/index, not the hidden table."""
    del report
    try:
        page.koi_manage_selected_dependency_report = None
    except Exception:
        pass
