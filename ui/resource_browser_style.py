from __future__ import annotations


class ResourceBrowserStyleMixin:

    def _apply_style(self) -> None:
        root_border = "none" if self._embedded else "1px solid #292c36"
        root_radius = "0px" if self._embedded else "12px"
        root_bottom_right_radius = "16px" if self._embedded else root_radius
        browser_bg = "transparent" if self._embedded else "#14151b"
        self.setStyleSheet("""
            QWidget#ResourceBrowserRoot {
                background-color: __BROWSER_BG__;
                color: #f8f8f2;
                border: __ROOT_BORDER__;
                border-radius: __ROOT_RADIUS__;
                border-bottom-right-radius: __ROOT_BOTTOM_RIGHT_RADIUS__;
                font-family: 'Microsoft YaHei';
                font-size: 12px;
            }
            QFrame#ResourceBrowserChrome {
                background-color: __BROWSER_BG__;
                border-bottom: 1px solid #242733;
            }
            QWidget#ResourceBrowserBody {
                background-color: __BROWSER_BG__;
            }
            QLabel#ResourceBrowserChromeTitle {
                color: #f8f8f2;
                font-size: 14px;
                font-weight: 800;
            }
            QFrame#ResourceBrowserChromeSeparator {
                background-color: #292c36;
                border: none;
            }
            QPushButton#ResourceBrowserChromeIconButton,
            QPushButton#ResourceBrowserWindowButton,
            QPushButton#ResourceBrowserCloseButton {
                background-color: transparent;
                color: #f8f8f2;
                border: none;
                border-radius: 6px;
                padding: 0px;
                font-size: 17px;
                font-weight: 500;
            }
            QPushButton#ResourceBrowserChromeIconButton:hover,
            QPushButton#ResourceBrowserWindowButton:hover {
                background-color: #252832;
            }
            QPushButton#ResourceBrowserThumbButton {
                background-color: transparent;
                color: #9aa2bd;
                border: none;
                border-radius: 12px;
                padding: 0px;
                font-size: 16px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserThumbButton:hover {
                background-color: #252832;
                color: #f8f8f2;
            }
            QPushButton#ResourceBrowserUserDataButton {
                background-color: #3a3d52;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 0px 14px;
                font-size: 12px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserUserDataButton:hover {
                background-color: #454961;
                color: #ffffff;
            }
            QPushButton#ResourceBrowserUserDataButton:pressed {
                background-color: #303348;
            }
            QPushButton#ResourceBrowserCloseButton:hover {
                background-color: #c43d4b;
                color: #ffffff;
            }
            QTreeView#ResourceBrowserSidebar {
                background-color: __BROWSER_BG__;
                border: none;
                border-right: 1px solid #242733;
                color: #dfe1e8;
                padding: 8px 6px;
                outline: 0;
                font-size: 12px;
                font-weight: 700;
            }
            QTreeView#ResourceBrowserSidebar::item {
                border: none;
                padding: 0px;
            }
            QTreeView#ResourceBrowserSidebar::branch {
                background: transparent;
            }
            QWidget#ResourceBrowserMiddle {
                background-color: __BROWSER_BG__;
            }
            QWidget#ResourceBrowserGridHost {
                background-color: __BROWSER_BG__;
            }
            QLabel#ResourceBrowserToolbarIcon {
                color: #f8f8f2;
                font-size: 22px;
                font-weight: 400;
            }
            QLabel#ResourceBrowserToolbarIconMuted {
                color: #555a66;
                font-size: 22px;
                font-weight: 400;
            }
            QLabel#ResourceBrowserTitle {
                color: #f8f8f2;
                font-size: 14px;
                font-weight: 800;
            }
            QToolTip {
                color: #f8f8f2;
                background-color: #1f2029;
                border: 1px solid #44475a;
                border-radius: 6px;
                padding: 6px 8px;
            }
            QLabel#ResourceBrowserThumbMark {
                color: #5f6470;
                font-size: 15px;
                font-weight: 700;
            }
            QLineEdit#ResourceBrowserSearch {
                background-color: #171820;
                color: #f8f8f2;
                border: 1px solid #292c36;
                border-radius: 8px;
                padding: 6px 10px;
                selection-background-color: #4f7ac4;
            }
            QLineEdit#ResourceBrowserSearch:focus {
                border-color: #5d9cec;
            }
            QLineEdit#ResourceBrowserDetailTitle {
                background-color: #15161d;
                border: 1px solid #282b35;
                border-radius: 8px;
                color: #f8f8f2;
                font-weight: 800;
                padding: 8px 10px;
                selection-background-color: #2f8cff;
                selection-color: #ffffff;
            }
            QLineEdit#ResourceBrowserDetailTitle:focus {
                border-color: #6272a4;
            }
            QLineEdit#ResourceBrowserTagInput {
                background-color: #15161d;
                color: #f8f8f2;
                border: 1px solid #282b35;
                border-radius: 8px;
                padding: 4px 8px;
                selection-background-color: #2f8cff;
            }
            QLineEdit#ResourceBrowserTagInput:focus {
                border-color: #6272a4;
            }
            QFrame#ResourceBrowserDetailSeparator {
                background-color: #2c2f39;
                border: none;
                max-height: 1px;
            }
            QLabel#ResourceBrowserDetailSection {
                color: #aeb4c6;
                font-weight: 800;
            }
            QWidget#ResourceBrowserTagRowInline {
                background: transparent;
            }
            QPushButton#ResourceBrowserTagChip {
                background-color: #30323b;
                color: #f4f4f5;
                border: 1px solid #50535f;
                border-radius: 7px;
                padding: 4px 9px;
                font-weight: 700;
                text-align: left;
            }
            QPushButton#ResourceBrowserTagChip:hover {
                background-color: #383b46;
                border-color: #6a6f80;
            }
            QPushButton#ResourceBrowserInlineAddButton {
                background-color: transparent;
                color: #8f96aa;
                border: none;
                border-radius: 8px;
                padding: 0px 6px;
                font-size: 20px;
                font-weight: 400;
            }
            QPushButton#ResourceBrowserInlineAddButton:hover {
                color: #f4f4f5;
                background-color: #2b2d35;
            }
            QPushButton#ResourceBrowserInlineAddButton[wide="true"] {
                background-color: #2b2d35;
                color: #f4f4f5;
                font-size: 14px;
                font-weight: 800;
                padding: 0px 9px;
            }
            QPushButton#ResourceBrowserInlineAddButton[wide="true"]:hover {
                background-color: #343742;
            }
            QWidget#ResourceBrowserEmptyTagRow {
                background-color: transparent;
            }
            QPushButton#ResourceBrowserEmptyTagAddButton {
                background-color: transparent;
                color: #9ba4bd;
                border: none;
                border-radius: 6px;
                font-size: 22px;
                font-weight: 400;
                padding: 0px;
            }
            QPushButton#ResourceBrowserEmptyTagAddButton:hover {
                color: #f4f4f5;
                background-color: #2b2d35;
            }
            QFrame#ResourceBrowserTagPickerPopup {
                background-color: #121319;
                border: 1px solid #2c2f39;
                border-radius: 10px;
            }
            QWidget#ResourceBrowserTagPickerHeader {
                background-color: transparent;
                border-bottom: 1px solid #2c2f38;
            }
            QLineEdit#ResourceBrowserTagPickerSearch {
                background-color: transparent;
                color: #f4f4f5;
                border: none;
                padding: 7px 4px;
                font-size: 15px;
                font-weight: 700;
                selection-background-color: #2f8cff;
            }
            QPushButton#ResourceBrowserTagPickerIconButton {
                background-color: transparent;
                color: #d5d8e0;
                border: none;
                border-radius: 7px;
                font-size: 15px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagPickerIconButton:hover {
                background-color: #2a2c34;
                color: #ffffff;
            }
            QScrollArea#ResourceBrowserTagPickerScroll,
            QWidget#ResourceBrowserTagPickerList {
                background-color: transparent;
                border: none;
            }
            QLabel#ResourceBrowserTagPickerSection {
                color: #9fa5b6;
                font-size: 14px;
                font-weight: 900;
                padding: 10px 4px 4px 4px;
            }
            QLabel#ResourceBrowserTagPickerEmpty {
                color: #858b9e;
                font-weight: 700;
                padding: 8px 6px;
            }
            QPushButton#ResourceBrowserTagPickerRow {
                background-color: transparent;
                color: #e8e9ef;
                border: none;
                border-radius: 7px;
                padding: 7px 10px;
                text-align: left;
                font-size: 14px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagPickerRow:hover {
                background-color: #22252d;
            }
            QPushButton#ResourceBrowserTagPickerRow[selected="true"] {
                background-color: #253b59;
                color: #f8f8f2;
            }
            QPushButton#ResourceBrowserTagPickerRow[create="true"] {
                background-color: #282a31;
                border: 1px solid #4b4f5b;
                color: #f8f8f2;
            }
            QLabel#ResourceBrowserTagPickerFooter {
                color: #8f96aa;
                padding: 4px 8px 8px 8px;
            }
            QLabel#ResourceBrowserEmptyTags {
                color: #8f96aa;
                font-weight: 700;
            }
            QWidget#ResourceBrowserTagManager {
                background-color: #111218;
            }
            QWidget#ResourceBrowserTagManagerHost,
            QWidget#ResourceBrowserTagManagerNav,
            QWidget#ResourceBrowserTagManagerListPanel,
            QWidget#ResourceBrowserTagManagerList,
            QWidget#ResourceBrowserTagManagerGroupGrid {
                background-color: #111218;
            }
            QScrollArea#ResourceBrowserTagManagerListScroll,
            QScrollArea#ResourceBrowserTagManagerListScroll > QWidget,
            QScrollArea#ResourceBrowserTagManagerListScroll > QWidget > QWidget {
                background-color: #111218;
                border: none;
            }
            QWidget#ResourceBrowserTagManagerNav,
            QWidget#ResourceBrowserTagManagerListPanel {
                border-right: 1px solid #242733;
            }
            QLineEdit#ResourceBrowserTagManagerSearch {
                background-color: #15161d;
                color: #f4f4f5;
                border: 1px solid #282b35;
                border-radius: 8px;
                padding: 7px 10px;
                selection-background-color: #2f8cff;
            }
            QPushButton#ResourceBrowserTagManagerNavRow,
            QPushButton#ResourceBrowserTagManagerGroupRow,
            QPushButton#ResourceBrowserTagManagerTagRow {
                background-color: transparent;
                color: #e8e9ef;
                border: none;
                border-radius: 8px;
                padding: 8px 10px;
                text-align: left;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagManagerNavRow:hover,
            QPushButton#ResourceBrowserTagManagerGroupRow:hover,
            QPushButton#ResourceBrowserTagManagerTagRow:hover {
                background-color: #25272f;
            }
            QPushButton#ResourceBrowserTagManagerNavRow[selected="true"],
            QPushButton#ResourceBrowserTagManagerGroupRow[selected="true"],
            QPushButton#ResourceBrowserTagManagerTagRow[selected="true"] {
                background-color: #303139;
                color: #f8f8f2;
            }
            QPushButton#ResourceBrowserTagManagerAddButton {
                background-color: #303139;
                color: #dfe3ea;
                border: none;
                border-radius: 5px;
                padding: 0px;
                font-size: 16px;
                font-weight: 400;
            }
            QPushButton#ResourceBrowserTagManagerAddButton:hover {
                background-color: #3b3d46;
                color: #ffffff;
            }
            QLabel#ResourceBrowserTagManagerSection,
            QLabel#ResourceBrowserTagManagerGroup {
                color: #8f96aa;
                font-weight: 900;
                padding: 10px 4px 4px 4px;
            }
            QLabel#ResourceBrowserTagManagerSectionInline {
                color: #8f96aa;
                font-weight: 900;
                padding: 0px;
            }
            QWidget#ResourceBrowserTagManagerSectionHeader {
                background-color: transparent;
            }
            QPushButton#ResourceBrowserTagManagerAddButton[compact="true"] {
                border-radius: 4px;
                font-size: 12px;
                font-weight: 500;
            }
            QWidget#ResourceBrowserTagGroupHeader {
                background-color: transparent;
            }
            QLabel#ResourceBrowserTagGroupTitle {
                color: #f4f4f5;
                font-size: 20px;
                font-weight: 900;
                padding: 0px;
            }
            QPushButton#ResourceBrowserTagGroupDescription {
                background-color: transparent;
                color: #8f96aa;
                border: none;
                border-radius: 6px;
                padding: 0px;
                text-align: left;
                font-size: 14px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagGroupDescription:hover {
                color: #d7dbe5;
                background-color: #1b1d24;
            }
            QFrame#ResourceBrowserTagGroupSeparator {
                background-color: #2a2d35;
                border: none;
                max-height: 1px;
            }
            QFrame#ResourceBrowserTagGroupPickerPopup {
                background-color: #14151a;
                border: 1px solid #30333b;
                border-radius: 10px;
            }
            QLineEdit#ResourceBrowserTagGroupPickerSearch {
                background-color: transparent;
                color: #f4f4f5;
                border: none;
                border-bottom: 1px solid #2a2d35;
                padding: 8px 8px 10px 8px;
                font-size: 15px;
                font-weight: 800;
                selection-background-color: #2f8cff;
            }
            QScrollArea#ResourceBrowserTagGroupPickerScroll,
            QScrollArea#ResourceBrowserTagGroupPickerScroll > QWidget,
            QScrollArea#ResourceBrowserTagGroupPickerScroll > QWidget > QWidget,
            QWidget#ResourceBrowserTagGroupPickerList {
                background-color: transparent;
                border: none;
            }
            QWidget#ResourceBrowserTagGroupPickerGrid {
                background-color: transparent;
                border: none;
            }
            QLabel#ResourceBrowserTagGroupPickerSection {
                color: #aeb4c6;
                font-size: 14px;
                font-weight: 900;
                padding: 8px 4px 2px 4px;
            }
            QPushButton#ResourceBrowserTagGroupPickerRow {
                background-color: transparent;
                color: #e8e9ef;
                border: none;
                border-radius: 7px;
                padding: 6px 8px;
                text-align: left;
                font-size: 13px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagGroupPickerRow:hover {
                background-color: #25272f;
            }
            QPushButton#ResourceBrowserTagGroupPickerRow[selected="true"] {
                background-color: #253b59;
                color: #f8f8f2;
            }
            QFrame#ResourceBrowserTagGroupPickerSeparator {
                background-color: #2a2d35;
                border: none;
                max-height: 1px;
                margin: 6px 0px;
            }
            QLabel#ResourceBrowserTagGroupPickerFooter,
            QLabel#ResourceBrowserTagGroupPickerEmpty {
                color: #8f96aa;
                font-weight: 700;
                padding: 6px 8px;
            }
            QLabel#ResourceBrowserTagManagerTitle {
                color: #f8f8f2;
                font-size: 14px;
                font-weight: 800;
            }
            QLabel#ResourceBrowserTagManagerHint {
                color: #8f96aa;
                font-weight: 700;
            }
            QFrame#ResourceBrowserTagRow {
                background-color: #24262f;
                border: 1px solid #333744;
                border-radius: 8px;
            }
            QMenu#ResourceBrowserTagContextMenu {
                background-color: #191a20;
                color: #f4f4f5;
                border: 1px solid #3a3d48;
                border-radius: 8px;
                padding: 6px;
            }
            QMenu#ResourceBrowserTagContextMenu::item {
                padding: 8px 26px 8px 12px;
                border-radius: 6px;
            }
            QMenu#ResourceBrowserTagContextMenu::item:selected {
                background-color: #2a2d35;
            }
            QMenu#ResourceBrowserTagContextMenu::separator {
                height: 1px;
                background: #30333c;
                margin: 5px 4px;
            }
            QSlider::groove:horizontal {
                background: #454956;
                height: 3px;
                border-radius: 1px;
            }
            QSlider::sub-page:horizontal {
                background: #5d9cec;
                height: 3px;
                border-radius: 1px;
            }
            QSlider::add-page:horizontal {
                background: #454956;
                height: 3px;
                border-radius: 1px;
            }
            QSlider::handle:horizontal {
                background: #f4f6fb;
                border: none;
                width: 12px;
                height: 12px;
                margin: -5px 0px;
                border-radius: 6px;
            }
            QLabel#ResourceBrowserHint,
            QLabel#ResourceBrowserCardSub,
            QLabel#ResourceBrowserDetailText {
                color: #9aa2bd;
            }
            QWidget#ResourceBrowserMultiDetail {
                background: transparent;
            }
            QLabel#ResourceBrowserDetailKey {
                color: #f8f8f2;
                font-weight: 700;
            }
            QLabel#ResourceBrowserDetailValue {
                color: #b8bfd3;
                font-weight: 700;
            }
            QScrollArea#ResourceBrowserScroll,
            QScrollArea#ResourceBrowserDetailScroll {
                background: __BROWSER_BG__;
                border: none;
            }
            QScrollArea#ResourceBrowserDetailScroll > QWidget,
            QScrollArea#ResourceBrowserDetailScroll > QWidget > QWidget {
                background: __BROWSER_BG__;
            }
            QFrame#ResourceBrowserActionToolbar {
                background-color: transparent;
                border: none;
            }
            QFrame#ResourceBrowserScanProgress {
                background-color: #15161d;
                border-top: 1px solid #272a34;
            }
            QProgressBar#ResourceBrowserScanProgressBar {
                background-color: #2b2f3a;
                border: none;
                border-radius: 10px;
                color: #f8f8f2;
                font-weight: 800;
                height: 24px;
                text-align: center;
            }
            QProgressBar#ResourceBrowserScanProgressBar::chunk {
                background-color: #5d9cec;
                border-radius: 10px;
            }
            QLabel#ResourceBrowserScanProgressLabel {
                color: #f4f4f5;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserScanCancelButton {
                background-color: transparent;
                color: #cfd3df;
                border: none;
                border-radius: 7px;
                font-size: 18px;
                font-weight: 700;
                padding: 0px;
            }
            QPushButton#ResourceBrowserScanCancelButton:hover {
                background-color: #2a2d36;
                color: #ffffff;
            }
            QPushButton#ResourceBrowserActionButton {
                background-color: #343746;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 5px 12px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserActionButton:hover {
                background-color: #40445a;
            }
            QPushButton#ResourceBrowserActionButton:disabled {
                background-color: #242631;
                color: #6f7488;
            }
            QWidget#ResourceBrowserSingleActions,
            QWidget#ResourceBrowserSelectionActions {
                background-color: transparent;
                border: none;
            }
            QPushButton#ResourceBrowserDetailActionButton {
                background-color: #3b3e51;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 5px 8px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserDetailActionButton:hover {
                background-color: #44475a;
            }
            QPushButton#ResourceBrowserDetailActionButton:disabled {
                background-color: #262833;
                color: #6f7488;
            }
            QFrame#ResourceBrowserCard {
                background-color: transparent;
                border: none;
                border-radius: 8px;
            }
            QFrame#ResourceBrowserCard:hover {
                background-color: #1d2029;
                border: none;
            }
            QFrame#ResourceBrowserCard[selected="true"] {
                border: none;
                background-color: transparent;
            }
            QLabel#ResourceBrowserThumb,
            QLabel#ResourceBrowserDetailPreview {
                background-color: #15161d;
                color: #ff79c6;
                font-weight: 800;
            }
            QLabel#ResourceBrowserThumb {
                border: 2px solid transparent;
                border-radius: 8px;
            }
            QFrame#ResourceBrowserCard:hover QLabel#ResourceBrowserThumb {
                border: 2px solid #3f506c;
            }
            QLabel#ResourceBrowserThumb[selected="true"] {
                border: 2px solid transparent;
                background-color: #15161d;
            }
            QLabel#ResourceBrowserDetailPreview {
                border-radius: 8px;
            }
            QLabel#ResourceBrowserCardTitle,
            QLineEdit#ResourceBrowserDetailTitle {
                color: #f8f8f2;
                font-weight: 800;
            }
            QLabel#ResourceBrowserCardTitle {
                font-size: 8px;
            }
            QLabel#ResourceBrowserCardSize {
                color: #8f96aa;
                font-size: 7px;
                font-weight: 700;
            }
            QLabel#ResourceBrowserCardSub {
                font-size: 7px;
            }
            QWidget#ResourceBrowserDetail {
                background-color: __BROWSER_BG__;
                border-left: 1px solid #292c36;
            }
            QPushButton {
                background-color: #3b3e51;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 7px 10px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #44475a;
            }
        """.replace("__ROOT_BORDER__", root_border)
            .replace("__ROOT_RADIUS__", root_radius)
            .replace("__ROOT_BOTTOM_RIGHT_RADIUS__", root_bottom_right_radius)
            .replace("__BROWSER_BG__", browser_bg))
