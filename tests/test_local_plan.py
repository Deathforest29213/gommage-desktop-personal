import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest

from data_platform.data_access.adapters.local.supplies import LocalSupplyAdapter
from data_platform.services.offline import inventory as offline_inventory
from data_platform.services.online import supply as online_supply
from db import db, init_db
from db.generated_models import (
    Batch,
    InventoryBalance,
    Movement,
    MovementLine,
    Supply,
    SupplyFamily,
    SupplyIdentifier,
)


@pytest.fixture()
def local_db(tmp_path: Path) -> Iterator[None]:
    db_path = tmp_path / "local-plan.db"
    init_db(str(db_path))
    db.create_tables(
        [
            SupplyFamily,
            Supply,
            Batch,
            InventoryBalance,
            Movement,
            MovementLine,
            SupplyIdentifier,
        ]
    )
    SupplyFamily.create(
        id="consumables",
        name="Consumibles",
        description="",
        source="local",
        unspsc_code="",
        attribute_schema={},
    )
    yield
    if not db.is_closed():
        db.close()


def test_local_adapter_exposes_single_synthetic_location(local_db: None) -> None:
    adapter = LocalSupplyAdapter()
    locations = asyncio.run(adapter.list_locations())
    assert len(locations) == 1
    assert int(locations[0]["id"]) == 1
    assert locations[0]["name"] == "Bodega local"


def test_local_create_product_lot_and_inventory_page(local_db: None) -> None:
    adapter = LocalSupplyAdapter()
    created = asyncio.run(
        adapter.create_product(
            {
                "name": "Guantes",
                "family_id": "consumables",
                "manufacturer": "ACME",
                "quantity": 5,
                "unit": "caja",
                "critical_qty": 2,
                "attributes": {"size": "M"},
                "identifiers": [{"kind": "EXTERNAL", "value": "GT-001"}],
            }
        )
    )
    assert created["id"] > 0
    assert created["name"] == "Guantes"
    assert created["critical_qty"] == 2
    assert created["identifiers"][0]["value"] == "GT-001"

    lot = asyncio.run(
        adapter.create_lot(
            {
                "supply_id": created["id"],
                "batch_code": "L001",
                "manufacturing_date": "2026-01-01",
                "expiration_date": "2026-12-01",
                "status": "available",
                "notes": "stock inicial",
                "location_id": 1,
                "initial_quantity": 10,
            }
        )
    )
    assert lot["id"] > 0

    page = asyncio.run(
        adapter.list_inventory_page(
            location_id=1,
            include_zero=None,
            family_id=None,
            alert_filter=None,
            order_by=None,
            next_token=None,
            page_size=25,
            search=None,
        )
    )
    assert page.count >= 1
    assert page.results[0].location_id == 1
    assert page.results[0].location_name == "Bodega local"

    empty_page = asyncio.run(
        adapter.list_inventory_page(
            location_id=999,
            include_zero=None,
            family_id=None,
            alert_filter=None,
            order_by=None,
            next_token=None,
            page_size=25,
            search=None,
        )
    )
    assert empty_page.count == 0


def test_local_adapter_does_not_call_online_supply_services(
    local_db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("online supply service should not be called in local adapter")

    monkeypatch.setattr(online_supply, "create_product", _fail)
    adapter = LocalSupplyAdapter()
    created = asyncio.run(
        adapter.create_product(
            {
                "name": "Mascarillas",
                "family_id": "consumables",
                "manufacturer": "ACME",
                "quantity": 2,
                "unit": "caja",
                "attributes": {},
            }
        )
    )
    assert created["name"] == "Mascarillas"


def test_local_inventory_analytics_have_single_location(local_db: None) -> None:
    adapter = LocalSupplyAdapter()
    created = asyncio.run(
        adapter.create_product(
            {
                "name": "Alcohol",
                "family_id": "consumables",
                "manufacturer": "ACME",
                "quantity": 1,
                "unit": "lt",
                "attributes": {},
            }
        )
    )
    asyncio.run(
        adapter.create_lot(
            {
                "supply_id": created["id"],
                "batch_code": "A-01",
                "manufacturing_date": "2026-01-01",
                "expiration_date": "2026-07-01",
                "status": "available",
                "notes": "demo",
                "location_id": 1,
                "initial_quantity": 20,
            }
        )
    )
    summary = offline_inventory.get_inventory_analytics_summary(location_id=1)
    assert summary["by_location"][0]["location_id"] == 1
    assert summary["by_location"][0]["location_name"] == "Bodega local"
    kpis = offline_inventory.get_inventory_analytics_startup_kpis(location_id=1)
    assert (kpis.get("total_items") or 0) >= 1
    assert "stockout_risk_items" in kpis
    assert "expiration_risk_items" in kpis
