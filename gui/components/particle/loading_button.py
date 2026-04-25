from typing import ClassVar, Optional

from PySide6.QtCore import QSize, Qt, Slot
from PySide6.QtGui import QColor, QCursor, QIcon, QMovie, QPainter
from PySide6.QtWidgets import QWidget

from gui.components.particle.button import Button
from gui.style.depth_utils import adjust_lightness
from gui.style.perf import span as theme_perf_span
from gui.style.theme import ThemeDefinition, ThemeManager
from gui.utils import get_resource, resolve_theme_name
from utils import get_loading_gif_path


class LoadingButton(Button):
    _LOADING_QSS_TEMPLATE: ClassVar[str | None] = None
    _LOADING_QSS_RENDER_CACHE: ClassVar[dict[str, str]] = {}

    def __init__(
        self,
        text: str = "",
        icon: QIcon = QIcon(QIcon.fromTheme(QIcon.ThemeIcon.SyncSynchronizing)),
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(text, parent=parent, manage_theme=False, variant="primary")
        self._loading_variant: str | None = None
        self._icon_color: QColor | None = None
        self._icon_color_locked = False
        self.gif_movie = QMovie(self)
        self._set_loading_variant(self._resolve_theme())
        self.gif_movie.frameChanged.connect(self._update_icon)
        self.setIconSize(QSize(0, 0))
        self._text = text
        self._icon = icon
        self.setText(self._text)
        self.setObjectName("loadingButton")
        self._last_style_theme: str | None = None
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFixedHeight(32)
        self.setIconSize(QSize(14, 14))
        self.setCheckable(False)
        self.setIcon(icon)
        self._apply_default_icon_color()
        self._theme_manager = ThemeManager(self)
        self._theme_manager.theme_changed.connect(self._update_theme)
        self._update_theme(self._theme_manager.theme)

    def start(self) -> None:
        self._set_loading_variant(self._resolve_theme())
        self.gif_movie.start()
        self.setText("")
        self.setIconSize(QSize(14, 14))
        self._update_icon()

    def stop(self) -> None:
        self.gif_movie.stop()
        self.setText(self._text)
        self.setIconSize(QSize(14, 14))
        self._apply_icon_color()

    def set_loading_variant(self, theme: str) -> None:
        self._set_loading_variant(theme)
        self._apply_default_icon_color()

    def set_icon_color(self, color: str | None) -> None:
        if color is None:
            self._icon_color_locked = False
            self._apply_default_icon_color()
            return
        candidate = QColor(color)
        if not candidate.isValid():
            return
        self._icon_color_locked = True
        self._icon_color = candidate
        if self.gif_movie.state() != QMovie.MovieState.Running:
            self._apply_icon_color()

    @Slot()
    def _update_icon(self) -> None:
        if self.gif_movie.state() != QMovie.MovieState.Running:
            return
        current_frame = self.gif_movie.currentPixmap()
        if not current_frame.isNull():
            self.setIcon(QIcon(current_frame))

    def _resolve_theme(self) -> str:
        return resolve_theme_name(self)

    def _set_loading_variant(self, theme: str) -> None:
        variant = "dark" if theme == "dark" else "light"
        if variant == self._loading_variant:
            return
        path = get_loading_gif_path(variant)
        running = self.gif_movie.state() == QMovie.MovieState.Running
        self.gif_movie.stop()
        self.gif_movie.setFileName(path)
        self.gif_movie.jumpToFrame(0)
        self._loading_variant = variant
        if running:
            self.gif_movie.start()
            self._update_icon()

    @Slot(object)  # type: ignore[arg-type]
    def _update_theme(self, theme: ThemeDefinition) -> None:
        with theme_perf_span("loading_button.theme_changed"):
            stylesheet = LoadingButton._LOADING_QSS_RENDER_CACHE.get(theme.name)
            if stylesheet is None:
                template = LoadingButton._LOADING_QSS_TEMPLATE
                if template is None:
                    qss_path = get_resource("gui/components/particle/loading_button.qss")
                    with open(qss_path, "r") as f:
                        template = f.read()
                    LoadingButton._LOADING_QSS_TEMPLATE = template
                stylesheet = template
                replacements = {
                    "accent": theme.colors.accent,
                    "accent_hover": theme.colors.accent_hover,
                    "accent_pressed": theme.colors.accent_pressed,
                    "accent_border": adjust_lightness(
                        theme.colors.accent, -0.12 if not theme.is_dark else -0.05
                    ),
                    "text_on_accent": theme.colors.text_on_accent,
                    "disabled_bg": theme.colors.disabled_bg,
                    "disabled_text": theme.colors.disabled_text,
                    "disabled_border": adjust_lightness(theme.colors.disabled_bg, -0.05),
                    "radius_md": theme.radius.md,
                    "typography_weight_medium": theme.typography.weight_medium,
                }

                for key, value in replacements.items():
                    stylesheet = stylesheet.replace(f"{{{key}}}", str(value))
                LoadingButton._LOADING_QSS_RENDER_CACHE[theme.name] = stylesheet

            if self._last_style_theme != theme.name or self.styleSheet() != stylesheet:
                self.setStyleSheet(stylesheet)
                self._last_style_theme = theme.name
            self._set_loading_variant(theme.name)
            self._apply_default_icon_color()

    def _apply_default_icon_color(self) -> None:
        if self._icon_color_locked:
            return
        theme_name = self._resolve_theme()
        color = "#000000" if theme_name == "dark" else "#ffffff"
        self._icon_color = QColor(color)
        if self.gif_movie.state() != QMovie.MovieState.Running:
            self._apply_icon_color()

    def _apply_icon_color(self) -> None:
        if self._icon.isNull():
            return
        if self._icon_color is None:
            self.setIcon(self._icon)
            return
        pixmap = self._icon.pixmap(
            max(1, self.iconSize().width()),
            max(1, self.iconSize().height()),
        )
        if pixmap.isNull():
            return
        tinted = pixmap.copy()
        painter = QPainter(tinted)
        mode = getattr(QPainter, "CompositionMode_SourceIn", None)
        if mode is not None:
            painter.setCompositionMode(mode)
        painter.fillRect(tinted.rect(), self._icon_color)
        painter.end()
        self.setIcon(QIcon(tinted))
