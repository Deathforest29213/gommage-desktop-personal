"""Local supply repository adapter."""

from __future__ import annotations

from data_platform.data_access.mappers import inventory as inventory_mapper
from data_platform.data_access.mappers import movement as movement_mapper
from data_platform.data_access.mappers import supply as supply_mapper
from data_platform.data_access.repositories.base import (
    PlanFeatureUnavailableError,
    SupplyFeature,
    SupplyRepository,
)
from data_platform.services.offline import movement as offline_movement
from data_platform.services.offline import supply as offline_supply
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


class LocalSupplyAdapter(SupplyRepository):
    """Serve supply data from the local SQLite database."""

    def supports_feature(self, feature: SupplyFeature) -> bool:
        if feature in {
            SupplyFeature.LOCATIONS,
            SupplyFeature.MOVEMENT_TRANSFER,
            SupplyFeature.DISPATCH,
        }:
            return False
        return True

    async def list_families(self) -> list[data_models.SupplyFamilyData]:
        rows = offline_supply.list_families()
        return [supply_mapper.to_supply_family_model(row) for row in rows]

    async def create_product(self, payload: SupplyProductCreateRequest) -> SupplyProductResponse:
        row, identifiers = offline_supply.create_product(dict(payload))
        product = supply_mapper.to_supply_product_model_from_offline(row, identifiers)
        return supply_mapper.to_supply_product_response(product)

    async def get_product(self, supply_id: int) -> data_models.SupplyProductData:
        row = offline_supply.get_supply(supply_id)
        if row is None:
            raise KeyError(f"Supply {supply_id} not found")
        identifiers = offline_supply.list_identifiers(supply_id)
        return supply_mapper.to_supply_product_model_from_offline(row, identifiers)

    async def update_product(
        self, supply_id: int, payload: SupplyProductUpdateRequest
    ) -> SupplyProductResponse:
        row, identifiers = offline_supply.update_product(supply_id, dict(payload))
        product = supply_mapper.to_supply_product_model_from_offline(row, identifiers)
        return supply_mapper.to_supply_product_response(product)

    async def list_products_page(
        self,
        *,
        page: int = 0,
        page_size: int,
        family_id: str | None = None,
        search: str | None = None,
        order_by: str | None = None,
    ) -> data_models.SupplyProductListPageData:
        page_data = offline_supply.list_products_page(
            page=page,
            page_size=page_size,
            family_id=family_id,
            search=search,
            order_by=order_by,
        )
        return supply_mapper.to_supply_list_page_from_offline(page_data)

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
        token = next_token
        if token is None and page and page_size:
            token = str(max(page, 0) * page_size)
        page_data = offline_supply.list_inventory_page(
            location_id=location_id,
            include_zero=include_zero,
            family_id=family_id,
            alert_filter=alert_filter,
            alert_scope=alert_scope,
            order_by=order_by,
            next_token=token,
            page_size=page_size,
            search=search,
        )
        return inventory_mapper.to_inventory_page_from_offline(page_data)

    async def resolve_inventory(
        self,
        *,
        reference: str,
        movement_type: str | None = None,
        location_id: int | None = None,
        include_zero: bool = True,
        limit: int = 200,
    ) -> data_models.InventoryResolveResultData:
        payload = offline_supply.resolve_inventory(
            reference=reference,
            movement_type=movement_type,
            location_id=location_id,
            include_zero=include_zero,
            limit=limit,
        )
        return inventory_mapper.to_inventory_resolve_from_offline(payload)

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
        _ = search
        _ = status_key
        token = next_token
        if token is None and page and page_size:
            token = str(max(page, 0) * page_size)
        page_data = offline_supply.list_expiring_page(
            include_expired=include_expired,
            location_id=location_id,
            order_by=order_by,
            next_token=token,
            page_size=page_size,
        )
        return inventory_mapper.to_expiring_page_from_offline(page_data)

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
        page = offline_supply.list_residues_page(
            location_id=location_id,
            include_zero=include_zero,
            order_by=order_by,
            next_token=next_token,
            page_size=page_size,
            search=search,
        )
        return inventory_mapper.to_residues_page_from_offline(page)

    async def create_location(self, payload: SupplyLocationCreateRequest) -> SupplyLocation:
        raise PlanFeatureUnavailableError("Ubicaciones múltiples no disponibles en plan local.")

    async def list_locations(self) -> list[SupplyLocation]:
        return [
            SupplyLocation(
                id=offline_supply.LOCAL_LOCATION_ID,
                name=offline_supply.LOCAL_LOCATION_NAME,
                kind="storage",
                parent_id=None,
                waste_location_id=None,
            )
        ]

    async def create_lot(self, payload: SupplyLotCreateRequest) -> SupplyLotResponse:
        return offline_supply.create_lot(dict(payload))

    async def add_identifier(
        self, supply_id: int, payload: SupplyIdentifierRequest
    ) -> data_models.SupplyIdentifierData:
        row = offline_supply.create_identifier(
            supply_id=supply_id,
            kind=payload["kind"],
            value=payload["value"],
        )
        return supply_mapper.to_identifier_model(row)

    async def create_movement(
        self, payload: SupplyMovementCreateRequest
    ) -> data_models.MovementResultData:
        result = offline_movement.create_movement(dict(payload))
        return movement_mapper.to_movement_model_from_offline(result)

    async def update_batch(self, batch_id: int, payload: SupplyBatchUpdateRequest) -> None:
        offline_supply.update_batch(batch_id, payload)

    async def create_dispatch(self, payload: SupplyDispatchCreateRequest) -> SupplyDispatchResponse:
        raise PlanFeatureUnavailableError("Despachos no disponibles en plan local.")

    async def get_dispatch(self, dispatch_id: int) -> SupplyDispatchResponse:
        raise PlanFeatureUnavailableError("Despachos no disponibles en plan local.")

    async def confirm_dispatch(
        self, dispatch_id: int, payload: SupplyDispatchConfirmRequest
    ) -> SupplyDispatchResponse:
        raise PlanFeatureUnavailableError("Despachos no disponibles en plan local.")
