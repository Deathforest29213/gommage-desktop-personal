from enum import Enum

from PySide6.QtCore import QSize, Qt, Slot
from PySide6.QtWidgets import QLabel, QWidget

from gui.style.theme import ThemeDefinition, ThemeManager
from gui.utils import get_resource


class BadgeType(str, Enum):
    MUTED = "muted"
    SUCCESS = "success"
    WARNING = "warning"
    DANGER = "danger"


class Badge(QLabel):
    def __init__(
        self,
        text: str = "",
        badge_type: BadgeType | str = BadgeType.MUTED,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMargin(0)
        self.set_contents_padding()
        self.set_badge_type(badge_type)

        theme_manager = ThemeManager(self)
        theme_manager.theme_changed.connect(self._update_theme)
        self._update_theme(theme_manager.theme)

    @Slot(object)  # type: ignore[arg-type]
    def _update_theme(self, theme: ThemeDefinition) -> None:
        qss_path = get_resource("gui/components/particle/badge.qss")
        with open(qss_path, "r") as f:
            stylesheet = f.read()

        replacements = {
            "badge_muted_bg": theme.colors.badge_muted_bg,
            "badge_muted_text": theme.colors.badge_muted_text,
            "badge_success_bg": theme.colors.badge_success_bg,
            "badge_success_text": theme.colors.badge_success_text,
            "badge_warning_bg": theme.colors.badge_warning_bg,
            "badge_warning_text": theme.colors.badge_warning_text,
            "badge_danger_bg": theme.colors.badge_danger_bg,
            "badge_danger_text": theme.colors.badge_danger_text,
        }

        for key, value in replacements.items():
            stylesheet = stylesheet.replace(f"{{{key}}}", str(value))

        self.setStyleSheet(stylesheet)

    def set_contents_padding(self) -> None:
        # add subtle breathing room without hardcoding style sheet values
        top_bottom = 2
        left_right = 8
        self.setContentsMargins(left_right, top_bottom, left_right, top_bottom)

    def set_badge_type(self, badge_type: BadgeType | str) -> None:
        normalized = BadgeType(badge_type.lower()) if isinstance(badge_type, str) else badge_type
        self.setProperty("type", normalized.value)
        # force a polish so the dynamic property change reflects immediately
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        # ensure badge height does not collapse in absence of stylesheet metrics
        min_height = 18
        if hint.height() < min_height:
            hint.setHeight(min_height)
        return hint
