from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING, Optional, cast

from PySide6.QtCore import QByteArray, QModelIndex, QPersistentModelIndex, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QLayout,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QSystemTrayIcon,
    QTableView,
    QTableWidget,
    QWidget,
)

from constants import COLORS
from data_platform.types.supply import SupplyItem
from gui.data_models import ExpiringItemData, InventoryItemData
from gui.style.theme import THEMES, ThemeDefinition

if TYPE_CHECKING:
    from gui.app import MainWidget
    from gui.style.theme import ThemeName

DATE_OUTPUT_FORMAT = "%d-%m-%Y"
_SYSTEM_TRAY_ICON: QSystemTrayIcon | None = None
log = logging.getLogger(__name__)


class FocusFrameItemDelegate(QStyledItemDelegate):
    """Paint a high-contrast focus frame for the current cell and suppress native focus."""

    def __init__(
        self,
        table: QTableView | QTableWidget,
        *,
        theme: ThemeDefinition | "ThemeName" = "dark",
    ) -> None:
        super().__init__(table)
        self._table = table
        self._primary = QColor("#38BDF8")
        self._contrast = QColor("#FFFFFF")
        self._fill = QColor("#38BDF8")
        self.set_theme(theme)

    def set_theme(self, theme: ThemeDefinition | "ThemeName") -> None:
        theme_def = THEMES[theme] if isinstance(theme, str) else theme
        self._primary = QColor(theme_def.colors.accent)
        self._contrast = QColor("#FFFFFF" if theme_def.is_dark else "#000000")
        self._fill = QColor(theme_def.colors.accent)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        adjusted = QStyleOptionViewItem(option)
        adjusted.state &= ~QStyle.StateFlag.State_HasFocus
        if self._is_checkbox_highlighted(index):
            adjusted.state |= QStyle.StateFlag.State_Selected
        super().paint(painter, adjusted, index)

        if index != self._table.currentIndex():
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = option.rect.adjusted(1, 1, -1, -1)
        inner = option.rect.adjusted(2, 2, -2, -2)
        if outer.width() <= 0 or outer.height() <= 0 or inner.width() <= 0 or inner.height() <= 0:
            painter.restore()
            return

        fill = QColor(self._fill)
        fill.setAlpha(26)

        painter.setPen(QPen(self._contrast, 1.0))
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(outer), 4, 4)

        painter.setPen(QPen(self._primary, 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(inner), 4, 4)
        painter.restore()

    def _is_checkbox_highlighted(
        self,
        index: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        model = self._table.model()
        if model is None:
            return False
        is_row_highlighted = getattr(model, "is_row_highlighted", None)
        if not callable(is_row_highlighted):
            return False
        try:
            return bool(is_row_highlighted(index.row()))
        except Exception:
            return False


def install_focus_frame_item_delegate(
    table: QAbstractItemView,
    *,
    theme: ThemeDefinition | "ThemeName" = "dark",
) -> None:
    """Install the shared high-contrast focus frame delegate on a table view."""
    if not isinstance(table, (QTableView, QTableWidget)):
        return
    delegate = getattr(table, "_focus_frame_item_delegate", None)
    if isinstance(delegate, FocusFrameItemDelegate):
        delegate.set_theme(theme)
        return
    delegate = FocusFrameItemDelegate(table, theme=theme)
    setattr(table, "_focus_frame_item_delegate", delegate)
    table.setItemDelegate(delegate)


def update_focus_frame_item_delegate_theme(
    table: QAbstractItemView,
    theme: ThemeDefinition | "ThemeName",
) -> None:
    """Update focus-frame delegates already attached to a table and its columns."""
    if not isinstance(table, (QTableView, QTableWidget)):
        return

    seen: set[int] = set()
    delegates: list[FocusFrameItemDelegate] = []

    default_delegate = table.itemDelegate()
    if isinstance(default_delegate, FocusFrameItemDelegate):
        delegates.append(default_delegate)
        seen.add(id(default_delegate))

    model = table.model()
    column_count = model.columnCount() if model is not None else 0
    for column in range(column_count):
        column_delegate = table.itemDelegateForColumn(column)
        if not isinstance(column_delegate, FocusFrameItemDelegate):
            continue
        delegate_id = id(column_delegate)
        if delegate_id in seen:
            continue
        seen.add(delegate_id)
        delegates.append(column_delegate)

    for delegate in delegates:
        delegate.set_theme(theme)

    table.viewport().update()


def get_resource(relative_path: str) -> str:
    base_path: str | None = None
    if getattr(sys, "frozen", False):
        base_path = cast(str | None, getattr(sys, "_MEIPASS", None))
        if not base_path:
            base_path = os.path.dirname(sys.executable)
    if not base_path:
        base_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    return os.path.join(base_path, relative_path).replace("\\", "/")


def format_rut(value: str) -> str:
    cleaned = clean_rut(value)
    if not cleaned:
        return ""
    body, dv = cleaned[:-1], cleaned[-1].upper()
    reversed_body = "".join(reversed(body))
    parts = [reversed_body[i : i + 3] for i in range(0, len(reversed_body), 3)]
    grouped = ".".join("".join(reversed(part)) for part in parts[::-1])
    return f"{grouped}-{dv}"


def format_license_key(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    parts = [cleaned[i : i + 5] for i in range(0, len(cleaned), 5)]
    return "-".join(parts)


def to_local(value: datetime | date | None) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime(DATE_OUTPUT_FORMAT)
    return value.strftime(DATE_OUTPUT_FORMAT)


def parse_iso_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def ddmmyyyy_to_iso(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if not value or value.lower() == "sin caducidad":
        return None
    try:
        dt = datetime.strptime(value, "%d-%m-%Y")
        return dt.date().isoformat()
    except ValueError:
        return None


def show_snack_label(parent: "MainWidget", text: str, kind: str = "info", msec: int = 4000) -> None:
    background_color = COLORS[kind]
    parent.snack_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    parent.snack_label.setStyleSheet("border-radius:8px; padding:8px 12px; color:#e5e7eb;")
    parent.snack_label.setVisible(False)

    parent.snack_label.setText(text)
    parent.snack_label.setStyleSheet(
        f"background:{background_color}; color:#e5e7eb; border-radius:8px; padding:8px 12px;"
    )

    margin, height = 16, 38
    parent.snack_label.setGeometry(
        margin, parent.height() - height - margin, parent.width() - margin * 2, height
    )
    parent.snack_label.raise_()
    parent.snack_label.show()
    QTimer.singleShot(msec, parent.snack_label.hide)


def _system_tray_message_icon(kind: str) -> QSystemTrayIcon.MessageIcon:
    if kind == "error":
        return QSystemTrayIcon.MessageIcon.Critical
    if kind == "warning":
        return QSystemTrayIcon.MessageIcon.Warning
    return QSystemTrayIcon.MessageIcon.Information


def _get_notification_icon(parent: QWidget | None = None) -> QIcon:
    app = cast(QApplication | None, QApplication.instance())
    if parent is not None:
        icon = parent.windowIcon()
        if not icon.isNull():
            return icon
    if app is not None:
        icon = app.windowIcon()
        if not icon.isNull():
            return icon
        return app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
    return QIcon()


def _get_tray_icon(parent: QWidget | None = None) -> QSystemTrayIcon | None:
    global _SYSTEM_TRAY_ICON
    if not QSystemTrayIcon.isSystemTrayAvailable():
        return None
    if _SYSTEM_TRAY_ICON is None:
        tray_icon = QSystemTrayIcon(_get_notification_icon(parent), parent)
        tray_icon.setToolTip("Gommage Desktop")
        tray_icon.show()
        _SYSTEM_TRAY_ICON = tray_icon
    elif _SYSTEM_TRAY_ICON.icon().isNull():
        _SYSTEM_TRAY_ICON.setIcon(_get_notification_icon(parent))
    return _SYSTEM_TRAY_ICON


def _show_tray_notification(
    parent: QWidget | None,
    title: str,
    body: str,
    *,
    kind: str,
    timeout_msec: int,
) -> bool:
    tray_icon = _get_tray_icon(parent)
    if tray_icon is None:
        return False
    tray_icon.showMessage(
        title,
        body,
        _system_tray_message_icon(kind),
        timeout_msec,
    )
    return True


def _run_macos_notification(title: str, body: str) -> bool:
    if shutil.which("osascript") is None:
        return False
    title_arg = title.replace("\\", "\\\\").replace('"', '\\"')
    body_arg = body.replace("\\", "\\\\").replace('"', '\\"')
    script = f'display notification "{body_arg}" with title "{title_arg}"'
    result = subprocess.run(
        ["osascript", "-e", script],
        check=False,
        capture_output=True,
        timeout=5,
        text=True,
    )
    return result.returncode == 0


def _run_linux_notification(title: str, body: str, *, kind: str) -> bool:
    if shutil.which("notify-send") is None:
        return False
    urgency = "normal"
    if kind == "error":
        urgency = "critical"
    elif kind == "info":
        urgency = "low"
    result = subprocess.run(
        ["notify-send", "-a", "Gommage Desktop", "-u", urgency, title, body],
        check=False,
        capture_output=True,
        timeout=5,
        text=True,
    )
    return result.returncode == 0


def show_system_notification(
    parent: "MainWidget",
    title: str,
    body: str = "",
    *,
    kind: str = "info",
    fallback_msec: int = 5000,
) -> None:
    normalized_title = (title or "").strip() or "Nueva notificación"
    normalized_body = (body or "").strip()
    shown = False

    try:
        if sys.platform == "darwin":
            shown = _run_macos_notification(normalized_title, normalized_body or normalized_title)
        elif sys.platform.startswith("linux"):
            shown = _run_linux_notification(
                normalized_title, normalized_body or normalized_title, kind=kind
            )
        elif sys.platform == "win32":
            shown = _show_tray_notification(
                parent,
                normalized_title,
                normalized_body,
                kind=kind,
                timeout_msec=fallback_msec,
            )
    except Exception:
        shown = False

    if not shown:
        shown = _show_tray_notification(
            parent,
            normalized_title,
            normalized_body,
            kind=kind,
            timeout_msec=fallback_msec,
        )

    if not shown:
        log.warning("System notification unavailable: %s", normalized_title)


def set_table_columns_width(
    headers: list[str],
    header: QHeaderView,
    qtable: QTableView,
    stretchable_titles: set[str] | None = None,
    ratios: list[int] | None = None,
) -> None:
    if not headers:
        return
    if ratios:
        total_ratio = sum(ratios)
        available_width = max(
            qtable.viewport().width(), qtable.width(), qtable.geometry().width(), 600
        )
        if qtable.verticalScrollBar().isVisible():
            available_width = max(available_width - qtable.verticalScrollBar().width(), 300)
        min_width = 60
        widths: list[int] = []
        for ratio in ratios:
            target = max(int(available_width * ratio / total_ratio), min_width)
            widths.append(target)
        remaining = available_width - sum(widths)
        if remaining > 0:
            widths[-1] += remaining
        for idx, width in enumerate(widths):
            header.setSectionResizeMode(idx, QHeaderView.ResizeMode.Interactive)
            qtable.setColumnWidth(idx, width)
        return

    stretchable_titles = (
        {"Producto", "Ubicación", "Estado"} if stretchable_titles is None else stretchable_titles
    )
    stretchable_indices: list[int] = []
    for idx, title in enumerate(headers):
        header.setSectionResizeMode(idx, QHeaderView.ResizeMode.ResizeToContents)
        if title in stretchable_titles:
            stretchable_indices.append(idx)
    qtable.resizeColumnsToContents()
    stretchable_set = set(stretchable_indices)
    for idx in range(len(headers)):
        if idx in stretchable_set:
            header.setSectionResizeMode(idx, QHeaderView.ResizeMode.Stretch)
        else:
            header.setSectionResizeMode(idx, QHeaderView.ResizeMode.Interactive)


def clean_rut(rut: str) -> str:
    return re.sub(r"^0+|[^0-9kK]+", "", rut)


def validate_rut(rut: object) -> bool:
    if not isinstance(rut, str):
        return False
    if rut.startswith("0"):
        return False
    if not re.match(r"^0*(\d{1,3}(\.?\d{3})*)-?([\dkK])$", rut):
        return False

    rut = clean_rut(rut)
    t = int(rut[:-1].replace(".", ""))
    m = 0
    s = 1
    while t > 0:
        s = (s + (t % 10) * (9 - (m % 6))) % 11
        t //= 10
        m += 1

    v = str(s - 1) if s > 0 else "K"
    return v == rut[-1]


def parse_expiring_items(
    payload: Sequence[ExpiringItemData | SupplyItem],
) -> list[ExpiringItemData]:
    items: list[ExpiringItemData] = []
    for raw in payload:
        if isinstance(raw, ExpiringItemData):
            items.append(raw)
            continue
        items.append(
            ExpiringItemData(
                supply_id=raw.get("supply_id", 0),
                supply_name=raw.get("supply_name", ""),
                sku=raw.get("sku", ""),
                family_id=raw.get("family_id", ""),
                supply_qty=raw.get("supply_qty"),
                supply_unit=raw.get("supply_unit"),
                batch_id=raw.get("batch_id", 0),
                batch_code=raw.get("batch_code", ""),
                expiration_date=parse_iso_date(raw.get("expiration_date")),
                days_to_expire=raw.get("days_to_expire", 0),
                quantity=raw.get("quantity", 0),
                location_id=raw.get("location_id", 0),
                location_name=raw.get("location_name", ""),
                reserved_qty=raw.get("reserved_qty"),
            )
        )
    return items


def build_colored_svg_icon(
    asset: str, color: str, size: QSize, *, device_pixel_ratio: float = 1.0
) -> QIcon | None:
    """Render an SVG asset applying the provided color as its primary stroke/fill."""
    icon_path = get_resource(asset)
    try:
        with open(icon_path, "r", encoding="utf-8") as svg_file:
            svg_text = svg_file.read()
    except OSError:
        return None
    tinted = svg_text.replace("currentColor", color)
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


def build_help_outline_icon(
    color: str,
    size: QSize,
    *,
    device_pixel_ratio: float = 1.0,
) -> QIcon | None:
    """Render the help-outline icon tinting both strokes and the terminal circle."""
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


def tint_icon(icon: QIcon, color: str, size: QSize | None = None) -> QIcon | None:
    """Return a tinted copy of the provided icon without mutating the original."""
    if icon.isNull():
        return None
    target_size = size or icon.actualSize(QSize(32, 32))
    width = max(1, target_size.width())
    height = max(1, target_size.height())
    base = icon.pixmap(width, height)
    if base.isNull():
        return None
    tinted = QPixmap(base.size())
    tinted.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tinted)
    painter.drawPixmap(0, 0, base)
    mode = getattr(QPainter, "CompositionMode_SourceIn", None)
    if mode is not None:
        painter.setCompositionMode(mode)
    painter.fillRect(tinted.rect(), color)
    painter.end()
    return QIcon(tinted)


def parse_inventory_items(
    payload: Sequence[InventoryItemData | SupplyItem],
) -> list[InventoryItemData]:
    items: list[InventoryItemData] = []
    for raw in payload:
        if isinstance(raw, InventoryItemData):
            items.append(raw)
            continue
        items.append(
            InventoryItemData(
                id=raw.get("id", 0),
                supply_id=raw.get("supply_id", 0),
                supply_name=raw.get("supply_name", ""),
                sku=raw.get("sku", ""),
                family_id=raw.get("family_id", ""),
                supply_qty=raw.get("supply_qty"),
                supply_unit=raw.get("supply_unit"),
                critical_qty=raw.get("critical_qty"),
                batch_id=raw.get("batch_id", 0),
                quantity=raw.get("quantity", 0),
                location_id=raw.get("location_id", 0),
                location_name=raw.get("location_name"),
                batch_code=raw.get("batch_code"),
                expiration_date=parse_iso_date(raw.get("expiration_date")),
                days_to_expire=raw.get("days_to_expire"),
                reserved_qty=raw.get("reserved_qty"),
                is_critical=bool(raw.get("is_critical", False)),
            )
        )
    return items


def clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        child_layout = item.layout()
        if child_layout is not None:
            clear_layout(child_layout)


def clear_layout_no_delete(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
        child_layout = item.layout()
        if child_layout is not None:
            clear_layout_no_delete(child_layout)


def resolve_theme_name(widget: QWidget) -> "ThemeName":
    current: Optional[QWidget] = widget
    while current is not None:
        theme = getattr(current, "current_theme", None)
        if isinstance(theme, str) and theme in {"dark", "light"}:
            return cast("ThemeName", theme)
        current = current.parentWidget()
    return "light"
