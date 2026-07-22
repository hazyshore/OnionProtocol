from PySide6.QtWidgets import QApplication, QHeaderView

from app.i18n import configure_i18n
from app.main_window import AutoUnpackerApp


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
    finally:
        window.close()
        app.processEvents()
