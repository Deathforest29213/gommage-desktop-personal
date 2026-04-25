from typing import Optional

from data_platform.data_access.factory import get_supply_repository
from data_platform.keys.supply import SupplyKey
from data_platform.services.online.supply import seed_families
from data_platform.types.data_models import (
    ExpiringItemData,
    ExpiringPageData,
    InventoryItemData,
    InventoryPageData,
    InventoryResolveResultData,
    ResidueItemData,
    ResiduePageData,
    SupplyFamilyData,
    SupplyIdentifierData,
    SupplyProductData,
    SupplyProductListPageData,
)
from data_platform.types.supply import (
    SupplyBatchUpdateRequest,
    SupplyDispatchConfirmRequest,
    SupplyDispatchCreateRequest,
    SupplyDispatchResponse,
    SupplyFamilySeedResponse,
    SupplyIdentifierRequest,
    SupplyLocation,
    SupplyLocationCreateRequest,
    SupplyLotCreateRequest,
    SupplyLotResponse,
    SupplyMovementCreateRequest,
    SupplyMovementResponse,
    SupplyProductCreateRequest,
    SupplyProductResponse,
    SupplyProductUpdateRequest,
)
from pyside_query import (
    InfiniteQuery,
    Mutation,
    Query,
    use_infinite_query,
    use_mutation,
    use_query,
)

# Families -------------------------------------------------------------------


def use_list_families_query() -> Query[list[SupplyFamilyData]]:
    async def _fetch() -> list[SupplyFamilyData]:
        repo = get_supply_repository()
        return await repo.list_families()

    return use_query(key=SupplyKey.families(), fetcher=_fetch)


def use_seed_families_mutation() -> Mutation[SupplyFamilySeedResponse, None]:
    return use_mutation(
        mutate_fn=lambda _: seed_families(),
        invalidate=lambda _: [SupplyKey.families()],
    )


# Product catalog -------------------------------------------------------------


def use_create_product_mutation() -> Mutation[SupplyProductResponse, SupplyProductCreateRequest]:
    async def _mutate(payload: SupplyProductCreateRequest) -> SupplyProductResponse:
        repo = get_supply_repository()
        return await repo.create_product(payload)

    return use_mutation(mutate_fn=_mutate)


def use_get_product_query(product_id: int) -> Query[SupplyProductData]:
    async def _fetch() -> SupplyProductData:
        repo = get_supply_repository()
        return await repo.get_product(product_id)

    return use_query(key=SupplyKey.product(product_id), fetcher=_fetch)


def use_update_product_mutation() -> Mutation[
    SupplyProductResponse, tuple[int, SupplyProductUpdateRequest]
]:
    async def _mutate(args: tuple[int, SupplyProductUpdateRequest]) -> SupplyProductResponse:
        supply_id, payload = args
        repo = get_supply_repository()
        return await repo.update_product(supply_id, payload)

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda args: [SupplyKey.product(args[0])],
        etag_from=lambda args: SupplyKey.product(args[0]),
    )


def use_product_list_page_query(
    *,
    page: int = 0,
    page_size: int = 50,
    family_id: str | None = None,
    search: str | None = None,
    order_by: str | None = None,
) -> Query[SupplyProductListPageData]:
    key = SupplyKey.product_list().extend(
        {
            "page": page,
            "page_size": page_size,
            "family_id": family_id,
            "search": search,
            "order_by": order_by,
        }
    )

    async def _fetch() -> SupplyProductListPageData:
        repo = get_supply_repository()
        return await repo.list_products_page(
            page=page,
            page_size=page_size,
            family_id=family_id,
            search=search,
            order_by=order_by,
        )

    return use_query(key=key, fetcher=_fetch)


def use_add_identifier_mutation() -> Mutation[
    SupplyIdentifierData, tuple[int, SupplyIdentifierRequest]
]:
    async def _mutate(args: tuple[int, SupplyIdentifierRequest]) -> SupplyIdentifierData:
        supply_id, payload = args
        repo = get_supply_repository()
        return await repo.add_identifier(supply_id, payload)

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda args: [SupplyKey.product(args[0])],
    )


# Locations ------------------------------------------------------------------


def use_create_location_mutation() -> Mutation[SupplyLocation, SupplyLocationCreateRequest]:
    async def _mutate(payload: SupplyLocationCreateRequest) -> SupplyLocation:
        repo = get_supply_repository()
        return await repo.create_location(payload)

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda _: [SupplyKey.locations()],
    )


def use_list_locations_query() -> Query[list[SupplyLocation]]:
    async def _fetch() -> list[SupplyLocation]:
        repo = get_supply_repository()
        return await repo.list_locations()

    return use_query(
        key=SupplyKey.locations(),
        fetcher=_fetch,
    )


# Lots -----------------------------------------------------------------------


def use_create_lot_mutation() -> Mutation[SupplyLotResponse, SupplyLotCreateRequest]:
    async def _mutate(payload: SupplyLotCreateRequest) -> SupplyLotResponse:
        repo = get_supply_repository()
        return await repo.create_lot(payload)

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda _: [
            SupplyKey.inventory(),
            SupplyKey.expiring(),
            SupplyKey.residues(),
        ],
    )


# Inventory ------------------------------------------------------------------


def use_inventory_query(
    *,
    location_id: Optional[int] = None,
    include_zero: bool | None = None,
    family_id: str | None = None,
    alert_filter: str | None = None,
    alert_scope: str | None = None,
    order_by: str | None = None,
    page_size: int = 50,
    search: str | None = None,
) -> InfiniteQuery[InventoryPageData, InventoryItemData, str | None]:
    base_key = SupplyKey.inventory().extend(
        {
            "location_id": location_id,
            "include_zero": include_zero,
            "family_id": family_id,
            "alert_filter": alert_filter,
            "alert_scope": alert_scope,
            "order_by": order_by,
            "page_size": page_size,
            "search": search,
        }
    )

    async def _fetch_page(next_page: str | None) -> InventoryPageData:
        repo = get_supply_repository()
        return await repo.list_inventory_page(
            location_id=location_id,
            include_zero=include_zero,
            family_id=family_id,
            alert_filter=alert_filter,
            alert_scope=alert_scope,
            order_by=order_by,
            next_token=next_page,
            page_size=page_size,
            search=search,
        )

    return use_infinite_query(
        base_key=base_key,
        fetch_page=_fetch_page,
        get_next_page_param=lambda page, _pages: page.next_token,
        initial_page_param=None,
        items_selector=lambda page: page.results,
    )


def use_inventory_page_query(
    *,
    location_id: Optional[int] = None,
    include_zero: bool | None = None,
    family_id: str | None = None,
    alert_filter: str | None = None,
    alert_scope: str | None = None,
    order_by: str | None = None,
    page: int = 0,
    page_size: int = 50,
    search: str | None = None,
) -> Query[InventoryPageData]:
    key = SupplyKey.inventory().extend(
        {
            "location_id": location_id,
            "include_zero": include_zero,
            "family_id": family_id,
            "alert_filter": alert_filter,
            "alert_scope": alert_scope,
            "order_by": order_by,
            "page": page,
            "page_size": page_size,
            "search": search,
            "mode": "page",
        }
    )

    async def _fetch() -> InventoryPageData:
        repo = get_supply_repository()
        return await repo.list_inventory_page(
            location_id=location_id,
            include_zero=include_zero,
            family_id=family_id,
            alert_filter=alert_filter,
            alert_scope=alert_scope,
            order_by=order_by,
            page=page,
            next_token=None,
            page_size=page_size,
            search=search,
        )

    return use_query(key=key, fetcher=_fetch)


def use_resolve_inventory_query(
    *,
    reference: str,
    movement_type: str | None = None,
    location_id: int | None = None,
    include_zero: bool = True,
    limit: int = 200,
) -> Query[InventoryResolveResultData]:
    key = SupplyKey.inventory().extend(
        {
            "resolve": True,
            "reference": reference,
            "movement_type": movement_type,
            "location_id": location_id,
            "include_zero": include_zero,
            "limit": limit,
        }
    )

    async def _fetch() -> InventoryResolveResultData:
        repo = get_supply_repository()
        return await repo.resolve_inventory(
            reference=reference,
            movement_type=movement_type,
            location_id=location_id,
            include_zero=include_zero,
            limit=limit,
        )

    return use_query(key=key, fetcher=_fetch)


# Residues -------------------------------------------------------------------


def use_residues_query(
    *,
    location_id: Optional[int] = None,
    include_zero: bool | None = None,
    order_by: str | None = None,
    page_size: int = 50,
    search: str | None = None,
) -> InfiniteQuery[ResiduePageData, ResidueItemData, str | None]:
    base_key = SupplyKey.residues().extend(
        {
            "location_id": location_id,
            "include_zero": include_zero,
            "order_by": order_by,
            "page_size": page_size,
            "search": search,
        }
    )

    async def _fetch_page(next_page: str | None) -> ResiduePageData:
        repo = get_supply_repository()
        return await repo.list_residues_page(
            location_id=location_id,
            include_zero=include_zero,
            order_by=order_by,
            next_token=next_page,
            page_size=page_size,
            search=search,
        )

    return use_infinite_query(
        base_key=base_key,
        fetch_page=_fetch_page,
        get_next_page_param=lambda page, _pages: page.next_token,
        initial_page_param=None,
        items_selector=lambda page: page.results,
    )


# Expiring lots --------------------------------------------------------------


def use_expiring_query(
    *,
    include_expired: bool | None = None,
    location_id: Optional[int] = None,
    order_by: str | None = None,
    page_size: int = 50,
) -> InfiniteQuery[ExpiringPageData, ExpiringItemData, str | None]:
    base_key = SupplyKey.expiring().extend(
        {
            "include_expired": include_expired,
            "location_id": location_id,
            "order_by": order_by,
            "page_size": page_size,
        }
    )

    async def _fetch_page(next_page: str | None) -> ExpiringPageData:
        repo = get_supply_repository()
        return await repo.list_expiring_page(
            include_expired=include_expired,
            location_id=location_id,
            order_by=order_by,
            next_token=next_page,
            page_size=page_size,
        )

    return use_infinite_query(
        base_key=base_key,
        fetch_page=_fetch_page,
        get_next_page_param=lambda page, _pages: page.next_token,
        initial_page_param=None,
        items_selector=lambda page: page.results,
    )


def use_expiring_page_query(
    *,
    include_expired: bool | None = None,
    location_id: Optional[int] = None,
    order_by: str | None = None,
    page: int = 0,
    page_size: int = 50,
    search: str | None = None,
    status_key: str | None = None,
) -> Query[ExpiringPageData]:
    key = SupplyKey.expiring().extend(
        {
            "include_expired": include_expired,
            "location_id": location_id,
            "order_by": order_by,
            "page": page,
            "page_size": page_size,
            "search": search,
            "status_key": status_key,
            "mode": "page",
        }
    )

    async def _fetch() -> ExpiringPageData:
        repo = get_supply_repository()
        return await repo.list_expiring_page(
            include_expired=include_expired,
            location_id=location_id,
            order_by=order_by,
            page=page,
            next_token=None,
            page_size=page_size,
            search=search,
            status_key=status_key,
        )

    return use_query(key=key, fetcher=_fetch)


# Movements ------------------------------------------------------------------


def use_create_movement_mutation() -> Mutation[SupplyMovementResponse, SupplyMovementCreateRequest]:
    async def _mutate(args: SupplyMovementCreateRequest) -> SupplyMovementResponse:
        repo = get_supply_repository()
        result = await repo.create_movement(args)
        return {"movement_id": result.movement_id}

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda _args: [
            SupplyKey.inventory(),
            SupplyKey.expiring(),
            SupplyKey.residues(),
        ],
    )


def use_update_batch_mutation() -> Mutation[None, tuple[int, SupplyBatchUpdateRequest]]:
    async def _mutate(args: tuple[int, SupplyBatchUpdateRequest]) -> None:
        batch_id, payload = args
        repo = get_supply_repository()
        await repo.update_batch(batch_id, payload)
        return None

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda _args: [
            SupplyKey.expiring(),
            SupplyKey.inventory(),
            SupplyKey.residues(),
        ],
    )


# Dispatches -----------------------------------------------------------------


def use_create_dispatch_mutation() -> Mutation[SupplyDispatchResponse, SupplyDispatchCreateRequest]:
    async def _mutate(payload: SupplyDispatchCreateRequest) -> SupplyDispatchResponse:
        repo = get_supply_repository()
        return await repo.create_dispatch(payload)

    return use_mutation(mutate_fn=_mutate)


def use_get_dispatch_query(dispatch_id: int) -> Query[SupplyDispatchResponse]:
    async def _fetch() -> SupplyDispatchResponse:
        repo = get_supply_repository()
        return await repo.get_dispatch(dispatch_id)

    return use_query(
        key=SupplyKey.dispatch(dispatch_id),
        fetcher=_fetch,
    )


def use_confirm_dispatch_mutation() -> Mutation[
    SupplyDispatchResponse, tuple[int, SupplyDispatchConfirmRequest]
]:
    async def _mutate(
        args: tuple[int, SupplyDispatchConfirmRequest],
    ) -> SupplyDispatchResponse:
        dispatch_id, payload = args
        repo = get_supply_repository()
        return await repo.confirm_dispatch(dispatch_id, payload)

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda args: [SupplyKey.dispatch(args[0])],
    )
