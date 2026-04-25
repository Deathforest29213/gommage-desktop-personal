from typing import TypedDict


class InventoryAnalyticsKpisPayload(TypedDict, total=False):
    total_items: int | None
    total_batches: int | None
    total_stock_units: int | None
    expiring_soon_batches: int | None
    expired_batches: int | None
    residues_units: int | None
    low_stock_items: int | None
    critical_items: int | None
    stockout_risk_items: int | None
    expiration_risk_items: int | None


class InventoryAnalyticsFamilyRow(TypedDict, total=False):
    family_id: str
    family_name: str | None
    total_units: int | None


class InventoryAnalyticsLocationRow(TypedDict, total=False):
    location_id: int
    location_name: str | None
    total_units: int | None


class InventoryAnalyticsSummaryResponse(TypedDict, total=False):
    kpis: InventoryAnalyticsKpisPayload
    by_family: list[InventoryAnalyticsFamilyRow]
    by_location: list[InventoryAnalyticsLocationRow]


class InventoryStockoutRiskItem(TypedDict, total=False):
    supply_id: int
    supply_name: str
    sku: str
    available_qty: int
    critical_qty: int | None
    avg_daily_consumption: float
    days_to_stockout: float | None
    risk_level: str


class InventoryStockoutRiskResponse(TypedDict, total=False):
    horizon_days: int
    items: list[InventoryStockoutRiskItem]


InventoryAnalyticsStartupKpisResponse = InventoryAnalyticsKpisPayload


__all__ = [
    "InventoryAnalyticsKpisPayload",
    "InventoryAnalyticsFamilyRow",
    "InventoryAnalyticsLocationRow",
    "InventoryAnalyticsSummaryResponse",
    "InventoryAnalyticsStartupKpisResponse",
    "InventoryStockoutRiskItem",
    "InventoryStockoutRiskResponse",
]
