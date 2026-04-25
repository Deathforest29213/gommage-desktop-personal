import asyncio
import logging
import math
import re
import time
from collections.abc import Mapping as MappingABC
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Mapping, Optional, Sequence, cast

import qasync
from PySide6.QtCore import (
    QAbstractItemModel,
    QAbstractTableModel,
    QByteArray,
    QEasingCurve,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QIcon,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTableView,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from data_platform.data_access.factory import get_supply_repository
from data_platform.keys.supply import SupplyKey
from data_platform.queries.supply import (
    use_create_product_mutation,
    use_get_product_query,
    use_list_families_query,
    use_product_list_page_query,
    use_update_product_mutation,
)
from data_platform.types.data_models import (
    SupplyFamilyData,
    SupplyProductData,
    SupplyProductListPageData,
)
from data_platform.types.supply import (
    SupplyProductCreateRequest,
    SupplyProductResponse,
    SupplyProductUpdateRequest,
)
from gui.components.molecule.section_card import SectionCard
from gui.components.particle import Button, FloatingLabelLineEdit, LoadingButton
from gui.components.particle.badge import Badge, BadgeType
from gui.components.system.qml_supply_drawer import SupplyQmlDrawerExperiment
from gui.data_models import InventoryItemData, SupplyProductListItemData
from gui.inventory_alerts import (
    ALERT_CRITICAL,
    ALERT_EXPIRATION_RISK,
    ALERT_EXPIRING,
    ALERT_NONE,
    ALERT_STOCKOUT_RISK,
    summarize_supply_alerts,
)
from gui.search_perf import SearchPerfTracker
from gui.style.depth_utils import adjust_lightness, apply_shadow
from gui.style.perf import span as theme_perf_span
from gui.style.theme import THEMES, ThemeDefinition, ThemeName
from gui.utils import (
    build_colored_svg_icon,
    clear_layout,
    get_resource,
    install_focus_frame_item_delegate,
    show_snack_label,
    update_focus_frame_item_delegate_theme,
)
from perf import is_enabled as app_perf_is_enabled
from perf import mark as app_perf_mark
from perf import span as app_perf_span
from pyside_query.adapters import NotModified, ServiceHTTP
from pyside_query.etags import etag_store, reset_etag_key_id, set_etag_key_id
from utils import QtSignal

if TYPE_CHECKING:
    from auth.access_policy import AccessPolicy
    from gui.app import MainWidget
    from gui.components.atom import CalendarInput
    from gui.components.molecule.pagination_widget import PaginationWidget
    from pyside_query import Query

log = logging.getLogger(__name__)


def _build_supply_empty_state_icon(
    color: str,
    size: QSize,
    *,
    device_pixel_ratio: float = 1.0,
    dark_mode: bool = False,
) -> QIcon | None:
    if not dark_mode:
        return build_colored_svg_icon(
            "assets/icons/help-outline.svg",
            color,
            size,
            device_pixel_ratio=device_pixel_ratio,
        )
    icon_path = get_resource("assets/icons/help-outline.svg")
    try:
        with open(icon_path, "r", encoding="utf-8") as svg_file:
            svg_text = svg_file.read()
    except OSError:
        return None
    tinted = svg_text.replace("currentColor", color)
    tinted = re.sub(r"<circle(?![^>]*\bfill=)", f'<circle fill="{color}" ', tinted, count=1)
    renderer = QSvgRenderer(QByteArray(tinted.encode("utf-8")))
    if not renderer.isValid():
        return None
    width = max(1, size.width())
    height = max(1, size.height())
    dpr = max(1.0, float(device_pixel_ratio))
    pixmap = QPixmap(int(round(width * dpr)), int(round(height * dpr)))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0.0, 0.0, float(width), float(height)))
    painter.end()
    return QIcon(pixmap)


def _next_header_sort_order(
    clicked_section: int,
    current_section: int,
    current_order: Qt.SortOrder,
) -> tuple[int, Qt.SortOrder]:
    if clicked_section == current_section:
        next_order = (
            Qt.SortOrder.DescendingOrder
            if current_order == Qt.SortOrder.AscendingOrder
            else Qt.SortOrder.AscendingOrder
        )
        return clicked_section, next_order
    return clicked_section, Qt.SortOrder.AscendingOrder


@dataclass
class SupplyRow:
    product_id: Optional[int]
    name: str
    family_id: Optional[str]
    family_name: str
    sku: str
    critical_qty: Optional[int]
    barcode: Optional[str]
    state_labels: list[str]


@dataclass(slots=True)
class SupplyAttributeField:
    key: str
    label: str
    field_type: str
    required: bool = False
    default: object | None = None
    description: str | None = None


def _field_from_schema_entry(
    key: object,
    config: Mapping[str, object],
    *,
    required: bool,
) -> SupplyAttributeField:
    field_key = str(key)
    label_source = config.get("title") or config.get("label") or config.get("name")
    label = str(label_source) if label_source else field_key.replace("_", " ").title()
    raw_type = config.get("type")
    field_type = str(raw_type).lower() if isinstance(raw_type, str) else "string"
    default = config.get("default")
    description_obj = config.get("description")
    description = str(description_obj) if description_obj is not None else None
    return SupplyAttributeField(
        key=field_key,
        label=label,
        field_type=field_type,
        required=required,
        default=default,
        description=description,
    )


def _parse_supply_attribute_schema(
    schema: Mapping[str, object] | Sequence[object] | None,
) -> list[SupplyAttributeField]:
    if schema is None:
        return []
    fields: list[SupplyAttributeField] = []

    if isinstance(schema, Mapping):
        properties = schema.get("properties")
        required_raw = schema.get("required")
        required_keys: set[str] = set()
        if isinstance(required_raw, Sequence):
            required_keys = {str(item) for item in required_raw if isinstance(item, (str, int))}
        if isinstance(properties, Mapping):
            for key, value in properties.items():
                if isinstance(value, Mapping):
                    required = str(key) in required_keys
                    fields.append(_field_from_schema_entry(key, value, required=required))
        if not fields:
            fields_data = schema.get("fields")
            if isinstance(fields_data, Sequence):
                for entry in fields_data:
                    if isinstance(entry, Mapping):
                        name = entry.get("name") or entry.get("id") or entry.get("key")
                        if isinstance(name, (str, int)):
                            required = bool(entry.get("required", False))
                            fields.append(_field_from_schema_entry(name, entry, required=required))
        if not fields:
            for key, value in schema.items():
                if isinstance(value, Mapping):
                    required = bool(value.get("required", False))
                    fields.append(_field_from_schema_entry(key, value, required=required))
    elif isinstance(schema, Sequence):
        for entry in schema:
            if isinstance(entry, Mapping):
                name = entry.get("name") or entry.get("id") or entry.get("key")
                if isinstance(name, (str, int)):
                    required = bool(entry.get("required", False))
                    fields.append(_field_from_schema_entry(name, entry, required=required))
    return fields


def _coerce_attribute_schema(
    raw: object | None,
) -> Mapping[str, object] | Sequence[object] | None:
    if isinstance(raw, MappingABC):
        return cast(Mapping[str, object], raw)
    if isinstance(raw, Mapping):
        return cast(Mapping[str, object], raw)
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes, bytearray)):
        return cast(Sequence[object], raw)
    return None


class _SupplyOverlayBackdrop(QWidget):
    clicked = cast(QtSignal, Signal())

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("supplyOverlayBackdrop")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._max_alpha = 92
        self._set_overlay_opacity(0.0)
        self.hide()

    def _set_overlay_opacity(self, opacity: float) -> None:
        alpha = max(0, min(int(round(self._max_alpha * opacity)), self._max_alpha))
        self.setStyleSheet(f"#supplyOverlayBackdrop {{background-color: rgba(0, 0, 0, {alpha});}}")

    def paintEvent(self, event: QPaintEvent) -> None:
        drawer = self._find_drawer()
        started = (
            time.perf_counter() if drawer is not None and drawer.is_perf_sampling_active() else None
        )
        super().paintEvent(event)
        if drawer is not None and started is not None:
            drawer.record_paint_metric("backdrop", (time.perf_counter() - started) * 1000.0)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.clicked.emit()
        event.accept()

    def _find_drawer(self) -> "_SupplyOverlayDrawer | None":
        parent = self.parentWidget()
        if parent is None:
            return None
        drawer = parent.findChild(_SupplyOverlayDrawer)
        if drawer is None and isinstance(parent.window(), QWidget):
            drawer = parent.window().findChild(_SupplyOverlayDrawer)
        return drawer if isinstance(drawer, _SupplyOverlayDrawer) else None


class _SupplyOverlaySectionCard(SectionCard):
    def __init__(
        self,
        title: str,
        subtitle: str | None,
        drawer: "_SupplyOverlayDrawer",
        metric_source: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(title, subtitle, parent)
        self._drawer = drawer
        self._metric_source = metric_source

    def paintEvent(self, event: QPaintEvent) -> None:
        started = time.perf_counter() if self._drawer.is_perf_sampling_active() else None
        super().paintEvent(event)
        if started is not None:
            self._drawer.record_paint_metric(
                self._metric_source, (time.perf_counter() - started) * 1000.0
            )


class _SupplyFamilyCombo(QComboBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        view = QListView(self)
        view.setMouseTracking(True)
        self.setView(view)
        self.view().entered.connect(self._show_popup_tooltip)

        self.setMouseTracking(True)
        self.installEventFilter(self)
        self._theme_popup_bg = ""
        self._theme_input_border = ""
        self._theme_text_primary = ""
        self._theme_text_secondary = ""
        self._theme_accent = ""
        self._theme_accent_soft = ""
        self._theme_chevron_icon = ""

    @staticmethod
    def _rgba_from_hex(color: str, alpha: float) -> str:
        qcolor = QColor(color)
        if not qcolor.isValid():
            return color
        alpha_value = max(0.0, min(1.0, alpha))
        return f"rgba({qcolor.red()}, {qcolor.green()}, {qcolor.blue()}, {alpha_value:.3f})"

    @staticmethod
    def _soft_color_from_hex(color: str, alpha: float) -> QColor:
        qcolor = QColor(color)
        if not qcolor.isValid():
            return QColor(color)
        qcolor.setAlphaF(max(0.0, min(1.0, alpha)))
        return qcolor

    def set_theme_colors(
        self,
        input_bg: str,
        input_border: str,
        accent: str,
        *,
        popup_bg: str,
        text_primary: str,
        text_secondary: str,
        accent_soft: str,
        chevron_icon: str | None = None,
    ) -> None:
        self._theme_popup_bg = QColor(input_bg).name() if QColor(input_bg).isValid() else input_bg
        self._theme_input_border = QColor(input_border).name()
        self._theme_text_primary = QColor(text_primary).name()
        self._theme_text_secondary = QColor(text_secondary).name()
        self._theme_accent = QColor(accent).name()
        self._theme_accent_soft = accent_soft
        if popup_bg and popup_bg != "transparent":
            popup_color = QColor(popup_bg)
            if popup_color.isValid():
                self._theme_popup_bg = popup_color.name()
        if chevron_icon:
            self._theme_chevron_icon = chevron_icon.replace("\\", "/")
        self._apply_theme_colors()

    def _apply_theme_colors(self) -> None:
        if not self._theme_popup_bg:
            return

        popup_bg = self._theme_popup_bg
        popup_border = self._theme_input_border or popup_bg
        popup_text = self._theme_text_primary or popup_border
        popup_placeholder = self._theme_text_secondary or popup_text
        popup_selected_bg = self._theme_accent_soft or self._rgba_from_hex(self._theme_accent, 0.18)
        popup_hover_bg = self._rgba_from_hex(self._theme_accent, 0.10)
        popup_selected_text = popup_text
        chevron_icon = self._theme_chevron_icon or get_resource(
            "assets/icons/chevron_down_dark.svg"
        ).replace("\\", "/")

        self.setStyleSheet(
            f"""
            QComboBox {{
                background-color: {popup_bg};
                color: {popup_text};
                border: 1px solid {popup_border};
                border-radius: 6px;
                padding: 8px 12px;
            }}

            QComboBox:focus {{
                border: 1px solid {self._theme_accent};
            }}

            QComboBox::drop-down {{
                border: none;
                background: transparent;
                width: 24px;
            }}

            QComboBox::down-arrow {{
                image: url({chevron_icon});
                width: 12px;
                height: 8px;
                margin-top: 2px;
            }}

            QComboBox QAbstractItemView {{
                background: {popup_bg};
                color: {popup_text};
                border: 1px solid {popup_border};
                selection-background-color: {popup_selected_bg};
                selection-color: {popup_selected_text};
                outline: 0;
            }}

            QComboBox QAbstractItemView::item {{
                padding: 6px 10px;
            }}

            QComboBox QAbstractItemView::item:hover {{
                background: {popup_hover_bg};
                color: {popup_text};
            }}

            QComboBox QAbstractItemView::item:selected {{
                background: {popup_selected_bg};
                color: {popup_selected_text};
            }}
            """
        )

        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(popup_bg))
        palette.setColor(QPalette.ColorRole.Button, QColor(popup_bg))
        palette.setColor(QPalette.ColorRole.Window, QColor(popup_bg))
        palette.setColor(QPalette.ColorRole.Text, QColor(popup_text))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(popup_text))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(popup_text))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(popup_placeholder))
        palette.setColor(
            QPalette.ColorRole.Highlight,
            self._soft_color_from_hex(self._theme_accent, 0.18),
        )
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(popup_selected_text))
        self.setPalette(palette)

        view = self.view()
        if isinstance(view, QListView):
            view.setStyleSheet(
                f"""
                QListView {{
                    background: {popup_bg};
                    color: {popup_text};
                    border: 1px solid {popup_border};
                    selection-background-color: {popup_selected_bg};
                    selection-color: {popup_selected_text};
                    outline: 0;
                }}

                QListView::item {{
                    padding: 6px 10px;
                }}

                QListView::item:hover {{
                    background: {popup_hover_bg};
                    color: {popup_text};
                }}

                QListView::item:selected {{
                    background: {popup_selected_bg};
                    color: {popup_selected_text};
                }}
                """
            )
            view_palette = view.palette()
            view_palette.setColor(QPalette.ColorRole.Base, QColor(popup_bg))
            view_palette.setColor(QPalette.ColorRole.Window, QColor(popup_bg))
            view_palette.setColor(QPalette.ColorRole.Text, QColor(popup_text))
            view_palette.setColor(QPalette.ColorRole.WindowText, QColor(popup_text))
            view_palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(popup_placeholder))
            view_palette.setColor(
                QPalette.ColorRole.Highlight,
                self._soft_color_from_hex(self._theme_accent, 0.18),
            )
            view_palette.setColor(QPalette.ColorRole.HighlightedText, QColor(popup_selected_text))
            view.setPalette(view_palette)
            view.viewport().update()
        self.update()

    def set_item_tooltip(self, index: int, tooltip: str | None) -> None:
        if index < 0:
            return
        model = cast(QAbstractItemModel | None, self.model())
        if model is None:
            return
        model_index = model.index(index, 0)
        if not model_index.isValid():
            return
        model.setData(model_index, tooltip or "", Qt.ItemDataRole.ToolTipRole)

    def _tooltip_for_index(self, index: QModelIndex) -> str:
        if not index.isValid():
            return ""
        data = index.data(Qt.ItemDataRole.ToolTipRole)
        return str(data) if data else ""

    def clear_selection(self) -> None:
        if self.count() > 0:
            self.setCurrentIndex(0)
        else:
            self.setCurrentIndex(-1)
        QToolTip.hideText()

    @Slot(object)  # type: ignore[arg-type]
    def _show_popup_tooltip(self, index: QModelIndex) -> None:
        tip = self._tooltip_for_index(index)
        if tip:
            QToolTip.showText(QCursor.pos(), tip, self.view())

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self:
            if event.type() in (QEvent.Type.HoverMove, QEvent.Type.Enter):
                current = self.currentIndex()
                model = self.model()
                if current >= 0 and model is not None:
                    idx = model.index(current, 0)
                    tip = self._tooltip_for_index(idx)
                    if tip:
                        QToolTip.showText(QCursor.pos(), tip, self)
                    else:
                        QToolTip.hideText()
            elif event.type() == QEvent.Type.Leave:
                QToolTip.hideText()
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.clear_selection()
            event.accept()
            return
        super().keyPressEvent(event)


class _SupplyOverlayDrawer(QWidget):
    def __init__(self, parent: QWidget, width: int = 480) -> None:
        super().__init__(parent)
        self.setObjectName("supplyOverlayDrawer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._base_width = width
        self._target_width = width
        self._min_width = 360
        self._is_open = False
        self._host_widget = parent
        self._host_rect = QRect()
        self.setFixedWidth(width)
        self.setStyleSheet(
            """
            #supplyOverlayDrawer {
                background: transparent;
            }
            """
        )

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._stack = QStackedWidget(self)
        self._stack.setObjectName("supplyOverlayStack")
        self._layout.addWidget(self._stack)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_animation_value_changed)
        self._anim.finished.connect(self._on_animation_finished)

        self._perf_animation_phase: str | None = None
        self._perf_animation_started_at: float | None = None
        self._perf_last_frame_at: float | None = None
        self._perf_frame_count = 0
        self._perf_max_frame_gap_ms = 0.0
        self._perf_jank_frames = 0
        self._perf_layout_requests = 0
        self._perf_child_resize_events = 0
        self._perf_paint_totals_ms: dict[str, float] = {}
        self._perf_paint_counts: dict[str, int] = {}
        self._perf_paint_max_ms: dict[str, float] = {}
        self._perf_host_paints = 0
        self._perf_window_paints = 0
        self._perf_tick_count = 0
        self._perf_tick_jank = 0
        self._perf_tick_max_gap_ms = 0.0
        self._perf_tick_last_at: float | None = None

        self._perf_tick_timer = QTimer(self)
        self._perf_tick_timer.setInterval(16)
        self._perf_tick_timer.timeout.connect(self._on_perf_tick)
        self._pending_widget: QWidget | None = None

        parent.installEventFilter(self)

        self.hide()

    def add_widget(self, widget: QWidget) -> None:
        self._stack.addWidget(widget)
        widget.installEventFilter(self)
        if self._stack.currentWidget() is None:
            self._stack.setCurrentWidget(widget)
            self._pending_widget = widget

    def set_current_widget(self, widget: QWidget) -> None:
        if self._stack.indexOf(widget) >= 0:
            self._pending_widget = widget
            self._apply_pending_widget(force=True)

    def _apply_pending_widget(self, *, force: bool = False) -> None:
        widget = self._pending_widget
        if not isinstance(widget, QWidget):
            return
        if self._stack.indexOf(widget) < 0:
            return
        if not force and self._stack.currentWidget() is widget:
            return
        self._stack.setUpdatesEnabled(False)
        widget.setUpdatesEnabled(False)
        self._stack.setCurrentWidget(widget)
        widget.ensurePolished()
        layout = self._stack.layout()
        if layout is not None:
            layout.activate()
        widget.updateGeometry()
        self._stack.updateGeometry()
        widget.setUpdatesEnabled(True)
        self._stack.setUpdatesEnabled(True)
        widget.update()
        self._stack.repaint()

    def set_host_geometry(self, host_rect: QRect) -> None:
        host_width = max(host_rect.width(), 0)
        host_height = max(host_rect.height(), 0)
        self._host_rect = QRect(host_rect)
        target_width = min(self._base_width, host_width)
        if host_width < self._min_width:
            target_width = host_width
        else:
            target_width = max(target_width, self._min_width)
        if target_width <= 0:
            target_width = self._min_width
        self._target_width = int(target_width)
        self.resize(self._target_width, host_height)
        if self._anim.state() != QPropertyAnimation.State.Running:
            self.setGeometry(self._open_rect())

    def is_open(self) -> bool:
        return self._is_open

    def open_drawer(self) -> None:
        if self._is_open:
            return
        self._is_open = True
        self._apply_pending_widget(force=True)
        self.setGeometry(self._open_rect())
        self.show()
        self.raise_()
        self._animate_to(1.0, "open")

    def close_drawer(self) -> None:
        if not self._is_open:
            return
        self._is_open = False
        self._animate_to(0.0, "close")

    @property
    def animation(self) -> QVariantAnimation:
        return self._anim

    def _open_rect(self) -> QRect:
        return QRect(
            self._host_rect.x() + max(self._host_rect.width() - self._target_width, 0),
            self._host_rect.y(),
            self._target_width,
            self._host_rect.height(),
        )

    def _animate_to(self, target_opacity: float, phase: str) -> None:
        self.raise_()
        self._anim.stop()
        self._begin_animation_perf_sample(phase)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(target_opacity)
        self._anim.start()

    def paintEvent(self, event: QPaintEvent) -> None:
        started = time.perf_counter() if self.is_perf_sampling_active() else None
        super().paintEvent(event)
        if started is not None:
            self.record_paint_metric("drawer", (time.perf_counter() - started) * 1000.0)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if app_perf_is_enabled() and self._perf_animation_started_at is not None:
            if watched is self._stack.currentWidget():
                if event.type() == QEvent.Type.LayoutRequest:
                    self._perf_layout_requests += 1
                elif event.type() == QEvent.Type.Resize:
                    self._perf_child_resize_events += 1
            elif watched is self._host_widget and event.type() == QEvent.Type.Paint:
                self._perf_host_paints += 1
        return super().eventFilter(watched, event)

    def _begin_animation_perf_sample(self, phase: str) -> None:
        if not app_perf_is_enabled():
            self._perf_animation_started_at = None
            return
        self._perf_animation_phase = phase
        self._perf_animation_started_at = time.perf_counter()
        self._perf_last_frame_at = None
        self._perf_frame_count = 0
        self._perf_max_frame_gap_ms = 0.0
        self._perf_jank_frames = 0
        self._perf_layout_requests = 0
        self._perf_child_resize_events = 0
        self._perf_paint_totals_ms = {}
        self._perf_paint_counts = {}
        self._perf_paint_max_ms = {}
        self._perf_host_paints = 0
        self._perf_window_paints = 0
        self._perf_tick_count = 0
        self._perf_tick_jank = 0
        self._perf_tick_max_gap_ms = 0.0
        self._perf_tick_last_at = time.perf_counter()
        self._perf_tick_timer.start()

    def is_perf_sampling_active(self) -> bool:
        return app_perf_is_enabled() and self._perf_animation_started_at is not None

    def record_paint_metric(self, source: str, duration_ms: float) -> None:
        if not self.is_perf_sampling_active():
            return
        self._perf_paint_totals_ms[source] = (
            self._perf_paint_totals_ms.get(source, 0.0) + duration_ms
        )
        self._perf_paint_counts[source] = self._perf_paint_counts.get(source, 0) + 1
        self._perf_paint_max_ms[source] = max(
            self._perf_paint_max_ms.get(source, 0.0),
            duration_ms,
        )

    @Slot(object)
    def _on_animation_value_changed(self, value: object) -> None:
        if not app_perf_is_enabled() or self._perf_animation_started_at is None:
            return
        now = time.perf_counter()
        if self._perf_last_frame_at is not None:
            gap_ms = (now - self._perf_last_frame_at) * 1000.0
            self._perf_max_frame_gap_ms = max(self._perf_max_frame_gap_ms, gap_ms)
            if gap_ms > 20.0:
                self._perf_jank_frames += 1
        self._perf_last_frame_at = now
        self._perf_frame_count += 1

    @Slot()
    def _on_animation_finished(self) -> None:
        if not app_perf_is_enabled() or self._perf_animation_started_at is None:
            if not self._is_open:
                self.hide()
            return
        self._perf_tick_timer.stop()
        elapsed_ms = (time.perf_counter() - self._perf_animation_started_at) * 1000.0
        effective_fps = 0.0
        if elapsed_ms > 0 and self._perf_frame_count > 1:
            effective_fps = ((self._perf_frame_count - 1) * 1000.0) / elapsed_ms
        current_widget = self._stack.currentWidget()
        app_perf_mark(
            "desktop.supply.drawer.animation",
            elapsed_ms,
            phase=self._perf_animation_phase or "unknown",
            page=current_widget.objectName() if isinstance(current_widget, QWidget) else "none",
            frames=self._perf_frame_count,
            fps=f"{effective_fps:.1f}",
            max_gap_ms=f"{self._perf_max_frame_gap_ms:.2f}",
            jank_frames=self._perf_jank_frames,
            layout_requests=self._perf_layout_requests,
            child_resizes=self._perf_child_resize_events,
            drawer_width=self.width(),
            host_width=self._host_rect.width(),
            backdrop_paints=self._perf_paint_counts.get("backdrop", 0),
            backdrop_paint_ms=f"{self._perf_paint_totals_ms.get('backdrop', 0.0):.2f}",
            backdrop_paint_max_ms=f"{self._perf_paint_max_ms.get('backdrop', 0.0):.2f}",
            drawer_paints=self._perf_paint_counts.get("drawer", 0),
            drawer_paint_ms=f"{self._perf_paint_totals_ms.get('drawer', 0.0):.2f}",
            drawer_paint_max_ms=f"{self._perf_paint_max_ms.get('drawer', 0.0):.2f}",
            page_paints=self._perf_paint_counts.get("page", 0),
            page_paint_ms=f"{self._perf_paint_totals_ms.get('page', 0.0):.2f}",
            page_paint_max_ms=f"{self._perf_paint_max_ms.get('page', 0.0):.2f}",
            host_paints=self._perf_host_paints,
            window_paints=self._perf_window_paints,
            tick_count=self._perf_tick_count,
            tick_jank=self._perf_tick_jank,
            tick_max_gap_ms=f"{self._perf_tick_max_gap_ms:.2f}",
        )
        self._perf_animation_started_at = None
        if not self._is_open:
            self.hide()

    @Slot()
    def _on_perf_tick(self) -> None:
        if not self.is_perf_sampling_active():
            return
        now = time.perf_counter()
        if self._perf_tick_last_at is not None:
            gap_ms = (now - self._perf_tick_last_at) * 1000.0
            self._perf_tick_max_gap_ms = max(self._perf_tick_max_gap_ms, gap_ms)
            if gap_ms > 20.0:
                self._perf_tick_jank += 1
        self._perf_tick_last_at = now
        self._perf_tick_count += 1


class _SupplyOverlayResizeFilter(QObject):
    def __init__(self, owner: "SupplyTabMixin", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = owner

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Move,
            QEvent.Type.Show,
            QEvent.Type.WindowStateChange,
        ):
            self._owner._update_supply_overlay_geometry()
        elif event.type() == QEvent.Type.Hide:
            if getattr(self._owner, "supply_overlay_drawer", None) is not None:
                self._owner.supply_overlay_drawer.hide()
            if getattr(self._owner, "supply_overlay_backdrop", None) is not None:
                self._owner.supply_overlay_backdrop.hide()
            qml_drawer = getattr(self._owner, "supply_qml_drawer", None)
            if isinstance(qml_drawer, SupplyQmlDrawerExperiment):
                qml_drawer.hide()
        return False


class _SupplyTableResizeFilter(QObject):
    def __init__(self, owner: "SupplyTabMixin", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = owner

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            self._owner._on_supply_table_resized()
        return False


class SupplyTableModel(QAbstractTableModel):
    HEADERS = ["Nombre", "Familia", "SKU", "Stock mínimo", "Estado", "Modificar"]
    STATE_COLUMN = 4
    MODIFY_COLUMN = 5

    def __init__(self, rows: List[SupplyRow] | None = None) -> None:
        super().__init__()
        self._rows: List[SupplyRow] = list(rows or [])

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return len(self._rows)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return len(self.HEADERS)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object | None:
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return row.name
            if col == 1:
                return row.family_name
            if col == 2:
                return row.sku
            if col == 3:
                return "Sin mínimo" if row.critical_qty is None else row.critical_qty
            if col == 4:
                return ""
            if col == 5:
                return ""
        if role == Qt.ItemDataRole.ToolTipRole and col == 4:
            return " · ".join(row.state_labels or [ALERT_NONE])
        if role == Qt.ItemDataRole.TextAlignmentRole and col in {2, 3}:
            return Qt.AlignmentFlag.AlignCenter
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object | None:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            try:
                return self.HEADERS[section]
            except IndexError:
                return ""
        return str(section + 1)

    def set_rows(self, rows: List[SupplyRow]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def row_at(self, row: int) -> Optional[SupplyRow]:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None


class SupplyTabMixin:
    if TYPE_CHECKING:
        supply_vertical_layout: QVBoxLayout
        Supply: QWidget
        supply_scan_button: Button
        supply_name_textedit: "FloatingLabelLineEdit"
        supply_category_dropdown: QComboBox
        supply_batch_textedit: "FloatingLabelLineEdit"
        supply_amount_textedit: "FloatingLabelLineEdit"
        supply_critical_textedit: "FloatingLabelLineEdit"
        supply_extra_add_1_textedit: "FloatingLabelLineEdit"
        supply_extra_add_2_textedit: "FloatingLabelLineEdit"
        supply_alcohol_add_1_textedit: "FloatingLabelLineEdit"
        supply_barcode_textedit: "FloatingLabelLineEdit"
        supply_manufacturer_textedit: "FloatingLabelLineEdit"
        supply_attribute_container: QWidget
        supply_attribute_layout: QGridLayout
        supply_calendar_input1: "CalendarInput"
        supply_calendar_input2: "CalendarInput"
        supply_calendar_input3: "CalendarInput"
        supply_indefinite_button: Button
        supply_register_button: Button
        supply_save_button: Button
        supply_filters_row: QWidget
        supply_pagination: "PaginationWidget"
        supply_footer_widget: QWidget
        supply_edit_card: SectionCard
        supply_edit_name_textedit: "FloatingLabelLineEdit"
        supply_edit_manufacturer_textedit: "FloatingLabelLineEdit"
        supply_edit_family_combo: QComboBox
        supply_edit_quantity_textedit: "FloatingLabelLineEdit"
        supply_edit_unit_textedit: "FloatingLabelLineEdit"
        supply_edit_critical_textedit: "FloatingLabelLineEdit"
        supply_edit_attribute_container: QWidget
        supply_edit_attribute_layout: QGridLayout
        supply_edit_save_button: LoadingButton

    def setup_supply_tab_ui(self) -> None:
        layout = cast(QVBoxLayout, getattr(self, "supply_vertical_layout"))
        clear_layout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        content_row = QHBoxLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(16)

        self.supply_list_card = SectionCard(
            "Insumos",
            "Catálogo de productos locales",
            parent=self.Supply,
        )
        self.supply_list_card.setObjectName("supplyListCard")
        self.supply_new_button = LoadingButton(" Nuevo", parent=self.Supply)
        self.supply_new_button.clicked.connect(self._on_supply_new_clicked)
        self.supply_new_button.setIconSize(QSize(12, 12))
        self.supply_scan_button.setText("Escanear")
        self.supply_scan_button.setObjectName("supplyScanButton")
        actions: list[QWidget] = [self.supply_new_button]
        self.supply_list_card.set_actions(actions)
        list_body = self.supply_list_card.body_layout()

        filters_row = QWidget(self.supply_list_card)
        filters_row.setObjectName("supplyFiltersRow")
        filters_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        filters_layout = QHBoxLayout(filters_row)
        filters_layout.setContentsMargins(16, 12, 16, 12)
        filters_layout.setSpacing(12)

        self.supply_search_input = QLineEdit(filters_row)
        self.supply_search_input.setPlaceholderText("Buscar por nombre, SKU o barcode")
        self.supply_search_input.setClearButtonEnabled(True)
        filters_layout.addWidget(self.supply_search_input, stretch=2)

        self.supply_family_filter = _SupplyFamilyCombo(filters_row)
        self.supply_family_filter.setPlaceholderText("Todas las familias")
        self.supply_family_filter.setFrame(False)
        filters_layout.addWidget(self.supply_family_filter, stretch=1)

        list_body.addWidget(filters_row)
        self.supply_filters_row = filters_row

        self.supply_table = QTableView(self.supply_list_card)
        self.supply_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.supply_table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.supply_table.setAlternatingRowColors(True)
        self.supply_table.verticalHeader().hide()
        self.supply_table.verticalHeader().setDefaultSectionSize(55)
        self.supply_table.setObjectName("supply_table")
        self.supply_table_model = SupplyTableModel([])
        self.supply_table.setModel(self.supply_table_model)
        install_focus_frame_item_delegate(self.supply_table)
        header = self.supply_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(1, 140)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(3, 140)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(4, 320)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(5, 148)
        header.setMinimumSectionSize(110)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.sectionClicked.connect(self._on_supply_header_section_clicked)
        self.supply_table.doubleClicked.connect(self._on_supply_row_activated)
        self.supply_list_stack = QStackedWidget(self.supply_list_card)
        self.supply_list_stack.setObjectName("supplyListStack")
        self.supply_list_stack.addWidget(self.supply_table)

        self.supply_empty_state = QWidget(self.supply_list_stack)
        self.supply_empty_state.setObjectName("supplyEmptyState")
        empty_layout = QVBoxLayout(self.supply_empty_state)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(12)
        empty_layout.addStretch(1)

        self.supply_empty_icon = QLabel(self.supply_empty_state)
        self.supply_empty_icon.setObjectName("supplyEmptyIcon")
        self.supply_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.supply_empty_icon.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        empty_layout.addWidget(self.supply_empty_icon)

        self.supply_empty_text = QLabel(
            "No se ha encontrado ningun insumo con esas caracteristicas.",
            self.supply_empty_state,
        )
        self.supply_empty_text.setObjectName("supplyEmptyText")
        self.supply_empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.supply_empty_text.setWordWrap(True)
        empty_layout.addWidget(self.supply_empty_text)
        empty_layout.addStretch(1)

        self.supply_list_stack.addWidget(self.supply_empty_state)
        self.supply_list_stack.setCurrentWidget(self.supply_table)

        list_body.addWidget(self.supply_list_stack)
        self._supply_table_resize_filter = _SupplyTableResizeFilter(self, self.supply_table)
        self.supply_table.viewport().installEventFilter(self._supply_table_resize_filter)

        # Modern pagination widget
        from gui.components.molecule.pagination_widget import PaginationWidget

        self.supply_pagination = PaginationWidget(self.supply_list_card)
        self.supply_pagination.setObjectName("supplyPagination")
        self.supply_pagination.page_changed.connect(self._on_supply_page_changed)
        self.supply_footer_widget = self.supply_pagination
        list_body.addWidget(self.supply_pagination)

        content_row.addWidget(self.supply_list_card, stretch=1)

        overlay_parent = cast(QWidget, self)
        self.supply_qml_drawer = SupplyQmlDrawerExperiment(overlay_parent, panel_width=560)
        self.supply_qml_drawer.closeRequested.connect(self._close_supply_overlay)
        self.supply_qml_drawer.submitRequested.connect(self._on_supply_qml_submit)
        self.supply_qml_drawer.scanRequested.connect(self._on_supply_qml_scan_requested)
        self.supply_qml_drawer.familyChanged.connect(self._on_supply_qml_family_changed)

        self.supply_overlay_backdrop = _SupplyOverlayBackdrop(overlay_parent)
        self.supply_overlay_backdrop.clicked.connect(self._close_supply_overlay)

        self.supply_overlay_drawer = _SupplyOverlayDrawer(overlay_parent, width=560)
        self.supply_overlay_drawer.animation.finished.connect(
            self._on_supply_overlay_animation_finished
        )

        self._supply_overlay_resize_filter = _SupplyOverlayResizeFilter(self, self.Supply)
        self.Supply.installEventFilter(self._supply_overlay_resize_filter)
        root_widget = cast(QWidget, self)
        root_widget.installEventFilter(self._supply_overlay_resize_filter)

        overlay_card_parent: QWidget | None = self.supply_overlay_drawer

        self.supply_form_card = _SupplyOverlaySectionCard(
            "Detalle del insumo",
            "Registrar o actualizar atributos base",
            self.supply_overlay_drawer,
            "page",
            parent=overlay_card_parent,
        )
        self.supply_form_card.setObjectName("supplyFormCard")
        self.supply_form_card.setMinimumWidth(0)
        self.supply_form_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        form_body = self.supply_form_card.body_layout()
        form_body.setSpacing(12)
        form_body.setContentsMargins(24, 4, 24, 16)

        barcode_row = QGridLayout()
        barcode_row.setContentsMargins(0, 0, 0, 0)
        barcode_row.setHorizontalSpacing(12)
        barcode_row.setVerticalSpacing(0)
        barcode_row.addWidget(self.supply_barcode_textedit, 0, 0)
        self.supply_scan_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.supply_scan_button.setFixedWidth(140)
        barcode_row.addWidget(
            self.supply_scan_button,
            0,
            1,
            Qt.AlignmentFlag.AlignLeft,
        )
        form_body.addLayout(barcode_row)

        original_combo = getattr(self, "supply_category_dropdown", None)
        new_combo = _SupplyFamilyCombo(self.supply_form_card)
        new_combo.setObjectName("supply_category_dropdown")
        new_combo.setPlaceholderText("— Selecciona familia —")
        new_combo.setFrame(False)
        new_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        new_combo.setMinimumHeight(50)
        if original_combo is not None and original_combo is not new_combo:
            original_combo.deleteLater()
        self.supply_category_dropdown = new_combo
        self.supply_category_dropdown.currentIndexChanged.connect(
            self._on_supply_family_selection_changed
        )

        form_body.addWidget(self.supply_name_textedit)
        form_body.addWidget(self.supply_manufacturer_textedit)
        form_body.addWidget(self.supply_category_dropdown)
        self.supply_attribute_container = QWidget(self.supply_form_card)
        self.supply_attribute_container.setObjectName("supplyAttributeContainer")
        self.supply_attribute_layout = QGridLayout(self.supply_attribute_container)
        self.supply_attribute_layout.setContentsMargins(0, 0, 0, 0)
        self.supply_attribute_layout.setHorizontalSpacing(12)
        self.supply_attribute_layout.setVerticalSpacing(12)
        self.supply_attribute_layout.setColumnStretch(0, 1)
        self.supply_attribute_layout.setColumnStretch(1, 1)
        self.supply_attribute_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.supply_attribute_container.hide()
        form_body.addWidget(self.supply_attribute_container)
        amount_row = QHBoxLayout()
        amount_row.setContentsMargins(0, 0, 0, 0)
        amount_row.setSpacing(12)
        amount_row.addWidget(self.supply_amount_textedit, stretch=1)
        amount_row.addWidget(self.supply_alcohol_add_1_textedit, stretch=1)
        form_body.addLayout(amount_row)
        form_body.addWidget(self.supply_critical_textedit)
        self.supply_save_button.setText("Guardar")
        self.supply_save_button.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.supply_save_button.setMinimumHeight(32)
        self.supply_save_button.setObjectName("supplySaveButton")
        form_body.addWidget(self.supply_save_button)
        buttons_row = QHBoxLayout()
        buttons_row.addWidget(self.supply_save_button, stretch=1)
        self.supply_register_button.setObjectName("supplyRegisterButton")
        buttons_row.addWidget(self.supply_register_button)
        form_body.addLayout(buttons_row)
        form_body.addStretch(1)

        # Edit form ----------------------------------------------------------
        self.supply_edit_card = _SupplyOverlaySectionCard(
            "Editar insumo",
            "Actualiza los datos del insumo seleccionado",
            self.supply_overlay_drawer,
            "page",
            parent=overlay_card_parent,
        )
        self.supply_edit_card.setObjectName("supplyEditCard")
        self.supply_edit_card.setMinimumWidth(0)
        self.supply_edit_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        edit_body = self.supply_edit_card.body_layout()
        edit_body.setSpacing(12)
        edit_body.setContentsMargins(24, 4, 24, 16)

        self.supply_edit_name_textedit = FloatingLabelLineEdit("Nombre del producto")
        self.supply_edit_manufacturer_textedit = FloatingLabelLineEdit("Fabricante")
        self.supply_edit_family_combo = _SupplyFamilyCombo(self.supply_edit_card)
        self.supply_edit_family_combo.setObjectName("supply_edit_family_combo")
        self.supply_edit_family_combo.setPlaceholderText("— Selecciona familia —")
        self.supply_edit_family_combo.setFrame(False)
        self.supply_edit_family_combo.setMinimumHeight(50)
        self.supply_edit_family_combo.currentIndexChanged.connect(
            self._on_supply_edit_family_changed
        )
        self.supply_edit_quantity_textedit = FloatingLabelLineEdit("Cantidad base")
        self.supply_edit_unit_textedit = FloatingLabelLineEdit("Unidad (caja, frasco, etc.)")
        self.supply_edit_critical_textedit = FloatingLabelLineEdit("Stock mínimo")
        self.supply_edit_name_textedit.set_placeholder_text("Nombre del producto")
        self.supply_edit_manufacturer_textedit.set_placeholder_text("Fabricante")
        self.supply_edit_quantity_textedit.set_placeholder_text("Cantidad base")
        self.supply_edit_unit_textedit.set_placeholder_text("Unidad (caja, frasco, etc.)")
        self.supply_edit_critical_textedit.set_placeholder_text("Opcional")
        for field in (
            self.supply_edit_name_textedit,
            self.supply_edit_manufacturer_textedit,
        ):
            field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            field.setMinimumWidth(0)
            field.setMaximumWidth(16777215)
        self.supply_edit_save_button = LoadingButton(
            "Guardar cambios", parent=self.supply_edit_card
        )
        self.supply_edit_save_button.setObjectName("supplyEditSaveButton")
        self.supply_edit_save_button.clicked.connect(self._on_supply_edit_submit)

        edit_body.addWidget(self.supply_edit_name_textedit)
        edit_body.addWidget(self.supply_edit_manufacturer_textedit)
        edit_body.addWidget(self.supply_edit_family_combo)

        self.supply_edit_attribute_container = QWidget(self.supply_edit_card)
        self.supply_edit_attribute_container.setObjectName("supplyEditAttributeContainer")
        self.supply_edit_attribute_layout = QGridLayout(self.supply_edit_attribute_container)
        self.supply_edit_attribute_layout.setContentsMargins(0, 0, 0, 0)
        self.supply_edit_attribute_layout.setHorizontalSpacing(12)
        self.supply_edit_attribute_layout.setVerticalSpacing(12)
        self.supply_edit_attribute_layout.setColumnStretch(0, 1)
        self.supply_edit_attribute_layout.setColumnStretch(1, 1)
        self.supply_edit_attribute_container.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, False
        )
        self.supply_edit_attribute_container.hide()
        edit_body.addWidget(self.supply_edit_attribute_container)

        edit_amount_row = QHBoxLayout()
        edit_amount_row.setContentsMargins(0, 0, 0, 0)
        edit_amount_row.setSpacing(12)
        edit_amount_row.addWidget(self.supply_edit_quantity_textedit, stretch=1)
        edit_amount_row.addWidget(self.supply_edit_unit_textedit, stretch=1)
        edit_body.addLayout(edit_amount_row)
        edit_body.addWidget(self.supply_edit_critical_textedit)

        edit_buttons_row = QHBoxLayout()
        edit_buttons_row.addWidget(self.supply_edit_save_button, stretch=1)
        edit_body.addLayout(edit_buttons_row)
        edit_body.addStretch(1)

        self.supply_qml_drawer.add_widget(self.supply_form_card)
        self.supply_qml_drawer.add_widget(self.supply_edit_card)
        layout.addLayout(content_row)

        self._supply_overlay_open = False
        self._update_supply_overlay_geometry()

        self._supply_rows_all: List[SupplyRow] = []
        self._supply_rows_filtered: List[SupplyRow] = []
        self._supply_families: Dict[str, str] = {}
        self._supply_family_descriptions: Dict[str, str] = {}
        self._supply_family_attributes: Dict[str, list[SupplyAttributeField]] = {}
        self._supply_attribute_widgets: dict[str, FloatingLabelLineEdit] = {}
        self._supply_active_attribute_definitions: list[SupplyAttributeField] = []
        self._supply_selected_id: Optional[int] = None
        self._supply_index_by_product: Dict[int, int] = {}
        self._supply_page = 1
        self._supply_total_pages = 1
        self._supply_page_size = 8
        self._supply_total_count = 0
        self._supply_page_signature: tuple[int, int, str | None, str | None, str | None] | None = (
            None
        )
        self._supply_page_items: list[SupplyProductListItemData] = []
        self._supply_total_count_source = 0
        self._supply_family_base_signature: str | None = None
        self._supply_family_base_loaded = False
        self._supply_family_base_items: list[SupplyProductListItemData] = []
        self._supply_filtered_catalog_signature: (
            tuple[str | None, str | None, str | None] | None
        ) = None
        self._supply_filtered_catalog_items: list[SupplyProductListItemData] = []
        self._supply_families_query: "Query[list[SupplyFamilyData]] | None" = None
        self._supply_catalog_started = False
        self._supply_families_started = False
        self._supply_catalog_query: "Query[SupplyProductListPageData] | None" = None
        self._supply_catalog_task: asyncio.Task[None] | None = None
        self._supply_catalog_request_id = 0
        self._supply_catalog_query_callbacks: dict[str, object] = {}
        self._supply_catalog_loading = False
        self._supply_catalog_loaded_once = False
        self._supply_edit_attribute_widgets: dict[str, FloatingLabelLineEdit] = {}
        self._supply_edit_active_attribute_definitions: list[SupplyAttributeField] = []
        self._supply_edit_attribute_values: dict[str, object] = {}
        self._supply_edit_product_id: Optional[int] = None
        self._supply_edit_query: "Query[SupplyProductData] | None" = None
        self._supply_edit_query_retry_attempted = False
        self._supply_search_term: str = ""
        self._supply_search_perf = SearchPerfTracker("supply")
        self._supply_overlay_open_pending = False
        self._supply_order_by: str | None = None
        self._supply_sort_section = -1
        self._supply_sort_order = Qt.SortOrder.AscendingOrder
        self._update_supply_sort_indicator()

        # Setup debounced search
        from PySide6.QtCore import QTimer

        self._supply_search_timer = QTimer(self.Supply)
        self._supply_search_timer.setSingleShot(True)
        self._supply_search_timer.setInterval(400)  # 400ms debounce
        self._supply_search_timer.timeout.connect(self._on_supply_search_debounced)
        self.supply_search_input.textChanged.connect(self._on_supply_search_changed)

        # Debounce timer for elastic resize (300ms)
        self._supply_resize_timer = QTimer(self.Supply)
        self._supply_resize_timer.setSingleShot(True)
        self._supply_resize_timer.setInterval(300)
        self._supply_resize_timer.timeout.connect(self._on_supply_resize_debounced)

        self.supply_family_filter.currentIndexChanged.connect(self._on_supply_family_changed)
        if self.supply_table.selectionModel() is not None:
            self.supply_table.selectionModel().selectionChanged.connect(
                self._on_supply_selection_changed
            )
        self._reset_supply_edit_form()
        self._show_supply_form_panel()

    def _init_supply_families_query(self) -> None:
        parent = cast("MainWidget", self)
        families_query = use_list_families_query()
        self._supply_families_query = families_query
        parent.queries.append(families_query)

        def _populate_families(data: list[SupplyFamilyData] | None) -> None:
            self.update_supply_families(data)

        families_query.updated.connect(_populate_families)

    def _dispose_supply_families_query(self) -> None:
        parent = cast("MainWidget", self)
        query = getattr(self, "_supply_families_query", None)
        if query is None:
            return
        try:
            query.dispose()
        except Exception:
            pass
        try:
            if query in parent.queries:
                parent.queries.remove(query)
        except Exception:
            pass
        self._supply_families_query = None

    def ensure_supply_catalog_started(self) -> None:
        if not hasattr(self, "_supply_catalog_started"):
            return
        self.ensure_supply_families_started()
        if self._supply_catalog_started:
            return
        self._supply_catalog_started = True
        self._init_supply_catalog_query()

    def ensure_supply_families_started(self) -> None:
        if not hasattr(self, "_supply_families_started"):
            return
        if self._supply_families_started:
            return
        self._supply_families_started = True
        self._init_supply_families_query()

    def ensure_supply_queries_started(self) -> None:
        self.ensure_supply_catalog_started()
        self.ensure_supply_families_started()

    def apply_supply_access_policy(self, policy: "AccessPolicy") -> None:
        can_write = policy.can_write_registry()
        if hasattr(self, "supply_new_button"):
            self.supply_new_button.setEnabled(can_write)
        if hasattr(self, "supply_save_button"):
            self.supply_save_button.setEnabled(can_write)
        if hasattr(self, "supply_register_button"):
            self.supply_register_button.setEnabled(can_write)
        if hasattr(self, "supply_edit_save_button"):
            self.supply_edit_save_button.setEnabled(
                can_write and self._supply_edit_product_id is not None
            )
        self._install_supply_modify_buttons()
        if self._use_supply_qml_drawer():
            self._sync_supply_qml_form_from_hidden(self._supply_qml_active_kind())
        if not can_write and getattr(self, "supply_overlay_drawer", None) is not None:
            try:
                self._close_supply_overlay()
            except Exception:
                pass

    def _reset_supply_rows(self) -> None:
        self._supply_rows_all.clear()
        self._supply_rows_filtered.clear()
        self._supply_index_by_product.clear()
        self._supply_page_items.clear()
        self._supply_page_signature = None
        self._supply_family_base_signature = None
        self._supply_family_base_loaded = False
        self._supply_family_base_items = []
        self._supply_filtered_catalog_signature = None
        self._supply_filtered_catalog_items = []
        self._supply_page = 1
        self._supply_total_pages = 1
        self._supply_total_count = 0
        self._supply_total_count_source = 0

    def update_supply_families(
        self,
        families: Sequence[SupplyFamilyData] | Sequence[Mapping[str, object]] | None,
    ) -> None:
        families_list = list(families or [])
        resolved: Dict[str, str] = {}
        descriptions: Dict[str, str] = {}
        schemas: Dict[str, list[SupplyAttributeField]] = {}
        ordered: list[tuple[str, str, str]] = []
        for item in families_list:
            attribute_schema_obj: Mapping[str, object] | Sequence[object] | None = None
            if isinstance(item, SupplyFamilyData):
                family_id_obj: object | None = item.id
                name_obj: object = item.name
                description_obj: object | None = item.description
                attribute_schema_obj = _coerce_attribute_schema(item.attribute_schema)
            elif isinstance(item, MappingABC):
                family_id_obj = item.get("id")
                name_obj = item.get("name", "")
                description_obj = item.get("description")
                attribute_schema_obj = _coerce_attribute_schema(item.get("attribute_schema"))
            elif isinstance(item, Mapping):
                mapping = cast(Mapping[str, object], item)
                family_id_obj = mapping.get("id")
                name_obj = mapping.get("name", "")
                description_obj = mapping.get("description")
                attribute_schema_obj = _coerce_attribute_schema(mapping.get("attribute_schema"))
            else:
                continue
            if not isinstance(family_id_obj, (str, int)):
                continue
            name_str = str(name_obj) if name_obj is not None else ""
            description_str = str(description_obj) if description_obj else ""
            family_id = str(family_id_obj)
            resolved[family_id] = name_str
            descriptions[family_id] = description_str
            ordered.append((family_id, name_str, description_str))
            fields = _parse_supply_attribute_schema(attribute_schema_obj)
            schemas[family_id] = fields
        self._supply_families = resolved
        self._supply_family_descriptions = descriptions
        self._supply_family_attributes = schemas
        self._preserve_visible_supply_qml_state()

        def _populate_combo(widget: QComboBox | None, previous: Optional[str]) -> Optional[str]:
            if not isinstance(widget, QComboBox):
                return None
            next_index = -1
            try:
                widget.blockSignals(True)
                widget.clear()
                widget.setPlaceholderText("— Selecciona familia —")
                for family_id, name, description in ordered:
                    widget.addItem(str(name or ""), family_id)
                    combo_index = widget.count() - 1
                    if hasattr(widget, "set_item_tooltip"):
                        try:
                            widget.set_item_tooltip(combo_index, description)
                        except Exception:
                            widget.setItemData(
                                combo_index, description, Qt.ItemDataRole.ToolTipRole
                            )
                    else:
                        widget.setItemData(combo_index, description, Qt.ItemDataRole.ToolTipRole)
                    if previous is not None and family_id == previous:
                        next_index = combo_index
                widget.setCurrentIndex(next_index if next_index >= 0 else -1)
            except RuntimeError:
                try:
                    widget.setCurrentIndex(-1)
                except RuntimeError:
                    pass
            finally:
                try:
                    widget.blockSignals(False)
                except RuntimeError:
                    pass
            return previous if next_index >= 0 else None

        combo_widget = getattr(self, "supply_category_dropdown", None)
        current_data = combo_widget.currentData() if isinstance(combo_widget, QComboBox) else None
        current_id = str(current_data) if current_data not in (None, "") else None
        selected_family = _populate_combo(combo_widget, current_id)

        edit_combo_widget = getattr(self, "supply_edit_family_combo", None)
        edit_current = (
            edit_combo_widget.currentData() if isinstance(edit_combo_widget, QComboBox) else None
        )
        edit_current_id = str(edit_current) if edit_current not in (None, "") else None
        selected_edit_family = _populate_combo(edit_combo_widget, edit_current_id)
        filter_widget = getattr(self, "supply_family_filter", None)
        filter_current = (
            filter_widget.currentData() if isinstance(filter_widget, QComboBox) else None
        )
        filter_current_id = str(filter_current) if filter_current not in (None, "") else None
        if isinstance(filter_widget, _SupplyFamilyCombo):
            filter_index = 0
            try:
                filter_widget.blockSignals(True)
                filter_widget.clear()
                filter_widget.addItem("Todas las familias", None)
                filter_widget.set_item_tooltip(0, "")
                for family_id, name, description in ordered:
                    filter_widget.addItem(str(name or ""), family_id)
                    combo_index = filter_widget.count() - 1
                    filter_widget.set_item_tooltip(combo_index, description)
                    if filter_current_id is not None and family_id == filter_current_id:
                        filter_index = combo_index
                filter_widget.setCurrentIndex(filter_index)
            finally:
                filter_widget.blockSignals(False)
        for idx, row in enumerate(self._supply_rows_all):
            if row.family_id:
                new_name = self._supply_families.get(row.family_id, row.family_name)
                self._supply_rows_all[idx].family_name = str(new_name or "—")
        active_family_id = self._current_supply_family_id()
        if active_family_id and getattr(self, "_supply_family_base_loaded", False):
            self._apply_supply_family_filter_from_base_catalog(
                family_id=active_family_id,
                search=self._supply_search_term.strip() or None,
            )
        else:
            self._apply_supply_filters_supply()
        if selected_family in self._supply_family_attributes:
            self._render_supply_attribute_fields(selected_family)
        else:
            self._render_supply_attribute_fields(None)
        if selected_edit_family in self._supply_family_attributes:
            self._render_supply_edit_attribute_fields(selected_edit_family)
        else:
            self._render_supply_edit_attribute_fields(None)
        if self._use_supply_qml_drawer():
            self._sync_supply_qml_form_from_hidden(self._supply_qml_active_kind())

    def _clear_supply_attribute_fields(self) -> None:
        container = getattr(self, "supply_attribute_container", None)
        layout = getattr(self, "supply_attribute_layout", None)
        if layout is None or container is None:
            return
        clear_layout(layout)
        if isinstance(layout, QGridLayout):
            layout.setColumnStretch(0, 1)
            layout.setColumnStretch(1, 1)
        container.hide()
        self._supply_attribute_widgets.clear()
        self._supply_active_attribute_definitions = []

    def _render_supply_attribute_fields(self, family_id: str | None) -> None:
        container = getattr(self, "supply_attribute_container", None)
        layout = getattr(self, "supply_attribute_layout", None)
        if layout is None or container is None:
            return
        self._clear_supply_attribute_fields()
        if not family_id:
            return
        definitions = self._supply_family_attributes.get(family_id) or []
        if not definitions:
            return
        container.show()
        row = 0
        col = 0
        theme = self._supply_theme()
        for definition in definitions:
            field = FloatingLabelLineEdit(definition.label, container)
            field.set_placeholder_text(definition.label)
            if definition.description:
                field.setToolTip(definition.description)
            elif definition.required:
                field.setToolTip("Campo obligatorio")
            if definition.default not in (None, ""):
                field.set_value(str(definition.default))
            self._apply_supply_field_theme(field, theme)
            if isinstance(layout, QGridLayout):
                layout.addWidget(field, row, col)
                if col == 0:
                    col = 1
                else:
                    col = 0
                    row += 1
            else:
                layout.addWidget(field)
            self._supply_attribute_widgets[definition.key] = field
        self._supply_active_attribute_definitions = list(definitions)

    def _clear_supply_edit_attribute_fields(self) -> None:
        container = getattr(self, "supply_edit_attribute_container", None)
        layout = getattr(self, "supply_edit_attribute_layout", None)
        if layout is None or container is None:
            return
        clear_layout(layout)
        if isinstance(layout, QGridLayout):
            layout.setColumnStretch(0, 1)
            layout.setColumnStretch(1, 1)
        container.hide()
        self._supply_edit_attribute_widgets.clear()
        self._supply_edit_active_attribute_definitions = []

    def _render_supply_edit_attribute_fields(self, family_id: str | None) -> None:
        container = getattr(self, "supply_edit_attribute_container", None)
        layout = getattr(self, "supply_edit_attribute_layout", None)
        if layout is None or container is None:
            return
        self._clear_supply_edit_attribute_fields()
        if not family_id:
            return
        definitions = self._supply_family_attributes.get(family_id) or []
        if not definitions:
            return
        container.show()
        theme = self._supply_theme()
        values = self._supply_edit_attribute_values or {}
        row = 0
        col = 0
        for definition in definitions:
            field = FloatingLabelLineEdit(definition.label, container)
            field.set_placeholder_text(definition.label)
            if definition.description:
                field.setToolTip(definition.description)
            elif definition.required:
                field.setToolTip("Campo obligatorio")
            current_value = values.get(definition.key)
            if current_value not in (None, ""):
                field.set_value(str(current_value))
            elif definition.default not in (None, ""):
                field.set_value(str(definition.default))
            self._apply_supply_field_theme(field, theme)
            if isinstance(layout, QGridLayout):
                layout.addWidget(field, row, col)
                if col == 0:
                    col = 1
                else:
                    col = 0
                    row += 1
            else:
                layout.addWidget(field)
            self._supply_edit_attribute_widgets[definition.key] = field
        self._supply_edit_active_attribute_definitions = list(definitions)
        self._set_supply_edit_inputs_enabled(self.supply_edit_name_textedit.isEnabled())

    def _supply_theme(self) -> ThemeDefinition:
        parent = cast("MainWidget", self)
        raw_theme = getattr(parent, "current_theme", "light")
        theme_name: ThemeName = "light"
        if isinstance(raw_theme, str) and raw_theme in THEMES:
            theme_name = cast(ThemeName, raw_theme)
        return THEMES[theme_name]

    @staticmethod
    def _supply_field_colors(theme: ThemeDefinition) -> tuple[str, str]:
        colors = theme.colors
        field_bg = "transparent"
        field_border = adjust_lightness(
            colors.border_subtle, -0.02 if not theme.is_dark else -0.015
        )
        return field_bg, field_border

    def _apply_supply_field_theme(
        self,
        field: FloatingLabelLineEdit,
        theme: ThemeDefinition,
    ) -> None:
        field_bg, field_border = self._supply_field_colors(theme)
        colors = theme.colors
        field.set_theme_colors(field_bg, field_border, colors.accent)
        palette = field.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(field_bg))
        palette.setColor(QPalette.ColorRole.Window, QColor(field_bg))
        palette.setColor(QPalette.ColorRole.Text, QColor(colors.text_primary))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(colors.text_primary))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors.text_secondary))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(colors.accent))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(colors.text_on_accent))
        field.setPalette(palette)
        field.line.setPalette(palette)
        field._apply_label_color()

    @Slot()
    def _on_supply_family_selection_changed(self, *_: object) -> None:
        data = self.supply_category_dropdown.currentData()
        family_id = str(data) if data not in (None, "") else None
        self._render_supply_attribute_fields(family_id)
        self._sync_supply_qml_form_from_hidden("create")

    @Slot()
    def _on_supply_edit_family_changed(self, *_: object) -> None:
        combo = getattr(self, "supply_edit_family_combo", None)
        if not isinstance(combo, QComboBox):
            return
        data = combo.currentData()
        family_id = str(data) if data not in (None, "") else None
        self._render_supply_edit_attribute_fields(family_id)
        self._sync_supply_qml_form_from_hidden("edit")

    def _supply_qml_family_options(self, kind: str) -> list[dict[str, str]]:
        combo_name = "supply_edit_family_combo" if kind == "edit" else "supply_category_dropdown"
        combo = getattr(self, combo_name, None)
        options: list[dict[str, str]] = []
        if isinstance(combo, QComboBox):
            for index in range(combo.count()):
                family_data = combo.itemData(index)
                family_id = str(family_data) if family_data not in (None, "") else ""
                if not family_id:
                    continue
                options.append(
                    {
                        "id": family_id,
                        "name": combo.itemText(index),
                        "description": str(
                            combo.itemData(index, Qt.ItemDataRole.ToolTipRole) or ""
                        ),
                    }
                )
        if options:
            return options
        return [
            {
                "id": family_id,
                "name": name,
                "description": self._supply_family_descriptions.get(family_id, ""),
            }
            for family_id, name in self._supply_families.items()
        ]

    @staticmethod
    def _set_supply_combo_value(widget: QComboBox | None, family_id: str | None) -> None:
        if not isinstance(widget, QComboBox):
            return
        next_index = -1
        if family_id:
            for index in range(widget.count()):
                item_data = widget.itemData(index)
                item_family_id = str(item_data) if item_data not in (None, "") else None
                if item_family_id == family_id:
                    next_index = index
                    break
        try:
            widget.blockSignals(True)
            widget.setCurrentIndex(next_index)
        except RuntimeError:
            pass
        finally:
            try:
                widget.blockSignals(False)
            except RuntimeError:
                pass

    @staticmethod
    def _supply_qml_attribute_rows(
        definitions: Sequence["SupplyAttributeField"],
        widgets: Mapping[str, FloatingLabelLineEdit],
    ) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for definition in definitions:
            widget = widgets.get(definition.key)
            value = ""
            if widget is not None:
                value = widget.value().strip()
            elif definition.default not in (None, ""):
                value = str(definition.default)
            rows.append(
                {
                    "key": definition.key,
                    "label": definition.label,
                    "value": value,
                    "required": definition.required,
                    "description": definition.description or "",
                }
            )
        return rows

    def _supply_qml_active_kind(self) -> str:
        qml_drawer = self.supply_qml_drawer
        if qml_drawer is None:
            return "create"
        state = qml_drawer.collect_form_state()
        kind = state.get("kind")
        return "edit" if kind == "edit" else "create"

    def _sync_supply_qml_form_from_hidden(self, kind: str) -> None:
        if not self._use_supply_qml_drawer():
            return
        qml_drawer = self.supply_qml_drawer
        if qml_drawer is None:
            return
        can_write = cast("MainWidget", self)._can_write_registry()
        qml_drawer.set_form_kind(kind)
        if kind == "edit":
            combo = getattr(self, "supply_edit_family_combo", None)
            selected_data = combo.currentData() if isinstance(combo, QComboBox) else None
            selected_family_id = str(selected_data) if selected_data not in (None, "") else None
            qml_drawer.set_mode(
                title="Editar insumo",
                subtitle="Actualiza los datos del insumo seleccionado.",
                mode_label="QML / Editar",
            )
            qml_drawer.set_submit_text("Guardar cambios")
            qml_drawer.set_form_values(
                barcode="",
                name=self.supply_edit_name_textedit.value(),
                manufacturer=self.supply_edit_manufacturer_textedit.value(),
                quantity=self.supply_edit_quantity_textedit.value(),
                unit=self.supply_edit_unit_textedit.value(),
                critical=self.supply_edit_critical_textedit.value(),
            )
            qml_drawer.set_family_options(
                self._supply_qml_family_options("edit"),
                selected_family_id=selected_family_id,
            )
            qml_drawer.set_attributes(
                self._supply_qml_attribute_rows(
                    self._supply_edit_active_attribute_definitions,
                    self._supply_edit_attribute_widgets,
                )
            )
            qml_drawer.set_form_flags(
                enabled=self.supply_edit_name_textedit.isEnabled(),
                submit_enabled=can_write and bool(self._supply_edit_product_id),
            )
            return
        selected_data = self.supply_category_dropdown.currentData()
        selected_family_id = str(selected_data) if selected_data not in (None, "") else None
        qml_drawer.set_mode(
            title="Nuevo insumo",
            subtitle="Registrar o actualizar atributos base.",
            mode_label="QML / Nuevo",
        )
        qml_drawer.set_submit_text("Registrar insumo")
        qml_drawer.set_form_values(
            barcode=self.supply_barcode_textedit.value(),
            name=self.supply_name_textedit.value(),
            manufacturer=self.supply_manufacturer_textedit.value(),
            quantity=self.supply_amount_textedit.value(),
            unit=self.supply_alcohol_add_1_textedit.value(),
            critical=self.supply_critical_textedit.value(),
        )
        qml_drawer.set_family_options(
            self._supply_qml_family_options("create"),
            selected_family_id=selected_family_id,
        )
        qml_drawer.set_attributes(
            self._supply_qml_attribute_rows(
                self._supply_active_attribute_definitions,
                self._supply_attribute_widgets,
            )
        )
        qml_drawer.set_form_flags(
            enabled=can_write,
            submit_enabled=can_write,
        )

    def _apply_supply_qml_state_to_hidden_widgets(self, kind: str) -> None:
        if not self._use_supply_qml_drawer():
            return
        qml_drawer = self.supply_qml_drawer
        if qml_drawer is None:
            return
        state = qml_drawer.collect_form_state()
        family_id_obj = state.get("family_id")
        family_id = str(family_id_obj) if family_id_obj not in (None, "") else None
        attributes = state.get("attributes")
        attribute_values = (
            {str(key): str(value) for key, value in cast(Mapping[str, object], attributes).items()}
            if isinstance(attributes, MappingABC)
            else {}
        )
        if kind == "edit":
            self.supply_edit_name_textedit.set_value(str(state.get("name") or ""))
            self.supply_edit_manufacturer_textedit.set_value(str(state.get("manufacturer") or ""))
            self.supply_edit_quantity_textedit.set_value(str(state.get("quantity") or ""))
            self.supply_edit_unit_textedit.set_value(str(state.get("unit") or ""))
            self.supply_edit_critical_textedit.set_value(str(state.get("critical") or ""))
            self._set_supply_combo_value(self.supply_edit_family_combo, family_id)
            self._supply_edit_attribute_values = dict(attribute_values)
            self._render_supply_edit_attribute_fields(family_id)
            for key, value in attribute_values.items():
                widget = self._supply_edit_attribute_widgets.get(key)
                if widget is not None:
                    widget.set_value(value)
            return
        self.supply_barcode_textedit.set_value(str(state.get("barcode") or ""))
        self.supply_name_textedit.set_value(str(state.get("name") or ""))
        self.supply_manufacturer_textedit.set_value(str(state.get("manufacturer") or ""))
        self.supply_amount_textedit.set_value(str(state.get("quantity") or ""))
        self.supply_alcohol_add_1_textedit.set_value(str(state.get("unit") or ""))
        self.supply_critical_textedit.set_value(str(state.get("critical") or ""))
        self._set_supply_combo_value(self.supply_category_dropdown, family_id)
        self._render_supply_attribute_fields(family_id)
        for key, value in attribute_values.items():
            widget = self._supply_attribute_widgets.get(key)
            if widget is not None:
                widget.set_value(value)

    def _preserve_visible_supply_qml_state(self) -> None:
        if not self._use_supply_qml_drawer():
            return
        qml_drawer = self.supply_qml_drawer
        if qml_drawer is None or not qml_drawer.is_open():
            return
        self._apply_supply_qml_state_to_hidden_widgets(self._supply_qml_active_kind())

    @Slot(str, str)
    def _on_supply_qml_family_changed(self, kind: str, family_id: str) -> None:
        family_id_or_none = family_id or None
        self._apply_supply_qml_state_to_hidden_widgets(kind)
        if kind == "edit":
            self._set_supply_combo_value(self.supply_edit_family_combo, family_id_or_none)
            self._supply_edit_attribute_values = {}
            self._render_supply_edit_attribute_fields(family_id_or_none)
            self._sync_supply_qml_form_from_hidden("edit")
            return
        self._set_supply_combo_value(self.supply_category_dropdown, family_id_or_none)
        self._render_supply_attribute_fields(family_id_or_none)
        self._sync_supply_qml_form_from_hidden("create")

    @Slot()
    def _on_supply_qml_scan_requested(self) -> None:
        scan_bar(cast("MainWidget", self))

    @qasync.asyncSlot()
    async def _on_supply_qml_submit(self) -> None:
        if not self._use_supply_qml_drawer():
            return
        qml_drawer = self.supply_qml_drawer
        if qml_drawer is None:
            return
        kind = self._supply_qml_active_kind()
        self._apply_supply_qml_state_to_hidden_widgets(kind)
        if kind == "edit":
            qml_drawer.set_busy(True, submit_text="Guardando...")
            qml_drawer.set_form_flags(enabled=False, submit_enabled=False)
            try:
                await self._submit_supply_edit()
            finally:
                qml_drawer.set_busy(False)
                self._sync_supply_qml_form_from_hidden("edit")
            return
        qml_drawer.set_busy(True, submit_text="Registrando...")
        qml_drawer.set_form_flags(enabled=False, submit_enabled=False)
        try:
            success = await _submit_supply_impl(cast("MainWidget", self))
        finally:
            qml_drawer.set_busy(False)
            self._sync_supply_qml_form_from_hidden("create")
        if success:
            self._close_supply_overlay()

    def _set_supply_edit_inputs_enabled(self, enabled: bool) -> None:
        for name in (
            "supply_edit_name_textedit",
            "supply_edit_manufacturer_textedit",
            "supply_edit_quantity_textedit",
            "supply_edit_unit_textedit",
            "supply_edit_critical_textedit",
        ):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setEnabled(enabled)
        combo = getattr(self, "supply_edit_family_combo", None)
        if isinstance(combo, QComboBox):
            combo.setEnabled(enabled)
        for widget in self._supply_edit_attribute_widgets.values():
            widget.setEnabled(enabled)

    def _update_supply_empty_state(self) -> None:
        stack = getattr(self, "supply_list_stack", None)
        table = getattr(self, "supply_table", None)
        empty = getattr(self, "supply_empty_state", None)
        if not isinstance(stack, QStackedWidget):
            return
        if not isinstance(table, QWidget) or not isinstance(empty, QWidget):
            return
        has_rows = bool(getattr(self, "_supply_rows_all", []))
        is_loading = bool(getattr(self, "_supply_catalog_loading", False))
        loaded_once = bool(getattr(self, "_supply_catalog_loaded_once", False))
        stack.setCurrentWidget(empty if loaded_once and not is_loading and not has_rows else table)

    def _clear_supply_index_widgets(self, columns: Sequence[int] | None = None) -> None:
        table = getattr(self, "supply_table", None)
        model = getattr(self, "supply_table_model", None)
        if not isinstance(table, QTableView) or not isinstance(model, SupplyTableModel):
            return
        cleared = 0
        target_columns = tuple(
            columns or (SupplyTableModel.STATE_COLUMN, SupplyTableModel.MODIFY_COLUMN)
        )
        for column in target_columns:
            if column >= model.columnCount():
                continue
            for row in range(model.rowCount()):
                index = model.index(row, column)
                if not index.isValid():
                    continue
                widget = table.indexWidget(index)
                if widget is None:
                    continue
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
                cleared += 1

    def _set_supply_rows(self, rows: List[SupplyRow], *, total: int | None = None) -> None:
        self._clear_supply_index_widgets()
        self._supply_rows_all = self._decorate_supply_rows_with_inventory_states(rows)
        self._reindex_supply_rows()
        table = getattr(self, "supply_table", None)
        if table is not None and table.selectionModel() is not None:
            try:
                table.selectionModel().clearSelection()
            except RuntimeError:
                pass
        self._supply_selected_id = None
        self.supply_table_model.set_rows(self._supply_rows_all)
        self._install_supply_state_badges()
        self._install_supply_modify_buttons()
        self._supply_total_count = (
            total if isinstance(total, int) and total >= 0 else len(self._supply_rows_all)
        )
        self._update_supply_summary(self._supply_total_count)
        self._update_supply_empty_state()

    def _split_supply_qss_template(self, template: str) -> dict[str, str]:
        cached = getattr(self, "_supply_qss_template_sections", None)
        if isinstance(cached, dict):
            return cast(dict[str, str], cached)
        marker = re.compile(r"/\*\s*section:\s*([a-z_]+)\s*\*/")
        matches = list(marker.finditer(template))
        sections: dict[str, str] = {}
        for index, match in enumerate(matches):
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(template)
            content = template[start:end].strip()
            if content:
                sections[match.group(1)] = content
        self._supply_qss_template_sections = sections
        return sections

    def _render_supply_qss_sections(
        self,
        template: str,
        replacements: Mapping[str, object],
        theme_name: str,
    ) -> dict[str, str]:
        cache = getattr(self, "_supply_qss_render_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self._supply_qss_render_cache = cache
        cached = cache.get(theme_name)
        if isinstance(cached, dict):
            return cast(dict[str, str], cached)
        rendered: dict[str, str] = {}
        for section, content in self._split_supply_qss_template(template).items():
            section_stylesheet = content
            for key, value in replacements.items():
                section_stylesheet = section_stylesheet.replace(f"{{{key}}}", str(value))
            rendered[section] = section_stylesheet
        cache[theme_name] = rendered
        return rendered

    def _apply_supply_theme_stylesheets(
        self,
        theme: ThemeDefinition,
        stylesheets: Mapping[str, str],
    ) -> None:
        with app_perf_span("desktop.theme.supply.handler.apply_stylesheet", theme=theme.name):
            filters_row = getattr(self, "supply_filters_row", None)
            if isinstance(filters_row, QWidget):
                with app_perf_span(
                    "desktop.theme.supply.handler.apply_stylesheet.filters", theme=theme.name
                ):
                    filters_row.setStyleSheet(stylesheets.get("filters", ""))
            table = getattr(self, "supply_list_stack", None)
            if isinstance(table, QWidget):
                with app_perf_span(
                    "desktop.theme.supply.handler.apply_stylesheet.table", theme=theme.name
                ):
                    table.setStyleSheet(stylesheets.get("table", ""))

    @Slot(object)  # type: ignore[arg-type]
    def _on_supply_theme_changed(self, theme: ThemeDefinition) -> None:
        tab = getattr(self, "Supply", None)
        if isinstance(tab, QWidget) and not tab.isVisible():
            self._supply_theme_pending = True
            return
        self._supply_theme_pending = False
        rows = len(getattr(self, "_supply_rows_all", []))
        with app_perf_span("desktop.theme.supply.handler.total", theme=theme.name, rows=rows):
            with theme_perf_span("supply.theme_changed.total", rows=rows):
                supply_tab = getattr(self, "Supply", None)
                if supply_tab is None:
                    return
                with theme_perf_span("supply.theme_changed.load_qss"):
                    template = getattr(self, "_supply_qss_template", None)
                    if template is None:
                        qss_path = get_resource("gui/tabs/supply_tab.qss")
                        try:
                            with open(qss_path, "r", encoding="utf-8") as fh:
                                template = fh.read()
                        except OSError:
                            return
                        self._supply_qss_template = template

                colors = theme.colors
                radius_lg = theme.radius.lg
                radius_md = theme.radius.md
                replacements = {
                    "backdrop_top": adjust_lightness(
                        colors.background, 0.035 if not theme.is_dark else -0.02
                    ),
                    "backdrop_bottom": adjust_lightness(
                        colors.background, -0.05 if not theme.is_dark else -0.06
                    ),
                    "row_top": adjust_lightness(
                        colors.surface, 0.06 if not theme.is_dark else 0.05
                    ),
                    "row_bottom": adjust_lightness(
                        colors.surface, -0.03 if not theme.is_dark else -0.04
                    ),
                    "row_border": adjust_lightness(
                        colors.border_subtle, -0.02 if not theme.is_dark else -0.015
                    ),
                    "input_bg": adjust_lightness(
                        colors.surface, 0.02 if not theme.is_dark else -0.005
                    ),
                    "input_border": adjust_lightness(
                        colors.border_subtle, -0.02 if not theme.is_dark else -0.015
                    ),
                    "table_bg": adjust_lightness(
                        colors.surface, 0.02 if not theme.is_dark else 0.01
                    ),
                    "table_border": adjust_lightness(
                        colors.border_subtle, -0.03 if not theme.is_dark else -0.01
                    ),
                    "header_bg": adjust_lightness(
                        colors.surface, 0.055 if not theme.is_dark else 0.04
                    ),
                    "alternate": adjust_lightness(
                        colors.surface_alt, 0.025 if not theme.is_dark else 0.015
                    ),
                    "gridline": adjust_lightness(
                        colors.border_subtle, -0.07 if not theme.is_dark else -0.02
                    ),
                    "text_primary": colors.text_primary,
                    "text_secondary": colors.text_secondary,
                    "footer_text": "#ffffff" if theme.is_dark else "#000000",
                    "text_on_accent": colors.text_on_accent,
                    "accent": colors.accent,
                    "accent_soft": colors.accent_soft,
                    "accent_pressed": colors.accent_pressed,
                    "modify_border": adjust_lightness(colors.border_subtle, -0.02),
                    "modify_pressed": adjust_lightness(colors.accent_soft, -0.05),
                    "radius_lg": radius_lg,
                    "radius_md": radius_md,
                    "typography_weight_medium": theme.typography.weight_medium,
                }
                with theme_perf_span("supply.theme_changed.render_qss"):
                    stylesheets = self._render_supply_qss_sections(
                        template, replacements, theme.name
                    )
                with theme_perf_span("supply.theme_changed.apply_stylesheet"):
                    self._apply_supply_theme_stylesheets(theme, stylesheets)

                update_focus_frame_item_delegate_theme(self.supply_table, theme)

                with theme_perf_span("supply.theme_changed.apply_shadows"):
                    apply_shadow(
                        self.supply_list_card,
                        base_color=colors.border_strong,
                        theme=theme,
                        alpha=0.26 if theme.is_dark else 0.2,
                        blur_radius=38,
                        y_offset=12,
                    )
                    apply_shadow(
                        self.supply_form_card,
                        base_color=colors.border_strong,
                        theme=theme,
                        alpha=0.28 if theme.is_dark else 0.22,
                        blur_radius=40,
                        y_offset=14,
                    )
                    if hasattr(self, "supply_edit_card"):
                        apply_shadow(
                            self.supply_edit_card,
                            base_color=colors.border_strong,
                            theme=theme,
                            alpha=0.28 if theme.is_dark else 0.22,
                            blur_radius=40,
                            y_offset=14,
                        )

                with theme_perf_span("supply.theme_changed.action_icons"):
                    self._set_supply_new_icon_color(colors.text_on_accent)
                    self._set_supply_scan_icon_color(colors.text_on_accent)
                    empty_icon = getattr(self, "supply_empty_icon", None)
                    if isinstance(empty_icon, QLabel):
                        icon = _build_supply_empty_state_icon(
                            colors.text_secondary,
                            QSize(52, 52),
                            device_pixel_ratio=max(1.0, float(empty_icon.devicePixelRatioF())),
                            dark_mode=theme.is_dark,
                        )
                        empty_icon.setPixmap(
                            icon.pixmap(QSize(52, 52)) if icon is not None else QPixmap()
                        )
                update_button = getattr(self, "supply_update_button", None)
                if isinstance(update_button, LoadingButton) and hasattr(
                    update_button, "set_icon_color"
                ):
                    try:
                        update_button.set_icon_color(colors.text_on_accent)
                    except Exception:
                        pass
                if isinstance(self.supply_edit_save_button, LoadingButton) and hasattr(
                    self.supply_edit_save_button, "set_icon_color"
                ):
                    try:
                        self.supply_edit_save_button.set_icon_color(colors.text_on_accent)
                    except Exception:
                        pass

            _, field_border = self._supply_field_colors(theme)
            with theme_perf_span("supply.theme_changed.apply_field_theme"):
                for name in (
                    "supply_name_textedit",
                    "supply_amount_textedit",
                    "supply_critical_textedit",
                    "supply_barcode_textedit",
                    "supply_manufacturer_textedit",
                    "supply_alcohol_add_1_textedit",
                    "supply_edit_name_textedit",
                    "supply_edit_manufacturer_textedit",
                    "supply_edit_quantity_textedit",
                    "supply_edit_unit_textedit",
                    "supply_edit_critical_textedit",
                ):
                    field = getattr(self, name, None)
                    if isinstance(field, FloatingLabelLineEdit):
                        self._apply_supply_field_theme(field, theme)
                for widget in self._supply_attribute_widgets.values():
                    if isinstance(widget, FloatingLabelLineEdit):
                        self._apply_supply_field_theme(widget, theme)
                for widget in self._supply_edit_attribute_widgets.values():
                    if isinstance(widget, FloatingLabelLineEdit):
                        self._apply_supply_field_theme(widget, theme)

                chevron_icon = get_resource(
                    "assets/icons/chevron_down_light.svg"
                    if theme.is_dark
                    else "assets/icons/chevron_down_dark.svg"
                )
                combo_bg = str(replacements["input_bg"])
                for combo in (
                    getattr(self, "supply_family_filter", None),
                    getattr(self, "supply_category_dropdown", None),
                    getattr(self, "supply_edit_family_combo", None),
                ):
                    if isinstance(combo, _SupplyFamilyCombo):
                        combo.set_theme_colors(
                            combo_bg,
                            field_border,
                            colors.accent,
                            popup_bg=combo_bg,
                            text_primary=colors.text_primary,
                            text_secondary=colors.text_secondary,
                            accent_soft=colors.accent_soft,
                            chevron_icon=chevron_icon,
                        )

    def _colored_plus_svg(self, color: str) -> bytes:
        icon_path = get_resource("assets/icons/add-circle-outline.svg")
        try:
            svg_text = Path(icon_path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return b""
        hex_color = QColor(color).name()
        tinted_svg = re.sub(r"#[0-9A-Fa-f]{3,6}", hex_color, svg_text)
        tinted_svg = tinted_svg.replace("currentColor", hex_color)
        return tinted_svg.encode("utf-8")

    def _build_colored_plus_icon(
        self, color: str, *, device_pixel_ratio: float = 1.0
    ) -> QIcon | None:
        svg_bytes = self._colored_plus_svg(color)
        if not svg_bytes:
            return None
        renderer = QSvgRenderer(QByteArray(svg_bytes))
        if not renderer.isValid():
            return None
        size = QSize(18, 18)
        width = max(1, size.width())
        height = max(1, size.height())
        dpr = max(1.0, float(device_pixel_ratio))
        pixmap = QPixmap(int(round(width * dpr)), int(round(height * dpr)))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        renderer.render(painter, QRectF(0.0, 0.0, float(width), float(height)))
        painter.end()
        return QIcon(pixmap)

    def _set_supply_new_icon_color(self, color: str) -> None:
        if not hasattr(self, "supply_new_button"):
            return
        dpr = max(1.0, float(self.supply_new_button.devicePixelRatioF()))
        icon_cache = getattr(self, "_supply_plus_icon_cache", None)
        if icon_cache is None:
            icon_cache = {}
            self._supply_plus_icon_cache = icon_cache
        cache_key = (QColor(color).name(), round(dpr, 2))
        icon = icon_cache.get(cache_key)
        if icon is None:
            icon = self._build_colored_plus_icon(color, device_pixel_ratio=dpr)
            if icon is not None:
                icon_cache[cache_key] = icon
        if icon is None:
            return
        self.supply_new_button.setIcon(icon)
        self.supply_new_button.setIconSize(QSize(18, 18))
        # Keep LoadingButton's base icon in sync so stopping the spinner restores it
        if hasattr(self.supply_new_button, "_icon"):
            self.supply_new_button._icon = icon

    def _colored_barcode_svg(self, color: str) -> bytes:
        icon_path = get_resource("assets/icons/barcode-outline.svg")
        try:
            svg_text = Path(icon_path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return b""
        hex_color = QColor(color).name()
        tinted_svg = re.sub(r"#[0-9A-Fa-f]{3,6}", hex_color, svg_text)
        tinted_svg = tinted_svg.replace("currentColor", hex_color)
        return tinted_svg.encode("utf-8")

    def _build_colored_barcode_icon(
        self, color: str, *, device_pixel_ratio: float = 1.0
    ) -> QIcon | None:
        svg_bytes = self._colored_barcode_svg(color)
        if not svg_bytes:
            return None
        renderer = QSvgRenderer(QByteArray(svg_bytes))
        if not renderer.isValid():
            return None
        size = QSize(18, 18)
        width = max(1, size.width())
        height = max(1, size.height())
        dpr = max(1.0, float(device_pixel_ratio))
        pixmap = QPixmap(int(round(width * dpr)), int(round(height * dpr)))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        renderer.render(painter, QRectF(0.0, 0.0, float(width), float(height)))
        painter.end()
        return QIcon(pixmap)

    def _set_supply_scan_icon_color(self, color: str) -> None:
        button = getattr(self, "supply_scan_button", None)
        if button is None:
            return
        dpr = max(1.0, float(button.devicePixelRatioF()))
        icon_cache = getattr(self, "_supply_barcode_icon_cache", None)
        if icon_cache is None:
            icon_cache = {}
            self._supply_barcode_icon_cache = icon_cache
        cache_key = (QColor(color).name(), round(dpr, 2))
        icon = icon_cache.get(cache_key)
        if icon is None:
            icon = self._build_colored_barcode_icon(color, device_pixel_ratio=dpr)
            if icon is not None:
                icon_cache[cache_key] = icon
        if icon is None:
            button.setIcon(QIcon())
            return
        button.setIcon(icon)
        button.setIconSize(QSize(18, 18))

    @Slot()
    def _on_supply_new_clicked(self) -> None:
        parent = cast("MainWidget", self)
        if not parent._can_write_registry():
            show_snack_label(parent, "No tienes permisos para crear insumos.", "error")
            return
        if self._supply_overlay_is_open():
            self._close_supply_overlay()
            return
        self._reset_supply_form()
        if hasattr(self, "supply_table"):
            try:
                self.supply_table.clearSelection()
            except AttributeError:
                pass
        self._show_supply_form_panel()
        self._open_supply_overlay()

    def _show_supply_form_panel(self) -> None:
        self._sync_supply_qml_form_from_hidden("create")

    def _show_supply_edit_panel(self) -> None:
        self._sync_supply_qml_form_from_hidden("edit")

    def _open_supply_overlay(self) -> None:
        self._update_supply_overlay_geometry()
        qml_drawer = self.supply_qml_drawer
        if qml_drawer is not None:
            qml_drawer.apply_theme(self._supply_theme())
            qml_drawer.open_drawer()
        self._supply_overlay_open = True

    @Slot()
    def _start_supply_overlay_open(self) -> None:
        if not self._supply_overlay_open_pending:
            return
        self._supply_overlay_open_pending = False
        self.supply_overlay_backdrop.stackUnder(self.supply_overlay_drawer)
        self.supply_overlay_drawer.raise_()
        self.supply_overlay_drawer.open_drawer()

    @Slot()
    def _close_supply_overlay(self) -> None:
        qml_drawer = self.supply_qml_drawer
        if qml_drawer is None or not qml_drawer.is_open():
            return
        if self._supply_qml_active_kind() == "edit":
            self._reset_supply_edit_form()
        qml_drawer.close_drawer()
        self._supply_overlay_open = False

    @Slot()
    def _on_supply_overlay_animation_finished(self) -> None:
        if self.supply_overlay_drawer.is_open():
            self.supply_overlay_backdrop.stackUnder(self.supply_overlay_drawer)
            self.supply_overlay_drawer.raise_()
            self._set_supply_overlay_effects_enabled(True)
            return
        self.supply_overlay_drawer.hide()
        self.supply_overlay_backdrop._set_overlay_opacity(0.0)
        self.supply_overlay_backdrop.hide()
        self._show_supply_form_panel()
        self._set_supply_overlay_effects_enabled(True)

    def _set_supply_overlay_effects_enabled(self, enabled: bool) -> None:
        for name in ("supply_form_card", "supply_edit_card"):
            widget = getattr(self, name, None)
            if not isinstance(widget, QWidget):
                continue
            effect = widget.graphicsEffect()
            if effect is not None:
                effect.setEnabled(enabled)

    def _update_supply_overlay_geometry(self) -> None:
        supply = getattr(self, "Supply", None)
        if not isinstance(supply, QWidget):
            return
        overlay_parent = cast(QWidget, self)
        top_left = supply.mapTo(overlay_parent, QPoint(0, 0))
        host_rect = QRect(top_left, supply.size())
        qml_drawer = self.supply_qml_drawer
        if qml_drawer is not None:
            qml_drawer.set_overlay_geometry(overlay_parent.rect(), host_rect)
            if qml_drawer.isVisible():
                qml_drawer.raise_()

    def _use_supply_qml_drawer(self) -> bool:
        return self.supply_qml_drawer is not None

    def _supply_overlay_is_open(self) -> bool:
        qml_drawer = self.supply_qml_drawer
        return bool(qml_drawer is not None and qml_drawer.is_open())

    def _apply_supply_filters_supply(self, *, reset_page: bool = False) -> None:
        if not hasattr(self, "supply_search_input"):
            return
        if reset_page:
            self._fetch_supply_page(reset_page=True)
            return
        family_id = self._current_supply_family_id()
        if family_id and getattr(self, "_supply_filtered_catalog_signature", None) == (
            family_id,
            self._supply_search_term.strip() or None,
            self._supply_order_by,
        ):
            self._refresh_supply_filtered_catalog_page()
            return
        rows = self._supply_rows_from_products(self._supply_page_items, family_id=family_id)
        self._set_supply_rows(rows, total=self._supply_total_count_source)

    def _refresh_supply_page(self, *, reset_page: bool = False) -> None:
        self._fetch_supply_page(reset_page=reset_page)

    def _update_supply_summary(self, total: int) -> None:
        # Update pagination widget with new total
        if hasattr(self, "supply_pagination"):
            self.supply_pagination.set_pagination(
                total_items=total,
                current_page=self._supply_page - 1,  # Widget uses 0-indexed pages
                page_size=self._supply_page_size,
            )

    def _set_supply_family_loading(self, is_loading: bool) -> None:
        parent = cast("MainWidget", self)
        loading_dialog = getattr(parent, "loading_dialog", None)
        if loading_dialog is None:
            return
        if is_loading:
            loading_dialog.config_loading_bar(0, 0)
            loading_dialog.set_loading(True, show_progress=True)
            return
        loading_dialog.set_loading(False)

    def _change_supply_page(self, delta: int) -> None:
        total_pages = max(1, math.ceil(self._supply_total_count / self._supply_page_size))
        target = self._supply_page + delta
        target = max(1, min(total_pages, target))
        if target == self._supply_page:
            return
        self._supply_page = target
        self._refresh_supply_page()

    @Slot(object)  # type: ignore[arg-type]
    def _on_supply_page_changed(self, page: int) -> None:
        """Handle page navigation from PaginationWidget (0-indexed)."""
        target = page + 1  # Convert to 1-indexed
        if target != self._supply_page:
            self._supply_page = target
            self._refresh_supply_page()

    def _calculate_supply_page_size(self) -> int:
        table = getattr(self, "supply_table", None)
        if not isinstance(table, QTableView):
            return self._supply_page_size
        header = table.verticalHeader()
        row_height = header.defaultSectionSize() if header is not None else 0
        if row_height <= 0:
            row_height = 44
        viewport = table.viewport()
        height = viewport.height()
        if height <= 0:
            return self._estimate_supply_page_size(row_height)
        rows = height // row_height
        return max(1, rows)

    def _estimate_supply_page_size(self, row_height: int) -> int:
        host = cast("MainWidget", self)
        host_height_candidates: list[int] = []
        if hasattr(host, "height"):
            try:
                host_height_candidates.append(int(host.height()))
            except Exception:
                pass
        if hasattr(host, "size"):
            try:
                host_height_candidates.append(int(host.size().height()))
            except Exception:
                pass
        if hasattr(host, "minimumHeight"):
            try:
                host_height_candidates.append(int(host.minimumHeight()))
            except Exception:
                pass
        host_height = max([value for value in host_height_candidates if value > 0] or [950])
        if host_height <= 0:
            return self._supply_page_size
        estimated_table_height = int(host_height * 0.68)
        return max(1, estimated_table_height // max(1, row_height))

    def _bootstrap_supply_page_size(self) -> None:
        self._supply_page_size = max(1, self._calculate_supply_page_size())

    def _reuse_supply_rows_for_resized_first_page(self, new_size: int) -> bool:
        if self._supply_page != 1:
            return False
        family_id = self._current_supply_family_id()
        filtered_signature = getattr(self, "_supply_filtered_catalog_signature", None)
        if family_id and filtered_signature == (
            family_id,
            self._supply_search_term.strip() or None,
            self._supply_order_by,
        ):
            rows = self._supply_rows_from_products(list(self._supply_filtered_catalog_items))
        else:
            rows = self._supply_rows_from_products(self._supply_page_items, family_id=family_id)
        if new_size > len(rows):
            return False
        self._set_supply_rows(rows[:new_size], total=self._supply_total_count_source)
        return True

    def _sync_supply_page_size_from_viewport(self) -> None:
        old_page_size = self._supply_page_size
        new_size = self._calculate_supply_page_size()
        if new_size == old_page_size:
            return
        self._supply_page_size = new_size
        total_pages = max(1, math.ceil(self._supply_total_count / self._supply_page_size))
        self._supply_page = min(max(1, self._supply_page), total_pages)
        if self._reuse_supply_rows_for_resized_first_page(new_size):
            return
        self._fetch_supply_page()

    def _on_supply_table_resized(self) -> None:
        """Called on every viewport resize event; starts debounce timer."""
        if not getattr(self, "_supply_catalog_started", False):
            return
        timer = getattr(self, "_supply_resize_timer", None)
        if timer is not None:
            timer.start()

    @Slot()
    def _on_supply_resize_debounced(self) -> None:
        """Recalculate page_size after resize settles without changing the selected page."""
        if not getattr(self, "_supply_catalog_started", False):
            return
        old_page_size = self._supply_page_size
        new_size = self._calculate_supply_page_size()
        if new_size == old_page_size:
            return
        self._sync_supply_page_size_from_viewport()

    def _decorate_supply_rows_with_inventory_states(self, rows: List[SupplyRow]) -> List[SupplyRow]:
        inventory_rows = cast(
            List[InventoryItemData], list(getattr(self, "_inventory_rows_all", []) or [])
        )
        stockout_supply_ids = set(
            getattr(self, "_inventory_stockout_risk_supply_ids", set()) or set()
        )
        summaries = summarize_supply_alerts(
            inventory_rows,
            stockout_supply_ids=stockout_supply_ids,
        )
        decorated: List[SupplyRow] = []
        for row in rows:
            labels = list(row.state_labels or [ALERT_NONE])
            if row.product_id is not None:
                summary = summaries.get(int(row.product_id))
                if summary is not None:
                    labels = list(summary.labels)
            decorated.append(
                SupplyRow(
                    product_id=row.product_id,
                    name=row.name,
                    family_id=row.family_id,
                    family_name=row.family_name,
                    sku=row.sku,
                    critical_qty=row.critical_qty,
                    barcode=row.barcode,
                    state_labels=labels,
                )
            )
        return decorated

    @staticmethod
    def _badge_type_for_supply_state(label: str) -> BadgeType:
        if label == ALERT_CRITICAL:
            return BadgeType.DANGER
        if label in {ALERT_EXPIRING, ALERT_EXPIRATION_RISK}:
            return BadgeType.WARNING
        if label == ALERT_STOCKOUT_RISK:
            return BadgeType.MUTED
        return BadgeType.MUTED

    def _install_supply_state_badges(self) -> None:
        table = getattr(self, "supply_table", None)
        model = getattr(self, "supply_table_model", None)
        if not isinstance(table, QTableView) or not isinstance(model, SupplyTableModel):
            return
        column = SupplyTableModel.STATE_COLUMN
        if column >= model.columnCount():
            return
        self._clear_supply_index_widgets((column,))
        for row_idx in range(model.rowCount()):
            row = model.row_at(row_idx)
            if row is None:
                continue
            index = model.index(row_idx, column)
            if not index.isValid():
                continue
            container = QWidget(table)
            container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            container.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            container.setAutoFillBackground(False)
            layout = QHBoxLayout(container)
            layout.setContentsMargins(6, 0, 6, 0)
            layout.setSpacing(6)
            layout.addStretch(1)
            labels = row.state_labels or [ALERT_NONE]
            for label in labels:
                badge = Badge(
                    label,
                    self._badge_type_for_supply_state(label),
                    container,
                )
                layout.addWidget(badge)
            layout.addStretch(1)
            table.setIndexWidget(index, container)

    def _seed_supply_from_inventory(self, _: List[InventoryItemData]) -> bool:
        if not getattr(self, "_supply_rows_all", None):
            return False
        self._supply_rows_all = self._decorate_supply_rows_with_inventory_states(
            list(self._supply_rows_all)
        )
        self._reindex_supply_rows()
        self.supply_table_model.set_rows(self._supply_rows_all)
        self._install_supply_state_badges()
        self._install_supply_modify_buttons()
        return False

    def _install_supply_modify_buttons(self) -> None:
        table = getattr(self, "supply_table", None)
        model = getattr(self, "supply_table_model", None)
        if not isinstance(table, QTableView) or not isinstance(model, SupplyTableModel):
            return
        parent = cast("MainWidget", self)
        can_write = parent._can_write_registry()
        column = SupplyTableModel.MODIFY_COLUMN
        if column >= model.columnCount():
            return
        self._clear_supply_index_widgets((column,))
        row_height = table.verticalHeader().defaultSectionSize()
        button_height = max(22, row_height - 12)
        button_width = 112
        for row in range(model.rowCount()):
            index = model.index(row, column)
            if not index.isValid():
                continue
            container = QWidget()
            container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            container.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            container.setAutoFillBackground(False)
            container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            layout = QHBoxLayout(container)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            button = QPushButton("Modificar", container)
            button.setObjectName("supplyModifyButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setFixedSize(button_width, button_height)
            button.setEnabled(can_write)
            button.setToolTip("" if can_write else "Permiso insuficiente para editar insumos")
            row_data = model.row_at(row)
            product_id: Optional[int] = None
            if row_data and row_data.product_id is not None:
                try:
                    product_id = int(row_data.product_id)
                except (TypeError, ValueError):
                    product_id = None
            button.clicked.connect(
                lambda _checked=False, pid=product_id: self._on_supply_modify_clicked(pid)
            )
            layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignCenter)
            table.setIndexWidget(index, container)

    def _on_supply_modify_clicked(self, product_id: Optional[int]) -> None:
        parent = cast("MainWidget", self)
        if not parent._can_write_registry():
            show_snack_label(parent, "No tienes permisos para editar insumos.", "error")
            return
        if product_id is None:
            show_snack_label(parent, "⚠️ No se pudo cargar el insumo seleccionado", "error")
            return
        self._begin_supply_edit(product_id)

    def _init_supply_catalog_query(self) -> None:
        self._bootstrap_supply_page_size()
        self._fetch_supply_page(reset_page=True)

    def _dispose_supply_catalog_query(self) -> None:
        task = getattr(self, "_supply_catalog_task", None)
        if task is not None and not task.done():
            task.cancel()
        self._supply_catalog_task = None

        query = getattr(self, "_supply_catalog_query", None)
        callbacks = getattr(self, "_supply_catalog_query_callbacks", {})
        if query is None:
            self._supply_catalog_query_callbacks = {}
            return
        parent = cast("MainWidget", self)

        for signal_name in ("updated", "failed", "loading_changed"):
            callback = callbacks.get(signal_name) if isinstance(callbacks, dict) else None
            signal = getattr(query, signal_name, None)
            if callback is None or signal is None:
                continue
            try:
                signal.disconnect(callback)
            except Exception:
                pass

        def _finalize_dispose() -> None:
            try:
                query.dispose()
            except Exception:
                pass
            if hasattr(parent, "queries") and query in parent.queries:
                parent.queries.remove(query)

        try:
            is_loading = getattr(query, "is_loading", False)
        except Exception:
            is_loading = False

        if is_loading:

            def _on_loading_changed(loading: bool) -> None:
                if loading:
                    return
                try:
                    query.loading_changed.disconnect(_on_loading_changed)
                except Exception:
                    pass
                _finalize_dispose()

            try:
                query.loading_changed.connect(_on_loading_changed)
            except Exception:
                _finalize_dispose()
        else:
            _finalize_dispose()
        self._supply_catalog_query = None
        self._supply_catalog_query_callbacks = {}

    def _current_supply_family_id(self) -> str | None:
        combo = getattr(self, "supply_family_filter", None)
        if not isinstance(combo, QComboBox):
            return None
        data = combo.currentData()
        if data in (None, ""):
            return None
        return str(data)

    def _current_supply_family_name(self) -> str | None:
        family_id = self._current_supply_family_id()
        if family_id is None:
            return None
        family_name = self._supply_families.get(family_id)
        return str(family_name) if family_name else None

    @staticmethod
    def _supply_sort_field_for_section(section: int) -> str | None:
        return {
            0: "name",
            1: "family_name",
            2: "sku",
        }.get(section)

    def _supply_is_sortable_section(self, section: int) -> bool:
        return self._supply_sort_field_for_section(section) is not None

    def _update_supply_sort_indicator(self) -> None:
        table = getattr(self, "supply_table", None)
        if not isinstance(table, QTableView):
            return
        header = table.horizontalHeader()
        if (
            self._supply_sort_section < 0
            or self._supply_order_by is None
            or not self._supply_is_sortable_section(self._supply_sort_section)
        ):
            if self._supply_sort_section >= 0 and not self._supply_is_sortable_section(
                self._supply_sort_section
            ):
                self._supply_sort_section = -1
                self._supply_order_by = None
            header.setSortIndicatorShown(False)
            return
        header.setSortIndicatorShown(True)
        header.setSortIndicator(self._supply_sort_section, self._supply_sort_order)

    @Slot(int)
    def _on_supply_header_section_clicked(self, section: int) -> None:
        field = self._supply_sort_field_for_section(section)
        if field is None:
            self._update_supply_sort_indicator()
            return
        self._supply_sort_section, self._supply_sort_order = _next_header_sort_order(
            section,
            self._supply_sort_section,
            self._supply_sort_order,
        )
        descending = self._supply_sort_order == Qt.SortOrder.DescendingOrder
        self._supply_order_by = f"-{field}" if descending else field
        self._supply_page = 1
        self._update_supply_sort_indicator()
        self._fetch_supply_page(reset_page=True)

    def _sorted_supply_items(
        self, items: Sequence[SupplyProductListItemData]
    ) -> list[SupplyProductListItemData]:
        ordered_items = list(items)
        order_by = getattr(self, "_supply_order_by", None)
        if order_by is None:
            return ordered_items
        descending = order_by.startswith("-")
        field = order_by[1:] if descending else order_by

        def _family_name(item: SupplyProductListItemData) -> str:
            family_id = str(getattr(item, "family_id", "") or "")
            resolved = self._supply_families.get(family_id, "")
            return str(getattr(item, "family_name", "") or resolved or "")

        key_map = {
            "name": lambda item: str(getattr(item, "name", "") or "").casefold(),
            "family_name": lambda item: _family_name(item).casefold(),
            "sku": lambda item: str(getattr(item, "sku", "") or "").casefold(),
        }
        sort_key = key_map.get(field)
        if sort_key is None:
            return ordered_items
        return sorted(ordered_items, key=sort_key, reverse=descending)

    def _refresh_supply_filtered_catalog_page(self) -> None:
        items = list(getattr(self, "_supply_filtered_catalog_items", []))
        total_items = len(items)
        page_size = max(1, self._supply_page_size)
        total_pages = max(1, math.ceil(total_items / page_size)) if total_items > 0 else 1
        self._supply_page = min(max(1, self._supply_page), total_pages)
        start_index = (self._supply_page - 1) * page_size
        end_index = start_index + page_size
        self._supply_page_items = items[start_index:end_index]
        self._supply_total_count_source = total_items
        rows = self._supply_rows_from_products(self._supply_page_items)
        self._supply_catalog_loading = False
        self._supply_catalog_loaded_once = True
        self._set_supply_rows(rows, total=total_items)
        self._set_supply_family_loading(False)

    def _apply_supply_family_filter_from_base_catalog(
        self, *, family_id: str, search: str | None
    ) -> bool:
        if not getattr(self, "_supply_family_base_loaded", False):
            self._set_supply_family_loading(False)
            return False
        if getattr(self, "_supply_family_base_signature", None) != search:
            self._set_supply_family_loading(False)
            return False
        base_items = list(getattr(self, "_supply_family_base_items", []))
        filtered_items = [
            item for item in base_items if str(getattr(item, "family_id", "") or "") == family_id
        ]
        self._supply_filtered_catalog_signature = (family_id, search, self._supply_order_by)
        self._refresh_supply_filtered_catalog_page_from_items(filtered_items)
        return True

    async def _load_supply_filtered_catalog(
        self,
        *,
        family_id: str,
        search: str | None,
        request_id: int,
        started_at: float,
    ) -> None:
        parent = cast("MainWidget", self)
        repo = get_supply_repository()
        remote_page_size = 200
        page = 0
        collected: list[SupplyProductListItemData] = []
        try:
            while request_id == self._supply_catalog_request_id:
                page_data = await repo.list_products_page(
                    page=page,
                    page_size=remote_page_size,
                    family_id=None,
                    search=search,
                    order_by=None,
                )
                items = list(page_data.results or [])
                if not items:
                    break
                collected.extend(items)
                page += 1
                total_available = page_data.count if isinstance(page_data.count, int) else 0
                if total_available > 0 and len(collected) >= total_available:
                    break
                if len(items) < remote_page_size and page_data.next_token is None:
                    break
            if request_id != self._supply_catalog_request_id:
                return
            self._supply_family_base_signature = search
            self._supply_family_base_loaded = True
            self._supply_family_base_items = list(collected)
            self._supply_search_perf.mark_apply_started(
                stage="family_fallback_apply",
                family_id=family_id,
            )
            applied = self._apply_supply_family_filter_from_base_catalog(
                family_id=family_id,
                search=search,
            )
            if applied:
                self._supply_search_perf.finish(
                    result="success",
                    rows=len(getattr(self, "_supply_rows_all", [])),
                    total=self._supply_total_count_source,
                )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if request_id != self._supply_catalog_request_id:
                return
            self._supply_page_signature = None
            self._supply_family_base_signature = None
            self._supply_family_base_loaded = False
            self._supply_family_base_items = []
            self._supply_filtered_catalog_signature = None
            self._supply_filtered_catalog_items = []
            self._set_supply_family_loading(False)
            show_snack_label(parent, f"⚠️ Error al cargar catálogo filtrado: {error}", "error")
            self._supply_search_perf.mark_apply_started(stage="family_fallback_failed")
            self._supply_search_perf.finish(
                result="error",
                error=type(error).__name__,
                family_id=family_id,
            )
        finally:
            if request_id == self._supply_catalog_request_id:
                self._supply_catalog_task = None
                elapsed = time.perf_counter() - started_at
                log.debug(
                    "Supply family fallback finished in %.2fs (family=%s cached=%s)",
                    elapsed,
                    family_id,
                    len(getattr(self, "_supply_family_base_items", [])),
                )

    def _refresh_supply_filtered_catalog_page_from_items(
        self, items: list[SupplyProductListItemData]
    ) -> None:
        self._supply_filtered_catalog_items = self._sorted_supply_items(items)
        self._refresh_supply_filtered_catalog_page()

    def _supply_rows_from_products(
        self, items: List[SupplyProductListItemData], *, family_id: str | None = None
    ) -> List[SupplyRow]:
        seen: set[int] = set()
        rows: List[SupplyRow] = []
        for item in items:
            product_id_int = getattr(item, "id", None)
            if product_id_int is None:
                continue
            if product_id_int in seen:
                continue
            seen.add(product_id_int)
            family_id_str = str(item.family_id) if item.family_id not in (None, "") else None
            if family_id and family_id_str != family_id:
                continue
            family_name = item.family_name or self._supply_families.get(family_id_str or "", "—")
            rows.append(
                SupplyRow(
                    product_id=product_id_int,
                    name=str(item.name or ""),
                    family_id=family_id_str,
                    family_name=str(family_name or "—"),
                    sku=str(item.sku or ""),
                    critical_qty=item.critical_qty,
                    barcode=None,
                    state_labels=[ALERT_NONE],
                )
            )
        return rows

    def _fetch_supply_page(self, *, reset_page: bool = False, force: bool = False) -> None:
        parent = cast("MainWidget", self)
        if reset_page:
            self._supply_page = 1
        page_size = max(1, self._supply_page_size)
        search = self._supply_search_term.strip() or None
        family_id = self._current_supply_family_id()
        order_by = getattr(self, "_supply_order_by", None)
        signature: tuple[int, int, str | None, str | None, str | None]
        if family_id:
            signature = (self._supply_page, page_size, search, family_id, order_by)
            if signature == self._supply_page_signature and not force:
                cache_signature = getattr(self, "_supply_filtered_catalog_signature", None)
                if cache_signature == (family_id, search, order_by):
                    self._supply_search_perf.mark_apply_started(
                        source="family-filter-cache",
                        family_id=family_id,
                    )
                    self._set_supply_family_loading(False)
                    self._refresh_supply_filtered_catalog_page()
                    self._supply_search_perf.finish(
                        result="success",
                        rows=len(getattr(self, "_supply_rows_all", [])),
                        total=self._supply_total_count_source,
                    )
                    return
            self._supply_page_signature = signature
            cache_signature = getattr(self, "_supply_filtered_catalog_signature", None)
            if cache_signature == (family_id, search, order_by) and not force:
                self._supply_search_perf.mark_apply_started(
                    source="family-filter-cache",
                    family_id=family_id,
                )
                self._set_supply_family_loading(False)
                self._refresh_supply_filtered_catalog_page()
                self._supply_search_perf.finish(
                    result="success",
                    rows=len(getattr(self, "_supply_rows_all", [])),
                    total=self._supply_total_count_source,
                )
                return
            if not force:
                self._supply_search_perf.update_metadata(
                    source="family-base-cache",
                    family_id=family_id,
                )
                self._supply_search_perf.mark_apply_started()
            if not force and self._apply_supply_family_filter_from_base_catalog(
                family_id=family_id,
                search=search,
            ):
                self._supply_search_perf.finish(
                    result="success",
                    rows=len(getattr(self, "_supply_rows_all", [])),
                    total=self._supply_total_count_source,
                )
                return

            start = time.perf_counter()
            self._supply_search_perf.mark_request_started(
                source="family-fallback-remote",
                family_id=family_id,
                page=self._supply_page,
                page_size=page_size,
                search=search or "",
            )
            self._dispose_supply_catalog_query()
            self._supply_page_items = []
            self._supply_total_count_source = 0
            self._supply_catalog_loading = True
            self._set_supply_rows([], total=0)
            self._supply_catalog_request_id += 1
            request_id = self._supply_catalog_request_id
            self._set_supply_family_loading(True)
            log.debug(
                "Supply family fallback start page=%s size=%s search=%s family=%s",
                self._supply_page,
                page_size,
                search or "-",
                family_id,
            )
            task = asyncio.create_task(
                self._load_supply_filtered_catalog(
                    family_id=family_id,
                    search=search,
                    request_id=request_id,
                    started_at=start,
                )
            )
            self._supply_catalog_task = task
            task.add_done_callback(
                lambda current_task: current_task.exception()
                if not current_task.cancelled() and current_task.done()
                else None
            )
            return

        self._supply_family_base_signature = None
        self._supply_family_base_loaded = False
        self._supply_family_base_items = []
        self._supply_filtered_catalog_signature = None
        self._supply_filtered_catalog_items = []
        self._set_supply_family_loading(False)
        signature = (self._supply_page, page_size, search, family_id, order_by)
        if signature == self._supply_page_signature and not force:
            current_query = getattr(self, "_supply_catalog_query", None)
            if not (current_query is None or getattr(current_query, "error", None) is not None):
                return
        self._supply_page_signature = signature
        self._supply_catalog_loading = True
        start = time.perf_counter()
        self._supply_search_perf.mark_request_started(
            source="remote",
            family_id=family_id or "",
            page=self._supply_page,
            page_size=page_size,
            search=search or "",
        )
        log.debug(
            "Supply page fetch start page=%s size=%s search=%s family=%s",
            self._supply_page,
            page_size,
            search or "-",
            family_id or "-",
        )

        self._dispose_supply_catalog_query()
        query = use_product_list_page_query(
            page=self._supply_page - 1,
            page_size=page_size,
            family_id=family_id,
            search=search,
            order_by=order_by,
        )
        self._supply_catalog_query = query
        self._supply_catalog_request_id += 1
        request_id = self._supply_catalog_request_id
        if hasattr(parent, "queries"):
            parent.queries.append(query)
        last_update_signature: tuple[object, ...] | None = None

        def _is_active_request() -> bool:
            return (
                request_id == self._supply_catalog_request_id
                and self._supply_catalog_query is query
            )

        def _page_update_signature(data: SupplyProductListPageData) -> tuple[object, ...]:
            return (
                data.count,
                data.next_token,
                data.previous_token,
                tuple(getattr(item, "id", None) for item in data.results),
            )

        def _on_update(data: SupplyProductListPageData | None) -> None:
            nonlocal last_update_signature
            if not _is_active_request():
                return
            self._supply_search_perf.mark_apply_started(stage="query_updated")
            if data is None:
                self._supply_catalog_loading = False
                self._supply_catalog_loaded_once = True
                self._supply_page_items = []
                self._supply_total_count_source = 0
                self._set_supply_rows([], total=0)
                self._set_supply_family_loading(False)
                self._supply_search_perf.finish(result="success", rows=0, total=0, empty=True)
                elapsed = time.perf_counter() - start
                log.debug("Supply page loaded in %.2fs (empty)", elapsed)
                return
            update_signature = _page_update_signature(data)
            if update_signature == last_update_signature:
                return
            last_update_signature = update_signature
            self._supply_catalog_loading = False
            self._supply_catalog_loaded_once = True
            self._supply_page_items = list(data.results)
            self._supply_total_count_source = (
                data.count if isinstance(data.count, int) else len(self._supply_page_items)
            )
            total_pages = max(1, math.ceil(self._supply_total_count_source / page_size))
            if self._supply_page > total_pages:
                self._supply_page = total_pages
                self._supply_page_signature = None
                self._fetch_supply_page(force=True)
                return
            rows = self._supply_rows_from_products(self._supply_page_items, family_id=family_id)
            self._set_supply_rows(rows, total=self._supply_total_count_source)
            self._set_supply_family_loading(False)
            self._supply_search_perf.finish(
                result="success",
                rows=len(rows),
                total=self._supply_total_count_source,
            )
            elapsed = time.perf_counter() - start
            log.debug(
                "Supply page loaded in %.2fs (rows=%s total=%s)",
                elapsed,
                len(rows),
                self._supply_total_count_source,
            )

        def _on_failed(error: Exception) -> None:
            if not _is_active_request():
                return
            self._supply_search_perf.mark_apply_started(stage="query_failed")
            if isinstance(error, ServiceHTTP) and error.status_code == 401:
                self._supply_search_perf.finish(result="error", error="ServiceHTTP401")
                return
            self._supply_page_signature = None
            self._supply_catalog_loading = False
            self._set_supply_family_loading(False)
            show_snack_label(parent, f"⚠️ Error al cargar catálogo: {error}", "error")
            self._supply_search_perf.finish(
                result="error",
                error=type(error).__name__,
            )
            elapsed = time.perf_counter() - start
            log.debug("Supply page failed in %.2fs: %s", elapsed, error)

        query.updated.connect(_on_update)
        query.failed.connect(_on_failed)
        self._supply_catalog_query_callbacks = {
            "updated": _on_update,
            "failed": _on_failed,
        }

    def _reindex_supply_rows(self) -> None:
        self._supply_index_by_product = {}
        for idx, row in enumerate(self._supply_rows_all):
            if row.product_id is not None:
                try:
                    key = int(row.product_id)
                except (TypeError, ValueError):
                    continue
                self._supply_index_by_product[key] = idx

    @Slot(object)  # type: ignore[arg-type]
    def _on_supply_search_changed(self, text: str) -> None:
        """Called on every keystroke; restarts debounce timer."""
        self._supply_search_perf.on_input_changed(text)
        self._supply_search_timer.stop()
        self._supply_search_timer.start()

    @Slot()
    def _on_supply_search_debounced(self) -> None:
        """Called after debounce delay; triggers server-side search."""
        new_term = self.supply_search_input.text().strip()
        if new_term == self._supply_search_term:
            return
        self._supply_search_perf.on_debounce_fired(new_term)
        self._supply_search_term = new_term
        self._supply_page = 1
        # Trigger refetch with new search term
        self._trigger_supply_search_refresh()

    def _trigger_supply_search_refresh(self) -> None:
        """Refresh catalog data with current search term via API."""
        self._fetch_supply_page(reset_page=True)

    async def _refresh_supply_with_search(self) -> None:
        """Async method to refresh supply data with server-side search."""
        self._fetch_supply_page(reset_page=True)

    @Slot(object)  # type: ignore[arg-type]
    def _on_supply_family_changed(self, _: int) -> None:
        self._apply_supply_filters_supply(reset_page=True)

    @Slot()
    def _on_supply_selection_changed(self, *_: object) -> None:
        selection = self.supply_table.selectionModel()
        if selection is None or not selection.hasSelection():
            self._supply_selected_id = None
            return
        indexes = selection.selectedRows()
        if not indexes:
            self._supply_selected_id = None
            return
        row = self.supply_table_model.row_at(indexes[0].row())
        self._supply_selected_id = (
            int(row.product_id) if row and row.product_id is not None else None
        )

    @Slot(object)  # type: ignore[arg-type]
    def _on_supply_row_activated(self, index: QModelIndex) -> None:
        row = self.supply_table_model.row_at(index.row())
        if not row or row.product_id is None:
            return
        parent = cast("MainWidget", self)
        show_snack_label(parent, f"ID seleccionado: {row.product_id}", "info")

    def _reset_supply_form(self) -> None:
        self.supply_barcode_textedit.set_value("")
        self.supply_name_textedit.set_value("")
        self.supply_amount_textedit.set_value("")
        self.supply_critical_textedit.set_value("")
        self.supply_manufacturer_textedit.set_value("")
        self.supply_alcohol_add_1_textedit.set_value("")
        self._clear_supply_attribute_fields()
        self.supply_category_dropdown.setCurrentIndex(-1)
        self._supply_selected_id = None
        self._sync_supply_qml_form_from_hidden("create")

    def _reset_supply_edit_form(self) -> None:
        self._dispose_supply_edit_query()
        self._supply_edit_product_id = None
        self._supply_edit_query_retry_attempted = False
        self._supply_edit_attribute_values = {}
        for name in (
            "supply_edit_name_textedit",
            "supply_edit_manufacturer_textedit",
            "supply_edit_quantity_textedit",
            "supply_edit_unit_textedit",
            "supply_edit_critical_textedit",
        ):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.set_value("")
        combo = getattr(self, "supply_edit_family_combo", None)
        if isinstance(combo, QComboBox):
            try:
                combo.blockSignals(True)
                combo.setCurrentIndex(-1)
            except RuntimeError:
                pass
            finally:
                try:
                    combo.blockSignals(False)
                except RuntimeError:
                    pass
        self._clear_supply_edit_attribute_fields()
        self._set_supply_edit_inputs_enabled(True)
        if isinstance(self.supply_edit_save_button, LoadingButton):
            try:
                self.supply_edit_save_button.stop()
            except Exception:
                pass
            self.supply_edit_save_button.setEnabled(False)
        self._sync_supply_qml_form_from_hidden("edit")

    def _dispose_supply_edit_query(self) -> None:
        query = getattr(self, "_supply_edit_query", None)
        if query is None:
            return
        try:
            query.updated.disconnect(self._on_supply_edit_query_updated)
        except Exception:
            pass
        try:
            query.failed.disconnect(self._on_supply_edit_query_failed)
        except Exception:
            pass
        try:
            query.dispose()
        except Exception:
            pass
        self._supply_edit_query = None

    def _begin_supply_edit(self, product_id: int) -> None:
        parent = cast("MainWidget", self)
        if not parent._can_write_registry():
            show_snack_label(parent, "No tienes permisos para editar insumos.", "error")
            return
        self._reset_supply_edit_form()
        self._supply_edit_query_retry_attempted = False
        self._supply_edit_product_id = product_id
        preview = self._get_supply_product_preview(product_id)
        if preview is not None:
            self._populate_supply_edit_preview(preview)
        self._show_supply_edit_panel()
        self._open_supply_overlay()
        self._set_supply_edit_inputs_enabled(False)
        self.supply_edit_save_button.setEnabled(False)
        self._sync_supply_qml_form_from_hidden("edit")
        self._request_supply_edit_product(product_id)

    def _request_supply_edit_product(self, product_id: int) -> None:
        self._dispose_supply_edit_query()
        query = use_get_product_query(product_id)
        self._supply_edit_query = query
        query.updated.connect(self._on_supply_edit_query_updated)
        query.failed.connect(self._on_supply_edit_query_failed)

    def _get_supply_product_preview(self, product_id: int) -> SupplyProductListItemData | None:
        for item in self._supply_page_items:
            if getattr(item, "id", None) == product_id:
                return item
        return None

    def _populate_supply_edit_preview(
        self, product: SupplyProductListItemData | Mapping[str, object]
    ) -> None:
        self._populate_supply_edit_form(product)
        self._set_supply_edit_inputs_enabled(False)
        self.supply_edit_save_button.setEnabled(False)
        self._sync_supply_qml_form_from_hidden("edit")

    @Slot(object)  # type: ignore[arg-type]
    def _on_supply_edit_query_updated(
        self, product: SupplyProductData | Mapping[str, object]
    ) -> None:
        if self._supply_edit_product_id is None:
            return
        parent = cast("MainWidget", self)
        self._supply_edit_query_retry_attempted = False
        self._populate_supply_edit_form(product)
        self._set_supply_edit_inputs_enabled(True)
        self.supply_edit_save_button.setEnabled(parent._can_write_registry())
        self._sync_supply_qml_form_from_hidden("edit")
        self._show_supply_edit_panel()

    @Slot(object)  # type: ignore[arg-type]
    def _on_supply_edit_query_failed(self, error: Exception) -> None:
        product_id = self._supply_edit_product_id
        if (
            product_id is not None
            and not self._supply_edit_query_retry_attempted
            and self._should_retry_supply_edit_query(error)
        ):
            self._supply_edit_query_retry_attempted = True
            try:
                key_id = SupplyKey.product(product_id).id
                etag_store.clear(key_id)
            except Exception:
                pass
            self._request_supply_edit_product(product_id)
            return
        parent = cast("MainWidget", self)
        show_snack_label(parent, f"⚠️ Error al cargar el insumo: {error}", "error")
        self.supply_edit_save_button.setEnabled(False)
        self._set_supply_edit_inputs_enabled(False)
        self._dispose_supply_edit_query()
        self._sync_supply_qml_form_from_hidden("edit")

    @staticmethod
    def _should_retry_supply_edit_query(error: Exception) -> bool:
        if isinstance(error, ServiceHTTP) and getattr(error, "status_code", None) == 304:
            return True
        message = str(error)
        if "Expecting value" in message or "Expecting valu" in message:
            return True
        return isinstance(error, ValueError)

    @staticmethod
    def _should_retry_supply_edit_mutation(error: BaseException | None) -> bool:
        if not isinstance(error, ServiceHTTP):
            return False
        return error.status_code in (412, 428)

    def _populate_supply_edit_form(
        self,
        product: SupplyProductData | SupplyProductListItemData | Mapping[str, object],
    ) -> None:
        data: Mapping[str, object]
        if isinstance(product, MappingABC):
            data = {str(key): value for key, value in product.items()}
        else:
            data = cast(Mapping[str, object], vars(product))
        name = str(data.get("name") or "")
        manufacturer = str(data.get("manufacturer") or "")
        unit = str(data.get("unit") or "")
        quantity_value = data.get("quantity")
        quantity = ""
        if isinstance(quantity_value, (int, float)) and not isinstance(quantity_value, bool):
            quantity = str(int(quantity_value))
        elif quantity_value not in (None, ""):
            quantity = str(quantity_value)
        critical_qty_value = data.get("critical_qty")
        critical_qty = ""
        if isinstance(critical_qty_value, (int, float)) and not isinstance(
            critical_qty_value, bool
        ):
            critical_qty = str(int(critical_qty_value))
        elif critical_qty_value not in (None, ""):
            critical_qty = str(critical_qty_value)
        family_id_obj = data.get("family_id")
        family_id = str(family_id_obj) if family_id_obj not in (None, "") else None
        attributes_obj = data.get("attributes")
        if not isinstance(attributes_obj, MappingABC) and hasattr(product, "attributes"):
            attributes_obj = getattr(product, "attributes")
        attribute_values: dict[str, object] = {}
        if isinstance(attributes_obj, MappingABC):
            for key, value in attributes_obj.items():
                key_str = str(key)
                attribute_values[key_str] = value
        self._supply_edit_attribute_values = attribute_values
        self.supply_edit_name_textedit.set_value(name)
        self.supply_edit_manufacturer_textedit.set_value(manufacturer)
        self.supply_edit_quantity_textedit.set_value(quantity)
        self.supply_edit_unit_textedit.set_value(unit)
        self.supply_edit_critical_textedit.set_value(critical_qty)
        self._select_supply_edit_family(family_id)
        self._sync_supply_qml_form_from_hidden("edit")

    def _select_supply_edit_family(self, family_id: str | None) -> None:
        combo = getattr(self, "supply_edit_family_combo", None)
        if not isinstance(combo, QComboBox):
            self._render_supply_edit_attribute_fields(family_id)
            return
        target_index = -1
        if family_id:
            for idx in range(combo.count()):
                data = combo.itemData(idx)
                data_id = str(data) if data not in (None, "") else None
                if data_id == family_id:
                    target_index = idx
                    break
        try:
            combo.blockSignals(True)
            combo.setCurrentIndex(target_index if target_index >= 0 else -1)
        except RuntimeError:
            pass
        finally:
            try:
                combo.blockSignals(False)
            except RuntimeError:
                pass
        if target_index >= 0:
            self._render_supply_edit_attribute_fields(family_id)
        else:
            self._render_supply_edit_attribute_fields(None)

    def _collect_supply_edit_attribute_values(
        self,
    ) -> tuple[dict[str, object], list[str]]:
        widgets = self._supply_edit_attribute_widgets
        definitions = self._supply_edit_active_attribute_definitions
        if not definitions or not widgets:
            return {}, []
        values: dict[str, object] = {}
        errors: list[str] = []
        for definition in definitions:
            widget = widgets.get(definition.key)
            if widget is None:
                continue
            text = widget.value().strip()
            if not text:
                if definition.required:
                    errors.append(f"{definition.label} es obligatorio")
                continue
            try:
                values[definition.key] = _coerce_attribute_value(text, definition.field_type)
            except ValueError:
                errors.append(f"{definition.label} tiene un formato inválido")
        return values, errors

    def _supply_product_key_id(self, product_id: int) -> str:
        return SupplyKey.product(product_id).id

    async def _ensure_supply_edit_product_etag(
        self, product_id: int, *, force: bool = False
    ) -> None:
        key_id = self._supply_product_key_id(product_id)
        if not force and etag_store.get(key_id):
            return
        await self._prefetch_supply_product_etag(product_id, key_id=key_id, force=force)

    async def _prefetch_supply_product_etag(
        self, product_id: int, *, key_id: str, force: bool
    ) -> None:
        repo = get_supply_repository()
        if force:
            etag_store.clear(key_id)
        token = set_etag_key_id(key_id)
        try:
            await repo.get_product(product_id)
        except NotModified:
            pass
        finally:
            reset_etag_key_id(token)

    def _collect_supply_edit_payload(
        self,
    ) -> tuple[int, SupplyProductUpdateRequest] | None:
        product_id = self._supply_edit_product_id
        parent = cast("MainWidget", self)
        if product_id is None:
            show_snack_label(parent, "⚠️ Selecciona un insumo para editar", "error")
            return None
        name = self.supply_edit_name_textedit.value().strip()
        manufacturer = self.supply_edit_manufacturer_textedit.value().strip()
        quantity_raw = self.supply_edit_quantity_textedit.value().strip()
        unit = self.supply_edit_unit_textedit.value().strip()
        critical_qty_raw = self.supply_edit_critical_textedit.value().strip()
        errors: list[str] = []
        if not name:
            errors.append("Nombre es obligatorio")
        if not manufacturer:
            errors.append("Fabricante es obligatorio")
        if not quantity_raw:
            errors.append("Cantidad base es obligatoria")
        try:
            quantity = int(quantity_raw)
        except ValueError:
            errors.append("Cantidad base debe ser numérica")
            quantity = 0
        critical_qty: int | None = None
        if critical_qty_raw:
            try:
                critical_qty = int(critical_qty_raw)
            except ValueError:
                errors.append("Stock mínimo debe ser numérico")
            else:
                if critical_qty < 0:
                    errors.append("Stock mínimo debe ser mayor o igual a 0")
        attr_values, attr_errors = self._collect_supply_edit_attribute_values()
        errors.extend(attr_errors)
        if errors:
            show_snack_label(parent, " | ".join(errors), "error")
            return None
        payload: SupplyProductUpdateRequest = {
            "name": name,
            "manufacturer": manufacturer,
            "quantity": quantity,
            "unit": unit or "",
            "critical_qty": critical_qty,
        }
        if attr_values:
            payload["attributes"] = attr_values
        combo = getattr(self, "supply_edit_family_combo", None)
        if isinstance(combo, QComboBox):
            family_data = combo.currentData()
            if family_data not in (None, ""):
                payload["family_id"] = str(family_data)
        return product_id, payload

    async def _submit_supply_edit(self) -> bool:
        parent = cast("MainWidget", self)
        if not parent._can_write_registry():
            show_snack_label(parent, "No tienes permisos para editar insumos.", "error")
            return False
        bundle = self._collect_supply_edit_payload()
        if bundle is None:
            return False
        product_id, payload = bundle
        button = self.supply_edit_save_button
        button.setEnabled(False)
        button.start()
        mutation = use_update_product_mutation()
        try:
            await self._ensure_supply_edit_product_etag(product_id)
            await mutation.mutate((product_id, payload))
            if self._should_retry_supply_edit_mutation(mutation.error):
                await self._ensure_supply_edit_product_etag(product_id, force=True)
                mutation = use_update_product_mutation()
                await mutation.mutate((product_id, payload))
        except Exception as err:  # noqa: BLE001
            show_snack_label(parent, f"⚠️ Error al preparar actualización: {err}", "error")
            return False
        finally:
            button.stop()
            button.setEnabled(True)
        if mutation.error is not None:
            show_snack_label(parent, f"⚠️ Error al actualizar: {mutation.error}", "error")
            return False
        if mutation.data is not None:
            self._upsert_supply_row_from_product(mutation.data)
            show_snack_label(parent, "✅ Insumo actualizado", "success")
        self._reset_supply_edit_form()
        self._close_supply_overlay()
        return True

    @qasync.asyncSlot()
    async def _on_supply_edit_submit(self) -> None:
        await self._submit_supply_edit()

    def _upsert_supply_row_from_product(
        self,
        product: SupplyProductResponse | Mapping[str, object],
        *,
        prefer_front: bool = False,
    ) -> None:
        data: Mapping[str, object] = product
        product_id_raw = data.get("id")
        if not isinstance(product_id_raw, (str, int)):
            return
        try:
            product_id = int(product_id_raw)
        except (TypeError, ValueError):
            return
        family_id = data.get("family_id")
        family_id_str = str(family_id) if family_id is not None else None
        family_name = self._supply_families.get(family_id_str or "", "—")
        identifiers_raw = data.get("identifiers")
        barcode: Optional[str] = None
        if isinstance(identifiers_raw, Sequence):
            for identifier in identifiers_raw:
                if not isinstance(identifier, MappingABC):
                    continue
                if identifier.get("kind") == "EXTERNAL":
                    barcode = str(identifier.get("value") or "")
                    break
        sku = str(data.get("sku", "") or "")
        row = SupplyRow(
            product_id=product_id,
            name=str(data.get("name", "")),
            family_id=family_id_str,
            family_name=str(family_name or "—"),
            sku=sku,
            critical_qty=cast(Optional[int], data.get("critical_qty")),
            barcode=str(barcode or "") if barcode else "",
            state_labels=[ALERT_NONE],
        )
        existing_index = self._supply_index_by_product.get(product_id)
        if existing_index is not None and 0 <= existing_index < len(self._supply_rows_all):
            self._supply_rows_all[existing_index] = row
        elif prefer_front:
            self._supply_rows_all.insert(0, row)
        else:
            self._supply_rows_all.append(row)
        self._reindex_supply_rows()
        self._fetch_supply_page(force=True)


def _setup_placeholders(parent: "MainWidget") -> None:
    parent.supply_barcode_textedit.set_placeholder_text("Identificador externo (opcional)")
    parent.supply_name_textedit.set_placeholder_text("Nombre del producto")
    parent.supply_amount_textedit.set_placeholder_text("Cantidad base")
    parent.supply_critical_textedit.set_placeholder_text("Stock mínimo (opcional)")
    parent.supply_manufacturer_textedit.set_placeholder_text("Fabricante")
    parent.supply_alcohol_add_1_textedit.set_placeholder_text("Unidad (caja, frasco, etc.)")


def _configure_supply_fields(parent: "MainWidget") -> None:
    parent.supply_alcohol_add_1_textedit.show()
    for name in (
        "supply_batch_textedit",
        "supply_extra_add_1_textedit",
        "supply_extra_add_2_textedit",
        "supply_alcohol_add_2_textedit",
        "supply_calendar_input1",
        "supply_calendar_input2",
        "supply_calendar_input3",
        "supply_indefinite_button",
    ):
        widget = getattr(parent, name, None)
        if widget is not None:
            widget.hide()


def init_supply_tab(parent: "MainWidget") -> None:
    _setup_placeholders(parent)
    _configure_supply_fields(parent)

    parent.supply_scan_button.setText("Escanear")

    parent.supply_category_dropdown.blockSignals(True)
    parent.supply_category_dropdown.clear()
    parent.supply_category_dropdown.setPlaceholderText("— Selecciona familia —")
    parent.supply_category_dropdown.blockSignals(False)

    if hasattr(parent, "_on_supply_family_selection_changed"):
        parent._on_supply_family_selection_changed()
    parent.theme_manager.theme_changed.connect(parent._on_supply_theme_changed)
    parent._on_supply_theme_changed(parent.theme_manager.theme)
    parent.destroyed.connect(lambda: parent._dispose_supply_edit_query())
    parent.destroyed.connect(lambda: parent._dispose_supply_families_query())
    parent.destroyed.connect(lambda: parent._dispose_supply_catalog_query())
    parent.ensure_supply_queries_started()


def _coerce_attribute_value(raw: str, field_type: str) -> object:
    kind = (field_type or "string").lower()
    text = raw.strip()
    if kind in {"number", "float", "double"}:
        normalized = text.replace(",", ".")
        return float(normalized)
    if kind in {"integer", "int"}:
        normalized = text.replace(",", "")
        return int(normalized)
    if kind in {"boolean", "bool"}:
        lowered = text.lower()
        if lowered in {"true", "1", "si", "sí", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
        raise ValueError("invalid boolean")
    return text


def _collect_dynamic_attribute_values(
    parent: "MainWidget",
) -> tuple[dict[str, object], list[str]]:
    widgets = getattr(parent, "_supply_attribute_widgets", {})
    definitions = getattr(parent, "_supply_active_attribute_definitions", [])
    if not isinstance(definitions, list) or not isinstance(widgets, dict):
        return {}, []
    values: dict[str, object] = {}
    errors: list[str] = []
    for definition in definitions:
        widget = widgets.get(definition.key)
        if widget is None:
            continue
        text = widget.value().strip()
        if not text:
            if definition.required:
                errors.append(f"{definition.label} es obligatorio")
            continue
        try:
            values[definition.key] = _coerce_attribute_value(text, definition.field_type)
        except ValueError:
            errors.append(f"{definition.label} tiene un formato inválido")
    return values, errors


def _collect_payload(parent: "MainWidget") -> SupplyProductCreateRequest | None:
    name = parent.supply_name_textedit.value().strip()
    family_id = parent.supply_category_dropdown.currentData()
    unit = parent.supply_alcohol_add_1_textedit.value().strip()
    quantity_raw = parent.supply_amount_textedit.value().strip()
    critical_qty_raw = parent.supply_critical_textedit.value().strip()
    manufacturer = parent.supply_manufacturer_textedit.value().strip()
    identifier = parent.supply_barcode_textedit.value().strip()

    errors: list[str] = []
    if not name:
        errors.append("Nombre es obligatorio")
    if family_id is None:
        errors.append("Selecciona una familia")
    if not manufacturer:
        errors.append("Fabricante es obligatorio")
    if not quantity_raw:
        errors.append("Cantidad base es obligatoria")

    try:
        quantity = int(quantity_raw)
    except ValueError:
        errors.append("Cantidad base debe ser numérica")
        quantity = 0
    critical_qty: int | None = None
    if critical_qty_raw:
        try:
            critical_qty = int(critical_qty_raw)
        except ValueError:
            errors.append("Stock mínimo debe ser numérico")
        else:
            if critical_qty < 0:
                errors.append("Stock mínimo debe ser mayor o igual a 0")
    dynamic_attributes, dynamic_errors = _collect_dynamic_attribute_values(parent)
    errors.extend(dynamic_errors)

    if errors:
        show_snack_label(parent, " | ".join(errors), "error")
        return None

    payload: SupplyProductCreateRequest = {
        "name": name,
        "family_id": family_id,
        "manufacturer": manufacturer,
        "quantity": quantity,
        "unit": unit or "",
        "critical_qty": critical_qty,
        "attributes": dict(dynamic_attributes),
    }

    if identifier:
        payload["identifiers"] = [
            {
                "kind": "EXTERNAL",
                "value": identifier,
            }
        ]

    return payload


def _reset_form(parent: "MainWidget") -> None:
    if hasattr(parent, "_reset_supply_form"):
        parent._reset_supply_form()
        return
    parent.supply_barcode_textedit.set_value("")
    parent.supply_name_textedit.set_value("")
    parent.supply_amount_textedit.set_value("")
    parent.supply_critical_textedit.set_value("")
    parent.supply_manufacturer_textedit.set_value("")
    parent.supply_alcohol_add_1_textedit.set_value("")
    if hasattr(parent, "_clear_supply_attribute_fields"):
        parent._clear_supply_attribute_fields()
    else:
        widgets = getattr(parent, "_supply_attribute_widgets", None)
        if isinstance(widgets, dict):
            for widget in widgets.values():
                try:
                    widget.set_value("")
                except AttributeError:
                    continue
    parent.supply_category_dropdown.setCurrentIndex(-1)


def scan_bar(parent: "MainWidget") -> None:
    from gui.components.atom import CameraManager

    modal_manager = CameraManager(parent)

    def _on_barcode_scanned(barcode: str, main_widget: "MainWidget") -> None:
        main_widget.supply_barcode_textedit.set_value(barcode)
        if hasattr(main_widget, "_sync_supply_qml_form_from_hidden"):
            try:
                main_widget._sync_supply_qml_form_from_hidden("create")
            except Exception:
                pass

    modal_manager.set_callback(_on_barcode_scanned)
    modal_manager.open_modal()


async def _submit_supply_impl(parent: "MainWidget") -> bool:
    if not parent._can_write_registry():
        show_snack_label(parent, "No tienes permisos para crear insumos.", "error")
        return False
    payload = _collect_payload(parent)
    if payload is None:
        return False

    mutation = use_create_product_mutation()
    parent.supply_register_button.setEnabled(False)
    if hasattr(parent, "supply_save_button"):
        parent.supply_save_button.setEnabled(False)
    try:
        await mutation.mutate(payload)
    except Exception:  # noqa: BLE001
        raise
    finally:
        parent.supply_register_button.setEnabled(True)
        if hasattr(parent, "supply_save_button"):
            parent.supply_save_button.setEnabled(True)

    if mutation.error is not None:
        show_snack_label(parent, f"⚠️ Error al registrar: {mutation.error}", "error")
        return False

    show_snack_label(parent, f"✅ Producto creado: {payload['name']}", "success")
    _reset_form(parent)
    if hasattr(parent, "on_supply_created"):
        parent.on_supply_created(payload, getattr(mutation, "data", None))
    return True


@qasync.asyncSlot()
async def submit_supply(parent: "MainWidget") -> None:
    await _submit_supply_impl(parent)
