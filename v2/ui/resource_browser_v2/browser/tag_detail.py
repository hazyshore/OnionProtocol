# 卡片浏览器标签详情：展示标签命中的资源和相关统计。
from __future__ import annotations


from app.i18n import tr
import colorsys
import hashlib

from PySide6.QtCore import QSize, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QToolButton,
)

from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.widgets import ResourceFloatingScrollArea, _resource_icon_path


# 这个类块封装资源浏览器标签详情Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserTagDetailMixin:

    # 这个函数块负责设置详情标签panel可见状态，确保相关控件和缓存同步变化。
    def _set_detail_tag_panel_visible(self, visible: bool) -> None:
        for widget in (
            self.detail_separator,
            self.detail_tag_title,
            self.detail_tag_row,
            self.detail_info_separator,
        ):
            widget.setVisible(visible)

    # 这个函数块负责处理详情目标条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _detail_target_entries(self) -> list[ResourceBrowserEntry]:
        entries = self._selected_entries() if hasattr(self, "_selected_entries") else []
        if len(entries) > 1:
            return entries
        entry = getattr(self, "selected_entry", None)
        return [entry] if entry is not None else []

    # 这个函数块负责处理common详情标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _common_detail_tags(self, entries: list[ResourceBrowserEntry]) -> list[str]:
        if not entries:
            return []
        common = {
            str(tag).strip()
            for tag in self._entry_all_tags(entries[0])
            if str(tag).strip()
        }
        for entry in entries[1:]:
            common.intersection_update(
                str(tag).strip()
                for tag in self._entry_all_tags(entry)
                if str(tag).strip()
            )
        return [
            str(tag).strip()
            for tag in self._entry_all_tags(entries[0])
            if str(tag).strip() in common
        ]

    # 这个函数块负责更新详情标签状态，避免调用方直接改多个控件。
    def _update_detail_tags(self, target: ResourceBrowserEntry | list[ResourceBrowserEntry] | None) -> None:
        if isinstance(target, list):
            entries = target
        elif target is not None:
            entries = [target]
        else:
            entries = []
        tags = self._common_detail_tags(entries) if len(entries) > 1 else (self._entry_all_tags(entries[0]) if entries else [])
        self._clear_layout(self.detail_tag_layout)
        if not tags and len(entries) <= 1:
            self.detail_tag_layout.addWidget(self._make_empty_detail_tag_row())
            self.detail_tag_layout.addStretch(1)
            return

        auto_tag_set = set()
        if len(entries) == 1:
            auto_tag_set = set(self._entry_auto_tags(entries[0]))
        elif entries:
            auto_tag_set = set(self._entry_auto_tags(entries[0]))
            for entry in entries[1:]:
                auto_tag_set.intersection_update(self._entry_auto_tags(entry))
        for tag in tags:
            self.detail_tag_layout.addWidget(self._make_detail_tag_chip(tag, automatic=tag in auto_tag_set))

        add_button = QPushButton("")
        add_button.setObjectName("ResourceBrowserInlineAddButton")
        add_button.setProperty("wide", "false")
        add_button.setFixedSize(30, 28)
        add_button.setIcon(QIcon(_resource_icon_path("plus.svg")))
        add_button.setIconSize(QSize(14, 14))
        add_button.setAccessibleName(tr("card_browser.populate_tag_group_panel.text_df06c7a718"))
        add_button.setToolTip(tr("card_browser.populate_tag_group_panel.text_df06c7a718"))
        add_button.clicked.connect(self._show_detail_tag_picker)
        self.detail_tag_layout.addWidget(add_button)

        self.detail_tag_layout.addStretch(1)

    # 这个函数块负责创建空结果详情标签行对象，集中处理默认值和兼容参数。
    def _make_empty_detail_tag_row(self) -> QWidget:
        row = QWidget()
        row.setObjectName("ResourceBrowserEmptyTagRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(14)

        empty = QLabel(tr("card_browser.make_empty_detail_tag_row.text_ca7aa90991"))
        empty.setObjectName("ResourceBrowserEmptyTags")
        row_layout.addWidget(empty)

        add_button = QPushButton("")
        add_button.setObjectName("ResourceBrowserEmptyTagAddButton")
        add_button.setFixedSize(28, 26)
        add_button.setIcon(QIcon(_resource_icon_path("plus.svg")))
        add_button.setIconSize(QSize(14, 14))
        add_button.setAccessibleName(tr("card_browser.populate_tag_group_panel.text_df06c7a718"))
        add_button.setToolTip(tr("card_browser.populate_tag_group_panel.text_df06c7a718"))
        add_button.clicked.connect(self._show_detail_tag_picker)
        row_layout.addWidget(add_button)
        row_layout.addStretch(1)
        return row

    # 这个函数块负责创建详情标签chip对象，集中处理默认值和兼容参数。
    def _make_detail_tag_chip(self, tag: str, *, automatic: bool = False) -> QWidget:
        chip = QWidget()
        chip.setObjectName("ResourceBrowserTagChip")
        chip.setFixedHeight(26)
        chip.setStyleSheet(self._tag_chip_stylesheet(tag))
        chip_layout = QHBoxLayout(chip)
        chip_layout.setContentsMargins(7, 3, 9 if automatic else 5, 3)
        chip_layout.setSpacing(3)

        label = QLabel(str(tag))
        label.setObjectName("ResourceBrowserTagChipText")
        label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        chip_layout.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)

        if automatic:
            chip.setToolTip(tr("card_browser.make_detail_tag_chip.text_75e28a3eeb"))
        else:
            remove_button = QToolButton()
            remove_button.setObjectName("ResourceBrowserTagChipRemove")
            remove_button.setAutoRaise(True)
            remove_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            remove_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            remove_button.setFixedSize(18, 18)
            remove_button.setIcon(self._tag_chip_remove_icon(tag))
            remove_button.setIconSize(QSize(12, 12))
            remove_button.setCursor(Qt.CursorShape.PointingHandCursor)
            remove_button.setToolTip(tr("card_browser.make_detail_tag_chip.text_310606a766", value1=tag))
            remove_button.clicked.connect(lambda _checked=False, value=tag: self._remove_detail_tag(value))
            chip_layout.addWidget(remove_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return chip

    # 这个函数块负责处理标签chip移除icon，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_chip_remove_icon(self, tag: str = "") -> QIcon:
        red, green, blue, alpha = self._tag_chip_text_color(tag)
        cache_key = (red, green, blue, alpha)
        cache = getattr(self, "_tag_chip_remove_icon_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self._tag_chip_remove_icon_cache = cache
        cached = cache.get(cache_key)
        if isinstance(cached, QIcon) and not cached.isNull():
            return cached
        base = QIcon(_resource_icon_path("tag_x.svg")).pixmap(QSize(12, 12))
        if base.isNull():
            return QIcon()
        tinted = QPixmap(base.size())
        tinted.fill(Qt.GlobalColor.transparent)
        painter = QPainter(tinted)
        painter.drawPixmap(0, 0, base)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(tinted.rect(), QColor(red, green, blue, alpha))
        painter.end()
        icon = QIcon(tinted)
        cache[cache_key] = icon
        return icon

    # 这个函数块负责处理标签chip颜色，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_chip_color(self, tag: str) -> tuple[int, int, int]:
        digest = hashlib.sha1(str(tag or "").strip().encode("utf-8")).digest()
        hue = int.from_bytes(digest[:2], "big") / 65535.0
        saturation = 0.48 + digest[2] / 255.0 * 0.18
        lightness = 0.43 + digest[3] / 255.0 * 0.08
        red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
        return int(red * 255), int(green * 255), int(blue * 255)

    # 这个函数块负责处理标签chip文本颜色，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_chip_text_color(self, tag: str) -> tuple[int, int, int, int]:
        red, green, blue = self._tag_chip_color(tag)
        hue, lightness, saturation = colorsys.rgb_to_hls(red / 255.0, green / 255.0, blue / 255.0)
        if self._tag_chip_uses_dark_text():
            text_lightness = max(0.18, min(0.32, lightness * 0.56))
            text_saturation = min(0.82, saturation * 1.08)
            alpha = 224
        else:
            text_lightness = max(0.76, min(0.88, 1.0 - (1.0 - lightness) * 0.42))
            text_saturation = max(0.42, min(0.72, saturation * 0.86))
            alpha = 218
        text_red, text_green, text_blue = colorsys.hls_to_rgb(hue, text_lightness, text_saturation)
        return int(text_red * 255), int(text_green * 255), int(text_blue * 255), alpha

    # 这个函数块负责处理标签chipusesdark文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_chip_uses_dark_text(self) -> bool:
        color_text = ""
        preview_bg = getattr(self, "_preview_background_color", None)
        if callable(preview_bg):
            try:
                color_text = str(preview_bg() or "").strip()
            except Exception:
                color_text = ""
        if not color_text:
            for target in (getattr(self, "centralWidget", lambda: None)(), self):
                if target is None:
                    continue
                try:
                    color_text = str(target.property("rb_preview_bg") or "").strip()
                except Exception:
                    color_text = ""
                if color_text:
                    break
        color = QColor(color_text)
        return color.isValid() and color.lightnessF() >= 0.62

    # 这个函数块负责处理标签chipstylesheet，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_chip_stylesheet(self, tag: str) -> str:
        red, green, blue = self._tag_chip_color(tag)
        text_red, text_green, text_blue, text_alpha = self._tag_chip_text_color(tag)
        return f"""
            QWidget#ResourceBrowserTagChip {{
                background-color: rgba({red}, {green}, {blue}, 58);
                color: rgba({text_red}, {text_green}, {text_blue}, {text_alpha});
                border: 1px solid rgba({red}, {green}, {blue}, 138);
                border-radius: 7px;
            }}
            QLabel#ResourceBrowserTagChipText {{
                background-color: transparent;
                color: rgba({text_red}, {text_green}, {text_blue}, {text_alpha});
                font-weight: 800;
                padding-left: 0px;
                padding-top: 1px;
                padding-right: 0px;
                padding-bottom: 0px;
            }}
            QWidget#ResourceBrowserTagChip:hover {{
                background-color: rgba({red}, {green}, {blue}, 76);
                border-color: rgba({red}, {green}, {blue}, 170);
            }}
            QToolButton#ResourceBrowserTagChipRemove {{
                background-color: transparent;
                border: none;
                padding-left: 0px;
                padding-top: 5px;
                padding-right: 0px;
                padding-bottom: 0px;
                margin: 0px;
            }}
            QToolButton#ResourceBrowserTagChipRemove:hover {{
                background-color: rgba({text_red}, {text_green}, {text_blue}, 28);
                border-radius: 3px;
            }}
            QToolButton#ResourceBrowserTagChipRemove:pressed {{
                background-color: rgba({text_red}, {text_green}, {text_blue}, 44);
            }}
        """

    # 这个函数块负责处理show详情标签picker，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_detail_tag_picker(self) -> None:
        if not self._detail_target_entries():
            return
        popup = self.detail_tag_picker_popup
        if popup is None:
            popup = QFrame(self)
            popup.setObjectName("ResourceBrowserTagPickerPopup")
            popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            popup.destroyed.connect(lambda *_: self._forget_detail_tag_picker())
            popup_layout = QVBoxLayout(popup)
            popup_layout.setContentsMargins(8, 8, 8, 8)
            popup_layout.setSpacing(8)

            header = QWidget()
            header.setObjectName("ResourceBrowserTagPickerHeader")
            header_layout = QHBoxLayout(header)
            header_layout.setContentsMargins(4, 0, 4, 7)
            header_layout.setSpacing(6)

            search_icon = QLabel(tr("card_browser.show_detail_tag_picker.text_35d70d63b7"))
            search_icon.setObjectName("ResourceBrowserTagPickerFooter")
            header_layout.addWidget(search_icon)

            search = QLineEdit()
            search.setObjectName("ResourceBrowserTagPickerSearch")
            search.setPlaceholderText(tr("card_browser.show_tag_group_tag_picker.text_16ad6d3cd0"))
            search.setClearButtonEnabled(True)
            search.textChanged.connect(lambda *_: self._refresh_detail_tag_picker())
            search.returnPressed.connect(self._activate_detail_tag_picker_search)
            header_layout.addWidget(search, 1)

            close_button = QPushButton("×")
            close_button.setObjectName("ResourceBrowserTagPickerIconButton")
            close_button.setFixedSize(28, 28)
            close_button.setToolTip(tr("card_browser.show_detail_tag_picker.text_6c14bd7f6f"))
            close_button.clicked.connect(self._close_detail_tag_picker)
            header_layout.addWidget(close_button)

            popup_layout.addWidget(header)

            scroll = ResourceFloatingScrollArea()
            scroll.setObjectName("ResourceBrowserTagPickerScroll")
            scroll.setWidgetResizable(True)
            list_host = QWidget()
            list_host.setObjectName("ResourceBrowserTagPickerList")
            list_layout = QVBoxLayout(list_host)
            list_layout.setContentsMargins(0, 0, 0, 0)
            list_layout.setSpacing(4)
            scroll.setWidget(list_host)
            popup_layout.addWidget(scroll, 1)

            footer = QLabel(tr("card_browser.show_detail_tag_picker.text_a9413b372b"))
            footer.setObjectName("ResourceBrowserTagPickerFooter")
            popup_layout.addWidget(footer)

            self.detail_tag_picker_popup = popup
            self.detail_tag_picker_search = search
            self.detail_tag_picker_list = list_layout

        self._position_detail_tag_picker()
        self._refresh_detail_tag_picker()
        popup.show()
        popup.raise_()
        if self.detail_tag_picker_search is not None:
            self.detail_tag_picker_search.setFocus()

    # 这个函数块负责忘记详情标签picker状态，把用户移除动作同步到缓存。
    def _forget_detail_tag_picker(self) -> None:
        self.detail_tag_picker_popup = None
        self.detail_tag_picker_search = None
        self.detail_tag_picker_list = None

    # 这个函数块负责关闭详情标签picker相关 UI 或后台资源，避免残留引用。
    def _close_detail_tag_picker(self) -> None:
        popup = getattr(self, "detail_tag_picker_popup", None)
        if popup is not None:
            popup.close()
        self._forget_detail_tag_picker()

    # 这个函数块负责处理position详情标签picker，服务浏览器网格、侧栏或详情的当前运行路径。
    def _position_detail_tag_picker(self) -> None:
        popup = getattr(self, "detail_tag_picker_popup", None)
        detail_panel = getattr(self, "detail_panel", None)
        if popup is None or detail_panel is None:
            return
        available_width = max(320, detail_panel.x() - 18)
        width = min(480, available_width)
        x = max(8, detail_panel.x() - width - 12)
        y = max(54, self.title_bar.height() + 10 if hasattr(self, "title_bar") else 54)
        height = max(300, self.height() - y - 28)
        popup.setGeometry(x, y, width, height)

    # 这个函数块负责刷新详情标签picker视图或缓存，保持当前筛选和选择语义。
    def _refresh_detail_tag_picker(self) -> None:
        layout = getattr(self, "detail_tag_picker_list", None)
        if layout is None:
            return
        self._clear_layout(layout)
        entries = self._detail_target_entries()
        if not entries:
            return

        if len(entries) > 1:
            selected_tags = self._common_detail_tags(entries)
        else:
            selected_tags = self._entry_all_tags(entries[0])
        selected_set = set(selected_tags)
        counts = self._tag_counts()
        manual_counts = self._manual_tag_counts() if hasattr(self, "_manual_tag_counts") else {}
        manual_tags = self._manual_tags() if hasattr(self, "_manual_tags") else []
        query = self.detail_tag_picker_search.text().strip() if self.detail_tag_picker_search is not None else ""

        if query:
            lower = query.lower()
            exact_exists = any(tag.lower() == lower for tag in manual_tags)
            if not exact_exists and self._detail_tag_text_is_valid(query, warn=False):
                layout.addWidget(self._make_detail_tag_picker_row(query, create=True))

            matches = [tag for tag in manual_tags if lower in tag.lower()]
            matches.sort(key=lambda tag: (tag not in selected_set, -manual_counts.get(tag, 0), tag.lower()))
            for tag in matches[:18]:
                layout.addWidget(self._make_detail_tag_picker_row(
                    tag,
                    selected=tag in selected_set,
                    count=manual_counts.get(tag, 0),
                ))
            if not matches and exact_exists:
                self._add_detail_tag_picker_empty(tr("card_browser.refresh_detail_tag_picker.text_d586197e3b"))
        else:
            if selected_tags:
                self._add_detail_tag_picker_section(tr("card_browser.refresh_detail_tag_picker.text_63f9e3aed3", value1=len(selected_tags)))
                for tag in selected_tags:
                    layout.addWidget(self._make_detail_tag_picker_row(
                        tag,
                        selected=True,
                        count=counts.get(tag, 0),
                    ))

            recommended = self._recommended_detail_tags(
                manual_tags,
                manual_counts,
                selected_set=selected_set,
            )
            self._add_detail_tag_picker_section(tr("card_browser.refresh_detail_tag_picker.text_d84095ed96", value1=min(10, len(recommended))))
            if recommended:
                for tag in recommended[:10]:
                    layout.addWidget(self._make_detail_tag_picker_row(
                        tag,
                        selected=False,
                        count=manual_counts.get(tag, 0),
                        recommended=True,
                    ))
            else:
                self._add_detail_tag_picker_empty(tr("card_browser.refresh_detail_tag_picker.text_36a0d1bd56"))

        layout.addStretch(1)

    # 这个函数块负责排序添加标签面板推荐项，只推荐用户手动标签并优先展示刚创建/刚使用的标签。
    def _recommended_detail_tags(
        self,
        manual_tags: list[str],
        manual_counts: dict[str, int],
        *,
        selected_set: set[str],
    ) -> list[str]:
        recent_manual = [
            str(tag).strip()
            for tag in list(getattr(self, "_detail_recent_manual_tags", []) or [])
            if str(tag).strip()
        ]
        recent_rank = {tag: index for index, tag in enumerate(recent_manual)}
        recommended = [tag for tag in manual_tags if tag not in selected_set]
        recommended.sort(key=lambda tag: (
            tag not in recent_rank,
            recent_rank.get(tag, 9999),
            -manual_counts.get(tag, 0),
            tag.lower(),
        ))
        return recommended

    # 这个函数块负责处理添加详情标签pickersection，服务浏览器网格、侧栏或详情的当前运行路径。
    def _add_detail_tag_picker_section(self, text: str) -> None:
        layout = getattr(self, "detail_tag_picker_list", None)
        if layout is None:
            return
        label = QLabel(text)
        label.setObjectName("ResourceBrowserTagPickerSection")
        layout.addWidget(label)

    # 这个函数块负责处理添加详情标签picker空结果，服务浏览器网格、侧栏或详情的当前运行路径。
    def _add_detail_tag_picker_empty(self, text: str) -> None:
        layout = getattr(self, "detail_tag_picker_list", None)
        if layout is None:
            return
        label = QLabel(text)
        label.setObjectName("ResourceBrowserTagPickerEmpty")
        layout.addWidget(label)

    # 这个函数块负责创建详情标签picker行对象，集中处理默认值和兼容参数。
    def _make_detail_tag_picker_row(
        self,
        tag: str,
        *,
        selected: bool = False,
        create: bool = False,
        count: int = 0,
        recommended: bool = False,
    ) -> QPushButton:
        if create:
            text = tr("card_browser.make_detail_tag_picker_row.text_2f60dabac2", value1=tag)
        else:
            prefix = "✓ " if selected else ("★ " if recommended else "")
            suffix = f" ({count})" if count > 0 else ""
            text = f"{prefix}{tag}{suffix}"
        button = QPushButton(text)
        button.setObjectName("ResourceBrowserTagPickerRow")
        button.setProperty("selected", "true" if selected else "false")
        button.setProperty("create", "true" if create else "false")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if create:
            button.clicked.connect(lambda _checked=False, value=tag: self._add_detail_tag_from_picker(value))
        else:
            button.clicked.connect(lambda _checked=False, value=tag: self._toggle_detail_tag_from_picker(value))
        return button

    # 这个函数块负责处理详情标签文本isvalid，服务浏览器网格、侧栏或详情的当前运行路径。
    def _detail_tag_text_is_valid(self, tag: str, *, warn: bool = True) -> bool:
        if not tag:
            return False
        if any(char in tag for char in "\r\n\t"):
            if warn:
                QMessageBox.warning(self, tr("card_browser.detail_tag_text_is_valid.text_8003e1a23f"), tr("card_browser.detail_tag_text_is_valid.text_c1d0e50b13"))
            return False
        return True

    # 这个函数块负责处理激活详情标签picker搜索，服务浏览器网格、侧栏或详情的当前运行路径。
    def _activate_detail_tag_picker_search(self) -> None:
        search = getattr(self, "detail_tag_picker_search", None)
        if search is None:
            return
        tag = search.text().strip()
        if not self._detail_tag_text_is_valid(tag):
            return
        manual_tags = self._manual_tags() if hasattr(self, "_manual_tags") else []
        match = next((value for value in manual_tags if value.lower() == tag.lower()), "")
        if match:
            self._toggle_detail_tag_from_picker(match)
        else:
            self._add_detail_tag_from_picker(tag)

    # 这个函数块负责处理toggle详情标签来源picker，服务浏览器网格、侧栏或详情的当前运行路径。
    def _toggle_detail_tag_from_picker(self, tag: str) -> None:
        entries = self._detail_target_entries()
        if not entries:
            return
        tag = str(tag).strip()
        if not self._detail_tag_text_is_valid(tag):
            return
        enabled = not all(tag in self._entry_all_tags(entry) for entry in entries)
        self._apply_detail_tag_to_entries(entries, tag, enabled=enabled)

    # 这个函数块负责处理添加详情标签来源picker，服务浏览器网格、侧栏或详情的当前运行路径。
    def _add_detail_tag_from_picker(self, tag: str) -> None:
        entries = self._detail_target_entries()
        if not entries:
            return
        tag = str(tag).strip()
        if not self._detail_tag_text_is_valid(tag):
            return
        self._apply_detail_tag_to_entries(entries, tag, enabled=True)
        if self.detail_tag_picker_search is not None:
            self.detail_tag_picker_search.setText(tag)

    # 这个函数块负责应用详情标签到条目结果，把后台数据转换为当前 UI 状态。
    def _apply_detail_tag_to_entries(self, entries: list[ResourceBrowserEntry], tag: str, *, enabled: bool) -> None:
        changed = False
        for entry in entries:
            tags = self._entry_manual_tags(entry)
            if enabled:
                if tag in tags:
                    continue
                tags.append(tag)
            else:
                if tag not in tags:
                    continue
                tags = [value for value in tags if value != tag]
            self._set_entry_user_tags(entry, tags)
            changed = True
        if changed:
            if enabled:
                self._remember_detail_manual_tag(tag)
            self._save_tag_metadata()
            self._store_report_entries(self.report, self.entries)
            self._store_persistent_browser_snapshot()
        self._update_detail_tags(entries if len(entries) > 1 else entries[0])
        self._populate_categories_for_tag_picker()
        self._show_current_selection_detail()
        self._refresh_detail_tag_picker()

    # 这个函数块负责记录本次会话刚使用的手动标签，让新增标签优先出现在推荐区。
    def _remember_detail_manual_tag(self, tag: str) -> None:
        tag = str(tag or "").strip()
        if not tag:
            return
        recent = [
            str(value).strip()
            for value in list(getattr(self, "_detail_recent_manual_tags", []) or [])
            if str(value).strip() and str(value).strip() != tag
        ]
        recent.insert(0, tag)
        self._detail_recent_manual_tags = recent[:20]

    # 这个函数块负责处理populatecategories用于标签picker，服务浏览器网格、侧栏或详情的当前运行路径。
    def _populate_categories_for_tag_picker(self) -> None:
        selection_model = self.category_tree.selectionModel() if hasattr(self, "category_tree") else None
        blocker = QSignalBlocker(selection_model) if selection_model is not None else None
        try:
            self._populate_categories()
        finally:
            del blocker

    # 这个函数块负责处理移除详情标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _remove_detail_tag(self, tag: str) -> None:
        entries = self._detail_target_entries()
        if not entries:
            return
        tag = str(tag or "").strip()
        if not tag:
            return
        target_text = tr("card_browser.remove_detail_tag.text_e33c3b0bdc") if len(entries) == 1 else tr("card_browser.remove_detail_tag.text_11cdf03498", value1=len(entries))
        reply = QMessageBox.question(
            self,
            tr("card_browser.remove_detail_tag.text_e2e2755833"),
            tr("card_browser.remove_detail_tag.text_e7bcd0cfe2", value1=target_text, value2=tag),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._apply_detail_tag_to_entries(entries, tag, enabled=False)
