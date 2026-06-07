VALUE_TEXT_COLOR = "#B4D2FF"
CARD_TITLE_COLOR = "#D9B9FF"


def _base_dark_stylesheet():
    return """
            QMainWindow {
                background-color: transparent;
            }
            QWidget#RootWidget {
                background-color: transparent;
                color: #f8f8f2;
                font-family: 'Microsoft YaHei';
                font-size: 11px;
            }
            QFrame#WindowShell {
                background-color: #1e1f29;
                border: 1px solid #2f3142;
                border-radius: 16px;
            }
            QFrame#WindowShell[isMaximized="true"] {
                border: none;
                border-radius: 0px;
            }
            QLabel {
                color: #f8f8f2;
                background: transparent;
            }
            QLabel#TaskProgressLabel {
                color: #dfe4ff;
                font-weight: 700;
                padding: 2px 4px;
            }
            QProgressBar#TaskProgressBar {
                min-height: 16px;
                max-height: 16px;
                border: 1px solid #3b4260;
                border-radius: 8px;
                background-color: #171923;
                color: #f8f8f2;
                text-align: center;
                font-size: 10px;
                font-weight: 700;
            }
            QProgressBar#TaskProgressBar::chunk {
                border-radius: 7px;
                background-color: #50fa7b;
            }
            QToolTip {
                color: #f8f8f2;
                background-color: #1f2029;
                border: 1px solid #44475a;
                border-radius: 6px;
                padding: 6px 8px;
            }

            QDialog, QMessageBox {
                background-color: #282a36;
                color: #f8f8f2;
                font-family: 'Microsoft YaHei';
                font-size: 13px;
            }
            QMessageBox QLabel,
            QDialog QLabel {
                color: #f8f8f2;
                background: transparent;
            }
            QMessageBox QPushButton,
            QDialog QPushButton {
                background-color: #3b3e51;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 7px 14px;
                font-size: 11px;
                font-weight: 700;
                min-width: 68px;
            }
            QMessageBox QPushButton:hover,
            QDialog QPushButton:hover {
                background-color: #44475a;
                color: #ffffff;
            }
            QMessageBox QPushButton:pressed,
            QDialog QPushButton:pressed {
                background-color: #343746;
            }

            QFrame#TopBar {
                background-color: #21252b;
                border-top-left-radius: 16px;
                border-top-right-radius: 16px;
                border-bottom: 1px solid #191a21;
            }
            QFrame#TopBar[isMaximized="true"] {
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
            }
            QFrame#TitleBrandBox {
                background: #21252b;
                border: none;
                border-top-left-radius: 16px;
            }
            QFrame#TitleBrandBox[isMaximized="true"] {
                border-top-left-radius: 0px;
            }
            QFrame#TitleLogoFrame {
                background-color: #343241;
                border: 2px solid #4a4264;
                border-radius: 22px;
            }
            QLabel#TitleIcon {
                background: transparent;
                color: #bd93f9;
                font-size: 12px;
                font-weight: 900;
            }
            QFrame#TitleBrandText {
                background: transparent;
                border: none;
            }
            QFrame#TitleMainArea {
                background: #21252b;
                border: none;
                border-top-right-radius: 16px;
            }
            QFrame#TitleMainArea[isMaximized="true"] {
                border-top-right-radius: 0px;
            }
            QLabel#BrandTitleLabel {
                color: #f8f8f2;
                background: transparent;
                font-size: 13px;
                font-weight: 800;
            }
            QLabel#BrandSubtitleLabel {
                color: #bd93f9;
                background: transparent;
                font-size: 11px;
                font-weight: 600;
            }
            QLabel#WindowTitleLabel {
                color: #f8f8f2;
                font-size: 13px;
                font-weight: 600;
                background: transparent;
            }
            QFrame#TitlePageGroup {
                background: transparent;
                border: none;
            }
            QFrame#TitlePageAccent {
                background-color: #ff79c6;
                border: none;
                border-radius: 2px;
            }
            QFrame#TitlePageTextBox {
                background: transparent;
                border: none;
            }
            QLabel#TitlePageTitleLabel {
                color: #f8f8f2;
                background: transparent;
            }
            QLabel#TitlePageSubtitleLabel {
                color: #8b91a8;
                background: transparent;
            }
            QFrame#CardBrowserTitleToolbar {
                background: transparent;
                border: none;
            }
            QPushButton#CardBrowserTitleIconButton {
                background-color: transparent;
                color: #f8f8f2;
                border: none;
                border-radius: 6px;
                padding: 0px;
                font-size: 18px;
                font-weight: 700;
            }
            QLabel#CardBrowserTitleText {
                color: #f8f8f2;
                background: transparent;
                font-size: 15px;
                font-weight: 900;
            }
            QFrame#CardBrowserTitleSeparator {
                background-color: #343746;
                border: none;
            }
            QLabel#CardBrowserTitleLibrary {
                color: #f8f8f2;
                background: transparent;
                font-size: 13px;
                font-weight: 800;
            }
            QPushButton#CardBrowserTitleUserDataButton {
                background-color: #3a3d52;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 0px 14px;
                font-size: 12px;
                font-weight: 800;
            }
            QPushButton#CardBrowserTitleUserDataButton:hover {
                background-color: #454961;
                color: #ffffff;
            }
            QPushButton#CardBrowserTitleUserDataButton:pressed {
                background-color: #303348;
            }
            QFrame#CardBrowserTitleThumbControl {
                background-color: transparent;
                border: none;
                border-radius: 0px;
            }
            QPushButton#CardBrowserTitleThumbButton {
                background-color: transparent;
                color: #7f838c;
                border: none;
                border-radius: 0px;
                padding: 0px;
                font-size: 16px;
                font-weight: 700;
            }
            QPushButton#CardBrowserTitleThumbButton:hover {
                background-color: transparent;
                color: #ffffff;
            }
            QSlider#CardBrowserTitleThumbSlider::groove:horizontal {
                background: #55575d;
                height: 3px;
                border-radius: 1px;
            }
            QSlider#CardBrowserTitleThumbSlider::sub-page:horizontal {
                background: #55575d;
                height: 3px;
                border-radius: 1px;
            }
            QSlider#CardBrowserTitleThumbSlider::add-page:horizontal {
                background: #55575d;
                height: 3px;
                border-radius: 1px;
            }
            QSlider#CardBrowserTitleThumbSlider::handle:horizontal {
                background: #f8f8f8;
                border: none;
                width: 14px;
                height: 14px;
                margin: -6px 0px;
                border-radius: 7px;
            }
            QLineEdit#CardBrowserTitleSearch {
                background-color: #1b1d26;
                color: #f8f8f2;
                border: 1px solid #343746;
                border-radius: 8px;
                padding: 6px 10px;
                selection-background-color: #4f7ac4;
            }
            QLineEdit#CardBrowserTitleSearch:focus {
                border-color: #6272a4;
            }
            QPushButton#TitleBarButton, QPushButton#TitleBarCloseButton {
                background-color: transparent;
                border: none;
                border-radius: 6px;
                color: #d7dce9;
                font-size: 16px;
                font-weight: 800;
                padding: 0px;
            }
            QPushButton#TitleBarButton:hover {
                background-color: #343746;
                color: #ffffff;
            }
            QPushButton#TitleBarCloseButton:hover {
                background-color: #ff5555;
                color: #ffffff;
            }
            QFrame#AppBody {
                background-color: #1e1f29;
                border-bottom-left-radius: 16px;
                border-bottom-right-radius: 16px;
            }
            QFrame#AppBody[isMaximized="true"] {
                border-bottom-left-radius: 0px;
                border-bottom-right-radius: 0px;
            }
            QFrame#LeftMenu {
                background-color: #1b1d29;
                border-right: 1px solid #2a2d3d;
                border-bottom-left-radius: 16px;
            }
            QFrame#LeftMenu[isMaximized="true"] {
                border-bottom-left-radius: 0px;
            }
            QPushButton#SideMenuButton {
                background-color: transparent;
                color: #c5cce0;
                border: 1px solid transparent;
                border-left: 3px solid transparent;
                border-radius: 8px;
                padding: 8px 9px 8px 8px;
                text-align: left;
                font-size: 13px;
                font-weight: 760;
            }
            QPushButton#SideMenuButton:hover {
                background-color: #242633;
                color: #edf2ff;
                border-color: #303448;
                border-left-color: #606a86;
            }
            QPushButton#SideMenuButton:checked {
                background-color: #303448;
                color: #ffffff;
                border-color: #444a61;
                border-left-color: #ff79c6;
            }
            QPushButton#SideMenuButton:checked:hover {
                background-color: #34384a;
                border-color: #525a72;
                border-left-color: #ff92d0;
            }
            QPushButton#SideMenuUtilityButton {
                background-color: transparent;
                color: #9aa4b2;
                border: 1px solid transparent;
                border-left: 3px solid transparent;
                border-radius: 8px;
                padding: 8px 9px 8px 8px;
                text-align: left;
                font-size: 12px;
                font-weight: 760;
            }
            QPushButton#SideMenuUtilityButton:hover {
                background-color: #242633;
                color: #d7e1f2;
                border-color: #303448;
            }

            QPushButton#CleanLogButton {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 7px;
                padding: 0px;
                margin: 0px;
            }
            QPushButton#CleanLogButton:hover {
                background-color: #343746;
                border: 1px solid #4b4f66;
            }
            QPushButton#CleanLogButton:pressed {
                background-color: #2b2d3a;
                border: 1px solid #bd93f9;
            }

            QFrame#RightPanel {
                background-color: #1e1f29;
                border-bottom-right-radius: 16px;
            }
            QFrame#RightPanel[isMaximized="true"] {
                border-bottom-right-radius: 0px;
            }
            QScrollArea#ContentScrollArea {
                background: transparent;
                border: none;
            }
            QScrollArea#ContentScrollArea > QWidget > QWidget {
                background: transparent;
            }
            QScrollArea#KoiModelScrollArea,
            QScrollArea#KoiModelScrollArea > QWidget,
            QWidget#KoiModelScrollContent {
                background-color: #1e1f29;
                border: none;
            }
            QFrame#CurrentPageHeader {
                background: transparent;
            }
            QFrame#CurrentPageTextBox {
                background: transparent;
                border: none;
            }
            QFrame#PageHeaderAccent {
                background-color: #ff79c6;
                border-radius: 3px;
                min-height: 42px;
                max-width: 5px;
            }
            QLabel#CurrentPageTitle {
                color: #f8f8f2;
                background: transparent;
                font-size: 22px;
                font-weight: 800;
            }
            QLabel#CurrentPageSubtitle {
                color: #8b91a8;
                background: transparent;
                font-size: 12px;
            }
            QFrame#ContentFrame {
                background-color: transparent;
                border: none;
            }
            QStackedWidget#ContentStack {
                background-color: transparent;
                border: none;
            }
            QWidget#UnpackPackPage,
            QWidget#UnpackToolPane,
            QWidget#PackToolPane {
                background-color: transparent;
                border: none;
            }
            QFrame#UnpackPackSeparator {
                background-color: #35384a;
                border: none;
                min-width: 1px;
                max-width: 1px;
            }
            QFrame#PageHeader {
                background-color: #242631;
                border: 1px solid #303241;
                border-radius: 8px;
            }
            QLabel#PageSectionTitle {
                color: #f8f8f2;
                background: transparent;
                font-size: 15px;
                font-weight: 800;
            }
            QLabel#PageSectionSubtitle {
                color: #8b91a8;
                background: transparent;
                font-size: 12px;
            }
            QLabel#PlainSectionTitle,
            QLabel#CardTitle {
                color: #D9B9FF;
                background: transparent;
                font-size: 15px;
                font-weight: 800;
                padding: 0px;
            }
            QLabel#SettingsTitle {
                color: #f8f8f2;
                background: transparent;
                font-size: 15px;
                font-weight: 800;
            }
            QLabel#SettingsText {
                color: #cfd3e6;
                background: transparent;
                font-size: 10px;
            }


            QFrame#ToolStatusRow {
                background: transparent;
                border: none;
            }
            QLabel#ToolNameLabel {
                color: #f8f8f2;
                background: transparent;
                font-size: 11px;
                font-weight: 800;
            }
            QLabel#ToolStatusOk {
                color: #50fa7b;
                background: transparent;
                font-size: 10px;
                font-weight: 800;
            }
            QLabel#ToolStatusWarn {
                color: #f1fa8c;
                background: transparent;
                font-size: 10px;
                font-weight: 800;
            }
            QLabel#ToolStatusMissing {
                color: #ff79c6;
                background: transparent;
                font-size: 12px;
                font-weight: 800;
            }
            QLabel#ToolDetailLabel {
                color: #cfd3e6;
                background: transparent;
                font-size: 10px;
            }
            QLabel#ToolHintLabel {
                color: #8b91a8;
                background: transparent;
                font-size: 10px;
                padding-top: 2px;
            }
            QLabel#AboutAppIcon {
                color: #bd93f9;
                background: transparent;
                font-size: 24px;
                font-weight: 900;
            }

            QGroupBox {
                background-color: #282a36;
                border: 1px solid #343746;
                border-radius: 8px;
                margin-top: 0px;
                padding: 0px;
                color: #f8f8f2;
                font-weight: 700;
            }
            QGroupBox::title {
                color: transparent;
                background: transparent;
                height: 0px;
                padding: 0px;
                margin: 0px;
            }
            QGroupBox QLabel {
                color: #f8f8f2;
                background: transparent;
            }
            QGroupBox#KoiSharePanel,
            QGroupBox#KoiShareQueuePanel {
                background-color: #242633;
                border: 1px solid #303448;
                border-radius: 8px;
                margin-top: 0px;
                padding: 0px;
            }
            QGroupBox#KoiSharePanel:hover,
            QGroupBox#KoiShareQueuePanel:hover {
                border-color: #3a4057;
            }
            QGroupBox#KoiSharePanel QLabel#CardTitle,
            QGroupBox#KoiShareQueuePanel QLabel#CardTitle {
                color: #e8ddff;
                font-size: 15px;
                font-weight: 900;
                padding-bottom: 1px;
            }
            QGroupBox#KoiShareQueuePanel QLabel#QueueCountBadge {
                color: #B4D2FF;
                background-color: #303448;
                border: 1px solid #3b4260;
                border-radius: 8px;
                padding: 2px 8px;
                font-size: 10px;
                font-weight: 800;
            }
            QGroupBox#KoiSharePanel QLabel#ToolHintLabel,
            QGroupBox#KoiShareQueuePanel QLabel#ToolHintLabel {
                color: #8f98b3;
            }
            QGroupBox#KoiShareQueuePanel {
                background-color: #222431;
            }
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton {
                background-color: #303448;
                color: #e8ddff;
                border: 1px solid #454b66;
                border-radius: 8px;
                padding: 0px 14px;
                font-size: 11px;
                font-weight: 800;
                min-width: 112px;
            }
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:hover,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:hover {
                background-color: #3b4260;
                color: #ffffff;
                border-color: #5b6385;
            }
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:pressed,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:pressed {
                background-color: #292d3e;
            }
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:disabled,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:disabled {
                color: #8f98b3;
                background-color: #282b3a;
                border-color: #363b51;
            }

            QWidget#SettingsPage QLineEdit,
            QWidget#SettingsPage QComboBox,
            QWidget#SettingsPage QSpinBox {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QWidget#SettingsPage QLineEdit:hover,
            QWidget#SettingsPage QComboBox:hover,
            QWidget#SettingsPage QSpinBox:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QWidget#SettingsPage QLineEdit:focus,
            QWidget#SettingsPage QComboBox:focus,
            QWidget#SettingsPage QSpinBox:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QWidget#SettingsPage QLineEdit:disabled,
            QWidget#SettingsPage QComboBox:disabled,
            QWidget#SettingsPage QSpinBox:disabled {
                background-color: #1a1c25;
                border-color: #2b2f3f;
                color: #717a96;
            }
            QWidget#SettingsPage QLineEdit[readOnly="true"] {
                background-color: #1b1d29;
                color: #a9bdf1;
            }
            QWidget#SettingsPage QLineEdit::placeholder {
                color: #707b99;
            }
            QWidget#SettingsPage QComboBox {
                padding-right: 28px;
                min-height: 20px;
            }
            QWidget#SettingsPage QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid #303448;
                background: transparent;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QWidget#SettingsPage QComboBox::drop-down:hover {
                background-color: #252837;
                border-left-color: #4d5570;
            }
            QWidget#SettingsPage QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #d9b9ff;
                margin-right: 8px;
            }
            QWidget#SettingsPage QComboBox:focus::down-arrow,
            QWidget#SettingsPage QComboBox:hover::down-arrow {
                border-top-color: #ff79c6;
            }
            QWidget#SettingsPage QComboBox QAbstractItemView {
                background-color: #1b1d29;
                color: #d7e1f2;
                border: 1px solid #4a5068;
                border-radius: 6px;
                padding: 4px;
                outline: 0px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#SettingsPage QComboBox QAbstractItemView::item {
                min-height: 24px;
                padding: 5px 9px;
                border-radius: 4px;
            }
            QWidget#SettingsPage QComboBox QAbstractItemView::item:hover,
            QWidget#SettingsPage QComboBox QAbstractItemView::item:selected {
                background-color: #343044;
                color: #ffffff;
            }
            QWidget#SettingsPage QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#SettingsPage QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QWidget#SettingsPage QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#SettingsPage QPushButton:disabled {
                background-color: #272a38;
                border-color: #303448;
                color: #747c95;
            }
            QWidget#AboutPage QLabel#SettingsTitle {
                color: #e8ddff;
                font-size: 15px;
                font-weight: 900;
            }
            QWidget#AboutPage QLabel#SettingsText {
                color: #cfd7f2;
                font-size: 10px;
            }
            QWidget#AboutPage QLabel#ToolNameLabel {
                color: #edf2ff;
            }
            QWidget#AboutPage QLabel#ToolDetailLabel {
                color: #c4cce2;
            }
            QWidget#AboutPage QLabel#ToolHintLabel {
                color: #8f98b3;
            }
            QWidget#AboutPage QLabel#AboutAppIcon {
                color: #d9b9ff;
            }
            QWidget#LogPage QLineEdit {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QWidget#LogPage QLineEdit:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QWidget#LogPage QLineEdit:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QWidget#LogPage QLineEdit::placeholder {
                color: #707b99;
            }
            QWidget#LogPage QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#LogPage QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QWidget#LogPage QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#LogPage QPushButton#CleanLogButton {
                background-color: #303448;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 0px;
                margin: 0px;
            }
            QWidget#LogPage QPushButton#CleanLogButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
            }
            QWidget#LogPage QPushButton#CleanLogButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#LogPage QTextEdit#LogConsole {
                background-color: #1a1b24;
                border: 1px solid #292d3d;
                border-radius: 8px;
                color: #b8f5c7;
                font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei';
                font-size: 10px;
                padding: 8px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#KoiScenePage QLineEdit,
            QWidget#KoiScenePage QComboBox,
            QWidget#KoiScenePage QSpinBox,
            QWidget#KoiZipmodPage QLineEdit,
            QWidget#KoiZipmodPage QComboBox,
            QWidget#KoiZipmodPage QSpinBox {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QWidget#KoiScenePage QLineEdit:hover,
            QWidget#KoiScenePage QComboBox:hover,
            QWidget#KoiScenePage QSpinBox:hover,
            QWidget#KoiZipmodPage QLineEdit:hover,
            QWidget#KoiZipmodPage QComboBox:hover,
            QWidget#KoiZipmodPage QSpinBox:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QWidget#KoiScenePage QLineEdit:focus,
            QWidget#KoiScenePage QComboBox:focus,
            QWidget#KoiScenePage QSpinBox:focus,
            QWidget#KoiZipmodPage QLineEdit:focus,
            QWidget#KoiZipmodPage QComboBox:focus,
            QWidget#KoiZipmodPage QSpinBox:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QWidget#KoiScenePage QLineEdit::placeholder,
            QWidget#KoiZipmodPage QLineEdit::placeholder {
                color: #707b99;
            }
            QWidget#KoiScenePage QComboBox,
            QWidget#KoiZipmodPage QComboBox {
                padding-right: 28px;
                min-height: 20px;
            }
            QWidget#KoiScenePage QComboBox::drop-down,
            QWidget#KoiZipmodPage QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid #303448;
                background: transparent;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QWidget#KoiScenePage QComboBox::drop-down:hover,
            QWidget#KoiZipmodPage QComboBox::drop-down:hover {
                background-color: #252837;
                border-left-color: #4d5570;
            }
            QWidget#KoiScenePage QComboBox::down-arrow,
            QWidget#KoiZipmodPage QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #d9b9ff;
                margin-right: 8px;
            }
            QWidget#KoiScenePage QComboBox:focus::down-arrow,
            QWidget#KoiScenePage QComboBox:hover::down-arrow,
            QWidget#KoiZipmodPage QComboBox:focus::down-arrow,
            QWidget#KoiZipmodPage QComboBox:hover::down-arrow {
                border-top-color: #ff79c6;
            }
            QWidget#KoiScenePage QComboBox QAbstractItemView,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView {
                background-color: #1b1d29;
                color: #d7e1f2;
                border: 1px solid #4a5068;
                border-radius: 6px;
                padding: 4px;
                outline: 0px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#KoiScenePage QComboBox QAbstractItemView::item,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item {
                min-height: 24px;
                padding: 5px 9px;
                border-radius: 4px;
            }
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:selected,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:selected {
                background-color: #343044;
                color: #ffffff;
            }
            QWidget#KoiScenePage QPushButton,
            QWidget#KoiZipmodPage QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#KoiScenePage QPushButton:hover,
            QWidget#KoiZipmodPage QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QWidget#KoiScenePage QPushButton:pressed,
            QWidget#KoiZipmodPage QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#KoiScenePage QPushButton:disabled,
            QWidget#KoiZipmodPage QPushButton:disabled {
                background-color: #272a38;
                border-color: #303448;
                color: #747c95;
            }
            QWidget#KoiScenePage QPushButton#PrimaryActionButton,
            QWidget#KoiZipmodPage QPushButton#PrimaryActionButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #bd93f9, stop:1 #ff79c6);
                color: #151722;
                border: 1px solid #ff91d0;
                border-radius: 7px;
                font-size: 13px;
                font-weight: 900;
                padding: 5px 13px;
            }
            QWidget#KoiScenePage QPushButton#PrimaryActionButton:hover,
            QWidget#KoiZipmodPage QPushButton#PrimaryActionButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #caa9fa, stop:1 #ff92d0);
                border-color: #ffc0df;
            }
            QWidget#KoiScenePage QTextEdit,
            QWidget#KoiZipmodPage QTextEdit {
                background-color: #1a1b24;
                border: 1px solid #292d3d;
                border-radius: 8px;
                color: #d7e1f2;
                font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei';
                font-size: 10px;
                padding: 8px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#KoiZipmodPage QTableWidget {
                background-color: #1a1b24;
                alternate-background-color: #1f2230;
                color: #bfd4ff;
                border: 1px solid #292d3d;
                border-radius: 8px;
                gridline-color: #303448;
                selection-background-color: #343044;
                selection-color: #ffffff;
                font-size: 10px;
            }
            QWidget#KoiZipmodPage QHeaderView::section {
                background-color: #242633;
                color: #edf2ff;
                border: none;
                border-right: 1px solid #303448;
                border-bottom: 1px solid #303448;
                padding: 5px 7px;
                font-size: 10px;
                font-weight: 800;
            }
            QWidget#KoiZipmodPage QTableWidget#ZipmodPreviewTable QHeaderView::section {
                padding: 1px 7px;
            }
            QWidget#KoiEditorPage QLineEdit,
            QWidget#KoiEditorPage QComboBox,
            QWidget#KoiEditorPage QSpinBox,
            QWidget#UnpackToolPane QLineEdit,
            QWidget#UnpackToolPane QComboBox,
            QWidget#UnpackToolPane QSpinBox,
            QWidget#PackToolPane QLineEdit,
            QWidget#PackToolPane QComboBox,
            QWidget#PackToolPane QSpinBox {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QWidget#KoiEditorPage QLineEdit:hover,
            QWidget#KoiEditorPage QComboBox:hover,
            QWidget#KoiEditorPage QSpinBox:hover,
            QWidget#UnpackToolPane QLineEdit:hover,
            QWidget#UnpackToolPane QComboBox:hover,
            QWidget#UnpackToolPane QSpinBox:hover,
            QWidget#PackToolPane QLineEdit:hover,
            QWidget#PackToolPane QComboBox:hover,
            QWidget#PackToolPane QSpinBox:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QWidget#KoiEditorPage QLineEdit:focus,
            QWidget#KoiEditorPage QComboBox:focus,
            QWidget#KoiEditorPage QSpinBox:focus,
            QWidget#UnpackToolPane QLineEdit:focus,
            QWidget#UnpackToolPane QComboBox:focus,
            QWidget#UnpackToolPane QSpinBox:focus,
            QWidget#PackToolPane QLineEdit:focus,
            QWidget#PackToolPane QComboBox:focus,
            QWidget#PackToolPane QSpinBox:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QWidget#KoiEditorPage QLineEdit::placeholder,
            QWidget#UnpackToolPane QLineEdit::placeholder,
            QWidget#PackToolPane QLineEdit::placeholder {
                color: #707b99;
            }
            QWidget#KoiEditorPage QComboBox,
            QWidget#UnpackToolPane QComboBox,
            QWidget#PackToolPane QComboBox {
                padding-right: 28px;
                min-height: 20px;
            }
            QWidget#KoiEditorPage QComboBox::drop-down,
            QWidget#UnpackToolPane QComboBox::drop-down,
            QWidget#PackToolPane QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid #303448;
                background: transparent;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QWidget#KoiEditorPage QComboBox::down-arrow,
            QWidget#UnpackToolPane QComboBox::down-arrow,
            QWidget#PackToolPane QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #d9b9ff;
                margin-right: 8px;
            }
            QWidget#KoiEditorPage QComboBox:hover::down-arrow,
            QWidget#KoiEditorPage QComboBox:focus::down-arrow,
            QWidget#UnpackToolPane QComboBox:hover::down-arrow,
            QWidget#UnpackToolPane QComboBox:focus::down-arrow,
            QWidget#PackToolPane QComboBox:hover::down-arrow,
            QWidget#PackToolPane QComboBox:focus::down-arrow {
                border-top-color: #ff79c6;
            }
            QWidget#KoiEditorPage QPushButton,
            QWidget#UnpackToolPane QPushButton,
            QWidget#PackToolPane QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#KoiEditorPage QPushButton:hover,
            QWidget#UnpackToolPane QPushButton:hover,
            QWidget#PackToolPane QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QWidget#KoiEditorPage QPushButton:pressed,
            QWidget#UnpackToolPane QPushButton:pressed,
            QWidget#PackToolPane QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#KoiEditorPage QPushButton#PrimaryActionButton,
            QWidget#UnpackToolPane QPushButton#PrimaryActionButton,
            QWidget#PackToolPane QPushButton#PrimaryActionButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #bd93f9, stop:1 #ff79c6);
                color: #151722;
                border: 1px solid #ff91d0;
                border-radius: 7px;
                font-size: 13px;
                font-weight: 900;
                padding: 5px 13px;
            }
            QWidget#KoiEditorPage QPushButton#PrimaryActionButton:hover,
            QWidget#UnpackToolPane QPushButton#PrimaryActionButton:hover,
            QWidget#PackToolPane QPushButton#PrimaryActionButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #caa9fa, stop:1 #ff92d0);
                border-color: #ffc0df;
            }
            QWidget#KoiEditorPage QTextEdit,
            QWidget#UnpackToolPane QTextEdit,
            QWidget#PackToolPane QTextEdit {
                background-color: #1a1b24;
                border: 1px solid #292d3d;
                border-radius: 8px;
                color: #d7e1f2;
                font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei';
                font-size: 10px;
                padding: 8px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#UnpackToolPane QTextEdit#PasswordBook {
                min-height: 48px;
                color: #bfd4ff;
            }
            QWidget#UnpackToolPane QCheckBox,
            QWidget#PackToolPane QCheckBox {
                spacing: 6px;
                color: #edf2ff;
                font-size: 11px;
                font-weight: 700;
                background: transparent;
            }
            QWidget#UnpackToolPane QCheckBox::indicator,
            QWidget#PackToolPane QCheckBox::indicator {
                width: 15px;
                height: 15px;
                border-radius: 4px;
                border: 1px solid #536078;
                background-color: #1b1d29;
            }
            QWidget#UnpackToolPane QCheckBox::indicator:hover,
            QWidget#PackToolPane QCheckBox::indicator:hover {
                border-color: #bd93f9;
            }
            QWidget#UnpackToolPane QCheckBox::indicator:checked,
            QWidget#PackToolPane QCheckBox::indicator:checked {
                background-color: #bd93f9;
                border-color: #bd93f9;
            }
            QWidget#UnpackToolPane QListWidget#TaskQueue,
            QWidget#PackToolPane QListWidget#TaskQueue {
                background-color: #1a1b24;
                border: 1px solid #292d3d;
                border-radius: 8px;
                padding: 8px;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs::pane {
                background: transparent;
                border: none;
                top: 4px;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs::tab-bar {
                left: 0px;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs > QWidget {
                background: transparent;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar {
                background-color: transparent;
                border: none;
                padding: 0px;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab {
                background: transparent;
                color: #9aa4b2;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                padding: 7px 20px 8px 20px;
                margin: 0px 10px 0px 0px;
                min-height: 20px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab:selected {
                background: transparent;
                color: #f8f8f2;
                border-bottom-color: #ff79c6;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab:hover {
                background-color: transparent;
                color: #d7e1f2;
                border-bottom-color: #44475a;
            }

            QLabel#FormLabel {
                color: #f8f8f2;
                background: transparent;
                font-size: 11px;
            }
            QFrame#KoiEditorPreviewFrame,
            QFrame#KoiCardManagePreviewFrame {
                background-color: #1f2029;
                border: 1px solid #44475a;
                border-radius: 8px;
            }
            QLabel#KoiEditorPreviewLabel {
                color: #ff79c6;
                font-size: 18px;
                font-weight: 800;
                background: transparent;
            }
            QLabel#KoiEditorPreviewLabel[koiEditorReadWritePreview="true"] {
                font-size: 22px;
            }
            QSplitter#KoiEditorSplitter::handle {
                background-color: #343746;
                margin: 0px 5px;
                border-radius: 2px;
            }
            QSplitter#KoiEditorSplitter::handle:hover {
                background-color: #bd93f9;
            }
            QSplitter#KoiReconcileSplitter::handle:horizontal {
                background-color: #343746;
                width: 6px;
                margin: 0px 3px;
                border-radius: 2px;
            }
            QSplitter#KoiReconcileDiffSplitter::handle:vertical {
                background-color: #343746;
                height: 6px;
                margin: 3px 0px;
                border-radius: 2px;
            }
            QSplitter#KoiReconcileSplitter::handle:hover,
            QSplitter#KoiReconcileDiffSplitter::handle:hover {
                background-color: #6272a4;
            }
            QTabWidget#KoiEditorTabs::pane {
                background-color: #1f2029;
                border: 1px solid #343746;
                border-radius: 8px;
                top: -1px;
            }
            QTabWidget#KoiEditorTabs::tab-bar {
                alignment: left;
                background-color: #282a36;
            }
            QTabWidget#KoiEditorTabs QTabBar {
                background-color: #282a36;
                border: 1px solid #343746;
                border-bottom: none;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab {
                background-color: #282a36;
                color: #B4D2FF;
                border: 1px solid #343746;
                border-bottom: none;
                padding: 5px 18px;
                min-height: 22px;
                font-size: 11px;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab:selected {
                background-color: #1f2029;
                color: #f8f8f2;
                border-color: #bd93f9;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab:hover {
                background-color: #343746;
                color: #ffffff;
            }
            QTabWidget#KoiEditorTabs QTabBar QToolButton {
                background-color: #282a36;
                color: #B4D2FF;
                border: 1px solid #343746;
            }
            QGroupBox#LogCard {
                margin-top: 0px;
            }

            QTableWidget#KoiCardTable,
            QTableWidget {
                background-color: #1f2029;
                alternate-background-color: #232531;
                color: #B4D2FF;
                border: 1px solid #343746;
                border-radius: 8px;
                gridline-color: #343746;
                selection-background-color: #343746;
                selection-color: #ffffff;
                font-size: 10px;
            }
            QTableWidget::item {
                padding: 4px 6px;
                border: none;
            }
            QTableWidget::item:selected {
                background-color: #343746;
                color: #ffffff;
            }
            QHeaderView::section {
                background-color: #282a36;
                color: #D9B9FF;
                border: none;
                border-right: 1px solid #343746;
                border-bottom: 1px solid #343746;
                padding: 5px 7px;
                font-size: 10px;
                font-weight: 800;
            }
            QTableCornerButton::section {
                background-color: #282a36;
                border: none;
                border-right: 1px solid #343746;
                border-bottom: 1px solid #343746;
            }

            QTextEdit, QListWidget, QLineEdit, QComboBox, QSpinBox {
                background-color: #1f2029;
                border: 1px solid #343746;
                border-radius: 8px;
                padding: 5px;
                color: #B4D2FF;
                font-size: 11px;
                selection-background-color: #bd93f9;
                selection-color: #1e1f29;
            }
            QTextEdit:focus, QListWidget:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
                border: 1px solid #bd93f9;
                background-color: #232531;
            }
            QTextEdit#PasswordBook {
                min-height: 52px;
                color: #B4D2FF;
                selection-background-color: #44475a;
                selection-color: #ffffff;
            }
            QLineEdit#PathLineEdit,
            QLineEdit#ValueLineEdit,
            QComboBox#ValueComboBox,
            QSpinBox#ValueSpinBox {
                color: #B4D2FF;
                selection-background-color: #44475a;
                selection-color: #ffffff;
            }
            QLineEdit#PathLineEdit[readOnly="true"] {
                color: #B4D2FF;
                background-color: #22242e;
            }
            QComboBox#PathComboBox {
                color: #B4D2FF;
                background-color: #22242e;
                selection-background-color: #44475a;
                selection-color: #ffffff;
            }
            QComboBox#PathComboBox::drop-down {
                width: 28px;
                border: none;
                background: transparent;
            }
            QComboBox#PathComboBox QAbstractItemView {
                background-color: #22242e;
                color: #f8f8f2;
                border: 1px solid #44475a;
                selection-background-color: #44475a;
                selection-color: #ffffff;
            }
            QLineEdit#PathLineEdit::placeholder,
            QLineEdit#ValueLineEdit::placeholder {
                color: #7f8ca8;
            }
            QSpinBox#ValueSpinBox::up-button,
            QSpinBox#ValueSpinBox::down-button {
                width: 18px;
                border: 1px solid #44475a;
                background: #343746;
            }
            QSpinBox#ValueSpinBox::up-button:hover,
            QSpinBox#ValueSpinBox::down-button:hover {
                background: #44475a;
            }
            QTextEdit#LogConsole {
                background-color: #191a21;
                border: 1px solid #303241;
                border-radius: 8px;
                color: #50fa7b;
                font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei';
                font-size: 10px;
                padding: 7px;
            }
            QListWidget#TaskQueue {
                background-color: #1f2029;
                border: 1px dashed #44475a;
                border-radius: 8px;
                padding: 8px;
            }
            QListWidget::item {
                padding: 0px;
                margin: 1px 0px;
                border: none;
                background-color: transparent;
                color: transparent;
            }
            QListWidget::item:hover, QListWidget::item:selected {
                background-color: transparent;
                color: transparent;
            }
            QWidget#QueueItemRow {
                background-color: transparent;
                border-radius: 8px;
            }
            QWidget#QueueItemRow:hover {
                background-color: #343746;
            }
            QLabel#QueueItemText {
                color: #f8f8f2;
                background: transparent;
                font-family: Consolas, 'Microsoft YaHei';
                font-size: 10px;
            }
            QWidget#QueuePlaceholderRow {
                background-color: transparent;
                border: none;
                border-radius: 0px;
            }
            QLabel#QueuePlaceholderText {
                color: #8b91a8;
                background: transparent;
                font-family: 'Microsoft YaHei';
                font-size: 11px;
            }
            QPushButton#QueueRemoveButton {
                background: transparent;
                border: none;
                padding: 0px;
                margin: 0px;
            }

            QLineEdit[readOnly="true"] {
                color: #B4D2FF;
                background-color: #22242e;
            }
            QComboBox::drop-down {
                border: none;
                width: 24px;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 6px solid #bd93f9;
                margin-right: 8px;
            }
            QComboBox QAbstractItemView {
                background-color: #282a36;
                color: #B4D2FF;
                border: 1px solid #44475a;
                border-radius: 8px;
                selection-background-color: #44475a;
            }


            QTabWidget#KoiManageTabs::pane {
                border: 1px solid #2f3548;
                border-radius: 14px;
                background: #151823;
                top: -1px;
            }
            QTabWidget#KoiManageTabs,
            QTabWidget#KoiManageTabs > QWidget,
            QTabWidget#KoiManageTabs QTabBar {
                background: transparent;
            }
            QTabWidget#KoiManageTabs QTabBar::tab {
                background: #181c28;
                color: #9aa4b2;
                padding: 6px 18px;
                min-height: 22px;
                border: 1px solid #2f3548;
                border-bottom: none;
                border-top-left-radius: 10px;
                border-top-right-radius: 10px;
                margin-right: 4px;
                font-size: 11px;
                font-weight: 700;
            }
            QTabWidget#KoiManageTabs QTabBar::tab:selected {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #89b4fa, stop:1 #a6e3a1);
                color: #0f1320;
                border-color: #89b4fa;
            }
            QTabWidget#KoiManageTabs QTabBar::tab:hover {
                background: #202638;
                color: #d7e1f2;
            }

            QTabWidget#KoiShareTabs {
                background: transparent;
            }
            QTabWidget#KoiShareTabs::pane {
                border: none;
                background: transparent;
                top: 4px;
            }
            QTabWidget#KoiShareTabs::tab-bar {
                left: 0px;
            }
            QTabWidget#KoiShareTabs > QWidget {
                background: transparent;
            }
            QTabWidget#KoiShareTabs QTabBar {
                background-color: transparent;
                border: none;
                padding: 0px;
            }
            QTabWidget#KoiShareTabs QTabBar::tab {
                background: transparent;
                color: #9aa4b2;
                padding: 7px 20px 8px 20px;
                min-height: 20px;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                margin: 0px 10px 0px 0px;
                font-size: 11px;
                font-weight: 800;
            }
            QTabWidget#KoiShareTabs QTabBar::tab:hover {
                background-color: transparent;
                color: #d7e1f2;
                border-bottom-color: #44475a;
            }
            QTabWidget#KoiShareTabs QTabBar::tab:selected {
                background: transparent;
                color: #f8f8f2;
                border-bottom-color: #ff79c6;
            }
            QTabWidget#KoiEditorTabs {
                background: transparent;
            }
            QTabWidget#KoiEditorTabs::pane {
                border: none;
                background: transparent;
                top: 4px;
            }
            QTabWidget#KoiEditorTabs::tab-bar {
                left: 0px;
            }
            QTabWidget#KoiEditorTabs > QWidget {
                background: transparent;
            }
            QTabWidget#KoiEditorTabs QTabBar {
                background-color: transparent;
                border: none;
                padding: 0px;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab {
                background: transparent;
                color: #9aa4b2;
                padding: 7px 20px 8px 20px;
                min-height: 20px;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                margin: 0px 10px 0px 0px;
                font-size: 11px;
                font-weight: 800;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab:hover {
                background-color: transparent;
                color: #d7e1f2;
                border-bottom-color: #44475a;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab:selected {
                background: transparent;
                color: #f8f8f2;
                border-bottom-color: #ff79c6;
            }

            QPushButton {
                background-color: #3b3e51;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 5px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #44475a;
                color: #ffffff;
            }
            QPushButton:pressed {
                background-color: #343746;
            }
            QPushButton:disabled {
                background-color: #2b2d3a;
                color: #7f859d;
            }
            QPushButton#KoiEditorActionButton {
                padding-left: 2px;
                padding-right: 2px;
            }
            QPushButton#KoiEditorHeaderActionButton {
                padding-left: 12px;
                padding-right: 12px;
            }
            QPushButton#PrimaryActionButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #bd93f9, stop:1 #ff79c6);
                color: #1e1f29;
                border: none;
                border-radius: 8px;
                font-size: 13px;
                font-weight: 800;
            }
            QPushButton#PrimaryActionButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #caa9fa, stop:1 #ff92d0);
            }
            QPushButton#PrimaryActionButton:disabled {
                background: #343746;
                color: #8b91a8;
            }

            QScrollBar:vertical {
                background: #1f2029;
                border: none;
                width: 8px;
                margin: 0px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: #44475a;
                min-height: 36px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #bd93f9;
                border-radius: 4px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
                width: 0px;
                border: none;
                background: transparent;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                background: transparent;
            }
            QScrollBar:horizontal {
                background: #1f2029;
                border: none;
                height: 8px;
                margin: 0px;
                border-radius: 4px;
            }
            QScrollBar::handle:horizontal {
                background: #44475a;
                min-width: 36px;
                border-radius: 4px;
            }
            QScrollBar::handle:horizontal:hover {
                background: #bd93f9;
                border-radius: 4px;
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0px;
                height: 0px;
                border: none;
                background: transparent;
            }
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
                background: transparent;
            }

            QCheckBox {
                spacing: 6px;
                color: #f8f8f2;
                font-size: 11px;
                background: transparent;
            }
            QCheckBox::indicator {
                width: 15px;
                height: 15px;
                border-radius: 4px;
                border: 1px solid #6282a4;
                background-color: #1f2029;
            }
            QCheckBox::indicator:hover {
                border: 1px solid #bd93f9;
            }
            QCheckBox::indicator:checked {
                background-color: #bd93f9;
                border: 1px solid #bd93f9;
            }

            QTabWidget#KoiShareTabs QLineEdit,
            QTabWidget#KoiShareTabs QComboBox,
            QTabWidget#KoiShareTabs QSpinBox {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QTabWidget#KoiShareTabs QLineEdit:hover,
            QTabWidget#KoiShareTabs QComboBox:hover,
            QTabWidget#KoiShareTabs QSpinBox:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QTabWidget#KoiShareTabs QLineEdit:focus,
            QTabWidget#KoiShareTabs QComboBox:focus,
            QTabWidget#KoiShareTabs QSpinBox:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QTabWidget#KoiShareTabs QLineEdit:disabled,
            QTabWidget#KoiShareTabs QComboBox:disabled,
            QTabWidget#KoiShareTabs QSpinBox:disabled {
                background-color: #1a1c25;
                border-color: #2b2f3f;
                color: #717a96;
            }
            QTabWidget#KoiShareTabs QLineEdit[readOnly="true"] {
                background-color: #1b1d29;
                color: #a9bdf1;
            }
            QTabWidget#KoiShareTabs QLineEdit::placeholder {
                color: #707b99;
            }
            QTabWidget#KoiShareTabs QComboBox {
                padding-right: 28px;
                min-height: 20px;
            }
            QTabWidget#KoiShareTabs QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid #303448;
                background: transparent;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QTabWidget#KoiShareTabs QComboBox::drop-down:hover {
                background-color: #252837;
                border-left-color: #4d5570;
            }
            QTabWidget#KoiShareTabs QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #d9b9ff;
                margin-right: 8px;
            }
            QTabWidget#KoiShareTabs QComboBox:focus::down-arrow,
            QTabWidget#KoiShareTabs QComboBox:hover::down-arrow {
                border-top-color: #ff79c6;
            }
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView {
                background-color: #1b1d29;
                color: #d7e1f2;
                border: 1px solid #4a5068;
                border-radius: 6px;
                padding: 4px;
                outline: 0px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item {
                min-height: 24px;
                padding: 5px 9px;
                border-radius: 4px;
            }
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:hover,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:selected {
                background-color: #343044;
                color: #ffffff;
            }

            QTabWidget#KoiShareTabs QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QTabWidget#KoiShareTabs QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QTabWidget#KoiShareTabs QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QTabWidget#KoiShareTabs QPushButton:disabled {
                background-color: #272a38;
                border-color: #303448;
                color: #747c95;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #bd93f9, stop:1 #ff79c6);
                color: #151722;
                border: 1px solid #ff91d0;
                border-radius: 7px;
                font-size: 13px;
                font-weight: 900;
                padding: 5px 13px;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #caa9fa, stop:1 #ff92d0);
                border-color: #ffc0df;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:pressed {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #a97ee4, stop:1 #e865b0);
                border-color: #ff79c6;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:disabled {
                background: #323546;
                border-color: #3a4054;
                color: #858ca4;
            }

            QTabWidget#KoiShareTabs QCheckBox {
                spacing: 6px;
                color: #edf2ff;
                font-size: 11px;
                font-weight: 700;
                background: transparent;
            }
            QTabWidget#KoiShareTabs QCheckBox:hover {
                color: #ffffff;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator {
                width: 14px;
                height: 14px;
                border-radius: 4px;
                border: 1px solid #5b6f93;
                background-color: #1b1d29;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator:hover {
                border-color: #9c89c8;
                background-color: #212434;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator:checked {
                border: 1px solid #a989d7;
                background-color: #a989d7;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator:checked:hover {
                border-color: #c4a7ea;
                background-color: #b796e1;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator:disabled {
                border-color: #343746;
                background-color: #20222d;
            }
        """



def _scale_dark_stylesheet(stylesheet: str, ui_scale: float = 1.0, text_factor: float = 0.85) -> str:
    """Scale stylesheet pixel values while keeping text extra-compact.

    The app uses Qt Widgets and many card sizes are declared in QSS.  Scaling
    those pixel values together keeps the visual layout proportional when the
    window is resized.  Text receives an additional compact factor so the
    content area remains dense at the default window size.
    """
    import re

    try:
        scale = float(ui_scale)
    except Exception:
        scale = 1.0
    scale = max(0.72, min(1.45, scale))
    font_scale = max(0.62, min(1.30, scale * text_factor))

    def scale_px_value(raw: str, factor: float) -> str:
        value = int(raw)
        if value == 0:
            return "0px"
        # Borders and hairlines should remain visible even when scaling down.
        return f"{max(1, int(round(value * factor)))}px"

    def scale_line(line: str) -> str:
        factor = font_scale if "font-size:" in line else scale
        return re.sub(r"(?<![#\w])(\d+)px\b", lambda m: scale_px_value(m.group(1), factor), line)

    return "\n".join(scale_line(line) for line in stylesheet.splitlines())


def get_dark_stylesheet(ui_scale: float = 1.0):
    return _scale_dark_stylesheet(_base_dark_stylesheet(), ui_scale)
