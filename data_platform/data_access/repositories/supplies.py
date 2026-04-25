"""Supply domain repository helpers."""

from data_platform.data_access.adapters.local.supplies import LocalSupplyAdapter
from data_platform.data_access.adapters.remote.supplies import RemoteSupplyAdapter

__all__ = ["LocalSupplyAdapter", "RemoteSupplyAdapter"]
