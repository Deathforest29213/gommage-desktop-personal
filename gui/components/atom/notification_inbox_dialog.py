from __future__ import annotations

import logging
import sys
from datetime import datetime
from time import perf_counter
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QByteArray,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QMouseEvent, QPainterPath, QRegion
from PySide6.QtQuick import QQuickView
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

from data_platform.types.data_models import NotificationData, NotificationListData
from gui.style.theme import THEMES, ThemeDefinition, _resolve_font_family
from gui.utils import get_resource
from perf import is_enabled as app_perf_is_enabled
from perf import mark as app_perf_mark
from utils import QtSignal

if TYPE_CHECKING:
    from gui.app import MainWidget

log = logging.getLogger(__name__)


class _NotificationQmlBackdrop(QWidget):
    clicked = cast(QtSignal, Signal())

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("notificationQmlBackdrop")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._alpha = 0.0
        self._raw_color = "rgba(0, 0, 0, 0.42)"
        self._opacity_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity_effect)
        self._opacity_effect.setOpacity(0.0)
        self._apply_style()
        self.hide()

    def set_color(self, color: str) -> None:
        self._raw_color = color
        self._apply_style()

    def set_alpha(self, alpha: float) -> None:
        self._alpha = max(0.0, min(float(alpha), 1.0))
        self._opacity_effect.setOpacity(self._alpha)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.clicked.emit()
        event.accept()

    def _apply_style(self) -> None:
        color = QColor(self._raw_color)
        if not color.isValid():
            color = QColor(0, 0, 0, 107)
        rendered = color.name(QColor.NameFormat.HexArgb)
        self.setStyleSheet(f"#notificationQmlBackdrop {{ background: {rendered}; }}")


def _severity_label(severity: str) -> str:
    normalized = (severity or "").strip().lower()
    if normalized == "high":
        return "Alta"
    if normalized == "medium":
        return "Media"
    if normalized == "low":
        return "Baja"
    return "Informativa"


def _format_timestamp(value: datetime) -> str:
    months = (
        "ene",
        "feb",
        "mar",
        "abr",
        "may",
        "jun",
        "jul",
        "ago",
        "sep",
        "oct",
        "nov",
        "dic",
    )
    try:
        local_value = value.astimezone()
        now = datetime.now(local_value.tzinfo)
        day_delta = (now.date() - local_value.date()).days
        time_part = local_value.strftime("%H:%M")
        if day_delta == 0:
            return f"Hoy, {time_part}"
        if day_delta == 1:
            return f"Ayer, {time_part}"
        month = months[local_value.month - 1]
        if local_value.year == now.year:
            return f"{local_value.day} {month}, {time_part}"
        return f"{local_value.day} {month} {local_value.year}, {time_part}"
    except Exception:
        return "Sin fecha"


def _primary_action_label(item: NotificationData) -> str:
    if item.primary_action == "open_supply":
        return "Abrir insumo"
    if item.primary_action == "open_inventory_ingreso":
        return "Registrar ingreso"
    if item.primary_action == "open_inventory_transfer":
        return "Preparar transferencia"
    if item.primary_action == "open_inventory_analytics":
        return "Ver inventario"
    metadata_supply_id = item.metadata.get("supply_id")
    if isinstance(metadata_supply_id, (int, str)) or item.entity_type == "supply":
        return "Abrir insumo"
    if item.entity_type == "inventory_alert_snapshot" or item.kind == "inventory.alert_snapshot":
        return "Ver inventario"
    return ""


def _audit_action_label(item: NotificationData) -> str:
    if item.primary_action in {"open_inventory_ingreso", "open_inventory_transfer"}:
        return "Auditar alerta"
    return ""


class _NotificationQmlListModel(QAbstractListModel):
    IdRole = int(Qt.ItemDataRole.UserRole) + 1
    TitleRole = IdRole + 1
    BodyRole = IdRole + 2
    TimestampRole = IdRole + 3
    SeverityRole = IdRole + 4
    SeverityLabelRole = IdRole + 5
    UnreadRole = IdRole + 6
    PrimaryActionRole = IdRole + 7
    AuditActionRole = IdRole + 8

    _ROLE_NAMES = {
        IdRole: QByteArray(b"notificationId"),
        TitleRole: QByteArray(b"title"),
        BodyRole: QByteArray(b"body"),
        TimestampRole: QByteArray(b"timestamp"),
        SeverityRole: QByteArray(b"severity"),
        SeverityLabelRole: QByteArray(b"severityLabel"),
        UnreadRole: QByteArray(b"unread"),
        PrimaryActionRole: QByteArray(b"primaryActionLabel"),
        AuditActionRole: QByteArray(b"auditActionLabel"),
    }

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[NotificationData] = []
        self._items_by_id: dict[str, NotificationData] = {}

    def roleNames(self) -> dict[int, QByteArray]:
        return self._ROLE_NAMES

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> object:
        if not index.isValid() or index.row() < 0 or index.row() >= len(self._items):
            return None
        item = self._items[index.row()]
        if role == self.IdRole:
            return item.id
        if role == self.TitleRole:
            return item.title
        if role == self.BodyRole:
            return item.body
        if role == self.TimestampRole:
            return _format_timestamp(item.created_at)
        if role == self.SeverityRole:
            return (item.severity or "").strip().lower()
        if role == self.SeverityLabelRole:
            return f"Prioridad {_severity_label(item.severity).lower()}"
        if role == self.UnreadRole:
            return item.unread
        if role == self.PrimaryActionRole:
            return _primary_action_label(item)
        if role == self.AuditActionRole:
            return _audit_action_label(item)
        return None

    def set_items(self, items: list[NotificationData]) -> None:
        old_ids = [item.id for item in self._items]
        new_ids = [item.id for item in items]
        if old_ids == new_ids and self._items == items:
            return
        self.beginResetModel()
        self._items = list(items)
        self._items_by_id = {item.id: item for item in self._items}
        self.endResetModel()

    def item_by_id(self, notification_id: str) -> NotificationData | None:
        return self._items_by_id.get(notification_id)


class _NotificationQmlBridge(QObject):
    changed = cast(QtSignal, Signal())
    closeRequested = cast(QtSignal, Signal())
    markAllRequested = cast(QtSignal, Signal())
    loadMoreRequested = cast(QtSignal, Signal())
    itemActionRequested = cast(QtSignal, Signal(str, str))
    closeAnimationFinished = cast(QtSignal, Signal())

    def __init__(self) -> None:
        super().__init__()
        self._open = False
        self._loading = False
        self._loading_more = False
        self._total = 0
        self._unread = 0
        self._item_count = 0
        self._panel_x = 0
        self._panel_y = 0
        self._panel_width = 460
        self._panel_height = 620
        self._backdrop = "rgba(0, 0, 0, 0.42)"
        self._surface = "#FFFFFF"
        self._surface_alt = "#F7FAFD"
        self._surface_hover = "#EDF4FA"
        self._border_subtle = "#D4DCE8"
        self._accent = "#198ECD"
        self._text_primary = "#10233D"
        self._text_secondary = "#5F728C"
        self._text_muted = "#7B8EA6"
        self._success = "#22C55E"
        self._warning = "#F59E0B"
        self._danger = "#EF4444"
        self._font_family = _resolve_font_family(
            "Inter, 'Segoe UI', Roboto, 'Helvetica Neue', Arial"
        )
        self._radius_md = 12
        self._radius_lg = 18

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def open(self) -> bool:
        return self._open

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def loading(self) -> bool:
        return self._loading

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def loadingMore(self) -> bool:
        return self._loading_more

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def total(self) -> int:
        return self._total

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def unread(self) -> int:
        return self._unread

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def itemCount(self) -> int:
        return self._item_count

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def panelX(self) -> int:
        return self._panel_x

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def panelY(self) -> int:
        return self._panel_y

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def panelWidth(self) -> int:
        return self._panel_width

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def panelHeight(self) -> int:
        return self._panel_height

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def backdrop(self) -> str:
        return self._backdrop

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def surface(self) -> str:
        return self._surface

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def surfaceAlt(self) -> str:
        return self._surface_alt

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def surfaceHover(self) -> str:
        return self._surface_hover

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def borderSubtle(self) -> str:
        return self._border_subtle

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def accent(self) -> str:
        return self._accent

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def textPrimary(self) -> str:
        return self._text_primary

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def textSecondary(self) -> str:
        return self._text_secondary

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def textMuted(self) -> str:
        return self._text_muted

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def success(self) -> str:
        return self._success

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def warning(self) -> str:
        return self._warning

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def danger(self) -> str:
        return self._danger

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def fontFamily(self) -> str:
        return self._font_family

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def radiusMd(self) -> int:
        return self._radius_md

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def radiusLg(self) -> int:
        return self._radius_lg

    def set_open(self, open_: bool) -> None:
        if self._open == open_:
            return
        self._open = open_
        self.changed.emit()

    def set_loading(self, loading: bool) -> None:
        if self._loading == loading:
            return
        self._loading = loading
        self.changed.emit()

    def set_loading_more(self, loading: bool) -> None:
        if self._loading_more == loading:
            return
        self._loading_more = loading
        self.changed.emit()

    def set_counts(self, *, total: int, unread: int, item_count: int) -> None:
        total = max(0, int(total))
        unread = max(0, int(unread))
        item_count = max(0, int(item_count))
        if self._total == total and self._unread == unread and self._item_count == item_count:
            return
        self._total = total
        self._unread = unread
        self._item_count = item_count
        self.changed.emit()

    def set_geometry(
        self, *, panel_x: int, panel_y: int, panel_width: int, panel_height: int
    ) -> None:
        values = (int(panel_x), int(panel_y), int(panel_width), int(panel_height))
        if values == (self._panel_x, self._panel_y, self._panel_width, self._panel_height):
            return
        self._panel_x, self._panel_y, self._panel_width, self._panel_height = values
        self.changed.emit()

    def apply_theme(self, theme: ThemeDefinition) -> None:
        colors = theme.colors
        self._backdrop = colors.backdrop
        self._surface = colors.surface
        self._surface_alt = colors.surface_alt
        self._surface_hover = colors.surface_hover
        self._border_subtle = colors.border_subtle
        self._accent = colors.accent
        self._text_primary = colors.text_primary
        self._text_secondary = colors.text_secondary
        self._text_muted = colors.text_muted
        self._success = colors.success
        self._warning = colors.warning
        self._danger = colors.danger
        self._font_family = _resolve_font_family(theme.typography.font_family)
        self._radius_md = theme.radius.md
        self._radius_lg = theme.radius.lg
        self.changed.emit()

    @Slot()
    def requestClose(self) -> None:
        self.closeRequested.emit()

    @Slot()
    def requestMarkAll(self) -> None:
        self.markAllRequested.emit()

    @Slot()
    def requestLoadMore(self) -> None:
        self.loadMoreRequested.emit()

    @Slot(str, str)
    def requestItemAction(self, action: str, notification_id: str) -> None:
        self.itemActionRequested.emit(action, notification_id)

    @Slot()
    def notifyCloseAnimationFinished(self) -> None:
        self.closeAnimationFinished.emit()

    @Slot(float, int, int, float, float, float)
    def reportScroll(
        self,
        duration_ms: float,
        frame_count: int,
        scroll_events: int,
        scroll_min: float,
        scroll_max: float,
        scroll_range: float,
    ) -> None:
        if not app_perf_is_enabled() or duration_ms <= 0:
            return
        app_perf_mark(
            "desktop.notifications.inbox.scroll",
            duration_ms,
            frame_hz=f"{(frame_count / duration_ms) * 1000.0:.2f}",
            scroll_hz=f"{(scroll_events / duration_ms) * 1000.0:.2f}",
            qml_frames=frame_count,
            scroll_events=scroll_events,
            scroll_min=f"{scroll_min:.0f}",
            scroll_max=f"{scroll_max:.0f}",
            scroll_range=f"{scroll_range:.0f}",
            source="qml",
        )

    @Slot(str, float, int, float, float)
    def reportAnimation(
        self,
        phase: str,
        duration_ms: float,
        frame_count: int,
        start_opacity: float,
        end_opacity: float,
    ) -> None:
        if not app_perf_is_enabled() or duration_ms <= 0:
            return
        app_perf_mark(
            "desktop.notifications.inbox.animation",
            duration_ms,
            phase=phase,
            frame_hz=f"{(frame_count / duration_ms) * 1000.0:.2f}",
            qml_frames=frame_count,
            start_opacity=f"{start_opacity:.2f}",
            end_opacity=f"{end_opacity:.2f}",
            source="qml",
        )


class NotificationInboxDialog(QWidget):
    load_more_requested = Signal()

    def __init__(self, parent: "MainWidget") -> None:
        super().__init__(parent)
        self._parent = parent
        self._host_widget = parent
        self._data: NotificationListData | None = None
        self._loading = False
        self._loading_more = False
        self._theme: ThemeDefinition = THEMES[getattr(parent, "current_theme", "dark")]
        self._scene_warmed = False
        self._opening = False
        self._open_requested_at: float | None = None
        self._model = _NotificationQmlListModel(self)
        self._bridge = _NotificationQmlBridge()
        self._bridge.closeRequested.connect(self.close_modal)
        self._bridge.markAllRequested.connect(parent._handle_mark_all_notifications_clicked)
        self._bridge.loadMoreRequested.connect(self.load_more_requested)
        self._bridge.itemActionRequested.connect(self._on_item_action_requested)
        self._bridge.closeAnimationFinished.connect(self._on_close_animation_finished)

        self.setObjectName("notificationInboxQmlHost")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("#notificationInboxQmlHost { background: transparent; }")
        self.hide()

        self._backdrop = _NotificationQmlBackdrop(self)
        self._backdrop.clicked.connect(self.close_modal)

        self._warmup_timer = QTimer(self)
        self._warmup_timer.setSingleShot(True)
        self._warmup_timer.setInterval(0)
        self._warmup_timer.timeout.connect(self._finalize_warmup)

        self._quick_view: QQuickView | QQuickWidget
        self._quick: QWidget
        qml_url = QUrl.fromLocalFile(get_resource("assets/qml/NotificationInbox.qml"))
        if sys.platform.startswith("win"):
            quick_widget = QQuickWidget(self)
            quick_widget.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
            quick_widget.setClearColor(Qt.GlobalColor.transparent)
            quick_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            quick_widget.setStyleSheet("background: transparent; border: none;")
            quick_widget.rootContext().setContextProperty("notificationBridge", self._bridge)
            quick_widget.rootContext().setContextProperty("notificationModel", self._model)
            quick_widget.setSource(qml_url)
            self._quick_view = quick_widget
            self._quick = quick_widget
        else:
            quick_view = QQuickView()
            quick_view.setColor(Qt.GlobalColor.transparent)
            quick_view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
            quick_view.rootContext().setContextProperty("notificationBridge", self._bridge)
            quick_view.rootContext().setContextProperty("notificationModel", self._model)
            quick_view.setSource(qml_url)
            self._quick_view = quick_view
            self._quick = QWidget.createWindowContainer(quick_view, self)
            self._quick.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
            self._quick.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self._quick.setStyleSheet("background: transparent; border: none;")
        if hasattr(self._quick_view, "errors"):
            for error in self._quick_view.errors():
                log.warning("QML notification inbox load error: %s", error.toString())

        self._host_widget.installEventFilter(self)
        self.apply_theme(self._theme)
        self._update_overlay_geometry()

    def apply_theme(self, theme: ThemeDefinition) -> None:
        self._theme = theme
        self._bridge.apply_theme(theme)
        self._backdrop.set_color(theme.colors.backdrop)

    def open_modal(self) -> None:
        self._opening = True
        self._open_requested_at = perf_counter()
        self._warmup_timer.stop()
        self._update_overlay_geometry()
        self.setGeometry(0, 0, self._host_widget.width(), self._host_widget.height())
        self._quick.setGeometry(self._panel_rect())
        self._apply_panel_mask()
        self._bridge.set_open(False)
        self._backdrop.set_alpha(1.0)
        self.show()
        self._backdrop.show()
        self._quick.show()
        self._backdrop.raise_()
        self._quick.raise_()
        self.raise_()
        self._request_quick_update()
        self._start_open_animation()

    @Slot()
    def _start_open_animation(self) -> None:
        if not self.isVisible():
            self._opening = False
            return
        requested_at = self._open_requested_at
        self._open_requested_at = None
        self._bridge.set_open(True)
        self._opening = False
        if requested_at is not None:
            app_perf_mark(
                "desktop.notifications.inbox.animation",
                (perf_counter() - requested_at) * 1000.0,
                phase="open_latency",
                scene_warmed=self._scene_warmed,
                source="python",
            )

    def close_modal(self) -> None:
        if not self.isVisible() and not self._bridge.open:
            return
        self._opening = False
        self._backdrop.set_alpha(0.0)
        self._backdrop.hide()
        self._bridge.set_open(False)

    def set_loading(self, loading: bool) -> None:
        self._loading = loading
        self._bridge.set_loading(loading)

    def set_loading_more(self, loading: bool) -> None:
        self._loading_more = loading
        self._bridge.set_loading_more(loading)

    def set_data(self, data: NotificationListData | None) -> None:
        self._data = data
        self._model.set_items(data.items if data is not None else [])
        self._bridge.set_counts(
            total=data.total if data is not None else 0,
            unread=data.unread if data is not None else 0,
            item_count=len(data.items) if data is not None else 0,
        )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._host_widget:
            if event.type() in (
                QEvent.Type.Resize,
                QEvent.Type.Move,
                QEvent.Type.Show,
                QEvent.Type.WindowStateChange,
            ):
                self._update_overlay_geometry()
            elif event.type() == QEvent.Type.Hide:
                self.hide()
                self._backdrop.hide()
                self._bridge.set_open(False)
        return super().eventFilter(watched, event)

    def _panel_rect(self) -> QRect:
        host = self._host_widget
        notifications_button = getattr(self._parent, "notifications_button", None)
        if not isinstance(host, QWidget) or not isinstance(notifications_button, QWidget):
            return QRect()
        width = host.width()
        height = host.height()
        panel_width = min(460, max(380, width - 24)) if width >= 380 else max(1, width - 24)
        panel_height = min(620, max(320, height - 24)) if height >= 320 else max(1, height - 24)
        anchor_top_left = notifications_button.mapTo(host, QPoint(0, 0))
        anchor_rect = QRect(
            anchor_top_left,
            QSize(notifications_button.width(), notifications_button.height()),
        )
        margin = 12
        spacing = 10
        panel_x = anchor_rect.x() + anchor_rect.width() - panel_width
        panel_x = max(margin, min(panel_x, max(margin, width - margin - panel_width)))
        panel_y = anchor_rect.y() + anchor_rect.height() + spacing
        if panel_y + panel_height > height - margin:
            panel_y = max(margin, height - margin - panel_height)
        return QRect(panel_x, panel_y, panel_width, panel_height)

    def _update_overlay_geometry(self) -> None:
        host = self._host_widget
        notifications_button = getattr(self._parent, "notifications_button", None)
        if not isinstance(host, QWidget) or not isinstance(notifications_button, QWidget):
            return
        width = host.width()
        height = host.height()
        self.setGeometry(0, 0, width, height)
        self._backdrop.setGeometry(0, 0, width, height)
        panel_rect = self._panel_rect()
        self._quick.setGeometry(panel_rect)
        self._apply_panel_mask()
        self._bridge.set_geometry(
            panel_x=0,
            panel_y=0,
            panel_width=panel_rect.width(),
            panel_height=panel_rect.height(),
        )
        if (
            not self._scene_warmed
            and not self._opening
            and not self.isVisible()
            and not panel_rect.isNull()
        ):
            self._warm_scene()

    def _apply_panel_mask(self) -> None:
        rect = self._quick.rect()
        if rect.isEmpty():
            self._quick.clearMask()
            return
        path = QPainterPath()
        radius = float(self._theme.radius.lg)
        path.addRoundedRect(
            float(rect.x()),
            float(rect.y()),
            float(rect.width()),
            float(rect.height()),
            radius,
            radius,
        )
        self._quick.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def _warm_scene(self) -> None:
        self._bridge.set_open(False)
        self._backdrop.set_alpha(0.0)
        self._backdrop.show()
        self._quick.show()
        self.show()
        self._backdrop.raise_()
        self._quick.raise_()
        self.raise_()
        self._request_quick_update()
        self._warmup_timer.start()

    @Slot()
    def _finalize_warmup(self) -> None:
        if self._bridge.open:
            return
        self._scene_warmed = True
        self._backdrop.hide()
        self._quick.hide()
        self.hide()

    def _request_quick_update(self) -> None:
        if hasattr(self._quick_view, "requestUpdate"):
            self._quick_view.requestUpdate()
            return
        self._quick_view.update()

    @Slot()
    def _on_close_animation_finished(self) -> None:
        if self._bridge.open:
            return
        self._backdrop.set_alpha(0.0)
        self._backdrop.hide()
        self.hide()

    def has_active_overlay(self) -> bool:
        return self.isVisible()

    @Slot(str, str)
    def _on_item_action_requested(self, action: str, notification_id: str) -> None:
        item = self._model.item_by_id(notification_id)
        if item is None:
            return
        if action == "open":
            self._parent._handle_open_notification_target(item)
        elif action == "audit":
            self._parent._handle_audit_notification_target(item)
        elif action == "mark_read":
            self._parent._handle_mark_notification_clicked(item.id)
