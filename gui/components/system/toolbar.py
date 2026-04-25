from dataclasses import dataclass
from typing import Callable, Iterable, Protocol

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QSizePolicy,
    QSpacerItem,
    QWidget,
)

from gui.components.particle.button import Button
from gui.style.theme import ThemeDefinition, ThemeManager
from gui.utils import get_resource


class ToolbarSection(Protocol):
    def addWidget(self, widget: QWidget) -> None: ...
    def addSpacing(self, spacing: int) -> None: ...
    def addStretch(self, stretch: int = 1) -> None: ...


@dataclass
class ToolbarConfig:
    spacing: int = 8
    margin_h: int = 20
    margin_v: int = 12
    role: str = "surfaceAlt"


class Toolbar(QWidget):
    tab_changed = Signal(int)

    def __init__(
        self, parent: QWidget | None = None, *, config: ToolbarConfig | None = None
    ) -> None:
        super().__init__(parent)
        self._config = config or ToolbarConfig()
        self.setProperty("role", self._config.role)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._root_layout = QHBoxLayout(self)
        self._root_layout.setContentsMargins(
            self._config.margin_h,
            self._config.margin_v,
            self._config.margin_h,
            self._config.margin_v,
        )
        self._root_layout.setSpacing(self._config.spacing)

        self._left_layout = QHBoxLayout()
        self._left_layout.setContentsMargins(0, 0, 0, 0)
        self._left_layout.setSpacing(self._config.spacing)

        self._center_layout = QHBoxLayout()
        self._center_layout.setContentsMargins(0, 0, 0, 0)
        self._center_layout.setSpacing(self._config.spacing)

        self._right_layout = QHBoxLayout()
        self._right_layout.setContentsMargins(0, 0, 0, 0)
        self._right_layout.setSpacing(self._config.spacing)

        self._root_layout.addLayout(self._left_layout, stretch=0)
        self._root_layout.addSpacerItem(
            QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        )
        self._root_layout.addLayout(self._center_layout, stretch=0)
        self._root_layout.addSpacerItem(
            QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        )
        self._root_layout.addLayout(self._right_layout, stretch=0)

        self._tab_group: QButtonGroup | None = None
        self._tab_buttons: list[Button] = []
        self._tab_enabled: list[bool] = []

        theme_manager = ThemeManager(self)
        theme_manager.theme_changed.connect(self._update_theme)
        self._update_theme(theme_manager.theme)

    @Slot(object)  # type: ignore[arg-type]
    def _update_theme(self, theme: ThemeDefinition) -> None:
        qss_path = get_resource("gui/components/system/toolbar.qss")
        with open(qss_path, "r") as f:
            stylesheet = f.read()

        replacements = {
            "surface_alt": theme.colors.surface_alt,
            "text_muted": theme.colors.text_muted,
            "radius_md": theme.radius.md,
            "space_xs": theme.spacing.xs,
            "space_md": theme.spacing.md,
            "weight_medium": theme.typography.weight_medium,
            "text_primary": theme.colors.text_primary,
            "surface_hover": theme.colors.surface_hover,
            "surface_active": theme.colors.surface_active,
            "border_subtle": theme.colors.border_subtle,
        }

        for key, value in replacements.items():
            stylesheet = stylesheet.replace(f"{{{key}}}", str(value))

        self.setStyleSheet(stylesheet)

    @property
    def left(self) -> ToolbarSection:
        return self._left_layout

    @property
    def center(self) -> ToolbarSection:
        return self._center_layout

    @property
    def right(self) -> ToolbarSection:
        return self._right_layout

    def set_tabs(self, labels: Iterable[str], *, initial_index: int = 0) -> None:
        if self._tab_group is not None:
            for button in self._tab_buttons:
                button.deleteLater()
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self._tab_buttons = []
        self._tab_enabled = []

        for index, label in enumerate(labels):
            button = Button(label, parent=self, variant="tab")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.clicked.connect(self._emit_tab_change(index))
            button.setProperty("variant", "tab")
            button.style().unpolish(button)
            button.style().polish(button)
            self._tab_group.addButton(button, index)
            self._tab_buttons.append(button)
            self._tab_enabled.append(True)
            self._left_layout.addWidget(button)

        if self._tab_buttons:
            initial_index = max(0, min(initial_index, len(self._tab_buttons) - 1))
            self._tab_buttons[initial_index].setChecked(True)

    def set_active_tab(self, index: int) -> None:
        if 0 <= index < len(self._tab_buttons):
            button = self._tab_buttons[index]
            if not button.isChecked():
                button.setChecked(True)

    def set_tab_enabled(self, index: int, enabled: bool) -> None:
        if 0 <= index < len(self._tab_buttons):
            button = self._tab_buttons[index]
            button.setEnabled(enabled)
            self._tab_enabled[index] = enabled

    def set_tab_visible(self, index: int, visible: bool) -> None:
        if 0 <= index < len(self._tab_buttons):
            button = self._tab_buttons[index]
            if button.isVisible() == visible:
                return
            button.setVisible(visible)
            if not visible and button.isChecked():
                button.setChecked(False)

    def _emit_tab_change(self, index: int) -> Callable[[], None]:
        def _handler() -> None:
            self.tab_changed.emit(index)

        return _handler
