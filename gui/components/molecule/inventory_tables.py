from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from gui.utils import install_focus_frame_item_delegate


class InventoryTables(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inventoryTablesWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            "#inventoryTablesWidget { background: transparent; }"
            "#inventoryFooterContainer { background: transparent; }"
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.table_aggregate = QTableView(self)
        self.table_aggregate.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.table_aggregate.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table_aggregate.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table_aggregate.setAlternatingRowColors(True)
        self.table_aggregate.verticalHeader().hide()
        self.table_aggregate.verticalHeader().setDefaultSectionSize(40)
        header_agg = self.table_aggregate.horizontalHeader()
        header_agg.setStretchLastSection(False)
        header_agg.setSectionsMovable(False)
        self.table_aggregate.setObjectName("inventoryAggregateTable")
        install_focus_frame_item_delegate(self.table_aggregate)
        layout.addWidget(self.table_aggregate)

        self.table_lots = QTableView(self)
        self.table_lots.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.table_lots.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table_lots.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table_lots.setAlternatingRowColors(True)
        self.table_lots.verticalHeader().hide()
        self.table_lots.verticalHeader().setDefaultSectionSize(40)
        header_lot = self.table_lots.horizontalHeader()
        header_lot.setStretchLastSection(False)
        header_lot.setSectionsMovable(False)
        self.table_lots.setObjectName("inventoryLotsTable")
        install_focus_frame_item_delegate(self.table_lots)
        self.table_lots.hide()
        layout.addWidget(self.table_lots)
