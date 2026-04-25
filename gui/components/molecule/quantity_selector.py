from typing import TYPE_CHECKING, Optional

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QFont, QIntValidator
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

if TYPE_CHECKING:
    from gui.style.theme import ThemeDefinition


class QuantitySelectorWidget(QWidget):
    valueChanged = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._current_value: int = 1  # Default to 1
        self._min_value: int = 1
        self._max_value: Optional[int] = None

        self.init_ui()
        self.setup_connections()

        # Initialize ThemeManager for dynamic styling
        from gui.style.theme import ThemeManager

        self.theme_manager = ThemeManager(self)
        self.theme_manager.theme_changed.connect(self.apply_theme)

        # Apply initial theme
        self.apply_theme(self.theme_manager.theme)

    def init_ui(self) -> None:
        # 1. Title Label
        self.label_title = QLabel("Cantidad")
        font = QFont()
        font.setPointSize(10)
        self.label_title.setFont(font)

        # 2. Minus Button
        self.btn_minus = QPushButton("-")
        self.btn_minus.setObjectName("btn_minus")
        self.btn_minus.setFixedSize(50, 48)
        self.btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)

        # 3. Input
        self.input_qty = QLineEdit()
        self.input_qty.setText(str(self._current_value))
        self.input_qty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.input_qty.setFixedHeight(48)
        self.input_qty.setMinimumWidth(80)

        validator = QIntValidator(self._min_value, 9999, self)
        self.input_qty.setValidator(validator)

        # 4. Plus Button
        self.btn_plus = QPushButton("+")
        self.btn_plus.setObjectName("btn_plus")
        self.btn_plus.setFixedSize(50, 48)
        self.btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)

        # --- Layouts ---
        controls_layout = QHBoxLayout()
        controls_layout.setSpacing(0)  # Critical for the "connected" look
        controls_layout.setContentsMargins(0, 0, 0, 0)

        controls_layout.addWidget(self.btn_minus)
        controls_layout.addWidget(self.input_qty)
        controls_layout.addWidget(self.btn_plus)

        main_layout = QVBoxLayout()
        main_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        main_layout.setSpacing(8)

        main_layout.addWidget(self.label_title)
        main_layout.addLayout(controls_layout)

        self.setLayout(main_layout)

    def setup_connections(self) -> None:
        self.btn_minus.clicked.connect(self.decrease_value)
        self.btn_plus.clicked.connect(self.increase_value)
        self.input_qty.editingFinished.connect(self._update_from_input)
        self.input_qty.textChanged.connect(self._validate_on_change)

    @Slot(object)  # type: ignore[arg-type]
    def apply_theme(self, theme: "ThemeDefinition") -> None:
        """Applies the app specific theme colors to this widget."""
        colors = theme.colors

        # Mapping app theme colors to widget
        accent_color = colors.accent
        accent_hover = colors.accent_hover
        text_on_accent = colors.text_on_accent

        input_bg = colors.surface
        input_text = colors.text_primary
        label_color = colors.text_primary

        border_color = colors.accent

        style_sheet = f"""
            QPushButton#btn_minus {{
                background-color: {accent_color};
                color: {text_on_accent};
                border: 1px solid {border_color};
                border-top-left-radius: 15px;
                border-bottom-left-radius: 15px;
                border-top-right-radius: 0px;
                border-bottom-right-radius: 0px;
                font-size: 24px;
                font-weight: bold;
                padding-bottom: 4px;
            }}
            QPushButton#btn_minus:hover {{ background-color: {accent_hover}; }}

            QPushButton#btn_plus {{
                background-color: {accent_color};
                color: {text_on_accent};
                border: 1px solid {border_color};
                border-top-right-radius: 15px;
                border-bottom-right-radius: 15px;
                border-top-left-radius: 0px;
                border-bottom-left-radius: 0px;
                font-size: 24px;
                font-weight: bold;
                padding-bottom: 4px;
            }}
            QPushButton#btn_plus:hover {{ background-color: {accent_hover}; }}

            QLineEdit {{
                border-top: 1px solid {border_color};
                border-bottom: 1px solid {border_color};
                border-left: none;
                border-right: none;
                border-radius: 0px;
                background-color: {input_bg};
                color: {input_text};
                font-size: 18px;
                font-weight: bold;
            }}
            QLabel {{ color: {label_color}; font-weight: 500; }}
        """
        self.setStyleSheet(style_sheet)

    def update_display(self) -> None:
        self.input_qty.setText(str(self._current_value))
        self.valueChanged.emit(self._current_value)

    @Slot()
    def increase_value(self) -> None:
        # Respect max value if set
        if hasattr(self, "_max_value") and self._max_value is not None:
            if self._current_value >= self._max_value:
                return
        self._current_value += 1
        self.update_display()

    @Slot()
    def decrease_value(self) -> None:
        if self._current_value > self._min_value:
            self._current_value -= 1
            self.update_display()

    @Slot()
    def _update_from_input(self) -> None:
        text = self.input_qty.text()
        try:
            val = int(text)
            if val < self._min_value:
                val = self._min_value
            # Respect max value
            if hasattr(self, "_max_value") and self._max_value is not None:
                if val > self._max_value:
                    val = self._max_value
            self._current_value = val
        except ValueError:
            pass
        self.update_display()

    @Slot(object)  # type: ignore[arg-type]
    def _validate_on_change(self, text: str) -> None:
        """Real-time validation: clamp value when it exceeds max, or falls below min."""
        if not text:
            return
        try:
            val = int(text)
            # If value exceeds max, immediately clamp it
            if self._max_value is not None and val > self._max_value:
                # Block signals temporarily to avoid recursion
                self.input_qty.blockSignals(True)
                self.input_qty.setText(str(self._max_value))
                self._current_value = self._max_value
                self.input_qty.blockSignals(False)
                self.valueChanged.emit(self._current_value)
            elif val < self._min_value:
                # If value is less than min, immediately clamp it to min (e.g. they typed 0)
                self.input_qty.blockSignals(True)
                self.input_qty.setText(str(self._min_value))
                self._current_value = self._min_value
                self.input_qty.blockSignals(False)
                self.valueChanged.emit(self._current_value)
            elif val >= self._min_value:
                self._current_value = val
                self.valueChanged.emit(self._current_value)
        except ValueError:
            pass

    # --- PUBLIC API ---
    def get_value(self) -> int:
        return self._current_value

    def set_value(self, value: int) -> None:
        self._current_value = int(value)
        self.update_display()

    def set_title(self, text: str) -> None:
        """Change the internal 'Cantidad' label text."""
        if hasattr(self, "label_title"):
            self.label_title.setText(text)

    def set_max_value(self, max_val: int) -> None:
        """Set maximum allowed value. Updates validator too."""
        self._max_value = max_val
        # Update validator
        from PySide6.QtGui import QIntValidator

        validator = QIntValidator(self._min_value, max_val, self)
        self.input_qty.setValidator(validator)
        # Clamp current value if exceeds max
        if self._current_value > max_val:
            self._current_value = max_val
            self.update_display()
