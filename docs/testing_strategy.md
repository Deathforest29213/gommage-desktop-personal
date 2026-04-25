# Testing & Migration Strategy (Step 11)

## Current validation (manual)
- **Supply families (read-only path)**: with the app pointing to either remote or local license mode, `use_list_families_query()` now delegates through `get_supply_repository()`. Verify manually by switching license mode and confirming the families dropdown (`Supply` tab) renders the same entries.
- **Product detail**: `use_get_product_query()` follows the same route. Manually fetch a product in both modes (remote + local license) and confirm SKU/manufacturer/identifiers match.

## Upcoming unit tests (not yet implemented)
- **Mapper tests**: feed representative payloads (remote JSON + offline rows) into the supply mappers and ensure the resulting dataclasses are identical. Start with:
  - `to_supply_family_model`
  - `to_supply_product_model_from_remote`
  - `to_supply_product_model_from_offline`
- **Adapter tests**: mock underlying services and assert `LocalSupplyAdapter` / `RemoteSupplyAdapter` return the expected dataclasses and reuse the mappers.

## Upcoming integration tests (not yet implemented)
- Exercise `get_supply_repository()` while toggling `LicenseStore.is_local_license()` to ensure we select the correct adapter and receive consistent payloads.
- Smoke test for the GUI flow (e.g., the supply dropdown) to confirm the query hook continues to function after the repository switch.

## Migration steps for additional domains
- Repeat the offline-service → mapper → repository → adapter → factory → query wiring for inventory, dispatches, etc.
- For pagination-heavy flows (`use_inventory_query`, `use_expiring_query`), expose explicit repository methods so adapters can encapsulate paging logic before returning GUI-ready dataclasses.

_No automated tests were added yet per current instructions; this document captures the plan for when test coverage is approved._
