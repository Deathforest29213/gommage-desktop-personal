import asyncio
import re
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Mapping, cast

import qasync
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo  # type: ignore
from PySide6.QtCore import QByteArray, QMimeData, Qt, Slot
from PySide6.QtGui import QClipboard, QColor, QGuiApplication
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from auth.access_policy import TAB_EXPIRING, TAB_INVENTORY
from data_platform.services.online.supply import (
    list_expiring_page,
    list_inventory_page,
    list_products_page,
    list_residues_page,
)
from data_platform.types.supply import SupplyItem
from gui.components.atom import ExportResultDialog
from gui.components.molecule.section_card import SectionCard
from gui.components.particle.button import Button
from gui.data_models import ExpiringItemData, InventoryItemData
from gui.inventory_alerts import (
    ALERT_CRITICAL,
    ALERT_EXPIRATION_RISK,
    ALERT_EXPIRING,
    ALERT_NONE,
    ALERT_STOCKOUT_RISK,
    available_qty,
    ordered_alert_labels,
    summarize_supply_alerts,
)
from gui.style.depth_utils import adjust_lightness, apply_shadow
from gui.style.perf import span as theme_perf_span
from gui.style.theme import ThemeDefinition, ThemeManager
from gui.utils import (
    clear_layout,
    get_resource,
    parse_expiring_items,
    parse_inventory_items,
    show_snack_label,
    to_local,
)
from perf import span as app_perf_span


def _parse_iso_date(date_str: str) -> date | None:
    if not date_str:
        return None
    try:
        if "T" in date_str:
            date_part = date_str.split("T")[0]
        else:
            date_part = date_str.split(" ")[0]
        return datetime.strptime(date_part, "%Y-%m-%d").date()
    except Exception:
        return None


def _apply_excel_table(
    worksheet: object,
    table_name: str,
    total_rows: int,
    total_cols: int,
    style_name: str = "TableStyleMedium9",
) -> None:
    if total_rows <= 1:
        return
    end_col_letter = get_column_letter(total_cols)
    ref = f"A1:{end_col_letter}{total_rows}"
    tab = Table(displayName=table_name, ref=ref)
    style = TableStyleInfo(
        name=style_name,
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    tab.tableStyleInfo = style
    worksheet.add_table(tab)  # type: ignore


def _autosize_columns(worksheet: object, total_cols: int) -> None:
    for col_idx in range(1, total_cols + 1):
        column = list(worksheet.iter_cols(min_col=col_idx, max_col=col_idx))[0]  # type: ignore
        max_len = 0
        for cell in column:
            if cell.value:
                max_len = max(max_len, len(str(cell.value)))
        worksheet.column_dimensions[get_column_letter(col_idx)].width = min(  # type: ignore
            max_len + 2, 60
        )


def _force_text(val: object) -> str:
    if val is None:
        return ""
    return str(val)


def _display_date(value: object) -> str:
    if isinstance(value, datetime | date):
        return to_local(value)
    if isinstance(value, str):
        parsed = _parse_iso_date(value)
        return to_local(parsed)
    return ""


def _excel_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return _parse_iso_date(value)
    return None


def _to_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _sheet_row_count(rows: list[list[object]]) -> int:
    return len(rows) + 1


def _apply_excel_date_formats(
    worksheet: object,
    total_rows: int,
    date_columns: set[int],
) -> None:
    if total_rows <= 1:
        return
    for column_index in date_columns:
        for row_index in range(2, total_rows + 1):
            worksheet.cell(row=row_index, column=column_index).number_format = "DD/MM/YYYY"  # type: ignore[attr-defined]


def _stockout_supply_ids_from_widget(widget: object) -> set[int]:
    raw_ids = getattr(widget, "_inventory_stockout_risk_supply_ids", set()) or set()
    supply_ids: set[int] = set()
    for raw_id in raw_ids:
        if isinstance(raw_id, int):
            supply_ids.add(raw_id)
            continue
        try:
            supply_ids.add(int(raw_id))
        except (TypeError, ValueError):
            continue
    return supply_ids


def _expiring_status_label(item: ExpiringItemData) -> str:
    days = item.days_to_expire
    if days < 0:
        return "Vencido"
    if days <= 7:
        return "Por vencer en 1 semana"
    if days <= 14:
        return "Por vencer en 2 semanas"
    if days <= 30:
        return "Por vencer en 1 mes"
    if days <= 60:
        return "Por vencer en 2 meses"
    return "Vigente"


def _inventory_item_status_label(item: InventoryItemData) -> str:
    if isinstance(item.critical_qty, int) and available_qty(item) <= item.critical_qty:
        return ALERT_CRITICAL
    days = item.days_to_expire
    if isinstance(days, int) and 0 <= days <= 30:
        return ALERT_EXPIRING
    return "OK"


def _merge_inventory_status(current: str, candidate: str) -> str:
    priority = {
        ALERT_CRITICAL: 4,
        ALERT_EXPIRATION_RISK: 3,
        ALERT_STOCKOUT_RISK: 2,
        ALERT_EXPIRING: 1,
        "OK": 0,
    }
    return current if priority.get(current, 0) >= priority.get(candidate, 0) else candidate


def _inventory_group_key(item: InventoryItemData, *, scope: str) -> tuple[int, int | None]:
    if scope == "location":
        return (item.supply_id, item.location_id)
    return (item.supply_id, None)


def _inventory_expiration_risk_keys(
    items: list[InventoryItemData], *, scope: str, horizon_days: int = 30
) -> set[tuple[int, int | None]]:
    grouped: dict[tuple[int, int | None], dict[str, int | None]] = {}
    flagged: set[tuple[int, int | None]] = set()
    for item in items:
        key = _inventory_group_key(item, scope=scope)
        aggregate = grouped.setdefault(
            key,
            {
                "critical_qty": item.critical_qty,
                "available_qty": 0,
                "expiring_qty": 0,
            },
        )
        if aggregate["critical_qty"] is None and item.critical_qty is not None:
            aggregate["critical_qty"] = item.critical_qty
        usable_qty = available_qty(item)
        aggregate["available_qty"] = _to_int(aggregate["available_qty"]) + usable_qty
        if isinstance(item.days_to_expire, int) and 0 <= item.days_to_expire <= horizon_days:
            aggregate["expiring_qty"] = _to_int(aggregate["expiring_qty"]) + usable_qty
    for key, aggregate in grouped.items():
        critical_qty = aggregate["critical_qty"]
        available_total = _to_int(aggregate["available_qty"])
        expiring_total = _to_int(aggregate["expiring_qty"])
        if not isinstance(critical_qty, int):
            continue
        if available_total <= critical_qty:
            continue
        if expiring_total > 0 and available_total - expiring_total <= critical_qty:
            flagged.add(key)
    return flagged


def _build_supply_sheet_rows(
    products: list[dict[str, object]],
    inventory_items: list[InventoryItemData],
    *,
    stockout_supply_ids: set[int],
) -> list[list[object]]:
    summaries = summarize_supply_alerts(
        inventory_items,
        stockout_supply_ids=stockout_supply_ids,
    )
    rows: list[list[object]] = []
    for product in products:
        product_id = _to_int(product.get("id"), default=-1)
        summary = summaries.get(product_id)
        labels = ordered_alert_labels(summary.labels) if summary is not None else [ALERT_NONE]
        critical_qty_raw = product.get("critical_qty")
        critical_qty = None if critical_qty_raw in (None, "") else _to_int(critical_qty_raw)
        rows.append(
            [
                product.get("name") or "",
                product.get("family_name") or "",
                _force_text(product.get("sku")),
                "Sin mínimo" if critical_qty is None else critical_qty,
                " · ".join(labels or [ALERT_NONE]),
            ]
        )
    return sorted(rows, key=lambda row: (str(row[0]).casefold(), str(row[2]).casefold()))


def _build_inventory_aggregate_sheet_rows(
    inventory_items: list[InventoryItemData],
    *,
    scope: str,
    stockout_supply_ids: set[int],
) -> list[list[object]]:
    expiration_risk_keys = _inventory_expiration_risk_keys(inventory_items, scope=scope)
    buckets: dict[tuple[int, int | None], list[object]] = {}
    next_expirations: dict[tuple[int, int | None], datetime] = {}
    for item in inventory_items:
        key = _inventory_group_key(item, scope=scope)
        location_label = (
            item.location_name or str(item.location_id) if scope == "location" else "Consolidado"
        )
        current = buckets.get(key)
        status = _inventory_item_status_label(item)
        if current is None:
            current = [
                item.supply_name or "",
                item.sku or "",
                location_label,
                available_qty(item),
                1,
                "—",
                status,
            ]
            buckets[key] = current
        else:
            current[3] = _to_int(current[3]) + available_qty(item)
            current[4] = _to_int(current[4]) + 1
            current[6] = _merge_inventory_status(str(current[6]), status)
        if isinstance(item.expiration_date, datetime):
            current_min = next_expirations.get(key)
            if current_min is None or item.expiration_date < current_min:
                next_expirations[key] = item.expiration_date
                current[5] = to_local(item.expiration_date)
        if key in expiration_risk_keys:
            current[6] = _merge_inventory_status(str(current[6]), ALERT_EXPIRATION_RISK)
        if item.supply_id in stockout_supply_ids:
            current[6] = _merge_inventory_status(str(current[6]), ALERT_STOCKOUT_RISK)
    rows = list(buckets.values())
    return sorted(rows, key=lambda row: (str(row[0]).casefold(), str(row[2]).casefold()))


def _build_inventory_lot_sheet_rows(inventory_items: list[InventoryItemData]) -> list[list[object]]:
    rows: list[list[object]] = [
        [
            item.supply_name or item.supply_id,
            item.batch_code or "",
            item.location_name or item.location_id,
            available_qty(item),
        ]
        for item in inventory_items
    ]
    return sorted(
        rows,
        key=lambda row: (
            str(row[0]).casefold(),
            str(row[2]).casefold(),
            str(row[1]).casefold(),
        ),
    )


def _build_expiring_sheet_rows(
    expiring_items: list[ExpiringItemData], *, pro_mode: bool
) -> list[list[object]]:
    rows: list[list[object]] = []
    ordered_items = sorted(
        expiring_items,
        key=lambda item: (
            item.expiration_date or datetime.max,
            str(item.supply_name or "").casefold(),
            str(item.batch_code or "").casefold(),
        ),
    )
    for item in ordered_items:
        rows.append(
            [
                item.supply_name,
                item.sku,
                item.batch_code,
                item.location_name or "",
                item.quantity,
                _excel_date(item.expiration_date) if pro_mode else to_local(item.expiration_date),
                _expiring_status_label(item),
            ]
        )
    return rows


def _build_residues_sheet_rows(
    residues: list[dict[str, object]], *, pro_mode: bool
) -> list[list[object]]:
    rows: list[list[object]] = []
    ordered_residues = sorted(
        residues,
        key=lambda row: (
            str(row.get("supply_name") or "").casefold(),
            str(row.get("location_name") or "").casefold(),
            str(row.get("sku") or "").casefold(),
        ),
    )
    for row in ordered_residues:
        expiration_value = row.get("expiration_date")
        rows.append(
            [
                row.get("supply_name") or "",
                _force_text(row.get("sku")),
                row.get("location_name") or "",
                row.get("quantity") or 0,
                _excel_date(expiration_value) if pro_mode else _display_date(expiration_value),
            ]
        )
    return rows


if TYPE_CHECKING:
    from auth.access_policy import AccessPolicy
    from data_platform.types.auth import UserInfoResponse
    from data_platform.types.data_models import InventoryAnalyticsKpisData
    from data_platform.types.inventory_analytics import InventoryStockoutRiskResponse
    from gui.app import MainWidget
    from pyside_query.query import Query
else:  # pragma: no cover
    MainWidget = object


class ProfileTabMixin:
    def setup_profile_tab(self) -> None:
        perfil_tab = cast(QWidget, getattr(self, "Perfil"))
        layout = cast(QVBoxLayout, getattr(self, "verticalLayout_2"))
        clear_layout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        self.profile_card = SectionCard("Perfil", "Control de cuenta", parent=perfil_tab)
        self.profile_change_password_button = self._build_change_password_button(perfil_tab)
        self.profile_card.setObjectName("profileSectionCard")
        self.profile_change_password_button.setObjectName("profileChangePasswordBtn")
        self.profile_change_password_button.setCursor(Qt.CursorShape.PointingHandCursor)

        body_layout = self.profile_card.body_layout()
        body_layout.setSpacing(16)
        horizontal_layout = QHBoxLayout()

        hero_frame = QFrame(self.profile_card)
        self.profile_avatar_label = QLabel("—", hero_frame)
        self.profile_avatar_label.setObjectName("profileAvatarCircle")
        self.profile_avatar_label.setFixedSize(64, 64)
        hero_frame.setProperty("variant", "profileHero")
        hero_frame.setObjectName("profileHeroFrame")
        hero_layout = QHBoxLayout(hero_frame)
        hero_layout.setContentsMargins(24, 16, 24, 16)
        hero_layout.setSpacing(16)

        self.profile_avatar_label.setProperty("variant", "profileAvatar")
        hero_layout.addWidget(self.profile_avatar_label, 0, Qt.AlignmentFlag.AlignCenter)

        hero_text_layout = QVBoxLayout()
        hero_text_layout.setContentsMargins(0, 0, 0, 0)
        hero_text_layout.setSpacing(6)
        self.profile_company_label = QLabel("—", hero_frame)
        self.profile_company_label.setProperty("variant", "profileCompany")
        hero_text_layout.addWidget(self.profile_company_label)
        self.profile_greeting_label = QLabel("Cargando perfil...", hero_frame)
        self.profile_greeting_label.setProperty("variant", "profileGreeting")
        hero_text_layout.addWidget(self.profile_greeting_label)
        hero_text_layout.addStretch(1)
        hero_layout.addLayout(hero_text_layout, stretch=1)
        self.profile_user_label = self.profile_greeting_label

        hero_layout.addWidget(self.profile_change_password_button, 0, Qt.AlignmentFlag.AlignCenter)
        body_layout.addWidget(hero_frame)
        self.profile_hero_frame = hero_frame

        self.profile_analytics_frame = QFrame(self.profile_card)
        self.profile_analytics_frame.setProperty("variant", "profileAnalytics")
        self.profile_analytics_frame.setObjectName("profileAnalyticsFrame")
        analytics_layout = QVBoxLayout(self.profile_analytics_frame)
        analytics_layout.setContentsMargins(24, 16, 24, 16)
        analytics_layout.setSpacing(12)

        analytics_header = QHBoxLayout()
        analytics_header.setContentsMargins(0, 0, 0, 0)
        analytics_header.setSpacing(8)
        analytics_badge = QLabel("Panel de stock", self.profile_analytics_frame)
        analytics_badge.setProperty("variant", "profileAnalyticsBadge")
        analytics_header.addWidget(analytics_badge, 0, Qt.AlignmentFlag.AlignLeft)
        analytics_header.addStretch(1)
        self.profile_analytics_updated_label = QLabel(
            "Actualizado: —", self.profile_analytics_frame
        )
        self.profile_analytics_updated_label.setProperty("variant", "profileAnalyticsUpdated")
        analytics_header.addWidget(
            self.profile_analytics_updated_label, 0, Qt.AlignmentFlag.AlignRight
        )
        analytics_layout.addLayout(analytics_header)

        analytics_hero = QFrame(self.profile_analytics_frame)
        analytics_hero.setProperty("variant", "profileAnalyticsHero")
        hero_block_layout = QVBoxLayout(analytics_hero)
        hero_block_layout.setContentsMargins(14, 12, 14, 12)
        hero_block_layout.setSpacing(10)

        hero_title = QLabel("Insumos en riesgo", analytics_hero)
        hero_title.setProperty("variant", "profileAnalyticsTitle")
        hero_block_layout.addWidget(hero_title)
        hero_subtitle = QLabel(
            "Ve qué grupos de insumos están cerca del punto de quiebre.", analytics_hero
        )
        hero_subtitle.setProperty("variant", "profileAnalyticsSubtitle")
        hero_subtitle.setWordWrap(True)
        hero_block_layout.addWidget(hero_subtitle)

        stats_row = QHBoxLayout()
        stats_row.setContentsMargins(0, 0, 0, 0)
        stats_row.setSpacing(12)

        stat_expiring = QFrame(analytics_hero)
        self.profile_analytics_expiring_card = stat_expiring
        stat_expiring.setProperty("variant", "profileAnalyticsStatLarge")
        stat_expiring_layout = QVBoxLayout(stat_expiring)
        stat_expiring_layout.setContentsMargins(0, 0, 0, 0)
        stat_expiring_layout.setSpacing(6)
        stat_expiring_label = QLabel("Por vencer", stat_expiring)
        stat_expiring_label.setProperty("variant", "profileAnalyticsStatLabel")
        stat_expiring_layout.addWidget(stat_expiring_label)
        self.profile_analytics_expiring_value = QLabel("—", stat_expiring)
        self.profile_analytics_expiring_value.setProperty("variant", "profileAnalyticsStatValue")
        stat_expiring_layout.addWidget(self.profile_analytics_expiring_value)
        stat_expiring_sub = QLabel("SKU", stat_expiring)
        stat_expiring_sub.setProperty("variant", "profileAnalyticsKpiLabel")
        stat_expiring_layout.addWidget(stat_expiring_sub)
        stats_row.addWidget(stat_expiring, 1)

        stat_stock = QFrame(analytics_hero)
        self.profile_analytics_critical_card = stat_stock
        stat_stock.setProperty("variant", "profileAnalyticsStatLarge")
        stat_stock_layout = QVBoxLayout(stat_stock)
        stat_stock_layout.setContentsMargins(0, 0, 0, 0)
        stat_stock_layout.setSpacing(6)
        stat_stock_label = QLabel("Stock crítico", stat_stock)
        stat_stock_label.setProperty("variant", "profileAnalyticsStatLabel")
        stat_stock_layout.addWidget(stat_stock_label)
        self.profile_analytics_critical_value = QLabel("—", stat_stock)
        self.profile_analytics_critical_value.setProperty("variant", "profileAnalyticsStatValue")
        stat_stock_layout.addWidget(self.profile_analytics_critical_value)
        stat_stock_sub = QLabel("insumos", stat_stock)
        stat_stock_sub.setProperty("variant", "profileAnalyticsKpiLabel")
        stat_stock_layout.addWidget(stat_stock_sub)
        stats_row.addWidget(stat_stock, 1)

        hero_block_layout.addLayout(stats_row)
        analytics_layout.addWidget(analytics_hero)

        kpi_row = QHBoxLayout()
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(12)

        sku_card = QFrame(self.profile_analytics_frame)
        sku_card.setProperty("variant", "profileAnalyticsStatSmall")
        sku_card_layout = QVBoxLayout(sku_card)
        sku_card_layout.setContentsMargins(0, 0, 0, 0)
        sku_card_layout.setSpacing(4)
        sku_label = QLabel("SKU activos", sku_card)
        sku_label.setProperty("variant", "profileAnalyticsKpiLabel")
        self.profile_analytics_sku_value = QLabel("—", sku_card)
        self.profile_analytics_sku_value.setProperty("variant", "profileAnalyticsKpiValue")
        sku_card_layout.addWidget(sku_label)
        sku_card_layout.addWidget(self.profile_analytics_sku_value)
        kpi_row.addWidget(sku_card, 1)

        residue_card = QFrame(self.profile_analytics_frame)
        residue_card.setProperty("variant", "profileAnalyticsStatSmall")
        residue_layout = QVBoxLayout(residue_card)
        residue_layout.setContentsMargins(0, 0, 0, 0)
        residue_layout.setSpacing(4)
        residue_label = QLabel("Insumos en residuos", residue_card)
        residue_label.setProperty("variant", "profileAnalyticsKpiLabel")
        self.profile_analytics_residues_value = QLabel("—", residue_card)
        self.profile_analytics_residues_value.setProperty("variant", "profileAnalyticsKpiValue")
        residue_layout.addWidget(residue_label)
        residue_layout.addWidget(self.profile_analytics_residues_value)
        kpi_row.addWidget(residue_card, 1)

        stockout_card = QFrame(self.profile_analytics_frame)
        self.profile_analytics_stockout_card = stockout_card
        stockout_card.setProperty("variant", "profileAnalyticsStatSmall")
        stockout_layout = QVBoxLayout(stockout_card)
        stockout_layout.setContentsMargins(0, 0, 0, 0)
        stockout_layout.setSpacing(4)
        stockout_label = QLabel("Riesgo de quiebre", stockout_card)
        stockout_label.setProperty("variant", "profileAnalyticsKpiLabel")
        self.profile_analytics_stockout_risk_value = QLabel("—", stockout_card)
        self.profile_analytics_stockout_risk_value.setProperty(
            "variant", "profileAnalyticsKpiValue"
        )
        stockout_layout.addWidget(stockout_label)
        stockout_layout.addWidget(self.profile_analytics_stockout_risk_value)
        kpi_row.addWidget(stockout_card, 1)

        expiration_risk_card = QFrame(self.profile_analytics_frame)
        self.profile_analytics_expiration_risk_card = expiration_risk_card
        expiration_risk_card.setProperty("variant", "profileAnalyticsStatSmall")
        expiration_risk_layout = QVBoxLayout(expiration_risk_card)
        expiration_risk_layout.setContentsMargins(0, 0, 0, 0)
        expiration_risk_layout.setSpacing(4)
        expiration_risk_label = QLabel("Riesgo por vencimiento", expiration_risk_card)
        expiration_risk_label.setProperty("variant", "profileAnalyticsKpiLabel")
        self.profile_analytics_expiration_risk_value = QLabel("—", expiration_risk_card)
        self.profile_analytics_expiration_risk_value.setProperty(
            "variant", "profileAnalyticsKpiValue"
        )
        expiration_risk_layout.addWidget(expiration_risk_label)
        expiration_risk_layout.addWidget(self.profile_analytics_expiration_risk_value)
        kpi_row.addWidget(expiration_risk_card, 1)

        analytics_layout.addLayout(kpi_row)
        self._configure_profile_inventory_shortcuts()

        license_frame = QFrame(self.profile_card)
        license_frame.setProperty("variant", "profileInfo")
        license_frame.setObjectName("profileLicenseFrame")
        license_layout = QVBoxLayout(license_frame)
        license_layout.setContentsMargins(24, 16, 24, 16)
        license_layout.setSpacing(12)

        license_title = QLabel("Licencia", license_frame)
        license_title.setProperty("variant", "profileInfoTitle")
        license_layout.addWidget(license_title, 0, Qt.AlignmentFlag.AlignLeft)

        license_row = QHBoxLayout()
        license_row.setContentsMargins(0, 0, 0, 0)
        license_row.setSpacing(12)
        self.profile_license_status = QWidget(license_frame)
        self.profile_license_status.setObjectName("profileLicenseStatus")
        self.profile_license_status.setProperty("status", "warning")
        status_layout = QHBoxLayout(self.profile_license_status)
        status_layout.setContentsMargins(10, 4, 10, 4)
        status_layout.setSpacing(6)

        self._license_icon_paths = {
            "success": get_resource("assets/icons/shield-checkmark-outline.svg"),
            "warning": get_resource("assets/icons/warning-outline.svg"),
        }
        self.profile_license_status_icon = QSvgWidget(self.profile_license_status)
        self.profile_license_status_icon.setObjectName("profileLicenseStatusIcon")
        self.profile_license_status_icon.setFixedSize(15, 15)
        status_layout.addWidget(self.profile_license_status_icon, 0, Qt.AlignmentFlag.AlignCenter)

        self.profile_license_status_text = QLabel("Por renovar", self.profile_license_status)
        self.profile_license_status_text.setObjectName("profileLicenseStatusText")
        status_layout.addWidget(self.profile_license_status_text)

        license_row.addWidget(self.profile_license_status, 0, Qt.AlignmentFlag.AlignLeft)
        self.profile_license_refresh_label = QLabel("Último refresh: —", license_frame)
        self.profile_license_refresh_label.setProperty("variant", "profileInfoValue")
        license_row.addWidget(self.profile_license_refresh_label, 0, Qt.AlignmentFlag.AlignLeft)
        license_row.addStretch(1)
        license_layout.addLayout(license_row)

        self.profile_offline_sync_button = Button(
            "Sincronizar plan offline", parent=license_frame, variant="primary"
        )
        self.profile_offline_sync_button.setObjectName("profileOfflineSyncButton")
        self.profile_offline_sync_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.profile_offline_sync_button.clicked.connect(
            lambda checked=False: cast("MainWidget", self)._on_offline_sync_retry_clicked()
        )
        self.profile_offline_sync_button.hide()
        license_layout.addWidget(self.profile_offline_sync_button, 0, Qt.AlignmentFlag.AlignLeft)

        horizontal_layout.addWidget(license_frame)

        role_frame = QFrame(self.profile_card)
        role_frame.setProperty("variant", "profileInfo")
        role_frame.setObjectName("profileRoleFrame")
        role_layout = QVBoxLayout(role_frame)
        role_layout.setContentsMargins(24, 16, 24, 16)
        role_layout.setSpacing(12)
        role_title = QLabel("Rol", role_frame)
        role_title.setProperty("variant", "profileInfoTitle")
        role_layout.addWidget(role_title, 0, Qt.AlignmentFlag.AlignLeft)
        self.profile_role_label = QLabel("—", role_frame)
        self.profile_role_label.setProperty("variant", "profileInfoValue")
        role_layout.addWidget(self.profile_role_label)
        horizontal_layout.addWidget(role_frame)
        horizontal_layout.setStretch(0, 1)
        horizontal_layout.setStretch(1, 1)
        body_layout.addLayout(horizontal_layout)

        email_frame = QFrame(self.profile_card)
        email_frame.setProperty("variant", "profileInfo")
        email_frame.setObjectName("profileEmailFrame")
        email_layout = QHBoxLayout(email_frame)
        email_layout.setContentsMargins(24, 16, 24, 16)
        email_layout.setSpacing(12)
        email_text_layout = QVBoxLayout()
        email_text_layout.setContentsMargins(0, 0, 0, 0)
        email_text_layout.setSpacing(6)
        email_title = QLabel("Correo electrónico", email_frame)
        email_title.setProperty("variant", "profileInfoTitle")
        email_text_layout.addWidget(email_title)
        self.profile_email_label = QLabel("—", email_frame)
        self.profile_email_label.setProperty("variant", "profileInfoValue")
        email_text_layout.addWidget(self.profile_email_label)
        email_layout.addLayout(email_text_layout, stretch=1)
        self.profile_copy_email_button = QToolButton(email_frame)
        self.profile_copy_email_button.setObjectName("profileCopyEmailButton")
        self.profile_copy_email_button.setText("⧉ Copiar")
        self.profile_copy_email_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.profile_copy_email_button.clicked.connect(self._copy_email_to_clipboard)
        email_layout.addWidget(self.profile_copy_email_button, 0, Qt.AlignmentFlag.AlignCenter)
        body_layout.addWidget(email_frame)
        body_layout.addWidget(self.profile_analytics_frame)
        body_layout.addStretch(1)
        self.profile_info_frames = [
            license_frame,
            role_frame,
            email_frame,
            self.profile_analytics_frame,
        ]

        layout.addWidget(self.profile_card)

        self._profile_defaults = {
            "full_name": "",
            "business_name": "",
            "role": "",
            "email": "",
        }
        self._profile_qss_template: str | None = None
        self._profile_qss_template_sections: dict[str, str] | None = None
        self._profile_qss_render_cache: dict[str, dict[str, str]] = {}
        self.update_profile_info(self._profile_defaults)

        parent = cast("MainWidget", self)
        parent.theme_manager.theme_changed.connect(self._update_theme)
        self._update_theme(parent.theme_manager.theme)
        self._set_inventory_summary_values(None)
        self._inventory_summary_query: "Query[InventoryAnalyticsKpisData] | None" = None
        self._inventory_stockout_risk_query: "Query[InventoryStockoutRiskResponse] | None" = None
        self._inventory_summary_query_started = False
        self._inventory_stockout_risk_query_started = False

    def apply_profile_access_policy(self, policy: "AccessPolicy") -> None:
        analytics_frame = getattr(self, "profile_analytics_frame", None)
        if isinstance(analytics_frame, QWidget):
            analytics_frame.setVisible(policy.can_view_profile_analytics())
            if not policy.can_view_profile_analytics():
                self._set_inventory_summary_values(None)
        button = getattr(self, "profile_change_password_button", None)
        if isinstance(button, Button):
            button.setEnabled(policy.can_change_password())

    def init_login_tab(self) -> None:
        from data_platform.queries.auth import use_info_user_query

        parent = cast("MainWidget", self)
        user_info_query = use_info_user_query()
        parent.queries.append(user_info_query)
        parent._user_info_query = user_info_query
        user_info_query.updated.connect(lambda data: self.set_user_status_label(data))

    def _init_inventory_analytics_kpis_query(self) -> None:
        from data_platform.queries.inventory_analytics import (
            use_inventory_analytics_startup_kpis_query,
        )

        summary_query = use_inventory_analytics_startup_kpis_query(expiring_weeks=4)
        parent = cast("MainWidget", self)
        parent.queries.append(summary_query)
        self._inventory_summary_query = summary_query
        summary_query.updated.connect(self._on_inventory_analytics_updated)
        summary_query.failed.connect(self._on_inventory_analytics_failed)

    def _init_inventory_stockout_risk_query(self) -> None:
        from data_platform.queries.inventory_analytics import (
            use_inventory_analytics_stockout_risk_query,
        )

        risk_query = use_inventory_analytics_stockout_risk_query(days=30)
        parent = cast("MainWidget", self)
        parent.queries.append(risk_query)
        self._inventory_stockout_risk_query = risk_query
        risk_query.updated.connect(self._on_inventory_analytics_updated)
        risk_query.failed.connect(self._on_inventory_analytics_failed)

    def ensure_profile_analytics_query(self) -> None:
        if self._inventory_summary_query_started:
            return
        self._inventory_summary_query_started = True
        self._init_inventory_analytics_kpis_query()

    def ensure_profile_stockout_risk_query(self) -> None:
        if self._inventory_stockout_risk_query_started:
            return
        self._inventory_stockout_risk_query_started = True
        self._init_inventory_stockout_risk_query()

    def _on_inventory_analytics_updated(self, _: object | None = None) -> None:
        self._set_inventory_summary_values(
            (self._inventory_summary_query.data if self._inventory_summary_query else None),
            (
                self._inventory_stockout_risk_query.data
                if self._inventory_stockout_risk_query
                else None
            ),
        )

    def _on_inventory_analytics_failed(self, error: Exception) -> None:
        from pyside_query.adapters import ServiceHTTP

        self._on_inventory_analytics_updated()
        parent = cast("MainWidget", self)
        if isinstance(error, ServiceHTTP) and error.status_code in (401, 403, 422):
            message = f"⚠️ Error al cargar analytics de inventario: {error}"
        else:
            message = f"⚠️ Error inesperado al cargar analytics: {error}"
        show_snack_label(parent, message, "error")

    def _configure_profile_inventory_shortcuts(self) -> None:
        self._make_profile_card_clickable(
            getattr(self, "profile_analytics_expiring_card", None),
            lambda: self._open_expiring_alerts("month"),
            "Abrir insumos por vencer",
        )
        self._make_profile_card_clickable(
            getattr(self, "profile_analytics_critical_card", None),
            lambda: self._open_inventory_alerts("critical"),
            "Abrir stock crítico",
        )
        self._make_profile_card_clickable(
            getattr(self, "profile_analytics_stockout_card", None),
            lambda: self._open_inventory_alerts("stockout_risk"),
            "Abrir riesgo de quiebre",
        )
        self._make_profile_card_clickable(
            getattr(self, "profile_analytics_expiration_risk_card", None),
            lambda: self._open_inventory_alerts("expiration_risk"),
            "Abrir riesgo por vencimiento",
        )

    def _make_profile_card_clickable(
        self,
        widget: object,
        callback: Callable[[], None],
        tooltip: str,
    ) -> None:
        if not isinstance(widget, QFrame):
            return
        widget.setCursor(Qt.CursorShape.PointingHandCursor)
        widget.setToolTip(tooltip)

        def _handle_mouse_press(event: object) -> None:
            callback()
            if event is not None and hasattr(event, "accept"):
                event.accept()

        widget.mousePressEvent = _handle_mouse_press  # type: ignore[method-assign]

    def _show_toolbar_tab(self, tab_index: int) -> None:
        parent = cast("MainWidget", self)
        parent._ensure_tab_initialized(tab_index)
        if 0 <= tab_index < len(parent._toolbar_targets):
            target_widget = parent._toolbar_targets[tab_index]
            if target_widget is None:
                return
            parent.content_stack.setCurrentWidget(target_widget)
            parent.toolbar.set_active_tab(tab_index)

    def _open_expiring_alerts(self, status_key: str | None) -> None:
        self._show_toolbar_tab(TAB_EXPIRING)
        parent = cast("MainWidget", self)
        focus = getattr(parent, "focus_expiring_status_filter", None)
        if callable(focus):
            focus(status_key)

    def _open_inventory_alerts(self, filter_kind: str) -> None:
        self._show_toolbar_tab(TAB_INVENTORY)
        parent = cast("MainWidget", self)
        focus = getattr(parent, "focus_inventory_alert_filter", None)
        if not callable(focus):
            return
        supply_ids: list[int] | None = None
        if filter_kind == "stockout_risk":
            risk_payload = (
                self._inventory_stockout_risk_query.data
                if self._inventory_stockout_risk_query
                else None
            )
            if isinstance(risk_payload, Mapping):
                raw_items = risk_payload.get("items")
                if isinstance(raw_items, list):
                    supply_ids = []
                    for item in raw_items:
                        if not isinstance(item, Mapping):
                            continue
                        if str(item.get("risk_level") or "none") == "none":
                            continue
                        supply_id = item.get("supply_id")
                        if isinstance(supply_id, int):
                            supply_ids.append(supply_id)
        focus(filter_kind, supply_ids=supply_ids)

    def _build_change_password_button(self, perfil_tab: QWidget) -> Button:
        parent = cast("MainWidget", self)
        button = Button("Cambiar contraseña", parent=perfil_tab, variant="primary")
        button.setObjectName("profile_change_password_button")
        button.clicked.connect(
            lambda checked=False: parent.change_password_dialog.open_modal(allow_outside_close=True)
        )
        return button

    @Slot()
    def _copy_email_to_clipboard(self) -> None:
        email = self.profile_email_label.text().strip()
        if not email:
            return

        cb = QGuiApplication.clipboard()
        md = QMimeData()
        md.setText(email)
        cb.clear(mode=QClipboard.Mode.Clipboard)
        cb.setMimeData(md, mode=QClipboard.Mode.Clipboard)
        QGuiApplication.processEvents()
        parent = cast("MainWidget", self)
        show_snack_label(parent, "Correo copiado al portapapeles", "info")

    def update_profile_info(self, data: "Mapping[str, object] | UserInfoResponse") -> None:
        info = data if isinstance(data, Mapping) else cast(Mapping[str, object], data)
        defaults = self._profile_defaults
        full_name = str(info.get("full_name") or defaults["full_name"]).strip()
        business = str(info.get("business_name") or defaults["business_name"]).strip()
        role = str(info.get("role") or defaults["role"]).strip()
        email = str(info.get("email") or defaults["email"]).strip()

        initials = "".join(word[0] for word in full_name.split() if word)[:2].upper() or "—"
        greeting = f"Bienvenido, {full_name}" if full_name else "Bienvenido"

        self.profile_avatar_label.setText(initials)
        self.profile_company_label.setText(business or "—")
        self.profile_greeting_label.setText(greeting)
        self.profile_role_label.setText(role or "—")
        self.profile_email_label.setText(email or "—")

        self._profile_defaults.update(
            {
                "full_name": full_name,
                "business_name": business,
                "role": role,
                "email": email,
            }
        )

    def _set_license_icon_color(self, color: str, status: str) -> None:
        icon_widget = getattr(self, "profile_license_status_icon", None)
        if icon_widget is None:
            return
        svg_bytes = self._colored_license_svg(color, status)
        if svg_bytes:
            icon_widget.load(QByteArray(svg_bytes))

    def _colored_license_svg(self, color: str, status: str) -> bytes:
        icon_path = self._license_icon_paths.get(status) or next(
            iter(self._license_icon_paths.values())
        )
        try:
            svg_text = Path(icon_path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return b""
        hex_color = QColor(color).name()
        tinted_svg = re.sub(r"#[0-9A-Fa-f]{3,6}", hex_color, svg_text)
        tinted_svg = tinted_svg.replace("currentColor", hex_color)
        return tinted_svg.encode("utf-8")

    def set_user_status_label(self, data: "UserInfoResponse") -> None:
        if hasattr(self, "update_profile_info"):
            self.update_profile_info(data)
            return
        name = data["full_name"].split()[0]
        last_name = data["full_name"].split()[1]
        self.profile_user_label.setText(f"Bienvenido {name} {last_name} - {data['business_name']}")

    @staticmethod
    def _format_refresh_value(value: object) -> str:
        if value in (None, "", "—"):
            return "—"
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d")
        return str(value)

    @Slot(object)  # type: ignore[arg-type]
    def _update_theme(self, theme: ThemeDefinition) -> None:
        if not hasattr(self, "profile_card"):
            return
        tab = getattr(self, "Perfil", None)
        if isinstance(tab, QWidget) and not tab.isVisible():
            self._profile_theme_pending = True
            return
        self._profile_theme_pending = False

        with app_perf_span("desktop.theme.profile.handler.total", theme=theme.name):
            with theme_perf_span("profile.theme_changed.total"):
                with theme_perf_span("profile.theme_changed.load_qss"):
                    template = self._profile_qss_template
                    if template is None:
                        qss_path = get_resource("gui/tabs/profile_tab.qss")
                        with open(qss_path, "r") as f:
                            template = f.read()
                        self._profile_qss_template = template
                    sections = self._profile_qss_template_sections
                    if sections is None:
                        sections = self._split_profile_qss_template(template)
                        self._profile_qss_template_sections = sections

                colors = theme.colors
                radius_lg = theme.radius.lg
                radius_md = theme.radius.md

                status_prop = self.profile_license_status.property("status") or "success"
                if status_prop == "success":
                    status_bg = adjust_lightness(
                        colors.badge_success_bg, 0.16 if not theme.is_dark else -0.1
                    )
                    status_border = adjust_lightness(
                        colors.badge_success_bg, -0.2 if not theme.is_dark else -0.14
                    )
                    status_fg = colors.badge_success_text
                else:
                    status_bg = adjust_lightness(
                        colors.badge_warning_bg, 0.18 if not theme.is_dark else -0.08
                    )
                    status_border = adjust_lightness(
                        colors.warning, -0.12 if not theme.is_dark else -0.16
                    )
                    status_fg = colors.badge_warning_text

                replacements = {
                    "backdrop_top": adjust_lightness(
                        colors.background, 0.05 if not theme.is_dark else -0.02
                    ),
                    "backdrop_bottom": adjust_lightness(
                        colors.background, -0.04 if not theme.is_dark else -0.06
                    ),
                    "hero_top": adjust_lightness(
                        colors.surface_alt, 0.12 if not theme.is_dark else 0.1
                    ),
                    "hero_bottom": adjust_lightness(
                        colors.surface_hover, -0.02 if not theme.is_dark else -0.04
                    ),
                    "hero_border": adjust_lightness(
                        colors.border_subtle, 0.12 if not theme.is_dark else -0.04
                    ),
                    "info_top": adjust_lightness(
                        colors.surface, 0.05 if not theme.is_dark else 0.04
                    ),
                    "info_mid": adjust_lightness(
                        colors.surface, 0.01 if not theme.is_dark else 0.015
                    ),
                    "info_bottom": adjust_lightness(
                        colors.surface, -0.04 if not theme.is_dark else -0.05
                    ),
                    "info_border": adjust_lightness(
                        colors.border_subtle, -0.02 if not theme.is_dark else -0.01
                    ),
                    "avatar_bg": adjust_lightness(
                        colors.border_strong if not theme.is_dark else colors.text_muted,
                        0.12 if not theme.is_dark else -0.05,
                    ),
                    "avatar_border": adjust_lightness(
                        colors.border_strong if not theme.is_dark else colors.text_muted,
                        -0.18 if not theme.is_dark else -0.08,
                    ),
                    "status_bg": status_bg,
                    "status_border": status_border,
                    "status_fg": status_fg,
                    "copy_bg": adjust_lightness(
                        colors.surface, 0.02 if not theme.is_dark else -0.03
                    ),
                    "copy_border": adjust_lightness(
                        colors.border_subtle, -0.02 if not theme.is_dark else -0.015
                    ),
                    "copy_hover_border": adjust_lightness(
                        colors.accent, -0.12 if not theme.is_dark else -0.05
                    ),
                    "accent_pressed_border": adjust_lightness(colors.accent_pressed, -0.05),
                    "text_primary": colors.text_primary,
                    "text_secondary": colors.text_secondary,
                    "text_on_accent": colors.text_on_accent,
                    "accent": colors.accent,
                    "accent_soft": colors.accent_soft,
                    "accent_pressed": colors.accent_pressed,
                    "radius_lg": radius_lg,
                    "radius_md": radius_md,
                    "typography_weight_semibold": theme.typography.weight_semibold,
                    "typography_heading": theme.typography.heading,
                    "typography_weight_medium": theme.typography.weight_medium,
                }

                with theme_perf_span("profile.theme_changed.render_qss"):
                    stylesheets = self._profile_qss_render_cache.get(theme.name)
                    if stylesheets is None:
                        stylesheets = {}
                        for section_name, section_template in sections.items():
                            rendered = section_template
                            for key, value in replacements.items():
                                rendered = rendered.replace(f"{{{key}}}", str(value))
                            stylesheets[section_name] = rendered
                        self._profile_qss_render_cache[theme.name] = stylesheets

                perfil_tab = cast(QWidget, getattr(self, "Perfil"))
                with theme_perf_span("profile.theme_changed.apply_stylesheet"):
                    perfil_tab.setStyleSheet(stylesheets.get("root", ""))
                    self.profile_card.setStyleSheet(stylesheets.get("content", ""))

                base_shadow_color = colors.border_strong if not theme.is_dark else colors.background
                with theme_perf_span("profile.theme_changed.apply_shadows"):
                    apply_shadow(self.profile_card, base_color=base_shadow_color, theme=theme)
                    apply_shadow(self.profile_hero_frame, base_color=base_shadow_color, theme=theme)
                    for frame in getattr(self, "profile_info_frames", []):
                        apply_shadow(frame, base_color=base_shadow_color, theme=theme)

                with theme_perf_span("profile.theme_changed.license_icon"):
                    self._set_license_icon_color(status_fg, status_prop)

    @staticmethod
    def _split_profile_qss_template(template: str) -> dict[str, str]:
        root_marker = "QWidget#Perfil {"
        hero_marker = "#profileHeroFrame {"
        root_start = template.find(root_marker)
        hero_start = template.find(hero_marker)
        if root_start < 0 or hero_start < 0:
            return {
                "root": template,
                "content": template,
            }
        return {
            "root": template[root_start:hero_start].strip(),
            "content": template[hero_start:].strip(),
        }

    @staticmethod
    def _count_high_stockout_risk_items(risk_payload: object | None) -> int | None:
        if not isinstance(risk_payload, Mapping):
            return None
        items = risk_payload.get("items")
        if not isinstance(items, list):
            return None

        count = 0
        for entry in items:
            if not isinstance(entry, Mapping):
                continue
            risk_level = str(entry.get("risk_level") or "").strip().lower()
            if risk_level in {"high", "critical", "alto", "crítico", "critico"}:
                count += 1
        return count

    def _set_inventory_summary_values(
        self,
        data: object | None,
        stockout_risk: object | None = None,
    ) -> None:
        expiring_label = getattr(self, "profile_analytics_expiring_value", None)
        critical_label = getattr(self, "profile_analytics_critical_value", None)
        sku_label = getattr(self, "profile_analytics_sku_value", None)
        residues_label = getattr(self, "profile_analytics_residues_value", None)
        stockout_label = getattr(self, "profile_analytics_stockout_risk_value", None)
        expiration_risk_label = getattr(self, "profile_analytics_expiration_risk_value", None)
        if (
            expiring_label is None
            or critical_label is None
            or sku_label is None
            or residues_label is None
            or stockout_label is None
            or expiration_risk_label is None
        ):
            return

        if data is None:
            expiring_label.setText("—")
            critical_label.setText("—")
            sku_label.setText("—")
            residues_label.setText("—")
            stockout_label.setText("—")
            expiration_risk_label.setText("—")
            self._set_inventory_summary_updated_label(None)
            return

        kpis = data
        if hasattr(data, "kpis"):
            kpis = getattr(data, "kpis", None)
        if kpis is None:
            expiring_label.setText("—")
            critical_label.setText("—")
            sku_label.setText("—")
            residues_label.setText("—")
            stockout_label.setText("—")
            expiration_risk_label.setText("—")
            self._set_inventory_summary_updated_label(None)
            return

        expiring = getattr(kpis, "expiring_soon_batches", None)
        total_items = getattr(kpis, "total_items", None)
        residues_units = getattr(kpis, "residues_units", None)
        critical_items = getattr(kpis, "critical_items", None)
        stockout_risk_items = getattr(kpis, "stockout_risk_items", None)
        expiration_risk_items = getattr(kpis, "expiration_risk_items", None)

        expiring_label.setText(str(expiring if expiring is not None else 0))
        critical_label.setText(str(critical_items if critical_items is not None else 0))
        sku_label.setText(str(total_items) if total_items is not None else "—")
        residues_label.setText(str(residues_units if residues_units is not None else 0))
        stockout_label.setText(str(stockout_risk_items if stockout_risk_items is not None else 0))
        expiration_risk_label.setText(
            str(expiration_risk_items if expiration_risk_items is not None else 0)
        )
        self._set_inventory_summary_updated_label(datetime.now())

    def _set_inventory_summary_updated_label(self, timestamp: datetime | None) -> None:
        label = getattr(self, "profile_analytics_updated_label", None)
        if label is None:
            return
        if timestamp is None:
            label.setText("Actualizado: —")
            return
        try:
            local_ts = timestamp.astimezone()
        except Exception:
            local_ts = timestamp
        label.setText(f"Actualizado: {local_ts.strftime('%H:%M')}")

    # ── Export System ──────────────────────────────────────────────

    def _reset_export_modal_style(self) -> None:
        parent = cast("MainWidget", self)
        parent.modal.panel.setFixedSize(500, 200)
        bg = "#1c1c1c" if ThemeManager._current_theme_name == "dark" else "#ffffff"
        parent.modal.panel.setStyleSheet(f"#panel {{ background: {bg}; border-radius: 12px; }}")

    def _open_export_selection_modal(self) -> None:
        parent = cast("MainWidget", self)
        parent.modal.clear_widgets()
        self._reset_export_modal_style()

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setSpacing(16)

        title = QLabel("Seleccione el formato de Exportación", container)
        title.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(title)

        desc = QLabel("¿Cómo deseas descargar el reporte del negocio?", container)
        layout.addWidget(desc)

        btn_layout = QHBoxLayout()
        btn_standard = Button("Excel Estándar", parent=container, variant="secondary")
        btn_standard.clicked.connect(lambda: self._start_export("standard"))
        btn_pro = Button(
            "Excel de Análisis (Tablas Enriquecidas)",
            parent=container,
            variant="primary",
        )
        btn_pro.clicked.connect(lambda: self._start_export("pro"))
        btn_layout.addWidget(btn_standard)
        btn_layout.addWidget(btn_pro)

        layout.addLayout(btn_layout)

        parent.modal.add_widget(container)
        parent.modal.set_panel_positioner(None)
        parent.modal.set_backdrop_max_alpha(160)
        parent.modal.show_with_fade()

    def _start_export(self, mode: str) -> None:
        parent = cast("MainWidget", self)
        parent.modal.clear_widgets()
        asyncio.create_task(self._process_export(mode))

    async def _process_export(self, mode: str) -> None:
        parent = cast("MainWidget", self)
        try:
            parent.loading_dialog.config_loading_bar(0, 10)
            parent.loading_dialog.set_loading_bar_value(0)
            parent.loading_dialog.set_loading(True, show_progress=True)

            BATCH_SIZE = 200
            page_insumos = await list_products_page(page_size=BATCH_SIZE)
            page_inventario = await list_inventory_page(page_size=BATCH_SIZE)
            page_residuos = await list_residues_page(page_size=BATCH_SIZE)
            page_vencimientos = await list_expiring_page(include_expired=True, page_size=BATCH_SIZE)

            total_count = sum(
                p.get("count", 0)
                for p in (
                    page_insumos,
                    page_inventario,
                    page_residuos,
                    page_vencimientos,
                )
            )
            parent.loading_dialog.config_loading_bar(0, max(total_count, 1))
            current_progress = 0

            async def pull_remaining(
                first_page: Mapping[str, object],
                fetcher_func: object,
                **kwargs: object,
            ) -> list[dict[str, object]]:
                nonlocal current_progress
                results = list(cast(list[dict[str, object]], first_page.get("results", [])))
                current_progress += len(results)
                parent.loading_dialog.set_loading_bar_value(current_progress)

                next_page = first_page.get("next")
                while next_page:
                    page = await fetcher_func(next_page=next_page, page_size=BATCH_SIZE, **kwargs)  # type: ignore
                    items = cast(
                        list[dict[str, object]],
                        getattr(page, "get", lambda k, d: d)("results", []),
                    )
                    results.extend(items)

                    current_progress += len(items)
                    parent.loading_dialog.set_loading_bar_value(current_progress)
                    next_page = getattr(page, "get", lambda k: None)("next")
                return results

            data_insumos = await pull_remaining(page_insumos, list_products_page)
            data_inventario = await pull_remaining(page_inventario, list_inventory_page)
            data_residuos = await pull_remaining(page_residuos, list_residues_page)
            data_vencimientos = await pull_remaining(
                page_vencimientos, list_expiring_page, include_expired=True
            )
            is_pro = mode == "pro"
            inventory_scope = str(getattr(self, "_inventory_alert_scope", "consolidated") or "")
            if inventory_scope not in {"consolidated", "location"}:
                inventory_scope = "consolidated"
            stockout_supply_ids = _stockout_supply_ids_from_widget(self)
            inventory_items = parse_inventory_items(cast(list[SupplyItem], data_inventario))
            expiring_items = parse_expiring_items(cast(list[SupplyItem], data_vencimientos))

            # ── Excel Generation (Offloaded to thread) ──
            def _build_workbook() -> Workbook:
                wb = Workbook()

                def add_sheet(
                    title: str,
                    headers: list[str],
                    rows: list[list[object]],
                    *,
                    date_columns: set[int] | None = None,
                    force_active: bool = False,
                ) -> None:
                    ws = wb.active if force_active else wb.create_sheet(title)
                    if force_active:
                        ws.title = title
                    ws.append(headers)
                    if not is_pro:
                        for cell in ws[1]:
                            cell.font = Font(bold=True)
                    for row in rows:
                        ws.append(row)
                    total_rows = _sheet_row_count(rows)
                    if is_pro:
                        _apply_excel_table(
                            ws,
                            title.replace(" ", "_"),
                            total_rows,
                            len(headers),
                        )
                        ws.freeze_panes = "A2"
                        _apply_excel_date_formats(ws, total_rows, date_columns or set())
                    _autosize_columns(ws, len(headers))

                add_sheet(
                    "Insumos",
                    ["Nombre", "Familia", "SKU", "Stock mínimo", "Estado"],
                    _build_supply_sheet_rows(
                        data_insumos,
                        inventory_items,
                        stockout_supply_ids=stockout_supply_ids,
                    ),
                    force_active=True,
                )
                add_sheet(
                    "Inventario",
                    [
                        "Producto",
                        "SKU",
                        "Ubicación",
                        "Disponible total",
                        "Lotes",
                        "Próx. vencimiento",
                        "Estado",
                    ],
                    _build_inventory_aggregate_sheet_rows(
                        inventory_items,
                        scope=inventory_scope,
                        stockout_supply_ids=stockout_supply_ids,
                    ),
                )
                add_sheet(
                    "Lotes",
                    ["Producto", "Código de lote", "Ubicación", "Cantidad"],
                    _build_inventory_lot_sheet_rows(inventory_items),
                )
                add_sheet(
                    "Vencimientos",
                    [
                        "Producto",
                        "SKU",
                        "Lote",
                        "Ubicación",
                        "Cantidad",
                        "Fecha de vencimiento",
                        "Estado",
                    ],
                    _build_expiring_sheet_rows(expiring_items, pro_mode=is_pro),
                    date_columns={6},
                )
                add_sheet(
                    "Residuos",
                    ["Producto", "SKU", "Ubicación", "Cantidad", "Fecha de vencimiento"],
                    _build_residues_sheet_rows(data_residuos, pro_mode=is_pro),
                    date_columns={5},
                )
                return wb

            # Run purely CPU-bound work outside UI thread
            wb = await asyncio.to_thread(_build_workbook)

            parent.loading_dialog.set_loading(False)

            mode_prefix = "analisis" if is_pro else "estandar"
            filename = f"reporte_{mode_prefix}_{datetime.now().strftime('%d_%m_%Y_%H%M')}.xlsx"
            dialog = QFileDialog(parent)
            dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            dialog.setWindowTitle("Guardar Reporte Global (.xlsx)")
            dialog.setNameFilter("Excel (*.xlsx)")
            dialog.selectFile(filename)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

            @qasync.asyncSlot(str)
            async def on_file_selected(selected_path: str) -> None:
                parent.loading_dialog.set_loading(True)
                try:
                    await asyncio.to_thread(wb.save, selected_path)
                    parent.loading_dialog.set_loading(False)
                    await asyncio.sleep(0.35)  # Wait for loading_dialog fade animation
                    self._show_export_success(selected_path)
                except Exception as e:
                    parent.loading_dialog.set_loading(False)
                    await asyncio.sleep(0.35)
                    self._show_export_error(str(e))

            def on_rejected() -> None:
                show_snack_label(parent, "Exportación cancelada.", "info")

            dialog.fileSelected.connect(on_file_selected)
            dialog.rejected.connect(on_rejected)

            # Non-blocking open() prevents the dreaded QThreadStorage/qasync freeze
            dialog.open()

        except Exception as e:
            parent.loading_dialog.set_loading(False)
            self._show_export_error(str(e))

    def _show_export_success(self, path: str) -> None:
        parent = cast("MainWidget", self)
        dialog = ExportResultDialog(parent)
        dialog.show_success(path)

    def _show_export_error(self, error_msg: str) -> None:
        parent = cast("MainWidget", self)
        dialog = ExportResultDialog(parent)
        dialog.show_error(error_msg)
