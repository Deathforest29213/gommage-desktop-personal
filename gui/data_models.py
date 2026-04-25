from dataclasses import dataclass
from datetime import datetime


@dataclass
class SupplyIdentifierData:
    id: int
    kind: str
    value: str
    created_at: datetime
    updated_at: datetime


@dataclass
class SupplyProductData:
    id: int
    name: str
    sku: str
    family_id: str
    manufacturer: str
    quantity: int
    unit: str
    critical_qty: int | None
    attributes: dict[str, object]
    created_at: datetime
    updated_at: datetime
    identifiers: list[SupplyIdentifierData]


@dataclass
class SupplyProductListItemData:
    id: int
    name: str
    sku: str
    family_id: str
    family_name: str
    manufacturer: str
    quantity: int
    unit: str
    critical_qty: int | None
    identifiers: list[SupplyIdentifierData]


@dataclass
class ExpiringItemData:
    supply_id: int
    supply_name: str
    sku: str
    family_id: str
    supply_qty: int | None
    supply_unit: str | None
    batch_id: int
    batch_code: str
    expiration_date: datetime | None
    days_to_expire: int
    quantity: int
    location_id: int | None
    location_name: str
    reserved_qty: int | None = None


@dataclass
class InventoryItemData:
    id: int
    supply_id: int
    supply_name: str
    sku: str
    family_id: str
    supply_qty: int | None
    supply_unit: str | None
    critical_qty: int | None
    batch_id: int
    quantity: int
    location_id: int
    location_name: str | None
    batch_code: str | None
    expiration_date: datetime | None
    days_to_expire: int | None
    reserved_qty: int | None = None
    is_critical: bool = False

    def available_qty(self) -> int:
        qty = self.quantity or 0
        reserved = self.reserved_qty or 0
        available = qty - reserved
        return max(available, 0)


@dataclass
class ResidueItemData:
    supply_id: int
    supply_name: str
    sku: str
    batch_id: int
    batch_code: str
    location_id: int | None
    location_name: str
    quantity: int | None
    expiration_date: datetime | None
    status: str
    reserved_qty: int | None = None


@dataclass
class InventoryAnalyticsKpisData:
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


@dataclass
class InventoryAnalyticsFamilyBreakdownData:
    family_id: str
    family_name: str | None
    total_units: int | None


@dataclass
class InventoryAnalyticsLocationBreakdownData:
    location_id: int
    location_name: str | None
    total_units: int | None


@dataclass
class InventoryAnalyticsSummaryData:
    kpis: InventoryAnalyticsKpisData
    by_family: list[InventoryAnalyticsFamilyBreakdownData]
    by_location: list[InventoryAnalyticsLocationBreakdownData]


@dataclass
class NotificationData:
    id: str
    created_at: datetime
    kind: str
    severity: str
    title: str
    body: str
    entity_type: str | None
    entity_id: str | None
    location_id: int | None
    primary_action: str | None
    action_context: dict[str, object] | None
    unread: bool
    read_at: datetime | None
    metadata: dict[str, object]


@dataclass
class NotificationListData:
    items: list[NotificationData]
    total: int
    unread: int


@dataclass
class NotificationUnreadCountData:
    unread: int
