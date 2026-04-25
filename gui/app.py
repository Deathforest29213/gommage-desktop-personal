import asyncio
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Callable, Literal, Mapping

import qasync
import requests
from PySide6 import QtWidgets
from PySide6.QtCore import (
    QByteArray,
    QMetaObject,
    QPoint,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QCloseEvent,
    QIcon,
    QMoveEvent,
    QPainter,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app_version import get_app_version
from auth.access_policy import (
    TAB_EXPIRING,
    TAB_INVENTORY,
    TAB_PROFILE,
    TAB_REGISTRY,
    TAB_RESIDUES,
    AccessPolicy,
    current_access_policy,
)
from config import settings
from data_platform.data_access.factory import get_supply_repository
from data_platform.queries.auth import (
    use_login_mutation,
    use_mutation_new_password_query,
    use_refresh_token_mutation,
)
from data_platform.queries.license import (
    use_activate_license_finish_mutation,
    use_activate_license_start_mutation,
    use_license_token_finish_mutation,
    use_license_token_start_mutation,
)
from data_platform.queries.notifications import (
    use_mark_all_notifications_read_mutation,
    use_mark_notification_read_mutation,
    use_notification_unread_count_query,
    use_notifications_query,
)
from data_platform.queries.supply import (
    use_create_movement_mutation,
    use_update_batch_mutation,
)
from data_platform.services import register_license_failure_handler
from data_platform.types.license import (
    LicenseActivationStartRequest,
    LicenseTokenRequest,
)
from data_platform.types.supply import SupplyMovementCreateRequest
from db import init_db
from device_security import get_device_proof_material, sign_device_challenge
from gui.components.atom import (
    CalendarInput,
    ChangePasswordDialog,
    ConfirmationDialog,
    LicenseDialog,
    LoadingDialog,
    LoginDialog,
    NotificationInboxDialog,
)
from gui.components.particle import (
    FloatingLabelLineEdit,
    LoadingButton,
    LogoWidget,
    Modal,
)
from gui.components.particle.badge import Badge, BadgeType
from gui.components.particle.button import Button
from gui.components.system import Toolbar
from gui.data_models import (
    ExpiringItemData,
    NotificationData,
    NotificationListData,
    NotificationUnreadCountData,
    ResidueItemData,
)
from gui.style.perf import is_enabled as theme_perf_enabled
from gui.style.perf import mark as theme_perf_mark
from gui.style.perf import span as theme_perf_span
from gui.style.theme import THEMES, ThemeManager, ThemeName
from gui.tabs.expired_tab import ExpiredTabMixin, init_expired_tab
from gui.tabs.inventory_tab import InventoryTabMixin
from gui.tabs.profile_tab import ProfileTabMixin
from gui.tabs.residues_tab import (
    RESIDUE_STATUS_STORED,
    ResiduesTabMixin,
)
from gui.tabs.supply_tab import SupplyTabMixin, init_supply_tab, scan_bar, submit_supply
from gui.text_context_menu import AppTextContextMenuFilter
from gui.utils import get_resource, show_snack_label, show_system_notification, validate_rut
from offline import MigrationStats, OfflineMigrationError, sync_offline_artifacts
from offline.state_store import OfflineStateStore
from perf import client_request as app_perf_client_request
from perf import mark as app_perf_mark
from perf import new_client_request_id as app_perf_new_request_id
from perf import span as app_perf_span
from pyside_query import InfiniteQuery, Mutation, Query
from pyside_query.adapters import ServiceHTTP
from pyside_query.query_client.decorators import refetch_on_focus
from pyside_query.query_client.refetch_policy import RefetchPolicy
from store.auth_store import AuthStore
from store.license_store import LicenseStore
from store.locations_store import LocationsStore
from store.preferences_store import PreferencesStore
from updates import download_update, get_current_platform
from updates.launcher import launch_updater, mark_update_started
from updates.report import send_report
from updates.state import (
    UpdateState,
    clear_pending_update,
    load_update_state,
    mark_failed,
)
from utils import compute_device_descriptor

if TYPE_CHECKING:
    from gui.style.theme import ThemeDefinition

LICENSE_APP_ID = "gommage-desktop"
LICENSE_TOKEN_BUFFER_SECONDS = 300
LICENSE_REQUESTED_TTL_SECONDS = 24 * 3600
TAB_PREWARM_ORDER = (4, 1, 3, 2)
AUTH_REFRESH_RETRY_SECONDS = 20
AUTH_REFRESH_TERMINAL_STATUS_CODES = frozenset({400, 401, 403, 422})
PROFILE_ANALYTICS_START_DELAY_MS = 180
PROFILE_STOCKOUT_RISK_START_DELAY_MS = 900

log = logging.getLogger(__name__)
LICENSE_KEY_BODY_PATTERN = re.compile(r"^[A-Z0-9]{25}$")

ManifestDict = dict[str, object]
ManifestMapping = Mapping[str, object]
UpdateTelemetryResult = Literal[
    "download_success", "download_error", "apply_success", "apply_error"
]


def _startup_query_labels_for_tab(current_tab_index: int | None) -> tuple[str, ...]:
    if current_tab_index in (None, TAB_PROFILE):
        return ("user_info", "profile_kpis")
    if current_tab_index == TAB_EXPIRING:
        return ("expiring",)
    if current_tab_index == TAB_RESIDUES:
        return ("residues",)
    if current_tab_index == TAB_REGISTRY:
        return ("supply",)
    if current_tab_index == TAB_INVENTORY:
        return ("inventory",)
    return ()


def _normalize_license_key(raw: str) -> str | None:
    cleaned = re.sub(r"[^A-Za-z0-9]", "", (raw or "").upper())
    if not LICENSE_KEY_BODY_PATTERN.fullmatch(cleaned):
        return None
    parts = [cleaned[i : i + 5] for i in range(0, 25, 5)]
    return "-".join(parts)


class ExtraAttributes(QtWidgets.QWidget):
    def __init__(self, child: "MainWidget") -> None:
        super().__init__()
        self.modal = Modal(child)
        self.snack_label = QLabel(child)
        self.confirmation_dialog = ConfirmationDialog(child)
        self.loading_dialog = LoadingDialog(child)
        self.delete_id_or_barcode_textedit = FloatingLabelLineEdit("ID o Código de barras")
        self.current_supply_id: int = -1
        self.current_supply_barcode: str = ""
        self.modify_name_textedit = FloatingLabelLineEdit("Nombre")
        self.modify_id_or_barcode_textedit = FloatingLabelLineEdit("ID o Código de barras")
        self.modify_batch_textedit = FloatingLabelLineEdit("Lote")
        self.modify_amount_textedit = FloatingLabelLineEdit("Cantidad")
        self.modify_manufacturer_textedit = FloatingLabelLineEdit("Fabricante")
        self.modify_calendar_input1 = CalendarInput(child, "Creación")
        self.modify_calendar_input2 = CalendarInput(child, "Entrada")
        self.modify_calendar_input3 = CalendarInput(child, "Vencimiento")
        self.modify_alcohol_add_1_textedit = FloatingLabelLineEdit("Unidad (caja, frasco, etc.)")
        self.modify_extra_add_1_textedit = FloatingLabelLineEdit("Presentación SKU")
        self.modify_extra_add_2_textedit = FloatingLabelLineEdit("Variante SKU")
        self.modify_indefinite_button = Button("Sin caducidad", variant="secondary")
        self.modify_horizontal_layout = QHBoxLayout()
        self.modify_identifier_kind_textedit = FloatingLabelLineEdit("Tipo identificador")
        self.modify_identifier_value_textedit = FloatingLabelLineEdit("Código identificador")
        self.modify_add_identifier_button = LoadingButton("Agregar identificador")
        self.supply_name_textedit = FloatingLabelLineEdit("Nombre")
        self.supply_barcode_textedit = FloatingLabelLineEdit("ID o Código de barras")
        self.supply_alcohol_add_1_textedit = FloatingLabelLineEdit("Unidad (caja, frasco, etc.)")
        self.supply_extra_add_1_textedit = FloatingLabelLineEdit("Presentación SKU")
        self.supply_extra_add_2_textedit = FloatingLabelLineEdit("Variante SKU")
        self.supply_batch_textedit = FloatingLabelLineEdit("Lote")
        self.supply_amount_textedit = FloatingLabelLineEdit("Cantidad")
        self.supply_critical_textedit = FloatingLabelLineEdit("Stock mínimo")
        self.supply_manufacturer_textedit = FloatingLabelLineEdit("Fabricante")
        self.supply_calendar_input1 = CalendarInput(child, "Creación")
        self.supply_calendar_input2 = CalendarInput(child, "Entrada")
        self.supply_calendar_input3 = CalendarInput(child, "Vencimiento")
        self.supply_indefinite_button = Button("Sin caducidad", variant="secondary")
        for widget in (
            self.supply_batch_textedit,
            self.supply_extra_add_1_textedit,
            self.supply_extra_add_2_textedit,
            getattr(self, "supply_alcohol_add_2_textedit", None),
            self.supply_calendar_input1,
            self.supply_calendar_input2,
            self.supply_calendar_input3,
            self.supply_indefinite_button,
        ):
            if widget is not None:
                widget.hide()
        load_inventory_icon = QIcon(get_resource("assets/icons/export.svg"))
        self.supply_update_button = LoadingButton(" Actualizar", icon=load_inventory_icon)
        self.supply_load_all_button = LoadingButton(" Cargar datos", icon=load_inventory_icon)

        self.record_update_button = LoadingButton(" Cargar datos", icon=load_inventory_icon)
        self.lot_supply_id_textedit = FloatingLabelLineEdit("ID del producto")
        self.lot_code_textedit = FloatingLabelLineEdit("Código de lote")
        self.lot_quantity_textedit = FloatingLabelLineEdit("Cantidad inicial")
        self.lot_notes_textedit = FloatingLabelLineEdit("Notas (opcional)")
        self.lot_manufacturing_input = CalendarInput(child, "Fabricación")
        self.lot_expiration_input = CalendarInput(child, "Vencimiento")
        self.lot_create_button = LoadingButton(" Crear lote")
        self.supply_horizontal_layout_2 = QHBoxLayout()
        self.login_dialog = LoginDialog(child)
        self.change_password_dialog = ChangePasswordDialog(child)
        self.license_dialog = LicenseDialog(child)
        self.logo = LogoWidget(child, (500, 500), (100, 100))


@refetch_on_focus
class MainWidget(
    ProfileTabMixin,
    ExpiredTabMixin,
    ResiduesTabMixin,
    SupplyTabMixin,
    InventoryTabMixin,
    ExtraAttributes,
):
    update_downloaded = Signal(str, dict)
    content_stack: QtWidgets.QStackedWidget
    toolbar: Toolbar
    residues_vertical_layout: QVBoxLayout
    _toolbar_targets: list[QWidget | None]
    _widget_to_toolbar_index: dict[int, int]

    def __init__(self) -> None:
        super().__init__(self)
        init_db()
        self.queries: list[object] = []
        self.theme_manager = ThemeManager(self)
        self._text_context_menu_filter = AppTextContextMenuFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._text_context_menu_filter)
        self._theme_toggle_started_at: float | None = None
        self._loading_overlay_active = False
        self._build_base_ui()
        stored_theme = PreferencesStore.get_theme()
        self.current_theme: ThemeName = stored_theme
        self._initialized_tabs: set[int] = set()
        self._tab_prewarm_task: asyncio.Task[None] | None = None
        self._startup_data_task: asyncio.Task[None] | None = None
        self._user_info_query = None
        self._expired_query = None
        self._residues_query = None
        self._inventory_query = None
        self._notifications_query: (
            InfiniteQuery[NotificationListData, NotificationData, int] | None
        ) = None
        self._notification_unread_query: Query[NotificationUnreadCountData] | None = None
        self._notifications_mark_read_mutation: Mutation[object, str] | None = None
        self._notifications_mark_all_read_mutation: Mutation[object, None] | None = None
        self._notifications_data: NotificationListData | None = None
        self._notification_unread_data: NotificationUnreadCountData | None = None
        self._last_notification_toast_id: str | None = None
        self._notifications_panel: NotificationInboxDialog = NotificationInboxDialog(self)
        self._notifications_panel.load_more_requested.connect(self._request_notifications_next_page)
        self._floating_overlay_sync_timer = QTimer(self)
        self._floating_overlay_sync_timer.setInterval(16)
        self._floating_overlay_sync_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._floating_overlay_sync_timer.timeout.connect(self._on_floating_overlay_sync_tick)
        self._ensure_tab_initialized(0)
        self._offline_ready = False
        self._offline_sync_error: str | None = None
        self._offline_sync_task: asyncio.Task[MigrationStats | None] | None = None
        self._locations_refresh_task: asyncio.Task[None] | None = None
        self._locations_loaded = False
        self._update_offline_sync_button()
        self.theme_manager.theme_changed.connect(self._on_theme_changed)
        self.theme_manager.apply(stored_theme)
        self._apply_theme_to_modals(include_hidden=True)
        self._update_loading_gifs()
        self._license_navigation_allowed = False
        initial_state = LicenseStore.get_state()
        self._build_toolbar()
        self._schedule_locations_refresh()
        self._update_license_ui(
            active=initial_state.is_activated and initial_state.has_valid_token(),
            refreshed_at=initial_state.last_token_refreshed_at,
        )
        self.setWindowTitle("Gestión de insumos")
        self.supply_scan_button.clicked.connect(lambda: scan_bar(self))
        self.supply_save_button.clicked.connect(lambda: submit_supply(self))
        self.supply_register_button.clicked.connect(lambda: submit_supply(self))
        self.login_dialog.on_login.connect(self.on_login)
        self.change_password_dialog.on_change_password.connect(self.on_change_password)
        self._refresh_lock = asyncio.Lock()
        self._auth_epoch = 0
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._on_refresh_timeout)
        self.license_dialog.submitted.connect(self.on_license_submitted)
        self._license_lock = asyncio.Lock()
        self._license_refresh_lock = asyncio.Lock()
        self._license_refresh_timer = QTimer(self)
        self._license_refresh_timer.setSingleShot(True)
        self._license_refresh_timer.timeout.connect(self._on_license_refresh_timeout)
        self._license_failure_task: asyncio.Task[None] | None = None
        self._license_failure_pending = False
        self._license_failure_unsub: Callable[[], None] | None = None
        self._license_failure_unsub = register_license_failure_handler(
            self._on_license_http_failure
        )
        self.toolbar.hide()
        self.content_stack.hide()
        self._refresh_toolbar_targets()
        self.toolbar.set_active_tab(0)
        if self._toolbar_targets and self._toolbar_targets[0] is not None:
            self.content_stack.setCurrentWidget(self._toolbar_targets[0])
        asyncio.create_task(self._bootstrap_auth())
        self._update_prompt_shown = False
        self._update_prompt_postponed = False
        self._pending_update_manifest: dict[str, object] | None = None
        self._update_prompt_widget: QWidget | None = None
        self._modal_prev_hide_setting = self.modal.hide_on_outside_click
        self._update_download_task: asyncio.Task[None] | None = None

        self.update_downloaded.connect(self._on_update_download_ready)
        QTimer.singleShot(0, self._check_pending_update_state)

    @qasync.asyncSlot()
    async def on_login(self, rut: str, password: str) -> None:
        if not validate_rut(rut):
            self.login_dialog.invalid_rut_opacity.setOpacity(1)
            return
        self.login_dialog.invalid_rut_opacity.setOpacity(0)
        self.login_dialog.incorrect_login_opacity.setOpacity(0)
        login_query = use_login_mutation()
        self.login_dialog.on_start_login()
        await login_query.mutate({"rut": rut, "password": password})
        self.login_dialog.on_end_login()
        if login_query.data is not None:
            AuthStore.set_tokens(
                access=login_query.data["access_token"],
                refresh=login_query.data["refresh_token"],
                token_type=login_query.data.get("token_type"),
            )
            self._on_authenticated(
                must_change_password=login_query.data.get("must_change_password", False)
            )
            return
        self.login_dialog.incorrect_login_opacity.setOpacity(1)

    @qasync.asyncSlot()
    async def on_change_password(self, password: str, new_password: str) -> None:
        self.change_password_dialog.on_start_change()
        change_password_mutation = use_mutation_new_password_query()
        await change_password_mutation.mutate({"password": password, "new_password": new_password})
        if change_password_mutation.error is None:
            self.change_password_dialog.close_modal()
            return
        self.change_password_dialog.incorrect_current_password()

    @Slot()
    def _on_refresh_timeout(self) -> None:
        asyncio.create_task(self._refresh_access_token())

    async def _bootstrap_auth(self) -> None:
        state = AuthStore.get_state()
        if not state.access_token:
            self._prompt_login()
            return
        if not AuthStore.is_access_token_valid(buffer_seconds=60):
            if not state.refresh_token:
                self._on_authentication_lost()
                return
            refreshed = await self._refresh_access_token()
            if not refreshed:
                # Avoid dropping the whole session on transient network/backend failures.
                if AuthStore.get_refresh_token():
                    self._on_authenticated()
                return
        self._on_authenticated()

    def _prompt_login(self) -> None:
        self._refresh_timer.stop()
        self.toolbar.hide()
        self.content_stack.hide()
        self.change_password_dialog.close_modal()
        self.login_dialog.on_end_login()
        self.login_dialog.incorrect_login_opacity.setOpacity(0)
        self.login_dialog.invalid_rut_opacity.setOpacity(0)
        if self.modal.isVisible():
            self.modal.clear_widgets()
        self.login_dialog.open_modal()

    def _on_authenticated(self, *, must_change_password: bool = False) -> None:
        if must_change_password:
            if self.login_dialog.isVisible():
                self.login_dialog.hide()
            self.change_password_dialog.open_modal()
        elif self.login_dialog.isVisible():
            self.login_dialog.close_modal()

        self._apply_access_policy()
        self._schedule_token_refresh(AuthStore.get_access_expiration())
        asyncio.create_task(self._ensure_license_ready())

    def _schedule_token_refresh(self, expires_at: datetime | None) -> None:
        self._refresh_timer.stop()
        if expires_at is None:
            return
        refresh_at = expires_at - timedelta(seconds=60)
        delay_seconds = (refresh_at - datetime.now(timezone.utc)).total_seconds()
        if delay_seconds <= 0:
            asyncio.create_task(self._refresh_access_token())
        else:
            self._refresh_timer.start(int(delay_seconds * 1000))

    async def _refresh_access_token(self) -> bool:
        async with self._refresh_lock:
            start_epoch = self._auth_epoch
            refresh_token = AuthStore.get_refresh_token()
            if not refresh_token:
                if start_epoch == self._auth_epoch:
                    self._on_authentication_lost()
                return False
            mutation = use_refresh_token_mutation()
            try:
                await mutation.mutate({"refresh_token": refresh_token})
            except BaseException as exc:
                if start_epoch != self._auth_epoch:
                    return False
                if self._is_terminal_refresh_error(exc):
                    self._on_authentication_lost()
                else:
                    log.warning(
                        "Access token refresh transient failure: %s",
                        exc,
                        exc_info=False,
                    )
                    self._schedule_refresh_retry()
                return False
            if mutation.data is None:
                if start_epoch != self._auth_epoch:
                    return False
                if self._is_terminal_refresh_error(mutation.error):
                    self._on_authentication_lost()
                else:
                    log.warning(
                        "Access token refresh returned no data (error=%s); retrying.",
                        mutation.error,
                        exc_info=False,
                    )
                    self._schedule_refresh_retry()
                return False
            if start_epoch != self._auth_epoch:
                return False
            AuthStore.set_tokens(
                access=mutation.data["access_token"],
                refresh=mutation.data["refresh_token"],
                token_type=mutation.data.get("token_type"),
            )
            self._apply_access_policy()
            self._schedule_token_refresh(AuthStore.get_access_expiration())
            return True

    @staticmethod
    def _is_terminal_refresh_error(error: BaseException | None) -> bool:
        return isinstance(error, ServiceHTTP) and (
            error.status_code in AUTH_REFRESH_TERMINAL_STATUS_CODES
        )

    def _schedule_refresh_retry(self) -> None:
        self._refresh_timer.stop()
        self._refresh_timer.start(int(AUTH_REFRESH_RETRY_SECONDS * 1000))

    def _on_authentication_lost(self) -> None:
        self._auth_epoch += 1
        self._refresh_timer.stop()
        self._license_refresh_timer.stop()
        self._cancel_tab_prewarm_task()
        self._reset_notifications_state()
        AuthStore.clear_tokens()
        self._cancel_offline_sync_task()
        self._offline_ready = False
        self._offline_sync_error = None
        self._update_offline_sync_button()
        self._set_license_gate(False)
        self._prompt_login()

    def resizeEvent(self, e: QResizeEvent) -> None:
        self._sync_floating_overlays_geometry()
        self._refresh_floating_overlay_sync_timer()
        super().resizeEvent(e)

    def moveEvent(self, event: QMoveEvent) -> None:
        self._sync_floating_overlays_geometry()
        self._refresh_floating_overlay_sync_timer()
        super().moveEvent(event)

    def _sync_floating_overlays_geometry(self) -> None:
        if self.modal.isVisible():
            self.modal.ensure_geometry()

    def _has_active_floating_overlays(self) -> bool:
        if self.modal.isVisible():
            return True
        return False

    def _refresh_floating_overlay_sync_timer(self) -> None:
        if self._has_active_floating_overlays():
            if not self._floating_overlay_sync_timer.isActive():
                self._floating_overlay_sync_timer.start()
            return
        self._floating_overlay_sync_timer.stop()

    @Slot()
    def _on_floating_overlay_sync_tick(self) -> None:
        if not self._has_active_floating_overlays():
            self._floating_overlay_sync_timer.stop()
            return
        self._sync_floating_overlays_geometry()

    def showEvent(self, event: QShowEvent) -> None:
        self._sync_floating_overlays_geometry()
        self._refresh_floating_overlay_sync_timer()
        super().showEvent(event)

    def _build_base_ui(self) -> None:
        self.setObjectName("Form")
        self.resize(1550, 950)
        self.setMinimumSize(1550, 950)
        self.setStyleSheet(
            "QPushButton {\n"
            "  background-color: #000000;\n"
            "  border-radius: 10px;\n"
            "  color: #48cae4;\n"
            "  font-weight: bold;\n"
            "}\n"
            "\n"
            "QPushButton:hover {\n"
            "  background-color: #2A343D;\n"
            "}\n"
            "\n"
            "QPushButton:pressed {\n"
            "  background-color: #1D242B;\n"
            "  padding-top: 7px;\n"
            "  padding-bottom: 5px;\n"
            "}\n"
            "\n"
            "#Form,#Activos,#Supply,#Vencimientos,#Perfil,#Residuos {\n"
            "  background-color: #263238;\n"
            "}\n"
            "\n"
            "QTextEdit,QComboBox,QDateEdit {\n"
            "  background-color: #263238;\n"
            "  border: 1px solid #000000;\n"
            "  border-radius: 3px;\n"
            "}\n"
            "\n"
            "QComboBox  {\n"
            "  padding: 5px\n"
            "}"
        )

        self.verticalLayout = QVBoxLayout(self)
        self.verticalLayout.setObjectName("verticalLayout")
        self.verticalLayout.setContentsMargins(24, 16, 24, 24)
        self.verticalLayout.setSpacing(16)
        self.verticalLayout.addWidget(self.logo, alignment=Qt.AlignmentFlag.AlignCenter)

        # Tab containers
        self.Perfil = QWidget(self)
        self.Perfil.setObjectName("Perfil")
        self.verticalLayout_2 = QVBoxLayout(self.Perfil)
        self.verticalLayout_2.setObjectName("verticalLayout_2")
        self.verticalLayout_2.setContentsMargins(0, 0, 0, 0)
        self.verticalLayout_2.setSpacing(16)

        self.Vencimientos = QWidget(self)
        self.Vencimientos.setObjectName("Vencimientos")
        self.verticalLayout_6 = QVBoxLayout(self.Vencimientos)
        self.verticalLayout_6.setObjectName("verticalLayout_6")
        self.verticalLayout_6.setContentsMargins(0, 0, 0, 0)
        self.verticalLayout_6.setSpacing(16)

        self.Supply = QWidget(self)
        self.Supply.setObjectName("Supply")
        self.supply_vertical_layout = QVBoxLayout(self.Supply)
        self.supply_vertical_layout.setObjectName("supply_vertical_layout")
        self.supply_vertical_layout.setContentsMargins(0, 0, 0, 0)
        self.supply_vertical_layout.setSpacing(16)

        self.Activos = QWidget(self)
        self.Activos.setObjectName("Activos")
        self.verticalLayout_7 = QVBoxLayout(self.Activos)
        self.verticalLayout_7.setObjectName("verticalLayout_7")
        self.verticalLayout_7.setContentsMargins(0, 0, 0, 0)
        self.verticalLayout_7.setSpacing(16)

        self.Residuos = QWidget(self)
        self.Residuos.setObjectName("Residuos")
        self.residues_vertical_layout = QVBoxLayout(self.Residuos)
        self.residues_vertical_layout.setObjectName("residues_vertical_layout")
        self.residues_vertical_layout.setContentsMargins(0, 0, 0, 0)
        self.residues_vertical_layout.setSpacing(16)

        # Pre-create controls expected by mixins
        self.supply_scan_button = Button("Escanear", parent=self.Supply, variant="primary")
        self.supply_scan_button.setObjectName("supply_scan_button")
        self.supply_category_dropdown = QComboBox(self.Supply)
        self.supply_category_dropdown.setObjectName("supply_category_dropdown")
        self.supply_category_dropdown.setMinimumHeight(44)
        self.supply_save_button = Button("Guardar", parent=self.Supply, variant="primary")
        self.supply_save_button.setObjectName("supply_save_button")
        self.supply_register_button = Button("Registrar", parent=self.Supply, variant="primary")
        self.supply_register_button.setObjectName("supply_register_button")
        self.supply_register_button.hide()
        self.supply_register_button.setFixedSize(1, 1)
        self.supply_register_button.move(-1000, -1000)

        self.content_stack = QtWidgets.QStackedWidget(self)
        for page in (
            self.Perfil,
            self.Vencimientos,
            self.Residuos,
            self.Supply,
            self.Activos,
        ):
            self.content_stack.addWidget(page)
        self.content_stack.currentChanged.connect(self._on_content_stack_changed)
        self.verticalLayout.addWidget(self.content_stack)

        self._toolbar_targets = [
            self.Perfil,
            self.Vencimientos,
            self.Residuos,
            self.Supply,
            self.Activos,
        ]
        self._widget_to_toolbar_index = {
            id(widget): index for index, widget in enumerate(self._toolbar_targets)
        }

    def _build_toolbar(self) -> None:
        self.toolbar = Toolbar(self)
        self.toolbar.set_tabs(["Perfil", "Vencimientos", "Residuos", "Insumos", "Inventario"])
        self.toolbar.tab_changed.connect(self._on_toolbar_tab_changed)
        self.verticalLayout.insertWidget(0, self.toolbar)
        self._set_license_gate(self._license_navigation_allowed)

        self.version_badge = Badge(f"v{get_app_version()}", BadgeType.MUTED, self)
        self.toolbar.center.addWidget(self.version_badge)

        self.toolbar.right.addStretch(1)

        self.export_button = Button("Exportar", parent=self, variant="secondary")
        self.export_button.setObjectName("toolbarExportButton")
        self.toolbar.right.addWidget(self.export_button)
        self.export_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_button.clicked.connect(self._open_export_selection_modal)
        self._update_export_button_icon()

        self.notifications_button = Button("Alertas", parent=self, variant="secondary")
        self.notifications_button.setObjectName("toolbarNotificationsButton")
        self.notifications_button.clicked.connect(self._open_notifications_inbox)
        self.notifications_badge = Badge("0", BadgeType.WARNING, self)
        self.notifications_badge.hide()

        self.theme_toggle_button = QToolButton(self)
        self.theme_toggle_button.clicked.connect(self._toggle_theme)
        self.logout_button = Button("Salir", parent=self, variant="tertiary")
        self.logout_button.clicked.connect(self._handle_logout)

        self.toolbar.right.addWidget(self.notifications_button)
        self.toolbar.right.addWidget(self.notifications_badge)
        self.toolbar.right.addWidget(self.theme_toggle_button)
        self.toolbar.right.addWidget(self.logout_button)
        self._update_theme_toggle()

    def _reset_notifications_state(self) -> None:
        if self._notifications_query is not None:
            self._notifications_query.dispose()
            self._notifications_query = None
        if self._notification_unread_query is not None:
            self._notification_unread_query.dispose()
            self._notification_unread_query = None
        self._notifications_data = None
        self._notification_unread_data = None
        self._last_notification_toast_id = None
        self._notifications_panel.set_loading(False)
        self._notifications_panel.set_loading_more(False)
        self._notifications_panel.set_data(None)
        self._update_notifications_badge(0)

    def _update_notifications_badge(self, unread: int) -> None:
        safe_unread = max(0, int(unread))
        self.notifications_badge.setText(str(safe_unread))
        self.notifications_badge.setVisible(safe_unread > 0)

    def _ensure_notification_unread_query_started(self) -> None:
        if self._notification_unread_query is not None:
            return
        query = use_notification_unread_count_query()
        self._notification_unread_query = query
        query.updated.connect(self._on_notification_unread_updated)
        query.failed.connect(self._on_notification_unread_failed)

    def _ensure_notifications_query_started(self) -> None:
        if self._notifications_query is not None:
            return
        query = use_notifications_query(status="all", limit=20, offset=0)
        self._notifications_query = query
        query.updated.connect(self._on_notifications_updated)
        query.failed.connect(self._on_notifications_failed)
        query.loading_changed.connect(self._on_notifications_loading_changed)
        query.fetching_next_changed.connect(self._on_notifications_fetching_next_changed)

    def _ensure_notifications_prefetched(self) -> None:
        self._ensure_notification_unread_query_started()
        self._ensure_notifications_query_started()

    def _compose_notifications_data(self) -> NotificationListData | None:
        query = self._notifications_query
        if query is None:
            return None
        pages = [page for page in query.pages if page is not None]
        if not pages:
            return None
        unread = (
            self._notification_unread_data.unread
            if self._notification_unread_data is not None
            else pages[0].unread
        )
        return NotificationListData(
            items=list(query.items),
            total=pages[0].total,
            unread=unread,
        )

    @Slot(object)
    def _on_notifications_updated(self, _items: object) -> None:
        data = self._compose_notifications_data()
        self._notifications_data = data
        self._notifications_panel.set_data(data)
        self._notifications_panel.set_loading(False)
        self._notifications_panel.set_loading_more(
            bool(self._notifications_query and self._notifications_query.is_fetching_next_page)
        )
        if data is not None:
            self._update_notifications_badge(data.unread)

    @Slot(object)  # type: ignore[arg-type]
    def _on_notifications_failed(self, error: Exception) -> None:
        log.warning("Failed to load notifications: %s", error, exc_info=False)
        self._notifications_panel.set_loading(False)
        self._notifications_panel.set_loading_more(False)

    @Slot(bool)
    def _on_notifications_loading_changed(self, loading: bool) -> None:
        self._notifications_panel.set_loading(bool(loading and self._notifications_data is None))

    @Slot(bool)
    def _on_notifications_fetching_next_changed(self, fetching: bool) -> None:
        self._notifications_panel.set_loading_more(bool(fetching))

    @Slot(object)  # type: ignore[arg-type]
    def _on_notification_unread_updated(self, data: NotificationUnreadCountData) -> None:
        self._notification_unread_data = data
        self._update_notifications_badge(data.unread)
        if self._notifications_data is not None:
            self._notifications_data = NotificationListData(
                items=self._notifications_data.items,
                total=self._notifications_data.total,
                unread=data.unread,
            )
            self._notifications_panel.set_data(self._notifications_data)

    @Slot(object)  # type: ignore[arg-type]
    def _on_notification_unread_failed(self, error: Exception) -> None:
        log.warning("Failed to load notification unread count: %s", error, exc_info=False)

    @Slot()
    def _request_notifications_next_page(self) -> None:
        query = self._notifications_query
        if query is None or query.is_fetching_next_page or query.has_next_page is False:
            return
        asyncio.create_task(query.fetch_next_page())

    @Slot()
    def _open_notifications_inbox(self) -> None:
        if not self._should_allow_navigation():
            return
        self._sync_notifications_panel_theme_before_open()
        self._ensure_notifications_prefetched()
        has_cached_notifications = self._notifications_data is not None
        self._notifications_panel.set_data(self._notifications_data)
        self._notifications_panel.set_loading(not has_cached_notifications)
        self._notifications_panel.open_modal()
        if self._notifications_query is not None:
            self._notifications_query.invalidate(refetch=True)
        if self._notification_unread_query is not None:
            self._notification_unread_query.invalidate(refetch=True)

    @Slot()
    def _handle_mark_all_notifications_clicked(self) -> None:
        asyncio.create_task(self._mark_all_notifications_read())

    def _handle_mark_notification_clicked(self, notification_id: str) -> None:
        asyncio.create_task(self._mark_notification_read(notification_id))

    def _resolve_notification_action(
        self, item: NotificationData
    ) -> tuple[
        Literal["supply", "inventory", "inventory_ingreso", "inventory_transfer"] | None,
        int | None,
        str | None,
        int | None,
        int | None,
        int | None,
        str | None,
    ]:
        action_context = item.action_context or {}
        context_supply_id = action_context.get("supply_id")
        context_sku = action_context.get("sku")
        context_source_location_id = action_context.get("source_location_id")
        context_target_location_id = action_context.get("target_location_id")
        context_suggested_qty = action_context.get("suggested_qty")
        context_suggested_reason = action_context.get("suggested_reason")
        resolved_context_supply_id: int | None = None
        resolved_context_sku: str | None = None
        resolved_source_location_id: int | None = None
        resolved_target_location_id: int | None = None
        resolved_suggested_qty: int | None = None
        resolved_suggested_reason: str | None = None
        if isinstance(context_supply_id, int):
            resolved_context_supply_id = context_supply_id
        elif isinstance(context_supply_id, str):
            try:
                resolved_context_supply_id = int(context_supply_id)
            except ValueError:
                resolved_context_supply_id = None
        if isinstance(context_sku, str):
            normalized_sku = context_sku.strip()
            if normalized_sku:
                resolved_context_sku = normalized_sku
        if isinstance(context_source_location_id, int):
            resolved_source_location_id = context_source_location_id
        elif isinstance(context_source_location_id, str):
            try:
                resolved_source_location_id = int(context_source_location_id)
            except ValueError:
                resolved_source_location_id = None
        if isinstance(context_target_location_id, int):
            resolved_target_location_id = context_target_location_id
        elif isinstance(context_target_location_id, str):
            try:
                resolved_target_location_id = int(context_target_location_id)
            except ValueError:
                resolved_target_location_id = None
        if isinstance(context_suggested_qty, int):
            resolved_suggested_qty = context_suggested_qty
        elif isinstance(context_suggested_qty, str):
            try:
                resolved_suggested_qty = int(context_suggested_qty)
            except ValueError:
                resolved_suggested_qty = None
        if isinstance(context_suggested_reason, str):
            normalized_reason = context_suggested_reason.strip()
            if normalized_reason:
                resolved_suggested_reason = normalized_reason

        if item.primary_action == "open_supply" and resolved_context_supply_id is not None:
            return (
                "supply",
                resolved_context_supply_id,
                resolved_context_sku,
                None,
                None,
                None,
                None,
            )
        if item.primary_action == "open_inventory_ingreso" and (
            resolved_context_sku is not None or resolved_context_supply_id is not None
        ):
            return (
                "inventory_ingreso",
                resolved_context_supply_id,
                resolved_context_sku,
                None,
                None,
                resolved_suggested_qty,
                resolved_suggested_reason,
            )
        if item.primary_action == "open_inventory_transfer" and (
            resolved_context_sku is not None or resolved_context_supply_id is not None
        ):
            return (
                "inventory_transfer",
                resolved_context_supply_id,
                resolved_context_sku,
                resolved_source_location_id,
                resolved_target_location_id,
                resolved_suggested_qty,
                resolved_suggested_reason,
            )
        if item.primary_action == "open_inventory_analytics":
            return "inventory", None, None, None, None, None, None

        metadata_supply_id = item.metadata.get("supply_id")
        if isinstance(metadata_supply_id, int):
            return "supply", metadata_supply_id, resolved_context_sku, None, None, None, None
        if isinstance(metadata_supply_id, str):
            try:
                return (
                    "supply",
                    int(metadata_supply_id),
                    resolved_context_sku,
                    None,
                    None,
                    None,
                    None,
                )
            except ValueError:
                pass
        if item.entity_type == "supply" and item.entity_id:
            try:
                return "supply", int(item.entity_id), resolved_context_sku, None, None, None, None
            except ValueError:
                return None, None, None, None, None, None, None
        if (
            item.entity_type == "inventory_alert_snapshot"
            or item.kind == "inventory.alert_snapshot"
        ):
            return "inventory", None, None, None, None, None, None
        return None, None, None, None, None, None, None

    def _resolve_notification_audit_context(
        self, item: NotificationData
    ) -> tuple[str, str | None, str]:
        action_context = item.action_context or {}
        filter_kind = action_context.get("audit_filter_kind")
        search_value = action_context.get("audit_search")
        alert_scope = action_context.get("audit_alert_scope")
        resolved_filter_kind = (
            filter_kind
            if isinstance(filter_kind, str)
            and filter_kind in {"all", "critical", "expiring", "expiration_risk", "stockout_risk"}
            else "all"
        )
        resolved_search = None
        if isinstance(search_value, str):
            normalized_search = search_value.strip()
            if normalized_search:
                resolved_search = normalized_search
        resolved_scope = (
            alert_scope
            if isinstance(alert_scope, str) and alert_scope in {"consolidated", "location"}
            else "consolidated"
        )
        return resolved_filter_kind, resolved_search, resolved_scope

    def _open_notification_inventory_audit(
        self,
        *,
        filter_kind: str,
        search_term: str | None,
        alert_scope: str,
    ) -> None:
        if hasattr(self, "focus_inventory_alert_scope"):
            self.focus_inventory_alert_scope(alert_scope)
        if hasattr(self, "focus_inventory_alert_filter"):
            self.focus_inventory_alert_filter(filter_kind)
        if search_term and hasattr(self, "focus_inventory_search"):
            self.focus_inventory_search(search_term)

    def _handle_open_notification_target(self, item: NotificationData) -> None:
        (
            action,
            supply_id,
            reference,
            source_location_id,
            target_location_id,
            suggested_qty,
            suggested_reason,
        ) = self._resolve_notification_action(item)
        if item.unread:
            asyncio.create_task(self._mark_notification_read(item.id))
        self._notifications_panel.close_modal()
        if action == "supply" and supply_id is not None:
            self._on_toolbar_tab_changed(TAB_REGISTRY)
            if self._can_write_registry():
                QTimer.singleShot(0, lambda: self._begin_supply_edit(supply_id))
            return
        if action == "inventory_ingreso":
            self._on_toolbar_tab_changed(TAB_INVENTORY)
            movement_reference = reference or (str(supply_id) if supply_id is not None else None)
            if movement_reference:
                QTimer.singleShot(
                    0,
                    lambda ref=movement_reference,
                    qty=suggested_qty,
                    reason=suggested_reason: self._open_inventory_ingreso_for_reference_with_qty(
                        ref,
                        suggested_qty=qty,
                        suggested_reason=reason,
                    ),
                )
                return
        if action == "inventory_transfer":
            self._on_toolbar_tab_changed(TAB_INVENTORY)
            movement_reference = reference or (str(supply_id) if supply_id is not None else None)
            if movement_reference:
                QTimer.singleShot(
                    0,
                    lambda ref=movement_reference,
                    src=source_location_id,
                    dst=target_location_id,
                    qty=suggested_qty,
                    reason=suggested_reason: self._open_inventory_transfer_for_reference(
                        ref,
                        source_location_id=src,
                        target_location_id=dst,
                        suggested_qty=qty,
                        suggested_reason=reason,
                    ),
                )
                return
        if action == "inventory":
            self._on_toolbar_tab_changed(TAB_INVENTORY)
            filter_kind, search_term, alert_scope = self._resolve_notification_audit_context(item)
            QTimer.singleShot(
                0,
                lambda fk=filter_kind,
                search=search_term,
                scope=alert_scope: self._open_notification_inventory_audit(
                    filter_kind=fk,
                    search_term=search,
                    alert_scope=scope,
                ),
            )
            return
        show_snack_label(
            self, "No hay una acción rápida disponible para esta notificación.", "info"
        )

    def _handle_audit_notification_target(self, item: NotificationData) -> None:
        if item.unread:
            asyncio.create_task(self._mark_notification_read(item.id))
        self._notifications_panel.close_modal()
        filter_kind, search_term, alert_scope = self._resolve_notification_audit_context(item)
        self._on_toolbar_tab_changed(TAB_INVENTORY)
        QTimer.singleShot(
            0,
            lambda fk=filter_kind,
            search=search_term,
            scope=alert_scope: self._open_notification_inventory_audit(
                filter_kind=fk,
                search_term=search,
                alert_scope=scope,
            ),
        )

    async def _mark_notification_read(self, notification_id: str) -> None:
        mutation = self._notifications_mark_read_mutation
        if mutation is None:
            mutation = use_mark_notification_read_mutation()
            self._notifications_mark_read_mutation = mutation
        result = await mutation.mutate(notification_id)
        if result is None and mutation.error is not None:
            show_snack_label(self, f"Error al marcar notificación: {mutation.error}", "error")

    async def _mark_all_notifications_read(self) -> None:
        mutation = self._notifications_mark_all_read_mutation
        if mutation is None:
            mutation = use_mark_all_notifications_read_mutation()
            self._notifications_mark_all_read_mutation = mutation
        result = await mutation.mutate(None)
        if result is None and mutation.error is not None:
            show_snack_label(self, f"Error al marcar notificaciones: {mutation.error}", "error")

    def handle_realtime_notification(self, payload: Mapping[str, object]) -> None:
        if payload.get("type") != "notification.created":
            return
        notification_id = str(payload.get("notification_id") or "").strip()
        if notification_id and notification_id == self._last_notification_toast_id:
            return
        if notification_id:
            self._last_notification_toast_id = notification_id
        title = str(payload.get("title") or "Nueva notificación").strip()
        body = str(payload.get("body") or "").strip()
        severity = str(payload.get("severity") or "").strip().lower()
        kind = "info"
        if severity == "high":
            kind = "error"
        elif severity == "medium":
            kind = "warning"
        show_system_notification(self, title, body, kind=kind, fallback_msec=5000)

    def _ensure_tab_initialized(self, index: int) -> None:
        if index in self._initialized_tabs:
            return
        if index == 0:
            self.setup_profile_tab()
            self.init_login_tab()
            starter = getattr(self, "ensure_profile_analytics_query", None)
            if callable(starter) and self._can_view_profile_analytics():
                starter()
        elif index == 1:
            self.setup_expired_tab_ui()
            init_expired_tab(self)
        elif index == 2:
            self.setup_residues_tab_ui()
        elif index == 3:
            self.setup_supply_tab_ui()
            init_supply_tab(self)
        elif index == 4:
            self.setup_inventory_tab_ui()
        else:
            return
        if hasattr(self, "current_theme"):
            self._update_loading_gifs()
        self._initialized_tabs.add(index)
        self._apply_access_policy_overrides()

    def _show_main_shell(self) -> None:
        self._ensure_notifications_prefetched()
        if (
            self.toolbar.isVisible()
            and self.content_stack.isVisible()
            and not self.logo.isVisible()
        ):
            self._start_visible_tab_deferred_queries()
            QTimer.singleShot(0, self._flush_pending_theme_for_current_tab)
            return
        self.logo.hide()
        self.toolbar.show()
        self.content_stack.show()
        self._start_visible_tab_deferred_queries()
        QTimer.singleShot(0, self._flush_pending_theme_for_current_tab)

    def _schedule_startup_data_observer(self) -> None:
        if self._startup_data_task and not self._startup_data_task.done():
            return
        self._startup_data_task = asyncio.create_task(self._observe_startup_data_ready())

    async def _observe_startup_data_ready(self) -> None:
        startup_ready = False
        cancelled = False
        try:
            await self._await_startup_data_ready()
            startup_ready = True
        except asyncio.CancelledError:
            cancelled = True
            raise
        except Exception:  # pragma: no cover - defensive guard
            pass
        finally:
            if not cancelled and self._should_allow_navigation():
                self._show_main_shell()
                if startup_ready:
                    QTimer.singleShot(1500, self._start_noncritical_background_prefetches)
            current = asyncio.current_task()
            if self._startup_data_task is current:
                self._startup_data_task = None

    def _start_visible_tab_deferred_queries(self) -> None:
        current_widget = self.content_stack.currentWidget()
        if (
            current_widget is self.Perfil
            and self._current_toolbar_tab_index() == TAB_PROFILE
            and self._can_view_profile_analytics()
        ):
            analytics_starter = getattr(self, "ensure_profile_analytics_query", None)
            if callable(analytics_starter):
                QTimer.singleShot(
                    PROFILE_ANALYTICS_START_DELAY_MS,
                    lambda: (
                        self.content_stack.currentWidget() is self.Perfil
                        and self._current_toolbar_tab_index() == TAB_PROFILE
                        and analytics_starter()
                    ),
                )
            starter = getattr(self, "ensure_profile_stockout_risk_query", None)
            if callable(starter):
                QTimer.singleShot(
                    PROFILE_STOCKOUT_RISK_START_DELAY_MS,
                    lambda: (
                        self.content_stack.currentWidget() is self.Perfil
                        and self._current_toolbar_tab_index() == TAB_PROFILE
                        and starter()
                    ),
                )

    def _current_toolbar_tab_index(self) -> int | None:
        toolbar = getattr(self, "toolbar", None)
        buttons = getattr(toolbar, "_tab_buttons", None)
        if not isinstance(buttons, list):
            return None
        for index, button in enumerate(buttons):
            try:
                if button.isChecked():
                    return index
            except Exception:
                continue
        return None

    def _start_noncritical_background_prefetches(self) -> None:
        if not self._should_allow_navigation():
            return
        if self._is_tab_accessible(TAB_REGISTRY):
            starter = getattr(self, "ensure_supply_families_started", None)
            if callable(starter):
                starter()

    def _flush_pending_theme_for_current_tab(self) -> None:
        widget = self.content_stack.currentWidget()
        if isinstance(widget, QWidget):
            self._apply_pending_theme_for_widget(widget)

    def _sync_page_size_for_widget(self, widget: QWidget | None) -> None:
        if widget is self.Supply:
            sync = getattr(self, "_sync_supply_page_size_from_viewport", None)
            if callable(sync):
                sync()
            return
        if widget is self.Activos:
            sync = getattr(self, "_sync_inventory_page_size_from_viewport", None)
            if callable(sync):
                sync()
            return
        if widget is self.Vencimientos:
            sync = getattr(self, "_sync_expired_page_size_from_viewport", None)
            if callable(sync):
                sync()

    def _schedule_tab_prewarm(self) -> None:
        if not self._should_allow_navigation():
            return
        self._schedule_startup_data_observer()
        accessible = [TAB_PROFILE] + [
            index for index in TAB_PREWARM_ORDER if self._is_tab_accessible(index)
        ]
        if all(index in self._initialized_tabs for index in accessible):
            return
        if self._tab_prewarm_task and not self._tab_prewarm_task.done():
            return
        self._tab_prewarm_task = asyncio.create_task(self._prewarm_tabs())

    async def _prewarm_tabs(self) -> None:
        try:
            await asyncio.sleep(0)
            for index in TAB_PREWARM_ORDER:
                if index in self._initialized_tabs:
                    continue
                if not self._is_tab_accessible(index):
                    continue
                if not self._should_allow_navigation():
                    return
                self._ensure_tab_initialized(index)
                await asyncio.sleep(0)
            if self._should_allow_navigation():
                self._schedule_startup_data_observer()
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - defensive guard
            if self._should_allow_navigation():
                self._schedule_startup_data_observer()
        finally:
            current = asyncio.current_task()
            if self._tab_prewarm_task is current:
                self._tab_prewarm_task = None

    async def _await_startup_data_ready(self) -> None:
        tasks = []
        startup_labels = set(_startup_query_labels_for_tab(self._current_toolbar_tab_index()))
        user_info_query = getattr(self, "_user_info_query", None)
        if "user_info" in startup_labels and user_info_query is not None:
            tasks.append(self._await_query_initial_result(user_info_query, label="user_info"))
        if "profile_kpis" in startup_labels and self._can_view_profile_analytics():
            starter = getattr(self, "ensure_profile_analytics_query", None)
            if callable(starter):
                starter()
            profile_query = getattr(self, "_inventory_summary_query", None)
            if profile_query is not None:
                tasks.append(
                    self._await_query_initial_result(
                        profile_query,
                        label="profile_kpis",
                    )
                )
        if "expiring" in startup_labels and self._is_tab_accessible(TAB_EXPIRING):
            expired_query = getattr(self, "_expired_query", None)
            if expired_query is not None:
                tasks.append(self._await_query_initial_result(expired_query, label="expiring"))
        if "residues" in startup_labels and self._is_tab_accessible(TAB_RESIDUES):
            residues_query = getattr(self, "_residues_query", None)
            if residues_query is not None:
                tasks.append(self._await_query_initial_result(residues_query, label="residues"))
        if "supply" in startup_labels and self._is_tab_accessible(TAB_REGISTRY):
            supply_query = getattr(self, "_supply_catalog_query", None)
            if supply_query is not None:
                tasks.append(self._await_query_initial_result(supply_query, label="supply"))
        if "inventory" in startup_labels and self._is_tab_accessible(TAB_INVENTORY):
            inventory_query = getattr(self, "_inventory_query", None)
            if inventory_query is not None:
                tasks.append(self._await_query_initial_result(inventory_query, label="inventory"))
        if tasks:
            await asyncio.gather(*tasks)

    async def _await_query_initial_result(
        self, query: object | None, *, label: str, timeout_seconds: float = 8.0
    ) -> None:
        def _has_page_data(target: object) -> bool:
            pages = getattr(target, "pages", None)
            if not isinstance(pages, list):
                return False
            return any(page is not None for page in pages)

        def _has_initial_data(target: object) -> bool:
            if _has_page_data(target):
                return True
            return getattr(target, "data", None) is not None

        if query is None:
            return
        if _has_page_data(query):
            return
        if getattr(query, "data", None) is not None:
            return

        loop = asyncio.get_running_loop()
        done = loop.create_future()
        signals: list[tuple[object, Callable[[object], None]]] = []
        saw_loading_start = bool(getattr(query, "is_loading", False))

        def _finish(_: object | None = None) -> None:
            if not done.done():
                done.set_result(None)

        def _on_loading_changed(loading: object) -> None:
            nonlocal saw_loading_start
            if bool(loading):
                saw_loading_start = True
                return
            if saw_loading_start:
                _finish()

        def _connect(signal: object, callback: Callable[[object], None]) -> None:
            connect = getattr(signal, "connect", None)
            if callable(connect):
                connect(callback)
                signals.append((signal, callback))

        _connect(getattr(query, "updated", None), _finish)
        _connect(getattr(query, "failed", None), _finish)
        _connect(getattr(query, "loading_changed", None), _on_loading_changed)

        try:
            await asyncio.sleep(0)
            if not done.done():
                if _has_initial_data(query):
                    _finish()
            await asyncio.wait_for(done, timeout=timeout_seconds)
        except asyncio.TimeoutError:
            return
        finally:
            for signal, callback in signals:
                disconnect = getattr(signal, "disconnect", None)
                if callable(disconnect):
                    try:
                        disconnect(callback)
                    except Exception:
                        pass

    def _cancel_tab_prewarm_task(self) -> None:
        if self._tab_prewarm_task and not self._tab_prewarm_task.done():
            self._tab_prewarm_task.cancel()
        self._tab_prewarm_task = None
        if self._startup_data_task and not self._startup_data_task.done():
            self._startup_data_task.cancel()
        self._startup_data_task = None

    def _refresh_toolbar_targets(self) -> None:
        self._toolbar_targets = [
            self.Perfil,
            self.Vencimientos,
            self.Residuos,
            self.Supply,
            self.Activos,
        ]
        self._widget_to_toolbar_index = {
            id(widget): index for index, widget in enumerate(self._toolbar_targets)
        }

    @Slot(object)  # type: ignore[arg-type]
    def _on_toolbar_tab_changed(self, index: int) -> None:
        if index == 0:
            starter = getattr(self, "ensure_profile_analytics_query", None)
            if callable(starter) and self._can_view_profile_analytics():
                starter()
        if not self._is_tab_accessible(index):
            fallback = self._first_accessible_tab_index()
            self.toolbar.set_active_tab(fallback)
            if 0 <= fallback < len(self._toolbar_targets):
                widget = self._toolbar_targets[fallback]
                if widget is not None:
                    self.content_stack.setCurrentWidget(widget)
            return
        self._ensure_tab_initialized(index)
        if 0 <= index < len(self._toolbar_targets):
            widget = self._toolbar_targets[index]
            if widget is not None:
                widget.setUpdatesEnabled(False)
                try:
                    self.content_stack.setCurrentWidget(widget)
                    stack_layout = self.content_stack.layout()
                    if stack_layout is not None:
                        stack_layout.activate()
                    widget_layout = widget.layout()
                    if widget_layout is not None:
                        widget_layout.activate()
                    self._sync_page_size_for_widget(widget)
                finally:
                    widget.setUpdatesEnabled(True)
                    widget.update()
        if index == TAB_REGISTRY:
            starter = getattr(self, "ensure_supply_families_started", None)
            if callable(starter):
                QTimer.singleShot(0, starter)

    @Slot(object)  # type: ignore[arg-type]
    def _on_content_stack_changed(self, index: int) -> None:
        self._ensure_tab_initialized(index)
        widget = self.content_stack.widget(index)
        target_index = self._widget_to_toolbar_index.get(id(widget))
        if target_index is not None and not self._is_tab_accessible(target_index):
            fallback = self._first_accessible_tab_index()
            if fallback != target_index and 0 <= fallback < len(self._toolbar_targets):
                fallback_widget = self._toolbar_targets[fallback]
                if fallback_widget is not None:
                    self.content_stack.setCurrentWidget(fallback_widget)
            return
        if target_index is not None:
            self.toolbar.set_active_tab(target_index)
            if target_index == TAB_REGISTRY:
                starter = getattr(self, "ensure_supply_families_started", None)
                if callable(starter):
                    QTimer.singleShot(0, starter)
        self._start_visible_tab_deferred_queries()
        self._apply_pending_theme_for_widget(widget)

    def _apply_pending_theme_for_widget(self, widget: QWidget | None) -> None:
        theme = self.theme_manager.theme
        if widget is self.Perfil and getattr(self, "_profile_theme_pending", False):
            self._update_theme(theme)
            return
        if widget is self.Vencimientos and getattr(self, "_expired_theme_pending", False):
            self._on_expired_theme_changed(theme)
            return
        if widget is self.Residuos and getattr(self, "_residues_theme_pending", False):
            self._on_residues_theme_changed(theme)
            return
        if widget is self.Supply and getattr(self, "_supply_theme_pending", False):
            self._on_supply_theme_changed(theme)
            return
        if widget is self.Activos and getattr(self, "_inventory_theme_pending", False):
            self._on_inventory_theme_changed(theme)

    def _build_modal_theme_palette(self) -> tuple["ThemeDefinition", dict[str, str]]:
        theme = THEMES[self.current_theme]
        colors = theme.colors
        palette = {
            "text": colors.text_primary,
            "error": colors.danger,
            "button_bg": colors.accent,
            "button_fg": colors.text_on_accent,
            "field_bg": colors.surface,
            "field_border": colors.border_subtle,
            "field_highlight": colors.accent,
            "theme_name": self.current_theme,
        }
        return theme, palette

    def _apply_theme_to_dialog(
        self,
        dialog: LoginDialog | ChangePasswordDialog | LicenseDialog,
        palette: dict[str, str],
    ) -> None:
        dialog.apply_theme(palette)

    def _apply_theme_to_modals(self, include_hidden: bool = False) -> None:
        theme, palette = self._build_modal_theme_palette()
        colors = theme.colors

        self.modal.apply_theme(
            background=colors.backdrop,
            panel_bg=colors.surface,
            panel_border=colors.border_subtle,
            panel_radius=theme.radius.lg,
        )
        self._notifications_panel.apply_theme(theme)

        for dialog in (
            self.login_dialog,
            self.change_password_dialog,
            self.license_dialog,
        ):
            if include_hidden or dialog.isVisible():
                self._apply_theme_to_dialog(dialog, palette)

    def _sync_modal_theme_before_open(
        self, dialog: LoginDialog | ChangePasswordDialog | LicenseDialog
    ) -> None:
        theme, palette = self._build_modal_theme_palette()
        colors = theme.colors
        self.modal.set_panel_positioner(None)
        self.modal.set_backdrop_max_alpha(160)
        self.modal.apply_theme(
            background=colors.backdrop,
            panel_bg=colors.surface,
            panel_border=colors.border_subtle,
            panel_radius=theme.radius.lg,
        )
        self._apply_theme_to_dialog(dialog, palette)

    def _notifications_panel_position(self, overlay: QWidget, panel: QWidget) -> tuple[int, int]:
        anchor = self.notifications_button.mapTo(
            self, QPoint(0, self.notifications_button.height())
        )
        spacing = 10
        x = anchor.x() + self.notifications_button.width() - panel.width()
        y = anchor.y() + spacing
        return x, y

    def _sync_notifications_panel_theme_before_open(self) -> None:
        theme, _palette = self._build_modal_theme_palette()
        self._notifications_panel.apply_theme(theme)

    def _update_loading_gifs(self) -> None:
        for dialog in (
            self.login_dialog,
            self.change_password_dialog,
            self.license_dialog,
        ):
            if dialog.isVisible():
                dialog.set_loading_variant(self.current_theme)

    def queue_update_prompt(self, manifest: ManifestMapping) -> None:
        if self._update_prompt_shown or self._update_prompt_postponed:
            return
        manifest_dict: ManifestDict = dict(manifest)
        self._pending_update_manifest = manifest_dict
        self._show_update_prompt(manifest_dict)

    def show_update_error(self, message: str | None) -> None:
        show_snack_label(self, message or "Error al verificar actualizaciones", kind="error")

    def _show_update_prompt(self, manifest: ManifestMapping) -> None:
        self._modal_prev_hide_setting = self.modal.hide_on_outside_click
        self.modal.set_hide_on_outside_click(False)
        self.modal.clear_widgets()

        container = QWidget(self.modal.panel)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Actualización disponible", container)
        title.setStyleSheet("font-size:18px; font-weight:600;")
        layout.addWidget(title)

        current_version = get_app_version()
        target_version = str(manifest.get("version", "")) or "desconocida"
        info = QLabel(
            f"Se encontró la versión {target_version}. Tu versión actual es {current_version}.",
            container,
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        asset = self._select_manifest_asset(manifest)
        if asset is not None:
            size_label = self._format_asset_size(asset.get("size_bytes"))
            if size_label:
                lbl = QLabel(f"Tamaño aproximado: {size_label}", container)
                lbl.setWordWrap(True)
                layout.addWidget(lbl)

        notes_url = manifest.get("notes_url")
        if isinstance(notes_url, str) and notes_url:
            notes = QLabel(f'<a href="{notes_url}">Ver notas de la versión</a>', container)
            notes.setOpenExternalLinks(True)
            notes.setTextFormat(Qt.TextFormat.RichText)
            notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            layout.addWidget(notes)

        layout.addStretch()

        button_row = QHBoxLayout()
        postpone_btn = Button("Posponer", parent=container, variant="secondary")
        update_btn = Button("Actualizar ahora", parent=container, variant="primary")
        button_row.addStretch()
        button_row.addWidget(postpone_btn)
        button_row.addWidget(update_btn)
        layout.addLayout(button_row)

        postpone_btn.clicked.connect(self._on_update_postponed)
        update_btn.clicked.connect(lambda: self._on_update_now(manifest))

        self.modal.add_widget(container)
        self._update_prompt_widget = container
        self.modal.set_panel_positioner(None)
        self.modal.set_backdrop_max_alpha(160)
        self.modal.show_with_fade()

    def _format_asset_size(self, size_value: object) -> str | None:
        if isinstance(size_value, (int, float)) and size_value > 0:
            mb = size_value / (1024 * 1024)
            return f"{mb:.1f} MB"
        return None

    def _select_manifest_asset(self, manifest: ManifestMapping) -> ManifestDict | None:
        target_os, target_arch = get_current_platform()
        assets_obj = manifest.get("assets")
        if not isinstance(assets_obj, (list, tuple)):
            return None
        for asset in assets_obj:
            if not isinstance(asset, Mapping):
                continue
            os_value = asset.get("os")
            arch_value = asset.get("arch")
            if os_value == target_os and arch_value == target_arch:
                return dict(asset)
        return None

    def _close_update_modal(self) -> None:
        if self._update_prompt_widget is not None:
            self._update_prompt_widget.deleteLater()
            self._update_prompt_widget = None
        self.modal.clear_widgets()
        self.modal.hide_with_fade()
        self.modal.set_hide_on_outside_click(self._modal_prev_hide_setting)

    def _schedule_update_report(
        self,
        result: UpdateTelemetryResult,
        manifest: ManifestMapping,
        error_code: str | None = None,
    ) -> None:
        payload: ManifestDict = dict(manifest)

        def _runner() -> None:
            try:
                send_report(result, payload, error_code)
            except Exception:
                pass

        threading.Thread(target=_runner, name="update-report", daemon=True).start()

    def _manifest_from_manifest(self, manifest: ManifestMapping) -> ManifestDict:
        channel_value = manifest.get("channel")
        channel = (
            channel_value
            if isinstance(channel_value, str) and channel_value
            else getattr(settings, "UPDATES_CHANNEL", "stable")
        )
        version_value = manifest.get("version", "")
        version = version_value.strip() if isinstance(version_value, str) else str(version_value)
        payload: ManifestDict = {"channel": channel}
        if version:
            payload["version"] = version
        return payload

    def _manifest_from_state(self, state: UpdateState) -> ManifestDict:
        channel = state.pending_channel or getattr(settings, "UPDATES_CHANNEL", "stable")
        version = (state.pending_version or state.last_version or "").strip()
        payload: ManifestDict = {"channel": channel}
        if version:
            payload["version"] = version
        return payload

    @Slot()
    def _on_update_postponed(self) -> None:
        self._update_prompt_shown = True
        self._update_prompt_postponed = True
        self._pending_update_manifest = None
        self._close_update_modal()

    def _on_update_now(self, manifest: ManifestMapping) -> None:
        self._update_prompt_shown = True
        self._pending_update_manifest = dict(manifest)
        self._close_update_modal()
        self._start_update_download(dict(manifest))

    def _start_update_download(self, manifest: ManifestDict) -> None:
        log.info("Usuario aceptó actualizar a %s", manifest.get("version"))
        if self._update_download_task and not self._update_download_task.done():
            log.info("Download already in progress")
            return
        self.loading_dialog.config_loading_bar(0, 0)
        self.loading_dialog.set_loading_text("Preparando descarga...")
        self.loading_dialog.set_loading(True, show_progress=True)
        self._update_download_task = asyncio.create_task(self._run_update_download(manifest.copy()))

    async def _run_update_download(self, manifest: ManifestDict) -> None:
        progress_total: dict[str, int | None] = {"total": None}

        def progress_cb(downloaded: int, total: int | None) -> None:
            def _update() -> None:
                if total and progress_total["total"] != total:
                    self.loading_dialog.config_loading_bar(0, total)
                    progress_total["total"] = total
                if total:
                    value = min(downloaded, total)
                    self.loading_dialog.set_loading_bar_value(value)
                    percent = int(value * 100 / total) if total else 0
                    self.loading_dialog.set_loading_text(f"Descargando... {percent}%")
                else:
                    mb = downloaded / (1024 * 1024)
                    self.loading_dialog.set_loading_text(f"Descargando... {mb:.1f} MB")

            QTimer.singleShot(0, _update)

        try:
            package_path = await asyncio.to_thread(download_update, manifest, progress_cb)
            payload = self._manifest_from_manifest(manifest)
            self._schedule_update_report("download_success", payload)
        except Exception as exc:  # pragma: no cover - logged for diagnosis
            log.warning("Update download failed: %s", exc, exc_info=False)
            state = load_update_state()
            mark_failed(state, str(exc))
            payload = self._manifest_from_manifest(manifest)
            self._schedule_update_report(
                "download_error",
                payload,
                error_code=exc.__class__.__name__,
            )

            def _fail() -> None:
                self._update_download_task = None
                self.loading_dialog.set_loading(False)
                show_snack_label(self, "Error descargando actualización", kind="error")
                self._update_prompt_shown = False
                self._update_prompt_postponed = False
                if self._pending_update_manifest:
                    self._show_update_prompt(self._pending_update_manifest)

            QTimer.singleShot(0, _fail)
            return

        def _success() -> None:
            self._update_download_task = None
            self.loading_dialog.set_loading(False)
            show_snack_label(
                self,
                "Actualización lista. Se cerrará la aplicación para instalarla.",
                kind="info",
            )
            self.update_downloaded.emit(str(package_path), manifest)

        QTimer.singleShot(0, _success)

    @Slot(object, object)  # type: ignore[arg-type]
    def _on_update_download_ready(self, package_path: str, manifest: ManifestMapping) -> None:
        log.info("Update package ready at %s", package_path)
        manifest_dict = dict(manifest)
        self._pending_update_manifest = manifest_dict
        QTimer.singleShot(0, lambda: self._launch_updater(Path(package_path), manifest_dict))

    def _launch_updater(self, package_path: Path, manifest: ManifestMapping) -> None:
        try:
            channel = str(manifest.get("channel", getattr(settings, "UPDATES_CHANNEL", "stable")))
            version = str(manifest.get("version", ""))
            asset = self._select_manifest_asset(manifest)
            if not asset:
                raise ValueError("Manifest missing asset for this platform.")
            sha256_value = asset.get("sha256")
            signature_value = asset.get("sig_ed25519")
            if not isinstance(sha256_value, str) or not sha256_value:
                raise ValueError("Manifest asset missing sha256.")
            if not isinstance(signature_value, str) or not signature_value:
                raise ValueError("Manifest asset missing signature.")
            mark_update_started()
            launch_updater(package_path, channel, version, sha256_value, signature_value)
            QApplication.quit()
        except Exception as exc:
            log.warning("Failed to launch updater: %s", exc, exc_info=False)
            state = load_update_state()
            mark_failed(state, f"No se pudo iniciar el actualizador: {exc}")
            payload = self._manifest_from_manifest(manifest)
            self._schedule_update_report("apply_error", payload, error_code=exc.__class__.__name__)
            show_snack_label(
                self,
                "No se pudo iniciar el actualizador. Intenta nuevamente.",
                kind="error",
            )

    def _check_pending_update_state(self) -> None:
        try:
            state = load_update_state()
        except Exception:  # pragma: no cover - defensive
            return

        status = state.status or ""
        if status == "installing":
            mark_failed(state, "La actualización no se completó correctamente.")
            payload = self._manifest_from_state(state)
            self._schedule_update_report("apply_error", payload, error_code="incomplete_install")
            show_snack_label(
                self,
                "La actualización anterior no se completó. Intenta nuevamente.",
                kind="error",
            )
        elif status == "failed":
            message = state.last_error or "La actualización anterior falló."
            if state.pending_version:
                payload = self._manifest_from_state(state)
                self._schedule_update_report("apply_error", payload, error_code="apply_failed")
            show_snack_label(self, message, kind="error")
        elif status == "ready":
            show_snack_label(
                self,
                "Actualización descargada. Cierra y vuelve a abrir para instalarla.",
                kind="info",
            )
        elif status == "applied":
            payload = self._manifest_from_state(state)
            self._schedule_update_report("apply_success", payload)
            show_snack_label(
                self,
                f"Actualización a {state.pending_version or 'la nueva versión'} aplicada correctamente.",
                kind="info",
            )
            clear_pending_update(state)

    def _set_license_gate(self, allow_navigation: bool) -> None:
        self._license_navigation_allowed = allow_navigation
        self._apply_access_policy()

    def _should_allow_navigation(self) -> bool:
        if not self._license_navigation_allowed:
            return False
        if LicenseStore.is_local_license() and not self._offline_ready:
            return False
        return True

    def _get_access_policy(self) -> AccessPolicy:
        return current_access_policy()

    def _can_view_profile_analytics(self) -> bool:
        return self._get_access_policy().can_view_profile_analytics()

    def _can_change_password(self) -> bool:
        return self._get_access_policy().can_change_password()

    def _can_write_registry(self) -> bool:
        return self._get_access_policy().can_write_registry()

    def _can_create_inventory_movement(self) -> bool:
        return self._get_access_policy().can_create_inventory_movement()

    def _can_write_inventory_batches(self) -> bool:
        return self._get_access_policy().can_write_inventory_batches()

    def _can_manage_expired_or_residues(self) -> bool:
        return self._get_access_policy().can_manage_expired_or_residues()

    def _is_tab_accessible(self, index: int) -> bool:
        if index == TAB_PROFILE:
            return True
        if not self._should_allow_navigation():
            return False
        return self._get_access_policy().can_view_tab(index)

    def _first_accessible_tab_index(self) -> int:
        if not self._should_allow_navigation():
            return TAB_PROFILE
        return self._get_access_policy().first_allowed_tab_index()

    def _apply_access_policy_overrides(self) -> None:
        policy = self._get_access_policy()
        if 0 in self._initialized_tabs and hasattr(self, "apply_profile_access_policy"):
            self.apply_profile_access_policy(policy)
        if 1 in self._initialized_tabs and hasattr(self, "apply_expired_access_policy"):
            self.apply_expired_access_policy(policy)
        if 2 in self._initialized_tabs and hasattr(self, "apply_residues_access_policy"):
            self.apply_residues_access_policy(policy)
        if 3 in self._initialized_tabs and hasattr(self, "apply_supply_access_policy"):
            self.apply_supply_access_policy(policy)
        if 4 in self._initialized_tabs and hasattr(self, "apply_inventory_access_policy"):
            self.apply_inventory_access_policy(policy)

    def _apply_access_policy(self) -> None:
        if not hasattr(self, "toolbar"):
            return
        for index in range(len(self._toolbar_targets)):
            allowed = self._is_tab_accessible(index)
            self.toolbar.set_tab_enabled(index, allowed)
            self.toolbar.set_tab_visible(index, allowed)
        self._apply_access_policy_overrides()
        if hasattr(self, "export_button"):
            self.export_button.setEnabled(self._should_allow_navigation())
            self._update_export_button_icon()
        if hasattr(self, "notifications_button"):
            self.notifications_button.setEnabled(self._should_allow_navigation())
        target_index = self._first_accessible_tab_index()
        current_widget = (
            self.content_stack.currentWidget() if hasattr(self, "content_stack") else None
        )
        current_index = self._widget_to_toolbar_index.get(id(current_widget))
        if current_index is None or not self._is_tab_accessible(current_index):
            if 0 <= target_index < len(self._toolbar_targets):
                self._ensure_tab_initialized(target_index)
                widget = self._toolbar_targets[target_index]
                if widget is not None and current_widget is not widget:
                    self.content_stack.setCurrentWidget(widget)
            self.toolbar.set_active_tab(target_index)
        else:
            self._ensure_tab_initialized(current_index)
            self.toolbar.set_active_tab(current_index)
        if not self._should_allow_navigation():
            self._cancel_tab_prewarm_task()
            return
        self._schedule_tab_prewarm()

    def _on_license_http_failure(self, response: requests.Response) -> None:
        if self._license_failure_pending:
            return
        self._license_failure_pending = True
        QMetaObject.invokeMethod(
            self,
            "_schedule_license_recovery",
            Qt.ConnectionType.QueuedConnection,
        )

    @Slot()
    def _schedule_license_recovery(self) -> None:
        if self._license_failure_task and not self._license_failure_task.done():
            self._license_failure_pending = False
            return
        task = asyncio.create_task(self._recover_from_license_failure())
        self._license_failure_task = task

        def _cleanup(done: asyncio.Task[None]) -> None:
            self._license_failure_task = None
            self._license_failure_pending = False
            try:
                done.result()
            except asyncio.CancelledError:
                return
            except Exception as exc:  # pragma: no cover - logged for diagnosis
                log.warning("License recovery task raised: %s", exc, exc_info=False)

        task.add_done_callback(_cleanup)

    async def _recover_from_license_failure(self) -> None:
        try:
            LicenseStore.clear_token()
            self._update_license_ui()
            refreshed = await self._refresh_license_token(force=True)
            if refreshed:
                return
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive fallback
            log.warning("License recovery failed: %s", exc, exc_info=False)
            message = "No se pudo recuperar la licencia. Ingresa una clave válida."
            self._handle_license_error(message, exc)
            self._prompt_license_entry(message)

    @Slot()
    def _toggle_theme(self) -> None:
        next_theme: ThemeName = "light" if self.current_theme == "dark" else "dark"
        self._theme_toggle_started_at = perf_counter()
        request_id = app_perf_new_request_id("theme")
        if theme_perf_enabled():
            theme_perf_mark(
                "main.toggle_theme.clicked",
                0.0,
                from_theme=self.current_theme,
                to_theme=next_theme,
            )
        with app_perf_client_request(request_id):
            app_perf_mark(
                "desktop.theme.toggle.clicked",
                0.0,
                from_theme=self.current_theme,
                to_theme=next_theme,
            )
            with app_perf_span("desktop.theme.toggle.apply_call", to_theme=next_theme):
                with theme_perf_span("main.toggle_theme.apply_call", to_theme=next_theme):
                    self.theme_manager.apply(next_theme)

    def _update_theme_toggle(self) -> None:
        label = "Modo claro" if self.current_theme == "dark" else "Modo oscuro"
        self.theme_toggle_button.setText(label)

    def _update_export_button_icon(self) -> None:
        button = getattr(self, "export_button", None)
        if button is None:
            return
        colors = THEMES[self.current_theme].colors
        color = colors.disabled_text if not button.isEnabled() else colors.text_primary
        icon = self._build_colored_svg_icon(
            "assets/icons/export.svg",
            color,
            QSize(20, 20),
            device_pixel_ratio=max(1.0, float(button.devicePixelRatioF())),
        )
        if icon is None:
            button.setIcon(QIcon())
            return
        button.setIcon(icon)
        button.setIconSize(QSize(20, 20))

    def _build_colored_svg_icon(
        self, asset: str, color: str, size: QSize, *, device_pixel_ratio: float = 1.0
    ) -> QIcon | None:
        icon_path = get_resource(asset)
        try:
            svg_text = Path(icon_path).read_text(encoding="utf-8")
        except OSError:
            return None
        svg_colored = svg_text.replace("currentColor", color)
        renderer = QSvgRenderer(QByteArray(svg_colored.encode("utf-8")))
        if not renderer.isValid():
            return None
        width = max(1, size.width())
        height = max(1, size.height())
        dpr = max(1.0, float(device_pixel_ratio))
        pixmap = QPixmap(int(round(width * dpr)), int(round(height * dpr)))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        renderer.render(painter, QRectF(0.0, 0.0, float(width), float(height)))
        painter.end()
        return QIcon(pixmap)

    async def _move_expired_item_to_residues(self, item: ExpiringItemData) -> None:
        if not self._can_manage_expired_or_residues():
            show_snack_label(self, "No tienes permisos para mover lotes a residuos.", "error")
            return
        quantity = item.quantity or 0
        if quantity <= 0:
            show_snack_label(self, "⚠️ No hay saldo disponible para transferir.", "error")
            return
        update_batch_mutation = use_update_batch_mutation()
        resolved_waste_location_id: int | None = None
        self.loading_dialog.config_loading_bar(0, 0)
        self.loading_dialog.set_loading(True, show_progress=True)
        try:
            if not LicenseStore.is_local_license():
                if item.location_id is None:
                    show_snack_label(self, "⚠️ Falta la ubicación de origen del lote.", "error")
                    return
                waste_location_id = LocationsStore.get_waste_location_id(item.location_id)
                if waste_location_id is None:
                    ready = await self._ensure_locations_ready()
                    if not ready:
                        show_snack_label(
                            self,
                            "⚠️ No se encontró el contenedor de residuos para esta bodega.",
                            "error",
                        )
                        return
                    waste_location_id = LocationsStore.get_waste_location_id(item.location_id)
                    if waste_location_id is None:
                        show_snack_label(
                            self,
                            "⚠️ No se encontró el contenedor de residuos para esta bodega.",
                            "error",
                        )
                        return
                resolved_waste_location_id = waste_location_id
                movement_mutation = use_create_movement_mutation()
                payload: SupplyMovementCreateRequest = {
                    "movement_type": "transfer",
                    "lines": [
                        {
                            "batch_id": item.batch_id,
                            "quantity": quantity,
                            "from_location_id": int(item.location_id),
                            "to_location_id": waste_location_id,
                        }
                    ],
                }
                await movement_mutation.mutate(payload)
                if movement_mutation.error:
                    raise movement_mutation.error
            await update_batch_mutation.mutate((item.batch_id, {"status": "expired"}))
            if update_batch_mutation.error:
                raise update_batch_mutation.error
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("Failed to move lot to residues: %s", exc, exc_info=False)
            show_snack_label(self, "⚠️ Error al mover el lote a residuos.", "error")
            return
        finally:
            self.loading_dialog.set_loading(False)

        if LicenseStore.is_local_license():
            waste_location_id = item.location_id or 1
        else:
            waste_location_id = resolved_waste_location_id or item.location_id
            if waste_location_id is None:
                show_snack_label(self, "⚠️ Falta la ubicación de residuos para el lote.", "error")
                return
        waste_location = LocationsStore.get_location(waste_location_id)
        residue_item = ResidueItemData(
            supply_id=item.supply_id,
            supply_name=item.supply_name,
            sku=item.sku,
            batch_id=item.batch_id,
            batch_code=item.batch_code,
            location_id=waste_location_id,
            location_name=waste_location["name"] if waste_location else "Residuos",
            quantity=quantity,
            expiration_date=item.expiration_date,
            status=RESIDUE_STATUS_STORED,
            reserved_qty=0,
        )
        residues = list(getattr(self, "_residues_rows_all", []))
        residues.append(residue_item)
        self._set_residues_rows(residues, goto_last=True)
        remaining_expired = [
            row for row in getattr(self, "_expired_rows_all", []) if row.batch_id != item.batch_id
        ]
        current_page = getattr(self, "_expired_page", 1)
        self._set_expired_rows(remaining_expired, keep_page=True, target_page=current_page)

        await self._refresh_inventory_query()
        await self._refresh_residues_query()
        await self._refresh_expired_query()
        show_snack_label(self, "Lote movido a residuos.", "success")

    async def _dispose_residue_item(self, item: ResidueItemData) -> None:
        await self._dispose_residue_items(
            [item],
            success_message="Lote marcado como dispuesto.",
        )

    async def _dispose_residue_items(
        self,
        items: list[ResidueItemData],
        *,
        success_message: str | None = None,
    ) -> bool:
        if not self._can_manage_expired_or_residues():
            show_snack_label(self, "No tienes permisos para disponer residuos.", "error")
            return False
        if not items:
            return False

        grouped_items: dict[int, list[ResidueItemData]] = {}
        completed_batch_ids: set[int] = set()
        for item in items:
            quantity = item.quantity or 0
            if quantity <= 0:
                show_snack_label(self, "⚠️ No hay saldo en residuos para disponer.", "error")
                return False
            if item.location_id is None:
                show_snack_label(self, "⚠️ Falta la ubicación de residuos para el lote.", "error")
                return False
            grouped_items.setdefault(int(item.location_id), []).append(item)

        self.loading_dialog.config_loading_bar(0, 0)
        self.loading_dialog.set_loading(True, show_progress=True)
        try:
            movement_mutation = use_create_movement_mutation()
            payload: SupplyMovementCreateRequest = {
                "movement_type": "adjust",
                "reference": "EXPIRATION_DISPOSAL",
                "lines": [
                    {
                        "batch_id": residue.batch_id,
                        "quantity": residue.quantity or 0,
                        "from_location_id": location_id,
                    }
                    for location_id, group in grouped_items.items()
                    for residue in group
                ],
            }
            await movement_mutation.mutate(payload)
            if movement_mutation.error:
                raise movement_mutation.error
            completed_batch_ids.update(item.batch_id for item in items)
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("Failed to dispose residue lots: %s", exc, exc_info=False)
            await self._refresh_residues_query()
            if completed_batch_ids:
                show_snack_label(
                    self,
                    "⚠️ Algunos residuos se dispusieron, pero la operación no terminó.",
                    "error",
                )
            else:
                show_snack_label(self, "⚠️ Error al marcar los residuos como dispuestos.", "error")
            return False
        finally:
            self.loading_dialog.set_loading(False)

        await self._refresh_residues_query()
        if success_message:
            show_snack_label(self, success_message, "success")
        return True

    @Slot(object)  # type: ignore[arg-type]
    def _on_theme_changed(self, theme: "ThemeDefinition") -> None:
        with app_perf_span("desktop.theme.main.on_theme_changed.total", theme=theme.name):
            with theme_perf_span("main.on_theme_changed.total", theme=theme.name):
                self.current_theme = theme.name
                with app_perf_span("desktop.theme.main.on_theme_changed.persist_preference"):
                    with theme_perf_span(
                        "main.on_theme_changed.persist_preference", theme=theme.name
                    ):
                        PreferencesStore.set_theme(self.current_theme)
                if hasattr(self, "theme_toggle_button"):
                    with app_perf_span("desktop.theme.main.on_theme_changed.update_toggle"):
                        with theme_perf_span("main.on_theme_changed.update_toggle"):
                            self._update_theme_toggle()
                with app_perf_span("desktop.theme.main.on_theme_changed.export_icon"):
                    with theme_perf_span("main.on_theme_changed.export_icon"):
                        self._update_export_button_icon()
                with app_perf_span("desktop.theme.main.on_theme_changed.modals"):
                    with theme_perf_span("main.on_theme_changed.modals"):
                        self._apply_theme_to_modals()
                with app_perf_span("desktop.theme.main.on_theme_changed.loading_gifs"):
                    with theme_perf_span("main.on_theme_changed.loading_gifs"):
                        self._update_loading_gifs()
        if self._theme_toggle_started_at is not None:
            elapsed_ms = (perf_counter() - self._theme_toggle_started_at) * 1000.0
            app_perf_mark("desktop.theme.toggle.end_to_end", elapsed_ms, theme=theme.name)
            if theme_perf_enabled():
                theme_perf_mark("main.toggle_theme.end_to_end", elapsed_ms, theme=theme.name)
            self._theme_toggle_started_at = None

    def _prompt_license_entry(self, message: str | None = None) -> None:
        state = LicenseStore.get_state()
        if state.is_activated and state.token:
            self._update_license_ui(active=True, refreshed_at=state.last_token_refreshed_at)
            return
        self._license_refresh_timer.stop()
        if message:
            self.license_dialog.show_error(message)
        else:
            self.license_dialog.show_error("")
        self._update_license_ui(active=False)
        self.license_dialog.open_modal()

    def _on_license_cancelled(self) -> None:
        self.license_dialog.show_error("Debes ingresar una licencia válida para continuar.")

    @qasync.asyncSlot(str)
    async def on_license_submitted(self, raw_license_key: str) -> None:
        normalized = _normalize_license_key(raw_license_key)
        if not normalized:
            self.license_dialog.show_error("Formato de licencia inválido. Verifica la clave.")
            return
        self.license_dialog.start_loading()
        try:
            device_id = LicenseStore.get_device_id() or ""
            activated = await self._activate_license(normalized, device_id)
            if not activated:
                return
            refreshed = await self._refresh_license_token(force=True, license_key=normalized)
            if not refreshed:
                return
            self.license_dialog.close_modal()
            self._update_license_ui()
            show_snack_label(self, "Licencia activada correctamente", "success")
        finally:
            self.license_dialog.stop_loading()

    async def _ensure_license_ready(self) -> bool:
        async with self._license_lock:
            state = LicenseStore.get_state()
            license_key = LicenseStore.get_license_key()
            if not license_key:
                self._prompt_license_entry()
                return False
            device_id = LicenseStore.get_device_id() or ""
            if not state.is_activated:
                activated = await self._activate_license(license_key, device_id)
                if not activated:
                    return False
            refreshed = await self._refresh_license_token(force=False, license_key=license_key)
            if not refreshed:
                return False
            self._update_license_ui()
            self._schedule_offline_sync()
            self._schedule_locations_refresh()
            return True

    async def _ensure_locations_ready(self) -> bool:
        if self._locations_loaded:
            return True
        self._schedule_locations_refresh()
        task = self._locations_refresh_task
        if task is None:
            return False
        try:
            await asyncio.wait_for(task, timeout=8)
        except asyncio.TimeoutError:
            log.warning("Timed out refreshing locations")
            return False
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("Failed to refresh locations: %s", exc, exc_info=False)
            return False
        return self._locations_loaded

    async def _activate_license(self, license_key: str, device_id: str) -> bool:
        start_mutation = use_activate_license_start_mutation()
        finish_mutation = use_activate_license_finish_mutation()
        try:
            device_descriptor = compute_device_descriptor()
            proof_material = get_device_proof_material()
            start_payload: LicenseActivationStartRequest = {
                "license_key": license_key,
                "app_id": LICENSE_APP_ID,
                "device_id": device_id,
                "device_descriptor": device_descriptor,
                "device_public_key": proof_material.public_key,
                "device_key_algorithm": proof_material.key_algorithm,
                "device_protection": proof_material.protection,
                "device_trust_tier": proof_material.trust_tier,
                "hardware_signals": proof_material.hardware_signals,
            }
            await start_mutation.mutate(start_payload)
            if start_mutation.data is None:
                raise ValueError("Respuesta vacia en activate/start")
            challenge_signature = sign_device_challenge(start_mutation.data["challenge"])
            await finish_mutation.mutate(
                {
                    "challenge_id": start_mutation.data["challenge_id"],
                    "challenge_signature": challenge_signature,
                }
            )
        except BaseException as exc:
            message = "No se pudo activar la licencia."
            self._handle_license_error(message, exc)
            self._prompt_license_entry(message)
            return False
        if finish_mutation.data is None:
            message = "No se pudo activar la licencia."
            self._handle_license_error(
                message,
                finish_mutation.error or ValueError("Respuesta vacia"),
            )
            self._prompt_license_entry(message)
            return False
        LicenseStore.set_license_key(license_key)
        LicenseStore.apply_activation_response(finish_mutation.data)
        return True

    async def _refresh_license_token(
        self, *, force: bool = False, license_key: str | None = None
    ) -> bool:
        async with self._license_refresh_lock:
            key = license_key or LicenseStore.get_license_key()
            if not key:
                LicenseStore.clear_token()
                self._prompt_license_entry()
                return False
            state = LicenseStore.get_state()
            if not force and state.has_valid_token(buffer_seconds=LICENSE_TOKEN_BUFFER_SECONDS):
                self._schedule_license_token_refresh(state.token_expires_at)
                self._update_license_ui(
                    active=state.is_activated,
                    refreshed_at=state.last_token_refreshed_at,
                )
                return True
            device_id = LicenseStore.get_device_id() or ""
            device_descriptor = compute_device_descriptor()
            payload: LicenseTokenRequest = {
                "license_key": key,
                "app_id": LICENSE_APP_ID,
                "device_id": device_id,
                "device_descriptor": device_descriptor,
                "requested_ttl_seconds": LICENSE_REQUESTED_TTL_SECONDS,
            }
            start_mutation = use_license_token_start_mutation()
            finish_mutation = use_license_token_finish_mutation()
            try:
                await start_mutation.mutate(payload)
                if start_mutation.data is None:
                    raise ValueError("Respuesta vacia en token/start")
                challenge_signature = sign_device_challenge(start_mutation.data["challenge"])
                await finish_mutation.mutate(
                    {
                        "challenge_id": start_mutation.data["challenge_id"],
                        "challenge_signature": challenge_signature,
                    }
                )
            except BaseException as exc:
                message = "No se pudo obtener un token de licencia."
                self._handle_license_error(message, exc)
                self._prompt_license_entry(message)
                return False
            if finish_mutation.data is None:
                message = "No se pudo obtener un token de licencia."
                self._handle_license_error(
                    message,
                    finish_mutation.error or ValueError("Respuesta vacia"),
                )
                self._prompt_license_entry(message)
                return False
            LicenseStore.apply_token_response(
                finish_mutation.data, refreshed_at=datetime.now(timezone.utc)
            )
            new_state = LicenseStore.get_state()
            self._schedule_license_token_refresh(new_state.token_expires_at)
            self._update_license_ui(
                active=new_state.is_activated,
                refreshed_at=new_state.last_token_refreshed_at,
            )
            self._schedule_offline_sync()
            return True

    def _schedule_license_token_refresh(self, expires_at: datetime | None) -> None:
        self._license_refresh_timer.stop()
        if expires_at is None:
            return
        refresh_at = expires_at - timedelta(seconds=LICENSE_TOKEN_BUFFER_SECONDS)
        delay = (refresh_at - datetime.now(timezone.utc)).total_seconds()
        if delay <= 0:
            asyncio.create_task(self._refresh_license_token())
        else:
            self._license_refresh_timer.start(int(delay * 1000))

    @Slot()
    def _on_license_refresh_timeout(self) -> None:
        asyncio.create_task(self._refresh_license_token())

    def _handle_license_error(self, message: str, error: BaseException | None = None) -> None:
        if error:
            log.warning("License flow error: %s", error, exc_info=False)
        LicenseStore.clear_token()
        self._offline_ready = False
        self._offline_sync_error = None
        self._cancel_offline_sync_task()
        self._update_offline_status_ui("Licencia pendiente", status="warning")
        self._update_offline_sync_button()
        if self.license_dialog.isVisible():
            self.license_dialog.show_error(message)
        else:
            show_snack_label(self, message, "error")

    def _update_license_ui(
        self, *, active: bool | None = None, refreshed_at: datetime | None = None
    ) -> None:
        state = LicenseStore.get_state()
        token_present = bool(state.token)
        display_active = active if active is not None else state.is_activated and token_present
        is_local_plan = LicenseStore.is_local_license()
        effective_refreshed = (
            refreshed_at
            if refreshed_at is not None
            else state.last_token_refreshed_at
            if display_active
            else None
        )
        status_prop = "success" if display_active else "warning"
        status_text = "Activa" if display_active else "Por renovar"
        if is_local_plan:
            if self._offline_sync_task and not self._offline_sync_task.done():
                status_prop = "warning"
                status_text = "Sincronizando plan offline..."
            elif self._offline_sync_error:
                status_prop = "warning"
                status_text = "Error en sincronización offline"
            elif not self._offline_ready:
                status_prop = "warning"
                status_text = "Plan offline pendiente"
        if hasattr(self, "profile_license_status"):
            self.profile_license_status.setProperty("status", status_prop)
            self.profile_license_status_text.setText(status_text)
            self.profile_license_status.style().unpolish(self.profile_license_status)
            self.profile_license_status.style().polish(self.profile_license_status)
        display_value = "—"
        if is_local_plan:
            offline_state = OfflineStateStore.get_state()
            timestamp = offline_state.last_synced_at or offline_state.generated_at
            if timestamp is not None:
                try:
                    local_dt = timestamp.astimezone()
                except Exception:
                    local_dt = timestamp
                display_value = local_dt.strftime("%Y-%m-%d %H:%M")
        elif effective_refreshed is not None:
            try:
                local_dt = effective_refreshed.astimezone()
            except Exception:
                local_dt = effective_refreshed
            display_value = local_dt.strftime("%Y-%m-%d %H:%M")
        if hasattr(self, "profile_license_refresh_label"):
            self.profile_license_refresh_label.setText(f"Último refresh: {display_value}")
        gate_active = state.is_activated and state.has_valid_token()
        self._set_license_gate(gate_active)
        self._update_offline_sync_button()

    def _schedule_locations_refresh(self) -> None:
        if self._locations_loaded:
            return
        if self._locations_refresh_task and not self._locations_refresh_task.done():
            return

        async def _load_locations() -> None:
            try:
                repo = get_supply_repository()
                locations = await repo.list_locations()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensive guard
                log.warning("Failed to precache locations: %s", exc, exc_info=False)
                return
            LocationsStore.set_locations(locations)
            self._locations_loaded = True

        task = asyncio.create_task(_load_locations())
        self._locations_refresh_task = task

        def _cleanup(done: asyncio.Task[None]) -> None:
            if self._locations_refresh_task is done:
                self._locations_refresh_task = None

        task.add_done_callback(_cleanup)

    async def _refresh_expired_query(self) -> None:
        query = getattr(self, "_expired_query", None)
        if query is None:
            return
        try:
            await query.refetch_all()
        except Exception as exc:  # pragma: no cover - defensive refresh guard
            log.debug("Expired query refetch failed: %s", exc, exc_info=False)

    async def _refresh_residues_query(self) -> None:
        query = getattr(self, "_residues_query", None)
        if query is None:
            return
        try:
            await query.refetch_all()
        except Exception as exc:  # pragma: no cover - defensive refresh guard
            log.debug("Residues query refetch failed: %s", exc, exc_info=False)

    async def _refresh_inventory_query(self) -> None:
        query = getattr(self, "_inventory_query", None)
        if query is None:
            return
        try:
            await query.refetch_all()
        except Exception as exc:  # pragma: no cover - defensive refresh guard
            log.debug("Inventory query refetch failed: %s", exc, exc_info=False)

    def _schedule_offline_sync(self, *, force: bool = False, manual: bool = False) -> None:
        if not LicenseStore.is_local_license():
            self._offline_ready = True
            self._offline_sync_error = None
            self._cancel_offline_sync_task()
            self._update_offline_sync_button()
            self._set_license_gate(self._license_navigation_allowed)
            return
        if self._offline_ready and not force:
            return
        if self._offline_sync_task and not self._offline_sync_task.done():
            return
        self._offline_ready = False
        self._offline_sync_error = None
        self._update_offline_status_ui("Sincronizando plan offline...", status="warning")
        self._update_offline_sync_button()
        self._set_license_gate(self._license_navigation_allowed)
        self._offline_sync_task = asyncio.create_task(self._sync_offline_plan(manual=manual))

    async def _sync_offline_plan(self, *, manual: bool = False) -> None:
        current_task = asyncio.current_task()
        try:
            stats = await sync_offline_artifacts(progress=self._on_offline_sync_progress)
        except asyncio.CancelledError:
            raise
        except OfflineMigrationError as exc:
            self._offline_ready = False
            self._offline_sync_error = str(exc)
            self._update_offline_status_ui("Error en sincronización offline", status="warning")
            show_snack_label(self, self._offline_sync_error or "Error en sincronización", "error")
        except Exception as exc:  # pragma: no cover - defensive guard
            log.warning("Offline sync failed: %s", exc, exc_info=False)
            self._offline_ready = False
            self._offline_sync_error = str(exc)
            self._update_offline_status_ui(
                "Error inesperado al sincronizar offline", status="warning"
            )
            show_snack_label(self, "Error inesperado al sincronizar plan offline", "error")
        else:
            self._offline_ready = True
            self._offline_sync_error = None
            message = "Plan offline sincronizado"
            if stats and stats.applied_versions:
                message = f"Plan offline sincronizado (v{stats.current_version})"
            if manual or (stats and stats.applied_versions):
                show_snack_label(self, message, "success")
            self._update_offline_status_ui("Plan offline sincronizado", status="success")
        finally:
            if self._offline_sync_task is current_task:
                self._offline_sync_task = None
            self._update_offline_sync_button()
            self._set_license_gate(self._license_navigation_allowed)
            self._update_license_ui()

    def _on_offline_sync_progress(self, message: str) -> None:
        log.info("Offline sync: %s", message)
        self._update_offline_status_ui(message, status="warning")

    def _update_offline_status_ui(self, text: str, *, status: str) -> None:
        widget = getattr(self, "profile_license_status", None)
        if widget is None:
            return
        widget.setProperty("status", status)
        if hasattr(self, "profile_license_status_text"):
            self.profile_license_status_text.setText(text)
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _update_offline_sync_button(self) -> None:
        button = getattr(self, "profile_offline_sync_button", None)
        if button is None:
            return
        if not LicenseStore.is_local_license():
            button.hide()
            return
        button.show()
        if self._offline_sync_task and not self._offline_sync_task.done():
            button.setEnabled(False)
            button.setText("Sincronizando plan offline...")
        elif self._offline_sync_error:
            button.setEnabled(True)
            button.setText("Reintentar sincronización offline")
        elif self._offline_ready:
            button.setEnabled(False)
            button.setText("Plan offline sincronizado")
        else:
            button.setEnabled(True)
            button.setText("Sincronizar plan offline")

    def _on_offline_sync_retry_clicked(self) -> None:
        self._schedule_offline_sync(force=True, manual=True)

    def _cancel_offline_sync_task(self) -> None:
        if self._offline_sync_task and not self._offline_sync_task.done():
            self._offline_sync_task.cancel()
        self._offline_sync_task = None

    @Slot()
    def _handle_logout(self) -> None:
        self._on_authentication_lost()

    def _dispose_active_queries(self) -> None:
        seen: set[int] = set()
        candidates: list[object] = []
        candidates.extend(getattr(self, "queries", []))
        candidates.extend(self.__dict__.values())
        for candidate in candidates:
            if candidate is None:
                continue
            candidate_id = id(candidate)
            if candidate_id in seen:
                continue
            seen.add(candidate_id)
            dispose = getattr(candidate, "dispose", None)
            module_name = getattr(candidate.__class__, "__module__", "")
            if not callable(dispose) or not module_name.startswith("pyside_query"):
                continue
            try:
                dispose()
            except Exception:
                pass
        self.queries.clear()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._refresh_timer.stop()
        self._license_refresh_timer.stop()
        if self._license_failure_unsub:
            self._license_failure_unsub()
            self._license_failure_unsub = None
        if self._license_failure_task and not self._license_failure_task.done():
            self._license_failure_task.cancel()
        if self._locations_refresh_task and not self._locations_refresh_task.done():
            self._locations_refresh_task.cancel()
        self._locations_refresh_task = None
        if self._update_download_task and not self._update_download_task.done():
            self._update_download_task.cancel()
        self._update_download_task = None
        self._cancel_offline_sync_task()
        self._cancel_tab_prewarm_task()
        self._dispose_active_queries()
        RefetchPolicy.shutdown_instance()
        super().closeEvent(event)
        QApplication.quit()
