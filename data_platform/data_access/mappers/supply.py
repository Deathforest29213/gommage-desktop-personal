"""Mapping helpers for supply domain."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Sequence, cast

from data_platform.services.offline.supply import (
    OfflineSupplyFamilyRow,
    OfflineSupplyIdentifierRow,
    OfflineSupplyListPage,
    OfflineSupplyListRow,
    OfflineSupplyRow,
)
from data_platform.types import data_models
from data_platform.types.supply import (
    SupplyFamily as RemoteSupplyFamily,
)
from data_platform.types.supply import (
    SupplyIdentifier as RemoteSupplyIdentifier,
)
from data_platform.types.supply import (
    SupplyProductListItem,
    SupplyProductListPage,
    SupplyProductResponse,
)

ISO8601 = "%Y-%m-%dT%H:%M:%S"


def _parse_datetime(timestamp: str | None) -> datetime:
    if not timestamp:
        raise ValueError("Expected timestamp string")
    try:
        normalized = timestamp.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        return datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"Invalid timestamp format: {timestamp}") from exc


def to_identifier_model(
    payload: RemoteSupplyIdentifier | OfflineSupplyIdentifierRow,
) -> data_models.SupplyIdentifierData:
    created = payload.get("created_at")
    updated = payload.get("updated_at")
    if isinstance(created, str):
        created_at = _parse_datetime(created)
    else:
        created_at = created or datetime.min
    if isinstance(updated, str):
        updated_at = _parse_datetime(updated)
    else:
        updated_at = updated or datetime.min
    return data_models.SupplyIdentifierData(
        id=payload["id"],
        kind=payload["kind"],
        value=payload["value"],
        created_at=created_at,
        updated_at=updated_at,
    )


def to_identifier_models(
    payloads: Sequence[RemoteSupplyIdentifier] | Iterable[OfflineSupplyIdentifierRow],
) -> list[data_models.SupplyIdentifierData]:
    return [to_identifier_model(item) for item in payloads]


def to_supply_family_model(
    payload: RemoteSupplyFamily | OfflineSupplyFamilyRow,
) -> data_models.SupplyFamilyData:
    schema = payload.get("attribute_schema")
    attribute_schema = None if schema is None else cast(dict[str, object], schema)
    return data_models.SupplyFamilyData(
        id=payload["id"],
        name=payload["name"],
        description=payload.get("description"),
        source=payload.get("source"),
        unspsc_code=payload.get("unspsc_code"),
        attribute_schema=attribute_schema,
    )


def to_supply_product_model_from_remote(
    payload: SupplyProductResponse,
) -> data_models.SupplyProductData:
    return data_models.SupplyProductData(
        id=payload["id"],
        name=payload["name"],
        sku=payload["sku"],
        family_id=payload["family_id"],
        manufacturer=payload["manufacturer"],
        quantity=payload["quantity"],
        unit=payload["unit"],
        critical_qty=payload.get("critical_qty"),
        attributes=payload["attributes"],
        created_at=_parse_datetime(payload["created_at"]),
        updated_at=_parse_datetime(payload["updated_at"]),
        identifiers=to_identifier_models(payload.get("identifiers", [])),
    )


def to_supply_product_model_from_offline(
    product: OfflineSupplyRow, identifiers: Iterable[OfflineSupplyIdentifierRow]
) -> data_models.SupplyProductData:
    created_raw = product.get("created_at")
    updated_raw = product.get("updated_at")
    created_at = (
        _parse_datetime(created_raw)
        if isinstance(created_raw, str)
        else created_raw or datetime.min
    )
    updated_at = (
        _parse_datetime(updated_raw)
        if isinstance(updated_raw, str)
        else updated_raw or datetime.min
    )
    return data_models.SupplyProductData(
        id=product["id"],
        name=product["name"],
        sku=product.get("sku") or "",
        family_id=product.get("family_id") or "",
        manufacturer=product.get("manufacturer") or "",
        quantity=product.get("quantity") or 0,
        unit=product.get("unit") or "",
        critical_qty=product.get("critical_qty"),
        attributes=product.get("attributes") or {},
        created_at=created_at,
        updated_at=updated_at,
        identifiers=to_identifier_models(list(identifiers)),
    )


def to_supply_list_item_from_remote(
    payload: SupplyProductListItem,
) -> data_models.SupplyProductListItemData:
    return data_models.SupplyProductListItemData(
        id=payload["id"],
        name=payload["name"],
        sku=payload["sku"],
        family_id=payload["family_id"],
        family_name=payload["family_name"],
        manufacturer=payload["manufacturer"],
        quantity=payload["quantity"],
        unit=payload["unit"],
        critical_qty=payload.get("critical_qty"),
        identifiers=to_identifier_models(payload.get("identifiers", [])),
    )


def to_supply_list_item_from_offline(
    payload: OfflineSupplyListRow,
) -> data_models.SupplyProductListItemData:
    return data_models.SupplyProductListItemData(
        id=payload["id"],
        name=payload["name"],
        sku=payload.get("sku") or "",
        family_id=payload.get("family_id") or "",
        family_name=payload.get("family_name") or "—",
        manufacturer=payload.get("manufacturer") or "",
        quantity=payload.get("quantity") or 0,
        unit=payload.get("unit") or "",
        critical_qty=payload.get("critical_qty"),
        identifiers=to_identifier_models(payload.get("identifiers", [])),
    )


def to_supply_list_page_from_remote(
    payload: SupplyProductListPage,
) -> data_models.SupplyProductListPageData:
    items = [to_supply_list_item_from_remote(item) for item in payload.get("results", [])]
    return data_models.SupplyProductListPageData(
        count=payload.get("count", 0),
        next_token=payload.get("next"),
        previous_token=payload.get("previous"),
        results=items,
    )


def to_supply_list_page_from_offline(
    page: OfflineSupplyListPage,
) -> data_models.SupplyProductListPageData:
    items = [to_supply_list_item_from_offline(item) for item in page.get("results", [])]
    return data_models.SupplyProductListPageData(
        count=page.get("count", 0),
        next_token=page.get("next_token"),
        previous_token=page.get("previous_token"),
        results=items,
    )


def _datetime_to_iso(value: datetime) -> str:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value.astimezone(timezone.utc).isoformat()


def to_supply_product_response(product: data_models.SupplyProductData) -> SupplyProductResponse:
    identifiers: list[RemoteSupplyIdentifier] = []
    for item in product.identifiers:
        identifiers.append(
            RemoteSupplyIdentifier(
                id=item.id,
                kind=item.kind,
                value=item.value,
                created_at=_datetime_to_iso(item.created_at),
                updated_at=_datetime_to_iso(item.updated_at),
            )
        )
    return SupplyProductResponse(
        id=product.id,
        name=product.name,
        sku=product.sku,
        family_id=product.family_id,
        manufacturer=product.manufacturer,
        quantity=product.quantity,
        unit=product.unit,
        critical_qty=product.critical_qty,
        attributes=dict(product.attributes),
        created_at=_datetime_to_iso(product.created_at),
        updated_at=_datetime_to_iso(product.updated_at),
        identifiers=identifiers,
    )
