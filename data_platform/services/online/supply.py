from collections.abc import Mapping
from typing import cast

from data_platform import endpoints
from data_platform.services import auth_session
from data_platform.types.supply import (
    SupplyBatchUpdateRequest,
    SupplyDispatchConfirmRequest,
    SupplyDispatchCreateRequest,
    SupplyDispatchResponse,
    SupplyExpiringPage,
    SupplyFamily,
    SupplyFamilySeedResponse,
    SupplyIdentifier,
    SupplyIdentifierRequest,
    SupplyInventoryPage,
    SupplyInventoryResolveResponse,
    SupplyLocation,
    SupplyLocationCreateRequest,
    SupplyLotCreateRequest,
    SupplyLotResponse,
    SupplyMovementCreateRequest,
    SupplyMovementResponse,
    SupplyProductCreateRequest,
    SupplyProductListPage,
    SupplyProductResponse,
    SupplyProductUpdateRequest,
    SupplyResiduesPage,
)
from pyside_query.adapters import requests_async_adapter


def _filter_none(params: Mapping[str, str | None]) -> dict[str, str]:
    return {k: v for k, v in params.items() if v is not None}


@requests_async_adapter()
def list_families() -> list[SupplyFamily]:
    r = auth_session.get(endpoints.list_families.get_url())
    r.raise_for_status()
    return cast(list[SupplyFamily], r.json())


@requests_async_adapter()
def seed_families() -> SupplyFamilySeedResponse:
    r = auth_session.post(endpoints.seed_families.get_url())
    r.raise_for_status()
    return cast(SupplyFamilySeedResponse, r.json())


@requests_async_adapter()
def create_product(payload: SupplyProductCreateRequest) -> SupplyProductResponse:
    r = auth_session.post(endpoints.create_product.get_url(), json=payload)
    r.raise_for_status()
    return cast(SupplyProductResponse, r.json())


@requests_async_adapter()
def get_product(supply_id: int) -> SupplyProductResponse:
    r = auth_session.get(endpoints.get_product.get_url({"supply_id": str(supply_id)}))
    r.raise_for_status()
    return cast(SupplyProductResponse, r.json())


@requests_async_adapter()
def update_product(supply_id: int, payload: SupplyProductUpdateRequest) -> SupplyProductResponse:
    r = auth_session.patch(
        endpoints.update_product.get_url({"supply_id": str(supply_id)}), json=payload
    )
    r.raise_for_status()
    return cast(SupplyProductResponse, r.json())


@requests_async_adapter()
def add_identifier(supply_id: int, payload: SupplyIdentifierRequest) -> SupplyIdentifier:
    r = auth_session.post(
        endpoints.add_identifier.get_url({"supply_id": str(supply_id)}), json=payload
    )
    r.raise_for_status()
    return cast(SupplyIdentifier, r.json())


@requests_async_adapter()
def create_location(payload: SupplyLocationCreateRequest) -> SupplyLocation:
    r = auth_session.post(endpoints.create_location.get_url(), json=payload)
    r.raise_for_status()
    return cast(SupplyLocation, r.json())


@requests_async_adapter()
def list_locations() -> list[SupplyLocation]:
    r = auth_session.get(endpoints.list_locations.get_url())
    r.raise_for_status()
    return cast(list[SupplyLocation], r.json())


@requests_async_adapter()
def create_lot(payload: SupplyLotCreateRequest) -> SupplyLotResponse:
    r = auth_session.post(endpoints.create_lot.get_url(), json=payload)
    r.raise_for_status()
    return cast(SupplyLotResponse, r.json())


@requests_async_adapter()
def list_inventory_page(
    *,
    location_id: int | None = None,
    include_zero: bool | None = None,
    family_id: str | None = None,
    alert_filter: str | None = None,
    alert_scope: str | None = None,
    page_size: int,
    page: int = 0,
    next_page: str | None = None,
    order_by: str | None = None,
    search: str | None = None,
) -> SupplyInventoryPage:
    if next_page:
        r = auth_session.get(next_page)
        r.raise_for_status()
        return cast(SupplyInventoryPage, r.json())
    query = _filter_none(
        {
            "location_id": str(location_id) if location_id is not None else None,
            "include_zero": "true" if include_zero else None,
            "family_id": family_id,
            "alert_filter": alert_filter,
            "alert_scope": alert_scope,
            "page": str(page),
            "page_size": str(page_size),
            "order_by": order_by,
            "search": search if search else None,
        }
    )
    r = auth_session.get(endpoints.list_inventory.get_url(query))
    r.raise_for_status()
    return cast(SupplyInventoryPage, r.json())


@requests_async_adapter()
def resolve_inventory(
    *,
    reference: str,
    movement_type: str | None = None,
    location_id: int | None = None,
    include_zero: bool = True,
    limit: int = 200,
) -> SupplyInventoryResolveResponse:
    query = _filter_none(
        {
            "reference": reference.strip() if reference else None,
            "movement_type": movement_type,
            "location_id": str(location_id) if location_id is not None else None,
            "include_zero": "true" if include_zero else "false",
            "limit": str(limit),
        }
    )
    r = auth_session.get(endpoints.resolve_inventory.get_url(query))
    r.raise_for_status()
    return cast(SupplyInventoryResolveResponse, r.json())


@requests_async_adapter()
def list_products_page(
    *,
    page: int = 0,
    page_size: int = 50,
    family_id: str | None = None,
    search: str | None = None,
    order_by: str | None = None,
    next_page: str | None = None,
) -> SupplyProductListPage:
    if next_page:
        r = auth_session.get(next_page)
        r.raise_for_status()
        return cast(SupplyProductListPage, r.json())
    safe_page = max(0, page)
    safe_page_size = min(max(1, page_size), 200)
    query = _filter_none(
        {
            "page": str(safe_page),
            "page_size": str(safe_page_size),
            "family_id": family_id if family_id else None,
            "order_by": order_by,
            "search": search if search else None,
        }
    )
    r = auth_session.get(endpoints.list_products.get_url(query))
    r.raise_for_status()
    return cast(SupplyProductListPage, r.json())


@requests_async_adapter()
def list_residues_page(
    *,
    location_id: int | None = None,
    include_zero: bool | None = None,
    page_size: int,
    next_page: str | None = None,
    order_by: str | None = None,
    search: str | None = None,
) -> SupplyResiduesPage:
    if next_page:
        r = auth_session.get(next_page)
        r.raise_for_status()
        return cast(SupplyResiduesPage, r.json())
    query = _filter_none(
        {
            "location_id": str(location_id) if location_id is not None else None,
            "include_zero": "true" if include_zero else None,
            "page": "0",
            "page_size": str(page_size),
            "order_by": order_by,
            "search": search if search else None,
        }
    )
    r = auth_session.get(endpoints.list_residues.get_url(query))
    r.raise_for_status()
    return cast(SupplyResiduesPage, r.json())


@requests_async_adapter()
def list_expiring_page(
    *,
    include_expired: bool | None = None,
    location_id: int | None = None,
    page: int = 0,
    page_size: int,
    next_page: str | None = None,
    order_by: str | None = None,
    search: str | None = None,
    status_key: str | None = None,
) -> SupplyExpiringPage:
    if next_page:
        r = auth_session.get(next_page)
        r.raise_for_status()
        return cast(SupplyExpiringPage, r.json())
    query = _filter_none(
        {
            "include_expired": (
                "true" if include_expired else "false" if include_expired is False else None
            ),
            "location_id": str(location_id) if location_id is not None else None,
            "page": str(max(page, 0)),
            "page_size": str(page_size),
            "order_by": order_by,
            "search": search if search else None,
            "status_key": status_key if status_key else None,
        }
    )
    r = auth_session.get(endpoints.list_expiring.get_url(query))
    r.raise_for_status()
    return cast(SupplyExpiringPage, r.json())


@requests_async_adapter()
def create_movement(payload: SupplyMovementCreateRequest) -> SupplyMovementResponse:
    r = auth_session.post(endpoints.create_movement.get_url(), json=payload)
    r.raise_for_status()
    return cast(SupplyMovementResponse, r.json())


@requests_async_adapter()
def create_dispatch(payload: SupplyDispatchCreateRequest) -> SupplyDispatchResponse:
    r = auth_session.post(endpoints.create_dispatch.get_url(), json=payload)
    r.raise_for_status()
    return cast(SupplyDispatchResponse, r.json())


@requests_async_adapter()
def get_dispatch(dispatch_id: int) -> SupplyDispatchResponse:
    r = auth_session.get(endpoints.get_dispatch.get_url({"dispatch_id": str(dispatch_id)}))
    r.raise_for_status()
    return cast(SupplyDispatchResponse, r.json())


@requests_async_adapter()
def confirm_dispatch(
    dispatch_id: int, payload: SupplyDispatchConfirmRequest
) -> SupplyDispatchResponse:
    r = auth_session.post(
        endpoints.confirm_dispatch.get_url({"dispatch_id": str(dispatch_id)}), json=payload
    )
    r.raise_for_status()
    return cast(SupplyDispatchResponse, r.json())


@requests_async_adapter()
def update_lot(batch_id: int, payload: SupplyBatchUpdateRequest) -> SupplyLotResponse:
    r = auth_session.patch(endpoints.update_lot.get_url({"batch_id": str(batch_id)}), json=payload)
    r.raise_for_status()
    return cast(SupplyLotResponse, r.json())
