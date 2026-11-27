from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.i18n import configure_i18n  # noqa: E402


HAN_RE = re.compile(r"[\u3400-\u9fff]")
MISSING_RE = re.compile(r"\[\[[^]]+]]")
PUBLIC_PAGE_INDEXES = (0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)
HAN_ALLOW_EXACT = {"简体中文", "繁體中文", "日本語"}
HAN_ALLOW_SUBSTRINGS = ("朦胧の彼岸", "【哈基🧊 】")


def _widget_texts(window, excluded_roots) -> list[tuple[str, str]]:
    from PySide6.QtWidgets import (
        QAbstractButton,
        QComboBox,
        QGroupBox,
        QLabel,
        QTabWidget,
        QTableWidget,
        QWidget,
    )

    values: list[tuple[str, str]] = []
    for widget in [window, *window.findChildren(QWidget)]:
        if not hasattr(widget, "objectName"):
            continue
        if any(
            widget is root or (root is not None and root.isAncestorOf(widget))
            for root in excluded_roots
            if root is not None
        ):
            continue
        name = widget.objectName() or type(widget).__name__
        texts: list[str] = []
        if isinstance(widget, (QAbstractButton, QLabel)):
            texts.append(widget.text())
        if isinstance(widget, QGroupBox):
            texts.append(widget.title())
        if isinstance(widget, QComboBox):
            texts.extend(widget.itemText(index) for index in range(widget.count()))
        if isinstance(widget, QTabWidget):
            texts.extend(widget.tabText(index) for index in range(widget.count()))
        if isinstance(widget, QTableWidget):
            for column in range(widget.columnCount()):
                item = widget.horizontalHeaderItem(column)
                if item is not None:
                    texts.append(item.text())
        for text in texts:
            clean = str(text or "").strip()
            if clean:
                values.append((name, clean))
    return values


def _koi_editor_layout_issues(window, page) -> list[str]:
    from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton, QWidget

    issues: list[str] = []
    for button in page.findChildren(QPushButton):
        if (
            not button.isVisible()
            or button.objectName() != "KoiEditorHeaderActionButton"
        ):
            continue
        if button.sizeHint().width() > button.width():
            issues.append(
                f"button text clipped: {button.text()!r} "
                f"({button.width()} < {button.sizeHint().width()})"
            )

    for header_name in (
        "KoiEditorFieldsHeader",
        "KoiEditorQueueHeader",
        "KoiEditorReportHeader",
    ):
        header = page.findChild(QWidget, header_name)
        if header is None:
            issues.append(f"missing responsive header: {header_name}")
            continue
        children = [
            child
            for child in header.children()
            if isinstance(child, QWidget) and child.isVisible()
        ]
        for index, first in enumerate(children):
            first_rect = first.geometry().adjusted(1, 1, -1, -1)
            if not header.rect().contains(first.geometry()):
                issues.append(
                    f"{header_name} child outside header: {first.objectName() or type(first).__name__}"
                )
            for second in children[index + 1 :]:
                if first_rect.intersects(second.geometry().adjusted(1, 1, -1, -1)):
                    issues.append(
                        f"{header_name} children overlap: "
                        f"{first.objectName() or type(first).__name__} / "
                        f"{second.objectName() or type(second).__name__}"
                    )

    profile_tabs = getattr(window, "koi_editor_profile_tabs", None)
    if profile_tabs is None:
        issues.append("missing profile tabs")
        return issues
    original_index = profile_tabs.currentIndex()
    try:
        for tab_index in range(profile_tabs.count()):
            profile_tabs.setCurrentIndex(tab_index)
            QApplication.processEvents()
            tab = profile_tabs.currentWidget()
            for check in tab.findChildren(QCheckBox):
                if not check.isVisible():
                    continue
                if (
                    check.geometry().right() > tab.width()
                    or check.geometry().bottom() > tab.height()
                ):
                    issues.append(
                        f"profile tab {tab_index} checkbox outside page: {check.text()!r}"
                    )
    finally:
        profile_tabs.setCurrentIndex(original_index)
        QApplication.processEvents()
    return sorted(set(issues))


def _sponsor_channel_issues(page, locale: str) -> list[str]:
    from PySide6.QtWidgets import QWidget

    from app.sponsorship import sponsor_channel_for_locale

    expected = sponsor_channel_for_locale(locale)
    issues: list[str] = []
    for widget in page.findChildren(QWidget):
        channel = str(widget.property("sponsorChannel") or "").strip()
        if channel not in {"afdian", "kofi"}:
            continue
        should_be_visible = channel == expected
        if should_be_visible == widget.isHidden():
            state = "hidden" if should_be_visible else "visible"
            issues.append(
                f"{channel} sponsor widget unexpectedly {state}: "
                f"{widget.objectName() or type(widget).__name__}"
            )
    return sorted(set(issues))


def _capture_koi_editor_tabs(window, locale: str, output_dir: Path) -> None:
    from PySide6.QtWidgets import QApplication

    profile_tabs = window.koi_editor_profile_tabs
    report_tabs = window.koi_editor_tabs
    output_dir.mkdir(parents=True, exist_ok=True)
    for profile_index in range(profile_tabs.count()):
        profile_tabs.setCurrentIndex(profile_index)
        report_tabs.setCurrentIndex(0)
        QApplication.processEvents()
        window.grab().save(
            str(output_dir / f"{locale}-page-3-profile-{profile_index}.png")
        )
    profile_tabs.setCurrentIndex(0)
    for report_index in range(report_tabs.count()):
        report_tabs.setCurrentIndex(report_index)
        QApplication.processEvents()
        window.grab().save(
            str(output_dir / f"{locale}-page-3-report-{report_index}.png")
        )


def run_smoke(locale: str, output_dir: Path | None) -> dict[str, object]:
    configure_i18n(locale, ROOT)
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication, QTabWidget

    app = QApplication.instance() or QApplication(["smoke_i18n_ui"])
    app.setQuitOnLastWindowClosed(False)

    import app.main_window as main_window

    with tempfile.TemporaryDirectory(prefix="onion-i18n-smoke-") as tmp:
        app_dir = Path(tmp)
        (app_dir / "OnionProtocol_config.json").write_text(
            json.dumps({"language": locale, "update_check": {"enabled": False}}),
            encoding="utf-8",
        )
        main_window.get_app_dir = lambda: app_dir
        main_window.AutoUnpackerApp.config_load_candidates = lambda self: [
            Path(self.config_file)
        ]
        main_window.auto_load_zipmod_index_on_startup = lambda *_args, **_kwargs: None
        main_window.AutoUnpackerApp.check_environment_startup = lambda _self: None
        main_window.AutoUnpackerApp.start_update_check = lambda _self, silent=True: None

        window = main_window.AutoUnpackerApp()
        window.resize(1340, 840)
        window.show()
        app.processEvents()

        excluded_roots = ()
        page_results: list[dict[str, object]] = []
        all_texts: list[tuple[str, str]] = []
        all_layout_issues: list[str] = []
        for index in PUBLIC_PAGE_INDEXES:
            window.switch_page(index)
            app.processEvents()
            page = window.content_stack.widget(index)
            for tabs in page.findChildren(QTabWidget):
                for tab_index in range(tabs.count()):
                    tabs.setCurrentIndex(tab_index)
                    app.processEvents()
            texts = _widget_texts(page, excluded_roots)
            all_texts.extend(texts)
            missing = sorted({text for _name, text in texts if MISSING_RE.search(text)})
            han = sorted(
                {
                    text
                    for _name, text in texts
                    if HAN_RE.search(text)
                    and text not in HAN_ALLOW_EXACT
                    and not any(value in text for value in HAN_ALLOW_SUBSTRINGS)
                }
            )
            layout_issues = _sponsor_channel_issues(page, locale)
            if index == 3:
                layout_issues.extend(_koi_editor_layout_issues(window, page))
                layout_issues = sorted(set(layout_issues))
            all_layout_issues.extend(layout_issues)
            page_results.append(
                {
                    "index": index,
                    "missing": missing,
                    "han": han,
                    "layout": layout_issues,
                }
            )
            if output_dir is not None and index in {0, 2, 3, 6, 11}:
                output_dir.mkdir(parents=True, exist_ok=True)
                window.grab().save(str(output_dir / f"{locale}-page-{index}.png"))
                if index == 3:
                    _capture_koi_editor_tabs(window, locale, output_dir)

        window.close()
        app.processEvents()
        QCoreApplication.sendPostedEvents()

    missing = sorted({text for _name, text in all_texts if MISSING_RE.search(text)})
    han = sorted(
        {
            text
            for _name, text in all_texts
            if HAN_RE.search(text)
            and text not in HAN_ALLOW_EXACT
            and not any(value in text for value in HAN_ALLOW_SUBSTRINGS)
        }
    )
    return {
        "locale": locale,
        "text_count": len(all_texts),
        "missing": missing,
        "han": han if locale == "en-US" else [],
        "layout": sorted(set(all_layout_issues)),
        "pages": page_results,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "locale",
        choices=("zh-CN", "en-US", "zh-TW", "ja-JP", "ko-KR", "ru-RU"),
    )
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    result = run_smoke(args.locale, args.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["missing"] or result["han"] or result["layout"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
