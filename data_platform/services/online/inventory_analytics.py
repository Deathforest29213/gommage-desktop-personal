from collections.abc import Mapping
from typing import cast

from data_platform import endpoints
from data_platform.services import auth_session
from data_platform.types.inventory_analytics import (
    InventoryAnalyticsStartupKpisResponse,
    InventoryAnalyticsSummaryResponse,
    InventoryStockoutRiskResponse,
)
from pyside_query.adapters import requests_async_adapter


def _filter_none(params: Mapping[str, str | None]) -> dict[str, str]:
    return {key: value for key, value in params.items() if value is not None}


@requests_async_adapter()
def get_inventory_analytics_summary(
    *,
    expiring_weeks: int = 4,
    location_id: int | None = None,
    family_id: str | None = None,
) -> InventoryAnalyticsSummaryResponse:
    query = _filter_none(
        {
            "expiring_weeks": str(expiring_weeks),
            "location_id": str(location_id) if location_id is not None else None,
            "family_id": family_id,
        }
    )
    response = auth_session.get(endpoints.inventory_analytics_summary.get_url(query))
    response.raise_for_status()
    return cast(InventoryAnalyticsSummaryResponse, response.json())


@requests_async_adapter()
def get_inventory_analytics_startup_kpis(
    *,
    expiring_weeks: int = 4,
    location_id: int | None = None,
    family_id: str | None = None,
) -> InventoryAnalyticsStartupKpisResponse:
    query = _filter_none(
        {
            "expiring_weeks": str(expiring_weeks),
            "location_id": str(location_id) if location_id is not None else None,
            "family_id": family_id,
        }
    )
    response = auth_session.get(endpoints.inventory_analytics_startup_kpis.get_url(query))
    response.raise_for_status()
    return cast(InventoryAnalyticsStartupKpisResponse, response.json())


@requests_async_adapter()
def get_inventory_analytics_stockout_risk(
    *,
    days: int = 30,
    location_id: int | None = None,
    family_id: str | None = None,
) -> InventoryStockoutRiskResponse:
    query = _filter_none(
        {
            "days": str(days),
            "location_id": str(location_id) if location_id is not None else None,
            "family_id": family_id,
        }
    )
    response = auth_session.get(endpoints.inventory_analytics_stockout_risk.get_url(query))
    response.raise_for_status()
    return cast(InventoryStockoutRiskResponse, response.json())


__all__ = [
    "get_inventory_analytics_summary",
    "get_inventory_analytics_startup_kpis",
    "get_inventory_analytics_stockout_risk",
]
