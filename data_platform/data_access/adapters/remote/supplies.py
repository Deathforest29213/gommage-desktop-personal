"""Remote supply repository adapter."""

from __future__ import annotations

from data_platform.data_access.mappers import inventory as inventory_mapper
from data_platform.data_access.mappers import movement as movement_mapper
from data_platform.data_access.mappers import supply as supply_mapper
from data_platform.data_access.repositories.base import SupplyFeature, SupplyRepository
from data_platform.services.online import supply as online_supply
from data_platform.types import data_models
from data_platform.types.supply import (
    SupplyBatchUpdateRequest,
    SupplyDispatchConfirmRequest,
    SupplyDispatchCreateRequest,
    SupplyDispatchResponse,
    SupplyIdentifierRequest,
    SupplyLocation,
    SupplyLocationCreateRequest,
    SupplyLotCreateRequest,
    SupplyLotResponse,
    SupplyMovementCreateRequest,
    SupplyProductCreateRequest,
    SupplyProductResponse,
    SupplyProductUpdateRequest,
)

_DEFAULT_PAGE_SIZE = 100


class RemoteSupplyAdapter(SupplyRepository):
    """Fetch supply data from the HTTP backend and map to GUI-friendly models."""

    def supports_feature(self, feature: SupplyFeature) -> bool:
        return True

    async def list_families(self) -> list[data_models.SupplyFamilyData]:
        payload = await online_supply.list_families()
        return [supply_mapper.to_supply_family_model(item) for item in payload]

    async def create_product(self, payload: SupplyProductCreateRequest) -> SupplyProductResponse:
        return await online_supply.create_product(payload)

    async def get_product(self, supply_id: int) -> data_models.SupplyProductData:
        payload = await online_supply.get_product(supply_id)
        return supply_mapper.to_supply_product_model_from_remote(payload)

    async def update_product(
        self, supply_id: int, payload: SupplyProductUpdateRequest
    ) -> SupplyProductResponse:
        return await online_supply.update_product(supply_id, payload)

    async def list_products_page(
        self,
        *,
        page: int = 0,
        page_size: int,
        family_id: str | None = None,
        search: str | None = None,
        order_by: str | None = None,
    ) -> data_models.SupplyProductListPageData:
        page_result = await online_supply.list_products_page(
            page=page,
            page_size=page_size,
            family_id=family_id,
            search=search,
            order_by=order_by,
        )
        return supply_mapper.to_supply_list_page_from_remote(page_result)

    async def list_inventory_page(
        self,
        *,
        location_id: int | None,
        include_zero: bool | None,
        family_id: str | None,
        alert_filter: str | None,
        alert_scope: str | None = None,
        order_by: str | None,
        page: int = 0,
        next_token: str | None,
        page_size: int,
        search: str | None = None,
    ) -> data_models.InventoryPageData:
        page_result = await online_supply.list_inventory_page(
            location_id=location_id,
            include_zero=include_zero,
            family_id=family_id,
            alert_filter=alert_filter,
            alert_scope=alert_scope,
            page_size=page_size,
            page=page,
            next_page=next_token,
            order_by=order_by,
            search=search,
        )
        return inventory_mapper.to_inventory_page_from_remote(page_result)

    async def resolve_inventory(
        self,
        *,
        reference: str,
        movement_type: str | None = None,
        location_id: int | None = None,
        include_zero: bool = True,
        limit: int = 200,
    ) -> data_models.InventoryResolveResultData:
        payload = await online_supply.resolve_inventory(
            reference=reference,
            movement_type=movement_type,
            location_id=location_id,
            include_zero=include_zero,
            limit=limit,
        )
        return inventory_mapper.to_inventory_resolve_from_remote(payload)

    async def list_expiring_page(
        self,
        *,
        include_expired: bool | None,
        location_id: int | None,
        order_by: str | None,
        page: int = 0,
        next_token: str | None,
        page_size: int,
        search: str | None = None,
        status_key: str | None = None,
    ) -> data_models.ExpiringPageData:
        page_result = await online_supply.list_expiring_page(
            include_expired=include_expired,
            location_id=location_id,
            order_by=order_by,
            page=page,
            next_page=next_token,
            page_size=page_size,
            search=search,
            status_key=status_key,
        )
        return inventory_mapper.to_expiring_page_from_remote(page_result)

    async def list_residues_page(
        self,
        *,
        location_id: int | None,
        include_zero: bool | None,
        order_by: str | None,
        next_token: str | None,
        page_size: int,
        search: str | None = None,
    ) -> data_models.ResiduePageData:
        page = await online_supply.list_residues_page(
            location_id=location_id,
            include_zero=include_zero,
            order_by=order_by,
            next_page=next_token,
            page_size=page_size,
            search=search,
        )
        return inventory_mapper.to_residues_page_from_remote(page)

    async def create_location(self, payload: SupplyLocationCreateRequest) -> SupplyLocation:
        return await online_supply.create_location(payload)

    async def list_locations(self) -> list[SupplyLocation]:
        return await online_supply.list_locations()

    async def create_lot(self, payload: SupplyLotCreateRequest) -> SupplyLotResponse:
        return await online_supply.create_lot(payload)

    async def add_identifier(
        self, supply_id: int, payload: SupplyIdentifierRequest
    ) -> data_models.SupplyIdentifierData:
        response = await online_supply.add_identifier(supply_id, payload)
        return supply_mapper.to_identifier_model(response)

    async def create_movement(
        self, payload: SupplyMovementCreateRequest
    ) -> data_models.MovementResultData:
        response = await online_supply.create_movement(payload)
        return movement_mapper.to_movement_model_from_remote(response)

    async def update_batch(self, batch_id: int, payload: SupplyBatchUpdateRequest) -> None:
        await online_supply.update_lot(batch_id, payload)

    async def create_dispatch(self, payload: SupplyDispatchCreateRequest) -> SupplyDispatchResponse:
        return await online_supply.create_dispatch(payload)

    async def get_dispatch(self, dispatch_id: int) -> SupplyDispatchResponse:
        return await online_supply.get_dispatch(dispatch_id)

    async def confirm_dispatch(
        self, dispatch_id: int, payload: SupplyDispatchConfirmRequest
    ) -> SupplyDispatchResponse:
        return await online_supply.confirm_dispatch(dispatch_id, payload)
