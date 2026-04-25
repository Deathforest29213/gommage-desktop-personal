"""Lot selection modal widget for multi-lot selection in inventory flows."""

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPoint, QSize, Qt, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from gui.components.molecule.lot_selection_model import LotSelectionTableModel
from gui.components.molecule.section_card import SectionCard
from gui.components.particle.button import Button
from gui.style.theme import THEMES, ThemeDefinition, ThemeManager
from gui.utils import (
    build_colored_svg_icon,
    get_resource,
    install_focus_frame_item_delegate,
    update_focus_frame_item_delegate_theme,
)

if TYPE_CHECKING:
    from gui.data_models import InventoryItemData


class _LotSelectionPointerFilter(QObject):
    """Guard row toggles so they only happen on true clicks, not drags."""

    def __init__(self, modal: "LotSelectionModal") -> None:
        super().__init__(modal)
        self._modal = modal

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        event_type = event.type()
        if event_type not in {
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonRelease,
        }:
            return super().eventFilter(watched, event)

        pos = self._extract_point(event)
        if pos is None:
            return super().eventFilter(watched, event)

        table = self._modal._table
        index = table.indexAt(pos)

        if event_type == QEvent.Type.MouseButtonPress:
            button = getattr(event, "button", lambda: Qt.MouseButton.NoButton)()
            if button != Qt.MouseButton.LeftButton or not index.isValid():
                return super().eventFilter(watched, event)
            self._modal._on_pointer_press(index, pos)
            return True

        if event_type == QEvent.Type.MouseMove:
            buttons = getattr(event, "buttons", lambda: Qt.MouseButton.NoButton)()
            if not (buttons & Qt.MouseButton.LeftButton):
                return super().eventFilter(watched, event)
            if not self._modal.has_pending_pointer_interaction():
                return super().eventFilter(watched, event)
            self._modal._on_pointer_move(index if index.isValid() else QModelIndex(), pos)
            return True

        button = getattr(event, "button", lambda: Qt.MouseButton.NoButton)()
        if button != Qt.MouseButton.LeftButton or not self._modal.has_pending_pointer_interaction():
            return super().eventFilter(watched, event)
        self._modal._on_pointer_release(index if index.isValid() else QModelIndex(), pos)
        return True

    @staticmethod
    def _extract_point(event: QEvent) -> QPoint | None:
        position = getattr(event, "position", None)
        if callable(position):
            try:
                point_f = position()
                return QPoint(int(point_f.x()), int(point_f.y()))
            except Exception:
                return None
        pos = getattr(event, "pos", None)
        if callable(pos):
            try:
                point = pos()
                return QPoint(int(point.x()), int(point.y()))
            except Exception:
                return None
        return None


class LotSelectionModal(QWidget):
    """Modal widget for selecting multiple lots from inventory.

    Signals:
        lots_confirmed(list[InventoryItemData]): Emitted when user clicks Continuar
        cancelled(): Emitted when user clicks Atrás or closes modal
    """

    lots_confirmed = Signal(list)  # List of InventoryItemData
    cancelled = Signal()
    new_lot_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        title: str = "Seleccionar lotes para salida",
        subtitle: str = "Marca los lotes a los que quieres aplicar esta salida",
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._subtitle = subtitle
        self._current_theme = THEMES[ThemeManager._current_theme_name]
        self._pointer_press_index: QModelIndex | None = None
        self._pointer_press_pos = QPoint()
        self._pointer_dragged = False
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setObjectName("lotSelectionModal")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._card = SectionCard(
            self._title,
            self._subtitle,
            parent=self,
        )
        self._card.setObjectName("lotSelectionCard")
        self._card.setSizePolicy(
            QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        )

        body_layout = self._card.body_layout()
        body_layout.setSpacing(12)

        table_panel = QFrame(self._card)
        table_panel.setObjectName("lotSelectionTablePanel")
        table_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        panel_layout = QVBoxLayout(table_panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(0)

        header_label = QLabel("Selecciona los lotes para esta salida:", table_panel)
        header_label.setObjectName("lotSelectionTableHeader")
        header_label.setContentsMargins(16, 12, 16, 8)
        self._header_label = header_label
        panel_layout.addWidget(header_label)

        self._table = QTableView(table_panel)
        self._table.setObjectName("lotSelectionTable")
        self._table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableView.SelectionMode.NoSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setDragEnabled(False)
        self._table.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self._table.verticalHeader().hide()
        self._table.verticalHeader().setDefaultSectionSize(44)
        self._table.setMinimumHeight(200)

        self._model = LotSelectionTableModel(parent=self)
        self._table.setModel(self._model)
        install_focus_frame_item_delegate(
            self._table,
            theme=THEMES[ThemeManager._current_theme_name],
        )
        self._configure_columns()
        self._install_pointer_guard()

        self._model.selection_changed.connect(self._on_selection_changed)
        self._model.dataChanged.connect(self._on_model_data_changed)

        panel_layout.addWidget(self._table, stretch=1)
        body_layout.addWidget(table_panel, stretch=1)

        footer = QWidget(self._card)
        footer.setObjectName("lotSelectionFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(0, 12, 0, 0)
        footer_layout.setSpacing(12)

        self._select_all_btn = Button("Seleccionar todos", parent=footer, variant="secondary")
        self._select_all_btn.setObjectName("lotSelectionSelectAllBtn")
        self._select_all_btn.clicked.connect(self._on_select_all_clicked)
        footer_layout.addWidget(self._select_all_btn)

        self._new_lot_btn = Button("Nuevo", parent=footer, variant="secondary")
        self._new_lot_btn.setObjectName("lotSelectionNewLotBtn")
        self._new_lot_btn.installEventFilter(self)
        self._new_lot_btn.pressed.connect(self._refresh_new_lot_icon)
        self._new_lot_btn.released.connect(self._refresh_new_lot_icon)
        self.apply_theme(self._current_theme)
        self._new_lot_btn.clicked.connect(self.new_lot_requested.emit)
        footer_layout.addWidget(self._new_lot_btn)

        footer_layout.addStretch(1)

        self._back_btn = Button("Atrás", parent=footer, variant="secondary")
        self._back_btn.setObjectName("lotSelectionBackBtn")
        self._back_btn.clicked.connect(self._on_back_clicked)
        footer_layout.addWidget(self._back_btn)

        self._continue_btn = Button("Continuar", parent=footer, variant="primary")
        self._continue_btn.setObjectName("lotSelectionContinueBtn")
        self._continue_btn.clicked.connect(self._on_continue_clicked)
        self._continue_btn.setEnabled(False)
        footer_layout.addWidget(self._continue_btn)

        body_layout.addWidget(footer)
        layout.addWidget(self._card)

    def _configure_columns(self) -> None:
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(0, 40)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

    def _install_pointer_guard(self) -> None:
        self._pointer_filter = _LotSelectionPointerFilter(self)
        self._table.viewport().installEventFilter(self._pointer_filter)

    def has_pending_pointer_interaction(self) -> bool:
        return self._pointer_press_index is not None

    def _on_pointer_press(self, index: QModelIndex, pos: QPoint) -> None:
        self._pointer_press_index = QModelIndex(index)
        self._pointer_press_pos = QPoint(pos)
        self._pointer_dragged = False
        self._table.setCurrentIndex(index)

    def _on_pointer_move(self, index: QModelIndex, pos: QPoint) -> None:
        press_index = self._pointer_press_index
        if press_index is None:
            return
        distance = (pos - self._pointer_press_pos).manhattanLength()
        moved_to_other_row = index.isValid() and index.row() != press_index.row()
        if self._pointer_dragged or (
            distance <= QApplication.startDragDistance() and not moved_to_other_row
        ):
            return
        self._pointer_dragged = True

    def _on_pointer_release(self, index: QModelIndex, pos: QPoint) -> None:
        press_index = self._pointer_press_index
        dragged = self._pointer_dragged
        self._pointer_press_index = None
        self._pointer_dragged = False

        if press_index is None:
            return

        same_row = index.isValid() and index.row() == press_index.row()
        same_column = index.isValid() and index.column() == press_index.column()

        if dragged:
            return
        if not same_row:
            return
        if press_index.column() == LotSelectionTableModel.SELECT_COLUMN and not same_column:
            return

        check_index = self._model.index(press_index.row(), LotSelectionTableModel.SELECT_COLUMN)
        source = (
            "checkbox-click"
            if press_index.column() == LotSelectionTableModel.SELECT_COLUMN
            else "row-click"
        )
        self._toggle_row_selection(check_index, source=source)

    def _toggle_row_selection(self, index: QModelIndex, *, source: str) -> None:
        if not index.isValid():
            return
        current_state = self._model.data(index, Qt.ItemDataRole.CheckStateRole)
        next_state = (
            Qt.CheckState.Unchecked
            if current_state == Qt.CheckState.Checked
            else Qt.CheckState.Checked
        )
        self._model.setData(index, next_state, Qt.ItemDataRole.CheckStateRole)

    def set_lots(self, lots: list["InventoryItemData"]) -> None:
        self._model.set_rows(lots)
        self._update_select_all_button()
        self._continue_btn.setEnabled(False)

    @Slot(object)  # type: ignore[arg-type]
    def _on_selection_changed(self, count: int) -> None:
        self._continue_btn.setEnabled(count > 0)
        self._update_select_all_button()

    def _on_model_data_changed(
        self,
        top_left: QModelIndex,
        bottom_right: QModelIndex,
        roles: list[int] | None,
    ) -> None:
        return None

    def _update_select_all_button(self) -> None:
        is_all_selected = self._model.is_all_selected()
        self._select_all_btn.setProperty("variant", "primary" if is_all_selected else "secondary")
        self._select_all_btn.style().unpolish(self._select_all_btn)
        self._select_all_btn.style().polish(self._select_all_btn)

    @Slot()
    def _on_select_all_clicked(self) -> None:
        if self._model.is_all_selected():
            self._model.clear_selection()
        else:
            self._model.select_all()

    @Slot()
    def _on_back_clicked(self) -> None:
        self.cancelled.emit()

    @Slot()
    def _on_continue_clicked(self) -> None:
        selected = self._model.get_selected_items()
        if selected:
            self.lots_confirmed.emit(selected)

    def get_selected_items(self) -> list["InventoryItemData"]:
        return self._model.get_selected_items()

    def card(self) -> SectionCard:
        return self._card

    def set_new_lot_button_visible(self, visible: bool) -> None:
        self._new_lot_btn.setVisible(visible)

    def set_table_header_visible(self, visible: bool) -> None:
        self._header_label.setVisible(visible)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is getattr(self, "_new_lot_btn", None) and event.type() in {
            QEvent.Type.Enter,
            QEvent.Type.Leave,
            QEvent.Type.EnabledChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        }:
            self._refresh_new_lot_icon()
        return super().eventFilter(watched, event)

    def apply_theme(self, theme: ThemeDefinition) -> None:
        self._current_theme = theme
        self._apply_table_palette(theme)
        update_focus_frame_item_delegate_theme(self._table, theme)
        self._refresh_new_lot_icon()
        self._table.style().unpolish(self._table)
        self._table.style().polish(self._table)
        self._table.viewport().update()
        self._table.horizontalHeader().viewport().update()

    def _apply_table_palette(self, theme: ThemeDefinition) -> None:
        colors = theme.colors
        table_palette = self._table.palette()
        table_palette.setColor(QPalette.ColorRole.Base, QColor(colors.surface))
        table_palette.setColor(QPalette.ColorRole.AlternateBase, QColor(colors.surface_alt))
        table_palette.setColor(QPalette.ColorRole.Window, QColor(colors.surface))
        table_palette.setColor(QPalette.ColorRole.Text, QColor(colors.text_primary))
        table_palette.setColor(QPalette.ColorRole.WindowText, QColor(colors.text_primary))
        table_palette.setColor(QPalette.ColorRole.Highlight, QColor(colors.accent))
        table_palette.setColor(QPalette.ColorRole.HighlightedText, QColor(colors.text_on_accent))
        self._table.setPalette(table_palette)
        self._table.viewport().setPalette(table_palette)

        header = self._table.horizontalHeader()
        header_palette = header.palette()
        header_palette.setColor(QPalette.ColorRole.Base, QColor(colors.surface_alt))
        header_palette.setColor(QPalette.ColorRole.Window, QColor(colors.surface_alt))
        header_palette.setColor(QPalette.ColorRole.Button, QColor(colors.surface_alt))
        header_palette.setColor(QPalette.ColorRole.Text, QColor(colors.text_primary))
        header_palette.setColor(QPalette.ColorRole.WindowText, QColor(colors.text_primary))
        header_palette.setColor(QPalette.ColorRole.ButtonText, QColor(colors.text_primary))
        header.setPalette(header_palette)

        self._header_label.setStyleSheet(
            f"color: {colors.text_primary}; font-weight: {theme.typography.weight_medium};"
        )

    def _refresh_new_lot_icon(self) -> None:
        button = getattr(self, "_new_lot_btn", None)
        if button is None:
            return

        theme = self._current_theme
        if not button.isEnabled():
            icon_color = theme.colors.disabled_text
        elif button.isDown() or button.underMouse():
            icon_color = theme.colors.accent_pressed
        else:
            icon_color = theme.colors.text_on_accent

        icon_size = QSize(20, 20)
        icon = build_colored_svg_icon(
            "assets/icons/add-circle-outline.svg",
            icon_color,
            icon_size,
        )
        button.setIcon(icon or QIcon(get_resource("assets/icons/add-circle-outline.svg")))
        button.setIconSize(icon_size)


__all__ = ["LotSelectionModal"]
