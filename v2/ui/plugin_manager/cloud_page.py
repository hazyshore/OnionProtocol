from __future__ import annotations

import functools
import urllib.parse
from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QThread, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QMessageBox, QLineEdit, QPlainTextEdit, QProgressDialog, QPushButton, QSplitter,
    QTableView, QTextEdit, QVBoxLayout, QWidget,
)

from app.i18n import tr
from app.version import APP_VERSION
from core.koi_loader.plugin_cloud_auth import load_or_create_plugin_cloud_identity, register_plugin_cloud_device
from core.koi_loader.plugin_cloud_catalog import (
    CloudPluginPackage, CloudPluginRelease, PluginCatalog, fetch_plugin_catalog,
    normalize_plugin_cloud_config, plugin_cloud_config_to_dict,
)
from core.koi_loader.plugin_cloud_download import download_plugin_release
from core.koi_loader.plugin_environment_profile import (
    PluginEnvironmentHealth,
    check_environment_profile,
)
from core.koi_loader.plugin_manager import configured_plugin_paths, list_plugin_operation_batches, restore_plugin_operation_batch
from core.koi_loader.plugin_version_plan import (
    CloudPluginInstallPlan, apply_cloud_plugin_install, discard_cloud_plugin_plan,
    load_plugin_receipt, prepare_cloud_plugin_install,
)
from core.update_checker import compare_versions
from ui.dialogs import ThemedDialog
from ui.rounded_tables import wrap_table
from ui.plugin_manager.splitter import configure_plugin_splitter


# Review provenance is useful to catalog maintainers, but it is not player-
# facing plugin copy.  Strip the annotation when rendering older catalogs so
# a stale index cannot expose internal wording in the detail panel.
_HIDDEN_PROVENANCE_MARKERS = (
    "朋友提供版本",
    "朋友提供",
    "friend-provided build",
    "friend-provided version",
    "friend provided build",
    "friend provided version",
)


def _visible_cloud_text(value: object) -> str:
    """Return player-facing copy without internal provenance annotations."""
    text = str(value or "").strip()
    for marker in _HIDDEN_PROVENANCE_MARKERS:
        text = text.replace(f"（{marker}）", "").replace(f"({marker})", "")
        text = text.replace(marker, "")
    text = " ".join(text.split()).strip(" -·,，;；")
    # Removing a parenthetical marker can leave a space before punctuation.
    return text.replace(" .", ".").replace(" ，", "，").replace(" 。", "。")


@dataclass
class CloudPluginRow:
    package: CloudPluginPackage
    release: CloudPluginRelease
    installed_version: str = ""
    installed_release_id: str = ""

    @property
    def action(self) -> str:
        if not self.installed_version:
            return "install"
        order = compare_versions(self.release.version, self.installed_version)
        return "upgrade" if order == 1 else "downgrade" if order == -1 else "reinstall" if order == 0 else "switch"


class CloudPluginTableModel(QAbstractTableModel):
    columns = (
        "plugin.cloud.name", "plugin.cloud.author", "plugin.cloud.installed",
        "plugin.cloud.selected_version", "plugin.cloud.channel", "plugin.cloud.action",
        "plugin.cloud.size", "plugin.cloud.status",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[CloudPluginRow] = []

    def set_rows(self, rows: list[CloudPluginRow]) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def row_at(self, row: int) -> CloudPluginRow | None:
        return self.rows[row] if 0 <= row < len(self.rows) else None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(self.columns[section])
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.row_at(index.row())
        if row is None:
            return None
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        author = _visible_cloud_text(row.package.author) or "-"
        values = (
            row.package.name,
            author,
            row.installed_version or tr("plugin.cloud.not_installed"),
            row.release.version,
            tr(f"plugin.cloud.channel.{row.release.channel}"),
            tr(f"plugin.cloud.action.{row.action}"),
            _format_size(row.release.artifact.size),
            tr(f"plugin.cloud.release_status.{row.release.status}"),
        )
        return values[index.column()]


# 作者和操作属于右侧详情区/按钮区的辅助信息；保留模型字段以兼容已有数据与排序，
# 但不在云端插件列表中占用横向空间。
CLOUD_HIDDEN_TABLE_COLUMNS = (1, 5)
# Keep only the name column wider by default. Other columns retain their
# existing Qt sizing/stretch behaviour and remain user-adjustable.
CLOUD_PLUGIN_NAME_DEFAULT_WIDTH = 240


class PluginCloudWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(str, object)
    failed = Signal(str, str, str)

    def __init__(self, action: str, payload: dict) -> None:
        super().__init__()
        self.action = action
        self.payload = payload
        self.cancelled = False

    @Slot()
    def run(self) -> None:
        try:
            if self.action == "refresh":
                config = normalize_plugin_cloud_config(self.payload.get("cloud_config"))
                result = fetch_plugin_catalog(config, force_refresh=bool(self.payload.get("force")), cancel_check=lambda: self.cancelled)
            elif self.action == "prepare":
                cloud = normalize_plugin_cloud_config(self.payload.get("cloud_config"))
                identity = None
                if cloud.auth_mode != "none":
                    identity = load_or_create_plugin_cloud_identity(cloud)
                    register_plugin_cloud_device(cloud, identity, app_version=APP_VERSION)
                release = self.payload["release"]
                catalog = self.payload["catalog"]
                downloaded = download_plugin_release(
                    cloud, identity, catalog, release,
                    progress_callback=lambda current, total: self.progress.emit(current, total, release.package_id),
                    cancel_check=lambda: self.cancelled,
                )
                if self.cancelled:
                    raise RuntimeError("cancelled")
                plan = prepare_cloud_plugin_install(
                    downloaded.path, release,
                    game=self.payload["game"], config=self.payload["paths_config"], current_scan=self.payload["scan"],
                )
                result = {"plan": plan, "cloud_config": plugin_cloud_config_to_dict(cloud)}
            elif self.action == "apply":
                result = apply_cloud_plugin_install(
                    self.payload["plan"], config=self.payload["paths_config"],
                    allow_reverse_dependency_risk=bool(self.payload.get("allow_risk")),
                )
            elif self.action == "restore":
                result = restore_plugin_operation_batch(self.payload["manifest_path"])
            elif self.action == "health":
                _game_root, bepinex = configured_plugin_paths(
                    self.payload["paths_config"], self.payload["profile"].game,
                )
                result = check_environment_profile(
                    self.payload["profile"], self.payload["scan"], bepinex,
                )
            else:
                raise RuntimeError("unsupported cloud action")
            self.finished.emit(self.action, result)
        except Exception as exc:
            self.failed.emit(self.action, str(getattr(exc, "code", "operation_failed")), str(exc))

    @Slot()
    def cancel(self) -> None:
        self.cancelled = True


class _CloudUiBridge(QObject):
    def __init__(self, window, thread: QThread, progress: QProgressDialog | None) -> None:
        super().__init__(window)
        self.window = window
        self.thread = thread
        self.progress = progress

    @Slot(int, int, str)
    def progress_changed(self, current: int, total: int, label: str) -> None:
        if self.progress:
            self.progress.setMaximum(max(1, total))
            self.progress.setValue(min(current, max(1, total)))
            self.progress.setLabelText(f"{label} ({current}/{total})")

    @Slot(str, object)
    def task_finished(self, action: str, result) -> None:
        _finish_cloud_task(self.window, action, result, self.progress)

    @Slot(str, str, str)
    def task_failed(self, action: str, code: str, detail: str) -> None:
        _fail_cloud_task(self.window, action, code, detail, self.progress)

    @Slot()
    def thread_finished(self) -> None:
        _clear_cloud_thread(self.window, self.thread, self)


def build_cloud_plugin_tab(window) -> QWidget:
    self = window
    self.plugin_cloud_catalog = None
    self.plugin_cloud_thread = None
    self.plugin_cloud_worker = None
    self.plugin_cloud_bridge = None
    self.plugin_cloud_loaded_once = False
    self.plugin_cloud_environment_health = None
    self.plugin_cloud_health_pending = False
    page = QWidget(self.plugin_tabs)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(8, 8, 8, 8)
    actions = QHBoxLayout()
    self.plugin_cloud_refresh_button = QPushButton(tr("plugin.cloud.refresh"), page)
    self.plugin_cloud_refresh_button.setObjectName("PrimaryActionButton")
    self.plugin_cloud_refresh_button.clicked.connect(lambda: start_plugin_cloud_refresh(self, force=True))
    self.plugin_cloud_search = QLineEdit(page)
    self.plugin_cloud_search.setClearButtonEnabled(True)
    self.plugin_cloud_search.setPlaceholderText(tr("plugin.cloud.search.placeholder"))
    self.plugin_cloud_search.textChanged.connect(lambda _text: refresh_plugin_cloud_rows(self))
    self.plugin_cloud_include_beta = QCheckBox(tr("plugin.cloud.include_beta"), page)
    self.plugin_cloud_include_beta.toggled.connect(lambda _checked: refresh_plugin_cloud_rows(self))
    actions.addWidget(self.plugin_cloud_refresh_button)
    actions.addWidget(self.plugin_cloud_search, 1)
    actions.addWidget(self.plugin_cloud_include_beta)
    layout.addLayout(actions)
    self.plugin_cloud_status = QLabel(tr("plugin.cloud.not_loaded"), page)
    self.plugin_cloud_status.setObjectName("ToolHintLabel")
    layout.addWidget(self.plugin_cloud_status)
    environment_row = QHBoxLayout()
    self.plugin_cloud_environment_status = QLabel(tr("plugin.cloud.environment.not_checked"), page)
    self.plugin_cloud_environment_status.setObjectName("ToolHintLabel")
    self.plugin_cloud_environment_button = QPushButton(tr("plugin.cloud.environment.check"), page)
    self.plugin_cloud_environment_button.setEnabled(False)
    self.plugin_cloud_environment_button.clicked.connect(lambda: _environment_button_clicked(self))
    environment_row.addWidget(self.plugin_cloud_environment_status, 1)
    environment_row.addWidget(self.plugin_cloud_environment_button)
    layout.addLayout(environment_row)
    splitter = QSplitter(Qt.Orientation.Horizontal, page)
    configure_plugin_splitter(splitter)
    self.plugin_cloud_model = CloudPluginTableModel(splitter)
    table = QTableView(splitter)
    self.plugin_cloud_table = table
    table.setModel(self.plugin_cloud_model)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    for column in CLOUD_HIDDEN_TABLE_COLUMNS:
        table.setColumnHidden(column, True)
    table.setColumnWidth(0, CLOUD_PLUGIN_NAME_DEFAULT_WIDTH)
    table.selectionModel().selectionChanged.connect(lambda *_args: _show_cloud_detail(self))
    splitter.addWidget(wrap_table(table, splitter))
    detail = QWidget(splitter)
    detail_layout = QVBoxLayout(detail)
    self.plugin_cloud_title = QLabel(tr("plugin.cloud.select"), detail)
    self.plugin_cloud_title.setObjectName("CardTitle")
    self.plugin_cloud_version_heading = QLabel(tr("plugin.cloud.target_version"), detail)
    self.plugin_cloud_version_heading.setObjectName("ToolHintLabel")
    self.plugin_cloud_version_combo = QComboBox(detail)
    self.plugin_cloud_version_combo.setObjectName("ValueComboBox")
    self.plugin_cloud_version_combo.currentIndexChanged.connect(lambda _index: _cloud_version_changed(self))
    self.plugin_cloud_version_summary = QLabel("", detail)
    self.plugin_cloud_version_summary.setObjectName("ToolHintLabel")
    self.plugin_cloud_version_summary.setWordWrap(True)
    self.plugin_cloud_detail = QTextEdit(detail)
    self.plugin_cloud_detail.setReadOnly(True)
    link_buttons = QHBoxLayout()
    self.plugin_cloud_homepage_button = QPushButton(tr("plugin.cloud.homepage"), detail)
    self.plugin_cloud_source_button = QPushButton(tr("plugin.cloud.source"), detail)
    self.plugin_cloud_homepage_button.clicked.connect(lambda: _open_cloud_link(self, "website"))
    self.plugin_cloud_source_button.clicked.connect(lambda: _open_cloud_link(self, "source"))
    link_buttons.addWidget(self.plugin_cloud_homepage_button)
    link_buttons.addWidget(self.plugin_cloud_source_button)
    link_buttons.addStretch()
    self.plugin_cloud_install_button = QPushButton(tr("plugin.cloud.install_selected"), detail)
    self.plugin_cloud_install_button.setObjectName("PrimaryActionButton")
    self.plugin_cloud_install_button.setEnabled(False)
    self.plugin_cloud_install_button.clicked.connect(lambda: _prepare_selected_cloud_release(self))
    self.plugin_cloud_restore_button = QPushButton(tr("plugin.cloud.restore_previous"), detail)
    self.plugin_cloud_restore_button.setEnabled(False)
    self.plugin_cloud_restore_button.clicked.connect(lambda: _restore_selected_cloud_plugin(self))
    detail_layout.addWidget(self.plugin_cloud_title)
    detail_layout.addWidget(self.plugin_cloud_version_heading)
    detail_layout.addWidget(self.plugin_cloud_version_combo)
    detail_layout.addWidget(self.plugin_cloud_version_summary)
    detail_layout.addWidget(self.plugin_cloud_detail, 1)
    detail_layout.addLayout(link_buttons)
    buttons = QHBoxLayout()
    buttons.addWidget(self.plugin_cloud_install_button)
    buttons.addWidget(self.plugin_cloud_restore_button)
    detail_layout.addLayout(buttons)
    splitter.addWidget(detail)
    splitter.setSizes([850, 430])
    layout.addWidget(splitter, 1)
    return page


def plugin_cloud_tab_activated(window) -> None:
    if not getattr(window, "plugin_cloud_loaded_once", False):
        window.plugin_cloud_loaded_once = True
        start_plugin_cloud_refresh(window, force=False)


def start_plugin_cloud_refresh(window, *, force: bool) -> None:
    if getattr(window, "plugin_cloud_thread", None) is not None:
        return
    config = _cloud_config(window)
    _start_cloud_task(window, "refresh", {"cloud_config": config, "force": force}, progress=False)
    window.plugin_cloud_status.setText(tr("plugin.cloud.refreshing"))


def refresh_plugin_cloud_rows(window) -> None:
    catalog: PluginCatalog | None = getattr(window, "plugin_cloud_catalog", None)
    if catalog is None or not hasattr(window, "plugin_cloud_model"):
        return
    game = str(window.plugin_game_combo.currentData() or "kk")
    scan = getattr(window, "plugin_scans", {}).get(game)
    guid_index = scan.guid_index() if scan else {}
    try:
        game_root, _bepinex = configured_plugin_paths(getattr(window, "koi_paths", {}), game)
    except Exception:
        game_root = None
    selected_row = window.plugin_cloud_model.row_at(window.plugin_cloud_table.currentIndex().row())
    selected_package_id = selected_row.package.package_id if selected_row else ""
    selected_release_id = selected_row.release.release_id if selected_row else ""
    search_widget = getattr(window, "plugin_cloud_search", None)
    search_text = str(search_widget.text() or "").strip() if search_widget is not None else ""
    rows: list[CloudPluginRow] = []
    for package in catalog.packages:
        if search_text and not _package_matches_search(package, search_text):
            continue
        receipt = load_plugin_receipt(game_root, package.package_id) if game_root else None
        local_record = guid_index.get(package.primary_guid.casefold()) if scan else None
        installed_version = receipt.version if receipt else local_record.primary_version if local_record else ""
        installed_release_id = receipt.release_id if receipt else ""
        releases = _release_choices(
            package, game,
            include_beta=window.plugin_cloud_include_beta.isChecked(),
            installed_release_id=installed_release_id,
            installed_version=installed_version,
        )
        if releases:
            rows.append(CloudPluginRow(
                package, _preferred_release(releases), installed_version, installed_release_id,
            ))
    rows.sort(key=lambda item: item.package.name.casefold())
    window.plugin_cloud_model.set_rows(rows)
    if selected_package_id:
        for index, row in enumerate(rows):
            if row.package.package_id == selected_package_id:
                if any(release.release_id == selected_release_id for release in _release_choices(
                    row.package, game,
                    include_beta=window.plugin_cloud_include_beta.isChecked(),
                    installed_release_id=row.installed_release_id,
                    installed_version=row.installed_version,
                )):
                    row.release = next(
                        release for release in row.package.releases
                        if release.release_id == selected_release_id
                    )
                window.plugin_cloud_table.selectRow(index)
                break
    cache_text = tr("plugin.cloud.cached") if catalog.from_cache else tr("plugin.cloud.online")
    window.plugin_cloud_status.setText(tr("plugin.cloud.summary", value1=len(rows), value2=cache_text))
    profile = catalog.environment_profile_for_game(game)
    window.plugin_cloud_environment_button.setEnabled(bool(profile and scan))
    health = getattr(window, "plugin_cloud_environment_health", None)
    if isinstance(health, PluginEnvironmentHealth) and health.game == game and profile and health.profile_id == profile.profile_id:
        _set_environment_health_summary(window, health)
    elif profile is None:
        window.plugin_cloud_environment_status.setText(tr("plugin.cloud.environment.unavailable"))
    elif scan is None:
        window.plugin_cloud_environment_status.setText(tr("plugin.cloud.environment.scan_first"))
    else:
        window.plugin_cloud_environment_status.setText(tr("plugin.cloud.environment.not_checked"))
        if getattr(window, "plugin_cloud_thread", None) is None:
            QTimer.singleShot(0, lambda: _start_environment_health_check(window, show_result=False))
        else:
            window.plugin_cloud_health_pending = True


def _package_matches_search(package: CloudPluginPackage, search_text: str) -> bool:
    """Match visible metadata plus contained plugin GUIDs and file names.

    Some upstream projects, such as BepisPlugins, ship several tightly coupled
    plugins in one release. Searching only the package title would make bundled
    entries such as Sideloader appear to be absent from the cloud library.
    """
    needle = search_text.strip().casefold()
    if not needle:
        return True
    values = [
        package.package_id,
        package.primary_guid,
        package.name,
        package.author,
        package.description,
        package.website,
        package.source_url,
    ]
    for release in package.releases:
        values.extend(release.guids)
        values.extend(release.owned_paths)
    return any(needle in str(value).casefold() for value in values)


def _show_cloud_detail(window) -> None:
    row = window.plugin_cloud_model.row_at(window.plugin_cloud_table.currentIndex().row())
    window.plugin_cloud_version_combo.blockSignals(True)
    window.plugin_cloud_version_combo.clear()
    if row is None:
        window.plugin_cloud_install_button.setEnabled(False)
        window.plugin_cloud_restore_button.setEnabled(False)
        window.plugin_cloud_version_combo.blockSignals(False)
        window.plugin_cloud_homepage_button.setEnabled(False)
        window.plugin_cloud_source_button.setEnabled(False)
        window.plugin_cloud_version_summary.clear()
        return
    game = str(window.plugin_game_combo.currentData() or "kk")
    releases = _release_choices(
        row.package, game,
        include_beta=window.plugin_cloud_include_beta.isChecked(),
        installed_release_id=row.installed_release_id,
        installed_version=row.installed_version,
    )
    stable = [release for release in releases if release.channel == "stable" and release.downloadable]
    latest_stable_id = _latest_release(stable).release_id if stable else ""
    for release in sorted(releases, key=functools.cmp_to_key(_compare_release), reverse=True):
        markers: list[str] = []
        if release.release_id == latest_stable_id:
            markers.append(tr("plugin.cloud.latest_stable"))
        if _release_is_installed(release, row.installed_release_id, row.installed_version):
            markers.append(tr("plugin.cloud.currently_installed"))
        suffix = f" · {' / '.join(markers)}" if markers else ""
        label = (
            f"{release.version} · {tr(f'plugin.cloud.channel.{release.channel}')} · "
            f"{tr(f'plugin.cloud.release_status.{release.status}')}{suffix}"
        )
        window.plugin_cloud_version_combo.addItem(label, release)
        model_item = getattr(window.plugin_cloud_version_combo.model(), "item", lambda _index: None)(
            window.plugin_cloud_version_combo.count() - 1
        )
        if model_item is not None:
            model_item.setEnabled(release.downloadable)
    selected = next((index for index in range(window.plugin_cloud_version_combo.count()) if window.plugin_cloud_version_combo.itemData(index).release_id == row.release.release_id), 0)
    window.plugin_cloud_version_combo.setCurrentIndex(selected)
    window.plugin_cloud_version_combo.blockSignals(False)
    _cloud_version_changed(window)


def _cloud_version_changed(window) -> None:
    row = window.plugin_cloud_model.row_at(window.plugin_cloud_table.currentIndex().row())
    release = window.plugin_cloud_version_combo.currentData()
    if row is None or not isinstance(release, CloudPluginRelease):
        return
    row.release = release
    window.plugin_cloud_title.setText(row.package.name)
    dependencies = "\n".join(f"  - {item.guid} ({item.kind}, >= {item.minimum_version or '-'})" for item in release.dependencies) or "  -"
    # Keep internal provenance annotations out of player-facing copy.  Source
    # and license fields remain available below for transparency.
    author = _visible_cloud_text(row.package.author) or "-"
    description = _visible_cloud_text(row.package.description) or "-"
    changelog = _display_changelog(release.changelog)
    window.plugin_cloud_detail.setPlainText("\n".join((
        f"{tr('plugin.cloud.author')}: {author}",
        f"{tr('plugin.cloud.installed')}: {row.installed_version or tr('plugin.cloud.not_installed')}",
        f"{tr('plugin.cloud.selected_version')}: {release.version}",
        f"{tr('plugin.cloud.license')}: {row.package.license or '-'}",
        f"GUID: {', '.join(release.guids)}",
        f"{tr('plugin.cloud.dependencies')}:\n{dependencies}",
        "",
        f"{tr('plugin.cloud.description')}:\n{description}",
        "",
        f"{tr('plugin.cloud.changelog')}:\n{changelog}",
    )))
    window.plugin_cloud_website_url = _safe_cloud_url(row.package.website)
    window.plugin_cloud_source_url = _safe_cloud_url(row.package.source_url)
    window.plugin_cloud_homepage_button.setEnabled(bool(window.plugin_cloud_website_url))
    window.plugin_cloud_source_button.setEnabled(bool(window.plugin_cloud_source_url))
    window.plugin_cloud_version_summary.setText(" · ".join((
        f"{tr('plugin.cloud.installed')}: {row.installed_version or tr('plugin.cloud.not_installed')}",
        f"{tr('plugin.cloud.target_version')}: {release.version}",
        f"{tr('plugin.cloud.action')}: {tr(f'plugin.cloud.action.{row.action}')}",
    )))
    catalog = getattr(window, "plugin_cloud_catalog", None)
    service_enabled = bool(catalog and catalog.service_enabled)
    window.plugin_cloud_install_button.setEnabled(release.downloadable and service_enabled)
    window.plugin_cloud_install_button.setToolTip(
        "" if service_enabled else ((catalog.announcement if catalog else "") or tr("plugin.cloud.service_disabled"))
    )
    window.plugin_cloud_restore_button.setEnabled(bool(row.installed_version))
    window.plugin_cloud_install_button.setText(tr(f"plugin.cloud.action.{row.action}"))
    window.plugin_cloud_model.dataChanged.emit(window.plugin_cloud_model.index(window.plugin_cloud_table.currentIndex().row(), 0), window.plugin_cloud_model.index(window.plugin_cloud_table.currentIndex().row(), window.plugin_cloud_model.columnCount() - 1))


def _prepare_selected_cloud_release(window) -> None:
    row = window.plugin_cloud_model.row_at(window.plugin_cloud_table.currentIndex().row())
    release = window.plugin_cloud_version_combo.currentData()
    game = str(window.plugin_game_combo.currentData() or "kk")
    scan = getattr(window, "plugin_scans", {}).get(game)
    if row is None or not isinstance(release, CloudPluginRelease):
        return
    catalog: PluginCatalog | None = getattr(window, "plugin_cloud_catalog", None)
    if catalog is None or not catalog.service_enabled:
        QMessageBox.warning(window, tr("plugin.cloud.title"), (catalog.announcement if catalog else "") or "service_disabled")
        return
    minimum_client = release.minimum_client_version or catalog.minimum_client_version
    if minimum_client and compare_versions(APP_VERSION, minimum_client) in {None, -1}:
        QMessageBox.warning(window, tr("plugin.cloud.title"), f"client_update_required: {minimum_client}")
        return
    if scan is None:
        QMessageBox.information(window, tr("plugin.cloud.title"), tr("plugin.scan.not_scanned"))
        return
    if QMessageBox.question(
        window, tr("plugin.cloud.title"),
        tr("plugin.cloud.download_confirm", value1=row.package.name, value2=release.version, value3=_format_size(release.artifact.size)),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    ) != QMessageBox.StandardButton.Yes:
        return
    _start_cloud_task(window, "prepare", {
        "cloud_config": _cloud_config(window), "release": release, "catalog": window.plugin_cloud_catalog,
        "game": game, "paths_config": dict(getattr(window, "koi_paths", {}) or {}), "scan": scan,
    }, progress=True)


def _confirm_and_apply_cloud_plan(window, plan: CloudPluginInstallPlan) -> None:
    if plan.blockers:
        QMessageBox.warning(window, tr("plugin.cloud.title"), tr("plugin.cloud.plan_blocked", value1="\n".join(plan.blockers)))
        discard_cloud_plugin_plan(plan)
        return
    detail = "\n".join(plan.warnings) or tr("plugin.cloud.plan_safe")
    if QMessageBox.warning(
        window, tr("plugin.cloud.version_confirm"),
        tr("plugin.cloud.apply_confirm", value1=plan.release.version, value2=detail),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    ) != QMessageBox.StandardButton.Yes:
        discard_cloud_plugin_plan(plan)
        return
    _start_cloud_task(window, "apply", {
        "plan": plan, "paths_config": dict(getattr(window, "koi_paths", {}) or {}),
        "allow_risk": any(value.startswith("reverse_dependency:") for value in plan.warnings),
    }, progress=True)


def _restore_selected_cloud_plugin(window) -> None:
    row = window.plugin_cloud_model.row_at(window.plugin_cloud_table.currentIndex().row())
    if row is None:
        return
    try:
        game_root, _bepinex = configured_plugin_paths(getattr(window, "koi_paths", {}), str(window.plugin_game_combo.currentData() or "kk"))
        batches = [item for item in list_plugin_operation_batches(game_root) if item.get("operation") == "version_switch" and str(item.get("package_id") or "").casefold() == row.package.package_id.casefold() and item.get("status") == "completed"]
    except Exception as exc:
        QMessageBox.warning(window, tr("plugin.cloud.title"), str(exc))
        return
    if not batches:
        QMessageBox.information(window, tr("plugin.cloud.title"), tr("plugin.cloud.no_restore"))
        return
    if QMessageBox.question(window, tr("plugin.cloud.restore_previous"), tr("plugin.cloud.restore_confirm"), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
        return
    _start_cloud_task(window, "restore", {"manifest_path": batches[0]["manifest_path"]}, progress=True)


def _start_cloud_task(window, action: str, payload: dict, *, progress: bool) -> None:
    if getattr(window, "plugin_cloud_thread", None) is not None:
        return
    dialog = None
    if progress:
        dialog = QProgressDialog(tr("plugin.cloud.working"), tr("common.cancel"), 0, 100, window)
        dialog.setWindowTitle(tr("plugin.cloud.title"))
        dialog.setAutoClose(False)
        dialog.show()
    thread = QThread(window)
    worker = PluginCloudWorker(action, payload)
    worker.moveToThread(thread)
    bridge = _CloudUiBridge(window, thread, dialog)
    thread.started.connect(worker.run)
    worker.progress.connect(bridge.progress_changed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.task_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.task_failed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(bridge.thread_finished, Qt.ConnectionType.QueuedConnection)
    if dialog:
        dialog.canceled.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
    window.plugin_cloud_thread, window.plugin_cloud_worker, window.plugin_cloud_bridge = thread, worker, bridge
    window.plugin_cloud_refresh_button.setEnabled(False)
    thread.start()


def _finish_cloud_task(window, action: str, result, progress) -> None:
    if progress:
        progress.close()
    if action == "refresh":
        window.plugin_cloud_catalog = result
        refresh_plugin_cloud_rows(window)
    elif action == "health":
        window.plugin_cloud_environment_health = result
        _set_environment_health_summary(window, result)
    elif action == "prepare":
        cloud_bucket = (getattr(window, "koi_paths", {}) or {}).setdefault("plugin_cloud", {})
        cloud_bucket.update(result["cloud_config"])
        if hasattr(window, "save_config"):
            window.save_config()
        _confirm_and_apply_cloud_plan(window, result["plan"])
    elif action in {"apply", "restore"}:
        QMessageBox.information(window, tr("common.completed"), tr("plugin.operation.completed"))
        if hasattr(window, "plugin_scan_thread") and window.plugin_scan_thread is None:
            from ui.plugin_manager.page import _start_plugin_scan
            _start_plugin_scan(window)


def _fail_cloud_task(window, action: str, code: str, detail: str, progress) -> None:
    if progress:
        progress.close()
    if action == "refresh" and getattr(window, "plugin_cloud_catalog", None) is None:
        window.plugin_cloud_status.setText(tr("plugin.cloud.failed", value1=detail or code))
    if code != "cancelled":
        message = code if not detail or detail == code else f"{code}\n\n{detail}"
        QMessageBox.warning(window, tr("plugin.cloud.title"), message)


def _clear_cloud_thread(window, thread, bridge=None) -> None:
    if getattr(window, "plugin_cloud_thread", None) is thread:
        window.plugin_cloud_thread = window.plugin_cloud_worker = window.plugin_cloud_bridge = None
        window.plugin_cloud_refresh_button.setEnabled(True)
        if getattr(window, "plugin_cloud_health_pending", False):
            window.plugin_cloud_health_pending = False
            QTimer.singleShot(0, lambda: _start_environment_health_check(window, show_result=False))
    thread.deleteLater()
    if bridge:
        bridge.deleteLater()


def _cloud_config(window) -> dict[str, object]:
    paths = getattr(window, "koi_paths", {}) or {}
    return dict(paths.get("plugin_cloud") or {}) if isinstance(paths.get("plugin_cloud"), dict) else {}


def _latest_release(releases: list[CloudPluginRelease]) -> CloudPluginRelease:
    return max(releases, key=functools.cmp_to_key(_compare_release))


def _release_is_installed(
    release: CloudPluginRelease,
    installed_release_id: str,
    installed_version: str,
) -> bool:
    if installed_release_id:
        return release.release_id == installed_release_id
    return bool(installed_version and release.version == installed_version)


def _release_choices(
    package: CloudPluginPackage,
    game: str,
    *,
    include_beta: bool,
    installed_release_id: str = "",
    installed_version: str = "",
) -> list[CloudPluginRelease]:
    """Return version-switch targets while always retaining the installed release.

    Historical stable releases are first-class targets. Beta releases remain opt-in,
    while hidden releases only remain visible when they identify the local install.
    Withdrawn releases are never shown: they are retired catalog records and
    should not clutter the version picker even when an old local receipt refers
    to them. Security-blocked releases remain visible so the safety warning can
    be shown to an existing local installation.
    """
    values: list[CloudPluginRelease] = []
    for release in package.releases_for_game(game, include_beta=True, include_hidden=True):
        if release.status == "withdrawn":
            continue
        installed = _release_is_installed(release, installed_release_id, installed_version)
        if release.channel == "beta" and not include_beta and not installed:
            continue
        if release.status == "hidden" and not installed:
            continue
        values.append(release)
    return values


def _preferred_release(releases: list[CloudPluginRelease]) -> CloudPluginRelease:
    releases = [release for release in releases if release.status != "withdrawn"]
    stable = [release for release in releases if release.channel == "stable" and release.downloadable]
    downloadable = [release for release in releases if release.downloadable]
    visible = [release for release in releases if release.status != "hidden"]
    return _latest_release(stable or downloadable or visible or releases)


def _compare_release(left: CloudPluginRelease, right: CloudPluginRelease) -> int:
    compared = compare_versions(left.version, right.version)
    if compared is not None:
        return compared
    return (left.published_at > right.published_at) - (left.published_at < right.published_at)


def _format_size(value: int) -> str:
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return str(value)


def _display_changelog(value: object) -> str:
    """Only present author-facing release notes as a plugin changelog."""
    text = str(value or "").strip()
    internal_markers = (
        "重建为经过完整性审核",
        "从官方 GitHub Release",
        "完整性审核的组件包",
        "审核包",
    )
    if not text or any(marker in text for marker in internal_markers):
        return tr("plugin.cloud.changelog_unavailable")
    return text


def _safe_cloud_url(value: object) -> str:
    text = str(value or "").strip()
    if not text or any(char in text for char in "\r\n\0"):
        return ""
    try:
        parsed = urllib.parse.urlsplit(text)
    except ValueError:
        return ""
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    return text


def _open_cloud_link(window, kind: str) -> None:
    value = getattr(window, "plugin_cloud_website_url" if kind == "website" else "plugin_cloud_source_url", "")
    safe = _safe_cloud_url(value)
    if safe:
        QDesktopServices.openUrl(QUrl(safe))


def _environment_button_clicked(window) -> None:
    game = str(window.plugin_game_combo.currentData() or "kk")
    health = getattr(window, "plugin_cloud_environment_health", None)
    if isinstance(health, PluginEnvironmentHealth) and health.game == game:
        _show_environment_health(window, health)
        return
    _start_environment_health_check(window, show_result=True)


def _start_environment_health_check(window, *, show_result: bool) -> None:
    if getattr(window, "plugin_cloud_thread", None) is not None:
        window.plugin_cloud_health_pending = True
        return
    catalog: PluginCatalog | None = getattr(window, "plugin_cloud_catalog", None)
    game = str(window.plugin_game_combo.currentData() or "kk")
    scan = getattr(window, "plugin_scans", {}).get(game)
    profile = catalog.environment_profile_for_game(game) if catalog else None
    if profile is None or scan is None:
        return
    window.plugin_cloud_environment_status.setText(tr("plugin.cloud.environment.checking"))
    window.plugin_cloud_environment_show_result = bool(show_result)
    _start_cloud_task(window, "health", {
        "profile": profile,
        "scan": scan,
        "paths_config": dict(getattr(window, "koi_paths", {}) or {}),
    }, progress=False)


def _set_environment_health_summary(window, health: PluginEnvironmentHealth) -> None:
    counts = health.status_counts
    issues = sum(value for key, value in counts.items() if key != "healthy")
    foundation_issues = sum(
        item.status != "healthy" for item in health.components if item.importance == "foundation"
    )
    window.plugin_cloud_environment_status.setText(tr(
        "plugin.cloud.environment.summary",
        value1=counts.get("healthy", 0),
        value2=len(health.components),
        value3=foundation_issues,
        value4=issues,
    ))
    if getattr(window, "plugin_cloud_environment_show_result", False):
        window.plugin_cloud_environment_show_result = False
        _show_environment_health(window, health)


def _show_environment_health(window, health: PluginEnvironmentHealth) -> None:
    issue_lines: list[str] = []
    issue_count = 0
    scan = getattr(window, "plugin_scans", {}).get(health.game)

    def duplicate_file_details(item) -> str:
        """Build a compact GUID -> physical files list for duplicate warnings."""
        records = getattr(scan, "records", ()) if scan is not None else ()
        lines: list[str] = []
        for guid in item.duplicate_guids:
            matches: list[str] = []
            for record in records:
                declarations = getattr(record, "declarations", ())
                if not any(str(getattr(declaration, "guid", "")).casefold() == str(guid).casefold()
                           for declaration in declarations):
                    continue
                versions = sorted({
                    str(getattr(declaration, "version", "")).strip()
                    for declaration in declarations
                    if str(getattr(declaration, "guid", "")).casefold() == str(guid).casefold()
                    and str(getattr(declaration, "version", "")).strip()
                })
                # A DLL can declare the same GUID more than once (for example
                # a bundled assembly). Keep all discovered versions visible,
                # while avoiding the old multi-line per-file explanation.
                version = f" v{' / '.join(versions)}" if versions else ""
                state = "（已停用）" if not bool(getattr(record, "enabled", True)) else ""
                path = str(getattr(record, "relative_path", "") or getattr(record, "file_name", ""))
                path = path.replace("\\", "/")
                matches.append(f"{path}{version}{state}")
            if matches:
                lines.append(tr(
                    "plugin.cloud.environment.duplicate_guid_files",
                    value1=guid,
                    value2="\n    - " + "\n    - ".join(matches),
                ))
            else:
                lines.append(tr("plugin.cloud.environment.duplicate_guid", value1=guid))
        return "\n".join(lines)

    for item in health.components:
        if item.status == "healthy":
            continue
        issue_count += 1
        name = item.name or tr("plugin.cloud.environment.unnamed")
        if item.status == "duplicate_guid":
            message = tr(
                "plugin.cloud.environment.issue.duplicate",
                value1=name,
                value2=duplicate_file_details(item),
            )
        elif item.status == "version_mismatch":
            message = tr("plugin.cloud.environment.issue.version", value1=name)
        elif item.status in {"missing", "partial"}:
            message = tr("plugin.cloud.environment.issue.missing", value1=name)
        elif item.status in {"damaged", "files_missing"}:
            message = tr("plugin.cloud.environment.issue.damaged", value1=name)
        else:
            message = tr("plugin.cloud.environment.issue.generic", value1=name)
        issue_lines.append(f"• {message}")
    if not issue_lines:
        issue_lines.append(tr("plugin.cloud.environment.no_issues"))
    if issue_count:
        text = tr(
            "plugin.cloud.environment.user_summary",
            value1=len(health.components) - issue_count,
            value2=len(health.components),
            value3=issue_count,
        )
        text += "\n\n" + "\n\n".join(issue_lines[:80])
        text += "\n\n" + tr("plugin.cloud.environment.rescan_hint")
    else:
        text = tr("plugin.cloud.environment.user_summary_ok")
    text += "\n\n" + tr(
        "plugin.cloud.environment.optional_summary",
        value1=health.optional_present,
        value2=health.optional_total,
    )
    _show_scrollable_environment_dialog(
        window,
        tr("plugin.cloud.environment.title"),
        text,
    )


def _show_scrollable_environment_dialog(window, title: str, text: str) -> None:
    """Show environment details without allowing long reports to resize the window indefinitely."""
    # Reuse the application's themed dialog shell so the environment report
    # follows the active theme instead of falling back to native Qt chrome.
    dialog = ThemedDialog(window, title=title)
    dialog.setModal(True)
    dialog.setMinimumWidth(680)

    layout = dialog.content_layout
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(12)
    details = QPlainTextEdit(dialog)
    details.setReadOnly(True)
    details.setPlainText(text)
    details.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    details.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    details.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    # Keep a comfortable report area on normal screens while ensuring the
    # dialog never grows beyond the available desktop height.
    screen = dialog.screen() or (window.screen() if window is not None else None)
    available_height = int(screen.availableGeometry().height()) if screen else 800
    max_dialog_height = max(360, int(available_height * 0.82))
    max_details_height = max(220, max_dialog_height - 100)
    line_height = max(1, details.fontMetrics().lineSpacing())
    natural_height = details.document().lineCount() * line_height + 24
    details.setFixedHeight(min(max_details_height, max(180, natural_height)))
    dialog.setMaximumHeight(max_dialog_height)
    layout.addWidget(details, 1)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, parent=dialog)
    # QDialogButtonBox creates ordinary QPushButtons; mark each one with the
    # project's outlined-button property so the confirmation action has a
    # visible theme border in every color scheme.
    for button in buttons.buttons():
        button.setProperty("koiOutlinedButton", True)
        button.setObjectName("SecondaryActionButton")
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)
    dialog.adjustSize()
    dialog.exec()


__all__ = [
    "CloudPluginRow", "CloudPluginTableModel", "PluginCloudWorker", "build_cloud_plugin_tab",
    "plugin_cloud_tab_activated", "refresh_plugin_cloud_rows", "start_plugin_cloud_refresh",
]
