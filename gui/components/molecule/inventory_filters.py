from PySide6.QtWidgets import QHBoxLayout, QWidget

from gui.components.particle.search_input import SearchInput


class InventoryFilters(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inventoryFiltersRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.search_input = SearchInput("Buscar por producto, SKU, lote o ubicación", parent=self)
        layout.addWidget(self.search_input, stretch=1)
