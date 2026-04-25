from typing import cast

from data_platform import endpoints
from data_platform.services import auth_session
from data_platform.types.migrations import ManifestResponse, MigrationsResponse
from pyside_query.adapters import requests_async_adapter

DEFAULT_SCOPE = "offline-core"
DEFAULT_DIALECT = "sqlite"

MigrationsFetchResult = tuple[MigrationsResponse | None, str | None]
ManifestFetchResult = tuple[ManifestResponse | None, str | None]


def _normalize_etag(value: str | None) -> str | None:
    return value.strip() if isinstance(value, str) else None


@requests_async_adapter()
def fetch_migrations(
    *,
    from_version: int,
    scope: str = DEFAULT_SCOPE,
    dialect: str = DEFAULT_DIALECT,
) -> MigrationsFetchResult:
    params = {
        "from": str(from_version),
        "scope": scope,
        "dialect": dialect,
    }
    response = auth_session.get(endpoints.migrations.get_url(params))
    etag = _normalize_etag(response.headers.get("ETag"))
    if response.status_code == 304:
        return None, etag
    response.raise_for_status()
    data = cast(MigrationsResponse, response.json())
    return data, etag


@requests_async_adapter()
def fetch_manifest(*, scope: str = DEFAULT_SCOPE) -> ManifestFetchResult:
    params = {"scope": scope}
    response = auth_session.get(endpoints.migrations_manifest.get_url(params))
    etag = _normalize_etag(response.headers.get("ETag"))
    if response.status_code == 304:
        return None, etag
    response.raise_for_status()
    data = cast(ManifestResponse, response.json())
    return data, etag


__all__ = [
    "DEFAULT_SCOPE",
    "DEFAULT_DIALECT",
    "fetch_migrations",
    "fetch_manifest",
]
