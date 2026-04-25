from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from gui.data_models import InventoryItemData

ALERT_CRITICAL = "Stock crítico"
ALERT_EXPIRING = "Por vencer"
ALERT_STOCKOUT_RISK = "Riesgo de quiebre"
ALERT_EXPIRATION_RISK = "Riesgo por vencimiento"
ALERT_NONE = "Sin alertas"

ALERT_ORDER = {
    ALERT_CRITICAL: 0,
    ALERT_EXPIRATION_RISK: 1,
    ALERT_STOCKOUT_RISK: 2,
    ALERT_EXPIRING: 3,
    ALERT_NONE: 99,
}


@dataclass(slots=True)
class SupplyAlertSummary:
    supply_id: int
    available_qty: int
    reserved_qty: int
    critical_qty: int | None
    expiring_qty: int
    next_expiration_days: int | None
    labels: list[str]


def ordered_alert_labels(labels: Iterable[str]) -> list[str]:
    unique = {str(label).strip() for label in labels if str(label).strip()}
    ordered = sorted(unique, key=lambda label: ALERT_ORDER.get(label, 98))
    return ordered or [ALERT_NONE]


def primary_alert_label(labels: Iterable[str]) -> str:
    return ordered_alert_labels(labels)[0]


def available_qty(item: InventoryItemData) -> int:
    qty = item.quantity or 0
    reserved = item.reserved_qty or 0
    return max(qty - reserved, 0)


def summarize_supply_alerts(
    rows: list[InventoryItemData],
    *,
    stockout_supply_ids: set[int] | None = None,
    horizon_days: int = 30,
) -> dict[int, SupplyAlertSummary]:
    stockout_supply_ids = stockout_supply_ids or set()
    grouped: dict[int, SupplyAlertSummary] = {}

    for item in rows:
        supply_id = item.supply_id
        if not isinstance(supply_id, int):
            continue
        group = grouped.setdefault(
            supply_id,
            SupplyAlertSummary(
                supply_id=supply_id,
                available_qty=0,
                reserved_qty=0,
                critical_qty=item.critical_qty,
                expiring_qty=0,
                next_expiration_days=None,
                labels=[],
            ),
        )
        if group.critical_qty is None and item.critical_qty is not None:
            group.critical_qty = item.critical_qty

        days = item.days_to_expire
        is_expired = isinstance(days, int) and days < 0
        usable_qty = available_qty(item)
        if not is_expired:
            group.available_qty += usable_qty
            group.reserved_qty += int(item.reserved_qty or 0)

        if isinstance(days, int) and 0 <= days <= horizon_days:
            group.expiring_qty += usable_qty
            current_next = group.next_expiration_days
            if current_next is None or days < current_next:
                group.next_expiration_days = days

    summaries: dict[int, SupplyAlertSummary] = {}
    for supply_id, group in grouped.items():
        labels: list[str] = []
        available = group.available_qty
        critical_qty = group.critical_qty
        expiring_qty = group.expiring_qty
        next_expiration_days = group.next_expiration_days

        if isinstance(critical_qty, int) and available <= critical_qty:
            labels.append(ALERT_CRITICAL)
        if (
            isinstance(critical_qty, int)
            and available > critical_qty
            and expiring_qty > 0
            and available - expiring_qty <= critical_qty
        ):
            labels.append(ALERT_EXPIRATION_RISK)
        if supply_id in stockout_supply_ids:
            labels.append(ALERT_STOCKOUT_RISK)
        if next_expiration_days is not None:
            labels.append(ALERT_EXPIRING)

        summaries[supply_id] = SupplyAlertSummary(
            supply_id=supply_id,
            available_qty=available,
            reserved_qty=group.reserved_qty,
            critical_qty=critical_qty if isinstance(critical_qty, int) else None,
            expiring_qty=expiring_qty,
            next_expiration_days=next_expiration_days,
            labels=ordered_alert_labels(labels),
        )
    return summaries


__all__ = [
    "ALERT_CRITICAL",
    "ALERT_EXPIRATION_RISK",
    "ALERT_EXPIRING",
    "ALERT_NONE",
    "ALERT_ORDER",
    "ALERT_STOCKOUT_RISK",
    "SupplyAlertSummary",
    "available_qty",
    "ordered_alert_labels",
    "primary_alert_label",
    "summarize_supply_alerts",
]
