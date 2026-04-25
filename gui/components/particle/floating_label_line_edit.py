from typing import Callable, ClassVar

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPropertyAnimation,
    QSize,
    Qt,
)
from PySide6.QtGui import QAction, QColor, QFont, QFontInfo, QPalette, QResizeEvent
from PySide6.QtWidgets import QLabel, QLineEdit, QSizePolicy, QVBoxLayout, QWidget

from gui.utils import build_colored_svg_icon, get_resource


class FocusFilter(QObject):
    def __init__(self, parent: "FloatingLabelLineEdit") -> None:
        super().__init__(parent)
        self._parent = parent

    def eventFilter(self, obj: QObject, ev: QEvent) -> bool:
        if ev.type() == QEvent.Type.FocusIn:
            self._parent.update_label_color(True)
            if not self._parent.line.text() and not self._parent.readonly:
                self._parent.float_up()
        elif ev.type() == QEvent.Type.FocusOut:
            self._parent.update_label_color(False)
            if not self._parent.line.text():
                self._parent.float_down()
        return False


class FloatingLabelLineEdit(QWidget):
    _CUSTOM_QSS_TEMPLATE: ClassVar[str | None] = None

    def __init__(self, placeholder: str = "Nombre...", parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self.line = QLineEdit(self)
        self.line.setTextMargins(10, 14, 10, 6)
        self.setMinimumWidth(200)
        self.setMaximumWidth(200)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.line.setObjectName("floatingLine")
        self.readonly = False
        self._floated = False
        self._focused = False
        self._custom_bg: str | None = None
        self._custom_border: str | None = None
        self._custom_highlight: str | None = None
        self._custom_label_color: str | None = None
        self._custom_label_focus_color: str | None = None
        self._password_toggle_action: QAction | None = None
        self._password_visible = False

        self.label = QLabel(placeholder, self)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.setMinimumWidth(200)
        self.label.setMaximumWidth(200)
        self.label.raise_()

        self.font_large = QFont(self.font())
        self.font_small = QFont(self.font())
        if (px := self.font_large.pixelSize()) > 0:
            self.font_small.setPixelSize(max(6, px - 2))
        else:
            self.font_small.setPointSize(max(6, self.font_large.pointSize() - 2))

        self._set_label_font(self.font_large)
        self._label_opacity = 0.7
        self._apply_label_color()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.line)

        self.anim_pos = QPropertyAnimation(self.label, b"pos", self)
        self.anim_pos.setDuration(160)
        self.anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.anim_op = QPropertyAnimation(self, b"labelOpacity", self)
        self.anim_op.setDuration(160)
        self.anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.callback: Callable[[str], str] | None = None
        self.line.textChanged.connect(lambda text: self.check_text_changed(text, self.callback))
        focus_filter: QObject = FocusFilter(self)
        self.line.installEventFilter(focus_filter)
        self._apply_label_color()
        self._resize_label()

    def set_theme_colors(
        self,
        background: str,
        border: str,
        highlight: str,
        *,
        label_color: str | None = None,
        label_focus_color: str | None = None,
    ) -> None:
        """Override the control colors while still reacting to theme changes."""
        self._custom_bg = background
        self._custom_border = border
        self._custom_highlight = highlight
        self._custom_label_color = label_color
        self._custom_label_focus_color = label_focus_color
        self._apply_custom_line_style()
        self._apply_label_color()

    def set_label_colors(
        self, label_color: str | None, label_focus_color: str | None = None
    ) -> None:
        self._custom_label_color = label_color
        self._custom_label_focus_color = label_focus_color
        self._apply_label_color()

    def on_text_changed(self, callback: Callable[[str], str]) -> None:
        self.callback = callback

    def getLabelOpacity(self) -> float:
        return self._label_opacity

    def setLabelOpacity(self, v: float) -> None:
        v = max(0.0, min(1.0, float(v)))
        if abs(v - self._label_opacity) > 1e-6:
            self._label_opacity = v
            self._apply_label_color()

    labelOpacity = Property(float, getLabelOpacity, setLabelOpacity)

    def _apply_label_color(self) -> None:
        if self._focused and self._custom_label_focus_color:
            base = QColor(self._custom_label_focus_color)
        elif not self._focused and self._custom_label_color:
            base = QColor(self._custom_label_color)
        else:
            role = QPalette.ColorRole.Highlight if self._focused else QPalette.ColorRole.WindowText
            base = self.palette().color(role)
        r, g, b = base.red(), base.green(), base.blue()
        a = int(round(self._label_opacity * 255))
        font_px = max(1, getattr(self, "_label_font_px", self._font_pixel_size(self.label.font())))
        self.label.setStyleSheet(
            f"color: rgba({r}, {g}, {b}, {a}); background-color: transparent; font-size: {font_px}px;"
        )

    def set_value(self, value: object) -> None:
        if value is None:
            self.line.setText("")
            return
        self.line.setText(str(value))

    def value(self) -> str:
        return self.line.text()

    def set_placeholder_text(self, placeholder: str) -> None:
        self.label.setText(placeholder)

    def set_read_only(self, readonly: bool) -> None:
        self.line.setReadOnly(readonly)
        self.readonly = readonly

    def set_fluid_width(self, minimum_width: int = 200, maximum_width: int | None = None) -> None:
        minimum = max(0, minimum_width)
        maximum = 16777215 if maximum_width is None else max(minimum, maximum_width)
        self.setMinimumWidth(minimum)
        self.setMaximumWidth(maximum)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._resize_label()

    def set_password_mode(self, enabled: bool, *, show_toggle: bool = False) -> None:
        self._password_visible = False
        if enabled:
            self.line.setEchoMode(QLineEdit.EchoMode.Password)
            if show_toggle:
                self._ensure_password_toggle_action()
            else:
                self._remove_password_toggle_action()
        else:
            self.line.setEchoMode(QLineEdit.EchoMode.Normal)
            self._remove_password_toggle_action()

    def update_label_color(self, focused: bool) -> None:
        if self.readonly:
            return
        self._focused = focused
        self._apply_label_color()

    def changeEvent(self, event: QEvent) -> None:
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._apply_label_color()
            self._update_password_toggle_icon()
        super().changeEvent(event)

    def inside_pos(self) -> QPoint:
        top = self.line.y()
        h = self.line.height()
        lh = self.label.sizeHint().height()
        x_margin = 10
        return QPoint(self.line.x() + x_margin, top + (h - lh) // 4)

    def floated_pos(self) -> QPoint:
        x_margin = 10
        return QPoint(self.line.x() + x_margin, self.line.y() - 3)

    def float_up(self, animate: bool = True) -> None:
        if self._floated:
            return
        self._floated = True
        self._set_label_font(self.font_small)
        self.update_label_color(self.line.hasFocus())

        if animate:
            self.anim_pos.stop()
            self.anim_op.stop()
            self.anim_pos.setStartValue(self.label.pos())
            self.anim_pos.setEndValue(self.floated_pos())
            self.anim_op.setStartValue(self.labelOpacity)
            self.anim_op.setEndValue(1.0)
            self.anim_pos.start()
            self.anim_op.start()
        else:
            self.label.move(self.floated_pos())
            self.setLabelOpacity(1.0)

    def float_down(self, animate: bool = True) -> None:
        if not self._floated:
            return
        self._floated = False
        self._set_label_font(self.font_large)
        self.update_label_color(False)

        if animate:
            self.anim_pos.stop()
            self.anim_op.stop()
            self.anim_pos.setStartValue(self.label.pos())
            self.anim_pos.setEndValue(self.inside_pos())
            self.anim_op.setStartValue(self.labelOpacity)
            self.anim_op.setEndValue(0.7)
            self.anim_pos.start()
            self.anim_op.start()
        else:
            self.label.move(self.inside_pos())
            self.setLabelOpacity(0.7)

    def check_text_changed(self, text: str, callback: Callable[[str], str] | None = None) -> None:
        if text:
            self.float_up()
        else:
            if not self.line.hasFocus():
                self.float_down()
            else:
                self.float_up()
        if callback:
            new_text = callback(text)
            if text != new_text:
                self.line.setText(new_text)

    def _resize_label(self) -> None:
        width = self.width() or 200
        self.label.setMinimumWidth(width)
        self.label.setMaximumWidth(width)

    def resizeEvent(self, e: QResizeEvent) -> None:
        super().resizeEvent(e)
        self._resize_label()
        if self.line.text() or self.line.hasFocus():
            self._set_label_font(self.font_small)
            self.label.move(self.floated_pos())
            self.setLabelOpacity(1.0)
            self._floated = True
        else:
            self._set_label_font(self.font_large)
            self.label.move(self.inside_pos())
            self.setLabelOpacity(0.7)
            self._floated = False

    def _set_label_font(self, font: QFont) -> None:
        self.label.setFont(font)
        self._label_font_px = self._font_pixel_size(font)

    @staticmethod
    def _font_pixel_size(font: QFont) -> int:
        info = QFontInfo(font)
        if (px := info.pixelSize()) > 0:
            return px
        if (pt := info.pointSize()) > 0:
            return pt
        if (ptf := info.pointSizeF()) > 0:
            return int(round(ptf))
        return 12

    def _apply_custom_line_style(self) -> None:
        if not all((self._custom_bg, self._custom_border, self._custom_highlight)):
            if self.line.styleSheet():
                self.line.setStyleSheet("")
            return

        template = FloatingLabelLineEdit._CUSTOM_QSS_TEMPLATE
        if template is None:
            qss_path = get_resource("gui/components/particle/floating_label_line_edit.qss")
            with open(qss_path, "r") as f:
                template = f.read()
            FloatingLabelLineEdit._CUSTOM_QSS_TEMPLATE = template

        stylesheet = template
        replacements = {
            "background": self._custom_bg,
            "border": self._custom_border,
            "highlight": self._custom_highlight,
        }
        for key, value in replacements.items():
            stylesheet = stylesheet.replace(f"{{{key}}}", str(value))

        self.line.setStyleSheet(stylesheet)

    def _ensure_password_toggle_action(self) -> None:
        if self._password_toggle_action is None:
            self._password_toggle_action = QAction(self.line)
            self.line.addAction(
                self._password_toggle_action,
                QLineEdit.ActionPosition.TrailingPosition,
            )
            self._password_toggle_action.triggered.connect(self._toggle_password_visibility)
        self._update_password_toggle_icon()

    def _remove_password_toggle_action(self) -> None:
        if self._password_toggle_action is None:
            return
        self.line.removeAction(self._password_toggle_action)
        self._password_toggle_action = None

    def _toggle_password_visibility(self) -> None:
        self._password_visible = not self._password_visible
        mode = QLineEdit.EchoMode.Normal if self._password_visible else QLineEdit.EchoMode.Password
        self.line.setEchoMode(mode)
        self._update_password_toggle_icon()

    def _update_password_toggle_icon(self) -> None:
        if self._password_toggle_action is None:
            return
        asset = (
            "assets/icons/eye-outline.svg"
            if self._password_visible
            else "assets/icons/eye-off-outline.svg"
        )
        color = self.palette().color(QPalette.ColorRole.WindowText).name()
        icon = build_colored_svg_icon(
            asset,
            color,
            QSize(18, 18),
            device_pixel_ratio=self.devicePixelRatioF(),
        )
        if icon is not None:
            self._password_toggle_action.setIcon(icon)
        self._password_toggle_action.setToolTip(
            "Ocultar contraseña" if self._password_visible else "Mostrar contraseña"
        )
