from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication, QFrame, QHeaderView, QPushButton, QWidget

from app.i18n import configure_i18n
from app.main_window import AutoUnpackerApp
from ui.resource_browser_v2.browser.flow import ResourceFlowLayout
from ui.themes import DEFAULT_THEME_ID, load_theme


def test_character_editor_exposes_kkex_and_texture_tabs():
    configure_i18n("zh-CN")
    app = QApplication.instance() or QApplication([])
    window = AutoUnpackerApp()
    try:
        tabs = window.koi_editor_tabs
        labels = [tabs.tabText(index) for index in range(tabs.count())]
        assert labels[-2:] == ["KKEx 插件数据", "贴图"]
        assert window.koi_editor_kkex_tree.objectName() == "KoiEditorKKExTree"
        assert window.koi_editor_kkex_tree.viewport().objectName() == "KoiEditorKKExViewport"
        window.resize(1500, 900)
        window.show()
        window.content_stack.setCurrentWidget(window.tab_koi_editor)
        tabs.setCurrentWidget(window.koi_editor_kkex_view)
        app.processEvents()
        app.processEvents()
        header = window.koi_editor_kkex_tree.header()
        viewport_width = window.koi_editor_kkex_tree.viewport().width()
        assert abs(header.sectionSize(0) / viewport_width - 0.68) < 0.02
        assert abs(header.sectionSize(1) / viewport_width - 0.08) < 0.02
        assert abs(header.sectionSize(2) / viewport_width - 0.08) < 0.02
        assert header.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive
        assert header.sectionResizeMode(3) == QHeaderView.ResizeMode.Stretch
        assert window.koi_editor_kkex_splitter.objectName() == "KoiEditorKKExSplitter"
        assert window.koi_editor_kkex_splitter.handleWidth() == 8
        top_size, detail_size = window.koi_editor_kkex_splitter.sizes()
        assert top_size >= detail_size * 3
        assert window.koi_editor_texture_view.objectName() == "KoiEditorTexturePanel"
        texture_tabs = window.koi_editor_texture_tabs
        texture_labels = [texture_tabs.tabText(index) for index in range(texture_tabs.count())]
        assert texture_labels == ["卡内图片", "MaterialEditor 贴图", "KSOX 贴图"]
        assert isinstance(window.koi_editor_embedded_grid, ResourceFlowLayout)
        for index in range(texture_tabs.count()):
            scroll = texture_tabs.widget(index)
            assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff

        # The fixed-height read/write buttons retain a local radius for rounded
        # themes, while hard-edge themes get their shape from the global theme.
        fields_header = window.findChild(QWidget, "KoiEditorFieldsHeader")
        assert fields_header is not None
        fields_buttons = fields_header.findChildren(QPushButton)
        assert len(fields_buttons) == 4
        theme_root = Path(__file__).resolve().parents[2]
        window.current_theme = load_theme(DEFAULT_THEME_ID, theme_root)
        window.apply_dark_theme()
        assert all("border-radius: 14px" in button.styleSheet() for button in fields_buttons)
        window.apply_responsive_ui_scale(1.38)
        assert all("border-radius: 14px" in button.styleSheet() for button in fields_buttons)
        window.current_theme = load_theme(theme_root / "themes" / "cyberpunk_2077.json", theme_root)
        window.apply_dark_theme()
        assert all(button.styleSheet() == "" for button in fields_buttons)
        window.current_theme = load_theme(DEFAULT_THEME_ID, theme_root)
        window.apply_dark_theme()
        assert all("border-radius: 14px" in button.styleSheet() for button in fields_buttons)
    finally:
        window.close()
        app.processEvents()


def test_texture_flow_recalculates_columns_for_available_width():
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    layout = ResourceFlowLayout(
        host,
        horizontal_spacing=12,
        vertical_spacing=12,
        preferred_item_width=220,
        fill_rows=True,
        max_columns=5,
    )
    layout.setContentsMargins(0, 0, 0, 0)
    cards = []
    for _index in range(6):
        card = QFrame(host)
        card.setMinimumSize(190, 240)
        layout.addWidget(card)
        cards.append(card)

    host.resize(700, 1000)
    host.show()
    app.processEvents()
    layout.setGeometry(QRect(0, 0, 460, 1000))
    narrow_columns = len({card.x() for card in cards})
    assert narrow_columns == 2
    assert max(card.geometry().right() for card in cards) < 460

    layout.setGeometry(QRect(0, 0, 700, 1000))
    wide_columns = len({card.x() for card in cards})
    assert wide_columns == 3
    assert max(card.geometry().right() for card in cards) < 700
    host.close()
    app.processEvents()
