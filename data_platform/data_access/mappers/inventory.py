"""Mapping helpers for inventory and expiring flows."""

from __future__ import annotations

from datetime import date, datetime, timezone

from data_platform.services.offline.supply import (
    OfflineExpiringPage,
    OfflineExpiringRow,
    OfflineInventoryPage,
    OfflineInventoryResolvedSupply,
    OfflineInventoryResolvePage,
    OfflineInventoryRow,
)
from data_platform.types import data_models
from data_platform.types.supply import (
    SupplyExpiringPage,
    SupplyInventoryPage,
    SupplyInventoryResolveResponse,
    SupplyItem,
    SupplyResiduesPage,
)


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _coerce_date_to_datetime(value: date | None) -> datetime | None:
    if value is None:
        return None
    return datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc)


def _coerce_int(value: object | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None
    return None


def to_inventory_item_from_remote(payload: SupplyItem) -> data_models.InventoryItemData:
    expiration = _parse_iso_datetime(payload.get("expiration_date"))
    return data_models.InventoryItemData(
        id=payload["batch_id"],
        supply_id=payload["supply_id"],
        supply_name=payload["supply_name"],
        sku=payload.get("sku", ""),
        family_id=payload.get("family_id", ""),
        supply_qty=payload.get("supply_qty"),
        supply_unit=payload.get("supply_unit"),
        critical_qty=payload.get("critical_qty"),
        batch_id=payload["batch_id"],
        quantity=payload.get("quantity", 0),
        location_id=int(payload.get("location_id") or 0),
        location_name=payload.get("location_name"),
        batch_code=payload.get("batch_code"),
        expiration_date=expiration,
        days_to_expire=payload.get("days_to_expire"),
        reserved_qty=payload.get("reserved_qty"),
        is_critical=bool(payload.get("is_critical", False)),
    )


def to_inventory_item_from_offline(row: OfflineInventoryRow) -> data_models.InventoryItemData:
    expiration = _coerce_date_to_datetime(row.get("expiration_date"))
    return data_models.InventoryItemData(
        id=row["batch_id"],
        supply_id=row["supply_id"],
        supply_name=row["supply_name"],
        sku=row.get("sku") or "",
        family_id=row.get("family_id") or "",
        supply_qty=row.get("supply_qty"),
        supply_unit=row.get("supply_unit"),
        critical_qty=_coerce_int(row.get("critical_qty")),
        batch_id=row["batch_id"],
        quantity=row.get("quantity") or 0,
        location_id=int(row.get("location_id") or 0),
        location_name=row.get("location_name"),
        batch_code=row.get("batch_code"),
        expiration_date=expiration,
        days_to_expire=row.get("days_to_expire"),
        reserved_qty=_coerce_int(row.get("reserved_qty")),
        is_critical=bool(row.get("is_critical", False)),
    )


def to_inventory_page_from_remote(payload: SupplyInventoryPage) -> data_models.InventoryPageData:
    items = [to_inventory_item_from_remote(item) for item in payload["results"]]
    return data_models.InventoryPageData(
        count=payload.get("count", len(items)),
        next_token=payload.get("next"),
        previous_token=payload.get("previous"),
        results=items,
    )


def to_inventory_page_from_offline(page: OfflineInventoryPage) -> data_models.InventoryPageData:
    items = [to_inventory_item_from_offline(row) for row in page["results"]]
    return data_models.InventoryPageData(
        count=page["count"],
        next_token=page["next_token"],
        previous_token=page["previous_token"],
        results=items,
    )


def to_inventory_resolve_from_remote(
    payload: SupplyInventoryResolveResponse,
) -> data_models.InventoryResolveResultData:
    resolved_supply_raw = payload.get("resolved_supply")
    resolved_supply = (
        data_models.InventoryResolvedSupplyData(
            supply_id=resolved_supply_raw.get("supply_id", 0),
            supply_name=resolved_supply_raw.get("supply_name", ""),
            sku=resolved_supply_raw.get("sku", ""),
            family_id=resolved_supply_raw.get("family_id") or "",
            supply_qty=resolved_supply_raw.get("supply_qty"),
            supply_unit=resolved_supply_raw.get("supply_unit"),
        )
        if resolved_supply_raw
        else None
    )
    return data_models.InventoryResolveResultData(
        reference=payload.get("reference", ""),
        match_kind=payload.get("match_kind", "none"),
        resolved_supply=resolved_supply,
        count=payload.get("count", 0),
        truncated=bool(payload.get("truncated", False)),
        results=[to_inventory_item_from_remote(item) for item in payload.get("results", [])],
    )


def to_inventory_resolve_from_offline(
    payload: OfflineInventoryResolvePage,
) -> data_models.InventoryResolveResultData:
    resolved_supply_raw: OfflineInventoryResolvedSupply | None = payload.get("resolved_supply")
    resolved_supply = (
        data_models.InventoryResolvedSupplyData(
            supply_id=resolved_supply_raw.get("supply_id", 0),
            supply_name=resolved_supply_raw.get("supply_name", ""),
            sku=resolved_supply_raw.get("sku", ""),
            family_id=resolved_supply_raw.get("family_id") or "",
            supply_qty=resolved_supply_raw.get("supply_qty"),
            supply_unit=resolved_supply_raw.get("supply_unit"),
        )
        if resolved_supply_raw
        else None
    )
    return data_models.InventoryResolveResultData(
        reference=payload.get("reference", ""),
        match_kind=payload.get("match_kind", "none"),
        resolved_supply=resolved_supply,
        count=payload.get("count", 0),
        truncated=bool(payload.get("truncated", False)),
        results=[to_inventory_item_from_offline(row) for row in payload.get("results", [])],
    )


def to_expiring_item_from_remote(payload: SupplyItem) -> data_models.ExpiringItemData:
    expiration = _parse_iso_datetime(payload.get("expiration_date"))
    return data_models.ExpiringItemData(
        supply_id=payload["supply_id"],
        supply_name=payload["supply_name"],
        sku=payload.get("sku", ""),
        family_id=payload.get("family_id", ""),
        supply_qty=payload.get("supply_qty"),
        supply_unit=payload.get("supply_unit"),
        batch_id=payload["batch_id"],
        batch_code=payload.get("batch_code", ""),
        expiration_date=expiration,
        days_to_expire=payload.get("days_to_expire", 0),
        quantity=payload.get("quantity", 0),
        location_id=payload.get("location_id", 0),
        location_name=payload.get("location_name", ""),
        reserved_qty=payload.get("reserved_qty"),
    )


def to_expiring_item_from_offline(row: OfflineExpiringRow) -> data_models.ExpiringItemData:
    expiration = _coerce_date_to_datetime(row.get("expiration_date"))
    return data_models.ExpiringItemData(
        supply_id=row["supply_id"],
        supply_name=row["supply_name"],
        sku=row.get("sku") or "",
        family_id=row.get("family_id") or "",
        supply_qty=row.get("supply_qty"),
        supply_unit=row.get("supply_unit"),
        batch_id=row["batch_id"],
        batch_code=row.get("batch_code") or "",
        expiration_date=expiration,
        days_to_expire=row.get("days_to_expire") or 0,
        quantity=row.get("quantity") or 0,
        location_id=int(row.get("location_id") or 0),
        location_name=row.get("location_name") or "",
        reserved_qty=_coerce_int(row.get("reserved_qty")),
    )


def to_expiring_page_from_remote(payload: SupplyExpiringPage) -> data_models.ExpiringPageData:
    items = [to_expiring_item_from_remote(item) for item in payload["results"]]
    return data_models.ExpiringPageData(
        count=payload.get("count", len(items)),
        next_token=payload.get("next"),
        previous_token=payload.get("previous"),
        results=items,
    )


def to_expiring_page_from_offline(page: "OfflineExpiringPage") -> data_models.ExpiringPageData:
    items = [to_expiring_item_from_offline(row) for row in page["results"]]
    return data_models.ExpiringPageData(
        count=page["count"],
        next_token=page["next_token"],
        previous_token=page["previous_token"],
        results=items,
    )


def to_residue_item_from_remote(payload: SupplyItem) -> data_models.ResidueItemData:
    expiration = _parse_iso_datetime(payload.get("expiration_date"))
    return data_models.ResidueItemData(
        supply_id=payload["supply_id"],
        supply_name=payload["supply_name"],
        sku=payload.get("sku", ""),
        batch_id=payload["batch_id"],
        batch_code=payload.get("batch_code", ""),
        location_id=payload.get("location_id"),
        location_name=payload.get("location_name", ""),
        quantity=payload.get("quantity"),
        expiration_date=expiration,
        status="stored",
        reserved_qty=payload.get("reserved_qty"),
    )


def to_residues_page_from_remote(payload: SupplyResiduesPage) -> data_models.ResiduePageData:
    items = [to_residue_item_from_remote(item) for item in payload["results"]]
    return data_models.ResiduePageData(
        count=payload.get("count", len(items)),
        next_token=payload.get("next"),
        previous_token=payload.get("previous"),
        results=items,
    )


def to_residue_item_from_offline(row: OfflineInventoryRow) -> data_models.ResidueItemData:
    expiration = _coerce_date_to_datetime(row.get("expiration_date"))
    return data_models.ResidueItemData(
        supply_id=row["supply_id"],
        supply_name=row["supply_name"],
        sku=row.get("sku") or "",
        batch_id=row["batch_id"],
        batch_code=row.get("batch_code") or "",
        location_id=row.get("location_id"),
        location_name=row.get("location_name") or "",
        quantity=row.get("quantity"),
        expiration_date=expiration,
        status="stored",
        reserved_qty=_coerce_int(row.get("reserved_qty")),
    )


def to_residues_page_from_offline(page: OfflineInventoryPage) -> data_models.ResiduePageData:
    items = [to_residue_item_from_offline(row) for row in page["results"]]
    return data_models.ResiduePageData(
        count=page["count"],
        next_token=page["next_token"],
        previous_token=page["previous_token"],
        results=items,
    )
