"""Offline inventory analytics via local SQLite."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import TypedDict, cast

from peewee import fn

from data_platform.services.offline.supply import LOCAL_LOCATION_ID, LOCAL_LOCATION_NAME
from data_platform.types.inventory_analytics import (
    InventoryAnalyticsFamilyRow,
    InventoryAnalyticsKpisPayload,
    InventoryAnalyticsSummaryResponse,
    InventoryStockoutRiskItem,
    InventoryStockoutRiskResponse,
)
from db.generated_models import (
    Batch,
    InventoryBalance,
    Movement,
    MovementLine,
    Supply,
    SupplyFamily,
)


class SupplyMetric(TypedDict):
    supply_id: int
    supply_name: str
    sku: str
    critical_qty: int | None
    usable_qty: int
    expiring_qty: int


def _location_supported(location_id: int | None) -> bool:
    return location_id in (None, LOCAL_LOCATION_ID)


def get_inventory_analytics_startup_kpis(
    *,
    expiring_weeks: int = 4,
    location_id: int | None = None,
    family_id: str | None = None,
) -> InventoryAnalyticsKpisPayload:
    if not _location_supported(location_id):
        return InventoryAnalyticsKpisPayload(
            total_items=0,
            total_batches=0,
            total_stock_units=0,
            expiring_soon_batches=0,
            expired_batches=0,
            residues_units=0,
            low_stock_items=0,
            critical_items=0,
            stockout_risk_items=0,
            expiration_risk_items=0,
        )
    return _build_kpis(expiring_weeks=expiring_weeks, family_id=family_id)


def get_inventory_analytics_summary(
    *,
    expiring_weeks: int = 4,
    location_id: int | None = None,
    family_id: str | None = None,
) -> InventoryAnalyticsSummaryResponse:
    if not _location_supported(location_id):
        return InventoryAnalyticsSummaryResponse(kpis={}, by_family=[], by_location=[])

    kpis = _build_kpis(expiring_weeks=expiring_weeks, family_id=family_id)
    by_family = _build_family_breakdown(family_id=family_id)
    total_units = int(kpis.get("total_stock_units") or 0)
    return InventoryAnalyticsSummaryResponse(
        kpis=kpis,
        by_family=by_family,
        by_location=[
            {
                "location_id": LOCAL_LOCATION_ID,
                "location_name": LOCAL_LOCATION_NAME,
                "total_units": total_units,
            }
        ],
    )


def get_inventory_analytics_stockout_risk(
    *,
    days: int = 30,
    location_id: int | None = None,
    family_id: str | None = None,
) -> InventoryStockoutRiskResponse:
    if not _location_supported(location_id):
        return InventoryStockoutRiskResponse(horizon_days=days, items=[])
    items = _build_stockout_risk_items(days=days, family_id=family_id)
    return InventoryStockoutRiskResponse(horizon_days=days, items=items)


def _build_kpis(*, expiring_weeks: int, family_id: str | None) -> InventoryAnalyticsKpisPayload:
    today = date.today()
    horizon = today + timedelta(days=max(expiring_weeks, 0) * 7)
    supply_metrics = _aggregate_supply_metrics(
        family_id=family_id, today=today, expiring_limit=horizon
    )
    stockout_risk_items = len(
        [
            item
            for item in _build_stockout_risk_items(days=30, family_id=family_id)
            if item.get("risk_level") != "none"
        ]
    )

    supply_query = Supply.select()
    if family_id:
        supply_query = supply_query.where(Supply.family == family_id)
    total_items = supply_query.count()
    critical_items = 0
    expiration_risk_items = 0
    for agg in supply_metrics.values():
        critical_qty = agg["critical_qty"]
        if critical_qty is None:
            continue
        usable_qty = int(agg["usable_qty"])
        expiring_qty = int(agg["expiring_qty"])
        if usable_qty <= critical_qty:
            critical_items += 1
            continue
        if expiring_qty > 0 and usable_qty - expiring_qty <= critical_qty:
            expiration_risk_items += 1

    balance_query = (
        InventoryBalance.select(InventoryBalance, Batch, Supply).join(Batch).join(Supply)
    )
    if family_id:
        balance_query = balance_query.where(Supply.family == family_id)

    total_batches = Batch.select(Batch.id, Supply).join(Supply)
    if family_id:
        total_batches = total_batches.where(Supply.family == family_id)
    total_batches_count = total_batches.count()

    total_stock_units = int(
        (balance_query.clone().select(fn.COALESCE(fn.SUM(InventoryBalance.quantity), 0)).scalar())
        or 0
    )
    expiring_soon = (
        balance_query.clone()
        .where(
            InventoryBalance.quantity > 0,
            Batch.expiration_date.is_null(False),
            Batch.expiration_date >= today,
            Batch.expiration_date <= horizon,
        )
        .count()
    )
    expired_batches = (
        balance_query.clone()
        .where(
            InventoryBalance.quantity > 0,
            Batch.expiration_date.is_null(False),
            Batch.expiration_date < today,
        )
        .count()
    )
    residues_units = int(
        (
            balance_query.clone()
            .where(Batch.status.in_(("expired", "consumed")))
            .select(fn.COALESCE(fn.SUM(InventoryBalance.quantity), 0))
            .scalar()
        )
        or 0
    )
    return InventoryAnalyticsKpisPayload(
        total_items=total_items,
        total_batches=total_batches_count,
        total_stock_units=total_stock_units,
        expiring_soon_batches=expiring_soon,
        expired_batches=expired_batches,
        residues_units=residues_units,
        low_stock_items=critical_items,
        critical_items=critical_items,
        stockout_risk_items=stockout_risk_items,
        expiration_risk_items=expiration_risk_items,
    )


def _aggregate_supply_metrics(
    *,
    family_id: str | None,
    today: date,
    expiring_limit: date,
) -> dict[int, SupplyMetric]:
    critical_qty_field = cast(object, getattr(Supply, "critical_qty"))
    reserved_qty_field = cast(object, getattr(InventoryBalance, "reserved_qty"))
    reserved_qty_alias = getattr(reserved_qty_field, "alias")("reserved_qty")
    supply_query = Supply.select(Supply.id, Supply.name, Supply.sku, critical_qty_field)
    if family_id:
        supply_query = supply_query.where(Supply.family == family_id)

    metrics: dict[int, SupplyMetric] = {}
    for supply in supply_query:
        metrics[int(supply.id)] = {
            "supply_id": int(supply.id),
            "supply_name": str(supply.name),
            "sku": str(supply.sku or ""),
            "critical_qty": (
                int(getattr(supply, "critical_qty", 0))
                if getattr(supply, "critical_qty", None) is not None
                else None
            ),
            "usable_qty": 0,
            "expiring_qty": 0,
        }

    inventory_rows = (
        Supply.select(
            Supply.id,
            Batch.expiration_date,
            InventoryBalance.quantity.alias("balance_qty"),
            reserved_qty_alias,
        )
        .join(Batch, on=(Batch.supply == Supply.id))
        .join(InventoryBalance, on=(InventoryBalance.batch == Batch.id))
    )
    if family_id:
        inventory_rows = inventory_rows.where(Supply.family == family_id)

    for row in inventory_rows:
        supply_id = int(row.id)
        agg = metrics.get(supply_id)
        if agg is None:
            continue
        available_qty = max(
            int(getattr(row, "balance_qty", 0) or 0) - int(getattr(row, "reserved_qty", 0) or 0),
            0,
        )
        expiration_date = getattr(row, "expiration_date", None)
        if expiration_date is not None and expiration_date < today:
            continue
        agg["usable_qty"] = int(agg["usable_qty"]) + available_qty
        if expiration_date is not None and expiration_date <= expiring_limit:
            agg["expiring_qty"] = int(agg["expiring_qty"]) + available_qty

    return metrics


def _aggregate_consumption(*, family_id: str | None, days: int) -> dict[int, tuple[int, int]]:
    since = datetime.now() - timedelta(days=days)
    day_expr = fn.DATE(Movement.posted_at)
    query = (
        MovementLine.select(
            Supply.id.alias("supply_id"),
            day_expr.alias("active_day"),
            fn.COALESCE(fn.SUM(MovementLine.quantity), 0).alias("day_qty"),
        )
        .join(Movement, on=(Movement.id == MovementLine.movement))
        .join(Batch, on=(Batch.id == MovementLine.batch))
        .join(Supply, on=(Supply.id == Batch.supply))
        .where(
            Movement.status == "posted",
            Movement.movement_type == "outbound",
            Movement.posted_at.is_null(False),
            Movement.posted_at >= since,
        )
        .group_by(Supply.id, day_expr)
    )
    if family_id:
        query = query.where(Supply.family == family_id)

    consumption: dict[int, tuple[int, int]] = {}
    for row in query:
        supply_id = int(getattr(row, "supply_id"))
        total_qty, active_days = consumption.get(supply_id, (0, 0))
        consumption[supply_id] = (
            total_qty + int(getattr(row, "day_qty", 0) or 0),
            active_days + 1,
        )
    return consumption


def _build_stockout_risk_items(
    *,
    days: int,
    family_id: str | None,
) -> list[InventoryStockoutRiskItem]:
    today = date.today()
    supply_metrics = _aggregate_supply_metrics(
        family_id=family_id,
        today=today,
        expiring_limit=today + timedelta(days=days),
    )
    consumption = _aggregate_consumption(family_id=family_id, days=days)

    items: list[InventoryStockoutRiskItem] = []
    for supply_id, agg in supply_metrics.items():
        consumed_qty, active_days = consumption.get(supply_id, (0, 0))
        avg_daily = float(consumed_qty) / float(active_days) if active_days > 0 else 0.0
        available_qty = int(agg["usable_qty"])
        critical_qty = agg["critical_qty"]
        if critical_qty is None or avg_daily <= 0 or available_qty <= critical_qty:
            days_to_stockout = None
            risk_level = "none"
        else:
            days_to_stockout = max(float(available_qty - critical_qty), 0.0) / avg_daily
            if days_to_stockout <= 7:
                risk_level = "high"
            elif days_to_stockout <= 14:
                risk_level = "medium"
            elif days_to_stockout <= days:
                risk_level = "low"
            else:
                risk_level = "none"

        items.append(
            {
                "supply_id": supply_id,
                "supply_name": str(agg["supply_name"]),
                "sku": str(agg["sku"]),
                "available_qty": available_qty,
                "critical_qty": critical_qty,
                "avg_daily_consumption": round(avg_daily, 4),
                "days_to_stockout": round(days_to_stockout, 2)
                if days_to_stockout is not None
                else None,
                "risk_level": risk_level,
            }
        )

    risk_order = {"high": 0, "medium": 1, "low": 2, "none": 3}
    items.sort(
        key=lambda item: (
            risk_order.get(str(item.get("risk_level") or "none"), 99),
            item.get("days_to_stockout")
            if item.get("days_to_stockout") is not None
            else float("inf"),
            str(item.get("supply_name") or "").lower(),
        )
    )
    return items


def _build_family_breakdown(*, family_id: str | None) -> list[InventoryAnalyticsFamilyRow]:
    query = (
        InventoryBalance.select(
            Supply.family,
            SupplyFamily.name,
            fn.COALESCE(fn.SUM(InventoryBalance.quantity), 0).alias("total_units"),
        )
        .join(Batch)
        .join(Supply)
        .join(SupplyFamily, on=(Supply.family == SupplyFamily.id))
        .group_by(Supply.family, SupplyFamily.name)
    )
    if family_id:
        query = query.where(Supply.family == family_id)

    rows: list[InventoryAnalyticsFamilyRow] = []
    for row in query:
        rows.append(
            {
                "family_id": str(getattr(row, "family_id", getattr(row, "family", "")) or ""),
                "family_name": str(getattr(row, "family_name", getattr(row, "name", "")) or "")
                or None,
                "total_units": int(getattr(row, "total_units", 0) or 0),
            }
        )
    return rows


__all__ = [
    "get_inventory_analytics_startup_kpis",
    "get_inventory_analytics_summary",
    "get_inventory_analytics_stockout_risk",
]
