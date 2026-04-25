import calendar
from collections.abc import Callable
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, Slot
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from constants import DAYS_OF_WEEK
from gui.components.particle.button import Button
from gui.style.theme import ThemeDefinition
from gui.utils import clear_layout

if TYPE_CHECKING:
    from gui.components.particle import Modal


class Calendar(QWidget):
    def __init__(
        self,
        parent: "Modal",
        callback: Callable[[str], None],
        *,
        theme: ThemeDefinition,
    ) -> None:
        super().__init__()
        self.current_date = datetime.now().replace(day=1)
        self.setFixedWidth(250)
        self.setFixedHeight(250)
        parent.panel.setFixedSize(282, 282)
        self._theme = theme

        main_layout = QVBoxLayout()
        self.setLayout(main_layout)

        month_layout = QHBoxLayout()
        main_layout.addLayout(month_layout)

        self.prev_button = Button("<", variant="tertiary")
        self.prev_button.setFixedSize(QSize(30, 30))
        self.prev_button.clicked.connect(self.show_previous_month)
        month_layout.addWidget(self.prev_button)

        self.month_label = QLabel(self.get_current_month_year())
        self.month_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        month_layout.addWidget(self.month_label)

        self.next_button = Button(">", variant="tertiary")
        self.next_button.setFixedSize(QSize(30, 30))
        self.next_button.clicked.connect(self.show_next_month)
        month_layout.addWidget(self.next_button)

        self.calendar_layout = QGridLayout()
        self.calendar_layout.setSpacing(0)
        main_layout.addLayout(self.calendar_layout)

        self.populate_calendar()
        self.callback = callback
        self._apply_theme()
        parent.add_widget(self)

    def get_current_month_year(self) -> str:
        month_names = [
            "Enero",
            "Febrero",
            "Marzo",
            "Abril",
            "Mayo",
            "Junio",
            "Julio",
            "Agosto",
            "Septiembre",
            "Octubre",
            "Noviembre",
            "Diciembre",
        ]
        month_name = month_names[self.current_date.month - 1]
        return f"{month_name} {self.current_date.year}"

    def is_today(self, day: int) -> bool:
        today = datetime.now()
        return (
            day == today.day
            and self.current_date.month == today.month
            and self.current_date.year == today.year
        )

    def populate_calendar(self) -> None:
        year = self.current_date.year
        month = self.current_date.month
        cal = calendar.monthcalendar(year, month)
        clear_layout(self.calendar_layout)
        for col, day_label in enumerate(DAYS_OF_WEEK):
            label = QLabel(day_label[0:2])
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setProperty("calendar_role", "weekday-header")
            self.calendar_layout.addWidget(label, 0, col)
        for row, week in enumerate(cal):
            for col, day in enumerate(week):
                button = QPushButton("" if day == 0 else str(day))
                button.setFixedWidth(30)
                button.setFixedHeight(30)
                button.setProperty(
                    "calendar_role",
                    "day-button" if day != 0 else "day-empty",
                )
                button.setEnabled(day != 0)
                if day != 0:
                    button.setCursor(Qt.CursorShape.PointingHandCursor)
                    button.clicked.connect(partial(self._handle_day_clicked, year, month, day))
                self.calendar_layout.addWidget(button, row + 1, col)
        self._refresh_all_day_buttons()

    @Slot()
    def show_previous_month(self) -> None:
        if self.current_date.month == 1:
            self.current_date = self.current_date.replace(year=self.current_date.year - 1, month=12)
        else:
            self.current_date = self.current_date.replace(month=self.current_date.month - 1)
        self.month_label.setText(self.get_current_month_year())
        self.populate_calendar()

    @Slot()
    def show_next_month(self) -> None:
        if self.current_date.month == 12:
            self.current_date = self.current_date.replace(year=self.current_date.year + 1, month=1)
        else:
            self.current_date = self.current_date.replace(month=self.current_date.month + 1)
        self.month_label.setText(self.get_current_month_year())
        self.populate_calendar()

    def _handle_day_clicked(self, year: int, month: int, day: int) -> None:
        self.callback(f"{day}-{month}-{year}")

    def _get_calendar_colors(self) -> dict[str, str]:
        """Compute calendar-specific colors with guaranteed contrast."""
        colors = self._theme.colors
        is_dark = self._theme.is_dark

        if is_dark:
            return {
                "day_bg": "#3A4149",  # Visible dark gray
                "day_text": "#FFFFFF",  # Pure white for max contrast
                "day_hover": "#4A5A68",  # Lighter on hover
                "today_bg": colors.accent,  # Accent color for today
                "today_text": colors.text_on_accent,  # Dark text on accent
                "empty_bg": "transparent",
                "header_bg": colors.surface,
            }
        else:
            return {
                "day_bg": "#F2F2F2",  # Light gray
                "day_text": "#000000",  # Pure black for max contrast
                "day_hover": "#E0E0E0",  # Darker on hover
                "today_bg": colors.accent,  # Accent color for today
                "today_text": colors.text_on_accent,  # Light text on accent
                "empty_bg": "transparent",
                "header_bg": colors.surface,
            }

    def _refresh_button_style(self, button: QPushButton) -> None:
        role = button.property("calendar_role")
        cal_colors = self._get_calendar_colors()
        font_size = self._theme.typography.base

        # Check if this day is today
        day_text = button.text()
        is_today = False
        if day_text.isdigit():
            is_today = self.is_today(int(day_text))

        if role == "day-button":
            if is_today:
                # Today gets accent background
                button.setStyleSheet(f"""
                    QPushButton {{
                        color: {cal_colors["today_text"]};
                        background-color: {cal_colors["today_bg"]};
                        border: none;
                        border-radius: 6px;
                        font-weight: bold;
                        font-size: {font_size}px;
                        padding: 0px;
                        margin: 1px;
                    }}
                    QPushButton:hover {{
                        background-color: {self._theme.colors.accent_hover};
                    }}
                """)
            else:
                # Regular day button
                button.setStyleSheet(f"""
                    QPushButton {{
                        color: {cal_colors["day_text"]};
                        background-color: {cal_colors["day_bg"]};
                        border: none;
                        border-radius: 6px;
                        font-size: {font_size}px;
                        padding: 0px;
                        margin: 1px;
                    }}
                    QPushButton:hover {{
                        background-color: {cal_colors["day_hover"]};
                    }}
                """)
        elif role == "day-empty":
            button.setStyleSheet(f"""
                QPushButton {{
                    background-color: {cal_colors["empty_bg"]};
                    border: none;
                    color: transparent;
                    margin: 1px;
                }}
            """)

        # Force style refresh
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def _refresh_all_day_buttons(self) -> None:
        for button in self.findChildren(QPushButton):
            if button.property("calendar_role") in {"day-button", "day-empty"}:
                self._refresh_button_style(button)

    def _apply_theme(self) -> None:
        colors = self._theme.colors
        cal_colors = self._get_calendar_colors()

        # Apply background to the calendar widget itself
        self.setStyleSheet(f"""
            Calendar {{
                background-color: {cal_colors["header_bg"]};
            }}
            QLabel[calendar_role="weekday-header"] {{
                color: {colors.text_primary};
                font-weight: {self._theme.typography.weight_medium};
                background: transparent;
            }}
        """)

        # Style weekday header labels
        self.month_label.setStyleSheet(f"""
            QLabel {{
                color: {colors.text_primary};
                font-weight: {self._theme.typography.weight_semibold};
                background: transparent;
            }}
        """)

        # Apply styles to all day buttons
        self._refresh_all_day_buttons()
