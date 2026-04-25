from collections.abc import Mapping

from data_platform.keys.analytics import InventoryAnalyticsKey
from data_platform.services.offline.inventory import (
    get_inventory_analytics_startup_kpis as get_inventory_analytics_startup_kpis_local,
)
from data_platform.services.offline.inventory import (
    get_inventory_analytics_stockout_risk as get_inventory_analytics_stockout_risk_local,
)
from data_platform.services.offline.inventory import (
    get_inventory_analytics_summary as get_inventory_analytics_summary_local,
)
from data_platform.services.online.inventory_analytics import (
    get_inventory_analytics_startup_kpis,
    get_inventory_analytics_stockout_risk,
    get_inventory_analytics_summary,
)
from data_platform.types.data_models import (
    InventoryAnalyticsFamilyBreakdownData,
    InventoryAnalyticsKpisData,
    InventoryAnalyticsLocationBreakdownData,
    InventoryAnalyticsSummaryData,
)
from data_platform.types.inventory_analytics import (
    InventoryAnalyticsStartupKpisResponse,
    InventoryAnalyticsSummaryResponse,
    InventoryStockoutRiskResponse,
)
from pyside_query import Query, use_query
from store.license_store import LicenseStore


def _to_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _map_kpis(payload: Mapping[str, object] | None) -> InventoryAnalyticsKpisData:
    payload = payload or {}
    return InventoryAnalyticsKpisData(
        total_items=_to_int(payload.get("total_items")),
        total_batches=_to_int(payload.get("total_batches")),
        total_stock_units=_to_int(payload.get("total_stock_units")),
        expiring_soon_batches=_to_int(payload.get("expiring_soon_batches")),
        expired_batches=_to_int(payload.get("expired_batches")),
        residues_units=_to_int(payload.get("residues_units")),
        low_stock_items=_to_int(payload.get("low_stock_items")),
        critical_items=_to_int(payload.get("critical_items")),
        stockout_risk_items=_to_int(payload.get("stockout_risk_items")),
        expiration_risk_items=_to_int(payload.get("expiration_risk_items")),
    )


def _map_family_row(entry: Mapping[str, object]) -> InventoryAnalyticsFamilyBreakdownData:
    return InventoryAnalyticsFamilyBreakdownData(
        family_id=str(entry.get("family_id") or ""),
        family_name=str(entry.get("family_name") or "") or None,
        total_units=_to_int(entry.get("total_units")),
    )


def _map_location_row(entry: Mapping[str, object]) -> InventoryAnalyticsLocationBreakdownData:
    return InventoryAnalyticsLocationBreakdownData(
        location_id=_to_int(entry.get("location_id")) or 0,
        location_name=str(entry.get("location_name") or "") or None,
        total_units=_to_int(entry.get("total_units")),
    )


def _map_summary(payload: InventoryAnalyticsSummaryResponse) -> InventoryAnalyticsSummaryData:
    kpis_payload = payload.get("kpis") if isinstance(payload.get("kpis"), Mapping) else {}
    families_value = payload.get("by_family")
    families_raw = families_value if isinstance(families_value, list) else []
    locations_value = payload.get("by_location")
    locations_raw = locations_value if isinstance(locations_value, list) else []
    families = [_map_family_row(entry) for entry in families_raw if isinstance(entry, Mapping)]
    locations = [_map_location_row(entry) for entry in locations_raw if isinstance(entry, Mapping)]
    return InventoryAnalyticsSummaryData(
        kpis=_map_kpis(kpis_payload),
        by_family=families,
        by_location=locations,
    )


def use_inventory_analytics_summary_query(
    expiring_weeks: int = 4,
    location_id: int | None = None,
    family_id: str | None = None,
) -> Query[InventoryAnalyticsSummaryData]:
    key = InventoryAnalyticsKey.summary(
        expiring_weeks=expiring_weeks,
        location_id=location_id,
        family_id=family_id,
    )

    async def _fetch() -> InventoryAnalyticsSummaryData:
        if LicenseStore.is_local_license():
            payload = get_inventory_analytics_summary_local(
                expiring_weeks=expiring_weeks,
                location_id=location_id,
                family_id=family_id,
            )
        else:
            payload = await get_inventory_analytics_summary(
                expiring_weeks=expiring_weeks,
                location_id=location_id,
                family_id=family_id,
            )
        return _map_summary(payload)

    return use_query(key=key, fetcher=_fetch)


def use_inventory_analytics_startup_kpis_query(
    expiring_weeks: int = 4,
    location_id: int | None = None,
    family_id: str | None = None,
) -> Query[InventoryAnalyticsKpisData]:
    key = InventoryAnalyticsKey.startup_kpis(
        expiring_weeks=expiring_weeks,
        location_id=location_id,
        family_id=family_id,
    )

    async def _fetch() -> InventoryAnalyticsKpisData:
        payload: InventoryAnalyticsStartupKpisResponse
        if LicenseStore.is_local_license():
            payload = get_inventory_analytics_startup_kpis_local(
                expiring_weeks=expiring_weeks,
                location_id=location_id,
                family_id=family_id,
            )
        else:
            payload = await get_inventory_analytics_startup_kpis(
                expiring_weeks=expiring_weeks,
                location_id=location_id,
                family_id=family_id,
            )
        return _map_kpis(payload)

    return use_query(key=key, fetcher=_fetch)


def use_inventory_analytics_stockout_risk_query(
    days: int = 30,
    location_id: int | None = None,
    family_id: str | None = None,
) -> Query[InventoryStockoutRiskResponse]:
    key = InventoryAnalyticsKey.stockout_risk(
        days=days,
        location_id=location_id,
        family_id=family_id,
    )

    async def _fetch() -> InventoryStockoutRiskResponse:
        if LicenseStore.is_local_license():
            return get_inventory_analytics_stockout_risk_local(
                days=days,
                location_id=location_id,
                family_id=family_id,
            )
        return await get_inventory_analytics_stockout_risk(
            days=days,
            location_id=location_id,
            family_id=family_id,
        )

    return use_query(key=key, fetcher=_fetch)


__all__ = [
    "use_inventory_analytics_summary_query",
    "use_inventory_analytics_startup_kpis_query",
    "use_inventory_analytics_stockout_risk_query",
]
