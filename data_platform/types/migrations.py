from typing import TypedDict


class MigrationEntry(TypedDict):
    version: int
    revision: str
    down_revision: str | None
    sql: str


class MigrationsPayload(TypedDict, total=False):
    scope: str
    dialect: str
    schema_version: int
    generated_at: str
    migrations: list[MigrationEntry]


class ManifestPayload(TypedDict, total=False):
    scope: str
    schema_version: int
    min_app_version: str
    generated_at: str
    tables: dict[str, list[str]]


class MigrationsResponse(TypedDict):
    payload: MigrationsPayload
    signature: str


class ManifestResponse(TypedDict):
    payload: ManifestPayload
    signature: str
