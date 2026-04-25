from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass
from typing import Sequence, cast

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QMetaObject,
    QObject,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QMouseEvent, QPainterPath, QPixmap, QRegion
from PySide6.QtQuick import QQuickView
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from gui.style.depth_utils import adjust_lightness
from gui.style.theme import ThemeDefinition
from gui.utils import get_resource
from perf import is_enabled as app_perf_is_enabled
from perf import mark as app_perf_mark
from utils import QtSignal

log = logging.getLogger(__name__)


@dataclass(slots=True)
class _DrawerPalette:
    backdrop: str
    panel: str
    panel_border: str
    input_bg: str
    input_border: str
    text_primary: str
    text_secondary: str
    text_on_accent: str
    accent: str
    accent_soft: str
    surface_alt: str


class _QmlDrawerBackdrop(QWidget):
    clicked = cast(QtSignal, Signal())

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("qmlDrawerBackdrop")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._alpha = 0.0
        self._raw_color = "rgba(0, 0, 0, 0)"
        self._apply_style()
        self.hide()

    def set_color(self, color: str) -> None:
        self._raw_color = color
        self._apply_style()

    def set_alpha(self, alpha: float) -> None:
        self._alpha = max(0.0, min(alpha, 1.0))
        self._apply_style()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.clicked.emit()
        event.accept()

    def _apply_style(self) -> None:
        rendered = self._raw_color if self._alpha > 0.0 else "rgba(0, 0, 0, 0)"
        self.setStyleSheet(f"#qmlDrawerBackdrop {{ background: {rendered}; }}")


class _SupplyQmlDrawerBridge(QObject):
    changed = cast(QtSignal, Signal())
    dismissRequested = cast(QtSignal, Signal())
    submitRequested = cast(QtSignal, Signal())
    scanRequested = cast(QtSignal, Signal())
    familyChanged = cast(QtSignal, Signal(str, str))

    def __init__(self) -> None:
        super().__init__()
        self._open = False
        self._title = "Drawer QML"
        self._subtitle = "Formulario"
        self._mode_label = "Experimento"
        self._kind = "create"
        self._panel_width = 560
        self._backdrop = "rgba(7, 11, 18, 0.42)"
        self._panel = "#FFFFFF"
        self._panel_border = "#D4DCE8"
        self._input_bg = "#FFFFFF"
        self._input_border = "#D4DCE8"
        self._text_primary = "#10233D"
        self._text_secondary = "#5F728C"
        self._text_on_accent = "#FFFFFF"
        self._accent = "#198ECD"
        self._accent_soft = "#DDEFFC"
        self._surface_alt = "#F7FAFD"
        self._submit_text = "Registrar insumo"
        self._form_enabled = True
        self._submit_enabled = True
        self._busy = False
        self._mask_field_values = False
        self._barcode = ""
        self._name = ""
        self._manufacturer = ""
        self._quantity = ""
        self._unit = ""
        self._critical = ""
        self._families: list[dict[str, str]] = []
        self._selected_family_id: str | None = None
        self._attributes: list[dict[str, object]] = []

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def open(self) -> bool:
        return self._open

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def title(self) -> str:
        return self._title

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def subtitle(self) -> str:
        return self._subtitle

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def modeLabel(self) -> str:
        return self._mode_label

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def kind(self) -> str:
        return self._kind

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def showBarcode(self) -> bool:
        return self._kind == "create"

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def panelWidth(self) -> int:
        return self._panel_width

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def backdrop(self) -> str:
        return self._backdrop

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def panel(self) -> str:
        return self._panel

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def panelBorder(self) -> str:
        return self._panel_border

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def textPrimary(self) -> str:
        return self._text_primary

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def textSecondary(self) -> str:
        return self._text_secondary

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def textOnAccent(self) -> str:
        return self._text_on_accent

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def inputBg(self) -> str:
        return self._input_bg

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def inputBorder(self) -> str:
        return self._input_border

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def accent(self) -> str:
        return self._accent

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def accentSoft(self) -> str:
        return self._accent_soft

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def surfaceAlt(self) -> str:
        return self._surface_alt

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def submitText(self) -> str:
        return self._submit_text

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def formEnabled(self) -> bool:
        return self._form_enabled

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def submitEnabled(self) -> bool:
        return self._submit_enabled

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def busy(self) -> bool:
        return self._busy

    @Property(bool, notify=changed)  # type: ignore[arg-type]
    def maskFieldValues(self) -> bool:
        return self._mask_field_values

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def barcode(self) -> str:
        return self._barcode

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def name(self) -> str:
        return self._name

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def manufacturer(self) -> str:
        return self._manufacturer

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def quantity(self) -> str:
        return self._quantity

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def unit(self) -> str:
        return self._unit

    @Property(str, notify=changed)  # type: ignore[arg-type]
    def critical(self) -> str:
        return self._critical

    @Property("QVariantList", notify=changed)  # type: ignore[arg-type]
    def families(self) -> list[dict[str, str]]:
        return self._families

    @Property(int, notify=changed)  # type: ignore[arg-type]
    def selectedFamilyIndex(self) -> int:
        if self._selected_family_id is None:
            return -1
        for index, option in enumerate(self._families):
            if option.get("id") == self._selected_family_id:
                return index
        return -1

    @Property("QVariantList", notify=changed)  # type: ignore[arg-type]
    def attributes(self) -> list[dict[str, object]]:
        return self._attributes

    def set_open(self, value: bool) -> None:
        if self._open == value:
            return
        self._open = value
        self.changed.emit()

    def set_labels(self, *, title: str, subtitle: str, mode_label: str) -> None:
        if self._title == title and self._subtitle == subtitle and self._mode_label == mode_label:
            return
        self._title = title
        self._subtitle = subtitle
        self._mode_label = mode_label
        self.changed.emit()

    def set_panel_width(self, panel_width: int) -> None:
        if self._panel_width == panel_width:
            return
        self._panel_width = panel_width
        self._panel_radius = 14
        self.changed.emit()

    def set_palette(self, palette: _DrawerPalette) -> None:
        values = (
            palette.backdrop,
            palette.panel,
            palette.panel_border,
            palette.input_bg,
            palette.input_border,
            palette.text_primary,
            palette.text_secondary,
            palette.text_on_accent,
            palette.accent,
            palette.accent_soft,
            palette.surface_alt,
        )
        if values == (
            self._backdrop,
            self._panel,
            self._panel_border,
            self._input_bg,
            self._input_border,
            self._text_primary,
            self._text_secondary,
            self._text_on_accent,
            self._accent,
            self._accent_soft,
            self._surface_alt,
        ):
            return
        (
            self._backdrop,
            self._panel,
            self._panel_border,
            self._input_bg,
            self._input_border,
            self._text_primary,
            self._text_secondary,
            self._text_on_accent,
            self._accent,
            self._accent_soft,
            self._surface_alt,
        ) = values
        self.changed.emit()

    def set_form_kind(self, kind: str) -> None:
        next_kind = "edit" if kind == "edit" else "create"
        if self._kind == next_kind:
            return
        self._kind = next_kind
        self.changed.emit()

    def set_form_values(
        self,
        *,
        barcode: str | None = None,
        name: str | None = None,
        manufacturer: str | None = None,
        quantity: str | None = None,
        unit: str | None = None,
        critical: str | None = None,
    ) -> None:
        changed = False
        for attr, value in (
            ("_barcode", barcode),
            ("_name", name),
            ("_manufacturer", manufacturer),
            ("_quantity", quantity),
            ("_unit", unit),
            ("_critical", critical),
        ):
            if value is None:
                continue
            next_value = str(value)
            if getattr(self, attr) != next_value:
                setattr(self, attr, next_value)
                changed = True
        if changed:
            self.changed.emit()

    def set_form_flags(
        self, *, enabled: bool | None = None, submit_enabled: bool | None = None
    ) -> None:
        changed = False
        if enabled is not None and self._form_enabled != enabled:
            self._form_enabled = enabled
            changed = True
        if submit_enabled is not None and self._submit_enabled != submit_enabled:
            self._submit_enabled = submit_enabled
            changed = True
        if changed:
            self.changed.emit()

    def set_busy(self, busy: bool, *, submit_text: str | None = None) -> None:
        changed = False
        if self._busy != busy:
            self._busy = busy
            changed = True
        if submit_text is not None and self._submit_text != submit_text:
            self._submit_text = submit_text
            changed = True
        if changed:
            self.changed.emit()

    def set_mask_field_values(self, masked: bool) -> None:
        if self._mask_field_values == masked:
            return
        self._mask_field_values = masked
        self.changed.emit()

    def set_submit_text(self, text: str) -> None:
        if self._submit_text == text:
            return
        self._submit_text = text
        self.changed.emit()

    def set_family_options(
        self,
        options: Sequence[dict[str, str]],
        *,
        selected_family_id: str | None = None,
    ) -> None:
        normalized = [
            {
                "id": str(item.get("id", "")),
                "name": str(item.get("name", "")),
                "description": str(item.get("description", "")),
            }
            for item in options
        ]
        if self._families == normalized and self._selected_family_id == selected_family_id:
            return
        self._families = normalized
        self._selected_family_id = selected_family_id
        self.changed.emit()

    def set_attributes(
        self,
        attributes: Sequence[dict[str, object]],
    ) -> None:
        normalized: list[dict[str, object]] = []
        for item in attributes:
            normalized.append(
                {
                    "key": str(item.get("key", "")),
                    "label": str(item.get("label", "")),
                    "value": str(item.get("value", "")),
                    "required": bool(item.get("required", False)),
                    "description": str(item.get("description", "")),
                }
            )
        self._attributes = normalized
        self.changed.emit()

    def current_family_id(self) -> str | None:
        return self._selected_family_id

    def collect_state(self) -> dict[str, object]:
        attributes: dict[str, str] = {}
        for item in self._attributes:
            key = str(item.get("key", "")).strip()
            if key:
                attributes[key] = str(item.get("value", ""))
        return {
            "kind": self._kind,
            "barcode": self._barcode,
            "name": self._name,
            "manufacturer": self._manufacturer,
            "quantity": self._quantity,
            "unit": self._unit,
            "critical": self._critical,
            "family_id": self._selected_family_id,
            "attributes": attributes,
        }

    @Slot()
    def requestClose(self) -> None:
        self.dismissRequested.emit()

    @Slot()
    def requestSubmit(self) -> None:
        self.submitRequested.emit()

    @Slot()
    def requestScan(self) -> None:
        self.scanRequested.emit()

    @Slot(str, str)
    def updateField(self, key: str, value: str) -> None:
        field_map = {
            "barcode": "_barcode",
            "name": "_name",
            "manufacturer": "_manufacturer",
            "quantity": "_quantity",
            "unit": "_unit",
            "critical": "_critical",
        }
        attr = field_map.get(key)
        if attr is None:
            return
        if getattr(self, attr) == value:
            return
        setattr(self, attr, value)
        self.changed.emit()

    @Slot(int)
    def selectFamilyIndex(self, index: int) -> None:
        family_id: str | None = None
        if 0 <= index < len(self._families):
            family_id = self._families[index].get("id") or None
        if self._selected_family_id == family_id:
            return
        self._selected_family_id = family_id
        self._attributes = []
        self.changed.emit()
        self.familyChanged.emit(self._kind, family_id or "")

    @Slot(str, str)
    def updateAttributeValue(self, key: str, value: str) -> None:
        changed = False
        for item in self._attributes:
            if str(item.get("key", "")) != key:
                continue
            if str(item.get("value", "")) == value:
                return
            item["value"] = value
            changed = True
            break
        if changed:
            self.changed.emit()

    def is_open_state(self) -> bool:
        return self._open


class SupplyQmlDrawerExperiment(QWidget):
    closeRequested = cast(QtSignal, Signal())
    submitRequested = cast(QtSignal, Signal())
    scanRequested = cast(QtSignal, Signal())
    familyChanged = cast(QtSignal, Signal(str, str))

    def __init__(self, parent: QWidget, *, panel_width: int = 560) -> None:
        super().__init__(parent)
        self.setObjectName("supplyQmlDrawerExperiment")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("#supplyQmlDrawerExperiment { background: transparent; }")
        self._panel_width = panel_width
        self._panel_radius: int = 14
        self._bridge = _SupplyQmlDrawerBridge()
        self._bridge.dismissRequested.connect(self.closeRequested)
        self._bridge.submitRequested.connect(self.submitRequested)
        self._bridge.scanRequested.connect(self.scanRequested)
        self._bridge.familyChanged.connect(self.familyChanged)
        self._backdrop_color = "rgba(15, 23, 42, 0.30)"
        self._is_windows = sys.platform.startswith("win")
        self._use_quick_widget = self._is_windows
        self._slide_offset = 0 if self._is_windows else self._panel_width
        self._has_presented_once = False
        self._scene_warmed = False

        self._backdrop = _QmlDrawerBackdrop(self)
        self._backdrop.clicked.connect(self.closeRequested)

        self._quick_view: QQuickView | QQuickWidget
        self._quick_host: QWidget | None = None
        self._quick: QWidget
        if self._use_quick_widget:
            self._quick_host = QWidget(self)
            self._quick_host.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self._quick_host.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            self._quick_host.setStyleSheet("background: transparent; border: none;")
            self._quick_view = QQuickWidget(self._quick_host)
            self._quick_view.setClearColor(Qt.GlobalColor.transparent)
            self._quick_view.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
            self._quick_view.rootContext().setContextProperty("drawerBridge", self._bridge)
            self._quick_view.setSource(
                QUrl.fromLocalFile(get_resource("assets/qml/SupplyDrawerForm.qml"))
            )
            self._quick = self._quick_view
            self._quick.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self._quick.setStyleSheet("background: transparent; border: none;")
        else:
            self._quick_view = QQuickView()
            self._quick_view.setColor(Qt.GlobalColor.transparent)
            self._quick_view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
            self._quick_view.rootContext().setContextProperty("drawerBridge", self._bridge)
            self._quick_view.setSource(
                QUrl.fromLocalFile(get_resource("assets/qml/SupplyDrawerForm.qml"))
            )
            self._quick = QWidget.createWindowContainer(self._quick_view, self)
            self._quick.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self._quick.setStyleSheet("background: transparent; border: none;")
        self._quick_animation = QPropertyAnimation(self._animated_widget(), b"geometry", self)
        self._quick_animation.setDuration(320)
        self._quick_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._close_proxy = QLabel(self)
        if not self._use_quick_widget:
            self._close_proxy.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self._close_proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._close_proxy.hide()
        self._close_proxy.setScaledContents(True)
        self._close_proxy.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._close_proxy.setStyleSheet("background: transparent;")
        self._close_proxy_animation = QPropertyAnimation(self._close_proxy, b"geometry", self)
        self._close_proxy_animation.setDuration(320)
        self._close_proxy_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        if hasattr(self._quick_view, "errors"):
            for error in self._quick_view.errors():
                log.warning("QML drawer load error: %s", error.toString())

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(320)
        self._hide_timer.timeout.connect(self._finalize_hide)

        self._open_timer = QTimer(self)
        self._open_timer.setSingleShot(True)
        self._open_timer.timeout.connect(self._start_open_animation)

        self._open_finalize_timer = QTimer(self)
        self._open_finalize_timer.setSingleShot(True)
        self._open_finalize_timer.setInterval(320)
        self._open_finalize_timer.timeout.connect(self._finalize_open)

        self._warmup_timer = QTimer(self)
        self._warmup_timer.setSingleShot(True)
        self._warmup_timer.setInterval(0)
        self._warmup_timer.timeout.connect(self._finalize_warmup)

        self._deferred_quick_hide_timer = QTimer(self)
        self._deferred_quick_hide_timer.setSingleShot(True)
        self._deferred_quick_hide_timer.setInterval(16)
        self._deferred_quick_hide_timer.timeout.connect(self._quick.hide)

        self._close_start_timer = QTimer(self)
        self._close_start_timer.setSingleShot(True)
        self._close_start_timer.setInterval(0)
        self._close_start_timer.timeout.connect(self._start_windows_proxy_close)

        self._perf_finish_timer = QTimer(self)
        self._perf_finish_timer.setSingleShot(True)
        self._perf_finish_timer.setInterval(320)
        self._perf_finish_timer.timeout.connect(self._on_animation_finished)

        self._perf_tick_timer = QTimer(self)
        self._perf_tick_timer.setInterval(16)
        self._perf_tick_timer.timeout.connect(self._on_perf_tick)
        self._perf_phase: str | None = None
        self._perf_started_at: float | None = None
        self._perf_tick_last_at: float | None = None
        self._perf_tick_count = 0
        self._perf_tick_jank = 0
        self._perf_tick_max_gap_ms = 0.0
        self._perf_start_rect = QRect()
        self._perf_end_rect = QRect()
        self._host_rect = QRect()
        self._pending_open_start_rect = QRect()
        self._pending_open_end_rect = QRect()
        self._pending_close_start_rect = QRect()
        self._pending_close_end_rect = QRect()
        self.hide()

    def is_open(self) -> bool:
        return self._bridge.is_open_state()

    def add_widget(self, widget: QWidget) -> None:
        _ = widget

    def set_current_widget(self, widget: QWidget) -> None:
        _ = widget

    def set_overlay_geometry(self, overlay_rect: QRect, host_rect: QRect) -> None:
        self.setGeometry(overlay_rect)
        self._backdrop.setGeometry(self.rect())
        self._host_rect = QRect(host_rect)
        self._bridge.set_panel_width(self._panel_width)
        panel_rect = self._panel_rect(host_rect)
        if self._quick_host is not None:
            self._quick_host.setGeometry(panel_rect)
            self._quick.setGeometry(0, 0, panel_rect.width(), panel_rect.height())
            self._apply_panel_mask(self._quick_host)
        else:
            self._quick.setGeometry(panel_rect)
            self._apply_panel_mask(self._quick)
        if not self._scene_warmed and not overlay_rect.isNull() and not host_rect.isNull():
            self._warm_scene()

    def set_mode(self, *, title: str, subtitle: str, mode_label: str) -> None:
        self._bridge.set_labels(title=title, subtitle=subtitle, mode_label=mode_label)

    def set_form_kind(self, kind: str) -> None:
        self._bridge.set_form_kind(kind)

    def set_form_values(
        self,
        *,
        barcode: str | None = None,
        name: str | None = None,
        manufacturer: str | None = None,
        quantity: str | None = None,
        unit: str | None = None,
        critical: str | None = None,
    ) -> None:
        self._bridge.set_form_values(
            barcode=barcode,
            name=name,
            manufacturer=manufacturer,
            quantity=quantity,
            unit=unit,
            critical=critical,
        )

    def set_form_flags(
        self, *, enabled: bool | None = None, submit_enabled: bool | None = None
    ) -> None:
        self._bridge.set_form_flags(enabled=enabled, submit_enabled=submit_enabled)

    def set_submit_text(self, text: str) -> None:
        self._bridge.set_submit_text(text)

    def set_busy(self, busy: bool, *, submit_text: str | None = None) -> None:
        self._bridge.set_busy(busy, submit_text=submit_text)

    def set_family_options(
        self,
        options: Sequence[dict[str, str]],
        *,
        selected_family_id: str | None = None,
    ) -> None:
        self._bridge.set_family_options(options, selected_family_id=selected_family_id)

    def set_attributes(self, attributes: Sequence[dict[str, object]]) -> None:
        self._bridge.set_attributes(attributes)

    def collect_form_state(self) -> dict[str, object]:
        return self._bridge.collect_state()

    def current_family_id(self) -> str | None:
        return self._bridge.current_family_id()

    def apply_theme(self, theme: ThemeDefinition) -> None:
        colors = theme.colors
        accent_soft = QColor(colors.accent_soft)
        self._backdrop_color = colors.backdrop
        self._backdrop.set_color(self._backdrop_color)
        self._bridge.set_palette(
            _DrawerPalette(
                backdrop=colors.backdrop,
                panel=colors.surface,
                panel_border=adjust_lightness(
                    colors.border_subtle, -0.03 if not theme.is_dark else -0.01
                ),
                input_bg=adjust_lightness(colors.surface, 0.02 if not theme.is_dark else -0.005),
                input_border=adjust_lightness(
                    colors.border_subtle, -0.02 if not theme.is_dark else -0.015
                ),
                text_primary=colors.text_primary,
                text_secondary=colors.text_secondary,
                text_on_accent=colors.text_on_accent,
                accent=colors.accent,
                accent_soft=accent_soft.name(QColor.NameFormat.HexArgb)
                if accent_soft.isValid()
                else colors.accent_soft,
                surface_alt=adjust_lightness(
                    colors.surface_alt, 0.025 if not theme.is_dark else 0.015
                ),
            )
        )

    def open_drawer(self) -> None:
        self._quick_animation.stop()
        self._close_proxy_animation.stop()
        self._deferred_quick_hide_timer.stop()
        self._close_start_timer.stop()
        self._close_proxy.hide()
        self._close_proxy.clear()
        self._open_timer.stop()
        self._open_finalize_timer.stop()
        self._warmup_timer.stop()
        self._hide_timer.stop()
        self._perf_finish_timer.stop()
        self._backdrop.set_alpha(1.0)
        self._backdrop.show()
        self.show()
        start_rect, end_rect = self._animation_rects(opening=True)
        animated_widget = self._animated_widget()
        if self._quick_host is not None:
            self._quick_host.show()
        self._quick.show()
        animated_widget.setGeometry(start_rect if self._is_windows else self._panel_rect())
        self._apply_panel_mask(animated_widget)
        self._backdrop.raise_()
        animated_widget.raise_()
        self.raise_()
        if self._is_windows:
            self._bridge.set_open(True)
            self._bridge.set_mask_field_values(True)
            self._pending_open_start_rect = QRect(start_rect)
            self._pending_open_end_rect = QRect(end_rect)
            self._request_quick_update()
            self._open_timer.setInterval(16)
            self._open_timer.start()
            return
        self._bridge.set_open(False)
        self._request_quick_update()
        self._open_timer.setInterval(32 if not self._has_presented_once else 0)
        self._open_timer.start()

    def close_drawer(self) -> None:
        if not self._bridge.is_open_state() and not self.isVisible():
            return
        self._quick_animation.stop()
        self._close_proxy_animation.stop()
        self._deferred_quick_hide_timer.stop()
        self._close_start_timer.stop()
        self._open_timer.stop()
        self._open_finalize_timer.stop()
        self._warmup_timer.stop()
        self._hide_timer.stop()
        self._perf_finish_timer.stop()
        self._sync_real_widget_to_proxy()
        if not self._is_windows:
            self._backdrop.set_alpha(0.0)
        start_rect, end_rect = self._animation_rects(opening=False)
        if self._is_windows:
            self._prepare_qml_for_close()
            self._begin_perf_sample("close", start_rect, end_rect)
            self._quick_animation.setStartValue(start_rect)
            self._quick_animation.setEndValue(end_rect)
            self._quick_animation.start()
        else:
            self._begin_perf_sample("close", start_rect, end_rect)
            self._bridge.set_open(False)
        self._hide_timer.start()
        self._perf_finish_timer.start()

    def _capture_visible_drawer(self, rect: QRect) -> QPixmap:
        if rect.isNull():
            return QPixmap()
        if isinstance(self._quick_view, QQuickView):
            qml_snapshot = self._quick_view.grabWindow()
            if not qml_snapshot.isNull():
                pixmap = QPixmap.fromImage(qml_snapshot)
                if not pixmap.isNull():
                    return pixmap
        global_top_left = self.mapToGlobal(rect.topLeft())
        screen = self.window().windowHandle().screen() if self.window().windowHandle() else None
        if screen is None:
            screen = self.screen()
        if screen is None:
            return self._quick.grab()
        snapshot = screen.grabWindow(
            0,
            global_top_left.x(),
            global_top_left.y(),
            rect.width(),
            rect.height(),
        )
        if snapshot.isNull():
            return self._quick.grab()
        return snapshot

    def _prepare_qml_for_close(self) -> None:
        root = self._quick_view.rootObject()
        if root is None:
            return
        try:
            QMetaObject.invokeMethod(root, "prepareForClose")
        except Exception:
            pass

    @Slot()
    def _start_windows_proxy_close(self) -> None:
        if not self._is_windows or self._use_quick_widget or not self._close_proxy.isVisible():
            return
        start_rect = QRect(self._pending_close_start_rect)
        end_rect = QRect(self._pending_close_end_rect)
        self._close_proxy.raise_()
        self._close_proxy.repaint()
        QApplication.processEvents()
        self._begin_perf_sample("close", start_rect, end_rect)
        self._close_proxy_animation.setStartValue(start_rect)
        self._close_proxy_animation.setEndValue(end_rect)
        self._close_proxy_animation.start()
        self._hide_timer.start()
        self._perf_finish_timer.start()

    def _panel_rect(self, host_rect: QRect | None = None) -> QRect:
        if host_rect is None:
            host_rect = self._host_rect if not self._host_rect.isNull() else self.rect()
        panel_height = host_rect.height()
        panel_x = host_rect.x() + max(host_rect.width() - self._panel_width, 0)
        panel_y = host_rect.y()
        return QRect(panel_x, panel_y, self._panel_width + self._slide_offset, panel_height)

    def _animation_rects(self, *, opening: bool) -> tuple[QRect, QRect]:
        end_rect = self._panel_rect()
        hidden_rect = QRect(end_rect)
        if self._is_windows:
            hidden_rect.moveLeft(self.width())
        else:
            hidden_rect.moveLeft(end_rect.left() + self._slide_offset)
        if opening:
            return hidden_rect, end_rect
        current_rect = QRect(self._animated_widget().geometry())
        if current_rect.isNull():
            current_rect = QRect(end_rect)
        return current_rect, hidden_rect

    @Slot()
    def _start_open_animation(self) -> None:
        if not self.isVisible():
            return
        if self._is_windows:
            start_rect = QRect(self._pending_open_start_rect)
            end_rect = QRect(self._pending_open_end_rect)
            self._animated_widget().repaint()
            QApplication.processEvents()
            snapshot = self._animated_widget().grab()
            if not snapshot.isNull():
                self._close_proxy.setPixmap(snapshot)
                self._close_proxy.setGeometry(start_rect)
                self._apply_panel_mask(self._close_proxy)
                self._close_proxy.show()
                self._close_proxy.raise_()
                self._animated_widget().hide()
                self._has_presented_once = True
                self._begin_perf_sample("open", start_rect, end_rect)
                self._close_proxy_animation.setStartValue(start_rect)
                self._close_proxy_animation.setEndValue(end_rect)
                self._close_proxy_animation.start()
                self._perf_finish_timer.start()
                self._open_finalize_timer.start()
                return
        else:
            start_rect, end_rect = self._animation_rects(opening=True)
            self._bridge.set_open(True)
        self._has_presented_once = True
        self._begin_perf_sample("open", start_rect, end_rect)
        if self._is_windows:
            self._quick_animation.setStartValue(start_rect)
            self._quick_animation.setEndValue(end_rect)
            self._quick_animation.start()
        self._perf_finish_timer.start()

    @Slot()
    def _finalize_open(self) -> None:
        if not self.isVisible():
            return
        end_rect = QRect(self._pending_open_end_rect)
        animated_widget = self._animated_widget()
        animated_widget.setGeometry(end_rect)
        self._apply_panel_mask(animated_widget)
        self._show_real_widget()
        self._bridge.set_mask_field_values(False)
        animated_widget.raise_()
        self._close_proxy.hide()
        self._close_proxy.clear()

    def _warm_scene(self) -> None:
        self._bridge.set_open(False)
        self._backdrop.set_alpha(0.0)
        self._backdrop.show()
        self.show()
        warm_rect = self._panel_rect()
        if self._is_windows:
            warm_rect = self._animation_rects(opening=True)[0]
        if self._quick_host is not None:
            self._quick_host.setGeometry(warm_rect)
            self._quick_host.show()
            self._quick.setGeometry(0, 0, warm_rect.width(), warm_rect.height())
            self._apply_panel_mask(self._quick_host)
        else:
            self._quick.setGeometry(warm_rect)
            self._apply_panel_mask(self._quick)
        self._backdrop.raise_()
        self._animated_widget().raise_()
        self.raise_()
        self._request_quick_update()
        self._warmup_timer.start()

    @Slot()
    def _finalize_warmup(self) -> None:
        self._scene_warmed = True
        self._backdrop.hide()
        self.hide()

    def _begin_perf_sample(self, phase: str, start_rect: QRect, end_rect: QRect) -> None:
        if not app_perf_is_enabled():
            self._perf_started_at = None
            return
        self._perf_phase = phase
        self._perf_started_at = time.perf_counter()
        self._perf_tick_last_at = time.perf_counter()
        self._perf_tick_count = 0
        self._perf_tick_jank = 0
        self._perf_tick_max_gap_ms = 0.0
        self._perf_start_rect = QRect(start_rect)
        self._perf_end_rect = QRect(end_rect)
        self._perf_tick_timer.start()

    @Slot()
    def _on_animation_finished(self) -> None:
        if not app_perf_is_enabled() or self._perf_started_at is None:
            return
        self._perf_tick_timer.stop()
        elapsed_ms = (time.perf_counter() - self._perf_started_at) * 1000.0
        current_rect = (
            self._close_proxy.geometry()
            if self._close_proxy.isVisible()
            else self._animated_widget().geometry()
        )
        app_perf_mark(
            "desktop.supply.qml_drawer.animation",
            elapsed_ms,
            phase=self._perf_phase or "unknown",
            frames=self._perf_tick_count,
            fps="n/a",
            max_gap_ms="0.00",
            jank_frames=0,
            tick_count=self._perf_tick_count,
            tick_jank=self._perf_tick_jank,
            tick_max_gap_ms=f"{self._perf_tick_max_gap_ms:.2f}",
            drawer_width=self._panel_width,
            host_width=self.width(),
            start_x=self._perf_start_rect.x(),
            end_x=self._perf_end_rect.x(),
            current_x=current_rect.x(),
            current_y=current_rect.y(),
            current_width=current_rect.width(),
            current_height=current_rect.height(),
            content_visible=self.isVisible(),
        )
        self._perf_started_at = None

    @Slot()
    def _on_perf_tick(self) -> None:
        if not app_perf_is_enabled() or self._perf_started_at is None:
            return
        now = time.perf_counter()
        if self._perf_tick_last_at is not None:
            gap_ms = (now - self._perf_tick_last_at) * 1000.0
            self._perf_tick_max_gap_ms = max(self._perf_tick_max_gap_ms, gap_ms)
            if gap_ms > 20.0:
                self._perf_tick_jank += 1
        self._perf_tick_last_at = now
        self._perf_tick_count += 1

    @Slot()
    def _finalize_hide(self) -> None:
        self._bridge.set_open(False)
        self._bridge.set_mask_field_values(False)
        self._deferred_quick_hide_timer.stop()
        self._close_start_timer.stop()
        self._open_finalize_timer.stop()
        self._backdrop.set_alpha(0.0)
        self._backdrop.hide()
        self._close_proxy_animation.stop()
        self._close_proxy.hide()
        self._close_proxy.clear()
        self._pending_open_start_rect = QRect()
        self._pending_open_end_rect = QRect()
        self._pending_close_start_rect = QRect()
        self._pending_close_end_rect = QRect()
        if self._quick_host is not None:
            self._quick_host.show()
        self._quick.show()
        self.hide()

    def _request_quick_update(self) -> None:
        if hasattr(self._quick_view, "requestUpdate"):
            self._quick_view.requestUpdate()
            return
        self._quick_view.update()

    def _animated_widget(self) -> QWidget:
        return self._quick_host or self._quick

    def _show_real_widget(self) -> None:
        if self._quick_host is not None:
            self._quick_host.show()
        self._quick.show()

    def _sync_real_widget_to_proxy(self) -> None:
        if not self._close_proxy.isVisible():
            return
        animated_widget = self._animated_widget()
        animated_widget.setGeometry(self._close_proxy.geometry())
        self._apply_panel_mask(animated_widget)
        self._show_real_widget()
        self._close_proxy.hide()
        self._close_proxy.clear()

    def _apply_panel_mask(self, widget: QWidget) -> None:
        if not self._is_windows:
            return
        rect = widget.rect()
        if rect.isEmpty():
            return
        path = QPainterPath()
        path.addRoundedRect(
            float(rect.x()),
            float(rect.y()),
            float(rect.width()),
            float(rect.height()),
            float(self._panel_radius),
            float(self._panel_radius),
        )
        widget.setMask(QRegion(path.toFillPolygon().toPolygon()))
