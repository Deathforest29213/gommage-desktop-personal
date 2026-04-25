from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QPushButton, QSizePolicy, QWidget


class QuantityPill(QFrame):
    valueChanged = Signal(int)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        minimum: int = 1,
        maximum: int = 1_000_000,
        initial_value: int = 1,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("quantityPill")
        self._min = minimum
        self._max = maximum

        self.setMinimumHeight(40)
        self.setMaximumHeight(40)
        self.setMinimumWidth(160)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Decrement button
        self.btn_minus = QPushButton("—", self)
        self.btn_minus.setObjectName("quantityMinus")
        self.btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_minus.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_minus.setFixedHeight(40)
        self.btn_minus.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_minus.clicked.connect(self._decrement)

        # Increment button
        self.btn_plus = QPushButton("+", self)
        self.btn_plus.setObjectName("quantityPlus")
        self.btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_plus.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_plus.setFixedHeight(40)
        self.btn_plus.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_plus.clicked.connect(self._increment)

        # Value input
        self.input = QLineEdit(self)
        self.input.setObjectName("quantityValue")
        self.input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.input.setFrame(False)
        self.input.setValidator(QIntValidator(self._min, self._max, self))
        self.input.editingFinished.connect(self._on_editing_finished)

        # Styles for input to ensure it merges seamlessly
        self.input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout.addWidget(self.btn_minus, 1)
        layout.addWidget(self.input, 3)
        layout.addWidget(self.btn_plus, 1)

        self.setValue(initial_value)

    def value(self) -> int:
        try:
            return int(self.input.text())
        except ValueError:
            return self._min

    def setValue(self, val: int) -> None:
        clamped = max(self._min, min(val, self._max))
        self.input.setText(str(clamped))
        self.valueChanged.emit(clamped)

    @Slot()
    def _increment(self) -> None:
        curr = self.value()
        self.setValue(curr + 1)

    @Slot()
    def _decrement(self) -> None:
        curr = self.value()
        self.setValue(curr - 1)

    @Slot()
    def _on_editing_finished(self) -> None:
        # Enforce limits when typing manually
        val = self.value()
        if val < self._min:
            self.setValue(self._min)
        elif val > self._max:
            self.setValue(self._max)
