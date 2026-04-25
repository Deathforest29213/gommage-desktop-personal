from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QLineEdit, QWidget

from gui.style.depth_utils import adjust_lightness
from gui.style.theme import ThemeDefinition, ThemeManager
from gui.utils import get_resource


class SearchInput(QLineEdit):
    def __init__(
        self,
        placeholder: str = "",
        *,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        if placeholder:
            self.setPlaceholderText(placeholder)
        self.setObjectName("searchInput")
        self.setClearButtonEnabled(True)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self._theme_manager = ThemeManager(self)
        self._theme_manager.theme_changed.connect(self._update_theme)
        self._update_theme(self._theme_manager.theme)

    @Slot(object)  # type: ignore[arg-type]
    def _update_theme(self, theme: ThemeDefinition) -> None:
        qss_path = get_resource("gui/components/particle/search_input.qss")
        with open(qss_path, "r") as f:
            stylesheet = f.read()

        replacements = {
            "background": adjust_lightness(
                theme.colors.surface, 0.015 if not theme.is_dark else -0.01
            ),
            "border": adjust_lightness(
                theme.colors.border_subtle, -0.015 if not theme.is_dark else -0.02
            ),
            "border_focus": theme.colors.accent,
            "text_primary": theme.colors.text_primary,
            "placeholder": adjust_lightness(
                theme.colors.text_muted, 0.05 if not theme.is_dark else -0.05
            ),
            "radius_md": theme.radius.md,
        }

        for key, value in replacements.items():
            stylesheet = stylesheet.replace(f"{{{key}}}", str(value))

        self.setStyleSheet(stylesheet)
