from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from store.auth_store import AuthStore

DEFAULT_PRODUCT = "xiramed"

TAB_PROFILE = 0
TAB_EXPIRING = 1
TAB_RESIDUES = 2
TAB_REGISTRY = 3
TAB_INVENTORY = 4

TAB_CAPABILITIES: dict[int, str | None] = {
    TAB_PROFILE: None,
    TAB_EXPIRING: "tab:expiring",
    TAB_RESIDUES: "tab:residues",
    TAB_REGISTRY: "tab:registry",
    TAB_INVENTORY: "tab:inventory",
}


@dataclass(frozen=True)
class AccessPolicy:
    capabilities: frozenset[str]

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    def can_view_tab(self, index: int) -> bool:
        capability = TAB_CAPABILITIES.get(index)
        if capability is None:
            return True
        return self.has(capability)

    def first_allowed_tab_index(self) -> int:
        for index in (
            TAB_PROFILE,
            TAB_EXPIRING,
            TAB_RESIDUES,
            TAB_REGISTRY,
            TAB_INVENTORY,
        ):
            if self.can_view_tab(index):
                return index
        return TAB_PROFILE

    def can_view_profile_analytics(self) -> bool:
        return self.has("widget:profile:analytics")

    def can_change_password(self) -> bool:
        return self.has("action:profile:change_password")

    def can_write_registry(self) -> bool:
        return self.has("action:registry:write")

    def can_create_inventory_movement(self) -> bool:
        return self.has("action:inventory:movement")

    def can_write_inventory_batches(self) -> bool:
        return self.has("action:inventory:batch:write")

    def can_manage_expired_or_residues(self) -> bool:
        return self.can_create_inventory_movement() and self.can_write_inventory_batches()


def build_access_policy(capabilities: Iterable[str]) -> AccessPolicy:
    return AccessPolicy(frozenset(cap for cap in capabilities if isinstance(cap, str) and cap))


def current_access_policy(*, product: str = DEFAULT_PRODUCT) -> AccessPolicy:
    return build_access_policy(AuthStore.get_ui_capabilities(product=product))
