from __future__ import annotations

from typing import Literal, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QPushButton, QWidget

ButtonVariant = Literal["primary", "secondary", "tertiary", "tab", "compact", "compact_active"]


class Button(QPushButton):
    def __init__(
        self,
        text: str = "",
        *,
        variant: ButtonVariant = "primary",
        parent: Optional[QWidget] = None,
        manage_theme: bool = True,
    ) -> None:
        super().__init__(text, parent)
        self._variant = variant
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMinimumHeight(32)
        self.setObjectName("appButton")
        self.setProperty("variant", self._variant)

    @property
    def variant(self) -> ButtonVariant:
        return self._variant

    @variant.setter
    def variant(self, value: ButtonVariant) -> None:
        if value == self._variant:
            return
        self._variant = value
        self.setProperty("variant", self._variant)
        self.style().unpolish(self)
        self.style().polish(self)
