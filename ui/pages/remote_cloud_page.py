from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QComboBox,
)

from PySide6.QtCore import QUrl

from core.koi_tools import (
    ZipmodRemoteSource,
    list_zipmod_remote_sources,
    query_zipmod_remote_links,
    scrape_sideloader_source,
    upsert_zipmod_remote_source,
)


REMOTE_LINK_URL_ROLE = int(Qt.ItemDataRole.UserRole.value) + 1


def _now_text() -> str:
    return datetime.now().strftime("%H:%M:%S")


class RemoteCloudScrapeWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, source: ZipmodRemoteSource, max_pages: int = 300) -> None:
        super().__init__()
        self.source = source
        self.max_pages = max_pages
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self) -> None:
        try:
            def progress(current: int, total: int, message: str) -> bool:
                self.progress.emit(int(current or 0), int(total or 0), str(message or ""))
                return not self.cancelled

            result = scrape_sideloader_source(
                self.source,
                max_pages=self.max_pages,
                progress_callback=progress,
            )
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


def setup_remote_cloud_page(window):
    self = window
    self.tab_remote_cloud.setObjectName("RemoteCloudPage")
    self.remote_cloud_thread = None
    self.remote_cloud_worker = None

    layout = QVBoxLayout(self.tab_remote_cloud)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    top_row = QHBoxLayout()
    top_row.setContentsMargins(0, 0, 0, 0)
    top_row.setSpacing(8)

    source_group, source_layout = self.create_card("远程下载源", "KoiSharePanel")
    _apply_remote_card_layout(source_layout)
    source_group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    hint = QLabel("维护 Sideloader / autoindex 目录源。保存后可抓取远程 zipmod 链接，链接记录保存在本地缓存中。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    source_layout.addWidget(hint)

    source_select_row = QHBoxLayout()
    source_select_row.setContentsMargins(0, 0, 0, 0)
    source_select_row.setSpacing(8)
    self.remote_cloud_source_combo = QComboBox()
    self.remote_cloud_source_combo.setObjectName("ValueComboBox")
    self.remote_cloud_source_combo.currentIndexChanged.connect(lambda _index: _load_selected_remote_source(self))
    self.btn_remote_cloud_refresh_sources = QPushButton("刷新源")
    self.btn_remote_cloud_refresh_sources.clicked.connect(lambda: refresh_remote_cloud_sources(self))
    source_select_row.addWidget(self.remote_cloud_source_combo, 1)
    source_select_row.addWidget(self.btn_remote_cloud_refresh_sources)
    source_layout.addLayout(source_select_row)

    self.remote_cloud_source_name = QLineEdit()
    self.remote_cloud_source_name.setObjectName("PathLineEdit")
    self.remote_cloud_source_name.setPlaceholderText("源名称，例如 Sideloader Mods")
    self.remote_cloud_source_url = QLineEdit()
    self.remote_cloud_source_url.setObjectName("PathLineEdit")
    self.remote_cloud_source_url.setPlaceholderText("根目录 URL，例如 https://example.com/mods/")
    source_layout.addWidget(self.remote_cloud_source_name)
    source_layout.addWidget(self.remote_cloud_source_url)

    source_actions = QHBoxLayout()
    source_actions.setContentsMargins(0, 0, 0, 0)
    source_actions.setSpacing(8)
    self.btn_remote_cloud_save_source = QPushButton("保存下载源")
    self.btn_remote_cloud_save_source.setObjectName("PrimaryActionButton")
    self.btn_remote_cloud_save_source.clicked.connect(lambda: save_remote_cloud_source(self))
    self.btn_remote_cloud_open_source = QPushButton("打开源")
    self.btn_remote_cloud_open_source.clicked.connect(lambda: open_remote_cloud_source(self))
    self.btn_remote_cloud_scrape = QPushButton("抓取 Sideloader")
    self.btn_remote_cloud_scrape.clicked.connect(lambda: start_remote_cloud_scrape(self))
    for button in (self.btn_remote_cloud_refresh_sources, self.btn_remote_cloud_save_source, self.btn_remote_cloud_open_source, self.btn_remote_cloud_scrape):
        button.setFixedHeight(30)
    source_actions.addWidget(self.btn_remote_cloud_save_source)
    source_actions.addWidget(self.btn_remote_cloud_open_source)
    source_actions.addWidget(self.btn_remote_cloud_scrape)
    source_actions.addStretch(1)
    source_layout.addLayout(source_actions)
    top_row.addWidget(source_group, 3)

    log_group, log_layout = self.create_card("远程任务日志", "KoiShareQueuePanel")
    _apply_remote_card_layout(log_layout)
    log_group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    self.remote_cloud_log_text = QTextEdit()
    self.remote_cloud_log_text.setObjectName("LogConsole")
    self.remote_cloud_log_text.setReadOnly(True)
    self.remote_cloud_log_text.setMinimumHeight(164)
    self.remote_cloud_log_text.setPlaceholderText("远程源保存、抓取进度和错误会显示在这里。")
    log_layout.addWidget(self.remote_cloud_log_text)
    top_row.addWidget(log_group, 2)
    layout.addLayout(top_row)

    links_group, links_layout = self.create_card("远程 zipmod 链接", "KoiShareQueuePanel")
    _apply_remote_card_layout(links_layout)
    links_group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    filter_row = QHBoxLayout()
    filter_row.setContentsMargins(0, 0, 0, 0)
    filter_row.setSpacing(8)
    self.remote_cloud_search_line = QLineEdit()
    self.remote_cloud_search_line.setObjectName("PathLineEdit")
    self.remote_cloud_search_line.setPlaceholderText("搜索文件名、路径或描述")
    self.remote_cloud_search_line.returnPressed.connect(lambda: refresh_remote_cloud_links(self))
    self.btn_remote_cloud_search = QPushButton("搜索")
    self.btn_remote_cloud_search.clicked.connect(lambda: refresh_remote_cloud_links(self))
    self.btn_remote_cloud_copy_url = QPushButton("复制链接")
    self.btn_remote_cloud_copy_url.clicked.connect(lambda: copy_selected_remote_link(self))
    self.btn_remote_cloud_open_url = QPushButton("打开链接")
    self.btn_remote_cloud_open_url.clicked.connect(lambda: open_selected_remote_link(self))
    for button in (self.btn_remote_cloud_search, self.btn_remote_cloud_copy_url, self.btn_remote_cloud_open_url):
        button.setFixedHeight(30)
    filter_row.addWidget(self.remote_cloud_search_line, 1)
    filter_row.addWidget(self.btn_remote_cloud_search)
    filter_row.addWidget(self.btn_remote_cloud_copy_url)
    filter_row.addWidget(self.btn_remote_cloud_open_url)
    links_layout.addLayout(filter_row)

    self.remote_cloud_links_table = QTableWidget(0, 6)
    self.remote_cloud_links_table.setObjectName("RemoteCloudLinksTable")
    self.remote_cloud_links_table.setHorizontalHeaderLabels(["文件名", "大小", "更新时间", "来源", "相对路径", "URL"])
    self.remote_cloud_links_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    self.remote_cloud_links_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    self.remote_cloud_links_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    self.remote_cloud_links_table.setAlternatingRowColors(True)
    self.remote_cloud_links_table.verticalHeader().setVisible(False)
    header = self.remote_cloud_links_table.horizontalHeader()
    header.setStretchLastSection(True)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
    header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
    links_layout.addWidget(self.remote_cloud_links_table, 1)

    self.remote_cloud_links_status = QLabel("未加载远程链接。")
    self.remote_cloud_links_status.setObjectName("ToolHintLabel")
    links_layout.addWidget(self.remote_cloud_links_status)
    layout.addWidget(links_group, 1)

    refresh_remote_cloud_sources(self)
    refresh_remote_cloud_links(self)


def _apply_remote_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(7)


def _append_remote_log(self, message: str) -> None:
    if hasattr(self, "remote_cloud_log_text"):
        self.remote_cloud_log_text.append(f"[{_now_text()}] {message}")


def refresh_remote_cloud_sources(self) -> None:
    sources = list_zipmod_remote_sources()
    combo = getattr(self, "remote_cloud_source_combo", None)
    if combo is None:
        return
    current = combo.currentData()
    combo.blockSignals(True)
    combo.clear()
    combo.addItem("新建远程源", "")
    for source in sources:
        status = source.last_status or "未抓取"
        combo.addItem(f"{source.name} · {status}", source.source_key)
    if current:
        index = combo.findData(current)
        if index >= 0:
            combo.setCurrentIndex(index)
    combo.blockSignals(False)
    _load_selected_remote_source(self)


def _source_by_key(source_key: str) -> ZipmodRemoteSource | None:
    for source in list_zipmod_remote_sources():
        if source.source_key == source_key:
            return source
    return None


def _load_selected_remote_source(self) -> None:
    combo = getattr(self, "remote_cloud_source_combo", None)
    if combo is None:
        return
    source_key = str(combo.currentData() or "")
    source = _source_by_key(source_key) if source_key else None
    self.remote_cloud_selected_source = source
    if source is None:
        self.remote_cloud_source_name.setText("")
        self.remote_cloud_source_url.setText("")
        return
    self.remote_cloud_source_name.setText(source.name)
    self.remote_cloud_source_url.setText(source.root_url)
    refresh_remote_cloud_links(self)


def save_remote_cloud_source(self) -> None:
    name = self.remote_cloud_source_name.text().strip()
    url = self.remote_cloud_source_url.text().strip()
    if not url:
        QMessageBox.warning(self, "远程源未填写", "请填写远程目录 URL。")
        return
    selected = getattr(self, "remote_cloud_selected_source", None)
    source_key = selected.source_key if selected else ""
    try:
        source = upsert_zipmod_remote_source(
            source_key=source_key,
            name=name or "远程源",
            root_url=url,
        )
    except Exception as exc:
        QMessageBox.warning(self, "保存失败", str(exc))
        return
    _append_remote_log(self, f"已保存远程源：{source.name} -> {source.root_url}")
    refresh_remote_cloud_sources(self)
    index = self.remote_cloud_source_combo.findData(source.source_key)
    if index >= 0:
        self.remote_cloud_source_combo.setCurrentIndex(index)
    self.remote_cloud_selected_source = source
    return source


def open_remote_cloud_source(self) -> None:
    url = self.remote_cloud_source_url.text().strip()
    if not url:
        return
    QDesktopServices.openUrl(QUrl(url))


def _selected_remote_source(self) -> ZipmodRemoteSource | None:
    source = getattr(self, "remote_cloud_selected_source", None)
    if source is not None:
        return source
    key = str(getattr(self.remote_cloud_source_combo, "currentData", lambda: "")() or "")
    return _source_by_key(key) if key else None


def start_remote_cloud_scrape(self) -> None:
    if getattr(self, "remote_cloud_thread", None) is not None:
        QMessageBox.information(self, "任务运行中", "远程抓取任务仍在运行，请稍候。")
        return
    source = _selected_remote_source(self)
    if source is None:
        source = save_remote_cloud_source(self)
    if source is None:
        return

    thread = QThread(self)
    worker = RemoteCloudScrapeWorker(source)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.progress.connect(lambda current, total, message: _on_remote_scrape_progress(self, current, total, message))
    worker.finished.connect(lambda result: _on_remote_scrape_finished(self, result))
    worker.failed.connect(lambda error: _on_remote_scrape_failed(self, error))
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.finished.connect(lambda: _clear_remote_scrape_thread(self))
    self.remote_cloud_thread = thread
    self.remote_cloud_worker = worker
    self.btn_remote_cloud_scrape.setEnabled(False)
    _append_remote_log(self, f"开始抓取：{source.name}")
    thread.start()


def _clear_remote_scrape_thread(self) -> None:
    self.remote_cloud_thread = None
    self.remote_cloud_worker = None
    if hasattr(self, "btn_remote_cloud_scrape"):
        self.btn_remote_cloud_scrape.setEnabled(True)


def _on_remote_scrape_progress(self, current: int, total: int, message: str) -> None:
    name = message.rstrip("/").rsplit("/", 1)[-1] or message
    _append_remote_log(self, f"抓取目录 {current}/{total}：{name}")


def _on_remote_scrape_finished(self, result) -> None:
    _append_remote_log(
        self,
        f"抓取完成：访问 {result.visited_pages} 页，发现 {result.discovered_links} 个链接，写入 {result.stored_links} 个。"
    )
    for warning in getattr(result, "warnings", []) or []:
        _append_remote_log(self, f"警告：{warning}")
    for error in getattr(result, "errors", []) or []:
        _append_remote_log(self, f"错误：{error}")
    refresh_remote_cloud_sources(self)
    refresh_remote_cloud_links(self)


def _on_remote_scrape_failed(self, error: str) -> None:
    _append_remote_log(self, f"抓取失败：{error}")
    QMessageBox.warning(self, "抓取失败", error)


def refresh_remote_cloud_links(self) -> None:
    table = getattr(self, "remote_cloud_links_table", None)
    if table is None:
        return
    source_key = ""
    source = _selected_remote_source(self)
    if source is not None:
        source_key = source.source_key
    keyword = self.remote_cloud_search_line.text().strip() if hasattr(self, "remote_cloud_search_line") else ""
    links = query_zipmod_remote_links(source_key=source_key, keyword=keyword, limit=500)

    table.setRowCount(0)
    for row, link in enumerate(links):
        table.insertRow(row)
        values = [
            link.name,
            link.size_text or _format_bytes(link.size_bytes),
            link.upload_time_text,
            link.source_key,
            link.relative_path,
            link.url,
        ]
        for col, value in enumerate(values):
            item = QTableWidgetItem(str(value or ""))
            item.setData(REMOTE_LINK_URL_ROLE, link.url)
            table.setItem(row, col, item)
    if hasattr(self, "remote_cloud_links_status"):
        label = f"已显示 {len(links)} 条远程链接。"
        if source is not None:
            label += f" 当前源：{source.name}。"
        self.remote_cloud_links_status.setText(label)


def _format_bytes(value: int) -> str:
    size = int(value or 0)
    if size <= 0:
        return ""
    units = ["B", "KB", "MB", "GB", "TB"]
    current = float(size)
    unit = units[0]
    for unit in units:
        if current < 1024 or unit == units[-1]:
            break
        current /= 1024
    return f"{current:.1f}{unit}" if unit != "B" else f"{int(current)}B"


def _selected_remote_link_url(self) -> str:
    table = getattr(self, "remote_cloud_links_table", None)
    if table is None:
        return ""
    row = table.currentRow()
    if row < 0:
        return ""
    item = table.item(row, 0)
    if item is None:
        return ""
    return str(item.data(REMOTE_LINK_URL_ROLE) or "")


def copy_selected_remote_link(self) -> None:
    url = _selected_remote_link_url(self)
    if not url:
        return
    QApplication.clipboard().setText(url)
    _append_remote_log(self, f"已复制链接：{url}")


def open_selected_remote_link(self) -> None:
    url = _selected_remote_link_url(self)
    if not url:
        return
    QDesktopServices.openUrl(QUrl(url))
