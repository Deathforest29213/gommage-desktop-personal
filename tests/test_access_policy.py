from auth.access_policy import (
    TAB_EXPIRING,
    TAB_INVENTORY,
    TAB_PROFILE,
    TAB_REGISTRY,
    TAB_RESIDUES,
    build_access_policy,
)


def test_access_policy_allows_profile_by_default() -> None:
    policy = build_access_policy([])

    assert policy.can_view_tab(TAB_PROFILE)
    assert policy.first_allowed_tab_index() == TAB_PROFILE


def test_access_policy_maps_tabs_and_actions_from_capabilities() -> None:
    policy = build_access_policy(
        [
            "tab:inventory",
            "tab:registry",
            "widget:profile:analytics",
            "action:profile:change_password",
            "action:inventory:movement",
            "action:inventory:batch:write",
        ]
    )

    assert not policy.can_view_tab(TAB_EXPIRING)
    assert not policy.can_view_tab(TAB_RESIDUES)
    assert policy.can_view_tab(TAB_REGISTRY)
    assert policy.can_view_tab(TAB_INVENTORY)
    assert policy.can_view_profile_analytics()
    assert policy.can_change_password()
    assert policy.can_create_inventory_movement()
    assert policy.can_write_inventory_batches()
    assert policy.can_manage_expired_or_residues()


def test_access_policy_requires_both_inventory_caps_for_residue_flow() -> None:
    only_movement = build_access_policy(["action:inventory:movement"])
    only_batch_write = build_access_policy(["action:inventory:batch:write"])

    assert not only_movement.can_manage_expired_or_residues()
    assert not only_batch_write.can_manage_expired_or_residues()
