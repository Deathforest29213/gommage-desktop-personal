"""Transform movement payloads into GUI data models."""

from __future__ import annotations

from typing import Mapping, cast

from data_platform.types.data_models import MovementResultData


def to_movement_model_from_remote(payload: Mapping[str, object]) -> MovementResultData:
    """Convert remote response into MovementResultData."""
    movement_id = cast(int | str | None, payload.get("movement_id"))
    if movement_id is None:
        movement_ids = cast(list[object] | None, payload.get("movement_ids"))
        if movement_ids:
            movement_id = cast(int | str | None, movement_ids[0])
    if movement_id is None:
        raise ValueError("Remote movement payload is missing 'movement_id'.")
    return MovementResultData(movement_id=int(movement_id))


def to_movement_model_from_offline(payload: Mapping[str, object]) -> MovementResultData:
    """Convert offline response into MovementResultData."""
    movement_id = cast(int | str | None, payload.get("movement_id"))
    if movement_id is None:
        raise ValueError("Offline movement payload is missing 'movement_id'.")
    return MovementResultData(movement_id=int(movement_id))


__all__ = [
    "to_movement_model_from_remote",
    "to_movement_model_from_offline",
]
