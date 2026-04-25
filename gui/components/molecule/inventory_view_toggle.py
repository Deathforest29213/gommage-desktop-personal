from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSizePolicy, QWidget

from gui.components.particle.button import Button


class InventoryViewToggle(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inventoryToggleRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.view_inventory_button = Button("Inventario", parent=self, variant="secondary")
        self.view_inventory_button.setCheckable(True)
        self.view_inventory_button.setChecked(True)
        self.view_inventory_button.setObjectName("inventoryViewInventoryButton")
        self.view_lots_button = Button("Lotes", parent=self, variant="secondary")
        self.view_lots_button.setCheckable(True)
        self.view_lots_button.setObjectName("inventoryViewLotsButton")
        layout.addWidget(self.view_inventory_button)
        layout.addWidget(self.view_lots_button)

        self.alert_filter_label = QLabel("Estado:", self)
        self.alert_filter_label.setObjectName("inventoryAlertFilterLabel")
        layout.addSpacing(12)
        layout.addWidget(self.alert_filter_label)

        self.alert_filter_combo = QComboBox(self)
        self.alert_filter_combo.setObjectName("inventoryAlertFilter")
        self.alert_filter_combo.addItem("Todos", "all")
        self.alert_filter_combo.addItem("Stock crítico", "critical")
        self.alert_filter_combo.addItem("Por vencer", "expiring")
        self.alert_filter_combo.addItem("Riesgo de quiebre", "stockout_risk")
        self.alert_filter_combo.addItem("Riesgo por vencimiento", "expiration_risk")
        self.alert_filter_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.alert_filter_combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._fit_combo_width(self.alert_filter_combo)
        layout.addWidget(self.alert_filter_combo)

        self.alert_scope_label = QLabel("Alcance:", self)
        self.alert_scope_label.setObjectName("inventoryAlertScopeLabel")
        layout.addWidget(self.alert_scope_label)

        self.alert_scope_combo = QComboBox(self)
        self.alert_scope_combo.setObjectName("inventoryAlertScope")
        self.alert_scope_combo.addItem("Consolidado", "consolidated")
        self.alert_scope_combo.addItem("Por bodega", "location")
        self.alert_scope_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.alert_scope_combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._fit_combo_width(self.alert_scope_combo)
        layout.addWidget(self.alert_scope_combo)
        scope_index = self.alert_scope_combo.findData("location")
        if scope_index >= 0:
            self.alert_scope_combo.setCurrentIndex(scope_index)
        self.alert_scope_label.hide()
        self.alert_scope_combo.hide()

        layout.addStretch(1)

        self.action_movimiento = Button("Movimiento", parent=self, variant="secondary")
        layout.addWidget(self.action_movimiento)

    @staticmethod
    def _fit_combo_width(combo: QComboBox) -> None:
        font_metrics = combo.fontMetrics()
        content_width = max(
            (
                font_metrics.horizontalAdvance(combo.itemText(index))
                for index in range(combo.count())
            ),
            default=0,
        )
        # Include left/right padding plus the drop-down affordance.
        combo.setFixedWidth(max(120, content_width + 64))
