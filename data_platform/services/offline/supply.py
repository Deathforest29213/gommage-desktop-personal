"""Offline supply data access via Peewee."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Mapping, Protocol, TypedDict, cast
from uuid import uuid4

from peewee import Case, IntegrityError, fn

from db import db
from db.generated_models import (
    Batch,
    InventoryBalance,
    Supply,
    SupplyFamily,
    SupplyIdentifier,
)

LOCAL_LOCATION_ID = 1
LOCAL_LOCATION_NAME = "Bodega local"


class _ExecutableQuery(Protocol):
    def execute(self) -> int: ...


class _SortableExpression(Protocol):
    def asc(self) -> object: ...

    def desc(self) -> object: ...


class OfflineSupplyFamilyRow(TypedDict):
    id: str
    name: str
    description: str | None
    source: str | None
    unspsc_code: str | None
    attribute_schema: object | None


def list_families() -> list[OfflineSupplyFamilyRow]:
    query = SupplyFamily.select().order_by(SupplyFamily.name)  # type: ignore[no-untyped-call]
    rows: list[OfflineSupplyFamilyRow] = []
    for family in query:
        data = family.__data__
        rows.append(
            OfflineSupplyFamilyRow(
                id=cast(str, data["id"]),
                name=cast(str, data["name"]),
                description=cast(str | None, data.get("description")),
                source=cast(str | None, data.get("source")),
                unspsc_code=cast(str | None, data.get("unspsc_code")),
                attribute_schema=cast(dict[str, object] | None, data.get("attribute_schema")),
            )
        )
    return rows


class OfflineSupplyRow(TypedDict, total=False):
    id: int
    name: str
    sku: str | None
    family_id: str | None
    manufacturer: str | None
    quantity: int | None
    unit: str | None
    critical_qty: int | None
    attributes: dict[str, object] | None
    created_at: datetime | None
    updated_at: datetime | None


class OfflineSupplyListRow(TypedDict):
    id: int
    name: str
    sku: str | None
    family_id: str | None
    family_name: str | None
    manufacturer: str | None
    quantity: int | None
    unit: str | None
    critical_qty: int | None
    identifiers: list["OfflineSupplyIdentifierRow"]


class OfflineSupplyListPage(TypedDict):
    count: int
    next_token: str | None
    previous_token: str | None
    results: list[OfflineSupplyListRow]


def fetch_supplies() -> Iterable[OfflineSupplyRow]:
    query = Supply.select().order_by(Supply.id)  # type: ignore[no-untyped-call]
    for product in query:
        yield _row_from_supply(product)


class OfflineSupplyIdentifierRow(TypedDict):
    id: int
    supply_id: int
    kind: str
    value: str
    created_at: datetime | None
    updated_at: datetime | None


class OfflineLotRow(TypedDict):
    id: int
    supply_id: int
    batch_code: str
    manufacturing_date: str
    expiration_date: str
    status: str
    notes: str
    created_at: str
    updated_at: str


def list_identifiers(supply_id: int) -> list[OfflineSupplyIdentifierRow]:
    query = SupplyIdentifier.select().where(  # type: ignore[no-untyped-call]
        SupplyIdentifier.supply == supply_id
    )
    result: list[OfflineSupplyIdentifierRow] = []
    for identifier in query:
        data = identifier.__data__
        result.append(
            OfflineSupplyIdentifierRow(
                id=cast(int, data["id"]),
                supply_id=cast(int, data["supply"]),
                kind=cast(str, data["kind"]),
                value=cast(str, data["value"]),
                created_at=cast(datetime | None, data.get("created_at")),
                updated_at=cast(datetime | None, data.get("updated_at")),
            )
        )
    return result


def _group_identifiers(
    supply_ids: Iterable[int],
) -> dict[int, list[OfflineSupplyIdentifierRow]]:
    ids = list(supply_ids)
    if not ids:
        return {}
    grouped: dict[int, list[OfflineSupplyIdentifierRow]] = {}
    query = SupplyIdentifier.select().where(  # type: ignore[no-untyped-call]
        SupplyIdentifier.supply.in_(ids)
    )
    for identifier in query:
        data = identifier.__data__
        supply_id = cast(int, data["supply"])
        grouped.setdefault(supply_id, []).append(
            OfflineSupplyIdentifierRow(
                id=cast(int, data["id"]),
                supply_id=supply_id,
                kind=cast(str, data["kind"]),
                value=cast(str, data["value"]),
                created_at=cast(datetime | None, data.get("created_at")),
                updated_at=cast(datetime | None, data.get("updated_at")),
            )
        )
    return grouped


def get_supply(supply_id: int) -> OfflineSupplyRow | None:
    record = cast(
        Supply | None,
        Supply.get_or_none(Supply.id == supply_id),  # type: ignore[no-untyped-call]
    )
    if record is None:
        return None
    return _row_from_supply(record)


def _row_from_supply(product: Supply) -> OfflineSupplyRow:
    data = product.__data__
    family = getattr(product, "family", None)
    return OfflineSupplyRow(
        id=cast(int, data["id"]),
        name=cast(str, data["name"]),
        sku=cast(str | None, data.get("sku")),
        family_id=cast(str | None, getattr(family, "id", None)),
        manufacturer=cast(str | None, data.get("manufacturer")),
        quantity=cast(int | None, data.get("quantity")),
        unit=cast(str | None, data.get("unit")),
        critical_qty=cast(int | None, data.get("critical_qty")),
        attributes=cast(dict[str, object] | None, data.get("attributes")),
        created_at=cast(datetime | None, data.get("created_at")),
        updated_at=cast(datetime | None, data.get("updated_at")),
    )


def create_product(
    payload: Mapping[str, object],
) -> tuple[OfflineSupplyRow, list[OfflineSupplyIdentifierRow]]:
    name = _required_str(payload.get("name"), "name")
    family_id = _required_str(payload.get("family_id"), "family_id")
    manufacturer = _required_str(payload.get("manufacturer"), "manufacturer")
    quantity = _required_non_negative_int(payload.get("quantity"), "quantity")
    unit = _optional_str(payload.get("unit"))
    critical_qty = _optional_non_negative_int(payload.get("critical_qty"), "critical_qty")
    attributes = _optional_attributes(payload.get("attributes"))
    identifiers_raw = payload.get("identifiers")

    family = cast(
        SupplyFamily | None,
        SupplyFamily.get_or_none(SupplyFamily.id == family_id),  # type: ignore[no-untyped-call]
    )
    if family is None:
        raise ValueError(f"Family '{family_id}' does not exist in local database.")

    now = datetime.now(timezone.utc)
    sku = _generate_local_sku(name)
    try:
        with db.atomic():
            product = Supply.create(  # type: ignore[no-untyped-call]
                name=name,
                sku=sku,
                family=family_id,
                manufacturer=manufacturer,
                quantity=quantity,
                unit=unit,
                critical_qty=critical_qty,
                attributes=attributes,
                created_at=now,
                updated_at=now,
            )
            product_id = _model_int_id(product)
            _create_identifiers_for_product(product_id, identifiers_raw, now=now)
    except IntegrityError as exc:
        raise ValueError(f"Could not create local supply: {exc}") from exc

    row = get_supply(product_id)
    if row is None:
        raise RuntimeError("Created supply could not be loaded from local database.")
    return row, list_identifiers(product_id)


def update_product(
    supply_id: int, payload: Mapping[str, object]
) -> tuple[OfflineSupplyRow, list[OfflineSupplyIdentifierRow]]:
    product = cast(
        Supply | None,
        Supply.get_or_none(Supply.id == supply_id),  # type: ignore[no-untyped-call]
    )
    if product is None:
        raise KeyError(f"Supply {supply_id} not found.")

    now = datetime.now(timezone.utc)
    updates: dict[object, object] = {}
    if "name" in payload:
        updates[Supply.name] = _required_str(payload.get("name"), "name")
    if "family_id" in payload:
        family_id = _required_str(payload.get("family_id"), "family_id")
        family = cast(
            SupplyFamily | None,
            SupplyFamily.get_or_none(SupplyFamily.id == family_id),  # type: ignore[no-untyped-call]
        )
        if family is None:
            raise ValueError(f"Family '{family_id}' does not exist in local database.")
        updates[Supply.family] = family_id
    if "manufacturer" in payload:
        updates[Supply.manufacturer] = _required_str(payload.get("manufacturer"), "manufacturer")
    if "quantity" in payload:
        updates[Supply.quantity] = _required_non_negative_int(payload.get("quantity"), "quantity")
    if "unit" in payload:
        updates[Supply.unit] = _optional_str(payload.get("unit"))
    if "critical_qty" in payload:
        updates[cast(object, getattr(Supply, "critical_qty"))] = _optional_non_negative_int(
            payload.get("critical_qty"), "critical_qty"
        )
    if "attributes" in payload:
        updates[Supply.attributes] = _optional_attributes(payload.get("attributes"))
    if updates:
        updates[Supply.updated_at] = now
        _execute_peewee(Supply.update(updates).where(Supply.id == supply_id))

    row = get_supply(supply_id)
    if row is None:
        raise RuntimeError("Updated supply could not be loaded from local database.")
    return row, list_identifiers(supply_id)


def create_lot(payload: Mapping[str, object]) -> OfflineLotRow:
    supply_id = _required_positive_int(payload.get("supply_id"), "supply_id")
    _required_local_location_id(payload.get("location_id"), "location_id")
    batch_code = _required_str(payload.get("batch_code"), "batch_code")
    manufacturing_date = _normalize_expiration_date(payload.get("manufacturing_date"))
    expiration_date = _normalize_expiration_date(payload.get("expiration_date"))
    status = _optional_str(payload.get("status")) or "available"
    notes = _optional_str(payload.get("notes"))
    initial_quantity = _required_non_negative_int(
        payload.get("initial_quantity"), "initial_quantity"
    )

    if initial_quantity <= 0:
        raise ValueError("initial_quantity must be greater than zero.")

    product = cast(
        Supply | None,
        Supply.get_or_none(Supply.id == supply_id),  # type: ignore[no-untyped-call]
    )
    if product is None:
        raise KeyError(f"Supply {supply_id} not found.")

    existing = cast(
        Batch | None,
        Batch.get_or_none(  # type: ignore[no-untyped-call]
            (Batch.supply == supply_id) & (fn.LOWER(Batch.batch_code) == batch_code.lower())
        ),
    )
    if existing is not None:
        raise ValueError(f"Batch '{batch_code}' already exists for supply {supply_id}.")

    now = datetime.now(timezone.utc)
    with db.atomic():
        batch = Batch.create(  # type: ignore[no-untyped-call]
            supply=supply_id,
            batch_code=batch_code,
            manufacturing_date=manufacturing_date,
            expiration_date=expiration_date,
            status=status,
            notes=notes,
            created_at=now,
            updated_at=now,
            deleted_at=None,
            is_deleted=False,
        )
        InventoryBalance.create(  # type: ignore[no-untyped-call]
            batch=batch.id,
            quantity=initial_quantity,
            reserved_qty=0,
            created_at=now,
            updated_at=now,
        )
        current_qty = cast(int | None, product.__data__.get("quantity")) or 0
        _execute_peewee(
            Supply.update(
                {
                    Supply.quantity: current_qty + initial_quantity,
                    Supply.updated_at: now,
                }
            ).where(Supply.id == supply_id)
        )

    batch_data = batch.__data__
    return OfflineLotRow(
        id=cast(int, batch_data["id"]),
        supply_id=supply_id,
        batch_code=cast(str, batch_data["batch_code"]),
        manufacturing_date=_date_to_iso(batch_data.get("manufacturing_date")) or "",
        expiration_date=_date_to_iso(batch_data.get("expiration_date")) or "",
        status=cast(str, batch_data.get("status") or status),
        notes=cast(str, batch_data.get("notes") or ""),
        created_at=_datetime_to_iso(batch_data.get("created_at")),
        updated_at=_datetime_to_iso(batch_data.get("updated_at")),
    )


def list_products_page(
    *,
    page: int = 0,
    page_size: int = 50,
    family_id: str | None = None,
    search: str | None = None,
    order_by: str | None = None,
) -> OfflineSupplyListPage:
    base_query = Supply.select(Supply, SupplyFamily).join(SupplyFamily)  # type: ignore[no-untyped-call]

    family_filter = (family_id or "").strip()
    if family_filter:
        base_query = base_query.where(Supply.family == family_filter)

    term = (search or "").strip()
    if term:
        matches = SupplyIdentifier.select(SupplyIdentifier.supply).where(  # type: ignore[no-untyped-call]
            SupplyIdentifier.value.contains(term)
        )
        base_query = base_query.where(
            (Supply.name.contains(term)) | (Supply.sku.contains(term)) | (Supply.id.in_(matches))
        )

    total = base_query.count()
    ordering = _product_order_clauses(order_by)
    base_query = base_query.order_by(*ordering)

    safe_page = max(0, page)
    size = min(max(1, page_size), 200)
    offset = safe_page * size
    records = list(base_query.offset(offset).limit(size))
    identifiers_by_supply = _group_identifiers([record.id for record in records])

    results: list[OfflineSupplyListRow] = []
    for record in records:
        data = record.__data__
        family = getattr(record, "family", None)
        family_id = getattr(family, "id", None)
        family_name = getattr(family, "name", None)
        supply_id = cast(int, data["id"])
        results.append(
            OfflineSupplyListRow(
                id=supply_id,
                name=cast(str, data["name"]),
                sku=cast(str | None, data.get("sku")),
                family_id=cast(str | None, family_id),
                family_name=cast(str | None, family_name),
                manufacturer=cast(str | None, data.get("manufacturer")),
                quantity=cast(int | None, data.get("quantity")),
                unit=cast(str | None, data.get("unit")),
                critical_qty=cast(int | None, data.get("critical_qty")),
                identifiers=identifiers_by_supply.get(supply_id, []),
            )
        )

    next_token = str(safe_page + 1) if offset + size < total else None
    previous_token = str(safe_page - 1) if safe_page > 0 else None
    return OfflineSupplyListPage(
        count=total,
        next_token=next_token,
        previous_token=previous_token,
        results=results,
    )


class OfflineInventoryRow(TypedDict):
    batch_id: int
    supply_id: int
    supply_name: str
    sku: str | None
    family_id: str | None
    supply_qty: int | None
    supply_unit: str | None
    critical_qty: int | None
    quantity: int | None
    reserved_qty: int | None
    location_id: int | None
    location_name: str | None
    batch_code: str | None
    expiration_date: date | None
    days_to_expire: int | None
    is_critical: bool


class OfflineInventoryPage(TypedDict):
    count: int
    next_token: str | None
    previous_token: str | None
    results: list[OfflineInventoryRow]


class OfflineInventoryResolvedSupply(TypedDict):
    supply_id: int
    supply_name: str
    sku: str
    family_id: str | None
    supply_qty: int | None
    supply_unit: str | None


class OfflineInventoryResolvePage(TypedDict):
    reference: str
    match_kind: str
    resolved_supply: OfflineInventoryResolvedSupply | None
    count: int
    truncated: bool
    results: list[OfflineInventoryRow]


class OfflineExpiringRow(TypedDict):
    supply_id: int
    supply_name: str
    sku: str | None
    family_id: str | None
    supply_qty: int | None
    supply_unit: str | None
    batch_id: int
    batch_code: str | None
    expiration_date: date | None
    days_to_expire: int | None
    quantity: int | None
    location_id: int | None
    location_name: str | None


class OfflineExpiringPage(TypedDict):
    count: int
    next_token: str | None
    previous_token: str | None
    results: list[OfflineExpiringRow]


def list_inventory_page(
    *,
    location_id: int | None,
    include_zero: bool | None,
    family_id: str | None,
    alert_filter: str | None,
    alert_scope: str | None = None,
    order_by: str | None,
    next_token: str | None,
    page_size: int,
    search: str | None = None,
) -> OfflineInventoryPage:
    # Local plan has a single logical location.
    if location_id not in (None, LOCAL_LOCATION_ID):
        return OfflineInventoryPage(
            count=0,
            next_token=None,
            previous_token=None,
            results=[],
        )

    today = date.today()
    base_query = (
        InventoryBalance.select(InventoryBalance, Batch, Supply)  # type: ignore[no-untyped-call]
        .join(Batch)
        .join(Supply)
    )

    if include_zero is False:
        base_query = base_query.where(InventoryBalance.quantity > 0)
    if family_id:
        base_query = base_query.where(Supply.family == family_id)
    if search:
        term = search.strip()
        if term:
            base_query = base_query.where(
                (Supply.name.contains(term))
                | (Supply.sku.contains(term))
                | (Batch.batch_code.contains(term))
            )

    order_clauses = _inventory_order_clauses(order_by, today)
    records = list(base_query.order_by(*order_clauses))
    if alert_filter:
        matching_supply_ids = _offline_inventory_alert_supply_ids(
            records, today=today, alert_filter=alert_filter
        )
        records = [
            record for record in records if int(record.batch.supply.id) in matching_supply_ids
        ]

    total = len(records)
    offset = _decode_token(next_token)
    selected_records = records[offset : offset + page_size] if page_size else records[offset:]

    page_records: list[OfflineInventoryRow] = []
    for balance in selected_records:
        batch = balance.batch
        supply = batch.supply
        expiration_date = _normalize_expiration_date(batch.expiration_date)
        reserved_qty = getattr(balance, "reserved_qty", 0) or 0
        available_qty = max((balance.quantity or 0) - reserved_qty, 0)
        critical_qty = getattr(supply, "critical_qty", None)
        page_records.append(
            OfflineInventoryRow(
                batch_id=batch.id,
                supply_id=supply.id,
                supply_name=supply.name,
                sku=supply.sku,
                family_id=getattr(supply, "family_id", None),
                supply_qty=supply.quantity,
                supply_unit=supply.unit,
                critical_qty=critical_qty,
                quantity=balance.quantity or 0,
                reserved_qty=reserved_qty,
                location_id=LOCAL_LOCATION_ID,
                location_name=LOCAL_LOCATION_NAME,
                batch_code=batch.batch_code,
                expiration_date=expiration_date,
                days_to_expire=_calculate_days_to_expire(expiration_date, today),
                is_critical=bool(critical_qty is not None and available_qty <= critical_qty),
            )
        )

    next_value = None
    prev_value = None
    if page_size:
        next_offset = offset + page_size
        if next_offset < total:
            next_value = str(next_offset)
        if offset > 0:
            prev_value = str(max(offset - page_size, 0))

    return OfflineInventoryPage(
        count=total,
        next_token=next_value,
        previous_token=prev_value,
        results=page_records,
    )


def _offline_inventory_alert_supply_ids(
    records: list[InventoryBalance],
    *,
    today: date,
    alert_filter: str,
    expiring_horizon_days: int = 30,
) -> set[int]:
    expiring_limit = today + timedelta(days=expiring_horizon_days)
    normalized_filter = alert_filter.strip().lower()

    if normalized_filter == "stockout_risk":
        from data_platform.services.offline.inventory import get_inventory_analytics_stockout_risk

        payload = get_inventory_analytics_stockout_risk(days=30)
        return {
            int(item["supply_id"])
            for item in payload.get("items", [])
            if item.get("risk_level") != "none"
        }

    if normalized_filter == "expiring":
        return {
            int(balance.batch.supply.id)
            for balance in records
            if (
                (expiration_date := _normalize_expiration_date(balance.batch.expiration_date))
                is not None
                and today <= expiration_date <= expiring_limit
            )
        }

    aggregates: dict[int, dict[str, int | None]] = {}
    for balance in records:
        batch = balance.batch
        supply = batch.supply
        supply_id = int(supply.id)
        critical_qty = getattr(supply, "critical_qty", None)
        aggregate = aggregates.setdefault(
            supply_id,
            {
                "critical_qty": int(critical_qty) if critical_qty is not None else None,
                "usable_qty": 0,
                "expiring_qty": 0,
            },
        )
        if critical_qty is not None and aggregate["critical_qty"] is None:
            aggregate["critical_qty"] = int(critical_qty)

        quantity = int(getattr(balance, "quantity", 0) or 0)
        reserved_qty = int(getattr(balance, "reserved_qty", 0) or 0)
        available_qty = max(quantity - reserved_qty, 0)
        expiration_date = _normalize_expiration_date(batch.expiration_date)
        if expiration_date is not None and expiration_date < today:
            continue

        aggregate["usable_qty"] = int(aggregate["usable_qty"] or 0) + available_qty
        if expiration_date is not None and expiration_date <= expiring_limit:
            aggregate["expiring_qty"] = int(aggregate["expiring_qty"] or 0) + available_qty

    matching_supply_ids: set[int] = set()
    for supply_id, aggregate in aggregates.items():
        critical_qty = aggregate["critical_qty"]
        if critical_qty is None:
            continue
        usable_qty = int(aggregate["usable_qty"] or 0)
        expiring_qty = int(aggregate["expiring_qty"] or 0)
        if normalized_filter == "critical" and usable_qty <= critical_qty:
            matching_supply_ids.add(supply_id)
        elif (
            normalized_filter == "expiration_risk"
            and expiring_qty > 0
            and usable_qty > critical_qty
            and usable_qty - expiring_qty <= critical_qty
        ):
            matching_supply_ids.add(supply_id)
    return matching_supply_ids


def _resolve_allowed_statuses(movement_type: str | None) -> tuple[str, ...]:
    movement = (movement_type or "").strip().lower()
    if movement == "outbound":
        return ("available",)
    if movement == "transfer":
        return ("available", "quarantine", "expired")
    if movement in {"adjust", "inbound"}:
        return ("available", "quarantine", "consumed", "expired")
    return ("available", "quarantine", "consumed", "expired")


def resolve_inventory(
    *,
    reference: str,
    movement_type: str | None = None,
    location_id: int | None = None,
    include_zero: bool = True,
    limit: int = 200,
) -> OfflineInventoryResolvePage:
    normalized = reference.strip()
    if not normalized:
        return OfflineInventoryResolvePage(
            reference="",
            match_kind="none",
            resolved_supply=None,
            count=0,
            truncated=False,
            results=[],
        )

    ref_lower = normalized.lower()
    safe_limit = max(1, min(limit, 500))
    query = (
        InventoryBalance.select(InventoryBalance, Batch, Supply)  # type: ignore[no-untyped-call]
        .join(Batch)
        .join(Supply)
    )
    if not include_zero:
        query = query.where(InventoryBalance.quantity > 0)
    allowed_statuses = _resolve_allowed_statuses(movement_type)
    if allowed_statuses:
        query = query.where(Batch.status.in_(allowed_statuses))

    match_kind = "none"
    matched_supply: Supply | None = None
    matched_supply_id: int | None = None
    try:
        numeric_id = int(normalized)
    except ValueError:
        numeric_id = None

    if numeric_id is not None:
        matched_supply = Supply.get_or_none(Supply.id == numeric_id)  # type: ignore[no-untyped-call]
        if matched_supply is not None:
            matched_supply_id = cast(int, matched_supply.id)
            match_kind = "supply_id"

    if matched_supply is None:
        matched_supply = Supply.get_or_none(  # type: ignore[no-untyped-call]
            fn.LOWER(Supply.sku) == ref_lower
        )
        if matched_supply is not None:
            matched_supply_id = cast(int, matched_supply.id)
            match_kind = "sku"

    if matched_supply is None:
        identifier = SupplyIdentifier.get_or_none(  # type: ignore[no-untyped-call]
            fn.LOWER(SupplyIdentifier.value) == ref_lower
        )
        if identifier is not None:
            supply_fk = getattr(identifier, "supply_id", None) or getattr(
                identifier, "supply", None
            )
            if isinstance(supply_fk, int):
                matched_supply_id = supply_fk
            elif isinstance(supply_fk, str):
                try:
                    matched_supply_id = int(supply_fk.strip())
                except ValueError:
                    matched_supply_id = None
            else:
                matched_supply_id = None
            if matched_supply_id is not None:
                matched_supply = Supply.get_or_none(Supply.id == matched_supply_id)  # type: ignore[no-untyped-call]
                if matched_supply is not None:
                    match_kind = "identifier"

    if location_id not in (None, LOCAL_LOCATION_ID):
        location_filtered_resolved_supply: OfflineInventoryResolvedSupply | None = None
        if matched_supply is not None:
            location_filtered_resolved_supply = OfflineInventoryResolvedSupply(
                supply_id=cast(int, matched_supply.id),
                supply_name=cast(str, matched_supply.name),
                sku=cast(str, matched_supply.sku),
                family_id=cast(str | None, getattr(matched_supply, "family_id", None)),
                supply_qty=getattr(matched_supply, "quantity", None),
                supply_unit=getattr(matched_supply, "unit", None),
            )
        return OfflineInventoryResolvePage(
            reference=normalized,
            match_kind=match_kind,
            resolved_supply=location_filtered_resolved_supply,
            count=0,
            truncated=False,
            results=[],
        )

    if matched_supply_id is not None:
        query = query.where(Supply.id == matched_supply_id)
    else:
        query = query.where(fn.LOWER(Batch.batch_code) == ref_lower)

    ordered = query.order_by(Supply.name, Batch.batch_code, InventoryBalance.id)
    fetched = list(ordered.limit(safe_limit + 1))
    truncated = len(fetched) > safe_limit
    selected = fetched[:safe_limit]
    if match_kind == "none" and selected:
        match_kind = "batch_code"

    total = query.count() if truncated else len(selected)
    results: list[OfflineInventoryRow] = []
    for balance in selected:
        batch = balance.batch
        supply = batch.supply
        expiration_date = _normalize_expiration_date(batch.expiration_date)
        reserved_qty = getattr(balance, "reserved_qty", 0) or 0
        available_qty = max((balance.quantity or 0) - reserved_qty, 0)
        critical_qty = getattr(supply, "critical_qty", None)
        results.append(
            OfflineInventoryRow(
                batch_id=batch.id,
                supply_id=supply.id,
                supply_name=supply.name,
                sku=supply.sku,
                family_id=getattr(supply, "family_id", None),
                supply_qty=supply.quantity,
                supply_unit=supply.unit,
                critical_qty=critical_qty,
                quantity=balance.quantity or 0,
                reserved_qty=reserved_qty,
                location_id=LOCAL_LOCATION_ID,
                location_name=LOCAL_LOCATION_NAME,
                batch_code=batch.batch_code,
                expiration_date=expiration_date,
                days_to_expire=_calculate_days_to_expire(expiration_date, date.today()),
                is_critical=bool(critical_qty is not None and available_qty <= critical_qty),
            )
        )

    resolved_supply: OfflineInventoryResolvedSupply | None = None
    if matched_supply is not None:
        resolved_supply = OfflineInventoryResolvedSupply(
            supply_id=cast(int, matched_supply.id),
            supply_name=cast(str, matched_supply.name),
            sku=cast(str, matched_supply.sku),
            family_id=cast(str | None, getattr(matched_supply, "family_id", None)),
            supply_qty=getattr(matched_supply, "quantity", None),
            supply_unit=getattr(matched_supply, "unit", None),
        )
    elif results:
        supply_ids = {item["supply_id"] for item in results}
        if len(supply_ids) == 1:
            first = results[0]
            resolved_supply = OfflineInventoryResolvedSupply(
                supply_id=first["supply_id"],
                supply_name=first["supply_name"],
                sku=first["sku"] or "",
                family_id=first["family_id"],
                supply_qty=first["supply_qty"],
                supply_unit=first["supply_unit"],
            )

    return OfflineInventoryResolvePage(
        reference=normalized,
        match_kind=match_kind,
        resolved_supply=resolved_supply,
        count=total,
        truncated=truncated,
        results=results,
    )


DEFAULT_EXPIRING_WINDOW_DAYS = 90


def list_expiring_page(
    *,
    include_expired: bool | None,
    location_id: int | None,
    order_by: str | None,
    next_token: str | None,
    page_size: int,
) -> OfflineExpiringPage:
    if location_id not in (None, LOCAL_LOCATION_ID):
        return OfflineExpiringPage(
            count=0,
            next_token=None,
            previous_token=None,
            results=[],
        )

    today = date.today()
    window = DEFAULT_EXPIRING_WINDOW_DAYS
    window = max(0, min(window, 365))
    horizon = today + timedelta(days=window)

    base_query = (
        InventoryBalance.select(InventoryBalance, Batch, Supply)  # type: ignore[no-untyped-call]
        .join(Batch)
        .join(Supply)
        .where(
            InventoryBalance.quantity > 0,
            Batch.expiration_date.is_null(False),
            Batch.expiration_date <= horizon,
        )
    )

    if include_expired is not True:
        base_query = base_query.where(Batch.expiration_date >= today)

    total = base_query.clone().count()
    offset = _decode_token(next_token)

    order_clauses = _expiring_order_clauses(order_by, today)
    query = base_query.order_by(*order_clauses)
    if offset:
        query = query.offset(offset)
    if page_size:
        query = query.limit(page_size)

    page_records: list[OfflineExpiringRow] = []
    for balance in query:
        batch = balance.batch
        supply = batch.supply
        expiration_date = _normalize_expiration_date(batch.expiration_date)
        page_records.append(
            OfflineExpiringRow(
                supply_id=supply.id,
                supply_name=supply.name,
                sku=supply.sku,
                family_id=getattr(supply, "family_id", None),
                supply_qty=supply.quantity,
                supply_unit=supply.unit,
                batch_id=batch.id,
                batch_code=batch.batch_code,
                expiration_date=expiration_date,
                days_to_expire=_calculate_days_to_expire(expiration_date, today),
                quantity=balance.quantity or 0,
                location_id=LOCAL_LOCATION_ID,
                location_name=LOCAL_LOCATION_NAME,
            )
        )

    next_value = None
    prev_value = None
    if page_size:
        next_offset = offset + page_size
        if next_offset < total:
            next_value = str(next_offset)
        if offset > 0:
            prev_value = str(max(offset - page_size, 0))

    return OfflineExpiringPage(
        count=total,
        next_token=next_value,
        previous_token=prev_value,
        results=page_records,
    )


def list_residues_page(
    *,
    location_id: int | None,
    include_zero: bool | None,
    order_by: str | None,
    next_token: str | None,
    page_size: int,
    search: str | None = None,
) -> OfflineInventoryPage:
    if location_id not in (None, LOCAL_LOCATION_ID):
        return OfflineInventoryPage(
            count=0,
            next_token=None,
            previous_token=None,
            results=[],
        )

    base_query = (
        InventoryBalance.select(InventoryBalance, Batch, Supply)  # type: ignore[no-untyped-call]
        .join(Batch)
        .join(Supply)
        .where(Batch.status.in_(("expired", "consumed")))
    )
    if include_zero is False:
        base_query = base_query.where(InventoryBalance.quantity > 0)
    term = (search or "").strip() if isinstance(search, str) else ""
    if term:
        base_query = base_query.where(
            (Supply.name.contains(term))
            | (Supply.sku.contains(term))
            | (Batch.batch_code.contains(term))
        )

    total = base_query.clone().count()
    offset = _decode_token(next_token)
    order_clauses = _inventory_order_clauses(order_by, date.today())
    query = base_query.order_by(*order_clauses)
    if offset:
        query = query.offset(offset)
    if page_size:
        query = query.limit(page_size)

    results: list[OfflineInventoryRow] = []
    for balance in query:
        batch = balance.batch
        supply = batch.supply
        expiration_date = _normalize_expiration_date(batch.expiration_date)
        reserved_qty = getattr(balance, "reserved_qty", 0) or 0
        available_qty = max((balance.quantity or 0) - reserved_qty, 0)
        critical_qty = getattr(supply, "critical_qty", None)
        results.append(
            OfflineInventoryRow(
                batch_id=batch.id,
                supply_id=supply.id,
                supply_name=supply.name,
                sku=supply.sku,
                family_id=getattr(supply, "family_id", None),
                supply_qty=supply.quantity,
                supply_unit=supply.unit,
                critical_qty=critical_qty,
                quantity=balance.quantity or 0,
                reserved_qty=reserved_qty,
                location_id=LOCAL_LOCATION_ID,
                location_name=LOCAL_LOCATION_NAME,
                batch_code=batch.batch_code,
                expiration_date=expiration_date,
                days_to_expire=_calculate_days_to_expire(expiration_date, date.today()),
                is_critical=bool(critical_qty is not None and available_qty <= critical_qty),
            )
        )

    next_value = None
    prev_value = None
    if page_size:
        next_offset = offset + page_size
        if next_offset < total:
            next_value = str(next_offset)
        if offset > 0:
            prev_value = str(max(offset - page_size, 0))

    return OfflineInventoryPage(
        count=total,
        next_token=next_value,
        previous_token=prev_value,
        results=results,
    )


def create_identifier(supply_id: int, kind: str, value: str) -> OfflineSupplyIdentifierRow:
    now = datetime.now(timezone.utc)
    record = SupplyIdentifier.create(  # type: ignore[no-untyped-call]
        supply=supply_id,
        kind=kind,
        value=value,
        created_at=now,
        updated_at=now,
    )
    data = record.__data__
    return OfflineSupplyIdentifierRow(
        id=cast(int, data["id"]),
        supply_id=supply_id,
        kind=kind,
        value=value,
        created_at=cast(datetime | None, data.get("created_at", now)),
        updated_at=cast(datetime | None, data.get("updated_at", now)),
    )


def update_batch(batch_id: int, payload: Mapping[str, object | None]) -> None:
    updates: dict[object, object | None] = {}
    if "status" in payload:
        updates[Batch.status] = payload["status"]
    if "notes" in payload:
        updates[Batch.notes] = payload["notes"]
    if "expiration_date" in payload:
        raw = payload["expiration_date"]
        updates[Batch.expiration_date] = (
            _normalize_expiration_date(raw) if isinstance(raw, (str, datetime, date)) else raw
        )
    if not updates:
        return
    _execute_peewee(Batch.update(updates).where(Batch.id == batch_id))


def _execute_peewee(query: object) -> int:
    return cast(_ExecutableQuery, query).execute()


def _model_int_id(model: object) -> int:
    data = cast(Mapping[str, object], getattr(model, "__data__", {}))
    raw_id = data.get("id")
    if not isinstance(raw_id, int):
        raise RuntimeError("Expected integer primary key in local model.")
    return raw_id


def _required_str(raw: object, label: str) -> str:
    text = _optional_str(raw)
    if text is None:
        raise ValueError(f"{label} is required.")
    return text


def _required_positive_int(raw: object, label: str) -> int:
    value = _required_non_negative_int(raw, label)
    if value <= 0:
        raise ValueError(f"{label} must be greater than zero.")
    return value


def _required_non_negative_int(raw: object, label: str) -> int:
    if isinstance(raw, bool):
        raise ValueError(f"{label} must be an integer.")
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise ValueError(f"{label} is required.")
        try:
            value = int(text)
        except ValueError as exc:
            raise ValueError(f"{label} must be an integer.") from exc
    else:
        raise ValueError(f"{label} must be an integer.")
    if value < 0:
        raise ValueError(f"{label} must be non-negative.")
    return value


def _optional_non_negative_int(raw: object, label: str) -> int | None:
    if raw in (None, ""):
        return None
    return _required_non_negative_int(raw, label)


def _required_local_location_id(raw: object, label: str) -> int:
    location_id = _required_positive_int(raw, label)
    if location_id != LOCAL_LOCATION_ID:
        raise ValueError(f"{label} must be {LOCAL_LOCATION_ID} in local plan.")
    return location_id


def _optional_str(raw: object) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        return text or None
    text = str(raw).strip()
    return text or None


def _optional_attributes(raw: object) -> dict[str, object]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValueError("attributes must be an object.")
    return {str(key): value for key, value in raw.items()}


def _create_identifiers_for_product(
    supply_id: int,
    identifiers: object,
    *,
    now: datetime,
) -> None:
    if identifiers is None:
        return
    if not isinstance(identifiers, list):
        raise ValueError("identifiers must be a list.")
    for entry in identifiers:
        if not isinstance(entry, Mapping):
            raise ValueError("Invalid identifier payload.")
        kind = _required_str(entry.get("kind"), "identifier.kind")
        value = _required_str(entry.get("value"), "identifier.value")
        SupplyIdentifier.create(  # type: ignore[no-untyped-call]
            supply=supply_id,
            kind=kind,
            value=value,
            created_at=now,
            updated_at=now,
        )


def _generate_local_sku(name: str) -> str:
    base = "".join(ch for ch in name.upper() if ch.isalnum())[:6] or "LOCAL"
    for _ in range(10):
        candidate = f"{base}-{uuid4().hex[:8].upper()}"
        exists = Supply.select().where(Supply.sku == candidate).exists()  # type: ignore[no-untyped-call]
        if not exists:
            return candidate
    return f"{base}-{uuid4().hex[:12].upper()}"


def _datetime_to_iso(raw: object) -> str:
    if isinstance(raw, datetime):
        return raw.isoformat()
    if isinstance(raw, str):
        return raw
    return datetime.now(timezone.utc).isoformat()


def _date_to_iso(raw: object) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    if isinstance(raw, date):
        return raw.isoformat()
    if isinstance(raw, str):
        return raw
    return None


def _product_order_clauses(order_by: str | None) -> list[object]:
    base, desc = _parse_sort(order_by, "name", _PRODUCT_SORT_FIELDS.keys())
    column = _PRODUCT_SORT_FIELDS.get(base, Supply.name)
    primary = column.desc() if desc else column.asc()
    tie = Supply.id.desc() if desc else Supply.id.asc()
    return [primary, tie]


def _inventory_order_clauses(order_by: str | None, today: date) -> list[object]:
    base, desc = _parse_sort(order_by, "name", _INVENTORY_SORT_FIELDS.keys())
    if base in {"expiration", "expiration_date"}:
        return _expiration_order_clauses(desc, today)
    column = _INVENTORY_SORT_FIELDS.get(base, cast(_SortableExpression, Supply.updated_at))
    primary = column.desc() if desc else column.asc()
    tie = Supply.id.desc() if desc else Supply.id.asc()
    return [primary, tie]


def _expiring_order_clauses(order_by: str | None, today: date) -> list[object]:
    base, desc = _parse_sort(order_by, "expiration", _EXPIRING_SORT_FIELDS.keys())
    if base in {"expiration", "expiration_date"}:
        return _expiration_order_clauses(desc, today)
    column = _EXPIRING_SORT_FIELDS.get(base, cast(_SortableExpression, Supply.updated_at))
    primary = column.desc() if desc else column.asc()
    tie = Supply.id.desc() if desc else Supply.id.asc()
    return [primary, tie]


def _parse_sort(order_by: str | None, default: str, valid_keys: Iterable[str]) -> tuple[str, bool]:
    if not order_by:
        return default, False
    desc = order_by.startswith("-")
    base = order_by[1:] if desc else order_by
    if base not in valid_keys and base not in {"expiration", "expiration_date"}:
        return default, False
    return base, desc


def _expiration_order_clauses(desc: bool, today: date) -> list[object]:
    if not desc:
        bucket = Case(
            None,
            (
                (Batch.expiration_date >= today, 0),
                (Batch.expiration_date.is_null(True), 1),
            ),
            2,
        )
        return [bucket, Batch.expiration_date.asc(), Supply.id.asc()]
    bucket = Case(
        None,
        (
            (Batch.expiration_date < today, 0),
            (Batch.expiration_date.is_null(True), 1),
        ),
        2,
    )
    return [bucket, Batch.expiration_date.desc(), Supply.id.desc()]


def _normalize_expiration_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            try:
                return datetime.strptime(value, "%Y-%m-%d").date()
            except ValueError:
                return None
    return None


def _calculate_days_to_expire(
    expiration_date: date | datetime | str | None, today: date | None = None
) -> int | None:
    normalized = _normalize_expiration_date(expiration_date)
    if normalized is None:
        return None
    reference = today or date.today()
    return (normalized - reference).days


def _decode_token(token: str | None) -> int:
    if not token:
        return 0
    try:
        value = int(token)
    except ValueError:
        return 0
    return max(value, 0)


_PRODUCT_SORT_FIELDS = {
    "name": Supply.name,
    "sku": Supply.sku,
    "family_name": SupplyFamily.name,
}

_INVENTORY_SORT_FIELDS: dict[str, _SortableExpression] = {
    "id": Supply.id,
    "name": Supply.name,
    "sku": Supply.sku,
    "family_id": Supply.family,
    "supply_qty": Supply.quantity,
    "supply_unit": Supply.unit,
    "batch_id": Batch.id,
    "batch_code": Batch.batch_code,
    "quantity": InventoryBalance.quantity,
}

_EXPIRING_SORT_FIELDS = _INVENTORY_SORT_FIELDS
