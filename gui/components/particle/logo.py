from __future__ import annotations

from typing import Mapping, Optional, Tuple

from PySide6.QtCore import QByteArray, QEvent, QSize, Qt
from PySide6.QtGui import QMovie
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from gui.style.theme import ThemeName
from gui.utils import get_resource, resolve_theme_name

# Colors that need to change when moving to the dark palette.
_DARK_REPLACEMENTS: Mapping[str, str] = {
    "#415159": "#E2E8F0",  # Muted surface accent -> light text for contrast
}


def _read_svg(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def _transform_svg(svg_bytes: bytes, replacements: Mapping[str, str]) -> bytes:
    if not replacements:
        return svg_bytes
    svg_text = svg_bytes.decode("utf-8")
    for source, target in replacements.items():
        svg_text = svg_text.replace(source, target)
        svg_text = svg_text.replace(source.lower(), target)
        svg_text = svg_text.replace(source.upper(), target)
    return svg_text.encode("utf-8")


class LogoWidget(QWidget):
    """
    Wrapper widget that renders the SVG logo above a looping loader animation.
    The logo adapts to the current theme by recoloring a set of key fills.
    """

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        size: Optional[QSize | Tuple[int, int]] = None,
        loading_size: Optional[QSize | Tuple[int, int]] = None,
    ) -> None:
        super().__init__(parent)
        self._parent = parent
        logo_path = get_resource("assets/logo.svg")
        light_bytes = _read_svg(logo_path)
        self._variants: dict[ThemeName, QByteArray] = {
            "light": QByteArray(light_bytes),
            "dark": QByteArray(_transform_svg(light_bytes, _DARK_REPLACEMENTS)),
        }
        self._current_theme: ThemeName | None = None
        self.setObjectName("appLogo")

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)

        self._svg = QSvgWidget(self)
        self._svg.setObjectName("appLogoSvg")
        self._layout.addWidget(self._svg, alignment=Qt.AlignmentFlag.AlignCenter)

        self._loading_label = QLabel(self)
        self._loading_label.setObjectName("appLogoLoader")
        self._loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._layout.addWidget(self._loading_label, alignment=Qt.AlignmentFlag.AlignCenter)

        gif_path = get_resource("assets/gif/splash_loading.gif")
        self._movie = QMovie(gif_path, parent=self)
        self._loading_label.setMovie(self._movie)

        if size is not None:
            self.set_logo_size(size)
        if loading_size is not None:
            self.set_loading_size(loading_size)

        self._apply_theme(resolve_theme_name(self))
        self._movie.start()

    def set_logo_size(self, size: QSize | Tuple[int, int]) -> None:
        if isinstance(size, tuple):
            size = QSize(*size)
        self._svg.setFixedSize(size)

    def set_loading_size(self, size: QSize | Tuple[int, int]) -> None:
        if isinstance(size, tuple):
            size = QSize(*size)
        self._movie.setScaledSize(size)
        self._loading_label.setFixedSize(size)

    def show_loader(self) -> None:
        if self._movie.state() != QMovie.MovieState.Running:
            self._movie.start()
        self._loading_label.show()

    def hide_loader(self) -> None:
        self._movie.stop()
        self._loading_label.hide()

    def set_theme(self, theme: ThemeName) -> None:
        self._apply_theme(theme)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._apply_theme(resolve_theme_name(self))

    def sizeHint(self) -> QSize:  # noqa: D401 - delegating to inner svg
        svg_hint = self._svg.sizeHint()
        loader_hint = self._loading_label.sizeHint()
        spacing = self._layout.spacing()
        return QSize(
            max(svg_hint.width(), loader_hint.width()),
            svg_hint.height() + loader_hint.height() + spacing,
        )

    def minimumSizeHint(self) -> QSize:
        svg_hint = self._svg.minimumSizeHint()
        loader_hint = self._loading_label.minimumSizeHint()
        spacing = self._layout.spacing()
        return QSize(
            max(svg_hint.width(), loader_hint.width()),
            svg_hint.height() + loader_hint.height() + spacing,
        )

    def _apply_theme(self, theme: ThemeName) -> None:
        if theme == self._current_theme:
            return
        data = self._variants.get(theme)
        if data is None:
            data = self._variants["light"]
            theme = "light"
        self._svg.load(data)
        self._current_theme = theme
