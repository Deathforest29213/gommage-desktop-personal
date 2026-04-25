from collections.abc import Callable
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QParallelAnimationGroup,
    QPropertyAnimation,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QVBoxLayout,
    QWidget,
)

from gui.utils import clear_layout_no_delete

if TYPE_CHECKING:
    from gui.app import MainWidget


class Modal(QWidget):
    on_finish = Signal()

    _DURATION_MS = 150
    _BACKDROP_MAX = 160

    def __init__(self, parent: "MainWidget") -> None:
        super().__init__(parent)

        self.setWindowFlags(Qt.WindowType.Widget | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

        self.panel = QFrame(self)
        self.panel.setObjectName("panel")
        self.panel.setStyleSheet("#panel { background: #1c1c1c; border-radius: 12px; }")
        self.panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.panel.setFixedSize(500, 400)

        self.v_layout = QVBoxLayout(self.panel)
        self.v_layout.setContentsMargins(16, 16, 16, 16)
        self.v_layout.setSpacing(12)

        self._backdrop_opacity: float = 0.0
        self._backdrop_color = QColor(0, 0, 0, self._BACKDROP_MAX)
        self._panel_positioner: Callable[[QWidget, QWidget], tuple[int, int]] | None = None
        self._backdrop_max_alpha = self._BACKDROP_MAX

        self._panel_eff = QGraphicsOpacityEffect(self.panel)
        self.panel.setGraphicsEffect(self._panel_eff)
        self._panel_eff.setOpacity(0.0)

        self._backdrop_anim = QPropertyAnimation(self, b"backdropOpacity", self)
        self._backdrop_anim.setDuration(self._DURATION_MS)
        self._backdrop_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)

        self._panel_anim = QPropertyAnimation(self._panel_eff, b"opacity", self)
        self._panel_anim.setDuration(self._DURATION_MS)
        self._panel_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)

        self._group = QParallelAnimationGroup(self)
        self._group.addAnimation(self._backdrop_anim)
        self._group.addAnimation(self._panel_anim)
        self._group.finished.connect(
            self._on_group_finished,
            type=Qt.ConnectionType.UniqueConnection,
        )

        self._fading_out = False
        self.hide()
        self.hide_on_outside_click = True

    def apply_theme(
        self, *, background: str, panel_bg: str, panel_border: str, panel_radius: int = 12
    ) -> None:
        self._backdrop_color = QColor(background)
        self.panel.setStyleSheet(
            f"""
            #panel {{
                background-color: {panel_bg};
                border-radius: {panel_radius}px;
                border: 1px solid {panel_border};
            }}
            """
        )

    def set_hide_on_outside_click(self, hide: bool) -> None:
        self.hide_on_outside_click = hide

    def set_backdrop_max_alpha(self, alpha: int) -> None:
        self._backdrop_max_alpha = max(0, min(255, int(alpha)))
        self.update()

    def set_panel_positioner(
        self, positioner: Callable[[QWidget, QWidget], tuple[int, int]] | None
    ) -> None:
        self._panel_positioner = positioner
        self.ensure_geometry()

    def _get_backdrop_opacity(self) -> float:
        return self._backdrop_opacity

    def _set_backdrop_opacity(self, value: float) -> None:
        if value == self._backdrop_opacity:
            return
        self._backdrop_opacity = value
        self.update()

    backdropOpacity = Property(float, _get_backdrop_opacity, _set_backdrop_opacity)

    def add_widget(self, widget: QWidget) -> None:
        self.v_layout.addWidget(widget)

    def clear_widgets(self) -> None:
        clear_layout_no_delete(self.v_layout)

    def show_with_fade(self) -> None:
        self.ensure_geometry()
        self.raise_()
        self.show()

        self._fading_out = False
        self._group.stop()

        self._backdrop_anim.setStartValue(0.0)
        self._backdrop_anim.setEndValue(1.0)

        self._panel_anim.setStartValue(0.0)
        self._panel_anim.setEndValue(1.0)

        self._group.start()

    def hide_with_fade(self) -> None:
        if not self.isVisible():
            return

        self._fading_out = True
        self._group.stop()

        self._backdrop_anim.setStartValue(self._backdrop_opacity)
        self._backdrop_anim.setEndValue(0.0)

        self._panel_anim.setStartValue(self._panel_eff.opacity())
        self._panel_anim.setEndValue(0.0)

        self._group.start()

    @Slot()
    def _on_group_finished(self) -> None:
        if self._fading_out:
            self.hide()
            self.on_finish.emit()

    def ensure_geometry(self) -> None:
        parent = cast(QWidget | None, self.parentWidget())
        if parent is None:
            return
        self.setGeometry(parent.rect())
        if self._panel_positioner is not None:
            x, y = self._panel_positioner(self, self.panel)
        else:
            x = (self.width() - self.panel.width()) // 2
            y = (self.height() - self.panel.height()) // 2
        max_x = max(0, self.width() - self.panel.width())
        max_y = max(0, self.height() - self.panel.height())
        self.panel.move(max(0, min(int(x), max_x)), max(0, min(int(y), max_y)))

    def resizeEvent(self, e: QResizeEvent) -> None:
        self.ensure_geometry()
        super().resizeEvent(e)

    def paintEvent(self, e: QPaintEvent) -> None:
        painter = QPainter(self)
        alpha = int(max(0.0, min(1.0, self._backdrop_opacity)) * self._backdrop_max_alpha)
        color = QColor(self._backdrop_color)
        if not color.isValid():
            color = QColor(0, 0, 0)
        color.setAlpha(alpha)
        painter.fillRect(self.rect(), color)

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if (
            not self.panel.geometry().contains(e.position().toPoint())
            and self.hide_on_outside_click
        ):
            self.hide_with_fade()
            e.accept()
        else:
            e.ignore()

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        e.accept()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        e.accept()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Escape and self.hide_on_outside_click:
            self.hide_with_fade()
            e.accept()
        else:
            e.ignore()
