"""Shared GUI data models exposed through data_platform.types."""

from __future__ import annotations

from dataclasses import dataclass

from gui.data_models import (
    ExpiringItemData,
    InventoryAnalyticsFamilyBreakdownData,
    InventoryAnalyticsKpisData,
    InventoryAnalyticsLocationBreakdownData,
    InventoryAnalyticsSummaryData,
    InventoryItemData,
    NotificationData,
    NotificationListData,
    NotificationUnreadCountData,
    ResidueItemData,
    SupplyIdentifierData,
    SupplyProductData,
    SupplyProductListItemData,
)


@dataclass(slots=True)
class SupplyFamilyData:
    id: str
    name: str
    description: str | None
    source: str | None
    unspsc_code: str | None
    attribute_schema: dict[str, object] | None


@dataclass(slots=True)
class InventoryPageData:
    count: int
    next_token: str | None
    previous_token: str | None
    results: list[InventoryItemData]


@dataclass(slots=True)
class InventoryResolvedSupplyData:
    supply_id: int
    supply_name: str
    sku: str
    family_id: str
    supply_qty: int | None
    supply_unit: str | None


@dataclass(slots=True)
class InventoryResolveResultData:
    reference: str
    match_kind: str
    resolved_supply: InventoryResolvedSupplyData | None
    count: int
    truncated: bool
    results: list[InventoryItemData]


@dataclass(slots=True)
class SupplyProductListPageData:
    count: int
    next_token: str | None
    previous_token: str | None
    results: list[SupplyProductListItemData]


@dataclass(slots=True)
class ExpiringPageData:
    count: int
    next_token: str | None
    previous_token: str | None
    results: list[ExpiringItemData]


@dataclass(slots=True)
class ResiduePageData:
    count: int
    next_token: str | None
    previous_token: str | None
    results: list[ResidueItemData]


@dataclass(slots=True)
class MovementResultData:
    movement_id: int


__all__ = [
    "SupplyIdentifierData",
    "SupplyProductData",
    "SupplyProductListItemData",
    "SupplyProductListPageData",
    "ExpiringItemData",
    "InventoryItemData",
    "ResidueItemData",
    "SupplyFamilyData",
    "InventoryPageData",
    "InventoryResolvedSupplyData",
    "InventoryResolveResultData",
    "ResiduePageData",
    "ExpiringPageData",
    "MovementResultData",
    "InventoryAnalyticsSummaryData",
    "InventoryAnalyticsKpisData",
    "InventoryAnalyticsFamilyBreakdownData",
    "InventoryAnalyticsLocationBreakdownData",
    "NotificationData",
    "NotificationListData",
    "NotificationUnreadCountData",
]
