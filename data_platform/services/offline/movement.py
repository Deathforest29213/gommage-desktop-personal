"""Offline movement handling using the local SQLite database."""

from __future__ import annotations

from collections.abc import Iterable as IterableCollection
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Mapping, TypedDict, cast

from peewee import DoesNotExist, fn

from db import db
from db.generated_models import Batch, InventoryBalance, Movement, MovementLine, Supply


class OfflineMovementError(RuntimeError):
    """Raised when an offline movement cannot be persisted."""


class OfflineMovementLine(TypedDict):
    batch_id: int
    quantity: int


class OfflineMovementResult(TypedDict):
    movement_id: int


@dataclass(slots=True)
class _Adjustment:
    batch: Batch
    delta: int


def create_movement(payload: Mapping[str, object]) -> OfflineMovementResult:
    """Persist a movement locally and update inventory balances."""
    movement_type = _normalize_type(payload.get("movement_type"))
    raw_lines = payload.get("lines")
    if not isinstance(raw_lines, IterableCollection):
        raise OfflineMovementError("Movement requires at least one line.")
    lines = list(raw_lines)
    if not lines:
        raise OfflineMovementError("Movement requires at least one line.")

    reference = _to_optional_str(payload.get("reference"))
    notes = _to_optional_str(payload.get("notes"))

    now = datetime.now(timezone.utc)

    with db.atomic():
        movement = Movement.create(  # type: ignore[no-untyped-call]
            movement_type=movement_type,
            status="posted",
            reference=reference,
            notes=notes,
            posted_at=now,
        )
        adjustments: list[_Adjustment] = []

        for item in lines:
            if not isinstance(item, dict):
                raise OfflineMovementError("Invalid movement line format.")
            batch_id = _require_positive_int(item.get("batch_id"), "batch_id")
            quantity = _require_positive_int(item.get("quantity"), "quantity")

            try:
                batch = Batch.get_by_id(batch_id)  # type: ignore[no-untyped-call]
            except DoesNotExist as exc:  # pragma: no cover - defensive
                raise OfflineMovementError(f"Lote {batch_id} no existe en la base local.") from exc
            if batch.is_deleted:
                raise OfflineMovementError(f"Lote {batch_id} está marcado como eliminado.")

            delta = _movement_delta(movement_type, quantity)
            _apply_inventory_adjustment(batch, delta, now)
            MovementLine.create(  # type: ignore[no-untyped-call]
                movement=movement,
                batch=batch,
                quantity=quantity,
            )
            adjustments.append(_Adjustment(batch=batch, delta=delta))

        _update_supply_totals(adjustments, now)
        _update_batch_statuses(adjustments, now)

    movement_data = cast(Mapping[str, object], movement.__data__)
    movement_id = movement_data.get("id")
    if not isinstance(movement_id, int):
        raise OfflineMovementError("Movement could not be assigned a local identifier.")
    return OfflineMovementResult(movement_id=movement_id)


def _normalize_type(raw: object) -> str:
    if not isinstance(raw, str):
        raise OfflineMovementError("Movimiento requiere 'movement_type'.")
    normalized = raw.strip().lower()
    if normalized not in {"inbound", "outbound", "adjust"}:
        raise OfflineMovementError(f"Tipo de movimiento '{raw}' no soportado en modo local.")
    return normalized


def _require_positive_int(raw: object, label: str) -> int:
    if isinstance(raw, bool) or raw is None:
        raise OfflineMovementError(f"{label} debe ser un entero mayor a cero.")
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        try:
            value = int(raw)
        except ValueError as exc:
            raise OfflineMovementError(f"{label} debe ser un entero mayor a cero.") from exc
    else:
        raise OfflineMovementError(f"{label} debe ser un entero mayor a cero.")
    if value <= 0:
        raise OfflineMovementError(f"{label} debe ser un entero mayor a cero.")
    return value


def _to_optional_str(raw: object) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        return text or None
    return str(raw)


def _movement_delta(movement_type: str, quantity: int) -> int:
    if movement_type == "inbound":
        return quantity
    if movement_type in {"outbound", "adjust"}:
        return -quantity
    raise OfflineMovementError(f"Tipo de movimiento '{movement_type}' no soportado.")


def _apply_inventory_adjustment(batch: Batch, delta: int, now: datetime) -> None:
    try:
        balance = InventoryBalance.get(InventoryBalance.batch == batch.id)  # type: ignore[no-untyped-call]
    except DoesNotExist:
        if delta < 0:
            raise OfflineMovementError(
                f"No hay stock suficiente para el lote {batch.id} en la base local."
            )
        balance = InventoryBalance.create(  # type: ignore[no-untyped-call]
            batch=batch,
            quantity=0,
            reserved_qty=0,
            created_at=now,
            updated_at=now,
        )

    new_quantity = (balance.quantity or 0) + delta
    if new_quantity < 0:
        raise OfflineMovementError(
            f"No hay stock suficiente para el lote {batch.id} en la base local."
        )

    balance.quantity = new_quantity
    balance.updated_at = now
    balance.save()


def _update_supply_totals(adjustments: Iterable[_Adjustment], now: datetime) -> None:
    deltas: dict[int, int] = {}
    for adj in adjustments:
        supply_id = getattr(adj.batch, "supply_id", None)
        if supply_id is None:
            supply_id = adj.batch.supply.id
        deltas[supply_id] = deltas.get(supply_id, 0) + adj.delta

    for supply_id, delta in deltas.items():
        if delta == 0:
            continue
        try:
            supply = Supply.get_by_id(supply_id)  # type: ignore[no-untyped-call]
        except DoesNotExist as exc:  # pragma: no cover - defensive
            raise OfflineMovementError(f"Insumo {supply_id} no existe en la base local.") from exc
        new_quantity = (supply.quantity or 0) + delta
        if new_quantity < 0:
            raise OfflineMovementError(f"No hay stock suficiente para el insumo {supply_id}.")
        supply.quantity = new_quantity
        supply.updated_at = now
        supply.save()


def _update_batch_statuses(adjustments: Iterable[_Adjustment], now: datetime) -> None:
    seen_batch_ids: set[int] = set()
    for adj in adjustments:
        batch_id = cast(int, adj.batch.id)
        if batch_id in seen_batch_ids:
            continue
        seen_batch_ids.add(batch_id)

        total_quantity = (
            InventoryBalance.select(  # type: ignore[no-untyped-call]
                fn.COALESCE(fn.SUM(InventoryBalance.quantity), 0)
            )
            .where(InventoryBalance.batch == batch_id)
            .scalar()
            or 0
        )
        old_status = str(adj.batch.status or "")
        new_status = old_status
        if old_status == "consumed" and total_quantity > 0:
            new_status = "available"
        elif total_quantity == 0 and old_status not in {"blocked", "consumed"}:
            new_status = "consumed"

        if new_status != old_status:
            setattr(adj.batch, "status", new_status)
            setattr(adj.batch, "updated_at", now)
            adj.batch.save()


__all__ = ["create_movement", "OfflineMovementError"]
