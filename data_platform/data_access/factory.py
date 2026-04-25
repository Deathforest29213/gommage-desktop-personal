"""Adapter factory for data repositories."""

from __future__ import annotations

from typing import Final

from data_platform.data_access.repositories.base import SupplyRepository
from data_platform.data_access.repositories.supplies import (
    LocalSupplyAdapter,
    RemoteSupplyAdapter,
)
from store.license_store import LicenseStore

_LOCAL_SUPPLY_ADAPTER: Final[LocalSupplyAdapter] = LocalSupplyAdapter()
_REMOTE_SUPPLY_ADAPTER: Final[RemoteSupplyAdapter] = RemoteSupplyAdapter()


def get_supply_repository() -> SupplyRepository:
    """Return the appropriate supply repository based on license mode."""
    if LicenseStore.is_local_license():
        return _LOCAL_SUPPLY_ADAPTER
    return _REMOTE_SUPPLY_ADAPTER
