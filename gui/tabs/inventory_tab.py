import asyncio
import logging
import math
from datetime import datetime
from typing import TYPE_CHECKING, Callable, Dict, List, Mapping, cast

import qasync
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    Slot,
)
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListView,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from data_platform.data_access.factory import get_supply_repository
from data_platform.data_access.repositories.supplies import LocalSupplyAdapter
from data_platform.queries.inventory_analytics import (
    use_inventory_analytics_stockout_risk_query,
)
from data_platform.queries.supply import (
    use_inventory_page_query,
    use_resolve_inventory_query,
)
from data_platform.types.data_models import (
    InventoryPageData,
    InventoryResolveResultData,
)
from data_platform.types.inventory_analytics import InventoryStockoutRiskResponse
from data_platform.types.supply import (
    SupplyLotCreateRequest,
    SupplyMovementCreateRequest,
    SupplyMovementLine,
)
from gui.components.atom.calendar_input import CalendarInput
from gui.components.atom.quantity_pill import QuantityPill
from gui.components.molecule.inventory_aggregate_model import (
    InventoryAggregateModel,
    InventoryAggregateRow,
)
from gui.components.molecule.inventory_filters import InventoryFilters
from gui.components.molecule.inventory_lot_model import InventoryLotModel
from gui.components.molecule.inventory_tables import InventoryTables
from gui.components.molecule.inventory_view_toggle import InventoryViewToggle
from gui.components.molecule.lot_selection_modal import LotSelectionModal
from gui.components.molecule.quantity_selector import QuantitySelectorWidget
from gui.components.molecule.section_card import SectionCard
from gui.components.particle import FloatingLabelLineEdit
from gui.components.particle.button import Button
from gui.data_models import InventoryItemData
from gui.inventory_alerts import (
    ALERT_CRITICAL,
    ALERT_EXPIRATION_RISK,
    ALERT_EXPIRING,
    ALERT_NONE,
    ALERT_STOCKOUT_RISK,
    available_qty,
    ordered_alert_labels,
    primary_alert_label,
    summarize_supply_alerts,
)
from gui.search_perf import SearchPerfTracker
from gui.style.depth_utils import adjust_lightness, apply_shadow
from gui.style.perf import span as theme_perf_span
from gui.style.theme import ThemeDefinition
from gui.utils import (
    build_colored_svg_icon,
    build_help_outline_icon,
    clear_layout,
    get_resource,
    parse_inventory_items,
    show_snack_label,
    to_local,
    update_focus_frame_item_delegate_theme,
)
from perf import span as app_perf_span
from pyside_query.adapters import ServiceHTTP, ServiceNetwork, ServiceTimeout
from store.license_store import LicenseStore
from store.locations_store import LocationsStore

if TYPE_CHECKING:
    from auth.access_policy import AccessPolicy
    from gui.app import MainWidget
    from gui.components.particle.loading_button import LoadingButton
    from pyside_query.query import Query


log = logging.getLogger(__name__)
_LOCAL_INVENTORY_RESOLVE_FALLBACK = LocalSupplyAdapter()
_INVENTORY_AGGREGATE_REMOTE_BATCH_SIZE = 200


def _next_header_sort_order(
    clicked_section: int,
    current_section: int,
    current_order: Qt.SortOrder,
) -> tuple[int, Qt.SortOrder]:
    if clicked_section == current_section:
        next_order = (
            Qt.SortOrder.DescendingOrder
            if current_order == Qt.SortOrder.AscendingOrder
            else Qt.SortOrder.AscendingOrder
        )
        return clicked_section, next_order
    return clicked_section, Qt.SortOrder.AscendingOrder


class _InventoryOverlayResizeFilter(QObject):
    def __init__(self, owner: "InventoryTabMixin", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = owner

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            # Update geometry for all inventory modals
            if hasattr(self._owner, "_update_inventory_movimiento_overlay_geometry"):
                self._owner._update_inventory_movimiento_overlay_geometry()
            if hasattr(self._owner, "_update_inventory_edit_selection_overlay_geometry"):
                self._owner._update_inventory_edit_selection_overlay_geometry()
            if hasattr(self._owner, "_update_inventory_edit_overlay_geometry"):
                self._owner._update_inventory_edit_overlay_geometry()
            if hasattr(self._owner, "_update_inventory_adjust_selection_overlay_geometry"):
                self._owner._update_inventory_adjust_selection_overlay_geometry()
            if hasattr(self._owner, "_update_inventory_adjust_overlay_geometry"):
                self._owner._update_inventory_adjust_overlay_geometry()
        return False


class _InventoryPageSizeResizeFilter(QObject):
    def __init__(self, owner: "InventoryTabMixin", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = owner

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            self._owner._on_inventory_table_resized()
        return False


class _InventoryMovementCombo(QComboBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        view = QListView(self)
        view.setMouseTracking(True)
        self.setView(view)
        self.setMouseTracking(True)
        self._theme_popup_bg = ""
        self._theme_input_border = ""
        self._theme_text_primary = ""
        self._theme_text_secondary = ""
        self._theme_accent = ""
        self._theme_accent_soft = ""
        self._theme_chevron_icon = ""

    @staticmethod
    def _rgba_from_hex(color: str, alpha: float) -> str:
        qcolor = QColor(color)
        if not qcolor.isValid():
            return color
        alpha_value = max(0.0, min(1.0, alpha))
        return f"rgba({qcolor.red()}, {qcolor.green()}, {qcolor.blue()}, {alpha_value:.3f})"

    @staticmethod
    def _soft_color_from_hex(color: str, alpha: float) -> QColor:
        qcolor = QColor(color)
        if not qcolor.isValid():
            return QColor(color)
        qcolor.setAlphaF(max(0.0, min(1.0, alpha)))
        return qcolor

    def set_theme_colors(
        self,
        input_bg: str,
        input_border: str,
        accent: str,
        *,
        popup_bg: str,
        text_primary: str,
        text_secondary: str,
        accent_soft: str,
        chevron_icon: str | None = None,
    ) -> None:
        self._theme_popup_bg = QColor(input_bg).name() if QColor(input_bg).isValid() else input_bg
        self._theme_input_border = QColor(input_border).name()
        self._theme_text_primary = QColor(text_primary).name()
        self._theme_text_secondary = QColor(text_secondary).name()
        self._theme_accent = QColor(accent).name()
        self._theme_accent_soft = accent_soft
        if popup_bg and popup_bg != "transparent":
            popup_color = QColor(popup_bg)
            if popup_color.isValid():
                self._theme_popup_bg = popup_color.name()
        if chevron_icon:
            self._theme_chevron_icon = chevron_icon.replace("\\", "/")
        self._apply_theme_colors()

    def _apply_theme_colors(self) -> None:
        if not self._theme_popup_bg:
            return

        popup_bg = self._theme_popup_bg
        popup_border = self._theme_input_border or popup_bg
        popup_text = self._theme_text_primary or popup_border
        popup_placeholder = self._theme_text_secondary or popup_text
        popup_selected_bg = self._theme_accent_soft or self._rgba_from_hex(self._theme_accent, 0.18)
        popup_hover_bg = self._rgba_from_hex(self._theme_accent, 0.10)
        popup_selected_text = popup_text
        chevron_icon = self._theme_chevron_icon or get_resource(
            "assets/icons/chevron_down_dark.svg"
        ).replace("\\", "/")

        self.setStyleSheet(
            f"""
            QComboBox {{
                background-color: {popup_bg};
                color: {popup_text};
                border: 1px solid {popup_border};
                border-radius: 6px;
                padding: 8px 12px;
            }}

            QComboBox:focus {{
                border: 1px solid {self._theme_accent};
            }}

            QComboBox::drop-down {{
                border: none;
                background: transparent;
                width: 24px;
            }}

            QComboBox::down-arrow {{
                image: url({chevron_icon});
                width: 12px;
                height: 8px;
                margin-top: 2px;
            }}

            QComboBox QAbstractItemView {{
                background: {popup_bg};
                color: {popup_text};
                border: 1px solid {popup_border};
                selection-background-color: {popup_selected_bg};
                selection-color: {popup_selected_text};
                outline: 0;
            }}

            QComboBox QAbstractItemView::item {{
                padding: 6px 10px;
            }}

            QComboBox QAbstractItemView::item:hover {{
                background: {popup_hover_bg};
                color: {popup_text};
            }}

            QComboBox QAbstractItemView::item:selected {{
                background: {popup_selected_bg};
                color: {popup_selected_text};
            }}
            """
        )

        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(popup_bg))
        palette.setColor(QPalette.ColorRole.Button, QColor(popup_bg))
        palette.setColor(QPalette.ColorRole.Window, QColor(popup_bg))
        palette.setColor(QPalette.ColorRole.Text, QColor(popup_text))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(popup_text))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(popup_text))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(popup_placeholder))
        palette.setColor(
            QPalette.ColorRole.Highlight,
            self._soft_color_from_hex(self._theme_accent, 0.18),
        )
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(popup_selected_text))
        self.setPalette(palette)

        view = self.view()
        if isinstance(view, QListView):
            view.setStyleSheet(
                f"""
                QListView {{
                    background: {popup_bg};
                    color: {popup_text};
                    border: 1px solid {popup_border};
                    selection-background-color: {popup_selected_bg};
                    selection-color: {popup_selected_text};
                    outline: 0;
                }}

                QListView::item {{
                    padding: 6px 10px;
                }}

                QListView::item:hover {{
                    background: {popup_hover_bg};
                    color: {popup_text};
                }}

                QListView::item:selected {{
                    background: {popup_selected_bg};
                    color: {popup_selected_text};
                }}
                """
            )
            view_palette = view.palette()
            view_palette.setColor(QPalette.ColorRole.Base, QColor(popup_bg))
            view_palette.setColor(QPalette.ColorRole.Window, QColor(popup_bg))
            view_palette.setColor(QPalette.ColorRole.Text, QColor(popup_text))
            view_palette.setColor(QPalette.ColorRole.WindowText, QColor(popup_text))
            view_palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(popup_placeholder))
            view_palette.setColor(
                QPalette.ColorRole.Highlight,
                self._soft_color_from_hex(self._theme_accent, 0.18),
            )
            view_palette.setColor(QPalette.ColorRole.HighlightedText, QColor(popup_selected_text))
            view.setPalette(view_palette)
            view.viewport().update()
        self.update()


class InventoryTabMixin:
    if TYPE_CHECKING:
        record_update_button: "LoadingButton"
        _inventory_active_stylesheets: dict[str, str]
        _inventory_qss_template_sections: dict[str, str]
        _inventory_qss_render_cache: dict[str, dict[str, str]]
        _inventory_table_stylesheet_cache: dict[str, str]
        queries: list[object]
        inventory_toggle_container: QWidget
        inventory_filters_container: QWidget
        from gui.components.molecule.pagination_widget import PaginationWidget

        inventory_tables_stack: QStackedWidget
        inventory_empty_state: QWidget
        inventory_empty_icon: QLabel
        inventory_empty_text: QLabel
        inventory_pagination: "PaginationWidget"
        inventory_footer_widget: QWidget

    def setup_inventory_tab_ui(self) -> None:
        parent = cast("MainWidget", self)
        layout = cast(QVBoxLayout, getattr(parent, "verticalLayout_7"))
        clear_layout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        self.inventory_card = SectionCard(
            "Inventario",
            "Consulta existencias agregadas y por lote",
            parent=parent.Activos,
        )
        self.inventory_card.setObjectName("inventoryCard")
        self.inventory_card.set_actions([])

        body = self.inventory_card.body_layout()

        self.inventory_view_toggle = InventoryViewToggle(self.inventory_card)
        body.addWidget(self.inventory_view_toggle)

        self.inventory_filters = InventoryFilters(self.inventory_card)
        body.addWidget(self.inventory_filters)

        inventory_content_row = QWidget(self.inventory_card)
        inventory_content_layout = QHBoxLayout(inventory_content_row)
        inventory_content_layout.setContentsMargins(0, 0, 0, 0)
        inventory_content_layout.setSpacing(16)

        inventory_main_panel = QWidget(inventory_content_row)
        inventory_main_layout = QVBoxLayout(inventory_main_panel)
        inventory_main_layout.setContentsMargins(0, 0, 0, 0)
        inventory_main_layout.setSpacing(16)

        self.inventory_detail_card = SectionCard(
            "Detalle del insumo",
            "Selecciona un producto o lote para ver contexto y acciones rápidas.",
            self.inventory_card,
        )
        self.inventory_detail_card.setObjectName("inventoryDetailCard")
        self.inventory_detail_card.setMinimumWidth(360)
        self.inventory_detail_card.setMaximumWidth(420)
        self.inventory_detail_card.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self.inventory_detail_card.set_actions([])
        self.inventory_detail_card.subtitle_label.setWordWrap(True)
        detail_body = self.inventory_detail_card.body_layout()
        self.inventory_detail_summary = QLabel("Sin selección", self.inventory_detail_card)
        self.inventory_detail_summary.setObjectName("inventoryDetailSummary")
        self.inventory_detail_summary.setWordWrap(True)
        detail_body.addWidget(self.inventory_detail_summary)

        management_actions = QWidget(self.inventory_detail_card)
        self.inventory_detail_management_actions = management_actions
        management_actions.setObjectName("inventoryDetailManagementActions")
        management_actions.setVisible(False)
        management_layout = QHBoxLayout(management_actions)
        management_layout.setContentsMargins(0, 0, 0, 0)
        management_layout.setSpacing(10)

        self.inventory_detail_edit_action = Button(
            "Editar", parent=management_actions, variant="secondary"
        )
        self.inventory_detail_adjust_action = Button(
            "Ajustar", parent=management_actions, variant="secondary"
        )
        for button in (self.inventory_detail_edit_action, self.inventory_detail_adjust_action):
            button.setEnabled(False)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            management_layout.addWidget(button)
        detail_body.addWidget(management_actions)

        metrics_widget = QWidget(self.inventory_detail_card)
        metrics_layout = QGridLayout(metrics_widget)
        metrics_layout.setContentsMargins(0, 0, 0, 0)
        metrics_layout.setHorizontalSpacing(16)
        metrics_layout.setVerticalSpacing(10)
        self._inventory_detail_value_labels: dict[str, QLabel] = {}
        for row, (key, label) in enumerate(
            [
                ("available", "Disponible usable"),
                ("minimum", "Stock mínimo"),
                ("reserved", "Reservado"),
                ("next_expiration", "Próximo vencimiento"),
                ("coverage", "Cobertura estimada"),
            ]
        ):
            title = QLabel(label, metrics_widget)
            title.setProperty("role", "metric-label")
            value = QLabel("—", metrics_widget)
            value.setProperty("role", "metric-value")
            metrics_layout.addWidget(title, row, 0)
            metrics_layout.addWidget(value, row, 1)
            self._inventory_detail_value_labels[key] = value
        detail_body.addWidget(metrics_widget)

        actions_row = QWidget(self.inventory_detail_card)
        self.inventory_detail_actions_row = actions_row
        actions_row.setObjectName("inventoryDetailActions")
        actions_layout = QVBoxLayout(actions_row)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(10)

        self.inventory_detail_action_label = QLabel("Acción recomendada", actions_row)
        self.inventory_detail_action_label.setProperty("role", "metric-label")
        actions_layout.addWidget(self.inventory_detail_action_label)

        self.inventory_detail_primary_button = Button(
            "Ver lotes", parent=actions_row, variant="primary"
        )
        self.inventory_detail_primary_button.setEnabled(False)
        self.inventory_detail_primary_button.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        actions_layout.addWidget(self.inventory_detail_primary_button)

        self.inventory_detail_more_actions_button = Button(
            "Más acciones", parent=actions_row, variant="tertiary"
        )
        self.inventory_detail_more_actions_button.setEnabled(False)
        self.inventory_detail_more_actions_button.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        actions_layout.addWidget(self.inventory_detail_more_actions_button)

        self.inventory_detail_secondary_actions = QWidget(actions_row)
        self.inventory_detail_secondary_actions.setObjectName("inventoryDetailSecondaryActions")
        secondary_layout = QVBoxLayout(self.inventory_detail_secondary_actions)
        secondary_layout.setContentsMargins(0, 0, 0, 0)
        secondary_layout.setSpacing(8)

        self.inventory_detail_ingreso_button = Button(
            "Registrar ingreso", parent=self.inventory_detail_secondary_actions, variant="secondary"
        )
        self.inventory_detail_transfer_button = Button(
            "Transferir", parent=self.inventory_detail_secondary_actions, variant="secondary"
        )
        self.inventory_detail_view_lots_button = Button(
            "Ver lotes", parent=self.inventory_detail_secondary_actions, variant="secondary"
        )
        for action_button in (
            self.inventory_detail_ingreso_button,
            self.inventory_detail_transfer_button,
            self.inventory_detail_view_lots_button,
        ):
            action_button.setEnabled(False)
            action_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            secondary_layout.addWidget(action_button)
        self.inventory_detail_secondary_actions.setVisible(False)
        actions_layout.addWidget(self.inventory_detail_secondary_actions)
        detail_body.addWidget(actions_row)

        self.inventory_tables_stack = QStackedWidget(inventory_main_panel)
        self.inventory_tables_stack.setObjectName("inventoryTablesStack")

        self.inventory_tables = InventoryTables(self.inventory_tables_stack)
        self.inventory_tables_stack.addWidget(self.inventory_tables)

        self.inventory_empty_state = QWidget(self.inventory_tables_stack)
        self.inventory_empty_state.setObjectName("inventoryEmptyState")
        inventory_empty_layout = QVBoxLayout(self.inventory_empty_state)
        inventory_empty_layout.setContentsMargins(24, 24, 24, 24)
        inventory_empty_layout.setSpacing(12)
        inventory_empty_layout.addStretch(1)

        self.inventory_empty_icon = QLabel(self.inventory_empty_state)
        self.inventory_empty_icon.setObjectName("inventoryEmptyIcon")
        self.inventory_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inventory_empty_layout.addWidget(self.inventory_empty_icon)

        self.inventory_empty_text = QLabel(
            "No se ha encontrado ningún registro de inventario con esas características.",
            self.inventory_empty_state,
        )
        self.inventory_empty_text.setObjectName("inventoryEmptyText")
        self.inventory_empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.inventory_empty_text.setWordWrap(True)
        inventory_empty_layout.addWidget(self.inventory_empty_text)
        inventory_empty_layout.addStretch(1)

        self.inventory_tables_stack.addWidget(self.inventory_empty_state)
        self.inventory_tables_stack.setCurrentWidget(self.inventory_tables)
        inventory_main_layout.addWidget(self.inventory_tables_stack)
        inventory_main_layout.setStretchFactor(self.inventory_tables_stack, 1)

        from gui.components.molecule.pagination_widget import PaginationWidget

        self.inventory_pagination = PaginationWidget(self.inventory_card)
        self.inventory_pagination.setObjectName("inventoryPagination")
        self.inventory_pagination.page_changed.connect(self._on_inventory_page_changed)
        inventory_main_layout.addWidget(self.inventory_pagination)
        self.inventory_footer_widget = self.inventory_pagination

        inventory_content_layout.addWidget(inventory_main_panel, 1)
        inventory_content_layout.addWidget(self.inventory_detail_card, 0, Qt.AlignmentFlag.AlignTop)
        body.addWidget(inventory_content_row, 1)

        self.inventory_aggregate_model = InventoryAggregateModel([])
        self.inventory_tables.table_aggregate.setModel(self.inventory_aggregate_model)
        self.inventory_tables.table_aggregate.horizontalHeader().setSectionsClickable(True)
        self.inventory_tables.table_aggregate.horizontalHeader().setSortIndicatorShown(False)
        self.inventory_tables.table_aggregate.horizontalHeader().sectionClicked.connect(
            self._on_inventory_aggregate_header_section_clicked
        )

        self.inventory_lot_model = InventoryLotModel([])
        self.inventory_tables.table_lots.setModel(self.inventory_lot_model)
        self.inventory_tables.table_lots.horizontalHeader().setSectionsClickable(True)
        self.inventory_tables.table_lots.horizontalHeader().setSortIndicatorShown(False)
        self.inventory_tables.table_lots.horizontalHeader().sectionClicked.connect(
            self._on_inventory_lot_header_section_clicked
        )
        if self.inventory_tables.table_aggregate.selectionModel() is not None:
            self.inventory_tables.table_aggregate.selectionModel().selectionChanged.connect(
                self._on_inventory_selection_changed
            )
        if self.inventory_tables.table_lots.selectionModel() is not None:
            self.inventory_tables.table_lots.selectionModel().selectionChanged.connect(
                self._on_inventory_selection_changed
            )

        layout.addWidget(self.inventory_card)

        self.inventory_view_toggle.view_inventory_button.clicked.connect(
            self._open_inventory_aggregate_view
        )
        self.inventory_view_toggle.view_lots_button.clicked.connect(self._open_inventory_lots_view)
        self.inventory_filters.search_input.textChanged.connect(self._on_inventory_search_changed)
        self.inventory_view_toggle.alert_filter_combo.currentIndexChanged.connect(
            self._on_inventory_alert_filter_changed
        )
        self.inventory_view_toggle.alert_scope_combo.currentIndexChanged.connect(
            self._on_inventory_alert_scope_changed
        )
        self.inventory_view_toggle.alert_scope_label.setVisible(False)
        self.inventory_view_toggle.alert_scope_combo.setVisible(False)

        self.inventory_view_toggle.action_movimiento.clicked.connect(
            self._open_inventory_movimiento_overlay
        )
        self.inventory_detail_primary_button.clicked.connect(
            self._run_inventory_detail_primary_action
        )
        self.inventory_detail_edit_action.clicked.connect(self._open_selected_alert_edit)
        self.inventory_detail_adjust_action.clicked.connect(self._open_selected_alert_adjust)
        self.inventory_detail_more_actions_button.clicked.connect(
            self._toggle_inventory_detail_secondary_actions
        )
        self.inventory_detail_ingreso_button.clicked.connect(self._open_selected_alert_ingreso)
        self.inventory_detail_transfer_button.clicked.connect(self._open_selected_alert_transfer)
        self.inventory_detail_view_lots_button.clicked.connect(self._open_selected_alert_lots)

        self._inventory_rows_all: List[InventoryItemData] = []
        self._inventory_aggregate_rows_all: List[InventoryItemData] = []
        self._inventory_lot_rows_all: List[InventoryItemData] = []
        self._inventory_loaded_page_rows: List[InventoryItemData] = []
        self._inventory_filtered_rows: List[InventoryItemData] = []
        self._inventory_view_mode = "aggregate"
        self._inventory_total_count = 0
        self._inventory_visual_page = 1
        self._inventory_visual_page_size = 8
        self._inventory_pending_page: int | None = None
        self._inventory_page_navigation_loading = False
        self._inventory_page_signature: (
            tuple[int, int, str | None, str | None, str, str | None, int | None] | None
        ) = None
        self._inventory_page_query: object | None = None
        self._inventory_page_request_id = 0
        self._inventory_aggregate_request_id = 0
        self._inventory_aggregate_signature: tuple[str | None, str | None, str] | None = None
        self._inventory_aggregate_task: asyncio.Task[None] | None = None
        self._inventory_loaded_once = False
        self._inventory_page_loading = False
        self._inventory_search_term: str = ""
        self._inventory_search_perf = SearchPerfTracker("inventory")
        self._inventory_alert_filter: str = "all"
        self._inventory_alert_scope: str = "location"
        self._inventory_lot_order_by: str | None = None
        self._inventory_lot_sort_section = -1
        self._inventory_lot_sort_order = Qt.SortOrder.AscendingOrder
        self._inventory_aggregate_sort_section = -1
        self._inventory_aggregate_sort_order = Qt.SortOrder.AscendingOrder
        self._inventory_external_supply_filter_ids: set[int] | None = None
        self._inventory_stockout_risk_query: "Query[InventoryStockoutRiskResponse] | None" = None
        self._inventory_stockout_risk_supply_ids: set[int] = set()
        self._inventory_stockout_risk_by_supply: dict[int, Mapping[str, object]] = {}
        self._inventory_detail_selection: dict[str, object] | None = None
        self._inventory_detail_primary_action: str | None = None
        self._inventory_lot_focus_supply_id: int | None = None
        self._inventory_lot_focus_location_id: int | None = None
        self._inventory_movimiento_pending_mode: str | None = None
        self._inventory_page_resize_filters: dict[int, _InventoryPageSizeResizeFilter] = {}
        self._inventory_resize_timer = QTimer(parent.Activos)
        self._inventory_resize_timer.setSingleShot(True)
        self._inventory_resize_timer.setInterval(300)
        self._inventory_resize_timer.timeout.connect(self._on_inventory_resize_debounced)
        self._inventory_search_timer = QTimer(parent.Activos)
        self._inventory_search_timer.setSingleShot(True)
        self._inventory_search_timer.setInterval(400)
        self._inventory_search_timer.timeout.connect(self._on_inventory_search_debounced)

        self._inventory_overlay_resize_filter: _InventoryOverlayResizeFilter | None = None

        self._install_inventory_page_resize_filters()
        self._init_inventory_stockout_risk_query()
        self._init_inventory_query()
        self._apply_inventory_filters_inventory()
        self._set_inventory_view("aggregate")
        self._update_inventory_sort_indicators()

        parent.theme_manager.theme_changed.connect(self._on_inventory_theme_changed)
        self._on_inventory_theme_changed(parent.theme_manager.theme)
        self._apply_inventory_column_sizes()

    def apply_inventory_access_policy(self, policy: "AccessPolicy") -> None:
        if hasattr(self, "inventory_view_toggle"):
            self.inventory_view_toggle.action_movimiento.setEnabled(
                policy.can_create_inventory_movement()
            )
        for button in (
            getattr(self, "inventory_detail_ingreso_button", None),
            getattr(self, "inventory_detail_transfer_button", None),
        ):
            if isinstance(button, Button):
                button.setEnabled(button.isEnabled() and policy.can_create_inventory_movement())
        self._update_inventory_detail_card()

    def _init_inventory_stockout_risk_query(self) -> None:
        parent = cast("MainWidget", self)
        risk_query = use_inventory_analytics_stockout_risk_query(days=30)
        if hasattr(parent, "queries"):
            parent.queries.append(risk_query)
        self._inventory_stockout_risk_query = risk_query
        risk_query.updated.connect(self._on_inventory_stockout_risk_updated)
        risk_query.failed.connect(self._on_inventory_stockout_risk_failed)

    def _on_inventory_stockout_risk_updated(self, payload: object | None = None) -> None:
        data = (
            payload
            if payload is not None
            else getattr(self._inventory_stockout_risk_query, "data", None)
        )
        if not isinstance(data, Mapping):
            self._inventory_stockout_risk_supply_ids = set()
            self._inventory_stockout_risk_by_supply = {}
            self._apply_inventory_filters_inventory()
            self._update_inventory_detail_card()
            return
        items = data.get("items")
        if not isinstance(items, list):
            self._inventory_stockout_risk_supply_ids = set()
            self._inventory_stockout_risk_by_supply = {}
            self._apply_inventory_filters_inventory()
            self._update_inventory_detail_card()
            return
        by_supply: dict[int, Mapping[str, object]] = {}
        supply_ids: set[int] = set()
        for item in items:
            if not isinstance(item, Mapping):
                continue
            supply_id = item.get("supply_id")
            risk_level = str(item.get("risk_level") or "none").strip().lower()
            if not isinstance(supply_id, int) or risk_level == "none":
                continue
            by_supply[supply_id] = item
            supply_ids.add(supply_id)
        self._inventory_stockout_risk_supply_ids = supply_ids
        self._inventory_stockout_risk_by_supply = by_supply
        self._apply_inventory_filters_inventory()
        if hasattr(self, "_seed_supply_from_inventory"):
            seed_supply = cast(
                Callable[[List[InventoryItemData]], bool],
                getattr(self, "_seed_supply_from_inventory"),
            )
            seed_supply(list(self._inventory_rows_all))
        self._update_inventory_detail_card()

    def _on_inventory_stockout_risk_failed(self, _: Exception) -> None:
        self._inventory_stockout_risk_supply_ids = set()
        self._inventory_stockout_risk_by_supply = {}
        self._apply_inventory_filters_inventory()
        self._update_inventory_detail_card()

    @Slot(object)  # type: ignore[arg-type]
    def _on_inventory_theme_changed(self, theme: ThemeDefinition) -> None:
        if not hasattr(self, "inventory_card"):
            return
        tab = getattr(self, "Activos", None)
        if isinstance(tab, QWidget) and not tab.isVisible():
            self._inventory_theme_pending = True
            return
        self._inventory_theme_pending = False

        agg_rows = self.inventory_aggregate_model.rowCount()
        lot_rows = self.inventory_lot_model.rowCount()
        with app_perf_span(
            "desktop.theme.inventory.handler.total",
            theme=theme.name,
            agg_rows=agg_rows,
            lot_rows=lot_rows,
        ):
            with theme_perf_span(
                "inventory.theme_changed.total", agg_rows=agg_rows, lot_rows=lot_rows
            ):
                with app_perf_span("desktop.theme.inventory.handler.load_qss", theme=theme.name):
                    with theme_perf_span("inventory.theme_changed.load_qss"):
                        template = getattr(self, "_inventory_qss_template", None)
                        if template is None:
                            qss_path = get_resource("gui/tabs/inventory_tab.qss")
                            with open(qss_path, "r") as f:
                                template = f.read()
                            self._inventory_qss_template = template

                colors = theme.colors
                radius_lg = theme.radius.lg
                radius_md = theme.radius.md

                with app_perf_span(
                    "desktop.theme.inventory.handler.build_replacements", theme=theme.name
                ):
                    replacements = {
                        "toggle_top": adjust_lightness(
                            colors.surface_alt, 0.08 if not theme.is_dark else 0.06
                        ),
                        "toggle_bottom": adjust_lightness(
                            colors.surface_alt, -0.03 if not theme.is_dark else -0.05
                        ),
                        "toggle_border": adjust_lightness(
                            colors.border_subtle, -0.025 if not theme.is_dark else -0.015
                        ),
                        "toggle_border_line": adjust_lightness(colors.border_subtle, -0.02),
                        "accent_border": adjust_lightness(
                            colors.accent, -0.12 if not theme.is_dark else -0.05
                        ),
                        "action_edit_bg": adjust_lightness(
                            colors.accent, 0.14 if not theme.is_dark else -0.04
                        ),
                        "action_edit_hover_bg": adjust_lightness(
                            colors.accent, 0.24 if not theme.is_dark else 0.04
                        ),
                        "action_edit_pressed_bg": adjust_lightness(
                            colors.accent, 0.08 if not theme.is_dark else -0.12
                        ),
                        "action_adjust_bg": adjust_lightness(
                            colors.info, 0.14 if not theme.is_dark else -0.04
                        ),
                        "action_adjust_hover_bg": adjust_lightness(
                            colors.info, 0.24 if not theme.is_dark else 0.04
                        ),
                        "action_adjust_pressed_bg": adjust_lightness(
                            colors.info, 0.08 if not theme.is_dark else -0.12
                        ),
                        "action_button_fg": colors.text_on_accent,
                        "accent_soft": colors.accent_soft,
                        "accent_pressed": colors.accent_pressed,
                        "accent": colors.accent,
                        "text_on_accent": colors.text_on_accent,
                        "accent_hover": colors.accent_hover,
                        "filters_top": adjust_lightness(
                            colors.surface_alt, 0.07 if not theme.is_dark else 0.05
                        ),
                        "filters_bottom": adjust_lightness(
                            colors.surface_alt, -0.035 if not theme.is_dark else -0.05
                        ),
                        "filters_border": adjust_lightness(
                            colors.border_subtle, -0.02 if not theme.is_dark else -0.012
                        ),
                        "inventory_chevron_icon": get_resource(
                            "assets/icons/chevron_down_light.svg"
                            if theme.is_dark
                            else "assets/icons/chevron_down_dark.svg"
                        ),
                        "input_bg": adjust_lightness(
                            colors.surface, 0.012 if not theme.is_dark else -0.01
                        ),
                        "action_border": adjust_lightness(colors.border_subtle, -0.02),
                        "accent_soft_pressed": adjust_lightness(colors.accent_soft, -0.05),
                        "table_bg": adjust_lightness(
                            colors.surface, 0.018 if not theme.is_dark else 0.01
                        ),
                        "table_border": adjust_lightness(
                            colors.border_subtle, -0.03 if not theme.is_dark else -0.01
                        ),
                        "header_bg": adjust_lightness(
                            colors.surface, 0.055 if not theme.is_dark else 0.04
                        ),
                        "alternate": adjust_lightness(
                            colors.surface_alt, 0.02 if not theme.is_dark else 0.015
                        ),
                        "gridline": adjust_lightness(
                            colors.border_subtle, -0.07 if not theme.is_dark else -0.025
                        ),
                        "row_border": adjust_lightness(colors.border_strong, 0),
                        "text_secondary": colors.text_secondary,
                        "text_primary": colors.text_primary,
                        "text_muted": colors.text_muted,
                        "radius_lg": radius_lg,
                        "radius_md": radius_md,
                        "typography_weight_medium": theme.typography.weight_medium,
                        "pill_outer_top": adjust_lightness(
                            colors.surface_alt, 0.10 if not theme.is_dark else 0.08
                        ),
                        "pill_outer_bottom": adjust_lightness(
                            colors.surface_alt, -0.02 if not theme.is_dark else -0.04
                        ),
                        "pill_outer_border": adjust_lightness(
                            colors.border_subtle, 0.02 if not theme.is_dark else 0.01
                        ),
                        "pill_inner_top": adjust_lightness(
                            colors.surface, 0.12 if not theme.is_dark else 0.10
                        ),
                        "pill_inner_bottom": adjust_lightness(
                            colors.surface, 0.05 if not theme.is_dark else 0.05
                        ),
                        "pill_inner_border": adjust_lightness(colors.border_strong, 0),
                        "pill_sku_bg": (
                            "rgba(0, 0, 0, 0.25)" if theme.is_dark else "rgba(0, 0, 0, 0.06)"
                        ),
                        "pill_sku_border": adjust_lightness(colors.accent, 0),
                        "pill_sku_text": (
                            adjust_lightness(colors.accent, 0.1)
                            if theme.is_dark
                            else adjust_lightness(colors.accent, 0)
                        ),
                    }

                with app_perf_span("desktop.theme.inventory.handler.header_icon", theme=theme.name):
                    template = getattr(self, "_inventory_qss_template", None)
                    icon_label = getattr(self, "_inventory_movimiento_icon_label", None)
                    if icon_label is not None:
                        icon = build_colored_svg_icon(
                            "assets/icons/shield-checkmark-outline.svg",
                            colors.accent,
                            QSize(20, 20),
                        )
                        if icon:
                            icon_label.setPixmap(icon.pixmap(20, 20))
                    self._update_inventory_empty_state_icon(theme)

                with app_perf_span("desktop.theme.inventory.handler.render_qss", theme=theme.name):
                    with theme_perf_span("inventory.theme_changed.render_qss"):
                        stylesheet_cache = getattr(self, "_inventory_qss_render_cache", None)
                        if stylesheet_cache is None:
                            stylesheet_cache = {}
                            self._inventory_qss_render_cache = stylesheet_cache
                        stylesheets = stylesheet_cache.get(theme.name)
                        if stylesheets is None:
                            template_sections = getattr(
                                self, "_inventory_qss_template_sections", None
                            )
                            if template_sections is None:
                                if not isinstance(template, str):
                                    return
                                template_sections = self._split_inventory_qss_template(template)
                                self._inventory_qss_template_sections = template_sections
                            stylesheets = {}
                            for section_name, section_template in template_sections.items():
                                rendered = section_template
                                for key, value in replacements.items():
                                    rendered = rendered.replace(f"{{{key}}}", str(value))
                                stylesheets[section_name] = rendered
                            stylesheet_cache[theme.name] = stylesheets

                with app_perf_span(
                    "desktop.theme.inventory.handler.apply_stylesheet", theme=theme.name
                ):
                    with theme_perf_span("inventory.theme_changed.apply_stylesheet"):
                        self._apply_inventory_theme_stylesheets(stylesheets)

                with app_perf_span(
                    "desktop.theme.inventory.handler.apply_shadow", theme=theme.name
                ):
                    with theme_perf_span("inventory.theme_changed.apply_shadow"):
                        apply_shadow(
                            self.inventory_card, base_color=colors.border_strong, theme=theme
                        )

                with app_perf_span(
                    "desktop.theme.inventory.handler.detail_action_icons", theme=theme.name
                ):
                    with theme_perf_span("inventory.theme_changed.detail_action_icons"):
                        self._update_inventory_detail_action_icons()

                for table_name in ("table_aggregate", "table_lots"):
                    table = getattr(self.inventory_tables, table_name, None)
                    if isinstance(table, QTableView):
                        update_focus_frame_item_delegate_theme(table, theme)

                for modal_name in (
                    "_inventory_movimiento_lot_selection",
                    "_inventory_edit_selection_modal",
                    "_inventory_adjust_selection_modal",
                ):
                    modal = getattr(self, modal_name, None)
                    if isinstance(modal, LotSelectionModal):
                        modal.apply_theme(theme)

                with app_perf_span(
                    "desktop.theme.inventory.handler.scan_button_icon", theme=theme.name
                ):
                    scan_btn = getattr(self, "_inventory_movimiento_scan_button", None)
                    if scan_btn is not None:
                        icon_color = colors.text_on_accent
                        barcode_icon = build_colored_svg_icon(
                            "assets/icons/barcode-outline.svg", icon_color, QSize(32, 32)
                        )
                        scan_btn.setIcon(barcode_icon)
                        scan_btn.setIconSize(QSize(32, 32))

                self._apply_inventory_movimiento_theme_overrides(theme, replacements)

    def _split_inventory_qss_template(self, template: str) -> dict[str, str]:
        tables_marker = "#inventoryAggregateTable, #inventoryLotsTable {"
        edit_marker = "/* Edit Lot Modal */"
        lot_selection_marker = "LOT SELECTION MODAL"
        tables_start = template.find(tables_marker)
        edit_start = template.find(edit_marker)
        lot_selection_mid = template.find(lot_selection_marker)
        if tables_start < 0 or edit_start < 0 or lot_selection_mid < 0:
            return {
                "controls": template,
                "tables": template,
                "edit_adjust": template,
                "lot_selection": template,
            }
        lot_selection_start = template.rfind("/*", 0, lot_selection_mid)
        if lot_selection_start < 0:
            lot_selection_start = lot_selection_mid
        return {
            "controls": template[:tables_start].strip(),
            "tables": template[tables_start:edit_start].strip(),
            "edit_adjust": template[edit_start:lot_selection_start].strip(),
            "lot_selection": template[lot_selection_start:].strip(),
        }

    def _apply_inventory_theme_stylesheets(self, stylesheets: dict[str, str]) -> None:
        self._inventory_active_stylesheets = stylesheets
        self._inventory_table_stylesheet_cache = {}
        controls_stylesheet = stylesheets.get("controls", "")
        with app_perf_span("desktop.theme.inventory.handler.apply_stylesheet.controls"):
            for widget in (
                getattr(self, "inventory_view_toggle", None),
                getattr(self, "inventory_filters", None),
                getattr(self, "inventory_detail_card", None),
            ):
                if isinstance(widget, QWidget):
                    widget.setStyleSheet(controls_stylesheet)

        with app_perf_span("desktop.theme.inventory.handler.apply_stylesheet.tables"):
            self._apply_inventory_table_stylesheet()

        edit_adjust_stylesheet = stylesheets.get("edit_adjust", "")
        for widget in (
            getattr(self, "_inventory_edit_card", None),
            getattr(self, "_inventory_adjust_card", None),
        ):
            if isinstance(widget, QWidget) and widget.isVisible():
                widget.setStyleSheet(edit_adjust_stylesheet)

        lot_selection_stylesheet = stylesheets.get("lot_selection", "")
        current_theme = cast("MainWidget", self).theme_manager.theme
        for widget in (
            getattr(self, "_inventory_movimiento_lot_selection", None),
            getattr(self, "_inventory_edit_selection_modal", None),
            getattr(self, "_inventory_adjust_selection_modal", None),
        ):
            if isinstance(widget, QWidget):
                widget.setStyleSheet(lot_selection_stylesheet)
                if hasattr(widget, "apply_theme"):
                    try:
                        widget.apply_theme(current_theme)
                    except Exception:
                        pass

    def _apply_inventory_cached_stylesheet(
        self, widget: QWidget | None, section: str = "lot_selection"
    ) -> None:
        if widget is None:
            return
        stylesheets = getattr(self, "_inventory_active_stylesheets", None)
        if not isinstance(stylesheets, dict):
            return
        stylesheet = stylesheets.get(section)
        if isinstance(stylesheet, str) and stylesheet:
            widget.setStyleSheet(stylesheet)
        if section == "lot_selection" and hasattr(widget, "apply_theme"):
            try:
                current_theme = cast("MainWidget", self).theme_manager.theme
                widget.apply_theme(current_theme)
            except Exception:
                pass

    def _apply_inventory_movimiento_theme_overrides(
        self, theme: ThemeDefinition, replacements: Mapping[str, object]
    ) -> None:
        colors = theme.colors
        primary_label_color = colors.text_primary
        muted_label_color = colors.text_muted
        error_label_color = colors.danger

        def _set_label_style(
            label: QLabel | None,
            color: str,
            *,
            font_weight: str | None = None,
        ) -> None:
            if not isinstance(label, QLabel):
                return
            style_bits = [f"color: {color};"]
            if font_weight:
                style_bits.append(f"font-weight: {font_weight};")
            label.setStyleSheet(" ".join(style_bits))

        for name in (
            "_inventory_movimiento_scan_message",
            "_inventory_movimiento_name_label",
            "_inventory_movimiento_sku_label",
            "_inventory_movimiento_lot_label",
            "_inventory_movimiento_location_label",
            "_inventory_movimiento_type_label",
            "_inventory_movimiento_salida_available_label",
            "_inventory_movimiento_transfer_available_label",
            "_inventory_movimiento_ajuste_current_qty_label",
        ):
            _set_label_style(getattr(self, name, None), primary_label_color)

        for name in (
            "_inventory_movimiento_transfer_origin_label",
            "_inventory_movimiento_ajuste_origin_label",
        ):
            _set_label_style(getattr(self, name, None), muted_label_color)

        for name in (
            "_inventory_movimiento_error_label",
            "_inventory_movimiento_salida_reason_error_label",
            "_inventory_movimiento_transfer_reason_error_label",
        ):
            _set_label_style(getattr(self, name, None), error_label_color, font_weight="500")

        excluded_labels = {
            getattr(self, "_inventory_movimiento_transfer_origin_label", None),
            getattr(self, "_inventory_movimiento_ajuste_origin_label", None),
            getattr(self, "_inventory_movimiento_error_label", None),
            getattr(self, "_inventory_movimiento_salida_reason_error_label", None),
            getattr(self, "_inventory_movimiento_transfer_reason_error_label", None),
        }
        for container_name in (
            "_inventory_movimiento_ingreso_container",
            "_inventory_movimiento_salida_container",
            "_inventory_movimiento_transferencia_container",
            "_inventory_movimiento_ajuste_container",
        ):
            container = getattr(self, container_name, None)
            if not isinstance(container, QWidget):
                continue
            for label in container.findChildren(QLabel):
                if label in excluded_labels:
                    continue
                current_style = label.styleSheet().strip()
                if "#EF4444" in current_style or "#F87171" in current_style:
                    continue
                if "font-weight: 500" in current_style:
                    _set_label_style(label, primary_label_color, font_weight="500")
                else:
                    _set_label_style(label, primary_label_color)

        field_bg = str(replacements["input_bg"])
        field_border = adjust_lightness(
            colors.border_subtle, -0.02 if not theme.is_dark else -0.015
        )
        for name in (
            "_inventory_movimiento_step1_code_input",
            "_inventory_movimiento_code_input",
            "_inventory_movimiento_ingreso_lot_input",
            "_inventory_movimiento_location_input",
            "_inventory_movimiento_step2_lot_input",
            "_inventory_movimiento_reason_input",
            "_inventory_movimiento_salida_reason_input",
            "_inventory_movimiento_transfer_reason_input",
            "_inventory_movimiento_ajuste_reason_input",
        ):
            field = getattr(self, name, None)
            if not isinstance(field, FloatingLabelLineEdit):
                continue
            field.set_theme_colors(field_bg, field_border, colors.accent)
            palette = field.palette()
            palette.setColor(QPalette.ColorRole.Base, QColor(field_bg))
            palette.setColor(QPalette.ColorRole.Window, QColor(field_bg))
            palette.setColor(QPalette.ColorRole.Text, QColor(colors.text_primary))
            palette.setColor(QPalette.ColorRole.WindowText, QColor(colors.text_primary))
            palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors.text_secondary))
            palette.setColor(QPalette.ColorRole.Highlight, QColor(colors.accent))
            palette.setColor(QPalette.ColorRole.HighlightedText, QColor(colors.text_on_accent))
            field.setPalette(palette)
            field.line.setPalette(palette)
            field._apply_label_color()

        combo_bg = str(replacements["input_bg"])
        combo_border = field_border
        chevron_icon = str(replacements["inventory_chevron_icon"])
        for name in (
            "_inventory_movimiento_type_combo",
            "_inventory_movimiento_ingreso_location_combo",
            "_inventory_movimiento_transfer_dest_combo",
            "_inventory_movimiento_ajuste_dest_combo",
        ):
            combo = getattr(self, name, None)
            if combo is not None and hasattr(combo, "set_theme_colors"):
                combo.set_theme_colors(
                    combo_bg,
                    combo_border,
                    colors.accent,
                    popup_bg=combo_bg,
                    text_primary=colors.text_primary,
                    text_secondary=colors.text_secondary,
                    accent_soft=colors.accent_soft,
                    chevron_icon=chevron_icon,
                )

        for button_name in ("_inventory_movimiento_no_expiry_btn", "_inventory_edit_no_expiry_btn"):
            no_expiry_btn = getattr(self, button_name, None)
            if not isinstance(no_expiry_btn, QPushButton):
                continue
            hover_bg = adjust_lightness(colors.surface_alt, 0.04 if not theme.is_dark else 0.02)
            hover_border = adjust_lightness(
                colors.border_subtle, -0.03 if not theme.is_dark else -0.015
            )
            no_expiry_btn.setStyleSheet(
                f"""
                QPushButton#noExpiryBtn {{
                    background-color: transparent;
                    color: {colors.text_secondary};
                    border: 1px solid {colors.accent};
                    border-radius: 6px;
                    font-weight: 500;
                    padding: 4px 8px;
                }}
                QPushButton#noExpiryBtn:hover {{
                    background-color: {hover_bg};
                    border-color: {hover_border};
                    color: {colors.text_primary};
                }}
                QPushButton#noExpiryBtn:checked {{
                    background-color: {colors.accent};
                    color: {colors.text_on_accent};
                    border-color: {colors.accent};
                }}
                """
            )

    def _inventory_table_stylesheet_for(self, table_name: str) -> str:
        cache = getattr(self, "_inventory_table_stylesheet_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self._inventory_table_stylesheet_cache = cache
        cached = cache.get(table_name)
        if isinstance(cached, str):
            return cached

        stylesheets = getattr(self, "_inventory_active_stylesheets", None)
        if not isinstance(stylesheets, dict):
            return ""
        tables_stylesheet = stylesheets.get("tables", "")
        if not isinstance(tables_stylesheet, str) or not tables_stylesheet:
            return ""

        scoped_stylesheet = tables_stylesheet
        replacements = {
            "#inventoryAggregateTable, #inventoryLotsTable {": f"#{table_name} {{",
            "#inventoryAggregateTable QHeaderView::section, #inventoryLotsTable QHeaderView::section {": (
                f"#{table_name} QHeaderView::section {{"
            ),
            "#inventoryAggregateTable::item, #inventoryLotsTable::item {": (
                f"#{table_name}::item {{"
            ),
        }
        for source, target in replacements.items():
            scoped_stylesheet = scoped_stylesheet.replace(source, target)
        cache[table_name] = scoped_stylesheet
        return scoped_stylesheet

    def _apply_inventory_table_stylesheet(self) -> None:
        stylesheets = getattr(self, "_inventory_active_stylesheets", None)
        if isinstance(stylesheets, dict):
            tables_stylesheet = stylesheets.get("tables", "")
            stack = getattr(self, "inventory_tables_stack", None)
            if isinstance(stack, QWidget):
                stack.setStyleSheet(tables_stylesheet if isinstance(tables_stylesheet, str) else "")
        current_table = self._current_inventory_table()
        if isinstance(current_table, QWidget):
            tables_stylesheet = self._inventory_table_stylesheet_for(current_table.objectName())
            if tables_stylesheet:
                current_table.setStyleSheet(tables_stylesheet)

    def _apply_inventory_column_sizes(self) -> None:
        """Configure elastic column resize modes for both inventory tables.

        Column 0 (Producto) gets Stretch so it absorbs remaining width.
        Specific widths and modes for better readability.
        """
        agg_table = getattr(self.inventory_tables, "table_aggregate", None)
        if agg_table is not None:
            header = agg_table.horizontalHeader()
            col_count = header.count()
            for col in range(col_count):
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            if col_count > 0:
                header.resizeSection(0, 360)
            if col_count > 1:
                header.resizeSection(1, 180)
            if col_count > 2:
                header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            if col_count > 3:
                header.resizeSection(3, 150)
            if col_count > 4:
                header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        lot_table = getattr(self.inventory_tables, "table_lots", None)
        if lot_table is not None:
            header = lot_table.horizontalHeader()
            col_count = header.count()
            for col in range(col_count):
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            if col_count > 0:
                header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            if col_count > 1:
                header.resizeSection(1, 120)
            if col_count > 2:
                header.resizeSection(2, 240)
            if col_count > 3:
                header.resizeSection(3, 110)
            if col_count > 4:
                header.resizeSection(4, 150)
            if col_count > 5:
                header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

    @staticmethod
    def _inventory_lot_sort_field_for_section(section: int) -> str | None:
        return {
            0: "name",
            1: "batch_code",
            2: "location_name",
            3: "quantity",
            4: "expiration_date",
        }.get(section)

    @staticmethod
    def _inventory_status_sort_rank(status: str) -> int:
        order = {
            "OK": 0,
            ALERT_EXPIRING: 1,
            ALERT_STOCKOUT_RISK: 2,
            ALERT_EXPIRATION_RISK: 3,
            ALERT_CRITICAL: 4,
        }
        return order.get(status, 0)

    def _update_inventory_sort_indicators(self) -> None:
        lot_table = getattr(self.inventory_tables, "table_lots", None)
        if isinstance(lot_table, QTableView):
            lot_header = lot_table.horizontalHeader()
            if self._inventory_lot_sort_section < 0 or self._inventory_lot_order_by is None:
                lot_header.setSortIndicatorShown(False)
            else:
                lot_header.setSortIndicatorShown(True)
                lot_header.setSortIndicator(
                    self._inventory_lot_sort_section,
                    self._inventory_lot_sort_order,
                )

        aggregate_table = getattr(self.inventory_tables, "table_aggregate", None)
        if isinstance(aggregate_table, QTableView):
            aggregate_header = aggregate_table.horizontalHeader()
            if self._inventory_aggregate_sort_section < 0:
                aggregate_header.setSortIndicatorShown(False)
            else:
                aggregate_header.setSortIndicatorShown(True)
                aggregate_header.setSortIndicator(
                    self._inventory_aggregate_sort_section,
                    self._inventory_aggregate_sort_order,
                )

    @Slot(int)
    def _on_inventory_lot_header_section_clicked(self, section: int) -> None:
        field = self._inventory_lot_sort_field_for_section(section)
        if field is None:
            return
        self._inventory_lot_sort_section, self._inventory_lot_sort_order = _next_header_sort_order(
            section,
            self._inventory_lot_sort_section,
            self._inventory_lot_sort_order,
        )
        descending = self._inventory_lot_sort_order == Qt.SortOrder.DescendingOrder
        self._inventory_lot_order_by = f"-{field}" if descending else field
        self._inventory_visual_page = 1
        self._update_inventory_sort_indicators()
        self._fetch_inventory_page(reset_page=True)

    @Slot(int)
    def _on_inventory_aggregate_header_section_clicked(self, section: int) -> None:
        if section < 0 or section >= len(InventoryAggregateModel.HEADERS):
            return
        self._inventory_aggregate_sort_section, self._inventory_aggregate_sort_order = (
            _next_header_sort_order(
                section,
                self._inventory_aggregate_sort_section,
                self._inventory_aggregate_sort_order,
            )
        )
        self._inventory_visual_page = 1
        self._update_inventory_sort_indicators()
        self._refresh_inventory_views()

    def _current_inventory_table(self) -> QTableView | None:
        if self._inventory_view_mode == "lots":
            table = getattr(self.inventory_tables, "table_lots", None)
        else:
            table = getattr(self.inventory_tables, "table_aggregate", None)
        return table if isinstance(table, QTableView) else None

    def _install_inventory_page_resize_filters(self) -> None:
        for table in (
            getattr(self.inventory_tables, "table_aggregate", None),
            getattr(self.inventory_tables, "table_lots", None),
        ):
            if not isinstance(table, QTableView):
                continue
            key = id(table)
            if key in self._inventory_page_resize_filters:
                continue
            viewport = table.viewport()
            resize_filter = _InventoryPageSizeResizeFilter(self, viewport)
            viewport.installEventFilter(resize_filter)
            self._inventory_page_resize_filters[key] = resize_filter

    def _calculate_inventory_page_size(self) -> int:
        table = self._current_inventory_table()
        if table is None:
            return max(1, self._inventory_visual_page_size)
        header = table.verticalHeader()
        row_height = header.defaultSectionSize() if header is not None else 40
        if row_height <= 0:
            row_height = 40
        viewport = table.viewport()
        height = viewport.height()
        if height <= 0:
            return self._estimate_inventory_page_size(row_height)
        return max(1, height // row_height)

    def _estimate_inventory_page_size(self, row_height: int) -> int:
        host = cast("MainWidget", self)
        host_height_candidates: list[int] = []
        if hasattr(host, "height"):
            try:
                host_height_candidates.append(int(host.height()))
            except Exception:
                pass
        if hasattr(host, "size"):
            try:
                host_height_candidates.append(int(host.size().height()))
            except Exception:
                pass
        if hasattr(host, "minimumHeight"):
            try:
                host_height_candidates.append(int(host.minimumHeight()))
            except Exception:
                pass
        host_height = max([value for value in host_height_candidates if value > 0] or [950])
        if host_height <= 0:
            return max(1, self._inventory_visual_page_size)
        estimated_table_height = int(host_height * 0.68)
        return max(1, estimated_table_height // max(1, row_height))

    def _bootstrap_inventory_page_size(self) -> None:
        self._inventory_visual_page_size = max(1, self._calculate_inventory_page_size())

    def _inventory_base_rows_for_view(self, mode: str | None = None) -> List[InventoryItemData]:
        target_mode = mode or self._inventory_view_mode
        if target_mode == "aggregate":
            return list(getattr(self, "_inventory_aggregate_rows_all", []))
        return list(getattr(self, "_inventory_lot_rows_all", []))

    def _reuse_inventory_rows_for_resized_first_page(self, new_size: int) -> bool:
        if self._inventory_view_mode == "aggregate":
            return False
        if self._inventory_visual_page != 1:
            return False
        loaded_rows = list(getattr(self, "_inventory_loaded_page_rows", []))
        if new_size > len(loaded_rows):
            return False
        self._inventory_lot_rows_all = loaded_rows[:new_size]
        self._apply_inventory_filters_inventory()
        return True

    def _sync_inventory_page_size_from_viewport(self) -> None:
        old_page_size = self._inventory_visual_page_size
        new_size = self._calculate_inventory_page_size()
        if new_size == old_page_size:
            return
        self._inventory_visual_page_size = new_size
        total_pages = self._inventory_total_pages()
        self._inventory_visual_page = min(max(1, self._inventory_visual_page), total_pages)
        if self._inventory_view_mode == "aggregate":
            self._refresh_inventory_views()
            return
        if self._reuse_inventory_rows_for_resized_first_page(new_size):
            return
        self._fetch_inventory_page()

    def _on_inventory_table_resized(self) -> None:
        if getattr(self, "_inventory_page_navigation_loading", False):
            return
        timer = getattr(self, "_inventory_resize_timer", None)
        if timer is not None:
            timer.start()

    @Slot()
    def _on_inventory_resize_debounced(self) -> None:
        if getattr(self, "_inventory_page_navigation_loading", False):
            return
        old_page_size = self._inventory_visual_page_size
        new_size = self._calculate_inventory_page_size()
        if new_size == old_page_size:
            return
        self._sync_inventory_page_size_from_viewport()

    def _inventory_total_pages(self) -> int:
        total = self._inventory_total_count
        if total <= 0:
            return 1
        return max(1, math.ceil(total / self._inventory_visual_page_size))

    def _consume_pending_inventory_resize_for_navigation(self, target_page: int) -> int:
        timer = getattr(self, "_inventory_resize_timer", None)
        if timer is None or not timer.isActive():
            return target_page
        timer.stop()
        old_page_size = self._inventory_visual_page_size
        new_size = self._calculate_inventory_page_size()
        if new_size == old_page_size:
            return target_page
        self._inventory_visual_page_size = new_size
        total_pages = self._inventory_total_pages()
        self._inventory_visual_page = min(max(1, self._inventory_visual_page), total_pages)
        return min(max(1, target_page), total_pages)

    @Slot(object)  # type: ignore[arg-type]
    def _on_inventory_page_changed(self, page: int) -> None:
        target_page = self._consume_pending_inventory_resize_for_navigation(page + 1)
        asyncio.create_task(self._change_inventory_page_to(target_page))

    async def _change_inventory_page_to(self, target_page: int) -> None:
        if target_page < 1:
            return
        if self._inventory_page_navigation_loading:
            self._inventory_pending_page = target_page
            return
        self._inventory_page_navigation_loading = True
        try:
            total_pages = self._inventory_total_pages()
            self._inventory_visual_page = min(max(1, target_page), total_pages)
            self._fetch_inventory_page()
        finally:
            self._inventory_page_navigation_loading = False
            pending = self._inventory_pending_page
            self._inventory_pending_page = None
            if pending is not None and pending != self._inventory_visual_page:
                asyncio.create_task(self._change_inventory_page_to(pending))

    def _update_inventory_detail_action_icons(self) -> None:
        parent = cast("MainWidget", self)
        theme = parent.theme_manager.theme
        colors = theme.colors
        text_fg = colors.text_primary
        dpr = max(1.0, float(parent.devicePixelRatioF()))
        icon_specs = {
            "inventory_detail_edit_action": "assets/icons/create.svg",
            "inventory_detail_adjust_action": "assets/icons/build-outline.svg",
        }
        for attr_name, asset in icon_specs.items():
            button = getattr(self, attr_name, None)
            if not isinstance(button, Button):
                continue
            icon = build_colored_svg_icon(asset, text_fg, QSize(16, 16), device_pixel_ratio=dpr)
            if icon is not None:
                button.setIcon(icon)
                button.setIconSize(QSize(16, 16))

    def _dispose_inventory_page_query(self) -> None:
        parent = cast("MainWidget", self)
        query = getattr(self, "_inventory_page_query", None)
        if query is not None:
            try:
                query.dispose()
            except Exception:
                pass
            try:
                if hasattr(parent, "queries") and query in parent.queries:
                    parent.queries.remove(query)
            except Exception:
                pass
            if getattr(parent, "_inventory_query", None) is query:
                parent._inventory_query = None
        self._inventory_page_query = None
        if getattr(parent, "_inventory_query", None) is not None:
            parent._inventory_query = None

    def _cancel_inventory_aggregate_task(self) -> None:
        task = getattr(self, "_inventory_aggregate_task", None)
        if task is not None and not task.done():
            task.cancel()
        self._inventory_aggregate_task = None

    async def _load_inventory_aggregate_rows(
        self,
        request_id: int,
        *,
        search: str | None,
        alert_filter: str | None,
        alert_scope: str,
    ) -> None:
        try:
            repo = get_supply_repository()
            next_token: str | None = None
            rows: list[InventoryItemData] = []
            while True:
                page_data = await repo.list_inventory_page(
                    location_id=None,
                    include_zero=True,
                    family_id=None,
                    alert_filter=alert_filter,
                    alert_scope=alert_scope,
                    order_by=None,
                    page=0,
                    next_token=next_token,
                    page_size=_INVENTORY_AGGREGATE_REMOTE_BATCH_SIZE,
                    search=search,
                )
                rows.extend(page_data.results)
                next_token = page_data.next_token
                if not next_token:
                    break
            if request_id != self._inventory_aggregate_request_id:
                return
            self._inventory_search_perf.mark_apply_started(
                stage="aggregate_query_updated",
                mode="aggregate",
            )
            self._inventory_page_loading = False
            self._inventory_loaded_once = True
            self.update_inventory_rows(rows, append=False, source="aggregate")
            self._inventory_search_perf.finish(
                result="success",
                rows=len(rows),
                total=len(rows),
                mode="aggregate",
            )
        except asyncio.CancelledError:
            return
        except Exception as error:  # noqa: BLE001
            if request_id != self._inventory_aggregate_request_id:
                return
            self._inventory_search_perf.mark_apply_started(
                stage="aggregate_query_failed",
                mode="aggregate",
            )
            self._inventory_page_loading = False
            self._inventory_aggregate_signature = None
            self._update_inventory_empty_state()
            if not isinstance(error, ServiceHTTP) or error.status_code != 401:
                parent = cast("MainWidget", self)
                show_snack_label(parent, f"⚠️ Error al cargar inventario: {error}", "error")
            self._inventory_search_perf.finish(
                result="error",
                error=type(error).__name__,
                mode="aggregate",
            )
            self._update_inventory_pagination_controls()
        finally:
            if request_id == self._inventory_aggregate_request_id:
                self._inventory_aggregate_task = None

    def _fetch_inventory_aggregate_rows(
        self,
        *,
        reset_page: bool = False,
        force: bool = False,
    ) -> None:
        if reset_page:
            self._inventory_visual_page = 1
        search = self._inventory_search_term.strip() or None
        alert_filter = getattr(self, "_inventory_alert_filter", "all")
        alert_scope = getattr(self, "_inventory_alert_scope", "location")
        query_alert_filter = alert_filter if alert_filter != "all" else None
        signature = (search, query_alert_filter, alert_scope)
        if signature == self._inventory_aggregate_signature and not force:
            self._refresh_inventory_views()
            return
        self._inventory_aggregate_signature = signature
        self._inventory_page_signature = None
        self._inventory_page_loading = True
        self._update_inventory_empty_state()
        self._dispose_inventory_page_query()
        self._cancel_inventory_aggregate_task()
        self._inventory_aggregate_request_id += 1
        request_id = self._inventory_aggregate_request_id
        self._inventory_search_perf.mark_request_started(
            source="remote",
            mode="aggregate",
            search=search or "",
            alert_filter=query_alert_filter or "all",
            alert_scope=alert_scope,
            page_size=_INVENTORY_AGGREGATE_REMOTE_BATCH_SIZE,
        )
        self._inventory_aggregate_task = asyncio.create_task(
            self._load_inventory_aggregate_rows(
                request_id,
                search=search,
                alert_filter=query_alert_filter,
                alert_scope=alert_scope,
            )
        )

    def _fetch_inventory_page(self, *, reset_page: bool = False, force: bool = False) -> None:
        if self._inventory_view_mode == "aggregate":
            self._fetch_inventory_aggregate_rows(reset_page=reset_page, force=force)
            return
        self._cancel_inventory_aggregate_task()
        parent = cast("MainWidget", self)
        if reset_page:
            self._inventory_visual_page = 1
        page_size = max(1, self._inventory_visual_page_size)
        search = self._inventory_search_term.strip() or None
        alert_filter = getattr(self, "_inventory_alert_filter", "all")
        alert_scope = getattr(self, "_inventory_alert_scope", "location")
        query_alert_filter = alert_filter if alert_filter != "all" else None
        order_by = getattr(self, "_inventory_lot_order_by", None)
        location_id = (
            self._inventory_lot_focus_location_id if self._inventory_view_mode == "lots" else None
        )
        signature = (
            self._inventory_visual_page,
            page_size,
            search,
            query_alert_filter,
            alert_scope,
            order_by,
            location_id,
        )
        if signature == self._inventory_page_signature and not force:
            current_query = getattr(self, "_inventory_page_query", None)
            if not (current_query is None or getattr(current_query, "error", None) is not None):
                return
        self._inventory_page_signature = signature
        self._inventory_page_loading = True
        self._update_inventory_empty_state()
        self._dispose_inventory_page_query()
        self._inventory_search_perf.mark_request_started(
            source="remote",
            mode=self._inventory_view_mode,
            page=self._inventory_visual_page,
            page_size=page_size,
            search=search or "",
            alert_filter=query_alert_filter or "all",
            alert_scope=alert_scope,
        )
        query = use_inventory_page_query(
            location_id=location_id,
            include_zero=True,
            alert_filter=query_alert_filter,
            alert_scope=alert_scope,
            page=self._inventory_visual_page - 1,
            page_size=page_size,
            search=search,
            order_by=order_by,
        )
        self._inventory_page_query = query
        self._inventory_page_request_id += 1
        request_id = self._inventory_page_request_id
        parent._inventory_query = query
        if hasattr(parent, "queries"):
            parent.queries.append(query)

        def _is_active_request() -> bool:
            return (
                request_id == self._inventory_page_request_id
                and self._inventory_page_query is query
            )

        def _on_update(data: object | None) -> None:
            if not _is_active_request():
                return
            self._inventory_search_perf.mark_apply_started(
                stage="query_updated",
                mode=self._inventory_view_mode,
            )
            self._inventory_page_loading = False
            self._inventory_loaded_once = True
            if data is None:
                self._inventory_loaded_page_rows = []
                self._inventory_total_count = 0
                self.update_inventory_rows([], append=False, source="lots")
                self._update_inventory_pagination_controls()
                self._inventory_search_perf.finish(
                    result="success",
                    rows=0,
                    total=0,
                    mode=self._inventory_view_mode,
                    empty=True,
                )
                return
            page_data = cast(InventoryPageData, data)
            items = parse_inventory_items(page_data.results)
            self._inventory_loaded_page_rows = list(items)
            self._inventory_total_count = (
                page_data.count if isinstance(page_data.count, int) else len(items)
            )
            self.update_inventory_rows(items, append=False, source="lots")
            total_pages = self._inventory_total_pages()
            if self._inventory_visual_page > total_pages:
                self._inventory_visual_page = total_pages
                self._inventory_page_signature = None
                self._fetch_inventory_page()
                return
            self._update_inventory_pagination_controls()
            self._inventory_search_perf.finish(
                result="success",
                rows=len(items),
                total=self._inventory_total_count,
                mode=self._inventory_view_mode,
            )

        def _on_failed(error: Exception) -> None:
            if not _is_active_request():
                return
            self._inventory_search_perf.mark_apply_started(
                stage="query_failed",
                mode=self._inventory_view_mode,
            )
            self._inventory_page_loading = False
            self._update_inventory_empty_state()
            if isinstance(error, ServiceHTTP) and error.status_code == 401:
                self._inventory_search_perf.finish(
                    result="error",
                    error="ServiceHTTP401",
                    mode=self._inventory_view_mode,
                )
                return
            self._inventory_page_signature = None
            show_snack_label(parent, f"⚠️ Error al cargar inventario: {error}", "error")
            self._update_inventory_pagination_controls()
            self._inventory_search_perf.finish(
                result="error",
                error=type(error).__name__,
                mode=self._inventory_view_mode,
            )

        query.updated.connect(_on_update)
        query.failed.connect(_on_failed)

    def _init_inventory_query(self) -> None:
        parent = cast("MainWidget", self)
        parent.record_update_button.clicked.connect(lambda: self._fetch_inventory_page(force=True))
        self._bootstrap_inventory_page_size()
        self._fetch_inventory_page()

    def _open_inventory_aggregate_view(self) -> None:
        self._clear_inventory_lot_focus()
        self._set_inventory_view("aggregate")
        self._fetch_inventory_page(force=True)

    def _open_inventory_lots_view(self) -> None:
        self._clear_inventory_lot_focus()
        self._set_inventory_view("lots")
        self._fetch_inventory_page(force=True)

    def _set_inventory_view(self, mode: str) -> None:
        if mode not in {"aggregate", "lots"}:
            return
        if mode == self._inventory_view_mode:
            if mode == "aggregate":
                self.inventory_view_toggle.view_inventory_button.setChecked(True)
                self.inventory_view_toggle.view_lots_button.setChecked(False)
            else:
                self.inventory_view_toggle.view_inventory_button.setChecked(False)
                self.inventory_view_toggle.view_lots_button.setChecked(True)
            return
        self._inventory_view_mode = mode
        is_aggregate = mode == "aggregate"
        self.inventory_view_toggle.view_inventory_button.setChecked(is_aggregate)
        self.inventory_view_toggle.view_lots_button.setChecked(not is_aggregate)
        self.inventory_tables.table_aggregate.setVisible(is_aggregate)
        self.inventory_tables.table_lots.setVisible(not is_aggregate)
        self._apply_inventory_table_stylesheet()
        self._apply_inventory_filters_inventory()
        self._update_inventory_sort_indicators()
        self._on_inventory_table_resized()

    @Slot(object)  # type: ignore[arg-type]
    def _on_inventory_search_changed(self, _: str) -> None:
        timer = getattr(self, "_inventory_search_timer", None)
        self._inventory_search_perf.on_input_changed(self.inventory_filters.search_input.text())
        if timer is not None:
            timer.stop()
            timer.start()

    @Slot()
    def _on_inventory_search_debounced(self) -> None:
        search_term = self.inventory_filters.search_input.text().strip()
        if search_term == self._inventory_search_term:
            return
        self._inventory_search_perf.on_debounce_fired(search_term)
        self._clear_inventory_lot_focus()
        self._inventory_search_term = search_term
        self._inventory_visual_page = 1
        self._fetch_inventory_page(reset_page=True)

    @Slot()
    def _on_inventory_alert_filter_changed(self) -> None:
        combo = getattr(self.inventory_view_toggle, "alert_filter_combo", None)
        if combo is None:
            return
        selected = combo.currentData()
        next_filter = str(selected or "all")
        if next_filter == self._inventory_alert_filter:
            return
        self._clear_inventory_lot_focus()
        self._inventory_external_supply_filter_ids = None
        self._inventory_alert_filter = next_filter
        self._fetch_inventory_page(reset_page=True, force=True)

    @Slot()
    def _on_inventory_alert_scope_changed(self) -> None:
        combo = getattr(self.inventory_view_toggle, "alert_scope_combo", None)
        if combo is None:
            return
        selected = combo.currentData()
        next_scope = str(selected or "location")
        if next_scope not in {"consolidated", "location"}:
            next_scope = "location"
        next_scope = "location"
        if next_scope == self._inventory_alert_scope:
            return
        self._clear_inventory_lot_focus()
        self._inventory_alert_scope = next_scope
        self._fetch_inventory_page(reset_page=True, force=True)

    def focus_inventory_alert_filter(
        self,
        filter_kind: str,
        *,
        supply_ids: list[int] | None = None,
    ) -> None:
        combo = getattr(self.inventory_view_toggle, "alert_filter_combo", None)
        normalized = (
            filter_kind
            if filter_kind in {"all", "critical", "expiring", "expiration_risk", "stockout_risk"}
            else "all"
        )
        self._inventory_external_supply_filter_ids = (
            {int(supply_id) for supply_id in supply_ids or [] if isinstance(supply_id, int)}
            if normalized == "stockout_risk"
            else None
        )
        self._clear_inventory_lot_focus()
        self._inventory_alert_filter = normalized
        if isinstance(combo, QComboBox):
            idx = combo.findData(normalized)
            combo.blockSignals(True)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)
        self._set_inventory_view("aggregate")
        self._fetch_inventory_page(reset_page=True, force=True)

    def focus_inventory_alert_scope(self, scope: str) -> None:
        normalized = "location"
        self._clear_inventory_lot_focus()
        self._inventory_alert_scope = normalized
        combo = getattr(self.inventory_view_toggle, "alert_scope_combo", None)
        if isinstance(combo, QComboBox):
            idx = combo.findData(normalized)
            combo.blockSignals(True)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)
        self._set_inventory_view("aggregate")
        self._fetch_inventory_page(reset_page=True, force=True)

    def focus_inventory_search(self, search_term: str) -> None:
        search_input = getattr(self.inventory_filters, "search_input", None)
        if search_input is None:
            return
        normalized = (search_term or "").strip()
        self._inventory_search_term = normalized
        search_input.blockSignals(True)
        search_input.setText(normalized)
        search_input.blockSignals(False)
        timer = getattr(self, "_inventory_search_timer", None)
        if timer is not None:
            timer.stop()
        self._inventory_visual_page = 1
        self._fetch_inventory_page(reset_page=True, force=True)

    def _on_inventory_action(self, label: str) -> None:
        host = cast("MainWidget", self)
        show_snack_label(host, f"Acción '{label}' simulada", "info")

    def _parse_date(self, value: str) -> datetime | None:
        """Parse dd-mm-yyyy string to datetime, return None if invalid/empty."""
        if not value or not value.strip():
            return None
        try:
            return datetime.strptime(value.strip(), "%d-%m-%Y")
        except ValueError:
            return None

    def _validate_inventory_ingreso_dates(self) -> bool:
        """Validate date fields and show/hide error labels accordingly.

        Rules:
        - Llegada >= Creación
        - Vencimiento >= Creación AND >= Llegada

        Returns True if all dates are valid.
        """
        mfg_input = getattr(self, "_inventory_ingreso_mfg_input", None)
        arrival_input = getattr(self, "_inventory_ingreso_arrival_input", None)
        expiration_input = getattr(self, "_inventory_ingreso_expiration_input", None)

        mfg_error = getattr(self, "_inventory_ingreso_mfg_error", None)
        arrival_error = getattr(self, "_inventory_ingreso_arrival_error", None)
        expiration_error = getattr(self, "_inventory_ingreso_expiration_error", None)

        # Parse dates
        mfg_date = self._parse_date(mfg_input.value() if mfg_input else "")
        arrival_date = self._parse_date(arrival_input.value() if arrival_input else "")
        expiration_date = self._parse_date(expiration_input.value() if expiration_input else "")

        all_valid = True

        # Reset all error labels
        for err in (mfg_error, arrival_error, expiration_error):
            if err:
                err.hide()

        # Validate Llegada >= Creación
        if mfg_date and arrival_date and arrival_date < mfg_date:
            if arrival_error:
                arrival_error.setText(
                    "* La fecha de llegada debe ser igual o posterior a la fecha de creación"
                )
                arrival_error.show()
            all_valid = False

        # Validate Vencimiento >= Creación
        if mfg_date and expiration_date and expiration_date < mfg_date:
            if expiration_error:
                expiration_error.setText(
                    "* La fecha de vencimiento debe ser igual o posterior a la fecha de creación"
                )
                expiration_error.show()
            all_valid = False

        # Validate Vencimiento >= Llegada
        if arrival_date and expiration_date and expiration_date < arrival_date:
            if expiration_error:
                # Only show this error if the other one isn't already shown
                if not (mfg_date and expiration_date < mfg_date):
                    expiration_error.setText(
                        "* La fecha de vencimiento debe ser igual o posterior a la fecha de llegada"
                    )
                    expiration_error.show()
            all_valid = False

        return all_valid

    def _open_inventory_ingreso_overlay(self) -> None:
        """Deprecated: Redirect to Movimiento overlay."""
        self._open_inventory_movimiento_overlay()

    def _close_inventory_ingreso_overlay(self) -> None:
        """Deprecated: Redirect to Movimiento overlay."""
        self._close_inventory_movimiento_overlay()

    def _update_inventory_ingreso_overlay_geometry(self) -> None:
        """Deprecated: Redirect to Movimiento overlay."""
        self._update_inventory_movimiento_overlay_geometry()

    # _on_inventory_barcode_submitted is legacy for Ingreso tab, redirecting or removing.
    # The new flow is _on_inventory_movimiento_barcode_submitted.
    # Leaving strict stub to satisfy type checker if referenced, or better, alias it?
    # But type checker complains about missing attributes in the method body.
    # So I must replace the body with safe code or deletion.

    def _on_inventory_barcode_submitted(self) -> None:
        self._on_inventory_movimiento_barcode_submitted()

    # _submit_inventory_ingreso is legacy.
    async def _submit_inventory_ingreso(self) -> None:
        # Redirect to movement submit? Or just warn?
        # Since UI buttons are likely connected to this, we should ensure they point to the new method.
        # But the overlay it belongs to is gone?
        pass

    def _on_inventory_movimiento_scan_clicked(self) -> None:
        """Open camera modal to scan barcode and fill the input field."""
        from gui.components.atom import CameraManager

        parent = cast("MainWidget", self)
        modal_manager = CameraManager(parent)

        def _on_barcode_scanned(barcode: str, main_widget: "MainWidget") -> None:
            code_input = getattr(self, "_inventory_movimiento_step1_code_input", None)
            if code_input is not None:
                code_input.set_value(barcode)

        modal_manager.set_callback(_on_barcode_scanned)
        modal_manager.open_modal()

    # ──────────────────────────────────────────────────────────────────────────
    # MOVIMIENTO OVERLAY (Unified Inbound/Outbound)
    # ──────────────────────────────────────────────────────────────────────────

    _inventory_movimiento_overlay: QWidget | None = None
    _inventory_movimiento_backdrop: QWidget | None = None
    _inventory_movimiento_stack: QStackedWidget | None = None
    _inventory_movimiento_card: SectionCard | None = None

    # Inputs & Labels
    _inventory_movimiento_step1_code_input: FloatingLabelLineEdit | None = None
    _inventory_movimiento_error_label: QLabel | None = None
    _inventory_movimiento_name_label: QLabel | None = None
    _inventory_movimiento_sku_label: QLabel | None = None
    _inventory_movimiento_location_input: FloatingLabelLineEdit | None = None
    _inventory_movimiento_step2_lot_input: FloatingLabelLineEdit | None = None
    _inventory_movimiento_quantity_spin: "QuantityPill | None" = None
    _inventory_movimiento_reason_input: FloatingLabelLineEdit | None = None
    _inventory_movimiento_supply: InventoryItemData | None = None
    _inventory_movimiento_scan_message: QLabel | None = None

    # New fields for unified movement
    _inventory_movimiento_type_combo: QComboBox | None = None
    _inventory_movimiento_location_combo: QComboBox | None = None
    _inventory_movimiento_dates_container: QWidget | None = None
    _inventory_movimiento_expiration_input: "CalendarInput | None" = None
    _inventory_movimiento_lot_label: QLabel | None = None
    _inventory_movimiento_location_label: QLabel | None = None
    _inventory_movimiento_selected_location_id: int | None = None
    _inventory_movimiento_selected_lot_code: str = ""
    _inventory_movimiento_pending_transfer_target_location_id: int | None = None
    _inventory_movimiento_pending_suggested_qty: int | None = None
    _inventory_movimiento_pending_suggested_reason: str | None = None

    @staticmethod
    def _ddmmyyyy_to_iso(value: str | None) -> str | None:
        if not value:
            return None
        try:
            dt = datetime.strptime(value, "%d-%m-%Y")
            return dt.date().isoformat()
        except Exception:
            return None

    def _apply_pending_inventory_suggested_qty(self, movement_type: str) -> None:
        suggested_qty = getattr(self, "_inventory_movimiento_pending_suggested_qty", None)
        if suggested_qty is None or suggested_qty <= 0:
            return
        if movement_type == "Ingreso":
            qty_input = getattr(self, "_inventory_movimiento_ingreso_qty", None)
            if qty_input is not None and hasattr(qty_input, "set_value"):
                qty_input.set_value(suggested_qty)
                self._inventory_movimiento_pending_suggested_qty = None
            return
        if movement_type == "Transferencia":
            qty_input = getattr(self, "_inventory_movimiento_transfer_qty", None)
            if qty_input is not None and hasattr(qty_input, "set_value"):
                qty_input.set_value(suggested_qty)
                self._inventory_movimiento_pending_suggested_qty = None

    def _apply_pending_inventory_suggested_reason(self, movement_type: str) -> None:
        suggested_reason = getattr(self, "_inventory_movimiento_pending_suggested_reason", None)
        if not isinstance(suggested_reason, str):
            return
        normalized_reason = suggested_reason.strip()
        if not normalized_reason:
            self._inventory_movimiento_pending_suggested_reason = None
            return
        if movement_type == "Ingreso":
            reason_input = getattr(self, "_inventory_movimiento_reason_input", None)
            if reason_input is not None and hasattr(reason_input, "set_value"):
                reason_input.set_value(normalized_reason)
                self._inventory_movimiento_pending_suggested_reason = None
            return
        if movement_type == "Transferencia":
            reason_input = getattr(self, "_inventory_movimiento_transfer_reason_input", None)
            if reason_input is not None and hasattr(reason_input, "set_value"):
                reason_input.set_value(normalized_reason)
                self._inventory_movimiento_pending_suggested_reason = None

    def _show_inventory_loading_dialog(
        self,
        *,
        message: str,
        current_step: int = 1,
        total_steps: int = 1,
    ) -> None:
        from gui.components.atom.loading_dialog import LoadingDialog

        dialog = getattr(self, "_inventory_loading_dialog", None)
        if dialog is None:
            dialog = LoadingDialog(cast("MainWidget", self))
            self._inventory_loading_dialog = dialog

        _ = message
        dialog.set_loading_text(None)
        if total_steps > 1:
            dialog.config_loading_bar(0, total_steps)
            dialog.set_loading(True, show_progress=True)
            dialog.set_loading_bar_value(current_step)
            return

        dialog.config_loading_bar(0, 0)
        dialog.set_loading(True, show_progress=True)

    def _hide_inventory_loading_dialog(self) -> None:
        dialog = getattr(self, "_inventory_loading_dialog", None)
        if dialog is not None:
            dialog.set_loading(False)

    def _inventory_movimiento_current_lot(self) -> InventoryItemData | None:
        lots = cast(
            list[InventoryItemData],
            getattr(self, "_inventory_movimiento_selected_lots", []),
        )
        idx = cast(int, getattr(self, "_inventory_movimiento_current_idx", 0))
        if 0 <= idx < len(lots):
            return lots[idx]
        return None

    # Multi-lot / Sequential fields
    _inventory_movimiento_lot_selection: LotSelectionModal | None = None
    _inventory_movimiento_matched_lots: list[InventoryItemData] = []
    _inventory_movimiento_selected_lots: list[InventoryItemData] = []
    _inventory_movimiento_current_idx: int = 0
    _inventory_movimiento_lookup_task: asyncio.Task[None] | None = None
    _inventory_movimiento_lot_exists_task: asyncio.Task[None] | None = None
    _inventory_movimiento_existing_batch_id: int | None = None
    _inventory_movimiento_progress_label: QLabel | None = None
    _inventory_movimiento_next_btn: Button | None = None
    _inventory_movimiento_prev_btn: Button | None = None

    def _ensure_inventory_movimiento_overlay(self) -> None:
        """Builds the unified overlay for inventory movements (Inbound/Outbound)."""
        parent = cast("MainWidget", self)
        if self._inventory_movimiento_overlay is not None:
            return

        # Backdrop
        backdrop = QWidget(parent.Activos)
        backdrop.setObjectName("inventoryMovimientoBackdrop")
        backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        backdrop.setStyleSheet(
            "#inventoryMovimientoBackdrop { background-color: rgba(0, 0, 0, 0.45); }"
        )
        backdrop.hide()

        # Overlay container centered
        overlay = QWidget(backdrop)
        overlay.setObjectName("inventoryMovimientoOverlay")
        overlay.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        overlay.setMinimumSize(720, 520)
        overlay_layout = QVBoxLayout(overlay)
        overlay_layout.setContentsMargins(32, 28, 32, 28)
        overlay_layout.setSpacing(20)
        overlay_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = SectionCard(
            "Movimiento de Inventario",
            "Escanea código de barra o escribe el SKU del insumo",
            parent=overlay,
        )
        card.setObjectName("inventoryMovimientoCard")
        card_width = max(720, int(parent.width() * 0.65))
        card.setFixedWidth(card_width)
        self._inventory_movimiento_card = card
        card.setSizePolicy(QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred))
        card_layout = card.body_layout()
        card_layout.setSpacing(20)

        stack = QStackedWidget(card)
        stack.setObjectName("inventoryMovimientoStack")
        self._inventory_movimiento_stack = stack
        card_layout.addWidget(stack)

        # Step 1: barcode
        scan_widget = QWidget(stack)
        scan_widget.setSizePolicy(
            QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        )
        scan_layout = QVBoxLayout(scan_widget)
        scan_layout.setContentsMargins(18, 18, 18, 18)
        scan_layout.setSpacing(10)
        scan_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        code_input = FloatingLabelLineEdit("Código de barras / SKU", parent=scan_widget)
        self._inventory_movimiento_step1_code_input = code_input
        code_input.setMinimumWidth(360)
        code_input.setMaximumWidth(520)
        code_input.line.returnPressed.connect(self._on_inventory_movimiento_barcode_submitted)

        scan_message = QLabel(
            "",
            scan_widget,
        )
        scan_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scan_message.setWordWrap(True)
        scan_message.setObjectName("inventoryMovimientoScanMessage")
        scan_message.hide()
        self._inventory_movimiento_scan_message = scan_message
        scan_layout.addSpacing(6)
        scan_layout.addWidget(scan_message, alignment=Qt.AlignmentFlag.AlignHCenter)
        scan_layout.addSpacing(8)
        scan_layout.addWidget(code_input, alignment=Qt.AlignmentFlag.AlignHCenter)

        # Error label
        error_label = QLabel("", scan_widget)
        error_label.setObjectName("inventoryMovimientoError")
        error_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        error_label.setStyleSheet("color: #F87171; font-weight: 500;")
        error_label.hide()
        self._inventory_movimiento_error_label = error_label
        scan_layout.addWidget(error_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        # Buttons row step 1: Scan (left) + Confirm (right)
        buttons_row = QHBoxLayout()
        buttons_row.setContentsMargins(0, 0, 0, 0)
        buttons_row.setSpacing(12)

        # Scan button - primary cyan
        scan_cam_btn = Button("Escanear", parent=scan_widget, variant="primary")
        scan_cam_btn.setObjectName("inventoryMovimientoScanButton")
        scan_cam_btn.setMinimumHeight(40)
        scan_cam_btn.setMinimumWidth(160)
        scan_cam_btn.clicked.connect(self._on_inventory_movimiento_scan_clicked)
        self._inventory_movimiento_scan_button = scan_cam_btn

        # Confirm button - primary cyan
        scan_confirm_btn = Button("Confirmar", parent=scan_widget, variant="primary")
        scan_confirm_btn.setMinimumHeight(40)
        scan_confirm_btn.clicked.connect(self._on_inventory_movimiento_barcode_submitted)
        self._inventory_movimiento_confirm_button = scan_confirm_btn

        buttons_row.addStretch(1)  # Push buttons to center-right
        buttons_row.addWidget(scan_cam_btn)
        buttons_row.addWidget(scan_confirm_btn)

        scan_layout.addSpacing(12)
        scan_layout.addLayout(buttons_row)

        scan_layout.addStretch(1)
        stack.addWidget(scan_widget)

        # Step 2: Details Form
        form_widget = QWidget(stack)
        form_layout = QVBoxLayout(form_widget)
        form_layout.setContentsMargins(24, 16, 24, 24)
        form_layout.setSpacing(16)

        # Header con HBoxLayouts para alineación Left/Right
        header_container = QVBoxLayout()
        header_container.setContentsMargins(0, 8, 0, 12)
        header_container.setSpacing(4)

        # Row 1: Nombre (Left) | SKU (Right)
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        name_label = QLabel("<b>Nombre:</b> —", form_widget)
        name_label.setObjectName("inventoryMovimientoSupplyName")
        sku_label = QLabel("<b>SKU:</b> —", form_widget)
        sku_label.setObjectName("inventoryMovimientoSupplySku")
        sku_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row1.addWidget(name_label)
        row1.addStretch(1)  # Push SKU to right edge
        row1.addWidget(sku_label)
        header_container.addLayout(row1)

        # Row 2: Ubicación (Left) | Lote (Right)
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        location_label = QLabel("<b>Ubicación:</b> —", form_widget)
        location_label.setObjectName("inventoryMovimientoLocationLabel")
        lot_label = QLabel("<b>Lote:</b> —", form_widget)
        lot_label.setObjectName("inventoryMovimientoLotLabel")
        lot_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row2.addWidget(location_label)
        row2.addStretch(1)  # Push Lote to right edge
        row2.addWidget(lot_label)
        header_container.addLayout(row2)

        # Row 3: Tipo de Movimiento Label
        type_label = QLabel("Tipo de Movimiento", form_widget)
        type_label.setObjectName("inventoryMovimientoFieldLabel")
        type_label.setContentsMargins(0, 8, 0, 0)
        header_container.addWidget(type_label)

        # Row 4: ComboBox Tipo de Movimiento
        type_combo = _InventoryMovementCombo(form_widget)
        # Set placeholder text (shown when no item is selected)
        type_combo.setPlaceholderText("Seleccione un movimiento")
        type_combo.setCurrentIndex(-1)  # No selection = show placeholder
        for label, value in [
            ("Ingreso", "inbound"),
            ("Salida", "outbound"),
            ("Transferencia", "transfer"),
        ]:
            type_combo.addItem(label, value)
        type_combo.setFixedHeight(44)
        type_combo.currentIndexChanged.connect(self._on_inventory_movement_type_index_changed)
        header_container.addWidget(type_combo)

        form_layout.addLayout(header_container)

        # Guardar referencias
        self._inventory_movimiento_name_label = name_label
        self._inventory_movimiento_sku_label = sku_label
        self._inventory_movimiento_location_label = location_label
        self._inventory_movimiento_lot_label = lot_label
        self._inventory_movimiento_type_combo = type_combo
        self._inventory_movimiento_type_label = type_label

        # Separador
        separator = QFrame(form_widget)
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(1)
        separator.setStyleSheet("background-color: rgba(148, 163, 184, 0.22);")
        form_layout.addWidget(separator)
        # ══════════════════════════════════════════════════════════════════════
        # INGRESO FORM CONTAINER - Dynamic fields shown only for "Ingreso" type
        # Contains: Location (Destino), Lot Code, Quantity, and Date fields
        # ══════════════════════════════════════════════════════════════════════
        self._inventory_movimiento_ingreso_container = QWidget(form_widget)
        ingreso_layout = QVBoxLayout(self._inventory_movimiento_ingreso_container)
        ingreso_layout.setContentsMargins(0, 12, 0, 0)
        ingreso_layout.setSpacing(16)

        def _add_ingreso_field(label_text: str, widget: QWidget) -> None:
            """Helper to add labeled field to ingreso form."""
            block = QVBoxLayout()
            block.setContentsMargins(0, 0, 0, 0)
            block.setSpacing(6)
            if label_text:
                label = QLabel(label_text, self._inventory_movimiento_ingreso_container)
                label.setObjectName("inventoryMovimientoFieldLabel")
                block.addWidget(label)
            block.addWidget(widget)
            ingreso_layout.addLayout(block)

        # A. Location Selector (Ubicación Destino)
        location_combo = _InventoryMovementCombo(self._inventory_movimiento_ingreso_container)
        location_combo.setFixedHeight(48)
        # Populate locations (no placeholder, filter out Waste)
        for loc in LocationsStore.get_locations():
            loc_id = loc.get("id")
            name = loc.get("name") or f"Ubicación {loc_id}"
            # Filter out waste locations
            if "Waste" in name or "waste" in name.lower():
                continue
            location_combo.addItem(name, loc_id)

        self._inventory_movimiento_ingreso_location_combo = location_combo
        _add_ingreso_field("Ubicación Destino", location_combo)

        # B. Lot Code + Quantity on same row
        lot_qty_row = QHBoxLayout()
        lot_qty_row.setContentsMargins(0, 0, 0, 0)
        lot_qty_row.setSpacing(15)
        lot_qty_row.setAlignment(Qt.AlignmentFlag.AlignBottom)  # CRITICAL: Align bottom edges

        # Lot Code Input Area (Label + Input)
        lot_wrapper = QWidget()
        lot_wrapper_layout = QVBoxLayout(lot_wrapper)
        lot_wrapper_layout.setContentsMargins(0, 0, 0, 0)
        lot_wrapper_layout.setSpacing(0)  # No space between label and input

        # Label "Lote" matching Quantity Selector style
        lot_label = QLabel("Lote")
        font = QFont()
        font.setPointSize(10)
        lot_label.setFont(font)
        lot_label.setStyleSheet("QLabel { font-weight: 500; }")  # Let theme handle color
        lot_wrapper_layout.addWidget(lot_label)

        lot_code_input = FloatingLabelLineEdit(
            "Código del lote", parent=self._inventory_movimiento_ingreso_container
        )
        lot_code_input.setFixedHeight(48)  # Standardized input height
        lot_code_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._inventory_movimiento_ingreso_lot_input = lot_code_input

        lot_wrapper_layout.addWidget(lot_code_input)

        lot_qty_row.addWidget(lot_wrapper, 1)  # Stretch factor 1 for flexible width
        self._inventory_movimiento_ingreso_lot_wrapper = (
            lot_wrapper  # Store reference for visibility control
        )

        # Quantity Selector (fixed width)
        qty_selector = QuantitySelectorWidget(self._inventory_movimiento_ingreso_container)
        self._inventory_movimiento_ingreso_qty = qty_selector
        lot_qty_row.addWidget(qty_selector, 0)  # No stretch, fixed size

        ingreso_layout.addLayout(lot_qty_row)

        # D. Date picker (Expiration) - Wrapped in container for visibility control
        # Button width for alignment
        NO_EXPIRY_BTN_WIDTH = 130
        DATE_INPUT_HEIGHT = 48

        # Container for expiration field
        dates_container = QWidget(self._inventory_movimiento_ingreso_container)
        dates_layout = QVBoxLayout(dates_container)
        dates_layout.setContentsMargins(0, 0, 0, 0)
        dates_layout.setSpacing(16)
        self._inventory_movimiento_dates_container = dates_container

        # Expiration Date + "Sin vencimiento" Button
        row_expiration = QHBoxLayout()
        row_expiration.setContentsMargins(0, 0, 0, 0)
        row_expiration.setSpacing(10)
        self._inventory_movimiento_expiration_input = CalendarInput(parent, "Fecha de vencimiento")
        self._inventory_movimiento_expiration_input.setFixedHeight(DATE_INPUT_HEIGHT)
        self._inventory_movimiento_expiration_input.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        row_expiration.addWidget(self._inventory_movimiento_expiration_input, 1)

        # "Sin caducidad" toggle button
        no_expiry_btn = QPushButton("Sin caducidad")

        no_expiry_btn.setObjectName("noExpiryBtn")
        no_expiry_btn.setFixedWidth(NO_EXPIRY_BTN_WIDTH)
        no_expiry_btn.setFixedHeight(DATE_INPUT_HEIGHT)
        no_expiry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        no_expiry_btn.setCheckable(True)
        no_expiry_btn.setChecked(False)
        # Style: Secondary/Outline appearance
        no_expiry_btn.setStyleSheet(
            """
            QPushButton#noExpiryBtn {
                background-color: transparent;
                color: #94A3B8;
                border: 1px solid #48CAE4;

                border-radius: 6px;
                font-weight: 500;
                padding: 4px 8px;
            }
            QPushButton#noExpiryBtn:hover {
                background-color: #E2E8F0;
                border-color: #CBD5E1;
                color: #475569;
            }

            QPushButton#noExpiryBtn:checked {
                background-color: #48CAE4;
                color: #0F172A;
                border-color: #48CAE4;
            }
        """
        )
        no_expiry_btn.clicked.connect(self._on_no_expiry_toggled)
        self._inventory_movimiento_no_expiry_btn = no_expiry_btn
        row_expiration.addWidget(no_expiry_btn)
        dates_layout.addLayout(row_expiration)

        # Add dates container to ingreso layout
        ingreso_layout.addWidget(dates_container)

        # Hide dates container by default (shown when "New Lot" mode)
        dates_container.hide()

        # Hide Ingreso form by default (shown when "Ingreso" is selected)
        self._inventory_movimiento_ingreso_container.hide()

        form_layout.addWidget(self._inventory_movimiento_ingreso_container)

        # ═══════════════════════════════════════════════════════════════════════
        # SALIDA (OUTBOUND) FORM CONTAINER
        # ═══════════════════════════════════════════════════════════════════════
        self._inventory_movimiento_salida_container = QWidget()
        salida_layout = QVBoxLayout(self._inventory_movimiento_salida_container)
        salida_layout.setContentsMargins(0, 15, 0, 0)
        salida_layout.setSpacing(12)

        # Row 1: Available Quantity Label
        self._inventory_movimiento_salida_available_label = QLabel("Cantidad Disponible: <b>—</b>")
        salida_layout.addWidget(self._inventory_movimiento_salida_available_label)

        # Row 2: Quantity Selector + Reason Input (side by side)
        salida_row = QHBoxLayout()
        salida_row.setContentsMargins(0, 0, 0, 0)
        salida_row.setSpacing(15)

        # Left: Quantity Selector
        salida_qty_selector = QuantitySelectorWidget(self._inventory_movimiento_salida_container)
        salida_qty_selector.set_title("Cantidad a usar")
        self._inventory_movimiento_salida_qty = salida_qty_selector
        salida_row.addWidget(salida_qty_selector, 0)  # Fixed width

        # Right: Reason Input (with label wrapper)
        reason_wrapper = QWidget()
        reason_wrapper_layout = QVBoxLayout(reason_wrapper)
        reason_wrapper_layout.setContentsMargins(0, 0, 0, 0)
        reason_wrapper_layout.setSpacing(0)

        # Reason Label Row (Title + Error label side by side)
        reason_label_row = QHBoxLayout()
        reason_label_row.setContentsMargins(0, 0, 0, 0)
        reason_label_row.setSpacing(8)

        reason_label = QLabel("Razón")
        font = QFont()
        font.setPointSize(10)
        reason_label.setFont(font)
        reason_label.setStyleSheet("QLabel { font-weight: 500; }")
        reason_label_row.addWidget(reason_label)

        salida_reason_error_label = QLabel("* La razón es obligatoria")
        salida_reason_error_label.setStyleSheet("QLabel { font-weight: 500; color: #EF4444; }")
        salida_reason_error_label.hide()  # Hidden by default
        self._inventory_movimiento_salida_reason_error_label = salida_reason_error_label
        reason_label_row.addWidget(salida_reason_error_label)

        reason_label_row.addStretch(1)  # Push labels left
        reason_wrapper_layout.addLayout(reason_label_row)

        salida_reason_input = FloatingLabelLineEdit(
            "Razón", parent=self._inventory_movimiento_salida_container
        )
        salida_reason_input.setFixedHeight(48)
        salida_reason_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._inventory_movimiento_salida_reason_input = salida_reason_input
        reason_wrapper_layout.addWidget(salida_reason_input)

        salida_row.addWidget(reason_wrapper, 1)  # Expandable

        salida_layout.addLayout(salida_row)

        # Hide Salida form by default
        self._inventory_movimiento_salida_container.hide()

        form_layout.addWidget(self._inventory_movimiento_salida_container)

        # ═══════════════════════════════════════════════════════════════════════
        # TRANSFERENCIA (TRANSFER) FORM CONTAINER
        # ═══════════════════════════════════════════════════════════════════════
        self._inventory_movimiento_transferencia_container = QWidget()
        transfer_layout = QVBoxLayout(self._inventory_movimiento_transferencia_container)
        transfer_layout.setContentsMargins(0, 15, 0, 0)
        transfer_layout.setSpacing(12)

        # Block A: Location Management
        # Label: Ubicación Origen
        self._inventory_movimiento_transfer_origin_label = QLabel("Ubicación Origen: <i>—</i>")
        self._inventory_movimiento_transfer_origin_label.setStyleSheet(
            "color: #64748B;"
        )  # Slate 500
        transfer_layout.addWidget(self._inventory_movimiento_transfer_origin_label)

        # Input: Ubicación Destino
        transfer_loc_label = QLabel("Ubicación a Transferir")
        transfer_loc_label.setStyleSheet("font-weight: 500;")
        transfer_layout.addWidget(transfer_loc_label)

        transfer_loc_combo = _InventoryMovementCombo()
        transfer_loc_combo.setFixedHeight(48)
        self._inventory_movimiento_transfer_dest_combo = transfer_loc_combo
        transfer_layout.addWidget(transfer_loc_combo)

        # Block B: Quantity & Reason
        # Label: Available Quantity
        self._inventory_movimiento_transfer_available_label = QLabel(
            "Cantidad Disponible: <b>—</b>"
        )
        transfer_layout.addWidget(self._inventory_movimiento_transfer_available_label)

        # Action Row: Quantity + Reason
        transfer_row = QHBoxLayout()
        transfer_row.setContentsMargins(0, 0, 0, 0)
        transfer_row.setSpacing(15)

        # Left: Quantity Selector
        transfer_qty_selector = QuantitySelectorWidget(
            self._inventory_movimiento_transferencia_container
        )
        transfer_qty_selector.set_title("Cantidad a transferir")
        self._inventory_movimiento_transfer_qty = transfer_qty_selector
        transfer_row.addWidget(transfer_qty_selector, 0)

        # Right: Reason Input
        transfer_reason_wrapper = QWidget()
        transfer_reason_wrapper_layout = QVBoxLayout(transfer_reason_wrapper)
        transfer_reason_wrapper_layout.setContentsMargins(0, 0, 0, 0)
        transfer_reason_wrapper_layout.setSpacing(0)

        # Transfer Reason Label Row (Title + Error label side by side)
        transfer_reason_label_row = QHBoxLayout()
        transfer_reason_label_row.setContentsMargins(0, 0, 0, 0)
        transfer_reason_label_row.setSpacing(8)

        transfer_reason_label = QLabel("Razón")
        font = QFont()
        font.setPointSize(10)
        transfer_reason_label.setFont(font)
        transfer_reason_label.setStyleSheet("QLabel { font-weight: 500; }")
        transfer_reason_label_row.addWidget(transfer_reason_label)

        transfer_reason_error_label = QLabel("* La razón es obligatoria")
        transfer_reason_error_label.setStyleSheet("QLabel { font-weight: 500; color: #EF4444; }")
        transfer_reason_error_label.hide()  # Hidden by default
        self._inventory_movimiento_transfer_reason_error_label = transfer_reason_error_label
        transfer_reason_label_row.addWidget(transfer_reason_error_label)

        transfer_reason_label_row.addStretch(1)  # Push labels left
        transfer_reason_wrapper_layout.addLayout(transfer_reason_label_row)

        transfer_reason_input = FloatingLabelLineEdit(
            "Razón", parent=self._inventory_movimiento_transferencia_container
        )
        transfer_reason_input.setFixedHeight(48)
        transfer_reason_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._inventory_movimiento_transfer_reason_input = transfer_reason_input
        transfer_reason_wrapper_layout.addWidget(transfer_reason_input)

        transfer_row.addWidget(transfer_reason_wrapper, 1)  # Expandable

        transfer_layout.addLayout(transfer_row)

        # Hide Transferencia form by default
        self._inventory_movimiento_transferencia_container.hide()

        form_layout.addWidget(self._inventory_movimiento_transferencia_container)

        # ═══════════════════════════════════════════════════════════════════════
        # AJUSTE (ADJUSTMENT) FORM CONTAINER
        # ═══════════════════════════════════════════════════════════════════════
        self._inventory_movimiento_ajuste_container = QWidget()
        ajuste_layout = QVBoxLayout(self._inventory_movimiento_ajuste_container)
        ajuste_layout.setContentsMargins(0, 15, 0, 0)
        ajuste_layout.setSpacing(12)

        # Block A: Location Correction
        self._inventory_movimiento_ajuste_origin_label = QLabel("Ubicación Actual: <i>—</i>")
        self._inventory_movimiento_ajuste_origin_label.setStyleSheet("color: #64748B;")
        ajuste_layout.addWidget(self._inventory_movimiento_ajuste_origin_label)

        ajuste_loc_label = QLabel("Nueva Ubicación")
        ajuste_loc_label.setStyleSheet("font-weight: 500;")
        ajuste_layout.addWidget(ajuste_loc_label)

        ajuste_loc_combo = _InventoryMovementCombo()
        ajuste_loc_combo.setFixedHeight(48)
        self._inventory_movimiento_ajuste_dest_combo = ajuste_loc_combo
        ajuste_layout.addWidget(ajuste_loc_combo)

        # Block B: Quantity Correction
        self._inventory_movimiento_ajuste_current_qty_label = QLabel("Cantidad Actual: <b>—</b>")
        ajuste_layout.addWidget(self._inventory_movimiento_ajuste_current_qty_label)

        ajuste_qty_row = QHBoxLayout()
        ajuste_qty_row.setContentsMargins(0, 0, 0, 0)
        ajuste_qty_row.setSpacing(15)

        # Left: Quantity Selector
        ajuste_qty_selector = QuantitySelectorWidget(self._inventory_movimiento_ajuste_container)
        ajuste_qty_selector.set_title("Nueva Cantidad")
        self._inventory_movimiento_ajuste_qty = ajuste_qty_selector
        # No max value constraint for adjustment as it might increase stock
        ajuste_qty_row.addWidget(ajuste_qty_selector, 0)

        # Right: Reason Input
        ajuste_reason_wrapper = QWidget()
        ajuste_reason_wrapper_layout = QVBoxLayout(ajuste_reason_wrapper)
        ajuste_reason_wrapper_layout.setContentsMargins(0, 0, 0, 0)
        ajuste_reason_wrapper_layout.setSpacing(0)

        ajuste_reason_label = QLabel("Razón del ajuste (Opcional)")
        font = QFont()
        font.setPointSize(10)
        ajuste_reason_label.setFont(font)
        ajuste_reason_label.setStyleSheet("QLabel { font-weight: 500; }")
        ajuste_reason_wrapper_layout.addWidget(ajuste_reason_label)

        ajuste_reason_input = FloatingLabelLineEdit(
            "Razón", parent=self._inventory_movimiento_ajuste_container
        )
        ajuste_reason_input.setFixedHeight(48)
        ajuste_reason_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._inventory_movimiento_ajuste_reason_input = ajuste_reason_input
        ajuste_reason_wrapper_layout.addWidget(ajuste_reason_input)

        ajuste_qty_row.addWidget(ajuste_reason_wrapper, 1)
        ajuste_layout.addLayout(ajuste_qty_row)

        # Block C: Expiration correction
        self._inventory_movimiento_ajuste_expiration_input = CalendarInput(
            parent, "Fecha de vencimiento"
        )
        self._inventory_movimiento_ajuste_expiration_input.setFixedHeight(48)
        ajuste_layout.addWidget(self._inventory_movimiento_ajuste_expiration_input)

        # Hide Ajuste form by default
        self._inventory_movimiento_ajuste_container.hide()

        form_layout.addWidget(self._inventory_movimiento_ajuste_container)

        # ═══════════════════════════════════════════════════════════════════════
        # VERTICAL SPACER: Absorbs remaining vertical space in the modal.
        # This pushes all preceding widgets (header info, combo, divider) to the
        # top, creating a compact, visually cohesive block. The buttons remain
        # anchored at the bottom.
        # ═══════════════════════════════════════════════════════════════════════
        form_layout.addStretch(1)

        # Buttons row for form widget
        buttons_row = QHBoxLayout()
        buttons_row.addStretch(1)
        cancel_btn = Button("Cancelar", parent=form_widget, variant="secondary")
        cancel_btn.clicked.connect(self._close_inventory_movimiento_overlay)
        buttons_row.addWidget(cancel_btn)

        confirm_btn = Button("Confirmar", parent=form_widget, variant="primary")
        confirm_btn.setObjectName("inventoryMovimientoConfirmBtn")
        confirm_btn.clicked.connect(self._on_movimiento_next_or_confirm)
        buttons_row.addWidget(confirm_btn)

        # Store references
        self._inventory_movimiento_cancel_btn = cancel_btn
        self._inventory_movimiento_next_btn = confirm_btn

        # Hide buttons by default (placeholder is selected)
        cancel_btn.setVisible(False)
        confirm_btn.setVisible(False)
        self._inventory_movimiento_prev_btn = None  # Not using prev button

        form_layout.addLayout(buttons_row)

        stack.addWidget(form_widget)  # Index 1 (Step 2 - Details Form)

        # Step 3: Lot Selection Modal (Multi-lot / Sequential)
        # Note: Added as index 2 to the stack
        lot_selection = LotSelectionModal(self._inventory_movimiento_card)
        self._inventory_movimiento_lot_selection = lot_selection
        # Hook up signals
        lot_selection.cancelled.connect(self._on_lot_selection_cancelled)
        lot_selection.lots_confirmed.connect(self._on_lot_selection_confirmed)
        lot_selection.new_lot_requested.connect(self._open_inventory_new_lot_modal)
        self._apply_inventory_cached_stylesheet(lot_selection, "lot_selection")

        stack.addWidget(lot_selection)  # Index 2 (Step 3 - Lot Selection)

        overlay_layout.addWidget(card)

        # Backdrop Layout
        root_layout = QVBoxLayout(backdrop)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.addWidget(overlay, alignment=Qt.AlignmentFlag.AlignCenter)

        # Backdrop Click
        def _on_backdrop_clicked(event: QEvent) -> None:
            from PySide6.QtGui import QMouseEvent

            if not isinstance(event, QMouseEvent):
                return
            click_global = event.globalPosition().toPoint()
            card_top_left = card.mapToGlobal(QPoint(0, 0))
            card_rect = QRect(card_top_left, card.size())
            if card_rect.contains(click_global):
                return
            self._close_inventory_movimiento_overlay()
            event.accept()

        backdrop.mousePressEvent = _on_backdrop_clicked  # type: ignore[method-assign]

        # Form validation hooks
        def _safe_connect(widget: object, signal_name: str) -> None:
            try:
                getattr(widget, signal_name).connect(self._validate_inventory_movimiento_form)
            except Exception:
                pass

        if hasattr(self, "_inventory_movimiento_ingreso_location_combo"):
            _safe_connect(self._inventory_movimiento_ingreso_location_combo, "currentIndexChanged")

        def _safe_connect_text(widget: object) -> None:
            try:
                if hasattr(widget, "line_edit"):
                    getattr(widget, "line_edit").textChanged.connect(
                        self._validate_inventory_movimiento_form
                    )
                elif hasattr(widget, "textChanged"):
                    getattr(widget, "textChanged").connect(self._validate_inventory_movimiento_form)
            except Exception:
                pass

        if hasattr(self, "_inventory_movimiento_ingreso_lot_input"):
            _safe_connect_text(self._inventory_movimiento_ingreso_lot_input)
        if hasattr(self, "_inventory_movimiento_transfer_reason_input"):
            _safe_connect_text(self._inventory_movimiento_transfer_reason_input)
        if hasattr(self, "_inventory_movimiento_salida_reason_input"):
            _safe_connect_text(self._inventory_movimiento_salida_reason_input)

        if hasattr(self, "_inventory_movimiento_type_combo"):
            _safe_connect(self._inventory_movimiento_type_combo, "currentIndexChanged")
        if hasattr(self, "_inventory_movimiento_ingreso_qty"):
            _safe_connect(self._inventory_movimiento_ingreso_qty, "valueChanged")
        if hasattr(self, "_inventory_movimiento_expiration_input"):
            _safe_connect(self._inventory_movimiento_expiration_input, "date_changed")
        if hasattr(self, "_inventory_movimiento_no_expiry_btn"):
            _safe_connect(self._inventory_movimiento_no_expiry_btn, "toggled")

        # Store references
        self._inventory_movimiento_backdrop = backdrop
        self._inventory_movimiento_overlay = overlay
        self._inventory_movimiento_stack = stack
        self._inventory_movimiento_code_input = code_input
        # self._inventory_movimiento_location_input = location_input # Removed
        # self._inventory_movimiento_lot_input = lot_input  # Removed - now using labels
        # self._inventory_movimiento_quantity_spin = qty_spin  # Removed - simplified UI

        self._reset_inventory_movimiento_form()
        parent.Activos.installEventFilter(_InventoryOverlayResizeFilter(self, parent.Activos))
        self._update_inventory_movimiento_overlay_geometry()
        if hasattr(parent, "theme_manager"):
            self._on_inventory_theme_changed(parent.theme_manager.theme)

    def _set_inventory_movimiento_header(self, *, step: int) -> None:
        card = getattr(self, "_inventory_movimiento_card", None)
        stack = getattr(self, "_inventory_movimiento_stack", None)
        if card is None:
            return
        if step == 0:
            card.set_title("Movimiento de Inventario")
            card.set_subtitle("Escanea código de barra o escribe el SKU del insumo")
            card.setMaximumHeight(320)
            card.setMinimumHeight(0)
            if stack is not None:
                stack.setSizePolicy(
                    QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
                )
        else:
            lots = getattr(self, "_inventory_movimiento_selected_lots", [])
            idx = getattr(self, "_inventory_movimiento_current_idx", 0)
            total = len(lots)
            if total > 1 and not getattr(self, "_inventory_movimiento_is_new_lot", False):
                card.set_title(f"Detalles del Movimiento ({idx + 1} de {total})")
                card.set_subtitle("Completa los datos del lote seleccionado")
            else:
                card.set_title("Detalles del Movimiento")
                card.set_subtitle("Completa los datos del movimiento")
            card.setMaximumHeight(16777215)
            card.setMinimumHeight(0)
            if stack is not None:
                stack.setSizePolicy(
                    QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                )

    def _set_inventory_movimiento_scan_message(
        self, message: str | None = None, *, visible: bool = False
    ) -> None:
        label = getattr(self, "_inventory_movimiento_scan_message", None)
        if not isinstance(label, QLabel):
            return
        label.setText(message or "")
        label.setVisible(visible and bool(message))
        self._update_inventory_movimiento_overlay_geometry()

    def _show_inventory_movimiento_form_for_lot(self, idx: int) -> None:
        lots = getattr(self, "_inventory_movimiento_selected_lots", [])
        if idx < 0 or idx >= len(lots):
            return

        self._inventory_movimiento_current_idx = idx
        lot = lots[idx]
        total = len(lots)
        self._inventory_movimiento_supply = lot
        self._inventory_movimiento_selected_lot_code = lot.batch_code or ""
        self._inventory_movimiento_selected_location_id = lot.location_id

        if self._inventory_movimiento_lot_label:
            self._inventory_movimiento_lot_label.setText(f"<b>Lote:</b> {lot.batch_code or '—'}")
            self._inventory_movimiento_lot_label.show()
        if self._inventory_movimiento_location_label:
            self._inventory_movimiento_location_label.setText(
                f"<b>Ubicación:</b> {lot.location_name or '—'}"
            )
            self._inventory_movimiento_location_label.show()
        if self._inventory_movimiento_name_label:
            self._inventory_movimiento_name_label.setText(
                f"<b>Nombre:</b> {lot.supply_name or '—'}"
            )
        if self._inventory_movimiento_sku_label:
            self._inventory_movimiento_sku_label.setText(f"<b>SKU:</b> {lot.sku or '—'}")

        if self._inventory_movimiento_next_btn is not None:
            if total > 1 and idx < total - 1:
                self._inventory_movimiento_next_btn.setText("Guardar y continuar")
            else:
                self._inventory_movimiento_next_btn.setText("Confirmar")

        if self._inventory_movimiento_stack is not None:
            self._inventory_movimiento_stack.setCurrentIndex(1)
        self._set_inventory_movimiento_header(step=1)

        current_type = (
            self._inventory_movimiento_type_combo.currentText()
            if self._inventory_movimiento_type_combo is not None
            else ""
        )
        if current_type == "Transferencia":
            combo = getattr(self, "_inventory_movimiento_transfer_dest_combo", None)
            if combo is not None:
                self._inventory_movimiento_pending_transfer_target_location_id = combo.currentData()
        if current_type in {"Salida", "Venta", "Merma", "Uso Interno", "Caducidad"}:
            self._render_salida_fields()
        elif current_type == "Transferencia":
            self._render_transferencia_fields()
        elif current_type == "Ajuste":
            self._render_ajuste_fields()

        self._validate_inventory_movimiento_form()

    def _show_inventory_lot_selection_step(self) -> bool:
        stack = getattr(self, "_inventory_movimiento_stack", None)
        lot_selection = getattr(self, "_inventory_movimiento_lot_selection", None)
        card = getattr(self, "_inventory_movimiento_card", None)
        if stack is None or not isinstance(lot_selection, QWidget):
            return False
        stack_idx = stack.indexOf(lot_selection)
        if stack_idx < 0:
            return False
        if card is not None:
            card.set_title("Seleccionar lotes para movimiento")
            card.set_subtitle("Marca los lotes a los que quieres aplicar este movimiento")
            card.setMaximumHeight(16777215)
            card.setMinimumHeight(750)
        stack.setSizePolicy(QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred))
        stack.setCurrentIndex(stack_idx)
        self._update_inventory_movimiento_overlay_geometry()
        return True

    def _reset_inventory_movimiento_form(self) -> None:
        if (
            self._inventory_movimiento_lookup_task is not None
            and not self._inventory_movimiento_lookup_task.done()
        ):
            self._inventory_movimiento_lookup_task.cancel()
        self._inventory_movimiento_lookup_task = None
        if (
            self._inventory_movimiento_lot_exists_task is not None
            and not self._inventory_movimiento_lot_exists_task.done()
        ):
            self._inventory_movimiento_lot_exists_task.cancel()
        self._inventory_movimiento_lot_exists_task = None
        self._set_inventory_movimiento_header(step=0)
        self._inventory_salida_supply = None  # TODO: Rename this variable too?
        # Actually I should rename internal state vars too. _inventory_salida_supply -> _inventory_movimiento_supply
        self._inventory_movimiento_supply = None

        if self._inventory_movimiento_code_input is not None:
            self._inventory_movimiento_code_input.set_value("")
            self._inventory_movimiento_code_input.line.setFocus()
        self._set_inventory_movimiento_scan_message()
        if self._inventory_movimiento_stack is not None:
            self._inventory_movimiento_stack.setCurrentIndex(0)

        # Reset Labels
        if self._inventory_movimiento_name_label is not None:
            self._inventory_movimiento_name_label.setText("<b>Nombre:</b> —")
        if self._inventory_movimiento_sku_label is not None:
            self._inventory_movimiento_sku_label.setText("<b>SKU:</b> —")
        if (
            hasattr(self, "_inventory_movimiento_location_label")
            and self._inventory_movimiento_location_label
        ):
            self._inventory_movimiento_location_label.setText("<b>Ubicación:</b> —")
            self._inventory_movimiento_location_label.show()
        if (
            hasattr(self, "_inventory_movimiento_lot_label")
            and self._inventory_movimiento_lot_label
        ):
            self._inventory_movimiento_lot_label.setText("<b>Lote:</b> —")
            self._inventory_movimiento_lot_label.show()
        if getattr(self, "_inventory_movimiento_type_label", None):
            self._inventory_movimiento_type_label.show()
        if self._inventory_movimiento_type_combo:
            self._inventory_movimiento_type_combo.show()

        # Reset internal values
        self._inventory_movimiento_is_new_lot = False
        self._inventory_movimiento_selected_lot_code = ""
        self._inventory_movimiento_selected_location_id = None
        self._inventory_movimiento_existing_batch_id = None
        self._inventory_movimiento_pending_transfer_target_location_id = None
        self._inventory_movimiento_pending_suggested_qty = None
        self._inventory_movimiento_pending_suggested_reason = None
        self._inventory_movimiento_selected_lots = []
        self._inventory_movimiento_current_idx = 0
        self._inventory_movimiento_matched_lots = []
        self._inventory_movimiento_supply = None

        # Reset quantity
        if (
            hasattr(self, "_inventory_movimiento_qty_input")
            and self._inventory_movimiento_qty_input is not None
        ):
            self._inventory_movimiento_qty_input.setValue(1)

        # Reset reason
        if self._inventory_movimiento_reason_input is not None:
            self._inventory_movimiento_reason_input.set_value("")

        # Reset type combo (with placeholder)
        if (
            hasattr(self, "_inventory_movimiento_type_combo")
            and self._inventory_movimiento_type_combo is not None
        ):
            combo = self._inventory_movimiento_type_combo
            combo.blockSignals(True)
            combo.clear()
            for label, value in [
                ("Ingreso", "inbound"),
                ("Salida", "outbound"),
                ("Transferencia", "transfer"),
            ]:
                combo.addItem(label, value)
            combo.blockSignals(False)
            combo.setEnabled(True)
            combo.setCurrentIndex(-1)  # Show placeholder

        # Hide Ingreso form container
        if (
            hasattr(self, "_inventory_movimiento_ingreso_container")
            and self._inventory_movimiento_ingreso_container
        ):
            self._inventory_movimiento_ingreso_container.hide()

        # Reset Ingreso form fields
        if (
            hasattr(self, "_inventory_movimiento_ingreso_location_combo")
            and self._inventory_movimiento_ingreso_location_combo
        ):
            self._inventory_movimiento_ingreso_location_combo.setCurrentIndex(0)
        if (
            hasattr(self, "_inventory_movimiento_ingreso_lot_input")
            and self._inventory_movimiento_ingreso_lot_input
        ):
            self._inventory_movimiento_ingreso_lot_input.set_value("")
        if (
            hasattr(self, "_inventory_movimiento_ingreso_qty")
            and self._inventory_movimiento_ingreso_qty
        ):
            self._inventory_movimiento_ingreso_qty.set_value(1)

        # Reset no expiry button state
        if (
            hasattr(self, "_inventory_movimiento_no_expiry_btn")
            and self._inventory_movimiento_no_expiry_btn
        ):
            self._inventory_movimiento_no_expiry_btn.setChecked(False)
        if (
            hasattr(self, "_inventory_movimiento_expiration_input")
            and self._inventory_movimiento_expiration_input
        ):
            self._inventory_movimiento_expiration_input.setEnabled(True)

        # Hide and reset Salida form container
        if (
            hasattr(self, "_inventory_movimiento_salida_container")
            and self._inventory_movimiento_salida_container
        ):
            self._inventory_movimiento_salida_container.hide()
        if (
            hasattr(self, "_inventory_movimiento_salida_qty")
            and self._inventory_movimiento_salida_qty
        ):
            self._inventory_movimiento_salida_qty.set_value(1)
        if (
            hasattr(self, "_inventory_movimiento_salida_reason_input")
            and self._inventory_movimiento_salida_reason_input
        ):
            self._inventory_movimiento_salida_reason_input.set_value("")
        if (
            hasattr(self, "_inventory_movimiento_salida_available_label")
            and self._inventory_movimiento_salida_available_label
        ):
            self._inventory_movimiento_salida_available_label.setText(
                "Cantidad Disponible: <b>—</b>"
            )

        # Hide and reset Transferencia form container
        if (
            hasattr(self, "_inventory_movimiento_transferencia_container")
            and self._inventory_movimiento_transferencia_container
        ):
            self._inventory_movimiento_transferencia_container.hide()
        if (
            hasattr(self, "_inventory_movimiento_transfer_dest_combo")
            and self._inventory_movimiento_transfer_dest_combo
        ):
            self._inventory_movimiento_transfer_dest_combo.clear()
        if (
            hasattr(self, "_inventory_movimiento_transfer_qty")
            and self._inventory_movimiento_transfer_qty
        ):
            self._inventory_movimiento_transfer_qty.set_value(1)
        if (
            hasattr(self, "_inventory_movimiento_transfer_reason_input")
            and self._inventory_movimiento_transfer_reason_input
        ):
            self._inventory_movimiento_transfer_reason_input.set_value("")
        if (
            hasattr(self, "_inventory_movimiento_transfer_origin_label")
            and self._inventory_movimiento_transfer_origin_label
        ):
            self._inventory_movimiento_transfer_origin_label.setText("Ubicación Origen: <i>—</i>")
        if (
            hasattr(self, "_inventory_movimiento_transfer_available_label")
            and self._inventory_movimiento_transfer_available_label
        ):
            self._inventory_movimiento_transfer_available_label.setText(
                "Cantidad Disponible: <b>—</b>"
            )

        # Hide and reset Ajuste form container
        if (
            hasattr(self, "_inventory_movimiento_ajuste_container")
            and self._inventory_movimiento_ajuste_container
        ):
            self._inventory_movimiento_ajuste_container.hide()

        if (
            hasattr(self, "_inventory_movimiento_ajuste_dest_combo")
            and self._inventory_movimiento_ajuste_dest_combo
        ):
            self._inventory_movimiento_ajuste_dest_combo.clear()

        if (
            hasattr(self, "_inventory_movimiento_ajuste_qty")
            and self._inventory_movimiento_ajuste_qty
        ):
            self._inventory_movimiento_ajuste_qty.set_value(1)  # Or 0?

        if (
            hasattr(self, "_inventory_movimiento_ajuste_reason_input")
            and self._inventory_movimiento_ajuste_reason_input
        ):
            self._inventory_movimiento_ajuste_reason_input.set_value("")

        if (
            hasattr(self, "_inventory_movimiento_ajuste_expiration_input")
            and self._inventory_movimiento_ajuste_expiration_input
        ):
            self._inventory_movimiento_ajuste_expiration_input.set_value("")

        if (
            hasattr(self, "_inventory_movimiento_ajuste_origin_label")
            and self._inventory_movimiento_ajuste_origin_label
        ):
            self._inventory_movimiento_ajuste_origin_label.setText("Ubicación Actual: <i>—</i>")

        if (
            hasattr(self, "_inventory_movimiento_ajuste_current_qty_label")
            and self._inventory_movimiento_ajuste_current_qty_label
        ):
            self._inventory_movimiento_ajuste_current_qty_label.setText("Cantidad Actual: <b>—</b>")

        # Hide buttons (placeholder is selected)
        if (
            hasattr(self, "_inventory_movimiento_cancel_btn")
            and self._inventory_movimiento_cancel_btn
        ):
            self._inventory_movimiento_cancel_btn.setVisible(False)
        if hasattr(self, "_inventory_movimiento_next_btn") and self._inventory_movimiento_next_btn:
            self._inventory_movimiento_next_btn.setVisible(False)
            self._inventory_movimiento_next_btn.setText("Confirmar")

        # Hide error label
        if self._inventory_movimiento_error_label is not None:
            self._inventory_movimiento_error_label.hide()

    def _populate_inventory_movimiento_locations(self) -> None:
        """Populate the location combo box with available locations."""
        if self._inventory_movimiento_location_combo is None:
            return

        self._inventory_movimiento_location_combo.clear()

        # Set placeholder text (not shown in dropdown list)
        self._inventory_movimiento_location_combo.setPlaceholderText("Seleccionar ubicación")
        self._inventory_movimiento_location_combo.setCurrentIndex(-1)

        # Populate from store (excluding Waste locations)
        for loc in LocationsStore.get_locations():
            loc_id = loc.get("id")
            name = loc.get("name") or f"Ubicación {loc_id}"
            # Skip Waste locations
            if "Waste" in name or "waste" in name.lower():
                continue
            self._inventory_movimiento_location_combo.addItem(name, loc_id)

    @Slot()
    def _open_inventory_movimiento_overlay(self) -> None:
        host = cast("MainWidget", self)
        if not host._can_create_inventory_movement():
            show_snack_label(host, "No tienes permisos para registrar movimientos.", "error")
            return
        self._ensure_inventory_movimiento_overlay()
        self._reset_inventory_movimiento_form()
        if self._inventory_movimiento_backdrop is not None:
            self._inventory_movimiento_backdrop.show()
            self._inventory_movimiento_backdrop.raise_()
            self._update_inventory_movimiento_overlay_geometry()

    @Slot()
    def _close_inventory_movimiento_overlay(self) -> None:
        # Check if we should go back to lot selection (Modal 2) when cancelling from the details form (Index 1)
        if (
            self._inventory_movimiento_stack
            and self._inventory_movimiento_stack.currentIndex() == 1
        ):
            has_lots = bool(getattr(self, "_inventory_movimiento_matched_lots", []))
            if has_lots:
                self._inventory_movimiento_is_new_lot = False
                if self._show_inventory_lot_selection_step():
                    return

        if self._inventory_movimiento_backdrop is not None:
            self._inventory_movimiento_backdrop.hide()
        self._inventory_movimiento_pending_mode = None
        self._reset_inventory_movimiento_form()

    def _apply_pending_inventory_movement_mode(self) -> None:
        combo = getattr(self, "_inventory_movimiento_type_combo", None)
        pending_mode = getattr(self, "_inventory_movimiento_pending_mode", None)
        if combo is None or not pending_mode:
            return
        combo.setCurrentText(pending_mode)
        self._inventory_movimiento_pending_mode = None

    def _update_inventory_movimiento_overlay_geometry(self) -> None:
        backdrop = self._inventory_movimiento_backdrop
        parent = cast("MainWidget", self)
        if backdrop is None:
            return
        tab = parent.Activos
        backdrop.setGeometry(tab.rect())

        if self._inventory_movimiento_code_input is not None:
            self._inventory_movimiento_code_input.set_value("")
            self._inventory_movimiento_code_input.line.setFocus()

    @Slot(object)  # type: ignore[arg-type]
    def _on_inventory_movement_type_index_changed(self, index: int) -> None:
        """Handle movement type combo selection - manage button visibility and placeholder."""
        combo = self._inventory_movimiento_type_combo
        if combo is None:
            return

        # Check if placeholder is still selected (index -1 = placeholder)
        is_placeholder = combo.currentIndex() == -1
        current_text = combo.currentText()

        # Show/hide buttons based on selection
        if (
            hasattr(self, "_inventory_movimiento_cancel_btn")
            and self._inventory_movimiento_cancel_btn
        ):
            self._inventory_movimiento_cancel_btn.setVisible(not is_placeholder)
        if hasattr(self, "_inventory_movimiento_next_btn") and self._inventory_movimiento_next_btn:
            self._inventory_movimiento_next_btn.setVisible(not is_placeholder)

        # Handle Ingreso form visibility
        is_ingreso = current_text == "Ingreso"
        if (
            hasattr(self, "_inventory_movimiento_ingreso_container")
            and self._inventory_movimiento_ingreso_container
        ):
            self._inventory_movimiento_ingreso_container.setVisible(is_ingreso)

        # Hide lot input for Ingreso (since lot code comes from the selected lot)
        if (
            hasattr(self, "_inventory_movimiento_ingreso_lot_wrapper")
            and self._inventory_movimiento_ingreso_lot_wrapper
        ):
            is_new = getattr(self, "_inventory_movimiento_is_new_lot", False)
            self._inventory_movimiento_ingreso_lot_wrapper.setVisible(not is_ingreso or is_new)

        # Handle Salida form visibility
        is_salida = current_text in (
            "Salida",
            "Venta",
            "Merma",
            "Uso Interno",
            "Caducidad",
        )
        if (
            hasattr(self, "_inventory_movimiento_salida_container")
            and self._inventory_movimiento_salida_container
        ):
            self._inventory_movimiento_salida_container.setVisible(is_salida)
            if is_salida:
                self._render_salida_fields()

        # Handle Transferencia form visibility
        is_transferencia = current_text == "Transferencia"
        if (
            hasattr(self, "_inventory_movimiento_transferencia_container")
            and self._inventory_movimiento_transferencia_container
        ):
            self._inventory_movimiento_transferencia_container.setVisible(is_transferencia)
            if is_transferencia:
                self._render_transferencia_fields()

        # Handle Ajuste form visibility
        is_ajuste = current_text == "Ajuste"
        if (
            hasattr(self, "_inventory_movimiento_ajuste_container")
            and self._inventory_movimiento_ajuste_container
        ):
            self._inventory_movimiento_ajuste_container.setVisible(is_ajuste)
            if is_ajuste:
                self._render_ajuste_fields()

        # Adjust card height for different form types
        if self._inventory_movimiento_card:
            if is_ingreso:
                self._inventory_movimiento_card.setMinimumHeight(750)
            elif is_salida:
                self._inventory_movimiento_card.setMinimumHeight(450)
            elif is_transferencia:
                self._inventory_movimiento_card.setMinimumHeight(520)
            elif is_ajuste:
                self._inventory_movimiento_card.setMinimumHeight(700)
            else:
                self._inventory_movimiento_card.setMinimumHeight(300)

    @Slot(object)  # type: ignore[arg-type]
    def _on_no_expiry_toggled(self, checked: bool) -> None:
        """Handle 'Sin caducidad' button toggle."""
        exp_input = getattr(self, "_inventory_movimiento_expiration_input", None)
        if exp_input is None:
            return

        if checked:
            # Disable input and show "Sin caducidad" text
            exp_input.setEnabled(False)
            if hasattr(exp_input, "set_value"):
                exp_input.set_value("Sin caducidad")
        else:
            # Re-enable and clear the input
            exp_input.setEnabled(True)
            if hasattr(exp_input, "set_value"):
                exp_input.set_value("")

    def _on_inventory_edit_no_expiry_toggled(self, checked: bool) -> None:
        """Handle 'Sin caducidad' toggle inside the edit lot modal."""
        exp_input = getattr(self, "_inventory_edit_expiration_input", None)
        if exp_input is None:
            return

        if checked:
            exp_input.setEnabled(False)
            if hasattr(exp_input, "set_value"):
                exp_input.set_value("Sin caducidad")
        else:
            exp_input.setEnabled(True)
            if hasattr(exp_input, "set_value"):
                exp_input.set_value("")

    def _sync_inventory_edit_no_expiry_state(self, expiration_date: datetime | None) -> None:
        button = getattr(self, "_inventory_edit_no_expiry_btn", None)
        exp_input = getattr(self, "_inventory_edit_expiration_input", None)
        if button is None or exp_input is None:
            return
        checked = expiration_date is None
        button.blockSignals(True)
        button.setChecked(checked)
        button.blockSignals(False)
        exp_input.setEnabled(not checked)

    def _render_salida_fields(self) -> None:
        """Populate Salida form using the active lot in the sequence."""
        max_available_qty = 0
        selected_lot = self._inventory_movimiento_current_lot()
        if selected_lot is None:
            selected_lot = getattr(self, "_inventory_movimiento_selected_lot", None)
        if selected_lot is not None:
            max_available_qty = getattr(selected_lot, "quantity", 0) or 0

        # Update available quantity label
        if hasattr(self, "_inventory_movimiento_salida_available_label"):
            self._inventory_movimiento_salida_available_label.setText(
                f"Cantidad Disponible: <b>{max_available_qty}</b>"
            )

        # Set max value on quantity selector
        if (
            hasattr(self, "_inventory_movimiento_salida_qty")
            and self._inventory_movimiento_salida_qty
        ):
            current_val = self._inventory_movimiento_salida_qty.get_value()
            if max_available_qty > 0:
                self._inventory_movimiento_salida_qty.set_max_value(max_available_qty)
                # Ensure current value is valid
                if current_val > max_available_qty:
                    self._inventory_movimiento_salida_qty.set_value(max_available_qty)
            else:
                self._inventory_movimiento_salida_qty.set_max_value(0)
                self._inventory_movimiento_salida_qty.set_value(0)

    def _render_transferencia_fields(self) -> None:
        """Populate Transfer form with origin, destinations, and available quantity."""
        selected_lot = self._inventory_movimiento_current_lot()
        if selected_lot is None:
            selected_lot = getattr(self, "_inventory_movimiento_selected_lot", None)

        current_location_id = None
        current_location_name = "—"
        max_available_qty = 0

        if selected_lot:
            current_location_id = getattr(selected_lot, "location_id", None)
            current_location_name = (
                getattr(selected_lot, "location_name", "") or f"Ubicación {current_location_id}"
            )
            max_available_qty = getattr(selected_lot, "quantity", 0) or 0

        # 1. Populate Origin Location Label
        if hasattr(self, "_inventory_movimiento_transfer_origin_label"):
            self._inventory_movimiento_transfer_origin_label.setText(
                f"Ubicación Origen: <i>{current_location_name}</i>"
            )

        # 2. Populate Destination Combo (Filtering)
        if (
            hasattr(self, "_inventory_movimiento_transfer_dest_combo")
            and self._inventory_movimiento_transfer_dest_combo
        ):
            combo = self._inventory_movimiento_transfer_dest_combo
            combo.clear()
            # Do NOT add placeholder if not desired, or add it if user wants "Seleccionar..."
            # User said: "el dropdown ... no debe aparecer ... la opcion de Seleccionar ubicación destino en forma de dropdown"
            # Wait, user said "no debe aparecer la ubicacion original NI la opcion de Seleccionar..."?
            # Or "no debe aparecer la ubicacion original" AND "la opcion de Seleccionar... (as placeholder)"?
            # Typically a placeholder is good, but if user specifically asked to remove it, we remove it.
            # Re-reading: "el dropdown para elegir la nueva ubicacion no debe aparecer la ubicacion original ni la opcion de Seleccionar ubicación destino en forma de dropdown"
            # Sounds like they want clean list of OTHER locations.

            # Let's keep a placeholder but maybe make it unselectable or just select first valid option?
            # If we remove placeholder, we must select something by default.
            # Let's verify interpretation. "ni la opcion de Seleccionar ubicación destino en forma de dropdown" likely means "don't show the text 'Seleccionar ubicación destino' as an item".

            # We will NOT add the placeholder "Seleccionar ubicación destino" as an item.

            valid_destinations = []
            for loc in LocationsStore.get_locations():
                loc_id = loc.get("id")
                loc_name = loc.get("name") or f"Ubicación {loc_id}"

                # Exclude waste locations
                if "Waste" in loc_name or "waste" in loc_name.lower():
                    continue

                # Exclude current location (Origin)
                if current_location_id is not None and loc_id == current_location_id:
                    continue

                valid_destinations.append((loc_name, loc_id))

            # Sort by name
            valid_destinations.sort(key=lambda x: x[0])

            for name, lid in valid_destinations:
                combo.addItem(name, lid)

            pending_target_location_id = getattr(
                self, "_inventory_movimiento_pending_transfer_target_location_id", None
            )
            if pending_target_location_id is not None:
                idx = combo.findData(pending_target_location_id)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                self._inventory_movimiento_pending_transfer_target_location_id = None
            self._apply_pending_inventory_suggested_qty("Transferencia")
            self._apply_pending_inventory_suggested_reason("Transferencia")

        # 3. Available Quantity Label
        if hasattr(self, "_inventory_movimiento_transfer_available_label"):
            self._inventory_movimiento_transfer_available_label.setText(
                f"Cantidad Disponible: <b>{max_available_qty}</b>"
            )

        # 4. Set Quantity Selector Max
        if (
            hasattr(self, "_inventory_movimiento_transfer_qty")
            and self._inventory_movimiento_transfer_qty
        ):
            current_val = self._inventory_movimiento_transfer_qty.get_value()
            if max_available_qty > 0:
                self._inventory_movimiento_transfer_qty.set_max_value(max_available_qty)
                if current_val > max_available_qty:
                    self._inventory_movimiento_transfer_qty.set_value(max_available_qty)
            else:
                self._inventory_movimiento_transfer_qty.set_max_value(0)
                self._inventory_movimiento_transfer_qty.set_value(0)

    def _render_ajuste_fields(self) -> None:
        """Populate Ajuste form with current lot details and allow modifications."""
        selected_lot = self._inventory_movimiento_current_lot()
        if selected_lot is None:
            selected_lot = getattr(self, "_inventory_movimiento_selected_lot", None)

        # 1. Populate Location Block
        current_location_id = None
        current_location_name = "—"
        if selected_lot:
            current_location_id = selected_lot.location_id
            current_location_name = selected_lot.location_name or f"Ubicación {current_location_id}"

        if hasattr(self, "_inventory_movimiento_ajuste_origin_label"):
            self._inventory_movimiento_ajuste_origin_label.setText(
                f"Ubicación Actual: <i>{current_location_name}</i>"
            )

        # Populate Destination Combo (All locations except waste, select current)
        if (
            hasattr(self, "_inventory_movimiento_ajuste_dest_combo")
            and self._inventory_movimiento_ajuste_dest_combo
        ):
            combo = self._inventory_movimiento_ajuste_dest_combo
            combo.clear()

            # Helper to add item
            for loc in LocationsStore.get_locations():
                loc_id = loc.get("id")
                loc_name = loc.get("name") or f"Ubicación {loc_id}"

                # Exclude waste locations
                if "Waste" in loc_name or "waste" in loc_name.lower():
                    continue

                combo.addItem(loc_name, loc_id)

            # Pre-select current location
            if current_location_id is not None:
                idx = combo.findData(current_location_id)
                if idx >= 0:
                    combo.setCurrentIndex(idx)

        # 2. Populate Quantity Block
        current_qty = 0
        if selected_lot:
            if hasattr(selected_lot, "quantity"):
                current_qty = selected_lot.quantity or 0
            elif isinstance(selected_lot, dict):
                current_qty = selected_lot.get("quantity", 0)

        if hasattr(self, "_inventory_movimiento_ajuste_current_qty_label"):
            self._inventory_movimiento_ajuste_current_qty_label.setText(
                f"Cantidad Actual: <b>{current_qty}</b>"
            )

        if (
            hasattr(self, "_inventory_movimiento_ajuste_qty")
            and self._inventory_movimiento_ajuste_qty
        ):
            # Pre-fill with current quantity
            self._inventory_movimiento_ajuste_qty.set_value(current_qty)
            # Ensure it can go up or down (set realistic max if needed, e.g. 999999)
            self._inventory_movimiento_ajuste_qty.set_max_value(999999)

        # 3. Populate expiration block
        def _format_date(dt: datetime | None) -> str:
            if dt is None:
                return ""
            return dt.strftime("%d-%m-%Y")

        if selected_lot:
            if (
                hasattr(self, "_inventory_movimiento_ajuste_expiration_input")
                and self._inventory_movimiento_ajuste_expiration_input
            ):
                exp_date = getattr(selected_lot, "expiration_date", None)
                self._inventory_movimiento_ajuste_expiration_input.set_value(_format_date(exp_date))

    @Slot()
    def _on_inventory_movimiento_barcode_submitted(self) -> None:
        """Resolve barcode/SKU against backend inventory and continue flow."""
        code = (
            self._inventory_movimiento_code_input.value()
            if self._inventory_movimiento_code_input
            else ""
        )
        # Use step1 input if available and code is empty (fallback)
        if (
            not code
            and hasattr(self, "_inventory_movimiento_step1_code_input")
            and self._inventory_movimiento_step1_code_input is not None
        ):
            code = self._inventory_movimiento_step1_code_input.value()
        code = code.strip()
        if not code:
            if self._inventory_movimiento_error_label is not None:
                self._inventory_movimiento_error_label.setText("* Debes ingresar un código")
                self._inventory_movimiento_error_label.show()
            return

        self._start_inventory_movimiento_lookup(code)

    def _start_inventory_movimiento_lookup(
        self,
        code: str,
        *,
        movement_type: str | None = None,
        location_id: int | None = None,
    ) -> None:
        task = self._inventory_movimiento_lookup_task
        if task is not None and not task.done():
            return

        lookup_task = asyncio.create_task(
            self._resolve_inventory_reference_for_movimiento(
                code,
                movement_type=movement_type,
                location_id=location_id,
            )
        )
        self._inventory_movimiento_lookup_task = lookup_task

        def _cleanup(done: asyncio.Task[None]) -> None:
            if self._inventory_movimiento_lookup_task is done:
                self._inventory_movimiento_lookup_task = None

        lookup_task.add_done_callback(_cleanup)

    async def _resolve_inventory_reference_for_movimiento(
        self,
        code: str,
        *,
        movement_type: str | None = None,
        location_id: int | None = None,
    ) -> None:
        self._set_inventory_movimiento_scan_message("Buscando lotes...", visible=True)
        if self._inventory_movimiento_error_label is not None:
            self._inventory_movimiento_error_label.hide()

        try:
            resolved, fallback_error = await self._fetch_inventory_resolve_result_with_fallback(
                reference=code,
                movement_type=movement_type,
                location_id=location_id,
                include_zero=True,
                limit=200,
            )
        except Exception as exc:  # noqa: BLE001
            if self._inventory_movimiento_error_label is not None:
                self._inventory_movimiento_error_label.setText(
                    self._format_inventory_resolve_error_message(code, exc)
                )
                self._inventory_movimiento_error_label.show()
            self._set_inventory_movimiento_scan_message()
            return

        if fallback_error is not None and self._inventory_resolve_has_match(resolved):
            show_snack_label(
                cast("MainWidget", self),
                "El servidor falló al validar el código. Se usaron datos locales para continuar.",
                "warning",
            )

        matched_lots = list(resolved.results)
        if matched_lots:
            self._inventory_movimiento_matched_lots = matched_lots
            self._show_lot_selection_modal(matched_lots)
            self._set_inventory_movimiento_scan_message()
            return

        resolved_supply = resolved.resolved_supply
        if resolved_supply is not None:
            self._inventory_movimiento_is_new_lot = True
            self._inventory_movimiento_selected_lots = []
            self._inventory_movimiento_selected_lot_code = ""
            self._inventory_movimiento_selected_location_id = None
            self._inventory_movimiento_existing_batch_id = None
            synthetic_supply = InventoryItemData(
                id=resolved_supply.supply_id,
                supply_id=resolved_supply.supply_id,
                supply_name=resolved_supply.supply_name,
                sku=resolved_supply.sku,
                family_id=resolved_supply.family_id,
                supply_qty=resolved_supply.supply_qty,
                supply_unit=resolved_supply.supply_unit,
                critical_qty=None,
                batch_id=0,
                quantity=0,
                location_id=0,
                location_name=None,
                batch_code=None,
                expiration_date=None,
                days_to_expire=None,
                reserved_qty=0,
            )
            self._initiate_new_lot_inbound(synthetic_supply)
            self._set_inventory_movimiento_scan_message()
            return

        if self._inventory_movimiento_error_label is not None:
            if fallback_error is not None:
                self._inventory_movimiento_error_label.setText(
                    self._format_inventory_resolve_error_message(
                        code,
                        fallback_error,
                        attempted_local_fallback=True,
                        local_match_found=False,
                    )
                )
            else:
                self._inventory_movimiento_error_label.setText(
                    "* No se encontró insumo para ese código"
                )
            self._inventory_movimiento_error_label.show()
        self._set_inventory_movimiento_scan_message()

    @staticmethod
    def _inventory_resolve_http_status(error: object) -> int | None:
        if not isinstance(error, ServiceHTTP):
            return None
        status = getattr(error, "status_code", None)
        return status if isinstance(status, int) else None

    @staticmethod
    def _inventory_resolve_http_detail(error: object) -> str | None:
        if not isinstance(error, ServiceHTTP):
            return None
        body = getattr(error, "body", None)
        if isinstance(body, Mapping):
            for key in ("message", "detail", "error"):
                value = body.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        if isinstance(body, str) and body.strip():
            return body.strip()
        return None

    @classmethod
    def _can_use_inventory_resolve_fallback(cls, error: object) -> bool:
        if isinstance(error, (ServiceNetwork, ServiceTimeout)):
            return True
        status = cls._inventory_resolve_http_status(error)
        if status is None:
            return False
        return status in (408, 429) or 500 <= status < 600

    @staticmethod
    def _inventory_resolve_has_match(resolved: InventoryResolveResultData) -> bool:
        return bool(resolved.results) or resolved.resolved_supply is not None

    def _format_inventory_resolve_error_message(
        self,
        code: str,
        error: Exception,
        *,
        attempted_local_fallback: bool = False,
        local_match_found: bool = False,
    ) -> str:
        normalized_code = code.strip() or "sin código"
        status = self._inventory_resolve_http_status(error)
        detail = self._inventory_resolve_http_detail(error)

        if isinstance(error, ServiceTimeout):
            message = (
                f"La consulta al servidor tardó demasiado al validar el código {normalized_code}."
            )
        elif isinstance(error, ServiceNetwork):
            message = (
                f"No se pudo conectar con el servidor para validar el código {normalized_code}."
            )
        elif status == 401:
            message = "Tu sesión expiró o no tienes permisos para consultar inventario."
        elif status == 403:
            message = "No tienes permisos para consultar inventario."
        elif status == 404:
            message = "El servicio de resolución de inventario no está disponible."
        elif status == 408:
            message = (
                f"El servidor tardó demasiado en responder al validar el código {normalized_code}."
            )
        elif status == 429:
            message = "El servidor rechazó temporalmente la consulta por exceso de solicitudes."
        elif isinstance(status, int) and 500 <= status < 600:
            message = (
                f"El servidor no pudo resolver el código {normalized_code} "
                f"en este momento (HTTP {status})."
            )
        elif isinstance(status, int):
            message = f"No se pudo resolver el código {normalized_code} (HTTP {status})."
        else:
            message = f"Ocurrió un error al validar el código {normalized_code}."

        if detail and detail.lower() not in message.lower():
            message = f"{message} Detalle: {detail}."
        if attempted_local_fallback and not local_match_found:
            message = f"{message} Tampoco se encontraron coincidencias en los datos locales."
        return f"* {message}"

    async def _fetch_inventory_resolve_result_with_fallback(
        self,
        *,
        reference: str,
        movement_type: str | None = None,
        location_id: int | None = None,
        include_zero: bool = True,
        limit: int = 200,
    ) -> tuple[InventoryResolveResultData, Exception | None]:
        try:
            resolved = await self._fetch_inventory_resolve_result(
                reference=reference,
                movement_type=movement_type,
                location_id=location_id,
                include_zero=include_zero,
                limit=limit,
            )
            return resolved, None
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            if not self._can_use_inventory_resolve_fallback(exc):
                raise
            log.warning(
                "Inventory resolve failed remotely; trying local fallback "
                "(reference=%s movement_type=%s location_id=%s include_zero=%s limit=%s status=%s)",
                reference,
                movement_type,
                location_id,
                include_zero,
                limit,
                self._inventory_resolve_http_status(exc),
                exc_info=exc,
            )
            try:
                fallback_result = await _LOCAL_INVENTORY_RESOLVE_FALLBACK.resolve_inventory(
                    reference=reference,
                    movement_type=movement_type,
                    location_id=location_id,
                    include_zero=include_zero,
                    limit=limit,
                )
            except Exception:
                log.exception("Inventory resolve local fallback failed (reference=%s)", reference)
                raise exc
            log.warning(
                "Inventory resolve local fallback finished "
                "(reference=%s matches=%s resolved_supply=%s)",
                reference,
                len(fallback_result.results),
                fallback_result.resolved_supply is not None,
            )
            return fallback_result, exc

    async def _fetch_inventory_resolve_result(
        self,
        *,
        reference: str,
        movement_type: str | None = None,
        location_id: int | None = None,
        include_zero: bool = True,
        limit: int = 200,
    ) -> InventoryResolveResultData:
        query = use_resolve_inventory_query(
            reference=reference,
            movement_type=movement_type,
            location_id=location_id,
            include_zero=include_zero,
            limit=limit,
        )
        loop = asyncio.get_running_loop()
        done: asyncio.Future[object] = loop.create_future()

        def _on_updated(data: object) -> None:
            if not done.done():
                done.set_result(data)

        def _on_failed(error: object) -> None:
            if done.done():
                return
            if isinstance(error, BaseException):
                done.set_exception(error)
            else:
                done.set_exception(RuntimeError(str(error)))

        query.updated.connect(_on_updated)
        query.failed.connect(_on_failed)
        try:
            result = await done
            return cast(InventoryResolveResultData, result)
        finally:
            try:
                disconnect_updated = getattr(query.updated, "disconnect", None)
                if callable(disconnect_updated):
                    disconnect_updated(_on_updated)
            except Exception:
                pass
            try:
                disconnect_failed = getattr(query.failed, "disconnect", None)
                if callable(disconnect_failed):
                    disconnect_failed(_on_failed)
            except Exception:
                pass
            query.dispose()

    @Slot()
    def _on_movimiento_next_or_confirm(self) -> None:
        """Handle confirmation button click."""
        stack = getattr(self, "_inventory_movimiento_stack", None)
        if stack is None:
            return

        current_idx = stack.currentIndex()
        if current_idx == 0:
            self._on_inventory_movimiento_barcode_submitted()
            return

        # Step 1: Submit Form
        self._submit_inventory_movement()

    def _submit_inventory_movement(self) -> None:
        """Collects data and submits the movement for the active lot."""
        supply = self._inventory_movimiento_supply
        lots = getattr(self, "_inventory_movimiento_selected_lots", [])
        current_lot = self._inventory_movimiento_current_lot()
        total_lots = len(lots) if lots else 1
        current_step = min(getattr(self, "_inventory_movimiento_current_idx", 0) + 1, total_lots)

        mov_type = "Venta"
        if self._inventory_movimiento_type_combo is not None:
            mov_type = self._inventory_movimiento_type_combo.currentText()

        if mov_type == "Transferencia" and LicenseStore.is_local_license():
            show_snack_label(cast("MainWidget", self), "No disponible en plan local", "warning")
            return

        notes = ""
        qty = 0
        lot_code = getattr(self, "_inventory_movimiento_selected_lot_code", "")
        location_id = getattr(self, "_inventory_movimiento_selected_location_id", None)
        to_location_id = None

        if mov_type == "Ingreso":
            if (
                hasattr(self, "_inventory_movimiento_ingreso_qty")
                and self._inventory_movimiento_ingreso_qty
            ):
                qty = self._inventory_movimiento_ingreso_qty.get_value()
            if (
                hasattr(self, "_inventory_movimiento_ingreso_lot_input")
                and self._inventory_movimiento_ingreso_lot_input
            ):
                lot_code = self._inventory_movimiento_ingreso_lot_input.value()
            if (
                hasattr(self, "_inventory_movimiento_ingreso_location_combo")
                and self._inventory_movimiento_ingreso_location_combo
            ):
                location_id = self._inventory_movimiento_ingreso_location_combo.currentData()
        elif mov_type == "Transferencia":
            if (
                hasattr(self, "_inventory_movimiento_transfer_qty")
                and self._inventory_movimiento_transfer_qty
            ):
                qty = self._inventory_movimiento_transfer_qty.get_value()
            if (
                hasattr(self, "_inventory_movimiento_transfer_reason_input")
                and self._inventory_movimiento_transfer_reason_input
            ):
                notes = self._inventory_movimiento_transfer_reason_input.value()
            if (
                hasattr(self, "_inventory_movimiento_transfer_dest_combo")
                and self._inventory_movimiento_transfer_dest_combo
            ):
                to_location_id = self._inventory_movimiento_transfer_dest_combo.currentData()
        else:
            if (
                hasattr(self, "_inventory_movimiento_salida_qty")
                and self._inventory_movimiento_salida_qty
            ):
                qty = self._inventory_movimiento_salida_qty.get_value()
            if (
                hasattr(self, "_inventory_movimiento_salida_reason_input")
                and self._inventory_movimiento_salida_reason_input
            ):
                notes = self._inventory_movimiento_salida_reason_input.value()

        if not notes and (
            hasattr(self, "_inventory_movimiento_reason_input")
            and self._inventory_movimiento_reason_input
        ):
            notes = self._inventory_movimiento_reason_input.value()

        if qty <= 0:
            return

        def _on_sequence_success() -> None:
            next_idx = current_step
            if lots and next_idx < len(lots):
                self._show_inventory_movimiento_form_for_lot(next_idx)
                return
            self._on_inventory_movement_success(
                processed_count=len(lots) if len(lots) > 1 else None
            )

        try:
            if mov_type == "Ingreso":
                exp_date = None

                if self._inventory_movimiento_expiration_input and hasattr(
                    self._inventory_movimiento_expiration_input, "get_date_iso"
                ):
                    exp_date = self._inventory_movimiento_expiration_input.get_date_iso()

                if not location_id:
                    return

                is_new_lot = getattr(self, "_inventory_movimiento_is_new_lot", False)

                if is_new_lot:
                    if not lot_code:
                        if self._inventory_movimiento_error_label:
                            self._inventory_movimiento_error_label.setText(
                                "Error: El código de lote es requerido"
                            )
                            self._inventory_movimiento_error_label.show()
                        return

                    if not self._inventory_movimiento_supply:
                        if self._inventory_movimiento_error_label:
                            self._inventory_movimiento_error_label.setText(
                                "Error: Faltan datos del insumo"
                            )
                            self._inventory_movimiento_error_label.show()
                        return

                    supply = self._inventory_movimiento_supply
                    supply_id = None
                    if isinstance(supply, dict):
                        raw_supply_id = supply.get("supply_id")
                        raw_id = supply.get("id")
                    else:
                        raw_supply_id = getattr(supply, "supply_id", None)
                        raw_id = getattr(supply, "id", None)

                    for candidate in (raw_supply_id, raw_id):
                        if isinstance(candidate, int) and candidate > 0:
                            supply_id = candidate
                            break

                    if supply_id is None:
                        if self._inventory_movimiento_error_label:
                            self._inventory_movimiento_error_label.setText(
                                "Error: No se pudo identificar el insumo del catálogo"
                            )
                            self._inventory_movimiento_error_label.show()
                        return

                    from data_platform.types.supply import SupplyLotCreateRequest

                    # Arrival is implicit: the backend stamps the lot creation timestamp.
                    lot_payload: SupplyLotCreateRequest = {
                        "supply_id": supply_id,
                        "batch_code": lot_code,
                        "manufacturing_date": None,
                        "expiration_date": exp_date,
                        "status": "available",
                        "notes": notes or "Ingreso Inicial",
                        "location_id": location_id,
                        "initial_quantity": qty,
                    }

                    self._run_inventory_movement_async(
                        "create_lot",
                        lot_payload,
                        progress_message="Registrando lote",
                        current_step=1,
                        total_steps=1,
                        on_success=lambda: self._on_inventory_movement_success(),
                    )
                    return

                if current_lot is None or not getattr(current_lot, "batch_id", None):
                    if self._inventory_movimiento_error_label:
                        self._inventory_movimiento_error_label.setText(
                            "Error: Debe seleccionar un lote"
                        )
                        self._inventory_movimiento_error_label.show()
                    return

                mov_payload: SupplyMovementCreateRequest = {
                    "movement_type": "inbound",
                    "lines": [
                        {
                            "batch_id": current_lot.batch_id,
                            "quantity": qty,
                            "to_location_id": location_id,
                        }
                    ],
                    "notes": notes or "Ingreso Manual",
                }
                self._run_inventory_movement_async(
                    "create_movement",
                    mov_payload,
                    progress_message="Registrando ingreso",
                    current_step=current_step,
                    total_steps=total_lots,
                    on_success=_on_sequence_success,
                )
                return

            movement_type_map: dict[str, str] = {
                "Venta": "outbound",
                "Salida": "outbound",
                "Merma": "outbound",
                "Ajuste": "adjust",
                "Uso Interno": "outbound",
                "Caducidad": "outbound",
                "Transferencia": "transfer",
            }
            api_mov_type = movement_type_map.get(mov_type, "outbound")

            if current_lot is None or not getattr(current_lot, "batch_id", None):
                return

            if not notes:
                if mov_type == "Transferencia" and hasattr(
                    self, "_inventory_movimiento_transfer_reason_error_label"
                ):
                    self._inventory_movimiento_transfer_reason_error_label.show()
                elif hasattr(self, "_inventory_movimiento_salida_reason_error_label"):
                    self._inventory_movimiento_salida_reason_error_label.show()
                return

            if mov_type == "Transferencia" and not to_location_id:
                return

            line: SupplyMovementLine = {
                "batch_id": current_lot.batch_id,
                "quantity": qty,
            }
            if current_lot.location_id is not None:
                line["from_location_id"] = current_lot.location_id
            if to_location_id:
                line["to_location_id"] = to_location_id

            outbound_payload: SupplyMovementCreateRequest = {
                "movement_type": api_mov_type,
                "lines": [line],
                "notes": notes,
            }

            self._run_inventory_movement_async(
                "create_movement",
                outbound_payload,
                progress_message="Guardando movimiento",
                current_step=current_step,
                total_steps=total_lots,
                on_success=_on_sequence_success,
            )
        except Exception as e:
            self._on_inventory_movement_error(str(e))

    def _run_inventory_movement_async(
        self,
        action: str,
        payload: SupplyLotCreateRequest | SupplyMovementCreateRequest,
        *,
        progress_message: str = "Guardando movimiento",
        current_step: int = 1,
        total_steps: int = 1,
        on_success: Callable[[], None] | None = None,
    ) -> None:
        """Run mutation (which handles cache invalidation automatically).

        NOTE: Mutation.mutate() already manages idempotency internally,
        so we do NOT call set_idempotency() here to avoid double-token conflicts.
        Mutation.mutate() also catches BaseException internally (stores in .error),
        so we check .error after await instead of re-raising.
        """
        from typing import cast

        from data_platform.queries.supply import (
            use_create_lot_mutation,
            use_create_movement_mutation,
        )

        host = cast("MainWidget", self)
        if action == "create_movement" and not host._can_create_inventory_movement():
            show_snack_label(host, "No tienes permisos para registrar movimientos.", "error")
            return
        if action == "create_lot" and not host._can_write_inventory_batches():
            show_snack_label(host, "No tienes permisos para crear lotes.", "error")
            return

        self._show_inventory_loading_dialog(
            message=progress_message,
            current_step=current_step,
            total_steps=total_steps,
        )

        async def _task() -> None:
            try:
                if action == "create_lot":
                    mutation = use_create_lot_mutation()
                    await mutation.mutate(cast(SupplyLotCreateRequest, payload))
                    if mutation.error:
                        self._on_inventory_movement_error(str(mutation.error))
                        return

                elif action == "create_movement":
                    movement_mutation = use_create_movement_mutation()
                    await movement_mutation.mutate(cast(SupplyMovementCreateRequest, payload))
                    if movement_mutation.error:
                        self._on_inventory_movement_error(str(movement_mutation.error))
                        return

                if on_success is not None:
                    on_success()
                else:
                    self._on_inventory_movement_success(
                        processed_count=total_steps if total_steps > 1 else None
                    )
            except Exception as e:
                # Catch-all for any unexpected errors (e.g. network timeout, UI crash)
                try:
                    self._on_inventory_movement_error(str(e))
                except Exception:
                    pass
            finally:
                self._hide_inventory_loading_dialog()

        task = asyncio.create_task(_task())
        # Prevent "Task exception was never retrieved" warnings from qasync
        task.add_done_callback(lambda t: t.exception() if not t.cancelled() and t.done() else None)

    def _on_inventory_movement_success(self, *, processed_count: int | None = None) -> None:
        from gui.utils import show_snack_label

        supply = getattr(self, "_inventory_movimiento_supply", None)
        supply_name = supply.supply_name if supply else ""
        is_new = getattr(self, "_inventory_movimiento_is_new_lot", False)

        # Force close all modal overlays (bypass the "back" logic of _close_inventory_movimiento_overlay)
        if (
            hasattr(self, "_inventory_movimiento_backdrop")
            and self._inventory_movimiento_backdrop is not None
        ):
            self._inventory_movimiento_backdrop.hide()
        self._reset_inventory_movimiento_form()

        if hasattr(self, "modal"):
            self.modal.hide_with_fade()
            self.modal.clear_widgets()

        # Show success snackbar
        if is_new:
            msg = (
                f"Lote de {supply_name} registrado correctamente."
                if supply_name
                else "Lote registrado correctamente."
            )
        elif processed_count and processed_count > 1:
            msg = (
                f"{processed_count} movimientos de {supply_name} completados."
                if supply_name
                else f"{processed_count} movimientos completados."
            )
        else:
            msg = (
                f"Movimiento de {supply_name} completado."
                if supply_name
                else "Movimiento completado."
            )

        show_snack_label(cast("MainWidget", self), msg, kind="success")

        # Refresh the currently visible inventory view so active search/filter state
        # reflects the mutation result without requiring manual re-search.
        self._fetch_inventory_page(force=True)

    def _on_inventory_movement_error(self, err: str) -> None:
        if self._inventory_movimiento_error_label:
            self._inventory_movimiento_error_label.setText(f"Error: {err}")
            self._inventory_movimiento_error_label.show()

    def _on_inventory_movement_type_changed(self, text: str) -> None:
        """Handle movement type change to show/hide fields."""
        is_inbound = text == "Inbound"

        if not is_inbound:
            if (
                hasattr(self, "_inventory_movimiento_dates_container")
                and self._inventory_movimiento_dates_container is not None
            ):
                self._inventory_movimiento_dates_container.hide()
        else:
            if self._inventory_movimiento_step2_lot_input:
                current_lot = self._inventory_movimiento_step2_lot_input.value()
                if current_lot:
                    self._check_lot_existence(current_lot)

    def _on_inventory_lot_code_blur(self) -> None:
        """Check if lot exists when lot code changes (only for Inbound)."""
        if self._inventory_movimiento_type_combo is None:
            return
        if self._inventory_movimiento_type_combo.currentText() != "Inbound":
            return

        lot_code = (
            self._inventory_movimiento_step2_lot_input.value()
            if self._inventory_movimiento_step2_lot_input
            else ""
        )
        self._check_lot_existence(lot_code)

    def _check_lot_existence(self, lot_code: str) -> None:
        """If lot does not exist for this supply, show date fields."""
        normalized_lot = lot_code.strip()
        if not normalized_lot:
            return
        supply = getattr(self, "_inventory_movimiento_supply", None)
        if not supply or not supply.supply_id:
            return

        # Immediate local hint while remote resolve executes.
        exists = False
        batch_id = None
        source_rows = self._inventory_aggregate_rows_all or self._inventory_lot_rows_all
        for row in source_rows:
            if (
                row.supply_id == supply.supply_id
                and (row.batch_code or "").lower() == normalized_lot.lower()
            ):
                exists = True
                batch_id = row.batch_id
                break
        self._apply_lot_existence_state(exists=exists, batch_id=batch_id)

        running = self._inventory_movimiento_lot_exists_task
        if running is not None and not running.done():
            running.cancel()
        task = asyncio.create_task(
            self._check_lot_existence_remote(
                lot_code=normalized_lot,
                supply_id=supply.supply_id,
            )
        )
        self._inventory_movimiento_lot_exists_task = task

        def _cleanup(done: asyncio.Task[None]) -> None:
            if self._inventory_movimiento_lot_exists_task is done:
                self._inventory_movimiento_lot_exists_task = None

        task.add_done_callback(_cleanup)

    def _apply_lot_existence_state(self, *, exists: bool, batch_id: int | None) -> None:
        if exists and batch_id:
            self._inventory_movimiento_existing_batch_id = batch_id
        else:
            self._inventory_movimiento_existing_batch_id = None
        container = getattr(self, "_inventory_movimiento_dates_container", None)
        if container:
            container.hide() if exists else container.show()

    async def _check_lot_existence_remote(self, *, lot_code: str, supply_id: int) -> None:
        try:
            resolved, _ = await self._fetch_inventory_resolve_result_with_fallback(
                reference=lot_code,
                include_zero=True,
                limit=200,
            )
        except asyncio.CancelledError:
            return
        except Exception:
            return

        matched_batch_id: int | None = None
        for row in resolved.results:
            if row.supply_id != supply_id:
                continue
            if (row.batch_code or "").strip().lower() != lot_code.lower():
                continue
            matched_batch_id = row.batch_id
            break
        self._apply_lot_existence_state(
            exists=matched_batch_id is not None,
            batch_id=matched_batch_id,
        )

    def _initiate_new_lot_inbound(self, supply: InventoryItemData) -> None:
        """Setup form for creating a new lot (Inbound)."""
        self._inventory_movimiento_supply = supply

        # Populate Header
        if self._inventory_movimiento_name_label:
            self._inventory_movimiento_name_label.setText(
                f"<b>Nombre:</b> {supply.supply_name or '—'}"
            )
        if self._inventory_movimiento_sku_label:
            self._inventory_movimiento_sku_label.setText(f"<b>SKU:</b> {supply.sku or '—'}")

        is_new = getattr(self, "_inventory_movimiento_is_new_lot", False)

        # Hide location & lot labels for new lot header
        loc_lbl = getattr(self, "_inventory_movimiento_location_label", None)
        if loc_lbl is not None:
            loc_lbl.setVisible(not is_new)

        lot_lbl = getattr(self, "_inventory_movimiento_lot_label", None)
        if lot_lbl is not None:
            lot_lbl.setVisible(not is_new)

        # Update Cancel/Confirm visibility and text
        cancel_btn = getattr(self, "_inventory_movimiento_cancel_btn", None)
        if cancel_btn is not None:
            cancel_btn.setVisible(True)

        next_btn = getattr(self, "_inventory_movimiento_next_btn", None)
        if next_btn is not None:
            next_btn.setText("Registrar Lote" if is_new else "Confirmar")
            next_btn.setVisible(True)

        # Force Inbound and allow drop-down with only one option
        if self._inventory_movimiento_type_combo:
            combo = self._inventory_movimiento_type_combo
            if is_new:
                combo.blockSignals(True)
                combo.clear()
                combo.addItem("Ingreso", "inbound")
                combo.blockSignals(False)
                combo.setCurrentText("Ingreso")
                combo.setEnabled(False)
            else:
                combo.setCurrentText("Ingreso")
                combo.setEnabled(
                    False
                )  # Forced for arbitrary inbound without new lot if applicable
            self._on_inventory_movement_type_index_changed(combo.currentIndex())

        lot_wrapper = getattr(self, "_inventory_movimiento_ingreso_lot_wrapper", None)
        if lot_wrapper is not None:
            lot_wrapper.setVisible(is_new)

        dates_cont = getattr(self, "_inventory_movimiento_dates_container", None)
        if dates_cont is not None:
            dates_cont.setVisible(is_new)

        if is_new:
            lot_input = getattr(self, "_inventory_movimiento_ingreso_lot_input", None)
            if lot_input is not None:
                lot_input.set_value("")

        # Show Form
        if self._inventory_movimiento_stack:
            self._inventory_movimiento_stack.setCurrentIndex(1)
        self._set_inventory_movimiento_header(step=1)
        self._apply_pending_inventory_movement_mode()
        self._apply_pending_inventory_suggested_qty("Ingreso")
        self._apply_pending_inventory_suggested_reason("Ingreso")
        self._validate_inventory_movimiento_form()

        # Focus Lot Input
        if getattr(self, "_inventory_movimiento_ingreso_lot_input", None):
            self._inventory_movimiento_ingreso_lot_input.line.setFocus()

    def _show_lot_selection_modal(self, lots: list[InventoryItemData]) -> None:
        """Show lot selection modal for multiple lots (new Step 2)."""
        if self._inventory_movimiento_stack is None:
            return

        if lots:
            self._inventory_movimiento_supply = lots[0]

        # Ensure lot selection widget exists in stack
        if self._inventory_movimiento_lot_selection is None:
            self._inventory_movimiento_lot_selection = LotSelectionModal(
                parent=self._inventory_movimiento_stack,
                title="Seleccionar lotes para movimiento",
                subtitle="Marca los lotes a los que quieres aplicar este movimiento",
            )
            self._inventory_movimiento_lot_selection.lots_confirmed.connect(
                self._on_lot_selection_confirmed
            )
            self._inventory_movimiento_lot_selection.cancelled.connect(
                self._on_lot_selection_cancelled
            )
            self._inventory_movimiento_lot_selection.new_lot_requested.connect(
                self._open_inventory_new_lot_modal
            )
            self._inventory_movimiento_stack.addWidget(self._inventory_movimiento_lot_selection)

        # Set the lots and show
        self._apply_inventory_cached_stylesheet(
            self._inventory_movimiento_lot_selection, "lot_selection"
        )
        self._inventory_movimiento_lot_selection.card().set_subtitle(None)
        self._inventory_movimiento_lot_selection.set_table_header_visible(False)
        self._inventory_movimiento_lot_selection.set_new_lot_button_visible(True)
        self._inventory_movimiento_lot_selection.set_lots(lots)

        self._show_inventory_lot_selection_step()

    def _open_inventory_new_lot_modal(self) -> None:
        """Handle 'Nuevo' click from lot selection modal - switch to inbound form."""
        if not self._inventory_movimiento_supply:
            return

        self._inventory_movimiento_is_new_lot = True

        # Re-use the existing logic that sets up a new inbound supply form
        self._initiate_new_lot_inbound(self._inventory_movimiento_supply)

        # Enable lot typing because we are creating one
        if getattr(self, "_inventory_movimiento_ingreso_lot_input", None):
            self._inventory_movimiento_ingreso_lot_input.set_value("")
            self._inventory_movimiento_ingreso_lot_input.line.setFocus()

        # Ensure dates are visible since it's a new lot
        dates_cont = getattr(self, "_inventory_movimiento_dates_container", None)
        if dates_cont is not None:
            dates_cont.show()

    @Slot(object)  # type: ignore[arg-type]
    def _on_lot_selection_confirmed(self, selected_lots: list[InventoryItemData]) -> None:
        """Handle confirmation from lot selection modal - setup movement form."""
        if not selected_lots:
            return

        self._inventory_movimiento_selected_lots = selected_lots
        self._inventory_movimiento_current_idx = 0

        # Reset flag just in case we are coming from "Nuevo" back to standard lot selection
        self._inventory_movimiento_is_new_lot = False

        # Clean up UI from potential previous "New Lot" state (Modal 3 visual restore)
        combo = getattr(self, "_inventory_movimiento_type_combo", None)
        if combo is not None:
            combo.blockSignals(True)
            combo.clear()
            for label, value in [
                ("Ingreso", "inbound"),
                ("Salida", "outbound"),
                ("Transferencia", "transfer"),
            ]:
                combo.addItem(label, value)
            combo.blockSignals(False)
            combo.setEnabled(True)
            combo.setCurrentIndex(-1)
            # Force the visibility handler to evaluate the -1 index and collapse all containers
            self._on_inventory_movement_type_index_changed(-1)

        lot_lbl = getattr(self, "_inventory_movimiento_lot_label", None)
        if lot_lbl is not None:
            lot_lbl.show()

        loc_lbl2 = getattr(self, "_inventory_movimiento_location_label", None)
        if loc_lbl2 is not None:
            loc_lbl2.show()

        self._show_inventory_movimiento_form_for_lot(0)
        self._apply_pending_inventory_movement_mode()
        current_type = (
            self._inventory_movimiento_type_combo.currentText()
            if self._inventory_movimiento_type_combo is not None
            else ""
        )
        if current_type in {"Ingreso", "Transferencia"}:
            self._apply_pending_inventory_suggested_qty(current_type)
            self._apply_pending_inventory_suggested_reason(current_type)

    @Slot()
    def _on_lot_selection_cancelled(self) -> None:
        """Handle cancellation from lot selection - go back to scan step."""
        self._reset_inventory_movimiento_form()

    # ──────────────────────────────────────────────────────────────────────────
    # EDIT LOT OVERLAY
    # ──────────────────────────────────────────────────────────────────────────

    _inventory_edit_overlay: QWidget | None = None
    _inventory_edit_backdrop: QWidget | None = None
    _inventory_edit_card: "SectionCard | None" = None
    _inventory_edit_item: InventoryItemData | None = None
    _inventory_edit_name_label: QLabel | None = None
    _inventory_edit_sku_label: QLabel | None = None
    _inventory_edit_location_combo: QComboBox | None = None
    _inventory_edit_quantity_label: QLabel | None = None
    _inventory_edit_expiration_input: "CalendarInput | None" = None
    _inventory_edit_no_expiry_btn: QPushButton | None = None
    _inventory_edit_confirm_btn: "Button | None" = None
    # New: Sequential flow from Inventory table
    _inventory_edit_selection_modal: LotSelectionModal | None = None
    _inventory_edit_selected_lots: list[InventoryItemData] = []
    _inventory_edit_current_idx: int = 0
    _inventory_edit_prev_btn: Button | None = None

    def _find_all_lots_by_supply_id(self, supply_id: int) -> list[InventoryItemData]:
        """Find all inventory lots matching the given supply_id."""
        source_rows = self._inventory_aggregate_rows_all or self._inventory_lot_rows_all
        return [item for item in source_rows if item.supply_id == supply_id]

    def _find_lots_for_aggregate_row(
        self, aggregate_row: InventoryAggregateRow
    ) -> list[InventoryItemData]:
        if aggregate_row.supply_id is None:
            return []
        lots = self._find_all_lots_by_supply_id(aggregate_row.supply_id)
        if aggregate_row.location == "Consolidado":
            return lots
        return [
            item
            for item in lots
            if (item.location_name or str(item.location_id)) == aggregate_row.location
        ]

    def _open_inventory_edit_selection_modal(self, row: int) -> None:
        """Open lot selection modal for editing (from Inventory table)."""
        host = cast("MainWidget", self)
        if not host._can_write_inventory_batches():
            show_snack_label(host, "No tienes permisos para editar lotes.", "error")
            return
        # Get supply_id from aggregate row
        agg_row = self.inventory_aggregate_model.get_row(row)
        if agg_row is None:
            return

        supply_id = agg_row.supply_id
        if supply_id is None:
            host = cast("MainWidget", self)
            show_snack_label(host, "Insumo sin identificador de lote", "warning")
            return
        lots = self._find_lots_for_aggregate_row(agg_row)

        if not lots:
            host = cast("MainWidget", self)
            show_snack_label(host, "No se encontraron lotes para este insumo", "warning")
            return

        # Show lot selection modal
        self._show_edit_lot_selection_modal(lots)

    def _show_edit_lot_selection_modal(self, lots: list[InventoryItemData]) -> None:
        """Show lot selection modal for editing."""
        parent = cast("MainWidget", self)

        # Create selection modal if needed
        if self._inventory_edit_selection_modal is None:
            self._inventory_edit_selection_modal = LotSelectionModal(
                parent=parent.Activos,
                title="Seleccionar lotes para edición",
                subtitle="Marca los lotes a los que quieres aplicar estos cambios",
            )
            self._inventory_edit_selection_modal.lots_confirmed.connect(self._on_edit_lots_selected)
            self._inventory_edit_selection_modal.cancelled.connect(
                self._on_edit_selection_cancelled
            )

        # Set lots and show
        self._inventory_edit_selection_modal.set_new_lot_button_visible(False)
        self._inventory_edit_selection_modal.set_lots(lots)
        self._apply_inventory_cached_stylesheet(
            self._inventory_edit_selection_modal, "lot_selection"
        )

        # Resize to match standard modal size
        card_width = max(720, int(parent.width() * 0.65))
        self._inventory_edit_selection_modal.card().setFixedWidth(card_width)

        # Create backdrop if needed
        backdrop = getattr(self, "_inventory_edit_selection_backdrop", None)
        if backdrop is None:
            backdrop = QWidget(parent.Activos)
            backdrop.setObjectName("inventoryEditSelectionBackdrop")
            backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            backdrop.setStyleSheet(
                "#inventoryEditSelectionBackdrop { background-color: rgba(0, 0, 0, 0.45); }"
            )

            layout = QVBoxLayout(backdrop)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(
                self._inventory_edit_selection_modal,
                alignment=Qt.AlignmentFlag.AlignCenter,
            )

            # Backdrop click to close
            def _on_backdrop_clicked(event: QEvent) -> None:
                from PySide6.QtGui import QMouseEvent

                if not isinstance(event, QMouseEvent):
                    return
                click_global = event.globalPosition().toPoint()

                # Check bounds of the modal card
                # self._inventory_edit_selection_modal is the widget in layout
                widget = self._inventory_edit_selection_modal
                if widget is None:
                    return

                widget_top_left = widget.mapToGlobal(QPoint(0, 0))
                widget_rect = QRect(widget_top_left, widget.size())

                if widget_rect.contains(click_global):
                    return

                self._on_edit_selection_cancelled()
                event.accept()

            backdrop.mousePressEvent = _on_backdrop_clicked  # type: ignore[method-assign]

            self._inventory_edit_selection_backdrop = backdrop

        # Show
        backdrop.show()
        backdrop.raise_()
        self._update_inventory_edit_selection_overlay_geometry()

    @Slot(object)  # type: ignore[arg-type]
    def _on_edit_lots_selected(self, selected_lots: list[InventoryItemData]) -> None:
        """Handle lot selection confirmation for editing."""
        if not selected_lots:
            return

        # Hide selection modal
        backdrop = getattr(self, "_inventory_edit_selection_backdrop", None)
        if backdrop is not None:
            backdrop.hide()

        # Initialize sequential flow
        self._inventory_edit_selected_lots = selected_lots
        self._inventory_edit_current_idx = 0

        # Show first lot in edit modal
        self._show_sequential_edit_form(0)

    @Slot()
    def _on_edit_selection_cancelled(self) -> None:
        """Handle cancellation from edit lot selection."""
        backdrop = getattr(self, "_inventory_edit_selection_backdrop", None)
        if backdrop is not None:
            backdrop.hide()

    def _update_inventory_edit_selection_overlay_geometry(self) -> None:
        """Update Edit Selection modal geometry on resize."""
        backdrop = getattr(self, "_inventory_edit_selection_backdrop", None)
        parent = cast("MainWidget", self)
        if backdrop is None:
            return
        tab = parent.Activos
        backdrop.setGeometry(tab.rect())
        # Also update card width dynamically
        modal = getattr(self, "_inventory_edit_selection_modal", None)
        if modal is not None:
            card_width = max(720, int(parent.width() * 0.65))
            modal.card().setFixedWidth(card_width)

    def _show_sequential_edit_form(self, idx: int) -> None:
        """Show edit form for lot at given index with X of Y indicator."""
        if idx < 0 or idx >= len(self._inventory_edit_selected_lots):
            return

        self._inventory_edit_current_idx = idx
        lot = self._inventory_edit_selected_lots[idx]
        total = len(self._inventory_edit_selected_lots)

        # Ensure overlay exists
        self._ensure_inventory_edit_overlay()

        # Update title with progress
        if self._inventory_edit_card is not None:
            self._inventory_edit_card.set_title(f"Editar lote de insumo ({idx + 1} de {total})")
            self._inventory_edit_card.set_subtitle("Actualiza los datos del lote seleccionado")

        # Populate the form (reusing existing logic)
        self._inventory_edit_item = lot
        self._populate_inventory_edit_locations()

        if self._inventory_edit_name_label is not None:
            self._inventory_edit_name_label.setText(f"<b>Nombre:</b> {lot.supply_name or '—'}")
        if self._inventory_edit_sku_label is not None:
            self._inventory_edit_sku_label.setText(f"<b>SKU:</b> {lot.sku or '—'}")
        if self._inventory_edit_quantity_label is not None:
            self._inventory_edit_quantity_label.setText(str(lot.quantity or 0))

        # Set location
        if self._inventory_edit_location_combo is not None:
            loc_idx = self._inventory_edit_location_combo.findData(lot.location_id)
            if loc_idx >= 0:
                self._inventory_edit_location_combo.setCurrentIndex(loc_idx)

        # Set expiration date
        def _format_date(dt: datetime | None) -> str:
            if dt is None:
                return "Sin caducidad"
            return dt.strftime("%d-%m-%Y")

        if self._inventory_edit_expiration_input is not None:
            self._inventory_edit_expiration_input.set_value(_format_date(lot.expiration_date))
        self._sync_inventory_edit_no_expiry_state(lot.expiration_date)

        # Update navigation buttons
        self._update_edit_navigation_buttons()

        # Show modal
        if self._inventory_edit_backdrop is not None:
            self._inventory_edit_backdrop.show()
            self._inventory_edit_backdrop.raise_()
            self._update_inventory_edit_overlay_geometry()

    def _update_edit_navigation_buttons(self) -> None:
        """Update previous/next buttons for edit flow."""
        total = len(self._inventory_edit_selected_lots)
        idx = self._inventory_edit_current_idx

        # Show/hide Previous button
        if self._inventory_edit_prev_btn is not None:
            if idx > 0 and total > 1:
                self._inventory_edit_prev_btn.show()
            else:
                self._inventory_edit_prev_btn.hide()

        # Update confirm button text
        if self._inventory_edit_confirm_btn is not None:
            if total > 1 and idx < total - 1:
                self._inventory_edit_confirm_btn.setText("Siguiente")
            else:
                self._inventory_edit_confirm_btn.setText("Guardar cambios")

    def _ensure_inventory_edit_overlay(self) -> None:
        """Builds the vertical overlay for editing lot details."""
        parent = cast("MainWidget", self)
        if self._inventory_edit_overlay is not None:
            return

        # Backdrop
        backdrop = QWidget(parent.Activos)
        backdrop.setObjectName("inventoryEditLotBackdrop")
        backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        backdrop.setStyleSheet(
            "#inventoryEditLotBackdrop { background-color: rgba(0, 0, 0, 0.45); }"
        )
        backdrop.hide()

        # Overlay container
        overlay = QWidget(backdrop)
        overlay.setObjectName("inventoryEditLotOverlay")
        overlay.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        overlay.setMinimumSize(480, 400)
        overlay_layout = QVBoxLayout(overlay)
        overlay_layout.setContentsMargins(32, 28, 32, 28)
        overlay_layout.setSpacing(16)
        overlay_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Card (narrower than Ingreso/Salida)
        card = SectionCard(
            "Editar lote de insumo",
            "Actualiza los datos del lote seleccionado",
            parent=overlay,
        )
        card.setObjectName("inventoryEditLotCard")
        card.setFixedWidth(520)
        self._inventory_edit_card = card
        self._apply_inventory_cached_stylesheet(card, "edit_adjust")
        card_layout = card.body_layout()
        card_layout.setSpacing(12)

        # Single unified dark panel for all content
        unified_panel = QFrame(card)
        unified_panel.setObjectName("inventoryEditLotPanel")
        unified_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        panel_layout = QVBoxLayout(unified_panel)
        panel_layout.setContentsMargins(20, 16, 20, 20)
        panel_layout.setSpacing(12)

        # Header row: Name + SKU (horizontal layout)
        header_row = QHBoxLayout()
        header_row.setSpacing(16)

        self._inventory_edit_name_label = QLabel("<b>Nombre:</b> —", unified_panel)
        self._inventory_edit_name_label.setObjectName("inventoryEditLotSupplyName")
        self._inventory_edit_name_label.setWordWrap(True)

        self._inventory_edit_sku_label = QLabel("<b>SKU:</b> —", unified_panel)
        self._inventory_edit_sku_label.setObjectName("inventoryEditLotSupplySku")

        header_row.addWidget(self._inventory_edit_name_label, 1)
        header_row.addWidget(self._inventory_edit_sku_label, 0)
        panel_layout.addLayout(header_row)

        # Separator line
        separator = QFrame(unified_panel)
        separator.setObjectName("inventoryEditLotSeparator")
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(1)
        panel_layout.addWidget(separator)

        # Helper to add labeled fields
        def _add_field(label_text: str, widget: QWidget) -> None:
            block = QVBoxLayout()
            block.setContentsMargins(0, 0, 0, 0)
            block.setSpacing(4)
            label = QLabel(label_text, unified_panel)
            label.setObjectName("inventoryEditLotFieldLabel")
            block.addWidget(label)
            block.addWidget(widget)
            panel_layout.addLayout(block)

        # Location (combo)
        location_combo = QComboBox(unified_panel)
        location_combo.setObjectName("inventoryEditLotLocation")
        location_combo.setFixedHeight(40)
        _add_field("Ubicación", location_combo)

        # Quantity (read-only label)
        qty_label = QLabel("—", unified_panel)
        qty_label.setObjectName("inventoryEditLotQuantity")
        qty_label.setFixedHeight(40)
        _add_field("Cantidad (solo lectura)", qty_label)

        # Expiration date + "Sin caducidad" button
        expiration_row = QWidget(unified_panel)
        expiration_row_layout = QHBoxLayout(expiration_row)
        expiration_row_layout.setContentsMargins(0, 0, 0, 0)
        expiration_row_layout.setSpacing(10)

        expiration_input = CalendarInput(parent, "Fecha de vencimiento")
        expiration_input.setFixedHeight(52)
        expiration_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        expiration_row_layout.addWidget(expiration_input, 1)

        no_expiry_btn = QPushButton("Sin caducidad", expiration_row)
        no_expiry_btn.setObjectName("noExpiryBtn")
        no_expiry_btn.setFixedWidth(130)
        no_expiry_btn.setFixedHeight(40)
        no_expiry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        no_expiry_btn.setCheckable(True)
        no_expiry_btn.setChecked(False)
        no_expiry_btn.clicked.connect(self._on_inventory_edit_no_expiry_toggled)
        expiration_row_layout.addWidget(no_expiry_btn, 0)

        _add_field("Vencimiento", expiration_row)

        card_layout.addWidget(unified_panel)

        # Buttons row (outside the panel)
        buttons_row = QHBoxLayout()
        buttons_row.addStretch(1)
        cancel_btn = Button("Cancelar", parent=card, variant="secondary")
        confirm_btn = Button("Guardar cambios", parent=card, variant="primary")
        cancel_btn.clicked.connect(self._close_inventory_edit_overlay)

        def _on_confirm_inventory_edit() -> None:
            self._submit_inventory_edit_lot()

        confirm_btn.clicked.connect(_on_confirm_inventory_edit)
        buttons_row.addWidget(cancel_btn)
        buttons_row.addWidget(confirm_btn)
        card_layout.addLayout(buttons_row)

        overlay_layout.addWidget(card)

        root_layout = QVBoxLayout(backdrop)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.addWidget(overlay, alignment=Qt.AlignmentFlag.AlignCenter)

        # Backdrop click to close
        def _on_backdrop_clicked(event: QEvent) -> None:
            from PySide6.QtGui import QMouseEvent

            if not isinstance(event, QMouseEvent):
                return
            click_global = event.globalPosition().toPoint()
            card_top_left = card.mapToGlobal(QPoint(0, 0))
            card_rect = QRect(card_top_left, card.size())
            if card_rect.contains(click_global):
                return
            self._close_inventory_edit_overlay()
            event.accept()

        backdrop.mousePressEvent = _on_backdrop_clicked  # type: ignore[method-assign]

        # Store references
        self._inventory_edit_backdrop = backdrop
        self._inventory_edit_overlay = overlay
        self._inventory_edit_location_combo = location_combo
        self._inventory_edit_quantity_label = qty_label
        self._inventory_edit_expiration_input = expiration_input
        self._inventory_edit_no_expiry_btn = no_expiry_btn
        self._inventory_edit_confirm_btn = confirm_btn

        if hasattr(parent, "theme_manager"):
            self._on_inventory_theme_changed(parent.theme_manager.theme)

    def _populate_inventory_edit_locations(self) -> None:
        """Fill location combo from LocationsStore."""
        combo = self._inventory_edit_location_combo
        if combo is None:
            return
        combo.clear()
        combo.setPlaceholderText("Seleccionar ubicación")
        combo.setCurrentIndex(-1)  # Show placeholder by default
        for loc in LocationsStore.get_locations():
            loc_id = loc.get("id")
            loc_name = loc.get("name") or f"Ubicación {loc_id}"
            # Skip Waste locations
            if "Waste" in loc_name or "waste" in loc_name.lower():
                continue
            combo.addItem(loc_name, loc_id)

    def _open_inventory_edit_lot_modal(self, row: int) -> None:
        """Open edit modal for the given row index."""
        host = cast("MainWidget", self)
        if not host._can_write_inventory_batches():
            show_snack_label(host, "No tienes permisos para editar lotes.", "error")
            return
        self._ensure_inventory_edit_overlay()
        item = self.inventory_lot_model.get_row(row)
        if item is None:
            return

        self._inventory_edit_item = item
        self._populate_inventory_edit_locations()

        # Populate fields
        if self._inventory_edit_name_label is not None:
            self._inventory_edit_name_label.setText(f"<b>Nombre:</b> {item.supply_name or '—'}")
        if self._inventory_edit_sku_label is not None:
            self._inventory_edit_sku_label.setText(f"<b>SKU:</b> {item.sku or '—'}")
        if self._inventory_edit_quantity_label is not None:
            self._inventory_edit_quantity_label.setText(str(item.quantity or 0))

        # Set location
        if self._inventory_edit_location_combo is not None:
            idx = self._inventory_edit_location_combo.findData(item.location_id)
            if idx >= 0:
                self._inventory_edit_location_combo.setCurrentIndex(idx)
            else:
                self._inventory_edit_location_combo.setCurrentIndex(0)

        # Set dates (calendar inputs expect dd-mm-yyyy)
        def _format_date(dt: datetime | None) -> str:
            if dt is None:
                return "Sin caducidad"
            return dt.strftime("%d-%m-%Y")

        if self._inventory_edit_expiration_input is not None:
            self._inventory_edit_expiration_input.set_value(_format_date(item.expiration_date))
        self._sync_inventory_edit_no_expiry_state(item.expiration_date)

        # Show modal
        self._apply_inventory_cached_stylesheet(self._inventory_edit_card, "edit_adjust")
        if self._inventory_edit_backdrop is not None:
            self._inventory_edit_backdrop.show()
            self._inventory_edit_backdrop.raise_()
            self._update_inventory_edit_overlay_geometry()

    @Slot()
    def _close_inventory_edit_overlay(self) -> None:
        if self._inventory_edit_backdrop is not None:
            self._inventory_edit_backdrop.hide()
        self._inventory_edit_item = None
        self._inventory_edit_selected_lots = []
        self._inventory_edit_current_idx = 0

    def _update_inventory_edit_overlay_geometry(self) -> None:
        backdrop = self._inventory_edit_backdrop
        parent = cast("MainWidget", self)
        if backdrop is None:
            return
        tab = parent.Activos
        backdrop.setGeometry(tab.rect())

    @qasync.asyncSlot()
    async def _submit_inventory_edit_lot(self) -> None:
        """Validate and save lot changes via API."""
        host = cast("MainWidget", self)
        if not host._can_write_inventory_batches():
            show_snack_label(host, "No tienes permisos para editar lotes.", "error")
            return
        item = self._inventory_edit_item
        if item is None or not getattr(item, "batch_id", None):
            show_snack_label(host, "No hay lote seleccionado", "warning")
            return

        # Get expiration date
        expiration = ""
        if self._inventory_edit_expiration_input is not None:
            expiration = self._inventory_edit_expiration_input.value().strip()

        # Convert to ISO format for API
        no_expiry_btn = getattr(self, "_inventory_edit_no_expiry_btn", None)
        wants_no_expiry = (
            bool(getattr(no_expiry_btn, "isChecked", lambda: False)())
            or expiration == "Sin caducidad"
        )
        expiration_iso = (
            None if wants_no_expiry else self._ddmmyyyy_to_iso(expiration) if expiration else None
        )
        total = len(self._inventory_edit_selected_lots) or 1
        current_step = min(self._inventory_edit_current_idx + 1, total)

        # Disable button during request
        if self._inventory_edit_confirm_btn is not None:
            self._inventory_edit_confirm_btn.setEnabled(False)

        try:
            from data_platform.queries.supply import use_update_batch_mutation
            from data_platform.types.supply import SupplyBatchUpdateRequest

            self._show_inventory_loading_dialog(
                message="Guardando cambios del lote",
                current_step=current_step,
                total_steps=total,
            )

            payload: SupplyBatchUpdateRequest = {}
            if wants_no_expiry:
                payload["expiration_date"] = None
            elif expiration_iso:
                payload["expiration_date"] = expiration_iso

            if payload:
                mutation = use_update_batch_mutation()
                await mutation.mutate((item.batch_id, payload))
                if mutation.error:
                    raise mutation.error

            next_idx = self._inventory_edit_current_idx + 1
            if total > 1 and next_idx < total:
                self._show_sequential_edit_form(next_idx)
            else:
                msg = (
                    f"{total} lotes procesados correctamente."
                    if total > 1
                    else "Lote actualizado correctamente."
                )
                show_snack_label(host, msg, "success")
                self._close_inventory_edit_overlay()
                self._fetch_inventory_page(force=True)
        except Exception as exc:
            show_snack_label(host, f"Error al actualizar lote: {exc}", "error")
        finally:
            self._hide_inventory_loading_dialog()
            if self._inventory_edit_confirm_btn is not None:
                self._inventory_edit_confirm_btn.setEnabled(True)

    # ──────────────────────────────────────────────────────────────────────────
    # ADJUST QUANTITY OVERLAY
    # ──────────────────────────────────────────────────────────────────────────

    _inventory_adjust_overlay: QWidget | None = None
    _inventory_adjust_backdrop: QWidget | None = None
    _inventory_adjust_card: "SectionCard | None" = None
    _inventory_adjust_item: InventoryItemData | None = None
    _inventory_adjust_name_label: QLabel | None = None
    _inventory_adjust_sku_label: QLabel | None = None
    _inventory_adjust_current_qty_label: QLabel | None = None
    _inventory_adjust_quantity_pill: "QuantityPill | None" = None
    _inventory_adjust_confirm_btn: "Button | None" = None
    # New: Sequential flow from Inventory table
    _inventory_adjust_selection_modal: LotSelectionModal | None = None
    _inventory_adjust_selected_lots: list[InventoryItemData] = []
    _inventory_adjust_current_idx: int = 0
    _inventory_adjust_prev_btn: Button | None = None

    def _open_inventory_adjust_selection_modal(self, row: int) -> None:
        """Open lot selection modal for adjusting (from Inventory table)."""
        host = cast("MainWidget", self)
        if not host._can_write_inventory_batches():
            show_snack_label(host, "No tienes permisos para ajustar lotes.", "error")
            return
        # Get supply_id from aggregate row
        agg_row = self.inventory_aggregate_model.get_row(row)
        if agg_row is None:
            return

        supply_id = agg_row.supply_id
        if supply_id is None:
            host = cast("MainWidget", self)
            show_snack_label(host, "Insumo sin identificador de lote", "warning")
            return
        lots = self._find_lots_for_aggregate_row(agg_row)

        if not lots:
            host = cast("MainWidget", self)
            show_snack_label(host, "No se encontraron lotes para este insumo", "warning")
            return

        # Show lot selection modal
        self._show_adjust_lot_selection_modal(lots)

    def _show_adjust_lot_selection_modal(self, lots: list[InventoryItemData]) -> None:
        """Show lot selection modal for adjusting."""
        parent = cast("MainWidget", self)

        # Create selection modal if needed
        if self._inventory_adjust_selection_modal is None:
            self._inventory_adjust_selection_modal = LotSelectionModal(
                parent=parent.Activos,
                title="Seleccionar lotes para ajuste",
                subtitle="Marca los lotes a los que quieres ajustar la cantidad",
            )
            self._inventory_adjust_selection_modal.lots_confirmed.connect(
                self._on_adjust_lots_selected
            )
            self._inventory_adjust_selection_modal.cancelled.connect(
                self._on_adjust_selection_cancelled
            )

        # Set lots and show
        self._inventory_adjust_selection_modal.set_new_lot_button_visible(False)
        self._inventory_adjust_selection_modal.set_lots(lots)
        self._apply_inventory_cached_stylesheet(
            self._inventory_adjust_selection_modal, "lot_selection"
        )

        # Resize to match standard modal size
        card_width = max(720, int(parent.width() * 0.65))
        self._inventory_adjust_selection_modal.card().setFixedWidth(card_width)

        # Create backdrop if needed
        backdrop = getattr(self, "_inventory_adjust_selection_backdrop", None)
        if backdrop is None:
            backdrop = QWidget(parent.Activos)
            backdrop.setObjectName("inventoryAdjustSelectionBackdrop")
            backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            backdrop.setStyleSheet(
                "#inventoryAdjustSelectionBackdrop { background-color: rgba(0, 0, 0, 0.45); }"
            )

            layout = QVBoxLayout(backdrop)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(
                self._inventory_adjust_selection_modal,
                alignment=Qt.AlignmentFlag.AlignCenter,
            )

            # Backdrop click to close
            def _on_backdrop_clicked(event: QEvent) -> None:
                from PySide6.QtGui import QMouseEvent

                if not isinstance(event, QMouseEvent):
                    return
                click_global = event.globalPosition().toPoint()

                # Check bounds
                widget = self._inventory_adjust_selection_modal
                if widget is None:
                    return

                widget_top_left = widget.mapToGlobal(QPoint(0, 0))
                widget_rect = QRect(widget_top_left, widget.size())

                if widget_rect.contains(click_global):
                    return

                self._on_adjust_selection_cancelled()
                event.accept()

            backdrop.mousePressEvent = _on_backdrop_clicked  # type: ignore[method-assign]

            self._inventory_adjust_selection_backdrop = backdrop

        # Show
        backdrop.show()
        backdrop.raise_()
        self._update_inventory_adjust_selection_overlay_geometry()

    @Slot(object)  # type: ignore[arg-type]
    def _on_adjust_lots_selected(self, selected_lots: list[InventoryItemData]) -> None:
        """Handle lot selection confirmation for adjusting."""
        if not selected_lots:
            return

        # Hide selection modal
        backdrop = getattr(self, "_inventory_adjust_selection_backdrop", None)
        if backdrop is not None:
            backdrop.hide()

        # Initialize sequential flow
        self._inventory_adjust_selected_lots = selected_lots
        self._inventory_adjust_current_idx = 0

        # Show first lot in adjust modal
        self._show_sequential_adjust_form(0)

    @Slot()
    def _on_adjust_selection_cancelled(self) -> None:
        """Handle cancellation from adjust lot selection."""
        backdrop = getattr(self, "_inventory_adjust_selection_backdrop", None)
        if backdrop is not None:
            backdrop.hide()

    def _update_inventory_adjust_selection_overlay_geometry(self) -> None:
        """Update Adjust Selection modal geometry on resize."""
        backdrop = getattr(self, "_inventory_adjust_selection_backdrop", None)
        parent = cast("MainWidget", self)
        if backdrop is None:
            return
        tab = parent.Activos
        backdrop.setGeometry(tab.rect())
        # Also update card width dynamically
        modal = getattr(self, "_inventory_adjust_selection_modal", None)
        if modal is not None:
            card_width = max(720, int(parent.width() * 0.65))
            modal.card().setFixedWidth(card_width)

    def _show_sequential_adjust_form(self, idx: int) -> None:
        """Show adjust form for lot at given index with X of Y indicator."""
        if idx < 0 or idx >= len(self._inventory_adjust_selected_lots):
            return

        self._inventory_adjust_current_idx = idx
        lot = self._inventory_adjust_selected_lots[idx]
        total = len(self._inventory_adjust_selected_lots)

        # Ensure overlay exists
        self._ensure_inventory_adjust_overlay()

        # Update title with progress
        if self._inventory_adjust_card is not None:
            self._inventory_adjust_card.set_title(f"Ajustar cantidad ({idx + 1} de {total})")
            self._inventory_adjust_card.set_subtitle("Modifica la cantidad del lote seleccionado")

        # Populate the form
        self._inventory_adjust_item = lot

        if self._inventory_adjust_name_label is not None:
            self._inventory_adjust_name_label.setText(f"<b>Nombre:</b> {lot.supply_name or '—'}")
        if self._inventory_adjust_sku_label is not None:
            self._inventory_adjust_sku_label.setText(f"<b>SKU:</b> {lot.sku or '—'}")
        if self._inventory_adjust_current_qty_label is not None:
            self._inventory_adjust_current_qty_label.setText(
                f"<b>Cantidad Actual:</b> {lot.quantity or 0}"
            )
        qty_selector = getattr(self, "_inventory_adjust_qty_selector", None)
        if qty_selector is not None and hasattr(qty_selector, "set_value"):
            qty_selector.set_value(lot.quantity or 0)

        # Update navigation buttons
        self._update_adjust_navigation_buttons()

        # Show modal
        if self._inventory_adjust_backdrop is not None:
            self._inventory_adjust_backdrop.show()
            self._inventory_adjust_backdrop.raise_()
            self._update_inventory_adjust_overlay_geometry()

    def _update_adjust_navigation_buttons(self) -> None:
        """Update previous/next buttons for adjust flow."""
        total = len(self._inventory_adjust_selected_lots)
        idx = self._inventory_adjust_current_idx

        # Show/hide Previous button
        if self._inventory_adjust_prev_btn is not None:
            if idx > 0 and total > 1:
                self._inventory_adjust_prev_btn.show()
            else:
                self._inventory_adjust_prev_btn.hide()

        # Update confirm button text
        if self._inventory_adjust_confirm_btn is not None:
            if total > 1 and idx < total - 1:
                self._inventory_adjust_confirm_btn.setText("Siguiente")
            else:
                self._inventory_adjust_confirm_btn.setText("Guardar cambios")

    def _ensure_inventory_adjust_overlay(self) -> None:
        """Builds the vertical overlay for adjusting lot quantity."""
        parent = cast("MainWidget", self)
        if self._inventory_adjust_overlay is not None:
            return

        # Backdrop (transparent like Edit modal)
        backdrop = QWidget(parent.Activos)
        backdrop.setObjectName("inventoryAdjustLotBackdrop")
        backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        backdrop.setStyleSheet(
            "#inventoryAdjustLotBackdrop { background-color: rgba(0, 0, 0, 0.45); }"
        )
        backdrop.hide()

        # Overlay container
        overlay = QWidget(backdrop)
        overlay.setObjectName("inventoryAdjustLotOverlay")
        overlay.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        overlay.setMinimumSize(420, 320)
        overlay_layout = QVBoxLayout(overlay)
        overlay_layout.setContentsMargins(32, 28, 32, 28)
        overlay_layout.setSpacing(16)
        overlay_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Card (narrow vertical)
        card = SectionCard(
            "Ajustar cantidad",
            "Modifica la cantidad del lote seleccionado",
            parent=overlay,
        )
        card.setObjectName("inventoryAdjustLotCard")
        card.setFixedWidth(480)
        self._inventory_adjust_card = card
        self._apply_inventory_cached_stylesheet(card, "edit_adjust")
        card_layout = card.body_layout()
        card_layout.setSpacing(12)

        # Single unified dark panel for all content
        unified_panel = QFrame(card)
        unified_panel.setObjectName("inventoryAdjustLotPanel")
        unified_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        panel_layout = QVBoxLayout(unified_panel)
        panel_layout.setContentsMargins(20, 16, 20, 20)
        panel_layout.setSpacing(14)

        # Header row: Name + SKU (horizontal layout)
        header_row = QHBoxLayout()
        header_row.setSpacing(16)

        self._inventory_adjust_name_label = QLabel("<b>Nombre:</b> —", unified_panel)
        self._inventory_adjust_name_label.setObjectName("inventoryAdjustLotSupplyName")
        self._inventory_adjust_name_label.setWordWrap(True)

        self._inventory_adjust_sku_label = QLabel("<b>SKU:</b> —", unified_panel)
        self._inventory_adjust_sku_label.setObjectName("inventoryAdjustLotSupplySku")

        header_row.addWidget(self._inventory_adjust_name_label, 1)
        header_row.addWidget(self._inventory_adjust_sku_label, 0)
        panel_layout.addLayout(header_row)

        # Separator line
        separator = QFrame(unified_panel)
        separator.setObjectName("inventoryAdjustLotSeparator")
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(1)
        panel_layout.addWidget(separator)

        # Current quantity (read-only) - single line format
        self._inventory_adjust_current_qty_label = QLabel(
            "<b>Cantidad Actual:</b> —", unified_panel
        )
        self._inventory_adjust_current_qty_label.setObjectName("inventoryAdjustLotCurrentQty")
        panel_layout.addWidget(self._inventory_adjust_current_qty_label)

        # New quantity (QuantitySelectorWidget)
        self._inventory_adjust_qty_selector = QuantitySelectorWidget(unified_panel)
        self._inventory_adjust_qty_selector.setObjectName("inventoryAdjustLotQuantity")
        self._inventory_adjust_qty_selector.set_title("Nueva cantidad")
        panel_layout.addWidget(self._inventory_adjust_qty_selector)

        card_layout.addWidget(unified_panel)

        # Buttons row (outside the panel)
        buttons_row = QHBoxLayout()
        buttons_row.addStretch(1)
        cancel_btn = Button("Cancelar", parent=card, variant="secondary")
        confirm_btn = Button("Guardar cambios", parent=card, variant="primary")
        cancel_btn.clicked.connect(self._close_inventory_adjust_overlay)

        def _on_confirm_inventory_adjust() -> None:
            self._submit_inventory_adjust()

        confirm_btn.clicked.connect(_on_confirm_inventory_adjust)
        buttons_row.addWidget(cancel_btn)
        buttons_row.addWidget(confirm_btn)
        card_layout.addLayout(buttons_row)

        overlay_layout.addWidget(card)

        root_layout = QVBoxLayout(backdrop)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.addWidget(overlay, alignment=Qt.AlignmentFlag.AlignCenter)

        # Backdrop click to close
        def _on_backdrop_clicked(event: QEvent) -> None:
            from PySide6.QtGui import QMouseEvent

            if not isinstance(event, QMouseEvent):
                return
            click_global = event.globalPosition().toPoint()
            card_top_left = card.mapToGlobal(QPoint(0, 0))
            card_rect = QRect(card_top_left, card.size())
            if card_rect.contains(click_global):
                return
            self._close_inventory_adjust_overlay()
            event.accept()

        backdrop.mousePressEvent = _on_backdrop_clicked  # type: ignore[method-assign]

        # Store references
        self._inventory_adjust_backdrop = backdrop
        self._inventory_adjust_overlay = overlay
        self._inventory_adjust_confirm_btn = confirm_btn

        if hasattr(parent, "theme_manager"):
            self._on_inventory_theme_changed(parent.theme_manager.theme)

    def _open_inventory_adjust_modal(self, row: int) -> None:
        """Open adjust modal for the given row index."""
        host = cast("MainWidget", self)
        if not host._can_write_inventory_batches():
            show_snack_label(host, "No tienes permisos para ajustar lotes.", "error")
            return
        self._ensure_inventory_adjust_overlay()
        item = self.inventory_lot_model.get_row(row)
        if item is None:
            return

        self._inventory_adjust_item = item

        # Populate fields
        if self._inventory_adjust_name_label is not None:
            self._inventory_adjust_name_label.setText(f"<b>Nombre:</b> {item.supply_name or '—'}")
        if self._inventory_adjust_sku_label is not None:
            self._inventory_adjust_sku_label.setText(f"<b>SKU:</b> {item.sku or '—'}")
        if self._inventory_adjust_current_qty_label is not None:
            self._inventory_adjust_current_qty_label.setText(
                f"<b>Cantidad Actual:</b> {item.quantity or 0}"
            )
        if getattr(self, "_inventory_adjust_qty_selector", None) is not None:
            self._inventory_adjust_qty_selector.set_value(item.quantity or 0)

        # Show modal
        self._apply_inventory_cached_stylesheet(self._inventory_adjust_card, "edit_adjust")
        if self._inventory_adjust_backdrop is not None:
            self._inventory_adjust_backdrop.show()
            self._inventory_adjust_backdrop.raise_()
            self._update_inventory_adjust_overlay_geometry()

    @Slot()
    def _close_inventory_adjust_overlay(self) -> None:
        if self._inventory_adjust_backdrop is not None:
            self._inventory_adjust_backdrop.hide()
        self._inventory_adjust_item = None
        self._inventory_adjust_selected_lots = []
        self._inventory_adjust_current_idx = 0

    def _update_inventory_adjust_overlay_geometry(self) -> None:
        backdrop = self._inventory_adjust_backdrop
        parent = cast("MainWidget", self)
        if backdrop is None:
            return
        tab = parent.Activos
        backdrop.setGeometry(tab.rect())

    @qasync.asyncSlot()
    async def _submit_inventory_adjust(self) -> None:
        """Validate and save quantity adjustment."""
        host = cast("MainWidget", self)
        if not host._can_write_inventory_batches():
            show_snack_label(host, "No tienes permisos para ajustar lotes.", "error")
            return
        if not host._can_create_inventory_movement():
            show_snack_label(
                host,
                "No tienes permisos para registrar movimientos de ajuste.",
                "error",
            )
            return
        item = self._inventory_adjust_item
        if item is None or not getattr(item, "batch_id", None):
            show_snack_label(host, "No hay lote seleccionado", "warning")
            return

        # Get new quantity
        new_qty = 0
        if getattr(self, "_inventory_adjust_qty_selector", None) is not None:
            new_qty = self._inventory_adjust_qty_selector.get_value()

        current_qty = item.quantity or 0
        if new_qty == current_qty:
            show_snack_label(host, "La cantidad no ha cambiado", "warning")
            return

        if new_qty < 0:
            show_snack_label(host, "La cantidad no puede ser negativa", "warning")
            return
        reserved_qty = item.reserved_qty or 0
        if reserved_qty and new_qty < reserved_qty:
            show_snack_label(
                host,
                f"La cantidad no puede ser menor al stock reservado ({reserved_qty}).",
                "warning",
            )
            return

        total = len(self._inventory_adjust_selected_lots) or 1
        current_step = min(self._inventory_adjust_current_idx + 1, total)

        # Disable button during request
        if self._inventory_adjust_confirm_btn is not None:
            self._inventory_adjust_confirm_btn.setEnabled(False)

        try:
            from data_platform.queries.supply import use_create_movement_mutation

            self._show_inventory_loading_dialog(
                message="Guardando ajuste del lote",
                current_step=current_step,
                total_steps=total,
            )

            delta = new_qty - current_qty
            payload: SupplyMovementCreateRequest | None = None

            if delta > 0:
                line: SupplyMovementLine = {
                    "batch_id": item.batch_id,
                    "quantity": delta,
                }
                if item.location_id is not None:
                    line["to_location_id"] = item.location_id
                payload = {
                    "movement_type": "inbound",
                    "lines": [line],
                    "notes": f"Ajuste manual: {current_qty} → {new_qty}",
                }
            elif delta < 0:
                line = {
                    "batch_id": item.batch_id,
                    "quantity": abs(delta),
                }
                if item.location_id is not None:
                    line["from_location_id"] = item.location_id
                payload = {
                    "movement_type": "adjust",
                    "lines": [line],
                    "notes": f"Ajuste manual: {current_qty} → {new_qty}",
                }

            if payload is not None:
                mutation = use_create_movement_mutation()
                await mutation.mutate(payload)
                if mutation.error:
                    raise mutation.error

            next_idx = self._inventory_adjust_current_idx + 1
            if total > 1 and next_idx < total:
                self._show_sequential_adjust_form(next_idx)
            else:
                msg = (
                    f"{total} lotes ajustados correctamente."
                    if total > 1
                    else f"Cantidad ajustada: {current_qty} → {new_qty}"
                )
                show_snack_label(host, msg, "success")
                self._close_inventory_adjust_overlay()
                self._fetch_inventory_page(force=True)

        except Exception as exc:
            show_snack_label(host, f"Error al ajustar cantidad: {exc}", "error")
        finally:
            self._hide_inventory_loading_dialog()
            if self._inventory_adjust_confirm_btn is not None:
                self._inventory_adjust_confirm_btn.setEnabled(True)

    def update_inventory_rows(
        self,
        rows: List[InventoryItemData],
        *,
        append: bool = False,
        source: str | None = None,
    ) -> None:
        inserted = False
        target_source = source or self._inventory_view_mode
        if target_source == "aggregate":
            if append:
                self._inventory_aggregate_rows_all.extend(rows)
            else:
                self._inventory_aggregate_rows_all = list(rows)
        else:
            if append:
                self._inventory_lot_rows_all.extend(rows)
            else:
                self._inventory_lot_rows_all = list(rows)
        if hasattr(self, "_seed_supply_from_inventory"):
            seed_supply = cast(
                Callable[[List[InventoryItemData]], bool],
                getattr(self, "_seed_supply_from_inventory"),
            )
            inserted = seed_supply(rows)
        self._apply_inventory_filters_inventory()
        if inserted and hasattr(self, "_apply_supply_filters_supply"):
            apply_supply_filters = cast(
                Callable[[], None], getattr(self, "_apply_supply_filters_supply")
            )
            apply_supply_filters()

    def _apply_inventory_filters_inventory(self) -> None:
        rows = self._inventory_base_rows_for_view()
        self._inventory_rows_all = list(rows)
        if self._inventory_view_mode == "lots":
            rows = self._apply_inventory_lot_focus(rows)
        self._inventory_filtered_rows = rows
        self._refresh_inventory_views()

    def _clear_inventory_lot_focus(self) -> bool:
        had_focus = (
            self._inventory_lot_focus_supply_id is not None
            or self._inventory_lot_focus_location_id is not None
        )
        self._inventory_lot_focus_supply_id = None
        self._inventory_lot_focus_location_id = None
        return had_focus

    def _set_inventory_lot_focus(
        self,
        *,
        supply_id: int | None,
        location_id: int | None,
    ) -> None:
        self._inventory_lot_focus_supply_id = supply_id
        self._inventory_lot_focus_location_id = location_id

    def _apply_inventory_lot_focus(self, rows: List[InventoryItemData]) -> List[InventoryItemData]:
        supply_id = getattr(self, "_inventory_lot_focus_supply_id", None)
        if supply_id is None:
            return list(rows)
        focused_rows = [item for item in rows if item.supply_id == supply_id]
        location_id = getattr(self, "_inventory_lot_focus_location_id", None)
        if location_id is None:
            return focused_rows
        return [item for item in focused_rows if item.location_id == location_id]

    def _sorted_inventory_lot_rows(self, rows: List[InventoryItemData]) -> List[InventoryItemData]:
        ordered_rows = list(rows)
        order_by = getattr(self, "_inventory_lot_order_by", None)
        if order_by is None:
            return ordered_rows
        descending = order_by.startswith("-")
        field = order_by[1:] if descending else order_by
        if field == "expiration_date":
            if descending:
                return sorted(
                    ordered_rows,
                    key=lambda item: (
                        item.expiration_date is not None,
                        item.expiration_date or datetime.min,
                    ),
                    reverse=True,
                )
            return sorted(
                ordered_rows,
                key=lambda item: (
                    item.expiration_date is None,
                    item.expiration_date or datetime.max,
                ),
            )
        key_map = {
            "name": lambda item: str(item.supply_name or "").casefold(),
            "batch_code": lambda item: str(item.batch_code or "").casefold(),
            "location_name": lambda item: str(item.location_name or "").casefold(),
            "quantity": lambda item: item.quantity or 0,
        }
        sort_key = key_map.get(field)
        if sort_key is None:
            return ordered_rows
        return sorted(ordered_rows, key=sort_key, reverse=descending)

    def _sorted_inventory_aggregate_rows(
        self, rows: List[InventoryAggregateRow]
    ) -> List[InventoryAggregateRow]:
        ordered_rows = list(rows)
        section = getattr(self, "_inventory_aggregate_sort_section", -1)
        if section < 0:
            return ordered_rows
        descending = (
            getattr(self, "_inventory_aggregate_sort_order", Qt.SortOrder.AscendingOrder)
            == Qt.SortOrder.DescendingOrder
        )
        key_map = {
            0: lambda row: row.product.casefold(),
            1: lambda row: row.sku.casefold(),
            2: lambda row: row.location.casefold(),
            3: lambda row: row.total_available,
            4: lambda row: row.lot_count,
        }
        sort_key = key_map.get(section)
        if sort_key is None:
            return ordered_rows
        return sorted(ordered_rows, key=sort_key, reverse=descending)

    def _refresh_inventory_views(self) -> None:
        lot_rows = self._sorted_inventory_lot_rows(self._inventory_filtered_rows)
        aggregate_rows = self._sorted_inventory_aggregate_rows(
            self._aggregate_inventory(self._inventory_filtered_rows)
        )
        if self._inventory_view_mode == "aggregate":
            self._inventory_total_count = len(aggregate_rows)
            total_pages = self._inventory_total_pages()
            self._inventory_visual_page = min(max(1, self._inventory_visual_page), total_pages)
            start = (self._inventory_visual_page - 1) * self._inventory_visual_page_size
            end = start + self._inventory_visual_page_size
            visible_aggregate_rows = aggregate_rows[start:end]
        else:
            visible_aggregate_rows = aggregate_rows
        self.inventory_aggregate_model.set_rows(visible_aggregate_rows)
        self.inventory_lot_model.set_rows(lot_rows)
        self._apply_inventory_column_sizes()
        is_aggregate = self._inventory_view_mode == "aggregate"
        self.inventory_tables.table_aggregate.setVisible(is_aggregate)
        self.inventory_tables.table_lots.setVisible(not is_aggregate)
        self._update_inventory_empty_state()
        self._update_inventory_sort_indicators()
        self._update_inventory_detail_card()

        self._update_inventory_pagination_controls()

    def _update_inventory_empty_state(self) -> None:
        stack = getattr(self, "inventory_tables_stack", None)
        tables = getattr(self, "inventory_tables", None)
        empty = getattr(self, "inventory_empty_state", None)
        if not isinstance(stack, QStackedWidget):
            return
        if not isinstance(tables, QWidget) or not isinstance(empty, QWidget):
            return
        has_rows = bool(getattr(self, "_inventory_filtered_rows", []))
        is_loading = bool(getattr(self, "_inventory_page_loading", False))
        loaded_once = bool(getattr(self, "_inventory_loaded_once", False))
        stack.setCurrentWidget(empty if loaded_once and not is_loading and not has_rows else tables)

    def _update_inventory_empty_state_icon(self, theme: ThemeDefinition) -> None:
        icon_label = getattr(self, "inventory_empty_icon", None)
        if not isinstance(icon_label, QLabel):
            return
        icon = build_help_outline_icon(
            theme.colors.text_secondary,
            QSize(52, 52),
            device_pixel_ratio=max(1.0, float(icon_label.devicePixelRatioF())),
        )
        if icon is None:
            icon_label.clear()
            return
        icon_label.setPixmap(icon.pixmap(QSize(52, 52)))

    def _on_inventory_selection_changed(self, *_: object) -> None:
        self._update_inventory_detail_card()

    def _current_selected_inventory_payload(self) -> dict[str, object] | None:
        if self._inventory_view_mode == "lots":
            table = getattr(self.inventory_tables, "table_lots", None)
            model = getattr(self, "inventory_lot_model", None)
            kind = "lots"
        else:
            table = getattr(self.inventory_tables, "table_aggregate", None)
            model = getattr(self, "inventory_aggregate_model", None)
            kind = "aggregate"
        if not isinstance(table, QTableView):
            return None
        selection = table.selectionModel()
        if selection is None or not selection.hasSelection():
            return None
        indexes = selection.selectedRows()
        if not indexes:
            return None
        row_index = indexes[0].row()
        if kind == "lots" and isinstance(model, InventoryLotModel):
            lot_row = model.get_row(row_index)
            if lot_row is None:
                return None
            return {"kind": kind, "row_index": row_index, "row": lot_row}
        if kind == "aggregate" and isinstance(model, InventoryAggregateModel):
            aggregate_row = model.get_row(row_index)
            if aggregate_row is None:
                return None
            return {"kind": kind, "row_index": row_index, "row": aggregate_row}
        return None

    def _inventory_matching_rows_for_selection(
        self, selection: dict[str, object] | None
    ) -> list[InventoryItemData]:
        if not isinstance(selection, Mapping):
            return []
        row = selection.get("row")
        if isinstance(row, InventoryItemData):
            return [
                item
                for item in self._inventory_filtered_rows
                if item.supply_id == row.supply_id and item.location_id == row.location_id
            ] or [row]
        if isinstance(row, InventoryAggregateRow):
            if row.location == "Consolidado":
                return [
                    item
                    for item in self._inventory_filtered_rows
                    if item.supply_id == row.supply_id
                ]
            return [
                item
                for item in self._inventory_filtered_rows
                if item.supply_id == row.supply_id
                and (item.location_name or str(item.location_id)) == row.location
            ]
        return []

    def _update_inventory_detail_card(self) -> None:
        selection = self._current_selected_inventory_payload()
        self._inventory_detail_selection = selection
        summary_label = getattr(self, "inventory_detail_summary", None)
        action_label = getattr(self, "inventory_detail_action_label", None)
        values = getattr(self, "_inventory_detail_value_labels", {})
        management_actions = getattr(self, "inventory_detail_management_actions", None)
        edit_action = getattr(self, "inventory_detail_edit_action", None)
        adjust_action = getattr(self, "inventory_detail_adjust_action", None)
        if summary_label is None or not isinstance(values, dict):
            return
        rows = self._inventory_matching_rows_for_selection(selection)
        if not rows:
            summary_label.setText("Sin selección. Elige un producto o lote para ver el contexto.")
            for label in values.values():
                if isinstance(label, QLabel):
                    label.setText("—")
            self._inventory_detail_primary_action = None
            if isinstance(action_label, QLabel):
                action_label.setText("Acción recomendada")
            self.inventory_detail_primary_button.setText("Ver lotes")
            self.inventory_detail_more_actions_button.setText("Más acciones")
            self.inventory_detail_secondary_actions.setVisible(False)
            self.inventory_detail_actions_row.setVisible(False)
            if isinstance(management_actions, QWidget):
                management_actions.setVisible(False)
            for button in (edit_action, adjust_action):
                if isinstance(button, Button):
                    button.setVisible(False)
                    button.setEnabled(False)
            for button in (
                self.inventory_detail_primary_button,
                self.inventory_detail_more_actions_button,
                self.inventory_detail_ingreso_button,
                self.inventory_detail_transfer_button,
                self.inventory_detail_view_lots_button,
            ):
                button.setEnabled(False)
            return

        self.inventory_detail_actions_row.setVisible(True)
        stockout_supply_ids = set(
            getattr(self, "_inventory_stockout_risk_supply_ids", set()) or set()
        )
        summary = next(
            iter(summarize_supply_alerts(rows, stockout_supply_ids=stockout_supply_ids).values())
        )
        labels = [label for label in summary.labels if label != ALERT_NONE]
        primary = primary_alert_label(labels)
        reference = rows[0]
        next_expiration = "Sin vencimiento"
        if summary.next_expiration_days is not None:
            next_expiration = f"{summary.next_expiration_days} días"
        coverage = "Sin proyección"
        stockout_entry = self._inventory_stockout_risk_by_supply.get(reference.supply_id)
        if stockout_entry is not None:
            days_to_stockout = stockout_entry.get("days_to_stockout")
            risk_level = str(stockout_entry.get("risk_level") or "").strip().lower()
            if isinstance(days_to_stockout, (int, float)):
                coverage = f"{round(float(days_to_stockout), 1)} días ({risk_level})"

        detail_parts = [
            f"{reference.supply_name or 'Producto'}",
            f"Estado principal: {primary}",
        ]
        if labels:
            detail_parts.append("Alertas: " + ", ".join(ordered_alert_labels(labels)))
        summary_label.setText(" | ".join(detail_parts))
        if isinstance(values.get("available"), QLabel):
            values["available"].setText(str(summary.available_qty))
        if isinstance(values.get("minimum"), QLabel):
            values["minimum"].setText(
                str(summary.critical_qty) if summary.critical_qty is not None else "Sin mínimo"
            )
        if isinstance(values.get("reserved"), QLabel):
            values["reserved"].setText(str(summary.reserved_qty))
        if isinstance(values.get("next_expiration"), QLabel):
            values["next_expiration"].setText(next_expiration)
        if isinstance(values.get("coverage"), QLabel):
            values["coverage"].setText(coverage)

        parent = cast("MainWidget", self)
        can_move = parent._can_create_inventory_movement()
        can_write = parent._can_write_inventory_batches()
        can_transfer = can_move and self._inventory_selection_supports_transfer(selection, rows)
        if isinstance(management_actions, QWidget):
            management_actions.setVisible(can_write)
        for button in (edit_action, adjust_action):
            if isinstance(button, Button):
                button.setVisible(can_write)
                button.setEnabled(can_write)
        button_specs = self._inventory_detail_button_specs()
        for action_key, button in button_specs.items():
            button.setEnabled(
                self._inventory_detail_action_enabled(
                    action_key,
                    can_move=can_move,
                    can_transfer=can_transfer,
                )
            )
            button.setVisible(True)

        primary_action, recommendation_text = self._recommended_inventory_detail_action(
            selection=selection,
            rows=rows,
            labels=labels,
            can_move=can_move,
        )
        if isinstance(action_label, QLabel):
            action_label.setText(recommendation_text)
        primary_action_name: str | None = primary_action if primary_action in button_specs else None
        self._inventory_detail_primary_action = primary_action_name
        self.inventory_detail_primary_button.setText(
            self._inventory_detail_action_label(primary_action_name or "lots")
        )
        primary_enabled = (
            self._inventory_detail_action_enabled(
                primary_action_name,
                can_move=can_move,
                can_transfer=can_transfer,
            )
            if primary_action_name is not None
            else False
        )
        self.inventory_detail_primary_button.setEnabled(primary_enabled)
        self.inventory_detail_primary_button.setVisible(primary_action_name is not None)

        for action_key, button in button_specs.items():
            button.setVisible(action_key != primary_action_name)

        has_secondary_actions = any(
            button.isVisible() and button.isEnabled() for button in button_specs.values()
        )
        has_primary_action = primary_action_name is not None and primary_enabled
        self.inventory_detail_actions_row.setVisible(has_primary_action or has_secondary_actions)
        self.inventory_detail_more_actions_button.setEnabled(has_secondary_actions)
        self.inventory_detail_more_actions_button.setVisible(has_secondary_actions)
        if not has_secondary_actions:
            self.inventory_detail_secondary_actions.setVisible(False)
        self.inventory_detail_more_actions_button.setText(
            "Ocultar acciones"
            if self.inventory_detail_secondary_actions.isVisible()
            else "Más acciones"
        )

    @staticmethod
    def _inventory_detail_action_label(action_key: str) -> str:
        return {
            "ingreso": "Registrar ingreso",
            "transfer": "Transferir",
            "lots": "Ver lotes",
        }.get(action_key, "Ver lotes")

    def _inventory_detail_button_specs(self) -> dict[str, Button]:
        button_specs = {
            "ingreso": self.inventory_detail_ingreso_button,
            "transfer": self.inventory_detail_transfer_button,
            "lots": self.inventory_detail_view_lots_button,
        }
        if self._inventory_view_mode == "lots":
            button_specs.pop("lots", None)
        return button_specs

    @staticmethod
    def _inventory_detail_action_enabled(
        action_key: str, *, can_move: bool, can_transfer: bool
    ) -> bool:
        if action_key == "transfer":
            return can_transfer
        if action_key == "ingreso":
            return can_move
        return True

    def _recommended_inventory_detail_action(
        self,
        *,
        selection: dict[str, object] | None,
        rows: list[InventoryItemData],
        labels: list[str],
        can_move: bool,
    ) -> tuple[str, str]:
        transfer_source = self._inventory_transfer_source_for_selection(selection, rows)
        if ALERT_CRITICAL in labels or ALERT_STOCKOUT_RISK in labels:
            if can_move and transfer_source is not None:
                return ("transfer", f"Transferir desde {transfer_source}")
            if can_move:
                if ALERT_STOCKOUT_RISK in labels:
                    return ("ingreso", "Registrar reposición antes del quiebre")
                return ("ingreso", "Registrar abastecimiento para recuperar holgura")
            return ("lots", "Revisar lotes y disponibilidad")
        if ALERT_EXPIRING in labels or ALERT_EXPIRATION_RISK in labels:
            return ("lots", "Priorizar consumo del stock próximo a vencer")
        return ("lots", "Revisar contexto del insumo")

    def _inventory_selection_supports_transfer(
        self,
        selection: dict[str, object] | None,
        rows: list[InventoryItemData],
    ) -> bool:
        if not rows:
            return False
        row = selection.get("row") if isinstance(selection, Mapping) else None
        if isinstance(row, InventoryAggregateRow) and row.location == "Consolidado":
            return False
        locations = {item.location_id for item in rows if item.location_id is not None}
        return len(locations) == 1

    def _inventory_transfer_source_for_selection(
        self,
        selection: dict[str, object] | None,
        rows: list[InventoryItemData],
    ) -> str | None:
        if not self._inventory_selection_supports_transfer(selection, rows):
            return None
        reference = rows[0]
        target_location_id = reference.location_id
        if target_location_id is None:
            return None
        critical_qty = reference.critical_qty
        target_available = sum(
            available_qty(item) for item in rows if item.location_id == target_location_id
        )
        if critical_qty is not None and target_available > critical_qty:
            return None

        donors: dict[int, tuple[str, int, int | None]] = {}
        for item in self._inventory_filtered_rows:
            if item.supply_id != reference.supply_id or item.location_id in {
                None,
                target_location_id,
            }:
                continue
            location_id = int(item.location_id)
            location_name, available_total, donor_critical = donors.get(
                location_id,
                (
                    item.location_name or f"Ubicación {location_id}",
                    0,
                    item.critical_qty,
                ),
            )
            next_critical = donor_critical
            if next_critical is None and item.critical_qty is not None:
                next_critical = item.critical_qty
            donors[location_id] = (
                location_name,
                available_total + available_qty(item),
                next_critical,
            )

        ranked = sorted(
            (
                (
                    location_name,
                    available_total - (critical_total or 0),
                )
                for location_name, available_total, critical_total in donors.values()
            ),
            key=lambda entry: entry[1],
            reverse=True,
        )
        for location_name, surplus in ranked:
            if surplus > 0:
                return location_name
        return None

    def _toggle_inventory_detail_secondary_actions(self) -> None:
        panel = getattr(self, "inventory_detail_secondary_actions", None)
        if panel is None or not self.inventory_detail_more_actions_button.isEnabled():
            return
        panel.setVisible(not panel.isVisible())
        self.inventory_detail_more_actions_button.setText(
            "Ocultar acciones" if panel.isVisible() else "Más acciones"
        )

    def _run_inventory_detail_primary_action(self) -> None:
        action_key = getattr(self, "_inventory_detail_primary_action", None)
        if action_key == "ingreso":
            self._open_selected_alert_ingreso()
        elif action_key == "transfer":
            self._open_selected_alert_transfer()
        else:
            self._open_selected_alert_lots()

    def _open_selected_alert_ingreso(self) -> None:
        self._open_selected_alert_movement("Ingreso")

    def _open_selected_alert_transfer(self) -> None:
        self._open_selected_alert_movement("Transferencia")

    def _open_inventory_ingreso_for_reference(self, reference: str) -> None:
        normalized_reference = (reference or "").strip()
        if not normalized_reference:
            return
        self._inventory_movimiento_pending_mode = "Ingreso"
        self._open_inventory_movimiento_overlay()
        code_input = getattr(self, "_inventory_movimiento_code_input", None)
        if code_input is not None:
            code_input.set_value(normalized_reference)
        self._start_inventory_movimiento_lookup(normalized_reference)

    def _open_inventory_transfer_for_reference(
        self,
        reference: str,
        *,
        source_location_id: int | None = None,
        target_location_id: int | None = None,
        suggested_qty: int | None = None,
        suggested_reason: str | None = None,
    ) -> None:
        normalized_reference = (reference or "").strip()
        if not normalized_reference:
            return
        self._inventory_movimiento_pending_mode = "Transferencia"
        self._inventory_movimiento_pending_transfer_target_location_id = target_location_id
        self._inventory_movimiento_pending_suggested_qty = suggested_qty
        self._inventory_movimiento_pending_suggested_reason = suggested_reason
        self._open_inventory_movimiento_overlay()
        code_input = getattr(self, "_inventory_movimiento_code_input", None)
        if code_input is not None:
            code_input.set_value(normalized_reference)
        self._start_inventory_movimiento_lookup(
            normalized_reference,
            movement_type="transfer",
            location_id=source_location_id,
        )

    def _open_inventory_ingreso_for_reference_with_qty(
        self,
        reference: str,
        *,
        suggested_qty: int | None = None,
        suggested_reason: str | None = None,
    ) -> None:
        self._inventory_movimiento_pending_suggested_qty = suggested_qty
        self._inventory_movimiento_pending_suggested_reason = suggested_reason
        self._open_inventory_ingreso_for_reference(reference)

    def _open_selected_alert_movement(self, mode_label: str) -> None:
        selection = self._inventory_detail_selection
        rows = self._inventory_matching_rows_for_selection(selection)
        if not rows:
            return
        reference = rows[0]
        lookup_value = reference.batch_code or reference.sku
        if not lookup_value:
            return
        self._inventory_movimiento_pending_mode = mode_label
        self._open_inventory_movimiento_overlay()
        code_input = getattr(self, "_inventory_movimiento_code_input", None)
        if code_input is not None:
            code_input.set_value(lookup_value)
        self._start_inventory_movimiento_lookup(lookup_value)

    def _open_selected_alert_adjust(self) -> None:
        selection = self._inventory_detail_selection
        if not isinstance(selection, Mapping):
            return
        row_index_obj = selection.get("row_index")
        if not isinstance(row_index_obj, int):
            return
        if selection.get("kind") == "lots":
            self._open_inventory_adjust_modal(row_index_obj)
            return
        self._open_inventory_adjust_selection_modal(row_index_obj)

    def _open_selected_alert_edit(self) -> None:
        selection = self._inventory_detail_selection
        if not isinstance(selection, Mapping):
            return
        row_index_obj = selection.get("row_index")
        if not isinstance(row_index_obj, int):
            return
        if selection.get("kind") == "lots":
            self._open_inventory_edit_lot_modal(row_index_obj)
            return
        self._open_inventory_edit_selection_modal(row_index_obj)

    def _open_selected_alert_lots(self) -> None:
        selection = self._inventory_detail_selection
        rows = self._inventory_matching_rows_for_selection(selection)
        if not rows:
            return
        reference = rows[0]
        selected_row = selection.get("row") if isinstance(selection, Mapping) else None
        focused_location_id: int | None = reference.location_id
        if (
            isinstance(selected_row, InventoryAggregateRow)
            and selected_row.location == "Consolidado"
        ):
            focused_location_id = None
        self._set_inventory_lot_focus(
            supply_id=reference.supply_id,
            location_id=focused_location_id,
        )
        self._set_inventory_view("lots")
        search_input = getattr(self.inventory_filters, "search_input", None)
        current_search = (
            search_input.text().strip()
            if search_input is not None and hasattr(search_input, "text")
            else self._inventory_search_term.strip()
        )
        lookup_term = current_search or reference.supply_name or reference.sku or ""
        if lookup_term and lookup_term != self._inventory_search_term:
            self.focus_inventory_search(lookup_term)
            return
        self._inventory_visual_page = 1
        self._fetch_inventory_page(reset_page=True, force=True)

    def _update_inventory_pagination_controls(self) -> None:
        pagination = getattr(self, "inventory_pagination", None)
        if pagination is None:
            return
        total_items = max(0, int(self._inventory_total_count))
        total_pages = self._inventory_total_pages()
        self._inventory_visual_page = min(max(1, self._inventory_visual_page), total_pages)
        pagination.set_pagination(
            total_items=total_items,
            current_page=self._inventory_visual_page - 1,
            page_size=self._inventory_visual_page_size,
        )

    def _validate_inventory_movimiento_form(self, *args: object, **kwargs: object) -> None:
        """Central validation hook to enable/disable the 'Registrar' or 'Confirmar' button."""
        is_new = getattr(self, "_inventory_movimiento_is_new_lot", False)
        type_combo = getattr(self, "_inventory_movimiento_type_combo", None)
        mov_type = type_combo.currentText() if type_combo else ""

        is_valid = False

        if is_new:
            # Nuevo Lote validation
            lot_input = getattr(self, "_inventory_movimiento_ingreso_lot_input", None)
            lot_code = (
                lot_input.value().strip() if lot_input and hasattr(lot_input, "value") else ""
            )

            combo = getattr(self, "_inventory_movimiento_ingreso_location_combo", None)
            loc_data = combo.currentData() if combo else None

            exp_input = getattr(self, "_inventory_movimiento_expiration_input", None)
            exp_valid = False
            if exp_input and hasattr(exp_input, "get_date_iso") and hasattr(exp_input, "value"):
                exp_date = exp_input.get_date_iso()
                exp_val = exp_input.value()
                exp_valid = bool(exp_date) or (exp_val == "Sin caducidad")

            qty_input = getattr(self, "_inventory_movimiento_ingreso_qty", None)
            qty = qty_input.get_value() if qty_input and hasattr(qty_input, "get_value") else 0

            is_valid = bool(lot_code) and (loc_data is not None) and exp_valid and (qty > 0)

        elif mov_type == "Ingreso":
            # Existing lot Inbound validation
            combo = getattr(self, "_inventory_movimiento_ingreso_location_combo", None)
            loc_data = combo.currentData() if combo else None
            selected_lots = getattr(self, "_inventory_movimiento_selected_lots", [])
            qty_input = getattr(self, "_inventory_movimiento_ingreso_qty", None)
            qty = qty_input.get_value() if qty_input and hasattr(qty_input, "get_value") else 0
            is_valid = bool(selected_lots) and (loc_data is not None) and (qty > 0)

        elif mov_type == "Transferencia":
            combo = getattr(self, "_inventory_movimiento_transfer_dest_combo", None)
            dest_loc = combo.currentData() if combo else None
            reason_input = getattr(self, "_inventory_movimiento_transfer_reason_input", None)
            reason = (
                reason_input.value().strip()
                if reason_input and hasattr(reason_input, "value")
                else ""
            )
            qty_input = getattr(self, "_inventory_movimiento_transfer_qty", None)
            qty = qty_input.get_value() if qty_input and hasattr(qty_input, "get_value") else 0
            is_valid = (dest_loc is not None) and bool(reason) and (qty > 0)

        else:
            # Outbound / Other types
            reason_input = getattr(self, "_inventory_movimiento_salida_reason_input", None)
            reason = ""
            if reason_input and hasattr(reason_input, "value"):
                reason = reason_input.value().strip()
            else:
                gen_reason = getattr(self, "_inventory_movimiento_reason_input", None)
                if gen_reason and hasattr(gen_reason, "value"):
                    reason = gen_reason.value().strip()

            qty_input = getattr(self, "_inventory_movimiento_salida_qty", None)
            qty = qty_input.get_value() if qty_input and hasattr(qty_input, "get_value") else 0
            is_valid = bool(reason) and (qty > 0)

        btn = getattr(self, "_inventory_movimiento_next_btn", None)
        if btn:
            btn.setEnabled(is_valid)

    def _aggregate_inventory(self, rows: List[InventoryItemData]) -> List[InventoryAggregateRow]:
        buckets: Dict[str, InventoryAggregateRow] = {}
        min_expirations: Dict[str, datetime] = {}
        expiration_risk_keys = self._inventory_expiration_risk_keys(rows)
        scope = getattr(self, "_inventory_alert_scope", "location")
        for item in rows:
            if scope == "location":
                key = f"{item.supply_name}|{item.sku}|{item.location_name or item.location_id}"
                location_label = item.location_name or str(item.location_id)
            else:
                key = f"{item.supply_name}|{item.sku}|consolidated"
                location_label = "Consolidado"
            available = self._available_qty(item)
            status = self._inventory_status_for_item(item)
            if key not in buckets:
                buckets[key] = InventoryAggregateRow(
                    supply_id=item.supply_id,
                    product=item.supply_name,
                    sku=item.sku,
                    location=location_label,
                    total_available=available,
                    lot_count=1,
                    next_expiration="—",
                    status=status,
                    next_expiration_date=item.expiration_date,
                )
            else:
                agg = buckets[key]
                agg.total_available += available
                agg.lot_count += 1
                agg.status = self._inventory_merge_status(agg.status, status)
            if item.expiration_date is not None:
                current_min = min_expirations.get(key)
                if current_min is None or item.expiration_date < current_min:
                    min_expirations[key] = item.expiration_date
                    buckets[key].next_expiration = to_local(item.expiration_date)
                    buckets[key].next_expiration_date = item.expiration_date
            if self._inventory_group_key(item) in expiration_risk_keys:
                buckets[key].status = self._inventory_merge_status(
                    buckets[key].status, ALERT_EXPIRATION_RISK
                )
            if item.supply_id in getattr(self, "_inventory_stockout_risk_supply_ids", set()):
                buckets[key].status = self._inventory_merge_status(
                    buckets[key].status, ALERT_STOCKOUT_RISK
                )
        return list(buckets.values())

    @staticmethod
    def _available_qty(item: InventoryItemData) -> int:
        return available_qty(item)

    @staticmethod
    def _inventory_status_for_item(item: InventoryItemData) -> str:
        qty = available_qty(item)
        days = item.days_to_expire if item.days_to_expire is not None else 9999
        critical_qty = item.critical_qty
        if critical_qty is not None and qty <= critical_qty:
            return ALERT_CRITICAL
        if 0 <= days <= 30:
            return ALERT_EXPIRING
        return "OK"

    @staticmethod
    def _inventory_merge_status(current: str, candidate: str) -> str:
        order = {
            ALERT_CRITICAL: 4,
            ALERT_EXPIRATION_RISK: 3,
            ALERT_STOCKOUT_RISK: 2,
            ALERT_EXPIRING: 1,
            "OK": 0,
        }
        return current if order.get(current, 0) >= order.get(candidate, 0) else candidate

    def _inventory_group_key(self, item: InventoryItemData) -> tuple[int, int | None]:
        if getattr(self, "_inventory_alert_scope", "location") == "location":
            return (item.supply_id, item.location_id)
        return (item.supply_id, None)

    @staticmethod
    def _inventory_is_critical(item: InventoryItemData) -> bool:
        critical_qty = item.critical_qty
        if critical_qty is None:
            return False
        return available_qty(item) <= critical_qty

    def _inventory_expiration_risk_keys(
        self, rows: List[InventoryItemData], horizon_days: int = 30
    ) -> set[tuple[int, int | None]]:
        flagged: set[tuple[int, int | None]] = set()
        grouped: dict[tuple[int, int | None], dict[str, int | None]] = {}
        for item in rows:
            key = self._inventory_group_key(item)
            aggregate = grouped.setdefault(
                key,
                {
                    "available_qty": 0,
                    "expiring_qty": 0,
                    "critical_qty": item.critical_qty,
                },
            )
            if aggregate["critical_qty"] is None and item.critical_qty is not None:
                aggregate["critical_qty"] = item.critical_qty
            usable_qty = available_qty(item)
            aggregate["available_qty"] = int(aggregate["available_qty"] or 0) + usable_qty
            days = item.days_to_expire
            if days is not None and 0 <= days <= horizon_days:
                aggregate["expiring_qty"] = int(aggregate["expiring_qty"] or 0) + usable_qty

        for key, aggregate in grouped.items():
            critical_qty = aggregate["critical_qty"]
            if critical_qty is None:
                continue
            grouped_available_qty = int(aggregate["available_qty"] or 0)
            expiring_qty = int(aggregate["expiring_qty"] or 0)
            if grouped_available_qty <= critical_qty:
                continue
            if expiring_qty > 0 and grouped_available_qty - expiring_qty <= critical_qty:
                flagged.add(key)
        return flagged
