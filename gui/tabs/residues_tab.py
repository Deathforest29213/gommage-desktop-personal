import asyncio
import inspect
import math
from datetime import datetime
from time import perf_counter
from typing import TYPE_CHECKING, Any, cast

import qasync
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSize,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from data_platform.queries.supply import use_residues_query
from gui.components.molecule.section_card import SectionCard
from gui.components.particle.button import Button
from gui.data_models import ResidueItemData
from gui.search_perf import SearchPerfTracker
from gui.style.depth_utils import adjust_lightness
from gui.style.perf import span as theme_perf_span
from gui.style.theme import ThemeDefinition
from gui.utils import (
    build_help_outline_icon,
    clear_layout,
    get_resource,
    install_focus_frame_item_delegate,
    show_snack_label,
    to_local,
    update_focus_frame_item_delegate_theme,
)
from perf import mark as perf_mark
from perf import span as perf_span
from pyside_query.adapters import ServiceHTTP

if TYPE_CHECKING:
    from auth.access_policy import AccessPolicy
    from gui.app import MainWidget
else:  # pragma: no cover
    MainWidget = Any  # type: ignore[misc, assignment]

RESIDUE_STATUS_STORED = "stored"
RESIDUE_STATUS_DISPOSED = "disposed"

RESIDUES_HEADERS = [
    " ",
    "Producto",
    "SKU",
    "Ubicación",
    "Cantidad",
    "Fecha de vencimiento",
]

RESIDUE_FILTER_OPTIONS: tuple[tuple[str, set[str] | None], ...] = (
    ("Todos", None),
    ("En residuos", {RESIDUE_STATUS_STORED}),
    ("Dispuesto", {RESIDUE_STATUS_DISPOSED}),
)

RESIDUES_REMOTE_BATCH_SIZE = 24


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


class _ResiduesTableResizeFilter(QObject):
    def __init__(self, owner: "ResiduesTabMixin", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = owner

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            self._owner._on_residues_table_resized()
        return False


class ResiduesTabMixin:
    if TYPE_CHECKING:
        from gui.components.molecule.pagination_widget import PaginationWidget
        from gui.components.particle.modal import Modal
        from gui.style.theme import ThemeManager

        Residuos: QWidget
        residues_table: QTableView
        residues_table_stack: QStackedWidget
        residues_empty_state: QWidget
        residues_empty_icon: QLabel
        residues_empty_text: QLabel
        residues_pagination: "PaginationWidget"
        theme_manager: "ThemeManager"
        modal: "Modal"

    def setup_residues_tab_ui(self) -> None:
        layout = cast(QVBoxLayout | None, getattr(self, "residues_vertical_layout", None))
        if layout is None:
            layout = QVBoxLayout(self.Residuos)
            self.residues_vertical_layout = layout
        clear_layout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        self.residues_card = SectionCard(
            "Tabla residuos",
            (
                "Aquí queda registrado el balance en residuos "
                "y se da la opción de disponer de ellos cuando los vienen a buscar para eliminarlos."
            ),
            parent=self.Residuos,
        )
        self.residues_card.setObjectName("residuesCard")
        self.residues_card.set_actions([])
        body_layout = self.residues_card.body_layout()

        filters_row = QWidget(self.residues_card)
        filters_row.setObjectName("residuesFiltersRow")
        filters_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        filters_layout = QHBoxLayout(filters_row)
        filters_layout.setContentsMargins(16, 12, 16, 12)
        filters_layout.setSpacing(12)

        self.residues_search_input = QLineEdit(filters_row)
        self.residues_search_input.setPlaceholderText("Buscar producto u ubicación")
        self.residues_search_input.setClearButtonEnabled(True)
        self.residues_search_input.setObjectName("residuesSearchInput")
        filters_layout.addWidget(self.residues_search_input, stretch=2)

        self.residues_select_all_button = Button(
            "Seleccionar todos", parent=filters_row, variant="secondary"
        )
        self.residues_select_all_button.setObjectName("residuesSelectAllButton")
        filters_layout.addWidget(self.residues_select_all_button, stretch=0)

        self.residues_bulk_delete_button = Button(
            "Eliminar", parent=filters_row, variant="secondary"
        )
        self.residues_bulk_delete_button.setObjectName("residuesBulkDeleteButton")
        self.residues_bulk_delete_button.setEnabled(False)
        filters_layout.addWidget(self.residues_bulk_delete_button, stretch=0)
        body_layout.addWidget(filters_row)

        self.residues_table_stack = QStackedWidget(self.residues_card)
        self.residues_table_stack.setObjectName("residuesTableStack")

        self.residues_table = QTableView(self.residues_table_stack)
        self.residues_table.setObjectName("residues_table")
        self.residues_table_stack.addWidget(self.residues_table)

        self.residues_empty_state = QWidget(self.residues_table_stack)
        self.residues_empty_state.setObjectName("residuesEmptyState")
        empty_layout = QVBoxLayout(self.residues_empty_state)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(12)
        empty_layout.addStretch(1)

        self.residues_empty_icon = QLabel(self.residues_empty_state)
        self.residues_empty_icon.setObjectName("residuesEmptyIcon")
        self.residues_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.residues_empty_icon)

        self.residues_empty_text = QLabel(
            "No se ha encontrado ningún residuo con esas características.",
            self.residues_empty_state,
        )
        self.residues_empty_text.setObjectName("residuesEmptyText")
        self.residues_empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.residues_empty_text.setWordWrap(True)
        empty_layout.addWidget(self.residues_empty_text)
        empty_layout.addStretch(1)

        self.residues_table_stack.addWidget(self.residues_empty_state)
        self.residues_table_stack.setCurrentWidget(self.residues_table)
        body_layout.addWidget(self.residues_table_stack)

        # Modern pagination widget
        from gui.components.molecule.pagination_widget import PaginationWidget

        self.residues_pagination = PaginationWidget(self.residues_card)
        self.residues_pagination.setObjectName("residuesPagination")
        self.residues_pagination.page_changed.connect(self._on_residues_page_changed)
        body_layout.addWidget(self.residues_pagination)

        layout.addWidget(self.residues_card, stretch=1)

        self._residues_rows_all: list[ResidueItemData] = []
        self._residues_rows_filtered: list[ResidueItemData] = []
        self._residues_page = 1
        self._residues_total_pages = 1
        self._residues_page_size = 8
        self._residues_table_resize_filter: _ResiduesTableResizeFilter | None = None
        self._selected_residue_ids: set[int] = set()
        self._selected_residues_count: int = 0
        self._master_checked: bool = False
        self._residues_header_checkbox: QCheckBox | None = None
        self._select_all_active: bool = False
        self._residues_has_next_page = False
        self._residues_loading_more = False
        self._residues_pending_page: int | None = None
        self._residues_query_request_id = 0
        self._residues_query_callbacks: dict[str, object] = {}
        self._residues_perf_cycle_started_at: float | None = None
        self._residues_perf_cycle_reason: str | None = None
        self._residues_order_by: str | None = None
        self._residues_sort_section = -1
        self._residues_sort_order = Qt.SortOrder.AscendingOrder
        self._residues_loaded_once = False
        self._residues_is_loading = False

        self._configure_residues_table()
        self._update_residues_sort_indicator()

        # Setup debounced search for server-side search
        from PySide6.QtCore import QTimer

        self._residues_search_timer = QTimer(self.Residuos)
        self._residues_search_timer.setSingleShot(True)
        self._residues_search_timer.setInterval(400)  # 400ms debounce
        self._residues_search_timer.timeout.connect(self._on_residues_search_debounced)
        self.residues_search_input.textChanged.connect(self._on_residues_search_changed)

        # Debounce timer for elastic resize (300ms)
        self._residues_resize_timer = QTimer(self.Residuos)
        self._residues_resize_timer.setSingleShot(True)
        self._residues_resize_timer.setInterval(300)
        self._residues_resize_timer.timeout.connect(self._on_residues_resize_debounced)
        self._residues_search_term: str = ""
        self._residues_search_perf = SearchPerfTracker("residues")

        self.residues_select_all_button.clicked.connect(self._on_residues_select_all_clicked)
        self.residues_bulk_delete_button.clicked.connect(self._on_residues_bulk_delete_clicked)
        self._apply_residues_filters()

        self._init_residues_query()

        parent = cast(MainWidget, self)
        parent.theme_manager.theme_changed.connect(self._on_residues_theme_changed)
        self._on_residues_theme_changed(parent.theme_manager.theme)
        self._update_bulk_delete_button_state()

    def _configure_residues_table(self) -> None:
        self._residues_table_model = ResiduesTableModel([], self._selected_residue_ids)
        table = self.residues_table
        table.setModel(self._residues_table_model)
        install_focus_frame_item_delegate(table)
        v_header = table.verticalHeader()
        v_header.hide()
        v_header.setDefaultSectionSize(44)
        table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableView.SelectionMode.NoSelection)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.sectionClicked.connect(self._on_residues_header_section_clicked)
        self._residues_action_column_idx = None
        self._configure_residues_column_widths(header)
        viewport = table.viewport()
        if self._residues_table_resize_filter:
            viewport.removeEventFilter(self._residues_table_resize_filter)
        self._residues_table_resize_filter = _ResiduesTableResizeFilter(self, viewport)
        viewport.installEventFilter(self._residues_table_resize_filter)
        self._residues_table_model.modelReset.connect(self._sync_residues_header_checkbox)
        self._residues_table_model.rowsInserted.connect(
            lambda *_: self._sync_residues_header_checkbox()
        )
        self._residues_table_model.rowsRemoved.connect(
            lambda *_: self._sync_residues_header_checkbox()
        )
        self._residues_table_model.dataChanged.connect(
            lambda *_: self._after_residues_selection_changed()
        )
        self._residues_table_model.selected_count_changed.connect(
            self._on_residues_selected_count_changed
        )
        table.clicked.connect(self._handle_residues_row_click_toggle)
        self._install_residues_action_buttons()

    def _init_residues_query(self) -> None:
        self._start_residues_perf_cycle("init")
        self._dispose_residues_query()
        parent = cast(MainWidget, self)
        query = use_residues_query(
            include_zero=False,
            page_size=RESIDUES_REMOTE_BATCH_SIZE,
            order_by=self._residues_order_by,
        )
        parent.queries.append(query)
        parent._residues_query = query
        self._attach_residues_query(query)

    def _dispose_residues_query(self) -> None:
        parent = cast(MainWidget, self)
        query = getattr(parent, "_residues_query", None)
        callbacks = getattr(self, "_residues_query_callbacks", {})
        if query is None:
            self._residues_query_callbacks = {}
            self._residues_query_request_id += 1
            return

        for signal_name in ("updated", "failed", "loading_changed"):
            callback = callbacks.get(signal_name) if isinstance(callbacks, dict) else None
            signal = getattr(query, signal_name, None)
            if callback is None or signal is None:
                continue
            try:
                signal.disconnect(callback)
            except Exception:
                pass

        try:
            query.dispose()
        except Exception:
            pass

        try:
            if query in parent.queries:
                parent.queries.remove(query)
        except Exception:
            pass

        parent._residues_query = None
        self._residues_query_callbacks = {}
        self._residues_query_request_id += 1

    def _start_residues_perf_cycle(self, reason: str) -> None:
        self._residues_perf_cycle_reason = reason
        self._residues_perf_cycle_started_at = perf_counter()

    def _finish_residues_perf_cycle(
        self,
        *,
        result: str,
        rows: int | None = None,
        query: object | None = None,
        error: Exception | None = None,
    ) -> None:
        started = self._residues_perf_cycle_started_at
        reason = self._residues_perf_cycle_reason
        if started is None or reason is None:
            return
        fields: dict[str, object] = {
            "reason": reason,
            "result": result,
            "rows": rows if rows is not None else len(getattr(self, "_residues_rows_all", [])),
        }
        if query is not None:
            fields["request_id"] = getattr(query, "last_perf_request_id", None)
        if error is not None:
            fields["error"] = type(error).__name__
        perf_mark(
            "desktop.residues.query_cycle",
            (perf_counter() - started) * 1000.0,
            **fields,
        )
        self._residues_perf_cycle_started_at = None
        self._residues_perf_cycle_reason = None

    def _attach_residues_query(self, query: object) -> None:
        parent = cast(MainWidget, self)
        self._residues_query_request_id += 1
        request_id = self._residues_query_request_id
        self._set_residues_loading(True)

        def _is_active_query() -> bool:
            return (
                request_id == self._residues_query_request_id
                and getattr(parent, "_residues_query", None) is query
            )

        def _on_update(data: list[ResidueItemData] | None) -> None:
            if not _is_active_query():
                return
            with perf_span("desktop.residues.query_updated"):
                self._residues_search_perf.mark_apply_started(stage="query_updated")
                self._residues_loaded_once = True
                current_page = getattr(self, "_residues_page", 1)
                rows = list(data or [])
                self._residues_has_next_page = bool(getattr(query, "has_next_page", False))
                self._set_residues_rows(rows, keep_page=True, target_page=current_page)
                self._set_residues_loading(False)
                self._sync_residues_header_checkbox()
                self._update_bulk_delete_button_state()
                self._finish_residues_perf_cycle(
                    result="success",
                    rows=len(rows),
                    query=query,
                )
                self._residues_search_perf.finish(
                    result="success",
                    rows=len(rows),
                    total=len(getattr(self, "_residues_rows_filtered", [])),
                    has_next_page=self._residues_has_next_page,
                )

        def _on_failed(error: Exception) -> None:
            if not _is_active_query():
                return
            with perf_span("desktop.residues.query_failed"):
                self._residues_search_perf.mark_apply_started(stage="query_failed")
                self._set_residues_loading(False)
                self._residues_has_next_page = bool(getattr(query, "has_next_page", False))
                self._finish_residues_perf_cycle(result="error", query=query, error=error)
                self._residues_search_perf.finish(
                    result="error",
                    error=type(error).__name__,
                    has_next_page=self._residues_has_next_page,
                )
                if isinstance(error, ServiceHTTP) and error.status_code == 401:
                    return
                show_snack_label(parent, f"⚠️ Error al cargar residuos: {error}", "error")
                self._sync_residues_header_checkbox()
                self._update_bulk_delete_button_state()

        def _on_loading_changed(_: object) -> None:
            if not _is_active_query():
                return
            self._set_residues_loading(bool(getattr(query, "is_loading", False)))

        updated = getattr(query, "updated", None)
        failed = getattr(query, "failed", None)
        loading_changed = getattr(query, "loading_changed", None)
        if updated is not None:
            updated.connect(_on_update)
        if failed is not None:
            failed.connect(_on_failed)
        if loading_changed is not None:
            loading_changed.connect(_on_loading_changed)
        self._residues_query_callbacks = {
            "updated": _on_update,
            "failed": _on_failed,
            "loading_changed": _on_loading_changed,
        }

    def _configure_residues_column_widths(self, header: QHeaderView) -> None:
        stretch_titles = {"Producto", "Ubicación"}
        for idx, title in enumerate(RESIDUES_HEADERS):
            if title == " " or idx == 0:
                header.setSectionResizeMode(idx, QHeaderView.ResizeMode.Fixed)
                header.resizeSection(idx, 40)
            elif title in stretch_titles:
                header.setSectionResizeMode(idx, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(idx, QHeaderView.ResizeMode.ResizeToContents)
                header.resizeSection(idx, 120)

    @staticmethod
    def _residues_sort_field_for_section(section: int) -> str | None:
        return {
            1: "name",
            2: "sku",
            3: "location_name",
            4: "quantity",
            5: "expiration_date",
        }.get(section)

    def _update_residues_sort_indicator(self) -> None:
        table = getattr(self, "residues_table", None)
        if not isinstance(table, QTableView):
            return
        header = table.horizontalHeader()
        if self._residues_sort_section < 0 or self._residues_order_by is None:
            header.setSortIndicatorShown(False)
            return
        header.setSortIndicatorShown(True)
        header.setSortIndicator(self._residues_sort_section, self._residues_sort_order)

    @Slot(int)
    def _on_residues_header_section_clicked(self, section: int) -> None:
        field = self._residues_sort_field_for_section(section)
        if field is None:
            return
        self._residues_sort_section, self._residues_sort_order = _next_header_sort_order(
            section,
            self._residues_sort_section,
            self._residues_sort_order,
        )
        descending = self._residues_sort_order == Qt.SortOrder.DescendingOrder
        self._residues_order_by = f"-{field}" if descending else field
        self._residues_page = 1
        self._update_residues_sort_indicator()
        self._reinit_residues_query()

    def _sync_residues_action_column_size(self) -> None:
        return

    def _install_residues_action_buttons(self) -> None:
        return

    def _install_residues_header_checkbox(self, header: QHeaderView) -> None:
        return

    @Slot()
    def _sync_residues_header_checkbox(self) -> None:
        return

    def _on_residues_master_checkbox_changed(self, state: int) -> None:
        return

    @Slot(QModelIndex)
    def _handle_residues_row_click_toggle(self, index: QModelIndex) -> None:
        """Toggle the first-column checkbox when clicking any safe cell in the row."""
        if not index.isValid():
            return
        if index.column() == ResiduesTableModel.SELECT_COLUMN:
            return

        action_column = getattr(self, "_residues_action_column_idx", None)
        if isinstance(action_column, int) and index.column() == action_column:
            return

        model = getattr(self, "_residues_table_model", None)
        if not isinstance(model, ResiduesTableModel):
            return

        check_index = model.index(index.row(), ResiduesTableModel.SELECT_COLUMN)
        current_state = model.data(check_index, Qt.ItemDataRole.CheckStateRole)
        next_state = (
            Qt.CheckState.Unchecked
            if current_state == Qt.CheckState.Checked
            else Qt.CheckState.Checked
        )
        model.setData(check_index, next_state, Qt.ItemDataRole.CheckStateRole)

    def _update_bulk_delete_button_state(self) -> None:
        button = getattr(self, "residues_bulk_delete_button", None)
        if button is None:
            return
        parent = cast(MainWidget, self)
        can_manage = parent._can_manage_expired_or_residues()
        count = len(self._selected_residue_ids)
        self._selected_residues_count = count
        has_selection = count > 0
        button.setEnabled(can_manage and has_selection)
        button.setProperty("variant", "primary" if has_selection else "secondary")
        button.setText(self._format_delete_button_text(count))
        button.style().unpolish(button)
        button.style().polish(button)
        all_selected = bool(self._residues_rows_filtered) and all(
            row.batch_id in self._selected_residue_ids for row in self._residues_rows_filtered
        )
        self._select_all_active = all_selected
        select_button = getattr(self, "residues_select_all_button", None)
        if isinstance(select_button, Button):
            select_button.setEnabled(can_manage)
            select_button.setProperty(
                "variant", "primary" if self._select_all_active else "secondary"
            )
            select_button.style().unpolish(select_button)
            select_button.style().polish(select_button)

    @Slot()
    def _on_residues_select_all_clicked(self) -> None:
        parent = cast(MainWidget, self)
        if not parent._can_manage_expired_or_residues():
            show_snack_label(parent, "No tienes permisos para gestionar residuos.", "error")
            return
        model = getattr(self, "_residues_table_model", None)
        if not isinstance(model, ResiduesTableModel):
            return
        any_unselected = any(
            row.batch_id not in self._selected_residue_ids for row in self._residues_rows_filtered
        )
        if any_unselected:
            model.select_all()
            self._select_all_active = True
        else:
            model.clear_selection()
            self._select_all_active = False
        button = getattr(self, "residues_select_all_button", None)
        if isinstance(button, Button):
            button.setProperty("variant", "primary" if self._select_all_active else "secondary")
            button.style().unpolish(button)
            button.style().polish(button)
        self._update_bulk_delete_button_state()
        self._refresh_residues_view()

    def _after_residues_selection_changed(self) -> None:
        self._update_bulk_delete_button_state()

    @Slot(object)  # type: ignore[arg-type]
    def _on_residues_selected_count_changed(self, count: int) -> None:
        button = getattr(self, "residues_bulk_delete_button", None)
        if button is None:
            return
        parent = cast(MainWidget, self)
        self._selected_residues_count = count
        button.setEnabled(parent._can_manage_expired_or_residues() and count > 0)
        button.setText(self._format_delete_button_text(count))
        button.setProperty("variant", "primary" if count > 0 else "secondary")
        button.style().unpolish(button)
        button.style().polish(button)

    def _format_delete_button_text(self, count: int) -> str:
        if count <= 0:
            return "Eliminar"
        if count == 1:
            return "Eliminar"
        return f"Eliminar ({count})"

    @Slot()
    def _on_residues_bulk_delete_clicked(self) -> None:
        parent = cast(MainWidget, self)
        if not parent._can_manage_expired_or_residues():
            show_snack_label(parent, "No tienes permisos para gestionar residuos.", "error")
            return
        count = getattr(self, "_selected_residues_count", len(self._selected_residue_ids))
        if count <= 0:
            return
        selected_rows = [
            row for row in self._residues_rows_all if row.batch_id in self._selected_residue_ids
        ]
        if count == 1 and selected_rows:
            self._open_residue_dispose_modal(selected_rows[0])
            return
        title = "Eliminar insumos en residuos"
        message = (
            f"¿Seguro que deseas eliminar {count} insumo(s) seleccionado(s)? "
            "Esta acción no se puede deshacer."
        )
        parent.modal.clear_widgets()
        container = QWidget(parent.modal)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)
        lbl_title = QLabel(title, container)
        lbl_title.setProperty("variant", "modalTitle")
        layout.addWidget(lbl_title)
        lbl_msg = QLabel(message, container)
        lbl_msg.setWordWrap(True)
        layout.addWidget(lbl_msg)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        buttons.setSpacing(12)
        buttons.addStretch(1)
        cancel_btn = Button("Cancelar", parent=container, variant="secondary")
        confirm_btn = Button("Eliminar", parent=container, variant="primary")
        cancel_btn.clicked.connect(self._hide_residue_modal)
        confirm_btn.clicked.connect(lambda: self._confirm_bulk_residue_delete())
        buttons.addWidget(cancel_btn)
        buttons.addWidget(confirm_btn)
        layout.addLayout(buttons)
        parent.modal.add_widget(container)
        parent.modal.panel.setFixedSize(420, 240)
        parent.modal.set_panel_positioner(None)
        parent.modal.set_backdrop_max_alpha(160)
        parent.modal.show_with_fade()

    def _confirm_bulk_residue_delete(self) -> None:
        self._hide_residue_modal()
        asyncio.create_task(self._perform_bulk_residue_delete())

    async def _perform_bulk_residue_delete(self) -> None:
        if not self._selected_residue_ids:
            return
        with perf_span(
            "desktop.residues.bulk_delete",
            selected=len(self._selected_residue_ids),
        ):
            parent = cast(MainWidget, self)
            selected_rows = [
                row for row in self._residues_rows_all if row.batch_id in self._selected_residue_ids
            ]
            bulk_handler = getattr(parent, "_dispose_residue_items", None)
            handler = getattr(parent, "_dispose_residue_item", None)
            failed = False
            if callable(bulk_handler):
                try:
                    result = bulk_handler(selected_rows, success_message="Residuos eliminados")
                    if inspect.iscoroutine(result):
                        result = await result
                    failed = result is False
                except Exception as exc:  # noqa: BLE001
                    failed = True
                    show_snack_label(parent, f"⚠️ Error al eliminar residuos: {exc}", "error")
            elif callable(handler):
                for row in selected_rows:
                    try:
                        result = handler(row)
                        if inspect.iscoroutine(result):
                            await result
                    except Exception as exc:  # noqa: BLE001
                        failed = True
                        show_snack_label(
                            parent,
                            f"⚠️ Error al eliminar residuo {row.batch_id}: {exc}",
                            "error",
                        )
            else:
                failed = True
                show_snack_label(
                    parent,
                    "⚠️ No hay acción configurada para desechar el lote",
                    "error",
                )
            self._selected_residue_ids.clear()
            self._select_all_active = False
            model = getattr(self, "_residues_table_model", None)
            if isinstance(model, ResiduesTableModel):
                model.clear_selection()
            self._update_bulk_delete_button_state()
            if not failed and not callable(bulk_handler):
                show_snack_label(parent, "Residuos eliminados", "success")

    @Slot(object)  # type: ignore[arg-type]
    def _on_residues_theme_changed(self, theme: ThemeDefinition) -> None:
        tab = getattr(self, "Residuos", None)
        if isinstance(tab, QWidget) and not tab.isVisible():
            self._residues_theme_pending = True
            return
        self._residues_theme_pending = False
        rows = len(getattr(self, "_residues_rows_filtered", []))
        with perf_span("desktop.theme.residues.handler.total", theme=theme.name, rows=rows):
            with theme_perf_span(
                "residues.theme_changed.total",
                rows=rows,
            ):
                qss_path = get_resource("gui/tabs/residues_tab.qss")
                try:
                    with theme_perf_span("residues.theme_changed.load_qss"):
                        with open(qss_path, "r", encoding="utf-8") as handler:
                            stylesheet = handler.read()
                except OSError:
                    return

            colors = theme.colors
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
                "input_bg": adjust_lightness(colors.surface, 0.015 if not theme.is_dark else -0.01),
                "input_border": colors.border_subtle,
                "text_primary": colors.text_primary,
                "text_secondary": colors.text_secondary,
                "accent": colors.accent,
                "table_bg": colors.surface,
                "table_border": colors.border_subtle,
                "gridline": adjust_lightness(colors.border_subtle, 0.1),
                "alternate": adjust_lightness(colors.surface, 0.02 if not theme.is_dark else -0.02),
                "accent_soft": adjust_lightness(colors.accent, 0.4 if not theme.is_dark else -0.2),
                "text_on_accent": colors.text_on_accent,
                "header_bg": adjust_lightness(
                    colors.surface_alt, 0.05 if not theme.is_dark else -0.05
                ),
                "radius_md": theme.radius.md,
            }

            with theme_perf_span("residues.theme_changed.render_qss"):
                for key, value in replacements.items():
                    stylesheet = stylesheet.replace(f"{{{key}}}", str(value))

            with theme_perf_span("residues.theme_changed.apply_stylesheet"):
                self.Residuos.setStyleSheet(stylesheet)

            update_focus_frame_item_delegate_theme(self.residues_table, theme)
            self._update_residues_empty_state_icon(theme)

    def _calculate_residues_page_size(self) -> int:
        table = getattr(self, "residues_table", None)
        if not isinstance(table, QTableView):
            return max(1, self._residues_page_size)
        viewport = table.viewport()
        height = viewport.height()
        if height <= 0:
            return max(1, self._residues_page_size)
        header = table.verticalHeader()
        row_height = header.defaultSectionSize() if header is not None else 44
        return max(1, height // max(1, row_height))

    def _on_residues_table_resized(self) -> None:
        """Called on every viewport resize event — starts the debounce timer."""
        timer = getattr(self, "_residues_resize_timer", None)
        if timer is not None:
            timer.start()

    @Slot()
    def _on_residues_resize_debounced(self) -> None:
        """Recalculate page_size after resize settles without changing the selected page."""
        with perf_span("desktop.residues.resize_debounced"):
            if not self._residues_rows_filtered:
                return
            old_page_size = self._residues_page_size
            new_size = self._calculate_residues_page_size()
            if new_size == old_page_size:
                return
            self._residues_page_size = new_size
            total = len(self._residues_rows_filtered)
            self._residues_total_pages = (
                max(1, math.ceil(total / self._residues_page_size)) if total else 1
            )
            self._residues_page = min(max(1, self._residues_page), self._residues_total_pages)
            self._refresh_residues_view()

    def _selected_residues_statuses(self) -> set[str] | None:
        combo = getattr(self, "residues_filter_combo", None)
        if combo is None:
            return None
        data = combo.currentData()
        if not data:
            return None
        return set(data)

    def _set_residues_rows(
        self,
        rows: list[ResidueItemData],
        *,
        keep_page: bool = False,
        goto_last: bool = False,
        target_page: int | None = None,
    ) -> None:
        with perf_span(
            "desktop.residues.set_rows",
            rows=len(rows),
            keep_page=keep_page,
            goto_last=goto_last,
            target_page=target_page,
        ):
            self._residues_rows_all = rows
            if goto_last:
                self._residues_page = max(1, math.ceil(len(rows) / self._residues_page_size))
            elif target_page is not None:
                self._residues_page = max(1, target_page)
            elif not keep_page:
                self._residues_page = 1
            self._apply_residues_filters()
            if target_page is not None and not goto_last:
                clamped = min(max(1, target_page), self._residues_total_pages)
                if self._residues_page != clamped:
                    self._residues_page = clamped
                    self._refresh_residues_view()

    def _sorted_residues_rows(self, rows: list[ResidueItemData]) -> list[ResidueItemData]:
        ordered_rows = list(rows)
        order_by = getattr(self, "_residues_order_by", None)
        if order_by is None:
            return ordered_rows
        descending = order_by.startswith("-")
        field = order_by[1:] if descending else order_by
        if field == "expiration":
            field = "expiration_date"
        key_map = {
            "name": lambda item: str(item.supply_name or "").casefold(),
            "sku": lambda item: str(item.sku or "").casefold(),
            "location_name": lambda item: str(item.location_name or "").casefold(),
            "quantity": lambda item: item.quantity if item.quantity is not None else -1,
            "expiration_date": lambda item: item.expiration_date or datetime.max,
        }
        sort_key = key_map.get(field)
        if sort_key is None:
            return ordered_rows
        return sorted(ordered_rows, key=sort_key, reverse=descending)

    def _apply_residues_filters(self) -> None:
        with perf_span(
            "desktop.residues.apply_filters",
            rows=len(self._residues_rows_all),
            page_size=self._residues_page_size,
        ):
            self._residues_rows_filtered = self._sorted_residues_rows(self._residues_rows_all)
            total = len(self._residues_rows_filtered)
            total_pages = max(1, math.ceil(total / self._residues_page_size)) if total else 1
            self._residues_total_pages = total_pages
            self._residues_page = min(max(1, self._residues_page), total_pages)
            self._refresh_residues_view()
            self._sync_residues_header_checkbox()

    def _refresh_residues_view(self) -> None:
        with perf_span(
            "desktop.residues.refresh_view",
            page=self._residues_page,
            page_size=self._residues_page_size,
            total_rows=len(self._residues_rows_filtered),
        ):
            start = (self._residues_page - 1) * self._residues_page_size
            end = start + self._residues_page_size
            page_rows = self._residues_rows_filtered[start:end]
            self._residues_table_model.set_rows(page_rows)
            total = len(self._residues_rows_filtered)
            if self._residues_has_next_page:
                total += self._residues_page_size
            self.residues_pagination.set_pagination(
                total_items=total,
                current_page=self._residues_page - 1,
                page_size=self._residues_page_size,
            )
            self._update_residues_empty_state()

    def _set_residues_loading(self, is_loading: bool) -> None:
        self._residues_is_loading = is_loading
        self._update_residues_empty_state()

    def _update_residues_empty_state(self) -> None:
        stack = getattr(self, "residues_table_stack", None)
        table = getattr(self, "residues_table", None)
        empty = getattr(self, "residues_empty_state", None)
        if not isinstance(stack, QStackedWidget):
            return
        if not isinstance(table, QWidget) or not isinstance(empty, QWidget):
            return
        has_rows = bool(getattr(self, "_residues_rows_filtered", []))
        is_loading = bool(getattr(self, "_residues_is_loading", False))
        loaded_once = bool(getattr(self, "_residues_loaded_once", False))
        stack.setCurrentWidget(empty if loaded_once and not is_loading and not has_rows else table)

    def _update_residues_empty_state_icon(self, theme: ThemeDefinition) -> None:
        icon_label = getattr(self, "residues_empty_icon", None)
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

    @Slot(object)  # type: ignore[arg-type]
    def _on_residues_page_changed(self, page: int) -> None:
        """Handle pagination widget page change (0-indexed)."""
        asyncio.create_task(self._change_residues_page(page + 1))

    async def _change_residues_page(self, target_page: int) -> None:
        with perf_span("desktop.residues.change_page", target_page=target_page):
            if target_page < 1:
                return
            if self._residues_loading_more:
                self._residues_pending_page = target_page
                return
            loaded_pages = self._loaded_residues_total_pages()
            needs_remote = target_page > loaded_pages and self._residues_has_next_page
            if needs_remote:
                await self._load_more_residues_until_page(target_page)
                loaded_pages = self._loaded_residues_total_pages()
            self._residues_page = min(max(1, target_page), loaded_pages)
            self._refresh_residues_view()
            pending_page = self._residues_pending_page
            self._residues_pending_page = None
            if pending_page is not None and pending_page != self._residues_page:
                asyncio.create_task(self._change_residues_page(pending_page))

    def _loaded_residues_total_pages(self) -> int:
        total = len(self._residues_rows_filtered)
        if total <= 0:
            return 1
        return max(1, math.ceil(total / self._residues_page_size))

    async def _load_more_residues_until_page(self, target_page: int) -> None:
        parent = cast(MainWidget, self)
        query = getattr(parent, "_residues_query", None)
        if query is None:
            return
        required = max(1, target_page) * self._residues_page_size
        self._residues_loading_more = True
        try:
            with perf_span(
                "desktop.residues.load_more",
                target_page=target_page,
                required_rows=required,
            ):
                while len(self._residues_rows_all) < required and getattr(
                    query, "has_next_page", False
                ):
                    fetch_started = perf_counter()
                    await query.fetch_next_page()
                    perf_mark(
                        "desktop.residues.load_more.fetch_next_page",
                        (perf_counter() - fetch_started) * 1000.0,
                        target_page=target_page,
                        loaded_rows=len(self._residues_rows_all),
                        request_id=getattr(query, "last_perf_request_id", None),
                    )
        except Exception as error:  # noqa: BLE001
            if not isinstance(error, ServiceHTTP) or error.status_code != 401:
                show_snack_label(parent, f"⚠️ Error al cargar residuos: {error}", "error")
        finally:
            self._residues_has_next_page = bool(getattr(query, "has_next_page", False))
            self._residues_loading_more = False

    @Slot()
    def _on_residues_search_debounced(self) -> None:
        """Handle debounced search - trigger server-side search."""
        with perf_span("desktop.residues.search_debounced"):
            search_text = self.residues_search_input.text().strip()
            if search_text == self._residues_search_term:
                return
            self._residues_search_perf.on_debounce_fired(search_text)
            self._residues_search_term = search_text
            self._residues_page = 1
            self._reinit_residues_query()

    @Slot(object)  # type: ignore[arg-type]
    def _on_residues_search_changed(self, _: str) -> None:
        self._residues_search_perf.on_input_changed(self.residues_search_input.text())
        self._residues_search_timer.start()

    def _reinit_residues_query(self) -> None:
        """Reinitialize residues query with current search term."""
        self._start_residues_perf_cycle("search")
        self._residues_search_perf.mark_request_started(
            source="remote",
            search=self._residues_search_term or "",
            page_size=RESIDUES_REMOTE_BATCH_SIZE,
        )
        parent = cast(MainWidget, self)
        self._dispose_residues_query()
        # Create new query with search term
        from data_platform.queries.supply import use_residues_query

        query = use_residues_query(
            include_zero=False,
            page_size=RESIDUES_REMOTE_BATCH_SIZE,
            search=self._residues_search_term or None,
            order_by=self._residues_order_by,
        )
        parent.queries.append(query)
        parent._residues_query = query
        self._residues_has_next_page = False
        self._residues_loading_more = False
        self._residues_pending_page = None
        self._attach_residues_query(query)

    def _on_residues_filter_changed(self, _: int) -> None:
        self._residues_page = 1
        self._apply_residues_filters()

    def _open_residue_dispose_modal(self, item: ResidueItemData) -> None:
        parent = cast(MainWidget, self)
        if not parent._can_manage_expired_or_residues():
            show_snack_label(parent, "No tienes permisos para gestionar residuos.", "error")
            return
        parent.modal.clear_widgets()

        container = QWidget(parent.modal)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)

        intro = QLabel(
            "¿Deseas marcar este lote como desechado (eliminado por la empresa de residuos)?",
            container,
        )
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

        buttons_row = QHBoxLayout()
        buttons_row.setContentsMargins(0, 8, 0, 0)
        buttons_row.setSpacing(12)
        buttons_row.addStretch(1)
        cancel_button = Button("Cancelar", parent=container, variant="secondary")
        confirm_button = Button("Desechar", parent=container, variant="primary")
        cancel_button.clicked.connect(self._hide_residue_modal)
        confirm_button.clicked.connect(lambda: self._confirm_residue_dispose(item))
        buttons_row.addWidget(cancel_button)
        buttons_row.addWidget(confirm_button)
        layout.addLayout(buttons_row)

        parent.modal.add_widget(container)
        parent.modal.panel.setFixedSize(420, 340)
        parent.modal.set_panel_positioner(None)
        parent.modal.set_backdrop_max_alpha(160)
        parent.modal.show_with_fade()

    @Slot()
    def _hide_residue_modal(self) -> None:
        parent = cast(MainWidget, self)
        parent.modal.hide_with_fade()
        parent.modal.clear_widgets()

    def _confirm_residue_dispose(self, item: ResidueItemData) -> None:
        self._hide_residue_modal()
        self._handle_residue_dispose(item)

    def _handle_residue_dispose(self, item: ResidueItemData) -> None:
        parent = cast(MainWidget, self)
        handler = getattr(parent, "_dispose_residue_item", None)
        if callable(handler):
            result = handler(item)
            if inspect.iscoroutine(result):
                asyncio.create_task(result)
            return
        show_snack_label(parent, "⚠️ No hay acción configurada para desechar el lote", "error")

    def apply_residues_access_policy(self, policy: "AccessPolicy") -> None:
        can_manage = policy.can_manage_expired_or_residues()
        if hasattr(self, "residues_select_all_button"):
            self.residues_select_all_button.setEnabled(can_manage)
        self._update_bulk_delete_button_state()

    @qasync.asyncSlot()
    async def export_residues_to_excel(self) -> None:
        return None


class ResiduesTableModel(QAbstractTableModel):
    SELECT_COLUMN = 0
    PRODUCT_COLUMN = 1
    SKU_COLUMN = 2
    LOCATION_COLUMN = 3
    QTY_COLUMN = 4
    EXPIRATION_COLUMN = 5
    selected_count_changed = Signal(int)

    def __init__(self, data: list[ResidueItemData], selected_ids: set[int]) -> None:
        super().__init__()
        self._data = data
        self._selected_ids = selected_ids

    def set_rows(self, rows: list[ResidueItemData]) -> None:
        started = perf_counter()
        self.beginResetModel()
        self._data = rows
        self.endResetModel()
        perf_mark(
            "desktop.residues.model.set_rows", (perf_counter() - started) * 1000.0, rows=len(rows)
        )

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:
        return len(self._data)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:
        return 6

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        base_flags = Qt.ItemFlag.ItemIsEnabled
        if index.column() == self.SELECT_COLUMN:
            return base_flags | Qt.ItemFlag.ItemIsUserCheckable
        return base_flags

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
            if column == self.SELECT_COLUMN:
                return ""
            if column == self.PRODUCT_COLUMN:
                return item.supply_name
            if column == self.SKU_COLUMN:
                return item.sku
            if column == self.LOCATION_COLUMN:
                return item.location_name
            if column == self.QTY_COLUMN:
                return item.quantity if item.quantity is not None else ""
            if column == self.EXPIRATION_COLUMN:
                return to_local(item.expiration_date)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in {
            self.QTY_COLUMN,
            self.EXPIRATION_COLUMN,
        }:
            return Qt.AlignmentFlag.AlignCenter
        if role == Qt.ItemDataRole.CheckStateRole and column == self.SELECT_COLUMN:
            row_id = self._row_id(item)
            return (
                Qt.CheckState.Checked if row_id in self._selected_ids else Qt.CheckState.Unchecked
            )
        return None

    def setData(
        self,
        index: QModelIndex | QPersistentModelIndex,
        value: object,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        started = perf_counter()
        if not index.isValid():
            return False
        if index.column() != self.SELECT_COLUMN or role != Qt.ItemDataRole.CheckStateRole:
            return False

        item = self._data[index.row()]
        row_id = self._row_id(item)

        # Normalize any int/Qt.CheckState/boolean payload to a boolean target state.
        if isinstance(value, bool):
            desired_state = value
        else:
            try:
                desired_state = Qt.CheckState(value) == Qt.CheckState.Checked
            except Exception:
                return False

        current_state = row_id in self._selected_ids
        if current_state == desired_state:
            return False

        if desired_state:
            self._selected_ids.add(row_id)
        else:
            self._selected_ids.discard(row_id)

        self._emit_row_selection_changed(index.row())
        self.selected_count_changed.emit(len(self._selected_ids))
        perf_mark(
            "desktop.residues.model.set_data",
            (perf_counter() - started) * 1000.0,
            row=index.row(),
            selected=len(self._selected_ids),
        )
        return True

    def select_all(self) -> None:
        started = perf_counter()
        for row in self._data:
            self._selected_ids.add(self._row_id(row))
        if self._data:
            self._emit_rows_selection_changed(0, len(self._data) - 1)
        self.selected_count_changed.emit(len(self._selected_ids))
        perf_mark(
            "desktop.residues.model.select_all",
            (perf_counter() - started) * 1000.0,
            rows=len(self._data),
            selected=len(self._selected_ids),
        )

    def clear_selection(self) -> None:
        started = perf_counter()
        if not self._selected_ids:
            return
        self._selected_ids.clear()
        if self._data:
            self._emit_rows_selection_changed(0, len(self._data) - 1)
        self.selected_count_changed.emit(len(self._selected_ids))
        perf_mark(
            "desktop.residues.model.clear_selection",
            (perf_counter() - started) * 1000.0,
            rows=len(self._data),
        )

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> str | None:
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal:
            return None
        if section == self.SELECT_COLUMN:
            return ""
        if section == self.PRODUCT_COLUMN:
            return "Producto"
        if section == self.SKU_COLUMN:
            return "SKU"
        if section == self.LOCATION_COLUMN:
            return "Ubicación"
        if section == self.QTY_COLUMN:
            return "Cantidad"
        if section == self.EXPIRATION_COLUMN:
            return "Fecha de vencimiento"
        return ""

    def item_at(self, row: int) -> ResidueItemData | None:
        if 0 <= row < len(self._data):
            return self._data[row]
        return None

    @staticmethod
    def _row_id(item: ResidueItemData) -> int:
        return item.batch_id

    def _is_row_selected(self, item: ResidueItemData) -> bool:
        return self._row_id(item) in self._selected_ids

    def is_row_highlighted(self, row: int) -> bool:
        item = self.item_at(row)
        return self._is_row_selected(item) if item is not None else False

    def _emit_row_selection_changed(self, row: int) -> None:
        self._emit_rows_selection_changed(row, row)

    def _emit_rows_selection_changed(self, first_row: int, last_row: int) -> None:
        if not self._data:
            return
        top_left = self.index(first_row, self.SELECT_COLUMN)
        bottom_right = self.index(last_row, self.columnCount() - 1)
        self.dataChanged.emit(
            top_left,
            bottom_right,
            [
                Qt.ItemDataRole.CheckStateRole,
            ],
        )


def _build_residues_workbook(items: list[ResidueItemData]) -> Workbook:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Residuos"
    worksheet.append(RESIDUES_HEADERS[1:-1])
    for item in items:
        worksheet.append(
            [
                item.supply_name,
                item.sku,
                item.location_name,
                item.quantity,
                to_local(item.expiration_date),
            ]
        )
    _autosize(worksheet)
    return workbook


def _autosize(worksheet: Worksheet) -> None:
    for col_idx, column in enumerate(worksheet.columns, start=1):
        max_len = 0
        for cell in column:
            value = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, len(value))
        worksheet.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 2, 60)


__all__ = [
    "ResiduesTabMixin",
    "ResiduesTableModel",
    "RESIDUE_STATUS_STORED",
    "RESIDUE_STATUS_DISPOSED",
]
