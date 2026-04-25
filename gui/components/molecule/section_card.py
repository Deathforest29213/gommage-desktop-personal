from typing import Iterable

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPaintEvent, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QSizePolicy,
    QSpacerItem,
    QStyle,
    QStyleOption,
    QVBoxLayout,
    QWidget,
)


class SectionCard(QFrame):
    def __init__(
        self, title: str = "", subtitle: str | None = None, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setProperty("role", "surface")
        self.setObjectName("sectionCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setFrameShape(QFrame.Shape.NoFrame)

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(20, 16, 20, 20)
        self._root_layout.setSpacing(16)

        self._header_layout = QHBoxLayout()
        self._header_layout.setContentsMargins(0, 0, 0, 0)
        self._header_layout.setSpacing(12)
        self._root_layout.addLayout(self._header_layout)

        self._title_container = QVBoxLayout()
        self._title_container.setContentsMargins(0, 0, 0, 0)
        self._title_container.setSpacing(4)
        self._header_layout.addLayout(self._title_container, stretch=1)

        self.title_label = QLabel(parent=self)
        self.title_label.setObjectName("heading")
        self.title_label.setText(title)
        self._title_container.addWidget(self.title_label)

        self.subtitle_label = QLabel(parent=self)
        self.subtitle_label.setObjectName("subtitle")
        self.subtitle_label.setProperty("type", "muted")
        self.subtitle_label.setVisible(bool(subtitle))
        if subtitle:
            self.subtitle_label.setText(subtitle)
        self._title_container.addWidget(self.subtitle_label)

        self._actions_layout = QHBoxLayout()
        self._actions_layout.setContentsMargins(0, 0, 0, 0)
        self._actions_layout.setSpacing(8)
        self._header_layout.addLayout(self._actions_layout, stretch=0)

        self._header_layout.addSpacerItem(
            QSpacerItem(12, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        )

        self._body_container = QWidget(self)
        self._body_container.setObjectName("sectionCardBody")
        self._body_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._body_layout = QVBoxLayout(self._body_container)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.setSpacing(12)
        self._root_layout.addWidget(self._body_container)

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    def set_subtitle(self, subtitle: str | None) -> None:
        if subtitle:
            self.subtitle_label.setText(subtitle)
            self.subtitle_label.setVisible(True)
        else:
            self.subtitle_label.clear()
            self.subtitle_label.setVisible(False)

    def set_actions(self, widgets: Iterable[QWidget]) -> None:
        self.clear_layout(self._actions_layout)
        for widget in widgets:
            widget.setParent(self)
            self._actions_layout.addWidget(widget, alignment=Qt.AlignmentFlag.AlignRight)

    def body_layout(self) -> QVBoxLayout:
        return self._body_layout

    def add_body_widget(self, widget: QWidget) -> None:
        self._body_layout.addWidget(widget)

    def add_body_layout(self, layout: QLayout) -> None:
        self._body_layout.addLayout(layout)

    @staticmethod
    def clear_layout(layout: QLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            child_layout = item.layout()
            if child_layout is not None:
                SectionCard.clear_layout(child_layout)

    def showEvent(self, event: QShowEvent) -> None:
        """Force style re-evaluation on first show to prevent unpolished backgrounds."""
        super().showEvent(event)
        self.style().unpolish(self)
        self.style().polish(self)

    def paintEvent(self, event: QPaintEvent) -> None:
        """Ensure QSS backgrounds (like gradients) are correctly painted by QWidget derivatives."""
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, opt, p, self)
        super().paintEvent(event)
