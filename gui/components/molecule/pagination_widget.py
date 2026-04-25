"""Modern pagination widget for tables with server-side pagination."""

from typing import cast

from PySide6.QtCore import QSize, Qt, Signal, Slot
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QWidget,
)

from gui.components.particle import Button
from gui.components.particle.button import ButtonVariant
from gui.style.depth_utils import adjust_lightness
from gui.style.theme import ThemeDefinition, ThemeManager
from gui.utils import build_colored_svg_icon
from utils import QtSignal


class PaginationWidget(QWidget):
    """Modern pagination controls with page numbers and navigation buttons.

    Signals:
        page_changed(int): Emitted when the user navigates to a new page (0-indexed).
    """

    page_changed = cast(QtSignal, Signal(int))

    MAX_VISIBLE_PAGES = 5
    MIN_PAGE_BUTTON_WIDTH = 48
    PAGE_JUMP_SIZE = 10

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("paginationWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._current_page = 0
        self._total_items = 0
        self._page_size = 10
        self._total_pages = 1
        self._current_theme: ThemeDefinition | None = None

        # Initialize theme manager before setup_ui so we can use theme colors
        self._theme_manager = ThemeManager(self)
        self._current_theme = self._theme_manager.theme

        self._setup_ui()
        self._connect_signals()
        self._update_state()

        self._theme_manager.theme_changed.connect(self._apply_theme)
        self._apply_theme(self._theme_manager.theme)

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        # Left spacer with fixed minimum width for balance
        left_spacer = QWidget(self)
        left_spacer.setMinimumWidth(150)
        layout.addWidget(left_spacer, stretch=1)

        # Navigation buttons with icons (centered)
        self._first_btn = self._create_icon_nav_button(
            "pagination-first.svg", "Retroceder 10 páginas"
        )
        self._prev_btn = self._create_icon_nav_button("pagination-prev.svg", "Página anterior")

        layout.addWidget(self._first_btn)
        layout.addWidget(self._prev_btn)

        # Page numbers container
        self._pages_container = QWidget(self)
        self._pages_layout = QHBoxLayout(self._pages_container)
        self._pages_layout.setContentsMargins(0, 0, 0, 0)
        self._pages_layout.setSpacing(4)
        layout.addWidget(self._pages_container)

        self._next_btn = self._create_icon_nav_button("pagination-next.svg", "Página siguiente")
        self._last_btn = self._create_icon_nav_button("pagination-last.svg", "Avanzar 10 páginas")

        layout.addWidget(self._next_btn)
        layout.addWidget(self._last_btn)

        # Summary label (on the right side with fixed minimum width for balance)
        self._summary_label = QLabel(self)
        self._summary_label.setObjectName("paginationSummary")
        self._summary_label.setMinimumWidth(150)
        self._summary_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        layout.addWidget(self._summary_label, stretch=1)

    def _create_nav_button(self, text: str, tooltip: str) -> Button:
        btn = Button(text, variant="compact", parent=self)
        btn.setToolTip(tooltip)
        btn.setFixedSize(32, 32)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return btn

    def _create_icon_nav_button(self, icon_name: str, tooltip: str) -> Button:
        """Create a navigation button with an SVG icon."""
        btn = Button("", variant="compact", parent=self)
        btn.setToolTip(tooltip)
        btn.setFixedSize(32, 32)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Store icon name for later theme updates
        btn.setProperty("icon_name", icon_name)
        # Apply icon with current theme color
        self._apply_nav_icon(btn, icon_name)
        return btn

    def _apply_nav_icon(self, btn: Button, icon_name: str) -> None:
        """Apply themed icon to navigation button."""
        if self._current_theme:
            # Use text_primary color (white in dark mode, black in light mode)
            color = self._current_theme.colors.text_primary
        else:
            color = "#ffffff"  # Default to white
        icon = build_colored_svg_icon(f"assets/icons/{icon_name}", color, QSize(16, 16))
        if icon:
            btn.setIcon(icon)
            btn.setIconSize(QSize(16, 16))

    def _update_nav_icons(self) -> None:
        """Update all navigation button icons to match current theme."""
        for btn in [self._first_btn, self._prev_btn, self._next_btn, self._last_btn]:
            icon_name = btn.property("icon_name")
            if icon_name:
                self._apply_nav_icon(btn, icon_name)

    def _page_button_width(self, pages: list[int | None]) -> int:
        labels = [str(page + 1) for page in pages if page is not None]
        if not labels:
            return self.MIN_PAGE_BUTTON_WIDTH
        metrics = QFontMetrics(self.font())
        widest_label = max(metrics.horizontalAdvance(label) for label in labels)
        # Compact buttons include horizontal padding from the global theme, so
        # reserve a little extra width for 1-3 digit page numbers while keeping
        # a consistent rectangular look across tabs.
        return max(self.MIN_PAGE_BUTTON_WIDTH, widest_label + 24)

    def _create_page_button(self, page: int, width: int) -> Button:
        is_current = page == self._current_page
        variant: ButtonVariant = "compact_active" if is_current else "compact"
        btn = Button(str(page + 1), variant=variant, parent=self)
        btn.setFixedHeight(32)
        btn.setFixedWidth(width)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setProperty("current", is_current)
        btn.clicked.connect(lambda checked=False, p=page: self._go_to_page(p))
        return btn

    def _create_ellipsis(self) -> QLabel:
        label = QLabel("…", self)
        label.setObjectName("paginationEllipsis")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setFixedWidth(24)
        if self._current_theme:
            label.setStyleSheet(f"color: {self._current_theme.colors.text_muted}; font-size: 14px;")
        return label

    def _connect_signals(self) -> None:
        self._first_btn.clicked.connect(
            lambda: self._go_to_page(self._current_page - self.PAGE_JUMP_SIZE)
        )
        self._prev_btn.clicked.connect(lambda: self._go_to_page(self._current_page - 1))
        self._next_btn.clicked.connect(lambda: self._go_to_page(self._current_page + 1))
        self._last_btn.clicked.connect(
            lambda: self._go_to_page(self._current_page + self.PAGE_JUMP_SIZE)
        )

    def _go_to_page(self, page: int) -> None:
        page = max(0, min(page, self._total_pages - 1))
        if page != self._current_page:
            self._current_page = page
            self._update_state()
            self.page_changed.emit(page)

    def _recalculate_pages(self) -> None:
        if self._total_items <= 0:
            self._total_pages = 1
        else:
            self._total_pages = max(1, (self._total_items + self._page_size - 1) // self._page_size)
        self._current_page = min(self._current_page, self._total_pages - 1)

    def _update_state(self) -> None:
        # Update summary
        if self._total_items == 0:
            self._summary_label.setText("Sin resultados")
        else:
            start = self._current_page * self._page_size + 1
            end = min((self._current_page + 1) * self._page_size, self._total_items)
            self._summary_label.setText(f"Mostrando {start}–{end} de {self._total_items}")

        # Update navigation buttons
        at_first = self._current_page == 0
        at_last = self._current_page >= self._total_pages - 1

        self._first_btn.setEnabled(not at_first)
        self._prev_btn.setEnabled(not at_first)
        self._next_btn.setEnabled(not at_last)
        self._last_btn.setEnabled(not at_last)

        # Rebuild page numbers
        self._rebuild_page_numbers()

    def _rebuild_page_numbers(self) -> None:
        # Clear existing
        while self._pages_layout.count():
            item = self._pages_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if self._total_pages < 1:
            return

        # Calculate visible range
        pages_to_show: list[int | None] = []  # None = ellipsis

        if self._total_pages <= self.MAX_VISIBLE_PAGES + 2:
            # Show all pages
            pages_to_show = list(range(self._total_pages))
        else:
            # Always show first
            pages_to_show.append(0)

            # Calculate middle range around current page
            start = max(1, self._current_page - self.MAX_VISIBLE_PAGES // 2)
            end = min(self._total_pages - 1, start + self.MAX_VISIBLE_PAGES)
            start = max(1, end - self.MAX_VISIBLE_PAGES)

            if start > 1:
                pages_to_show.append(None)  # Ellipsis

            for p in range(start, end):
                pages_to_show.append(p)

            if end < self._total_pages - 1:
                pages_to_show.append(None)  # Ellipsis

            # Always show last
            pages_to_show.append(self._total_pages - 1)

        page_button_width = self._page_button_width(pages_to_show)

        # Create buttons
        for page in pages_to_show:
            if page is None:
                self._pages_layout.addWidget(self._create_ellipsis())
            else:
                btn = self._create_page_button(page, page_button_width)
                self._pages_layout.addWidget(btn)

        # Re-apply theme to style newly created buttons
        if self._current_theme is not None:
            self._apply_theme(self._current_theme)

    def set_pagination(
        self, total_items: int, current_page: int | None = None, page_size: int | None = None
    ) -> None:
        """Update pagination state with new data.

        Args:
            total_items: Total number of items across all pages.
            current_page: Current page index (0-based). If None, keeps current.
            page_size: Items per page. If None, keeps current.
        """
        self._total_items = total_items
        if page_size is not None and page_size != self._page_size:
            self._page_size = page_size

        self._recalculate_pages()

        if current_page is not None:
            self._current_page = max(0, min(current_page, self._total_pages - 1))

        self._update_state()

    @property
    def current_page(self) -> int:
        return self._current_page

    @property
    def page_size(self) -> int:
        return self._page_size

    @property
    def total_pages(self) -> int:
        return self._total_pages

    @Slot(object)  # type: ignore[arg-type]
    def _apply_theme(self, theme: ThemeDefinition) -> None:
        self._current_theme = theme
        # Update navigation icons with new theme color
        if hasattr(self, "_first_btn"):
            self._update_nav_icons()

        # Update ellipsis color on theme change
        if hasattr(self, "_pages_layout"):
            for i in range(self._pages_layout.count()):
                widget = self._pages_layout.itemAt(i).widget()
                if isinstance(widget, QLabel) and widget.objectName() == "paginationEllipsis":
                    widget.setStyleSheet(f"color: {theme.colors.text_muted}; font-size: 14px;")

        colors = theme.colors
        is_dark = theme.is_dark

        btn_bg = adjust_lightness(colors.surface, 0.08 if not is_dark else 0.06)
        btn_hover = adjust_lightness(colors.surface, 0.15 if not is_dark else 0.12)
        btn_pressed = adjust_lightness(colors.surface, 0.02 if not is_dark else -0.02)
        btn_disabled = adjust_lightness(colors.surface, 0.04 if not is_dark else 0.02)

        current_bg = colors.accent
        current_text = colors.text_on_accent

        border_color = adjust_lightness(colors.border_subtle, -0.02 if not is_dark else -0.01)

        stylesheet = f"""
            #paginationWidget {{
                background: transparent;
            }}
            #paginationSummary {{
                color: {colors.text_secondary};
                font-size: 13px;
            }}
            #pageSizeLabel {{
                color: {colors.text_muted};
                font-size: 12px;
            }}
            #pageSizeCombo {{
                background: {btn_bg};
                border: 1px solid {border_color};
                border-radius: 4px;
                padding: 4px 8px;
                color: {colors.text_primary};
            }}
            #pageSizeCombo:hover {{
                background: {btn_hover};
            }}
            #pageSizeCombo::drop-down {{
                border: none;
                width: 16px;
            }}
            #paginationNavButton, #paginationPageButton {{
                background: {btn_bg};
                border: 1px solid {border_color};
                border-radius: 4px;
                color: {colors.text_primary};
                font-weight: 600;
            }}
            #paginationNavButton:hover, #paginationPageButton:hover {{
                background: {btn_hover};
            }}
            #paginationNavButton:pressed, #paginationPageButton:pressed {{
                background: {btn_pressed};
            }}
            #paginationNavButton:disabled {{
                background: {btn_disabled};
                color: {colors.text_muted};
                border-color: transparent;
            }}
            #paginationPageButton[current="true"] {{
                background: {current_bg};
                color: {current_text};
                border-color: {current_bg};
            }}
            #paginationEllipsis {{
                color: {colors.text_muted};
            }}
        """
        self.setStyleSheet(stylesheet)
