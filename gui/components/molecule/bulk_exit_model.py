"""Bulk exit table model with editable quantity and reason columns."""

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


BULK_EXIT_HEADERS = [
    "Nombre",
    "Lote",
    "Ubicación",
    "Cantidad",
    "Razón",
    "Vencimiento",
]


class ExitLineData:
    """Data for a single exit line with editable fields."""

    __slots__ = ("item", "quantity", "reason", "max_quantity")

    def __init__(self, item: "InventoryItemData", quantity: int = 1, reason: str = "") -> None:
        self.item = item
        self.max_quantity = item.quantity if item.quantity is not None else 9999
        self.quantity = min(quantity, self.max_quantity)
        self.reason = reason


class BulkExitTableModel(QAbstractTableModel):
    """Table model for bulk exit with editable quantity and reason columns.

    Signals:
        data_changed(): Emitted when any editable data changes
    """

    NAME_COLUMN = 0
    LOT_COLUMN = 1
    LOCATION_COLUMN = 2
    QTY_COLUMN = 3
    REASON_COLUMN = 4
    EXPIRATION_COLUMN = 5

    data_modified = Signal()

    def __init__(
        self,
        items: list["InventoryItemData"] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._lines: list[ExitLineData] = []
        if items:
            self.set_items(items)

    def set_items(self, items: list["InventoryItemData"]) -> None:
        """Set items and create exit lines with default quantity=1."""
        self.beginResetModel()
        self._lines = [ExitLineData(item, quantity=1, reason="") for item in items]
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:
        return len(self._lines)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:
        return len(BULK_EXIT_HEADERS)

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags

        base_flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

        # Only quantity and reason columns are editable
        if index.column() in {self.QTY_COLUMN, self.REASON_COLUMN}:
            return base_flags | Qt.ItemFlag.ItemIsEditable

        return base_flags

    def data(
        self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> object | None:
        if not index.isValid():
            return None

        row_idx = index.row()
        if row_idx < 0 or row_idx >= len(self._lines):
            return None

        line = self._lines[row_idx]
        item = line.item
        column = index.column()

        if role in {Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole}:
            if column == self.NAME_COLUMN:
                return item.supply_name or "—"
            if column == self.LOT_COLUMN:
                return item.batch_code or "—"
            if column == self.LOCATION_COLUMN:
                return item.location_name or "—"
            if column == self.QTY_COLUMN:
                return line.quantity
            if column == self.REASON_COLUMN:
                return line.reason
            if column == self.EXPIRATION_COLUMN:
                return to_local(item.expiration_date) or "—"

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column == self.QTY_COLUMN:
                return Qt.AlignmentFlag.AlignCenter
            if column == self.EXPIRATION_COLUMN:
                return Qt.AlignmentFlag.AlignCenter

        # Tooltip for max quantity
        if role == Qt.ItemDataRole.ToolTipRole and column == self.QTY_COLUMN:
            return f"Máximo disponible: {line.max_quantity}"

        return None

    def setData(
        self,
        index: QModelIndex | QPersistentModelIndex,
        value: object,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if not index.isValid() or role != Qt.ItemDataRole.EditRole:
            return False

        row_idx = index.row()
        if row_idx < 0 or row_idx >= len(self._lines):
            return False

        line = self._lines[row_idx]
        column = index.column()

        if column == self.QTY_COLUMN:
            if isinstance(value, bool):
                return False
            if isinstance(value, (int, float, str)):
                try:
                    new_qty = int(value)
                except (ValueError, TypeError):
                    return False
            else:
                return False

            # Clamp to valid range
            new_qty = max(1, min(new_qty, line.max_quantity))

            if new_qty == line.quantity:
                return False

            line.quantity = new_qty
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.DisplayRole])
            self.data_modified.emit()
            return True

        if column == self.REASON_COLUMN:
            new_reason = str(value).strip()
            if new_reason == line.reason:
                return False

            line.reason = new_reason
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.DisplayRole])
            self.data_modified.emit()
            return True

        return False

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> str | None:
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal:
            return None
        if 0 <= section < len(BULK_EXIT_HEADERS):
            return BULK_EXIT_HEADERS[section]
        return None

    def get_exit_data(self) -> list[dict[str, int | str]]:
        """Get exit data for all lines.

        Returns:
            List of dicts with batch_id, quantity, reason, and supply_name
        """
        return [
            {
                "batch_id": line.item.batch_id,
                "quantity": line.quantity,
                "reason": line.reason,
                "supply_name": line.item.supply_name,
            }
            for line in self._lines
        ]

    def validate_all(self) -> tuple[bool, str]:
        """Validate all lines.

        Returns:
            Tuple of (is_valid, error_message)
        """
        for idx, line in enumerate(self._lines):
            if line.quantity <= 0:
                return False, f"La cantidad en la fila {idx + 1} debe ser mayor a 0"
            if line.quantity > line.max_quantity:
                return (
                    False,
                    f"La cantidad en la fila {idx + 1} excede el disponible ({line.max_quantity})",
                )
            if not line.reason.strip():
                return False, f"La razón de salida en la fila {idx + 1} no puede estar vacía"
        return True, ""

    def total_lines(self) -> int:
        """Get total number of lines."""
        return len(self._lines)


__all__ = ["BulkExitTableModel", "ExitLineData", "BULK_EXIT_HEADERS"]
