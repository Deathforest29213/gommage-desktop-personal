from dataclasses import dataclass
from time import perf_counter
from typing import ClassVar, Dict, Literal, cast
from weakref import WeakSet

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from gui.style.perf import is_enabled as theme_perf_enabled
from gui.style.perf import mark as theme_perf_mark
from gui.style.perf import reset_cycle as theme_perf_reset_cycle
from gui.style.perf import set_cycle as theme_perf_set_cycle
from perf import mark as app_perf_mark

ThemeName = Literal["dark", "light"]
_FONT_FAMILY_CACHE: dict[str, str] = {}
_SLOW_BROADCAST_HANDLER_MS = 8.0


@dataclass(frozen=True)
class ColorPalette:
    background: str
    surface: str
    surface_alt: str
    surface_hover: str
    surface_active: str
    border_subtle: str
    border_strong: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    text_primary: str
    text_secondary: str
    text_muted: str
    text_on_accent: str
    success: str
    warning: str
    danger: str
    info: str
    badge_muted_bg: str
    badge_muted_text: str
    badge_success_bg: str
    badge_success_text: str
    badge_warning_bg: str
    badge_warning_text: str
    badge_danger_bg: str
    badge_danger_text: str
    table_header_bg: str
    table_row_alt: str
    divider: str
    focus_outline: str
    disabled_bg: str
    disabled_text: str
    backdrop: str


@dataclass(frozen=True)
class TypographyScale:
    font_family: str
    base: int
    heading: int
    weight_regular: int
    weight_medium: int
    weight_semibold: int


@dataclass(frozen=True)
class RadiusScale:
    xs: int
    sm: int
    md: int
    lg: int
    xl: int


@dataclass(frozen=True)
class SpacingScale:
    xxs: int
    xs: int
    sm: int
    md: int
    lg: int
    xl: int


@dataclass(frozen=True)
class ThemeDefinition:
    name: ThemeName
    colors: ColorPalette
    typography: TypographyScale
    radius: RadiusScale
    spacing: SpacingScale
    is_dark: bool


def _px(value: int) -> str:
    return f"{value}px"


def _adjust_lightness(hex_color: str, amount: float) -> str:
    color = QColor(hex_color)
    if not color.isValid():
        return hex_color
    h, s, lightness, a = cast(tuple[float, float, float, float], color.getHslF())
    if h < 0:
        h = 0.0
    lightness = max(0.0, min(1.0, lightness + amount))
    adjusted = QColor()
    adjusted.setHslF(h, s, lightness, a)
    return adjusted.name()


def _resolve_font_family(font_family: str) -> str:
    cached = _FONT_FAMILY_CACHE.get(font_family)
    if cached is not None:
        return cached

    families = {family.casefold(): family for family in QFontDatabase.families()}
    for candidate in font_family.split(","):
        normalized = candidate.strip().strip("\"'")
        if not normalized:
            continue
        match = families.get(normalized.casefold())
        if match is not None:
            _FONT_FAMILY_CACHE[font_family] = match
            return match

    app = QApplication.instance()
    fallback = app.font().family() if isinstance(app, QApplication) else "Sans Serif"
    _FONT_FAMILY_CACHE[font_family] = fallback
    return fallback


def _build_context(theme: ThemeDefinition) -> Dict[str, str]:
    colors = theme.colors
    spacing = theme.spacing
    radius = theme.radius
    typo = theme.typography
    resolved_font_family = _resolve_font_family(typo.font_family)
    return {
        "background": colors.background,
        "surface": colors.surface,
        "surface_alt": colors.surface_alt,
        "surface_hover": colors.surface_hover,
        "surface_active": colors.surface_active,
        "border_subtle": colors.border_subtle,
        "border_strong": colors.border_strong,
        "accent": colors.accent,
        "accent_hover": colors.accent_hover,
        "accent_pressed": colors.accent_pressed,
        "accent_border": _adjust_lightness(colors.accent, -0.12 if not theme.is_dark else -0.05),
        "accent_soft": colors.accent_soft,
        "text_primary": colors.text_primary,
        "text_secondary": colors.text_secondary,
        "text_muted": colors.text_muted,
        "text_on_accent": colors.text_on_accent,
        "success": colors.success,
        "warning": colors.warning,
        "danger": colors.danger,
        "info": colors.info,
        "badge_muted_bg": colors.badge_muted_bg,
        "badge_muted_text": colors.badge_muted_text,
        "badge_success_bg": colors.badge_success_bg,
        "badge_success_text": colors.badge_success_text,
        "badge_warning_bg": colors.badge_warning_bg,
        "badge_warning_text": colors.badge_warning_text,
        "badge_danger_bg": colors.badge_danger_bg,
        "badge_danger_text": colors.badge_danger_text,
        "table_header_bg": colors.table_header_bg,
        "table_row_alt": colors.table_row_alt,
        "table_selection_bg": (
            _adjust_lightness(colors.accent, -0.28)
            if theme.is_dark
            else _adjust_lightness(colors.accent, 0.34)
        ),
        "table_selection_hover_bg": (
            _adjust_lightness(colors.accent, -0.18)
            if theme.is_dark
            else _adjust_lightness(colors.accent, 0.26)
        ),
        "table_selection_text": colors.text_primary,
        "card_top": _adjust_lightness(colors.surface, 0.08 if not theme.is_dark else 0.06),
        "card_mid": _adjust_lightness(colors.surface, 0.02 if not theme.is_dark else 0.02),
        "card_bottom": _adjust_lightness(colors.surface, -0.05 if not theme.is_dark else -0.06),
        "card_border": _adjust_lightness(
            colors.border_subtle, 0.04 if not theme.is_dark else -0.02
        ),
        "divider": colors.divider,
        "focus_outline": colors.focus_outline,
        "disabled_bg": colors.disabled_bg,
        "disabled_text": colors.disabled_text,
        "backdrop": colors.backdrop,
        "font_family": resolved_font_family,
        "font_base": str(typo.base),
        "font_heading": str(typo.heading),
        "weight_regular": str(typo.weight_regular),
        "weight_medium": str(typo.weight_medium),
        "weight_semibold": str(typo.weight_semibold),
        "radius_xs": _px(radius.xs),
        "radius_sm": _px(radius.sm),
        "radius_md": _px(radius.md),
        "radius_lg": _px(radius.lg),
        "radius_xl": _px(radius.xl),
        "space_xxs": _px(spacing.xxs),
        "space_xs": _px(spacing.xs),
        "space_sm": _px(spacing.sm),
        "space_md": _px(spacing.md),
        "space_lg": _px(spacing.lg),
        "space_xl": _px(spacing.xl),
    }


def build_stylesheet(theme: ThemeDefinition) -> str:
    ctx = _build_context(theme)
    return BASE_STYLESHEET.format(**ctx)


def _build_palette(theme: ThemeDefinition) -> QPalette:
    palette = QPalette()
    colors = theme.colors
    window = QColor(colors.background)
    window_text = QColor(colors.text_primary)
    base = QColor(colors.surface)
    alternate = QColor(colors.table_row_alt)
    tool_tip_base = QColor(colors.surface_active)
    tool_tip_text = QColor(colors.text_primary)
    text = QColor(colors.text_primary)
    button = QColor(colors.surface)
    button_text = QColor(colors.text_primary)
    highlight = QColor(colors.accent)
    highlighted_text = QColor(colors.text_on_accent)

    palette.setColor(QPalette.ColorRole.Window, window)
    palette.setColor(QPalette.ColorRole.WindowText, window_text)
    palette.setColor(QPalette.ColorRole.Base, base)
    palette.setColor(QPalette.ColorRole.AlternateBase, alternate)
    palette.setColor(QPalette.ColorRole.ToolTipBase, tool_tip_base)
    palette.setColor(QPalette.ColorRole.ToolTipText, tool_tip_text)
    palette.setColor(QPalette.ColorRole.Text, text)
    palette.setColor(QPalette.ColorRole.Button, button)
    palette.setColor(QPalette.ColorRole.ButtonText, button_text)
    palette.setColor(QPalette.ColorRole.Highlight, highlight)
    palette.setColor(QPalette.ColorRole.HighlightedText, highlighted_text)

    if theme.is_dark:
        palette.setColor(QPalette.ColorRole.Light, window.lighter(110))
        palette.setColor(QPalette.ColorRole.Midlight, window.lighter(105))
        palette.setColor(QPalette.ColorRole.Mid, window.darker(150))
        palette.setColor(QPalette.ColorRole.Dark, window.darker(200))
        palette.setColor(QPalette.ColorRole.Shadow, window.darker(250))
    else:
        palette.setColor(QPalette.ColorRole.Light, window.lighter(150))
        palette.setColor(QPalette.ColorRole.Midlight, window.lighter(125))
        palette.setColor(QPalette.ColorRole.Mid, window.darker(110))
        palette.setColor(QPalette.ColorRole.Dark, window.darker(130))
        palette.setColor(QPalette.ColorRole.Shadow, window.darker(160))
    return palette


class ThemeManager(QObject):
    theme_changed = Signal(object)
    _instances: ClassVar["WeakSet[ThemeManager]"] = WeakSet()
    _current_theme_name: ClassVar[ThemeName] = "dark"
    _theme_cycle_seq: ClassVar[int] = 0
    _stylesheet_cache: ClassVar[dict[ThemeName, str]] = {}
    _palette_cache: ClassVar[dict[ThemeName, QPalette]] = {}

    def __init__(self, root: QWidget) -> None:
        super().__init__(root)
        self._root = root
        self._theme_name: ThemeName = ThemeManager._current_theme_name
        ThemeManager._instances.add(self)

    @property
    def theme_name(self) -> ThemeName:
        return self._theme_name

    @property
    def theme(self) -> ThemeDefinition:
        return THEMES[self._theme_name]

    def apply(self, theme_name: ThemeName) -> None:
        enabled = theme_perf_enabled()
        total_started = perf_counter()
        cycle_token = None
        cycle_id: int | None = None
        if enabled:
            ThemeManager._theme_cycle_seq += 1
            cycle_id = ThemeManager._theme_cycle_seq
            cycle_token = theme_perf_set_cycle(cycle_id)
            theme_perf_mark("theme_manager.apply.begin", 0.0, theme=theme_name)

        theme = THEMES[theme_name]
        updates_enabled = self._root.updatesEnabled()
        if updates_enabled:
            self._root.setUpdatesEnabled(False)
        try:
            styles_started = perf_counter()
            stylesheet = ThemeManager._stylesheet_cache.get(theme_name)
            if stylesheet is None:
                stylesheet = build_stylesheet(theme)
                ThemeManager._stylesheet_cache[theme_name] = stylesheet
            self._root.setStyleSheet(stylesheet)
            app_perf_mark(
                "desktop.theme.manager.apply.stylesheet",
                (perf_counter() - styles_started) * 1000.0,
                theme=theme_name,
            )
            if enabled:
                theme_perf_mark(
                    "theme_manager.apply.stylesheet", (perf_counter() - styles_started) * 1000.0
                )

            palette_started = perf_counter()
            cached_palette = ThemeManager._palette_cache.get(theme_name)
            if cached_palette is None:
                cached_palette = _build_palette(theme)
                ThemeManager._palette_cache[theme_name] = cached_palette
            palette = QPalette(cached_palette)
            self._root.setPalette(palette)
            app = QApplication.instance()
            if isinstance(app, QApplication):
                app.setPalette(palette)
                font_family = _resolve_font_family(theme.typography.font_family)
                current_font = app.font()
                font_changed = False
                if current_font.family() != font_family:
                    current_font.setFamily(font_family)
                    font_changed = True
                if current_font.pointSize() != theme.typography.base:
                    current_font.setPointSize(theme.typography.base)
                    font_changed = True
                weight = QFont.Weight(theme.typography.weight_regular)
                if current_font.weight() != weight:
                    current_font.setWeight(weight)
                    font_changed = True
                if font_changed:
                    app.setFont(current_font)
            app_perf_mark(
                "desktop.theme.manager.apply.palette",
                (perf_counter() - palette_started) * 1000.0,
                theme=theme_name,
            )
            if enabled:
                theme_perf_mark(
                    "theme_manager.apply.palette", (perf_counter() - palette_started) * 1000.0
                )

            broadcast_started = perf_counter()
            ThemeManager._current_theme_name = theme_name
            self._theme_name = theme_name
            self._broadcast_theme_change(theme)
            app_perf_mark(
                "desktop.theme.manager.apply.broadcast",
                (perf_counter() - broadcast_started) * 1000.0,
                theme=theme_name,
                managers=len(ThemeManager._instances),
            )
            if enabled:
                theme_perf_mark(
                    "theme_manager.apply.broadcast",
                    (perf_counter() - broadcast_started) * 1000.0,
                    managers=len(ThemeManager._instances),
                )
        finally:
            if updates_enabled:
                self._root.setUpdatesEnabled(True)
                self._root.update()
        app_perf_mark(
            "desktop.theme.manager.apply.total",
            (perf_counter() - total_started) * 1000.0,
            theme=theme_name,
        )
        if enabled:
            theme_perf_mark(
                "theme_manager.apply.total",
                (perf_counter() - total_started) * 1000.0,
                theme=theme_name,
            )
            if cycle_token is not None:
                theme_perf_reset_cycle(cycle_token)

    @classmethod
    def _broadcast_theme_change(cls, theme: ThemeDefinition) -> None:
        stale: list[ThemeManager] = []
        buckets: dict[str, dict[str, float | int]] = {}
        for manager in list(cls._instances):
            try:
                started = perf_counter()
                manager._theme_name = theme.name
                manager.theme_changed.emit(theme)
                elapsed_ms = (perf_counter() - started) * 1000.0
                root = getattr(manager, "_root", None)
                bucket = (
                    f"{root.__class__.__module__}.{root.__class__.__name__}"
                    if root is not None
                    else "unknown"
                )
                stats = buckets.setdefault(
                    bucket,
                    {"count": 0, "total_ms": 0.0, "max_ms": 0.0},
                )
                stats["count"] = int(stats["count"]) + 1
                stats["total_ms"] = float(stats["total_ms"]) + elapsed_ms
                stats["max_ms"] = max(float(stats["max_ms"]), elapsed_ms)
                if elapsed_ms >= _SLOW_BROADCAST_HANDLER_MS:
                    object_name = "unnamed"
                    if root is not None:
                        try:
                            object_name = root.objectName() or "unnamed"
                        except Exception:
                            object_name = "unnamed"
                    app_perf_mark(
                        "desktop.theme.manager.broadcast.handler",
                        elapsed_ms,
                        theme=theme.name,
                        root_type=bucket,
                        object_name=object_name,
                    )
            except RuntimeError:
                stale.append(manager)
        for manager in stale:
            try:
                cls._instances.remove(manager)
            except ValueError:
                continue
        for bucket, stats in sorted(
            buckets.items(),
            key=lambda item: float(item[1]["total_ms"]),
            reverse=True,
        )[:8]:
            total_ms = float(stats["total_ms"])
            count = int(stats["count"])
            app_perf_mark(
                "desktop.theme.manager.broadcast.group",
                total_ms,
                theme=theme.name,
                root_type=bucket,
                count=count,
                avg_ms=f"{(total_ms / count):.2f}",
                max_ms=f"{float(stats['max_ms']):.2f}",
            )


DARK_THEME = ThemeDefinition(
    name="dark",
    is_dark=True,
    colors=ColorPalette(
        background="#1D242B",
        surface="#2A343D",
        surface_alt="#323D47",
        surface_hover="#3A4651",
        surface_active="#37424C",
        border_subtle="#415159",
        border_strong="#51616A",
        accent="#48CAE4",
        accent_hover="#63DBF1",
        accent_pressed="#2CB1CC",
        accent_soft="rgba(72, 202, 228, 0.18)",
        text_primary="#F8FAFC",
        text_secondary="#CBD5E1",
        text_muted="#94A3B8",
        text_on_accent="#0F172A",
        success="#22C55E",
        warning="#F59E0B",
        danger="#F87171",
        info="#38BDF8",
        badge_muted_bg="rgba(65, 81, 89, 0.45)",
        badge_muted_text="#E2E8F0",
        badge_success_bg="rgba(34, 197, 94, 0.20)",
        badge_success_text="#34D399",
        badge_warning_bg="rgba(245, 158, 11, 0.20)",
        badge_warning_text="#FBBF24",
        badge_danger_bg="rgba(248, 113, 113, 0.20)",
        badge_danger_text="#FCA5A5",
        table_header_bg="#37424C",
        table_row_alt="#263039",
        divider="rgba(148, 163, 184, 0.22)",
        focus_outline="#48CAE4",
        disabled_bg="rgba(38, 50, 56, 0.6)",
        disabled_text="rgba(148, 163, 184, 0.45)",
        backdrop="rgba(15, 23, 42, 0.55)",
    ),
    typography=TypographyScale(
        font_family="Inter, 'Segoe UI', Roboto, 'Helvetica Neue', Arial",
        base=12,
        heading=16,
        weight_regular=400,
        weight_medium=500,
        weight_semibold=600,
    ),
    radius=RadiusScale(xs=4, sm=6, md=10, lg=14, xl=18),
    spacing=SpacingScale(xxs=2, xs=4, sm=8, md=12, lg=16, xl=24),
)


LIGHT_THEME = ThemeDefinition(
    name="light",
    is_dark=False,
    colors=ColorPalette(
        background="#F8FAFC",
        surface="#FFFFFF",
        surface_alt="#F1F5F9",
        surface_hover="#E2E8F0",
        surface_active="#E2E8F0",
        border_subtle="#CBD5E1",
        border_strong="#94A3B8",
        accent="#0EA5E9",
        accent_hover="#38BDF8",
        accent_pressed="#0284C7",
        accent_soft="rgba(14, 165, 233, 0.12)",
        text_primary="#0F172A",
        text_secondary="#1F2937",
        text_muted="#475569",
        text_on_accent="#F8FAFC",
        success="#15803D",
        warning="#C2410C",
        danger="#B91C1C",
        info="#0369A1",
        badge_muted_bg="rgba(226, 232, 240, 0.7)",
        badge_muted_text="#475569",
        badge_success_bg="rgba(22, 163, 74, 0.12)",
        badge_success_text="#166534",
        badge_warning_bg="rgba(234, 179, 8, 0.16)",
        badge_warning_text="#92400E",
        badge_danger_bg="rgba(248, 113, 113, 0.18)",
        badge_danger_text="#991B1B",
        table_header_bg="#E2E8F0",
        table_row_alt="#F8FAFC",
        divider="rgba(148, 163, 184, 0.30)",
        focus_outline="#0EA5E9",
        disabled_bg="rgba(226, 232, 240, 0.8)",
        disabled_text="rgba(100, 116, 139, 0.60)",
        backdrop="rgba(15, 23, 42, 0.30)",
    ),
    typography=TypographyScale(
        font_family="Inter, 'Segoe UI', Roboto, 'Helvetica Neue', Arial",
        base=12,
        heading=16,
        weight_regular=400,
        weight_medium=500,
        weight_semibold=600,
    ),
    radius=RadiusScale(xs=4, sm=6, md=10, lg=14, xl=18),
    spacing=SpacingScale(xxs=2, xs=4, sm=8, md=12, lg=16, xl=24),
)


THEMES: Dict[ThemeName, ThemeDefinition] = {
    "dark": DARK_THEME,
    "light": LIGHT_THEME,
}


BASE_STYLESHEET = """
QWidget#Form,
QWidget#Perfil,
QWidget#Vencimientos,
QWidget#Supply,
QWidget#Activos,
QWidget#Residuos {{
    background-color: {background};
    color: {text_primary};
}}

QLabel {{
    background-color: transparent;
}}

QLabel#heading {{
    font-size: {font_heading}px;
    font-weight: {weight_semibold};
    color: {text_primary};
}}

QFrame[role="surface"], QWidget[role="surface"] {{
    background-color: {surface};
    border-radius: {radius_lg};
    border: 1px solid {border_subtle};
}}

QFrame#sectionCard {{
    background: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 {card_top},
        stop:0.55 {card_mid},
        stop:1 {card_bottom}
    );
    border-radius: {radius_lg};
    border: 1px solid {card_border};
}}

QFrame#sectionCard > QWidget {{
    background: transparent;
}}

QWidget#sectionCardBody {{
    background: transparent;
}}

QFrame[variant="profileHero"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {surface_hover}, stop:1 {surface_alt});
    border-radius: {radius_lg};
    border: 1px solid {border_subtle};
}}

QFrame[variant="profileInfo"] {{
    background-color: {surface};
    border-radius: {radius_lg};
    border: 1px solid {border_subtle};
}}

QLabel[variant="profileAvatar"] {{
    background-color: {badge_muted_bg};
    color: {text_primary};
    border-radius: 999px;
    min-width: 48px;
    min-height: 48px;
    max-width: 56px;
    max-height: 56px;
    font-weight: {weight_semibold};
    font-size: {font_heading}px;
    qproperty-alignment: 'AlignCenter';
}}

QLabel[variant="profileCompany"] {{
    color: {text_muted};
    font-weight: {weight_medium};
}}

QLabel[variant="profileGreeting"] {{
    color: {text_primary};
    font-weight: {weight_semibold};
    font-size: {font_heading}px;
}}

QLabel[variant="profileInfoTitle"] {{
    color: {text_muted};
    font-weight: {weight_medium};
    letter-spacing: 0.08em;
}}

QLabel[variant="profileInfoValue"] {{
    color: {text_primary};
    font-weight: {weight_medium};
    font-size: {font_base}px;
}}

QLabel#subtitle {{
    color: {text_muted};
    font-size: {font_base}px;
    font-weight: {weight_regular};
}}

QFrame[role="surfaceAlt"], QWidget[role="surfaceAlt"] {{
    background-color: {surface_alt};
}}

QTabWidget::pane {{
    border: none;
    background: {background};
}}

QTabBar::tab {{
    background: {surface};
    color: {text_muted};
    padding: {space_sm} {space_lg};
    border-top-left-radius: {radius_md};
    border-top-right-radius: {radius_md};
    border: 1px solid transparent;
    margin-right: {space_xs};
    font-weight: {weight_medium};
}}

QTabBar::tab:selected {{
    background: {surface_active};
    color: {text_primary};
    border-color: {border_subtle};
}}

QTabBar::tab:hover {{
    background: {surface_hover};
    color: {text_primary};
}}

QPushButton {{
    background-color: {accent};
    color: {text_on_accent};
    border-radius: {radius_md};
    padding: {space_xs} {space_lg};
    border: 1px solid {accent};
    font-weight: {weight_medium};
}}

QPushButton:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}

QPushButton:pressed {{
    background-color: {accent_pressed};
    border-color: {accent_pressed};
}}

QPushButton:disabled {{
    background-color: {disabled_bg};
    color: {disabled_text};
    border: 1px solid {disabled_bg};
}}

QPushButton#toolbarExportButton {{
    background: transparent;
    color: {text_primary};
    border-radius: {radius_md};
    border: 1px solid {border_subtle};
    padding: {space_xs} {space_lg};
    font-weight: {weight_medium};
}}

QPushButton#toolbarExportButton:hover {{
    background-color: {accent_soft};
    color: {accent_pressed};
    border-color: {accent_pressed};
}}

QPushButton#toolbarExportButton:pressed {{
    background-color: {accent_pressed};
    color: {text_on_accent};
    border-color: {accent_pressed};
}}

QPushButton#toolbarExportButton:disabled {{
    background: transparent;
    color: {disabled_text};
    border-color: {disabled_bg};
}}

QPushButton[variant="ghost"] {{
    background: transparent;
    color: {text_primary};
    border-radius: {radius_md};
    border: 1px solid {border_subtle};
    padding: {space_xs} {space_md};
}}

QPushButton[variant="ghost"]:hover {{
    background-color: {surface_hover};
    border-color: {border_strong};
}}

QPushButton[variant="ghost"]:pressed {{
    background-color: {surface_active};
}}

QPushButton[variant="tab"] {{
    background-color: transparent;
    color: {text_muted};
    border-radius: {radius_md};
    border: 1px solid transparent;
    padding: {space_xs} {space_md};
    font-weight: {weight_medium};
}}

QPushButton[variant="tab"]:hover {{
    color: {text_primary};
    background-color: {surface_hover};
    border-color: transparent;
}}

QPushButton[variant="tab"]:checked {{
    color: {text_primary};
    background-color: {surface_active};
    border-color: {border_subtle};
}}

QPushButton#appButton {{
    border-radius: {radius_md};
    padding: 8px 16px;
    font-weight: {weight_medium};
}}

QPushButton#appButton[variant="primary"] {{
    background-color: {accent};
    color: {text_on_accent};
    border: 1px solid {accent_border};
}}

QPushButton#appButton[variant="primary"]:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}

QPushButton#appButton[variant="primary"]:pressed {{
    background-color: {accent_pressed};
    border-color: {accent_pressed};
}}

QPushButton#appButton[variant="primary"]:disabled {{
    background-color: {surface_active};
    color: {disabled_text};
    border-color: {border_subtle};
}}

QPushButton#appButton[variant="secondary"] {{
    background: transparent;
    color: {text_primary};
    border: 1px solid {border_subtle};
}}

QPushButton#appButton[variant="secondary"]:hover {{
    background: {accent_soft};
    color: {accent_pressed};
}}

QPushButton#appButton[variant="secondary"]:disabled {{
    background: {surface_active};
    border-color: {border_subtle};
    color: {disabled_text};
}}

QPushButton#appButton[variant="tertiary"] {{
    background: transparent;
    color: {text_secondary};
    border: none;
    border-radius: {radius_sm};
    padding: 6px 12px;
}}

QPushButton#appButton[variant="tertiary"]:hover {{
    background: {accent_soft};
    color: {text_primary};
}}

QPushButton#appButton[variant="tertiary"]:pressed {{
    background: {accent_hover};
    color: {text_on_accent};
}}

QPushButton#appButton[variant="tertiary"]:disabled {{
    background: transparent;
    color: {disabled_text};
}}

QPushButton#appButton[variant="compact"] {{
    background: transparent;
    color: {text_primary};
    border: 1px solid {border_subtle};
    border-radius: {radius_sm};
    padding: {space_xs} {space_md};
    font-weight: {weight_medium};
}}

QPushButton#appButton[variant="compact"]:hover {{
    background: {accent_soft};
    color: {accent_pressed};
}}

QPushButton#appButton[variant="compact"]:disabled {{
    border-color: {border_subtle};
    color: {disabled_text};
}}

QPushButton#appButton[variant="compact_active"] {{
    background-color: {accent};
    color: {text_on_accent};
    border: 1px solid {accent_border};
    border-radius: {radius_sm};
    padding: {space_xs} {space_md};
    font-weight: {weight_medium};
}}

QPushButton#appButton[variant="compact_active"]:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}

QToolButton {{
    background-color: transparent;
    color: {text_secondary};
    border: none;
    padding: {space_xs} {space_sm};
}}

QToolButton:hover {{
    color: {text_primary};
    background-color: {surface_hover};
    border-radius: {radius_sm};
}}

QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {surface};
    color: {text_primary};
    border: 1px solid {border_subtle};
    border-radius: {radius_sm};
    padding: {space_xs} {space_sm};
    selection-background-color: {accent_soft};
    selection-color: {text_primary};
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {focus_outline};
    outline: none;
}}

QLineEdit#floatingLine {{
    background-color: {surface};
    padding-top: 5px;
    border: 1px solid {border_subtle};
    border-radius: 6px;
}}

QLineEdit#floatingLine:focus {{
    border: 1px solid {accent};
}}

QComboBox {{
    background-color: {surface};
    color: {text_primary};
    border: 1px solid {border_subtle};
    border-radius: {radius_sm};
    padding: {space_xs} {space_md};
}}

QComboBox:hover {{
    border-color: {border_strong};
}}

QComboBox:focus {{
    border-color: {focus_outline};
}}

QComboBox::drop-down {{
    border: none;
}}

QHeaderView::section {{
    background-color: {table_header_bg};
    color: {text_secondary};
    border: none;
    padding: {space_xs} {space_sm};
    font-weight: {weight_medium};
}}

QTableView {{
    background-color: {surface};
    alternate-background-color: {table_row_alt};
    border: 1px solid {border_subtle};
    border-radius: {radius_md};
    gridline-color: {border_subtle};
    selection-background-color: {table_selection_bg};
    selection-color: {table_selection_text};
}}

QTableView::item:selected {{
    background: {table_selection_bg};
    color: {table_selection_text};
}}

QTableView::item:selected:hover {{
    background: {table_selection_hover_bg};
    color: {table_selection_text};
}}

QTableView::item:focus {{
    outline: none;
    border: none;
}}

QTableView::item:selected:focus {{
    outline: none;
    border: none;
}}

QTableView::item:hover {{
    background: {surface_hover};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 12px;
    margin: {space_xs} 0;
}}

QScrollBar::handle:vertical {{
    background: {surface_hover};
    min-height: 40px;
    border-radius: {radius_sm};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 12px;
    margin: 0 {space_xs};
}}

QScrollBar::handle:horizontal {{
    background: {surface_hover};
    min-width: 40px;
    border-radius: {radius_sm};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}

QToolTip {{
    background-color: {surface_active};
    color: {text_primary};
    border: 1px solid {border_subtle};
    padding: {space_xs} {space_sm};
    border-radius: {radius_sm};
}}

QStatusBar {{
    background: {surface};
    border-top: 1px solid {border_subtle};
}}

QGroupBox {{
    border: 1px solid {border_subtle};
    border-radius: {radius_md};
    margin-top: {space_md};
    padding: {space_sm};
}}

QGroupBox:title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 {space_sm};
    background-color: {surface};
    color: {text_secondary};
    font-weight: {weight_medium};
}}

Badge[type="muted"] {{
    background-color: {badge_muted_bg};
    color: {badge_muted_text};
}}

Badge[type="success"] {{
    background-color: {badge_success_bg};
    color: {badge_success_text};
}}

Badge[type="warning"] {{
    background-color: {badge_warning_bg};
    color: {badge_warning_text};
}}

Badge[type="danger"] {{
    background-color: {badge_danger_bg};
    color: {badge_danger_text};
}}
"""
