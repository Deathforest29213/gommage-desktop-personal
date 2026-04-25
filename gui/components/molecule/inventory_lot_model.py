from typing import List

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt

from gui.data_models import InventoryItemData
from gui.inventory_alerts import ALERT_CRITICAL, ALERT_EXPIRING, available_qty
from gui.utils import to_local


class InventoryLotModel(QAbstractTableModel):
    HEADERS = [
        "Producto",
        "Código de lote",
        "Ubicación",
        "Cantidad",
        "Próx. vencimiento",
        "Estado",
    ]

    def __init__(self, rows: List[InventoryItemData] | None = None) -> None:
        super().__init__()
        self._rows: List[InventoryItemData] = list(rows or [])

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
        item = self._rows[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return item.supply_name or item.supply_id
            if column == 1:
                return item.batch_code or ""
            if column == 2:
                return item.location_name or item.location_id
            if column == 3:
                return available_qty(item)
            if column == 4:
                return to_local(item.expiration_date) or "—"
            if column == 5:
                return self._status_for_item(item)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in {3, 4, 5}:
            return Qt.AlignmentFlag.AlignCenter
        return None

    @staticmethod
    def _status_for_item(item: InventoryItemData) -> str:
        qty = available_qty(item)
        days = item.days_to_expire if item.days_to_expire is not None else 9999
        critical_qty = item.critical_qty
        if critical_qty is not None and qty <= critical_qty:
            return ALERT_CRITICAL
        if 0 <= days <= 30:
            return ALERT_EXPIRING
        return "OK"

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

    def set_rows(self, rows: List[InventoryItemData]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def append_rows(self, rows: List[InventoryItemData]) -> None:
        if not rows:
            return
        start = len(self._rows)
        self.beginInsertRows(QModelIndex(), start, start + len(rows) - 1)
        self._rows.extend(rows)
        self.endInsertRows()

    def get_row(self, index: int) -> InventoryItemData | None:
        """Safely retrieve a row by index."""
        if 0 <= index < len(self._rows):
            return self._rows[index]
        return None
