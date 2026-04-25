from typing import Final

from data_platform import UrlBase
from data_platform.hosts import HOSTS

# Auth -----------------------------------------------------------------------

login: Final[UrlBase] = HOSTS.gommage_core.in_(route="/auth/login")
refresh_token: Final[UrlBase] = HOSTS.gommage_core.in_(route="/auth/refresh")
change_password: Final[UrlBase] = HOSTS.gommage_core.in_(route="/auth/password/change")
info_user: Final[UrlBase] = HOSTS.gommage_core.in_(route="/auth/users/me")

# License --------------------------------------------------------------------

license_keys: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/license/keys",
    optional_query_params=["refresh"],
)
license_ready: Final[UrlBase] = HOSTS.gommage_api.in_(route="/license/ready")
activate_license_start: Final[UrlBase] = HOSTS.gommage_api.in_(route="/license/activate/start")
activate_license_finish: Final[UrlBase] = HOSTS.gommage_api.in_(route="/license/activate/finish")
deactivate_license: Final[UrlBase] = HOSTS.gommage_api.in_(route="/license/deactivate")
issue_license_token_start: Final[UrlBase] = HOSTS.gommage_api.in_(route="/license/token/start")
issue_license_token_finish: Final[UrlBase] = HOSTS.gommage_api.in_(route="/license/token/finish")

# Offline migrations ---------------------------------------------------------

migrations: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/migrations",
    optional_query_params=["from", "scope", "dialect"],
)
migrations_manifest: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/migrations/manifest",
    optional_query_params=["scope"],
)

# Platform -------------------------------------------------------------------

platform_register_business_admin: Final[UrlBase] = HOSTS.gommage_core.in_(
    route="/platform/register/org-admin"
)
platform_create_license: Final[UrlBase] = HOSTS.gommage_core.in_(route="/platform/licenses")

# Supply ---------------------------------------------------------------------

list_families: Final[UrlBase] = HOSTS.gommage_api.in_(route="/supply/families")
seed_families: Final[UrlBase] = HOSTS.gommage_api.in_(route="/supply/families/seed")
create_product: Final[UrlBase] = HOSTS.gommage_api.in_(route="/supply/product")
get_product: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/product/{supply_id}",
    path_params=["supply_id"],
)
update_product: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/product/{supply_id}",
    path_params=["supply_id"],
)
delete_product: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/product/{supply_id}",
    path_params=["supply_id"],
)
list_products: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/product/list",
    optional_query_params=["page", "page_size", "search", "order_by"],
)
add_identifier: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/product/{supply_id}/identifiers",
    path_params=["supply_id"],
)
create_location: Final[UrlBase] = HOSTS.gommage_api.in_(route="/supply/locations")
list_locations: Final[UrlBase] = HOSTS.gommage_api.in_(route="/supply/locations")
create_lot: Final[UrlBase] = HOSTS.gommage_api.in_(route="/supply/batches")
update_lot: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/batches/{batch_id}",
    path_params=["batch_id"],
)
list_inventory: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/inventory",
    optional_query_params=[
        "location_id",
        "include_zero",
        "family_id",
        "page",
        "page_size",
        "order_by",
        "search",
        "alert_filter",
    ],
)
resolve_inventory: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/inventory/resolve",
    optional_query_params=[
        "reference",
        "movement_type",
        "location_id",
        "include_zero",
        "limit",
    ],
)
list_residues: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/residues",
    optional_query_params=[
        "location_id",
        "include_zero",
        "page",
        "page_size",
        "order_by",
        "search",
    ],
)
list_expiring: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/expiring",
    optional_query_params=[
        "include_expired",
        "location_id",
        "page",
        "page_size",
        "order_by",
        "search",
        "status_key",
    ],
)
create_movement: Final[UrlBase] = HOSTS.gommage_api.in_(route="/supply/movements")
create_dispatch: Final[UrlBase] = HOSTS.gommage_api.in_(route="/supply/dispatches")
get_dispatch: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/dispatches/{dispatch_id}",
    path_params=["dispatch_id"],
)
confirm_dispatch: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/supply/dispatches/{dispatch_id}/confirm",
    path_params=["dispatch_id"],
)
inventory_analytics_summary: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/inventory/analytics/summary",
    optional_query_params=["location_id", "family_id", "expiring_weeks"],
)
inventory_analytics_startup_kpis: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/inventory/analytics/startup-kpis",
    optional_query_params=["location_id", "family_id", "expiring_weeks"],
)
inventory_analytics_stockout_risk: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/inventory/analytics/stockout-risk",
    optional_query_params=["location_id", "family_id", "days"],
)
list_notifications: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/notifications",
    optional_query_params=["status", "limit", "offset"],
)
notification_unread_count: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/notifications/unread-count"
)
mark_notification_read: Final[UrlBase] = HOSTS.gommage_api.in_(
    route="/notifications/{notification_id}/read",
    path_params=["notification_id"],
)
mark_all_notifications_read: Final[UrlBase] = HOSTS.gommage_api.in_(route="/notifications/read-all")

__all__ = [
    # Auth
    "login",
    "refresh_token",
    "change_password",
    "info_user",
    # License
    "license_keys",
    "license_ready",
    "activate_license_start",
    "activate_license_finish",
    "deactivate_license",
    "issue_license_token_start",
    "issue_license_token_finish",
    # Offline migrations
    "migrations",
    "migrations_manifest",
    # Platform
    "platform_register_business_admin",
    "platform_create_license",
    # Supply
    "list_families",
    "seed_families",
    "create_product",
    "get_product",
    "update_product",
    "delete_product",
    "list_products",
    "add_identifier",
    "create_location",
    "list_locations",
    "create_lot",
    "update_lot",
    "list_inventory",
    "resolve_inventory",
    "list_residues",
    "list_expiring",
    "create_movement",
    "create_dispatch",
    "get_dispatch",
    "confirm_dispatch",
    "inventory_analytics_summary",
    "inventory_analytics_startup_kpis",
    "inventory_analytics_stockout_risk",
    "list_notifications",
    "notification_unread_count",
    "mark_notification_read",
    "mark_all_notifications_read",
]
