from datetime import date, datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import QMargins, QSize, Qt, Signal, Slot
from PySide6.QtWidgets import QHBoxLayout, QWidget

from gui.components.particle import Calendar, FloatingLabelLineEdit
from gui.components.particle.button import Button
from gui.style.depth_utils import adjust_lightness
from gui.style.theme import THEMES, ThemeDefinition, ThemeManager
from gui.utils import build_colored_svg_icon

if TYPE_CHECKING:
    from gui.app import MainWidget


class CalendarInput(QWidget):
    date_changed = Signal(str)  # Emits the new date string when changed

    def __init__(self, parent: "MainWidget", label: str) -> None:
        super().__init__()
        self._parent = parent
        self._theme_manager: ThemeManager | None = getattr(parent, "theme_manager", None)
        self.h_layout = QHBoxLayout(self)
        self.h_layout.setContentsMargins(QMargins(0, 0, 0, 0))

        self.text_edit = FloatingLabelLineEdit()
        self.text_edit.setMinimumWidth(0)
        self.text_edit.setMaximumWidth(16777215)
        self.text_edit.set_read_only(True)
        self.text_edit.set_placeholder_text(label)

        self.push_button = Button("", parent=self, variant="tertiary", manage_theme=False)
        self.push_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.push_button.setFixedSize(QSize(32, 32))
        self.push_button.setIconSize(QSize(20, 20))
        self.push_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.push_button.setProperty("calendarInputButton", "true")
        self.push_button.clicked.connect(self.open_modal)

        self.h_layout.addWidget(self.text_edit, 1)
        self.h_layout.addWidget(self.push_button, 0, Qt.AlignmentFlag.AlignCenter)
        self._parent.modal.on_finish.connect(self.close_modal)

        if self._theme_manager is not None:
            self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self.apply_theme()

    def value(self) -> str:
        return self.text_edit.value()

    def get_date_iso(self) -> str | None:
        """Return date in YYYY-MM-DD format or None if invalid/empty."""
        val = self.value()
        if not val:
            return None
        try:
            return datetime.strptime(val, "%d-%m-%Y").strftime("%Y-%m-%d")
        except ValueError:
            return None

    @staticmethod
    def is_ddmmyyyy(s: str) -> bool:
        try:
            datetime.strptime(s, "%d-%m-%Y")
            return True
        except Exception:
            return False

    def set_value(self, value: date | str) -> None:
        if isinstance(value, (date, datetime)):
            self.text_edit.set_value(value.strftime("%d-%m-%Y"))
            self.date_changed.emit(value.strftime("%d-%m-%Y"))
            return

        if isinstance(value, str):
            s = value.strip()
            if not s:
                self.text_edit.set_value("")
            elif self.is_ddmmyyyy(s):
                self.text_edit.set_value(s)
            else:
                self.text_edit.set_value("Sin caducidad")
            self.date_changed.emit(self.text_edit.value())
            return

    @Slot()
    def close_modal(self) -> None:
        self._parent.modal.hide_with_fade()
        self._parent.modal.clear_widgets()

    @Slot()
    def open_modal(self) -> None:
        theme = self._resolve_theme()
        Calendar(self._parent.modal, self.on_date_selected, theme=theme)
        self._parent.modal.show_with_fade()

    def apply_theme(self) -> None:
        theme = self._resolve_theme()
        colors = theme.colors
        field_bg = adjust_lightness(colors.surface, 0.015 if not theme.is_dark else -0.01)
        field_border = adjust_lightness(
            colors.border_subtle, -0.02 if not theme.is_dark else -0.015
        )
        self.text_edit.set_theme_colors(
            field_bg,
            field_border,
            colors.accent,
            label_color=colors.text_primary,
            label_focus_color=colors.accent,
        )

        hover_bg = adjust_lightness(colors.surface_alt, 0.04 if not theme.is_dark else 0.02)
        pressed_bg = adjust_lightness(colors.surface_alt, 0.08 if not theme.is_dark else 0.05)

        self.push_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.push_button.setStyleSheet(
            f"""
            QPushButton {{
                background-color: transparent;
                border: none;
                outline: none;
                padding: 0;
                min-width: 0;
            }}
            QPushButton:hover {{
                background-color: {hover_bg};
            }}
            QPushButton:pressed {{
                background-color: {pressed_bg};
            }}
            QPushButton:focus {{
                outline: none;
                border: none;
            }}
            """
        )
        icon = build_colored_svg_icon("assets/icons/calendar.svg", colors.accent, QSize(20, 20))
        if icon is not None:
            self.push_button.setIcon(icon)

    def on_date_selected(self, date_str: str) -> None:
        self.text_edit.set_value(date_str)
        self.date_changed.emit(date_str)
        self.close_modal()

    @Slot(object)  # type: ignore[arg-type]
    def _on_theme_changed(self, theme: ThemeDefinition) -> None:
        self.apply_theme()

    def _resolve_theme(self) -> ThemeDefinition:
        if self._theme_manager is not None:
            return self._theme_manager.theme
        return THEMES["light"]
