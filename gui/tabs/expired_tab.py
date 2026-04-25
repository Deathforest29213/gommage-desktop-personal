import asyncio
import inspect
import math
from datetime import date, datetime
from time import perf_counter
from typing import TYPE_CHECKING, Iterable, cast

import qasync
from dateutil.relativedelta import relativedelta
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from PySide6 import QtWidgets
from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSize,
    Qt,
    Slot,
)
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from data_platform.data_access.factory import get_supply_repository
from data_platform.queries.supply import use_expiring_page_query
from data_platform.types.data_models import ExpiringPageData
from gui.components.molecule.section_card import SectionCard
from gui.components.particle.button import Button
from gui.data_models import ExpiringItemData
from gui.search_perf import SearchPerfTracker
from gui.style.depth_utils import adjust_lightness
from gui.style.perf import mark as theme_perf_mark
from gui.style.perf import span as theme_perf_span
from gui.style.theme import ThemeDefinition
from gui.utils import (
    FocusFrameItemDelegate,
    build_colored_svg_icon,
    build_help_outline_icon,
    clear_layout,
    get_resource,
    install_focus_frame_item_delegate,
    parse_expiring_items,
    set_table_columns_width,
    show_snack_label,
    to_local,
    update_focus_frame_item_delegate_theme,
)
from perf import span as app_perf_span
from pyside_query.adapters import ServiceHTTP

if TYPE_CHECKING:
    from PySide6.QtCore import Signal

    from auth.access_policy import AccessPolicy
    from gui.app import MainWidget
    from gui.components.atom.loading_dialog import LoadingDialog
    from gui.components.molecule.pagination_widget import PaginationWidget

HEADERS = [
    "Producto",
    "SKU",
    "Lote",
    "Ubicación",
    "Cantidad",
    "Fecha de vencimiento",
    "Estado",
    "",
]

STATUS_LABELS = {
    "expired": "Vencido",
    "week": "Por vencer en 1 semana",
    "two_weeks": "Por vencer en 2 semanas",
    "month": "Por vencer en 1 mes",
    "two_months": "Por vencer en 2 meses",
    "ok": "Vigente",
}

STATUS_GRADIENTS = {
    "expired": ("#EF4444", "#991B1B"),
    "week": ("#F59E0B", "#EA580C"),
    "two_weeks": ("#FCD34D", "#F97316"),
    "month": ("#A3E635", "#22C55E"),
    "two_months": ("#34D399", "#0D9488"),
    "ok": ("#CBD5E1", "#94A3B8"),
}

STATUS_TEXT_COLORS = {
    "expired": "#F8FAFC",
    "week": "#0F172A",
    "two_weeks": "#0F172A",
    "month": "#0F172A",
    "two_months": "#0F172A",
    "ok": "#0F172A",
}

IN_USE_HEADERS = [
    "Producto",
    "SKU",
    "Lote",
    "Ubicación",
    "Cantidad",
    "Fecha de vencimiento",
    "Días para vencer",
]

EXPIRED_HEADERS = [
    "Producto",
    "SKU",
    "Lote",
    "Ubicación",
    "Cantidad",
    "Fecha de vencimiento",
    "Días para vencer",
]

FILTER_OPTIONS: tuple[tuple[str, set[str] | None], ...] = (
    ("Todos los insumos", None),
    ("Por vencer en 1 semana", {"week"}),
    ("Por vencer en 2 semanas", {"two_weeks"}),
    ("Por vencer en 1 mes", {"month"}),
    ("Por vencer en 2 meses", {"two_months"}),
    ("Vencidos", {"expired"}),
)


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


class _ExpiredTableResizeFilter(QObject):
    def __init__(self, owner: "ExpiredTabMixin", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = owner

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            self._owner._on_expired_table_resized()
        return False


class _ExpiredStatusDelegate(FocusFrameItemDelegate):
    def paint(
        self,
        painter: QPainter,
        option: QtWidgets.QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        adjusted_option = QtWidgets.QStyleOptionViewItem(option)
        adjusted_option.state &= ~QtWidgets.QStyle.StateFlag.State_MouseOver
        super().paint(painter, adjusted_option, index)


class ExpiredTabMixin:
    if TYPE_CHECKING:
        verticalLayout_6: QVBoxLayout
        Vencimientos: QWidget
        loading_dialog: "LoadingDialog"
        expired_filters_row: QWidget
        expired_filter_combo: QComboBox
        expired_footer_widget: QWidget
        expired_table_stack: QStackedWidget
        expired_empty_state: QWidget
        expired_empty_icon: QLabel
        expired_empty_text: QLabel
        expired_pagination: "PaginationWidget"
        export_status_label: QLabel
        theme_changed: "Signal"

    def setup_expired_tab_ui(self) -> None:
        layout = cast(QVBoxLayout, getattr(self, "verticalLayout_6"))
        clear_layout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        self.expired_card = SectionCard(
            "Productos por vencer",
            "Monitorea lotes críticos por fecha de vencimiento",
            parent=self.Vencimientos,
        )
        self.expired_card.setObjectName("expiredCard")
        self.expired_card.set_actions([])
        body_layout = self.expired_card.body_layout()

        filters_row = QWidget(self.expired_card)
        filters_row.setObjectName("expiredFiltersRow")
        filters_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        filters_layout = QHBoxLayout(filters_row)
        filters_layout.setContentsMargins(16, 12, 16, 12)
        filters_layout.setSpacing(12)

        self.expired_search_input = QLineEdit(filters_row)
        self.expired_search_input.setPlaceholderText("Buscar por producto, SKU, lote o ubicación")
        self.expired_search_input.setClearButtonEnabled(True)
        self.expired_search_input.setObjectName("expiredSearchInput")
        filters_layout.addWidget(self.expired_search_input, stretch=2)

        self.expired_filter_combo = QComboBox(filters_row)
        self.expired_filter_combo.setObjectName("expiredFilterCombo")
        self.expired_filter_combo.setPlaceholderText("Todos los insumos")
        self.expired_filter_combo.setFrame(False)
        for label, payload in FILTER_OPTIONS:
            data = None if payload is None else frozenset(payload)
            self.expired_filter_combo.addItem(label, data)
        filters_layout.addWidget(self.expired_filter_combo, stretch=1)

        body_layout.addWidget(filters_row)
        self.expired_filters_row = filters_row

        self.expired_table_stack = QStackedWidget(self.expired_card)
        self.expired_table_stack.setObjectName("expiredTableStack")

        self.expired_table = QTableView(self.expired_table_stack)
        self.expired_table.setObjectName("expired_table")
        self.expired_table_stack.addWidget(self.expired_table)

        self.expired_empty_state = QWidget(self.expired_table_stack)
        self.expired_empty_state.setObjectName("expiredEmptyState")
        empty_layout = QVBoxLayout(self.expired_empty_state)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(12)
        empty_layout.addStretch(1)

        self.expired_empty_icon = QLabel(self.expired_empty_state)
        self.expired_empty_icon.setObjectName("expiredEmptyIcon")
        self.expired_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.expired_empty_icon)

        self.expired_empty_text = QLabel(
            "No se ha encontrado ningún lote con esas características.",
            self.expired_empty_state,
        )
        self.expired_empty_text.setObjectName("expiredEmptyText")
        self.expired_empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.expired_empty_text.setWordWrap(True)
        empty_layout.addWidget(self.expired_empty_text)
        empty_layout.addStretch(1)

        self.expired_table_stack.addWidget(self.expired_empty_state)
        self.expired_table_stack.setCurrentWidget(self.expired_table)
        body_layout.addWidget(self.expired_table_stack)
        self._configure_expired_table()

        from gui.components.molecule.pagination_widget import PaginationWidget

        self.expired_pagination = PaginationWidget(self.expired_card)
        self.expired_pagination.setObjectName("expiredPagination")
        self.expired_pagination.page_changed.connect(self._on_expired_page_changed)
        body_layout.addWidget(self.expired_pagination)
        self.expired_footer_widget = self.expired_pagination

        layout.addWidget(self.expired_card)
        self._expired_rows_all: list[ExpiringItemData] = []
        self._expired_loaded_page_rows: list[ExpiringItemData] = []
        self._expired_rows_filtered: list[ExpiringItemData] = []
        self._expired_page = 1
        self._expired_total_pages = 1
        self._expired_page_size = 8
        self._expired_total_count = 0
        self._expired_table_resize_filter: _ExpiredTableResizeFilter | None = None
        self._expired_delete_icon_color: str = "#FFFFFF"
        self._expired_pending_page: int | None = None
        self._expired_page_navigation_loading = False
        self._expired_page_signature: tuple[int, int, str | None, str | None, str | None] | None = (
            None
        )
        self._expired_page_query: object | None = None
        self._expired_page_request_id = 0
        self._expired_search_term: str = ""
        self._expired_search_perf = SearchPerfTracker("expired")
        self._expired_status_filter: str | None = None
        self._expired_order_by: str | None = None
        self._expired_sort_section = -1
        self._expired_sort_order = Qt.SortOrder.AscendingOrder
        self._expired_loaded_once = False
        self._expired_page_loading = False

        # Debounce timer for elastic resize (300ms)
        from PySide6.QtCore import QTimer

        self._expired_resize_timer = QTimer(self.Vencimientos)
        self._expired_resize_timer.setSingleShot(True)
        self._expired_resize_timer.setInterval(300)
        self._expired_resize_timer.timeout.connect(self._on_expired_resize_debounced)
        self._expired_search_timer = QTimer(self.Vencimientos)
        self._expired_search_timer.setSingleShot(True)
        self._expired_search_timer.setInterval(400)
        self._expired_search_timer.timeout.connect(self._on_expired_search_debounced)

        self.expired_search_input.textChanged.connect(self._on_expired_search_changed)
        self.expired_filter_combo.currentIndexChanged.connect(self._on_expired_filter_changed)
        self._apply_expired_filters()
        self._update_expired_sort_indicator()

        parent = cast("MainWidget", self)
        parent.theme_manager.theme_changed.connect(self._on_expired_theme_changed)
        self._on_expired_theme_changed(parent.theme_manager.theme)

    @Slot(object)  # type: ignore[arg-type]
    def _on_expired_theme_changed(self, theme: ThemeDefinition) -> None:
        tab = getattr(self, "Vencimientos", None)
        if isinstance(tab, QWidget) and not tab.isVisible():
            self._expired_theme_pending = True
            return
        self._expired_theme_pending = False
        with app_perf_span("desktop.theme.expired.handler.total", theme=theme.name):
            with theme_perf_span("expired.theme_changed.total"):
                qss_path = get_resource("gui/tabs/expired_tab.qss")
                with theme_perf_span("expired.theme_changed.load_qss"):
                    with open(qss_path) as f:
                        stylesheet = f.read()

                colors = theme.colors
                radius_lg = theme.radius.lg
                radius_md = theme.radius.md
                replacements = {
                    "backdrop_top": adjust_lightness(
                        colors.background, 0.04 if not theme.is_dark else -0.02
                    ),
                    "backdrop_bottom": adjust_lightness(
                        colors.background, -0.05 if not theme.is_dark else -0.06
                    ),
                    "row_top": adjust_lightness(
                        colors.surface_alt, 0.08 if not theme.is_dark else 0.06
                    ),
                    "row_bottom": adjust_lightness(
                        colors.surface_alt, -0.03 if not theme.is_dark else -0.05
                    ),
                    "row_border": adjust_lightness(
                        colors.border_subtle, -0.03 if not theme.is_dark else -0.015
                    ),
                    "input_bg": adjust_lightness(
                        colors.surface, 0.015 if not theme.is_dark else -0.01
                    ),
                    "input_border": adjust_lightness(
                        colors.border_subtle, -0.015 if not theme.is_dark else -0.01
                    ),
                    "accent": colors.accent,
                    "accent_border": adjust_lightness(
                        colors.accent, -0.12 if not theme.is_dark else -0.05
                    ),
                    "table_bg": adjust_lightness(
                        colors.surface, 0.018 if not theme.is_dark else 0.01
                    ),
                    "table_border": adjust_lightness(
                        colors.border_subtle, -0.03 if not theme.is_dark else -0.01
                    ),
                    "gridline": adjust_lightness(
                        colors.border_subtle, -0.08 if not theme.is_dark else -0.03
                    ),
                    "alternate": adjust_lightness(
                        colors.surface_alt, 0.02 if not theme.is_dark else 0.015
                    ),
                    "accent_soft": colors.accent_soft,
                    "accent_hover": colors.accent_hover,
                    "accent_pressed": colors.accent_pressed,
                    "text_on_accent": colors.text_on_accent,
                    "header_bg": adjust_lightness(
                        colors.surface, 0.06 if not theme.is_dark else 0.04
                    ),
                    "text_primary": colors.text_primary,
                    "text_muted": colors.text_muted,
                    "disabled_bg": colors.disabled_bg,
                    "disabled_text": colors.disabled_text,
                    "disabled_border": adjust_lightness(colors.disabled_bg, -0.05),
                    "radius_lg": radius_lg,
                    "radius_md": radius_md,
                    "typography_weight_medium": theme.typography.weight_medium,
                }

                with theme_perf_span("expired.theme_changed.render_qss"):
                    for key, value in replacements.items():
                        stylesheet = stylesheet.replace(f"{{{key}}}", str(value))

                with theme_perf_span("expired.theme_changed.apply_stylesheet"):
                    self.Vencimientos.setStyleSheet(stylesheet)

                update_focus_frame_item_delegate_theme(self.expired_table, theme)
                self._update_expired_empty_state_icon(theme)

                with theme_perf_span("expired.theme_changed.action_assets"):
                    self._expired_delete_icon_color = colors.text_on_accent
                    base_bg = adjust_lightness(colors.danger, 0.25 if not theme.is_dark else -0.05)
                    hover_bg = adjust_lightness(colors.danger, 0.35 if not theme.is_dark else 0.05)
                    pressed_bg = adjust_lightness(
                        colors.danger, 0.15 if not theme.is_dark else -0.15
                    )
                    self._expired_delete_button_style = (
                        "QPushButton#expiredDeleteButton {"
                        "border: none;"
                        f"background-color: {base_bg};"
                        "padding: 0;"
                        "min-width: 0;"
                        "min-height: 0;"
                        "border-radius: {delete_radius}px;"
                        f"color: {colors.text_on_accent};"
                        "}"
                        f"QPushButton#expiredDeleteButton:hover {{ background-color: {hover_bg}; }}"
                        f"QPushButton#expiredDeleteButton:pressed {{ background-color: {pressed_bg}; }}"
                    )
                self._install_expired_delete_buttons()

    def _configure_expired_table(self) -> None:
        self._expired_table_model = ExpiredTableModel([])
        table = self.expired_table
        table.setModel(self._expired_table_model)
        install_focus_frame_item_delegate(table)
        v_header = table.verticalHeader()
        v_header.hide()
        v_header.setDefaultSectionSize(40)
        table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(False)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.sectionClicked.connect(self._on_expired_header_section_clicked)
        set_table_columns_width(HEADERS, header, table)
        table.setItemDelegateForColumn(HEADERS.index("Estado"), _ExpiredStatusDelegate(table))
        self._expired_delete_column_idx = HEADERS.index("")
        self._sync_expired_delete_column_size()
        self._set_identifier_column_widths(header)
        viewport = table.viewport()
        if hasattr(self, "_expired_table_resize_filter") and self._expired_table_resize_filter:
            viewport.removeEventFilter(self._expired_table_resize_filter)
        self._expired_table_resize_filter = _ExpiredTableResizeFilter(self, viewport)
        viewport.installEventFilter(self._expired_table_resize_filter)
        self._install_expired_delete_buttons()

    def _set_identifier_column_widths(self, header: QHeaderView) -> None:
        widths = {"SKU": 120, "Lote": 110}
        for title, width in widths.items():
            try:
                idx = HEADERS.index(title)
            except ValueError:
                continue
            header.setSectionResizeMode(idx, QHeaderView.ResizeMode.Interactive)
            header.resizeSection(idx, width)

    @staticmethod
    def _expired_sort_field_for_section(section: int) -> str | None:
        return {
            0: "name",
            1: "sku",
            2: "batch_code",
            3: "location_name",
            4: "quantity",
            5: "expiration_date",
        }.get(section)

    def _expired_is_sortable_section(self, section: int) -> bool:
        return self._expired_sort_field_for_section(section) is not None

    def _update_expired_sort_indicator(self) -> None:
        table = getattr(self, "expired_table", None)
        if not isinstance(table, QTableView):
            return
        header = table.horizontalHeader()
        if (
            self._expired_sort_section < 0
            or self._expired_order_by is None
            or not self._expired_is_sortable_section(self._expired_sort_section)
        ):
            if self._expired_sort_section >= 0 and not self._expired_is_sortable_section(
                self._expired_sort_section
            ):
                self._expired_sort_section = -1
                self._expired_order_by = None
            header.setSortIndicatorShown(False)
            return
        header.setSortIndicatorShown(True)
        header.setSortIndicator(self._expired_sort_section, self._expired_sort_order)

    @Slot(int)
    def _on_expired_header_section_clicked(self, section: int) -> None:
        field = self._expired_sort_field_for_section(section)
        if field is None:
            self._update_expired_sort_indicator()
            return
        self._expired_sort_section, self._expired_sort_order = _next_header_sort_order(
            section,
            self._expired_sort_section,
            self._expired_sort_order,
        )
        descending = self._expired_sort_order == Qt.SortOrder.DescendingOrder
        self._expired_order_by = f"-{field}" if descending else field
        self._expired_page = 1
        self._update_expired_sort_indicator()
        self._fetch_expired_page(reset_page=True)

    def _sync_expired_delete_column_size(self) -> None:
        table = getattr(self, "expired_table", None)
        if not isinstance(table, QTableView):
            return
        header = table.horizontalHeader()
        v_header = table.verticalHeader()
        idx = getattr(self, "_expired_delete_column_idx", None)
        if not isinstance(idx, int):
            try:
                idx = HEADERS.index("")
                self._expired_delete_column_idx = idx
            except ValueError:
                return
        row_size = v_header.defaultSectionSize()
        header.setSectionResizeMode(idx, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(idx, row_size)

    def _install_expired_delete_buttons(self) -> None:
        table = getattr(self, "expired_table", None)
        model = getattr(self, "_expired_table_model", None)
        if not isinstance(table, QTableView) or not isinstance(model, ExpiredTableModel):
            return
        parent = cast("MainWidget", self)
        can_manage = parent._can_manage_expired_or_residues()
        try:
            column = HEADERS.index("")
        except ValueError:
            return
        style = getattr(self, "_expired_delete_button_style", "")
        v_header = table.verticalHeader()
        row_size = v_header.defaultSectionSize() if v_header is not None else 44
        button_side = max(20, row_size - 8)
        icon_side = int(round(button_side * 0.44))
        icon_side = max(12, min(15, icon_side))
        icon_color = getattr(self, "_expired_delete_icon_color", "#FFFFFF")
        dpr = max(1.0, float(table.devicePixelRatioF()))
        icon = build_colored_svg_icon(
            "assets/icons/trash.svg",
            icon_color,
            QSize(icon_side, icon_side),
            device_pixel_ratio=dpr,
        )
        radius = max(4, button_side // 4)
        style_with_radius = style.replace("{delete_radius}", str(radius))
        started = perf_counter()
        created_buttons = 0
        for row in range(model.rowCount()):
            index = model.index(row, column)
            if not index.isValid():
                continue
            existing = table.indexWidget(index)
            row_data = model.item_at(row)
            if row_data is None:
                continue
            if isinstance(existing, QPushButton):
                button = existing
            else:
                if isinstance(existing, QWidget):
                    existing.deleteLater()
                button = QPushButton("", table)
                table.setIndexWidget(index, button)
                created_buttons += 1
            button.setObjectName("expiredDeleteButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setFixedSize(button_side, button_side)
            button.setFlat(True)
            button.setStyleSheet(style_with_radius)
            button.setEnabled(can_manage)
            button.setToolTip(
                "" if can_manage else "Permiso insuficiente para mover lotes a residuos"
            )
            if isinstance(icon, QIcon):
                button.setIcon(icon)
                button.setIconSize(QSize(icon_side, icon_side))
            previous_handler = getattr(button, "_expired_click_handler", None)
            if callable(previous_handler):
                try:
                    button.clicked.disconnect(previous_handler)
                except Exception:
                    pass

            def click_handler(
                _checked: bool = False,
                data: ExpiringItemData | None = row_data,
            ) -> None:
                if data is None:
                    return
                self._open_expired_move_modal(data)

            button.clicked.connect(click_handler)
            setattr(button, "_expired_click_handler", click_handler)
        theme_perf_mark(
            "expired.install_delete_buttons",
            (perf_counter() - started) * 1000.0,
            rows=model.rowCount(),
            created=created_buttons,
        )

    def _open_expired_move_modal(self, item: ExpiringItemData) -> None:
        parent = cast("MainWidget", self)
        if not parent._can_manage_expired_or_residues():
            show_snack_label(parent, "No tienes permisos para mover lotes a residuos.", "error")
            return
        parent.modal.clear_widgets()

        container = QWidget(parent.modal)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)

        intro = QLabel("¿Deseas mover este insumo a la pestaña de residuos?", container)
        intro.setWordWrap(True)
        layout.addWidget(intro)

        def _fmt(label: str, value: str) -> QLabel:
            widget = QLabel(f"<b>{label}:</b> {value}", container)
            widget.setTextFormat(Qt.TextFormat.RichText)
            widget.setWordWrap(True)
            return widget

        expiration_text = to_local(item.expiration_date) or "Sin fecha"
        quantity_text = str(item.quantity) if item.quantity is not None else "—"

        layout.addWidget(_fmt("Producto", item.supply_name or "—"))
        layout.addWidget(_fmt("SKU", item.sku or "—"))
        layout.addWidget(_fmt("Lote", item.batch_code or "—"))
        layout.addWidget(_fmt("Cantidad", quantity_text))
        layout.addWidget(_fmt("Fecha de vencimiento", expiration_text))
        if item.location_name:
            layout.addWidget(_fmt("Ubicación", item.location_name))

        buttons_row = QHBoxLayout()
        buttons_row.setContentsMargins(0, 8, 0, 0)
        buttons_row.setSpacing(12)
        buttons_row.addStretch(1)
        cancel_button = Button("Cancelar", parent=container, variant="secondary")
        delete_button = Button("Mover a residuos", parent=container, variant="primary")
        cancel_button.clicked.connect(self._hide_expired_modal)
        delete_button.clicked.connect(lambda: self._confirm_move_to_residues(item))
        buttons_row.addWidget(cancel_button)
        buttons_row.addWidget(delete_button)
        layout.addLayout(buttons_row)

        parent.modal.add_widget(container)
        parent.modal.panel.setFixedSize(435, 410)
        parent.modal.set_panel_positioner(None)
        parent.modal.set_backdrop_max_alpha(160)
        parent.modal.show_with_fade()

    @Slot()
    def _hide_expired_modal(self) -> None:
        parent = cast("MainWidget", self)
        parent.modal.hide_with_fade()
        parent.modal.clear_widgets()

    def _confirm_move_to_residues(self, item: ExpiringItemData) -> None:
        self._hide_expired_modal()
        self._handle_move_to_residues(item)

    def _handle_move_to_residues(self, item: ExpiringItemData) -> None:
        parent = cast("MainWidget", self)
        handler = getattr(parent, "_move_expired_item_to_residues", None)
        if callable(handler):
            result = handler(item)
            if inspect.iscoroutine(result):
                asyncio.create_task(result)
            return
        show_snack_label(parent, "⚠️ No hay acción configurada para mover el insumo", "error")

    def apply_expired_access_policy(self, policy: "AccessPolicy") -> None:
        if hasattr(self, "_expired_table_model"):
            self._install_expired_delete_buttons()

    def _calculate_expired_page_size(self) -> int:
        table = getattr(self, "expired_table", None)
        if not isinstance(table, QTableView):
            return max(1, self._expired_page_size)
        header = table.verticalHeader()
        row_height = header.defaultSectionSize() if header is not None else 44
        if row_height <= 0:
            row_height = 44
        viewport = table.viewport()
        height = viewport.height()
        if height <= 0:
            return self._estimate_expired_page_size(row_height)
        rows = height // row_height
        return max(1, rows)

    def _estimate_expired_page_size(self, row_height: int) -> int:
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
            return max(1, self._expired_page_size)
        estimated_table_height = int(host_height * 0.68)
        return max(1, estimated_table_height // max(1, row_height))

    def _bootstrap_expired_page_size(self) -> None:
        self._expired_page_size = max(1, self._calculate_expired_page_size())

    def _reuse_expired_rows_for_resized_first_page(self, new_size: int) -> bool:
        if self._expired_page != 1:
            return False
        loaded_rows = list(getattr(self, "_expired_loaded_page_rows", []))
        if new_size > len(loaded_rows):
            return False
        self._set_expired_rows(loaded_rows[:new_size])
        self._update_expired_summary()
        return True

    def _sync_expired_page_size_from_viewport(self) -> None:
        old_page_size = self._expired_page_size
        new_size = self._calculate_expired_page_size()
        if new_size == old_page_size:
            return
        self._expired_page_size = new_size
        total_pages = self._loaded_expired_total_pages()
        self._expired_page = min(max(1, self._expired_page), total_pages)
        if self._reuse_expired_rows_for_resized_first_page(new_size):
            return
        self._fetch_expired_page(force=True)

    def _on_expired_table_resized(self) -> None:
        """Called on every viewport resize event — starts the debounce timer."""
        if getattr(self, "_expired_page_navigation_loading", False):
            return
        timer = getattr(self, "_expired_resize_timer", None)
        if timer is not None:
            timer.start()

    def _on_expired_resize_debounced(self) -> None:
        """Recalculate page_size after resize settles without changing the selected page."""
        if getattr(self, "_expired_page_navigation_loading", False):
            return
        old_page_size = self._expired_page_size
        new_size = self._calculate_expired_page_size()
        if new_size == old_page_size:
            return
        self._sync_expired_page_size_from_viewport()

    def _selected_expired_statuses(self) -> set[str] | None:
        combo = getattr(self, "expired_filter_combo", None)
        if combo is None:
            return None
        data = combo.currentData()
        if not data:
            return None
        return set(data)

    def _selected_expired_status_key(self) -> str | None:
        selected = self._selected_expired_statuses()
        if not selected:
            return None
        return next(iter(selected), None)

    def _set_expired_rows(
        self,
        rows: list[ExpiringItemData],
        *,
        keep_page: bool = False,
        goto_last: bool = False,
        target_page: int | None = None,
    ) -> None:
        _ = keep_page
        _ = goto_last
        _ = target_page
        self._expired_rows_all = list(rows)
        self._apply_expired_filters()

    def _sorted_expired_rows(self, rows: list[ExpiringItemData]) -> list[ExpiringItemData]:
        ordered_rows = list(rows)
        order_by = getattr(self, "_expired_order_by", None)
        if order_by is None:
            return ordered_rows
        descending = order_by.startswith("-")
        field = order_by[1:] if descending else order_by
        if field == "expiration":
            field = "expiration_date"
        key_map = {
            "name": lambda item: str(item.supply_name or "").casefold(),
            "sku": lambda item: str(item.sku or "").casefold(),
            "batch_code": lambda item: str(item.batch_code or "").casefold(),
            "location_name": lambda item: str(item.location_name or "").casefold(),
            "quantity": lambda item: item.quantity or 0,
            "expiration_date": lambda item: item.expiration_date or datetime.max,
        }
        sort_key = key_map.get(field)
        if sort_key is None:
            return ordered_rows
        return sorted(ordered_rows, key=sort_key, reverse=descending)

    def _apply_expired_filters(self) -> None:
        self._expired_rows_filtered = self._sorted_expired_rows(self._expired_rows_all)
        self._refresh_expired_view()

    def _refresh_expired_view(self) -> None:
        self._expired_table_model.set_rows(self._expired_rows_filtered)
        self._install_expired_delete_buttons()
        self._update_expired_summary()
        self._update_expired_empty_state()

    def _update_expired_empty_state(self) -> None:
        stack = getattr(self, "expired_table_stack", None)
        table = getattr(self, "expired_table", None)
        empty = getattr(self, "expired_empty_state", None)
        if not isinstance(stack, QStackedWidget):
            return
        if not isinstance(table, QWidget) or not isinstance(empty, QWidget):
            return
        has_rows = bool(getattr(self, "_expired_rows_filtered", []))
        is_loading = bool(getattr(self, "_expired_page_loading", False))
        loaded_once = bool(getattr(self, "_expired_loaded_once", False))
        stack.setCurrentWidget(empty if loaded_once and not is_loading and not has_rows else table)

    def _update_expired_empty_state_icon(self, theme: ThemeDefinition) -> None:
        icon_label = getattr(self, "expired_empty_icon", None)
        if not isinstance(icon_label, QLabel):
            return
        icon = build_help_outline_icon(
            theme.colors.text_muted,
            QSize(52, 52),
            device_pixel_ratio=max(1.0, float(icon_label.devicePixelRatioF())),
        )
        if icon is None:
            icon_label.clear()
            return
        icon_label.setPixmap(icon.pixmap(QSize(52, 52)))

    def _update_expired_summary(self) -> None:
        total_items = max(0, int(self._expired_total_count))
        total_pages = self._loaded_expired_total_pages()
        self._expired_page = min(max(1, self._expired_page), total_pages)
        self.expired_pagination.set_pagination(
            total_items=total_items,
            current_page=self._expired_page - 1,
            page_size=self._expired_page_size,
        )

    def _set_export_status(self, message: str, kind: str) -> None:
        label = getattr(self, "export_status_label", None)
        if label is None:
            return
        palette = {
            "success": "#10b981",
            "error": "#ef4444",
            "info": "#94a3b8",
        }
        label.setText(message)
        label.setStyleSheet(f"color: {palette.get(kind, palette['info'])};")

    def _loaded_expired_total_pages(self) -> int:
        total = self._expired_total_count
        if total <= 0:
            return 1
        return max(1, math.ceil(total / self._expired_page_size))

    def _dispose_expired_page_query(self) -> None:
        parent = cast("MainWidget", self)
        query = getattr(self, "_expired_page_query", None)
        if query is None:
            return
        try:
            query.dispose()
        except Exception:
            pass
        try:
            if hasattr(parent, "queries") and query in parent.queries:
                parent.queries.remove(query)
        except Exception:
            pass
        if getattr(parent, "_expired_query", None) is query:
            parent._expired_query = None
        self._expired_page_query = None

    def _fetch_expired_page(self, *, reset_page: bool = False, force: bool = False) -> None:
        parent = cast("MainWidget", self)
        if reset_page:
            self._expired_page = 1
        page_size = max(1, self._expired_page_size)
        search = self._expired_search_term.strip() or None
        status_key = self._expired_status_filter
        order_by = getattr(self, "_expired_order_by", None)
        signature = (self._expired_page, page_size, search, status_key, order_by)
        if signature == self._expired_page_signature and not force:
            current_query = getattr(self, "_expired_page_query", None)
            if not (current_query is None or getattr(current_query, "error", None) is not None):
                return
        self._expired_page_signature = signature
        self._expired_page_loading = True
        self._update_expired_empty_state()
        self._dispose_expired_page_query()
        self._expired_search_perf.mark_request_started(
            source="remote",
            page=self._expired_page,
            page_size=page_size,
            search=search or "",
            status_key=status_key or "all",
        )
        query = use_expiring_page_query(
            include_expired=True,
            page=self._expired_page - 1,
            page_size=page_size,
            search=search,
            status_key=status_key,
            order_by=order_by,
        )
        self._expired_page_query = query
        self._expired_page_request_id += 1
        request_id = self._expired_page_request_id
        parent._expired_query = query
        if hasattr(parent, "queries"):
            parent.queries.append(query)

        def _is_active_request() -> bool:
            return request_id == self._expired_page_request_id and self._expired_page_query is query

        def _on_update(data: object | None) -> None:
            if not _is_active_request():
                return
            self._expired_search_perf.mark_apply_started(stage="query_updated")
            self._expired_page_loading = False
            self._expired_loaded_once = True
            if data is None:
                self._expired_loaded_page_rows = []
                self._expired_total_count = 0
                self._set_expired_rows([])
                self._update_expired_summary()
                self._expired_search_perf.finish(result="success", rows=0, total=0, empty=True)
                return
            page_data = cast(ExpiringPageData, data)
            items = parse_expiring_items(page_data.results)
            self._expired_loaded_page_rows = list(items)
            self._expired_total_count = (
                page_data.count if isinstance(page_data.count, int) else len(items)
            )
            total_pages = self._loaded_expired_total_pages()
            if self._expired_page > total_pages:
                self._expired_page = total_pages
                self._expired_page_signature = None
                self._fetch_expired_page(force=True)
                return
            self._set_expired_rows(items)
            self._update_expired_summary()
            self._expired_search_perf.finish(
                result="success",
                rows=len(items),
                total=self._expired_total_count,
            )

        def _on_failed(error: Exception) -> None:
            if not _is_active_request():
                return
            self._expired_search_perf.mark_apply_started(stage="query_failed")
            self._expired_page_loading = False
            self._update_expired_empty_state()
            if isinstance(error, ServiceHTTP) and error.status_code == 401:
                self._expired_search_perf.finish(result="error", error="ServiceHTTP401")
                return
            self._expired_page_signature = None
            show_snack_label(parent, f"⚠️ Error al cargar vencimientos: {error}", "error")
            self._update_expired_summary()
            self._expired_search_perf.finish(
                result="error",
                error=type(error).__name__,
            )

        query.updated.connect(_on_update)
        query.failed.connect(_on_failed)

    def _consume_pending_expired_resize_for_navigation(self, target_page: int) -> int:
        timer = getattr(self, "_expired_resize_timer", None)
        if timer is None or not timer.isActive():
            return target_page
        timer.stop()
        old_page_size = self._expired_page_size
        new_size = self._calculate_expired_page_size()
        if new_size == old_page_size:
            return target_page
        self._expired_page_size = new_size
        total_pages = self._loaded_expired_total_pages()
        self._expired_page = min(max(1, self._expired_page), total_pages)
        return min(max(1, target_page), total_pages)

    @Slot(object)  # type: ignore[arg-type]
    def _on_expired_page_changed(self, page: int) -> None:
        target_page = self._consume_pending_expired_resize_for_navigation(page + 1)
        asyncio.create_task(self._change_expired_page_to(target_page))

    async def _change_expired_page_to(self, target_page: int) -> None:
        if target_page < 1:
            return
        if self._expired_page_navigation_loading:
            self._expired_pending_page = target_page
            return
        self._expired_page_navigation_loading = True
        try:
            total_pages = self._loaded_expired_total_pages()
            self._expired_page = min(max(1, target_page), total_pages)
            self._fetch_expired_page(force=True)
        finally:
            self._expired_page_navigation_loading = False
            pending = self._expired_pending_page
            self._expired_pending_page = None
            if pending is not None and pending != self._expired_page:
                asyncio.create_task(self._change_expired_page_to(pending))

    @Slot(object)  # type: ignore[arg-type]
    def _on_expired_search_changed(self, _: str) -> None:
        timer = getattr(self, "_expired_search_timer", None)
        self._expired_search_perf.on_input_changed(self.expired_search_input.text())
        if timer is not None:
            timer.stop()
            timer.start()

    @Slot()
    def _on_expired_search_debounced(self) -> None:
        search_term = self.expired_search_input.text().strip()
        if search_term == self._expired_search_term:
            return
        self._expired_search_perf.on_debounce_fired(search_term)
        self._expired_search_term = search_term
        self._expired_page = 1
        self._fetch_expired_page(reset_page=True)

    @Slot(object)  # type: ignore[arg-type]
    def _on_expired_filter_changed(self, _: int) -> None:
        self._expired_status_filter = self._selected_expired_status_key()
        self._expired_page = 1
        self._fetch_expired_page(reset_page=True)

    def focus_expiring_status_filter(self, status_key: str | None) -> None:
        combo = getattr(self, "expired_filter_combo", None)
        if not isinstance(combo, QComboBox):
            return
        target_index = 0
        for index in range(combo.count()):
            data = combo.itemData(index)
            current_key = None
            if isinstance(data, frozenset):
                current_key = next(iter(data), None) if len(data) == 1 else None
            if current_key == status_key:
                target_index = index
                break
        combo.blockSignals(True)
        combo.setCurrentIndex(target_index)
        combo.blockSignals(False)
        self._expired_status_filter = self._selected_expired_status_key()
        self._expired_page = 1
        self._fetch_expired_page(reset_page=True, force=True)

    @qasync.asyncSlot()
    async def export_expirations_to_excel(self) -> None:
        parent = cast("MainWidget", self)
        try:
            parent.loading_dialog.set_loading(True, show_progress=True)
            parent.loading_dialog.config_loading_bar(0, 2)

            in_use_items = await _collect_expiring_items(include_expired=False)
            parent.loading_dialog.set_loading_bar_value(1)
            expired_items = await _collect_expiring_items(include_expired=True)
            parent.loading_dialog.set_loading_bar_value(2)
        except Exception as err:  # noqa: BLE001
            message = f"⚠️ Error al preparar exportación: {err}"
            self._set_export_status(message, "error")
            show_snack_label(parent, message, "error")
            parent.loading_dialog.set_loading(False)
            return
        finally:
            parent.loading_dialog.set_loading(False)

        filename = f"insumos_{datetime.now().strftime('%d_%m_%Y_%H%M')}.xlsx"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            parent,
            "Guardar como Excel (.xlsx)",
            filename,
            "Excel (*.xlsx)",
        )
        if not path:
            message = "❌ Exportación cancelada"
            self._set_export_status(message, "error")
            show_snack_label(parent, message, "error")
            return

        workbook = _create_workbook(in_use_items, expired_items)
        try:
            workbook.save(path)
        except PermissionError:
            message = "⚠️ No se pudo guardar: archivo abierto"
            self._set_export_status(message, "error")
            show_snack_label(parent, message, "error")
            return
        success_message = f"✅ Exportado: {path}"
        self._set_export_status(success_message, "success")
        show_snack_label(parent, success_message, "success")


def _autosize(worksheet: Worksheet) -> None:
    for col_idx, column in enumerate(worksheet.columns, start=1):
        max_len = 0
        for cell in column:
            value = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, len(value))
        worksheet.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 2, 60)


def _append_items(
    worksheet: Worksheet, headers: list[str], items: Iterable[ExpiringItemData]
) -> None:
    worksheet.append(headers)
    for item in items:
        worksheet.append(
            [
                item.supply_name,
                item.sku,
                item.batch_code,
                item.location_name,
                item.quantity,
                to_local(item.expiration_date),
                item.days_to_expire,
            ]
        )
    _autosize(worksheet)


def _create_workbook(
    active_items: list[ExpiringItemData], expired_items: list[ExpiringItemData]
) -> Workbook:
    workbook = Workbook()
    active_ws = workbook.active
    active_ws.title = "En uso"
    _append_items(active_ws, IN_USE_HEADERS, active_items)

    expired_ws = workbook.create_sheet("Vencimientos")
    _append_items(expired_ws, EXPIRED_HEADERS, expired_items)
    return workbook


async def _collect_expiring_items(
    *, include_expired: bool, page_size: int = 250
) -> list[ExpiringItemData]:
    items: list[ExpiringItemData] = []
    next_page: str | None = None
    repo = get_supply_repository()
    while True:
        page = await repo.list_expiring_page(
            include_expired=include_expired,
            location_id=None,
            order_by=None,
            next_token=next_page,
            page_size=page_size,
        )
        items.extend(page.results)
        next_page = page.next_token
        if next_page is None:
            break
    return items


def _status_key(expiration: datetime | None) -> str:
    if expiration is None:
        return "ok"

    today = date.today()
    exp_date = expiration.date()
    if exp_date < today:
        return "expired"

    limit_1w = today + relativedelta(weeks=1)
    limit_2w = today + relativedelta(weeks=2)
    limit_1m = today + relativedelta(months=1)
    limit_2m = today + relativedelta(months=2)

    if exp_date <= limit_1w:
        return "week"
    if exp_date <= limit_2w:
        return "two_weeks"
    if exp_date <= limit_1m:
        return "month"
    if exp_date <= limit_2m:
        return "two_months"
    return "ok"


def _status_label(item: ExpiringItemData) -> str:
    key = _status_key(item.expiration_date)
    return STATUS_LABELS.get(key, STATUS_LABELS["ok"])


def _status_brush(item: ExpiringItemData) -> QBrush:
    key = _status_key(item.expiration_date)
    start, end = STATUS_GRADIENTS.get(key, STATUS_GRADIENTS["ok"])
    gradient = QLinearGradient(0, 0, 1, 0)
    gradient.setCoordinateMode(QLinearGradient.CoordinateMode.ObjectBoundingMode)
    gradient.setColorAt(0.0, QColor(start))
    gradient.setColorAt(1.0, QColor(end))
    return QBrush(gradient)


def _status_text_color(item: ExpiringItemData) -> QColor:
    key = _status_key(item.expiration_date)
    return QColor(STATUS_TEXT_COLORS.get(key, "#0F172A"))


def init_expired_tab(parent: "MainWidget") -> None:
    parent._bootstrap_expired_page_size()
    parent._fetch_expired_page(force=True)


class ExpiredTableModel(QAbstractTableModel):
    def __init__(self, data: list[ExpiringItemData]) -> None:
        super().__init__()
        self._data = data

    def set_rows(self, data: list[ExpiringItemData]) -> None:
        self.beginResetModel()
        self._data = data
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:
        return len(self._data)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:
        return len(HEADERS)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object | None:
        if not index.isValid():
            return None
        item = self._data[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return item.supply_name
            if column == 1:
                return item.sku
            if column == 2:
                return item.batch_code
            if column == 3:
                return item.location_name or ""
            if column == 4:
                return item.quantity if item.quantity is not None else ""
            if column == 5:
                return to_local(item.expiration_date)
            if column == 6:
                return _status_label(item)
            if column == 7:
                return ""
        if role == Qt.ItemDataRole.BackgroundRole and column == 6:
            return _status_brush(item)
        if role == Qt.ItemDataRole.ForegroundRole and column == 6:
            return _status_text_color(item)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in {4, 5, 6}:
            return Qt.AlignmentFlag.AlignCenter
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> str | None:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return HEADERS[section]
        return None

    def item_at(self, row: int) -> ExpiringItemData | None:
        if 0 <= row < len(self._data):
            return self._data[row]
        return None

    # def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
    #     self.layoutAboutToBeChanged.emit()
    #     reverse = order == Qt.SortOrder.DescendingOrder
    #     key_funcs = {
    #         0: lambda item: item.supply_name.lower(),
    #         1: lambda item: item.sku,
    #         2: lambda item: item.batch_code,
    #         3: lambda item: item.location_name or "",
    #         4: lambda item: item.quantity,
    #         5: lambda item: item.expiration_date or datetime.max,
    #         6: lambda item: STATUS_ORDER[_status_key(item.expiration_date)],
    #     }
    #     self._data.sort(key=key_funcs.get(column, lambda item: 0), reverse=reverse)
    #     self.layoutChanged.emit()
