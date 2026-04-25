from dataclasses import dataclass
from datetime import datetime
from typing import List

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt


@dataclass
class InventoryAggregateRow:
    supply_id: int | None
    product: str
    sku: str
    location: str
    total_available: int
    lot_count: int
    next_expiration: str
    status: str
    next_expiration_date: datetime | None = None


class InventoryAggregateModel(QAbstractTableModel):
    HEADERS = [
        "Producto",
        "SKU",
        "Ubicación",
        "Disponible total",
        "Lotes",
    ]

    def __init__(self, rows: List[InventoryAggregateRow] | None = None) -> None:
        super().__init__()
        self._rows: List[InventoryAggregateRow] = list(rows or [])

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return len(self._rows)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return len(self.HEADERS)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object | None:
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return row.product
            if col == 1:
                return row.sku
            if col == 2:
                return row.location
            if col == 3:
                return row.total_available
            if col == 4:
                return row.lot_count
        if role == Qt.ItemDataRole.TextAlignmentRole and col in {3, 4}:
            return Qt.AlignmentFlag.AlignCenter
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object | None:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            try:
                return self.HEADERS[section]
            except IndexError:
                return ""
        return str(section + 1)

    def set_rows(self, rows: List[InventoryAggregateRow]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def get_row(self, index: int) -> InventoryAggregateRow | None:
        """Safely retrieve a row by index."""
        if 0 <= index < len(self._rows):
            return self._rows[index]
        return None
