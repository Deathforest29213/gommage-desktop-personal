import pytest

from data_platform.services.offline import supply as offline_supply


def test_create_lot_rejects_non_local_location_id() -> None:
    payload = {
        "supply_id": 1,
        "location_id": offline_supply.LOCAL_LOCATION_ID + 1,
        "batch_code": "BATCH-001",
        "manufacturing_date": None,
        "expiration_date": None,
        "status": "available",
        "notes": None,
        "initial_quantity": 1,
    }

    with pytest.raises(ValueError, match="location_id must be"):
        offline_supply.create_lot(payload)
