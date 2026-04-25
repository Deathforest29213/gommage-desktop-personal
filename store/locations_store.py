from __future__ import annotations

from typing import Sequence

from data_platform.types.supply import SupplyLocation


class LocationsStore:
    _locations: list[SupplyLocation] = []
    _waste_by_location: dict[int, int] = {}
    _location_index: dict[int, SupplyLocation] = {}

    @classmethod
    def set_locations(cls, locations: Sequence[SupplyLocation]) -> None:
        cls._locations = list(locations)
        cls._location_index = {}
        for location in cls._locations:
            try:
                loc_id = int(location["id"])
            except (KeyError, TypeError, ValueError):
                continue
            cls._location_index[loc_id] = location
        cls._waste_by_location = {}
        for location in cls._locations:
            try:
                loc_id = int(location["id"])
            except (KeyError, TypeError, ValueError):
                continue
            waste_id = location.get("waste_location_id")
            if waste_id is None:
                continue
            try:
                cls._waste_by_location[loc_id] = int(waste_id)
            except (TypeError, ValueError):
                continue

    @classmethod
    def get_locations(cls) -> list[SupplyLocation]:
        return list(cls._locations)

    @classmethod
    def get_waste_location_id(cls, location_id: int | None) -> int | None:
        if location_id is None:
            return None
        return cls._waste_by_location.get(int(location_id))

    @classmethod
    def get_location(cls, location_id: int | None) -> SupplyLocation | None:
        if location_id is None:
            return None
        return cls._location_index.get(int(location_id))


__all__ = ["LocationsStore"]
