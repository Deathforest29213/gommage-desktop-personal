"""Common repository interfaces."""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol, runtime_checkable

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


class SupplyFeature(StrEnum):
    PRODUCT_WRITE = "product_write"
    LOT_CREATE = "lot_create"
    LOCATIONS = "locations"
    MOVEMENT_TRANSFER = "movement_transfer"
    DISPATCH = "dispatch"


class PlanFeatureUnavailableError(RuntimeError):
    """Raised when an operation is not available for the active license plan."""


@runtime_checkable
class SupplyRepository(Protocol):
    """Provides supply-related data independent of backend."""

    def supports_feature(self, feature: SupplyFeature) -> bool: ...

    async def list_families(self) -> list[data_models.SupplyFamilyData]: ...

    async def create_product(
        self, payload: SupplyProductCreateRequest
    ) -> SupplyProductResponse: ...

    async def get_product(self, supply_id: int) -> data_models.SupplyProductData: ...

    async def update_product(
        self, supply_id: int, payload: SupplyProductUpdateRequest
    ) -> SupplyProductResponse: ...

    async def list_products_page(
        self,
        *,
        page: int = 0,
        page_size: int,
        family_id: str | None = None,
        search: str | None = None,
        order_by: str | None = None,
    ) -> data_models.SupplyProductListPageData: ...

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
    ) -> data_models.InventoryPageData: ...

    async def resolve_inventory(
        self,
        *,
        reference: str,
        movement_type: str | None = None,
        location_id: int | None = None,
        include_zero: bool = True,
        limit: int = 200,
    ) -> data_models.InventoryResolveResultData: ...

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
    ) -> data_models.ExpiringPageData: ...

    async def list_residues_page(
        self,
        *,
        location_id: int | None,
        include_zero: bool | None,
        order_by: str | None,
        next_token: str | None,
        page_size: int,
        search: str | None = None,
    ) -> data_models.ResiduePageData: ...

    async def create_location(self, payload: SupplyLocationCreateRequest) -> SupplyLocation: ...

    async def list_locations(self) -> list[SupplyLocation]: ...

    async def create_lot(self, payload: SupplyLotCreateRequest) -> SupplyLotResponse: ...

    async def add_identifier(
        self, supply_id: int, payload: SupplyIdentifierRequest
    ) -> data_models.SupplyIdentifierData: ...

    async def create_movement(
        self, payload: SupplyMovementCreateRequest
    ) -> data_models.MovementResultData: ...

    async def update_batch(self, batch_id: int, payload: SupplyBatchUpdateRequest) -> None: ...

    async def create_dispatch(
        self, payload: SupplyDispatchCreateRequest
    ) -> SupplyDispatchResponse: ...

    async def get_dispatch(self, dispatch_id: int) -> SupplyDispatchResponse: ...

    async def confirm_dispatch(
        self, dispatch_id: int, payload: SupplyDispatchConfirmRequest
    ) -> SupplyDispatchResponse: ...


__all__ = [
    "SupplyRepository",
    "SupplyFeature",
    "PlanFeatureUnavailableError",
]
