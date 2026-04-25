"""Lot selection table model with checkbox column for multi-select."""

from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
    Signal,
)

from gui.utils import to_local

if TYPE_CHECKING:
    from gui.data_models import InventoryItemData


LOT_SELECTION_HEADERS = [
    "",  # Checkbox column
    "Nombre",
    "Lote",
    "Ubicación",
    "Cantidad",
    "Vencimiento",
]


class LotSelectionTableModel(QAbstractTableModel):
    """Table model for lot selection with checkbox support."""

    SELECT_COLUMN = 0
    NAME_COLUMN = 1
    LOT_COLUMN = 2
    LOCATION_COLUMN = 3
    QTY_COLUMN = 4
    EXPIRATION_COLUMN = 5

    selection_changed = Signal(int)

    def __init__(
        self,
        data: list["InventoryItemData"] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._data: list["InventoryItemData"] = data or []
        self._selected_row_keys: set[tuple[int, int | None, int]] = set()

    def set_rows(self, rows: list["InventoryItemData"]) -> None:
        self.beginResetModel()
        self._data = rows
        self._selected_row_keys.clear()
        self.endResetModel()
        self.selection_changed.emit(0)

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:
        return len(self._data)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:
        return len(LOT_SELECTION_HEADERS)

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        base_flags = Qt.ItemFlag.ItemIsEnabled
        if index.column() == self.SELECT_COLUMN:
            return base_flags | Qt.ItemFlag.ItemIsUserCheckable
        return base_flags

    def data(
        self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> object | None:
        if not index.isValid():
            return None
        row_idx = index.row()
        if row_idx < 0 or row_idx >= len(self._data):
            return None

        item = self._data[row_idx]
        column = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if column == self.SELECT_COLUMN:
                return ""
            if column == self.NAME_COLUMN:
                return item.supply_name or "—"
            if column == self.LOT_COLUMN:
                return item.batch_code or "—"
            if column == self.LOCATION_COLUMN:
                return item.location_name or "—"
            if column == self.QTY_COLUMN:
                return str(item.quantity) if item.quantity is not None else "—"
            if column == self.EXPIRATION_COLUMN:
                return to_local(item.expiration_date) or "—"

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column in {self.QTY_COLUMN, self.EXPIRATION_COLUMN}:
                return Qt.AlignmentFlag.AlignCenter

        if role == Qt.ItemDataRole.CheckStateRole and column == self.SELECT_COLUMN:
            row_key = self._row_key(item)
            return (
                Qt.CheckState.Checked
                if row_key in self._selected_row_keys
                else Qt.CheckState.Unchecked
            )
        return None

    def setData(
        self,
        index: QModelIndex | QPersistentModelIndex,
        value: object,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if not index.isValid():
            return False
        if index.column() != self.SELECT_COLUMN or role != Qt.ItemDataRole.CheckStateRole:
            return False

        row_idx = index.row()
        if row_idx < 0 or row_idx >= len(self._data):
            return False

        item = self._data[row_idx]
        row_key = self._row_key(item)

        if isinstance(value, bool):
            desired_state = value
        else:
            try:
                desired_state = Qt.CheckState(value) == Qt.CheckState.Checked
            except Exception:
                return False

        current_state = row_key in self._selected_row_keys
        if current_state == desired_state:
            return False

        if desired_state:
            self._selected_row_keys.add(row_key)
        else:
            self._selected_row_keys.discard(row_key)

        self._emit_row_selection_changed(index.row())
        self.selection_changed.emit(len(self._selected_row_keys))
        return True

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> str | None:
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal:
            return None
        if 0 <= section < len(LOT_SELECTION_HEADERS):
            return LOT_SELECTION_HEADERS[section]
        return None

    def select_all(self) -> None:
        for row in self._data:
            self._selected_row_keys.add(self._row_key(row))
        if self._data:
            self._emit_rows_selection_changed(0, len(self._data) - 1)
        self.selection_changed.emit(len(self._selected_row_keys))

    def clear_selection(self) -> None:
        if not self._selected_row_keys:
            return
        self._selected_row_keys.clear()
        if self._data:
            self._emit_rows_selection_changed(0, len(self._data) - 1)
        self.selection_changed.emit(0)

    def get_selected_batch_ids(self) -> list[int]:
        return [item.batch_id for item in self.get_selected_items()]

    def get_selected_items(self) -> list["InventoryItemData"]:
        return [item for item in self._data if self._row_key(item) in self._selected_row_keys]

    def item_at(self, row: int) -> "InventoryItemData | None":
        if 0 <= row < len(self._data):
            return self._data[row]
        return None

    def is_all_selected(self) -> bool:
        if not self._data:
            return False
        return all(self._row_key(item) in self._selected_row_keys for item in self._data)

    def selected_count(self) -> int:
        return len(self._selected_row_keys)

    def _is_row_selected(self, item: "InventoryItemData") -> bool:
        return self._row_key(item) in self._selected_row_keys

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

    @staticmethod
    def _row_key(item: "InventoryItemData") -> tuple[int, int | None, int]:
        return (item.batch_id, item.location_id, item.id)


__all__ = ["LotSelectionTableModel", "LOT_SELECTION_HEADERS"]
