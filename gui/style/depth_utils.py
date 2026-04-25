from typing import cast

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget

from gui.style.theme import ThemeDefinition


def _clamp(value: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    return max(minimum, min(maximum, value))


def adjust_lightness(color_str: str, delta: float) -> str:
    color = QColor(color_str)
    if not color.isValid():
        return color_str
    hue, saturation, lightness, alpha = cast(tuple[float, float, float, float], color.getHslF())
    lightness = _clamp(lightness + delta)
    color.setHslF(hue, saturation, lightness, alpha)
    return color.name()


def with_alpha(color_str: str, alpha: float) -> QColor:
    color = QColor(color_str)
    if not color.isValid():
        color = QColor("#000000")
    color.setAlphaF(_clamp(alpha))
    return color


def apply_shadow(
    widget: QWidget,
    *,
    base_color: str,
    theme: ThemeDefinition,
    blur_radius: int = 15,
    y_offset: int = 7,
    x_offset: int = 0,
    alpha: float | None = None,
) -> None:
    actual_alpha = alpha if alpha is not None else (0.28 if theme.is_dark else 0.22)
    current_effect = widget.graphicsEffect()
    effect: QGraphicsDropShadowEffect
    if isinstance(current_effect, QGraphicsDropShadowEffect):
        effect = current_effect
    else:
        effect = QGraphicsDropShadowEffect(widget)
        widget.setGraphicsEffect(effect)
    effect.setBlurRadius(max(0, blur_radius))
    effect.setOffset(x_offset, y_offset)
    effect.setColor(with_alpha(base_color, actual_alpha))


def build_primary_button_styles(
    theme: ThemeDefinition,
    *,
    padding: str = "8px 16px",
) -> str:
    colors = theme.colors
    border = adjust_lightness(colors.accent, -0.12 if not theme.is_dark else -0.05)
    disabled_border = adjust_lightness(colors.disabled_bg, -0.05)
    return f"""
        QPushButton {{
            background-color: {colors.accent};
            color: {colors.text_on_accent};
            border-radius: {theme.radius.md}px;
            padding: {padding};
            border: 1px solid {border};
            font-weight: {theme.typography.weight_medium};
        }}
        QPushButton:hover {{
            background-color: {colors.accent_hover};
            border-color: {colors.accent_hover};
        }}
        QPushButton:pressed {{
            background-color: {colors.accent_pressed};
            border-color: {colors.accent_pressed};
        }}
        QPushButton:disabled {{
            background-color: {colors.disabled_bg};
            color: {colors.disabled_text};
            border: 1px solid {disabled_border};
        }}
        """.strip()
