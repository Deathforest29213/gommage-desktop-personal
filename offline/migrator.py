from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Sequence, cast

from packaging.version import InvalidVersion, Version

from app_version import get_app_version
from data_platform.services.online.migrations import (
    DEFAULT_DIALECT,
    DEFAULT_SCOPE,
    fetch_manifest,
    fetch_migrations,
)
from data_platform.types.migrations import ManifestPayload, MigrationsResponse
from db import db as sqlite_db
from offline.state_store import OfflineStateStore, read_user_version, write_user_version
from offline.verification import (
    OPS_SIGNING_KID,
    OfflineChecksumMismatch,
    OfflineMetadataMismatch,
    OfflineSignatureError,
    VerificationResult,
    verify_signed_payload,
)
from pyside_query.etags import reset_etag_key_id, set_etag_key_id

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str], None]


class OfflineMigrationError(RuntimeError):
    """Raised when the offline migration workflow cannot complete."""


@dataclass(frozen=True)
class MigrationStats:
    applied_versions: Sequence[int]
    previous_version: int
    current_version: int
    schema_version: int
    manifest_etag: str | None
    manifest_generated_at: datetime | None


async def sync_offline_artifacts(
    *,
    scope: str = DEFAULT_SCOPE,
    dialect: str = DEFAULT_DIALECT,
    expected_kid: str | None = OPS_SIGNING_KID,
    progress: ProgressCallback | None = None,
) -> MigrationStats | None:
    report = _progress_reporter(progress)
    db_path = Path(str(sqlite_db.database))

    manifest_token = set_etag_key_id(_manifest_etag_key(scope))
    try:
        manifest_resp, manifest_etag = await fetch_manifest(scope=scope)
    finally:
        reset_etag_key_id(manifest_token)

    if manifest_resp is None:
        report("Manifest unchanged; offline artifacts already up to date.")
        return None

    manifest_payload: ManifestPayload = manifest_resp["payload"]
    manifest_signature = manifest_resp["signature"]
    schema_version = _require_int(manifest_payload.get("schema_version"), "schema_version")
    _verify_manifest(
        manifest_payload,
        manifest_signature,
        scope=scope,
        schema_version=schema_version,
        expected_kid=expected_kid,
    )
    report("Manifest signature verified.")
    _ensure_manifest_supported(manifest_payload)
    generated_at = _parse_iso_datetime(manifest_payload.get("generated_at"))

    local_version = read_user_version(db_path) or 0
    report(f"Current schema version: {local_version}; manifest target: {schema_version}.")

    if local_version >= schema_version:
        report("Local schema already up to date; no migrations required.")
        OfflineStateStore.update_manifest(
            etag=manifest_etag,
            signature=manifest_signature,
            schema_version=schema_version,
            generated_at=generated_at,
        )
        return MigrationStats(
            applied_versions=(),
            previous_version=local_version,
            current_version=local_version,
            schema_version=schema_version,
            manifest_etag=manifest_etag,
            manifest_generated_at=generated_at,
        )

    from_version = local_version + 1
    migrations_token = set_etag_key_id(_migrations_etag_key(scope))
    try:
        migrations_resp, _ = await fetch_migrations(
            from_version=from_version,
            scope=scope,
            dialect=dialect,
        )
    finally:
        reset_etag_key_id(migrations_token)

    if migrations_resp is None:
        raise OfflineMigrationError(
            "Server reported no new migrations despite manifest schema version advancing."
        )

    report(f"Retrieved migrations starting at version {from_version}.")
    migrations = _verify_migrations(migrations_resp, scope, schema_version, expected_kid)
    report(f"Verified migrations signature ({len(migrations)} statements).")
    _validate_sequence(migrations, expected_start=from_version, expected_end=schema_version)

    applied_versions: list[int] = []
    current_version: int | None = None
    try:
        with sqlite_db.atomic():
            for entry in migrations:
                version = _require_int(entry.get("version"), "version")
                sql = entry.get("sql")
                if not isinstance(sql, str) or not sql.strip():
                    raise OfflineMigrationError(f"Migration {version} is missing SQL content.")
                report(f"Applying offline migration v{version}...")
                current_version = version
                conn = sqlite_db.connection()
                conn.executescript(sql)
                applied_versions.append(version)
    except Exception as exc:
        failed_version = current_version or from_version
        raise OfflineMigrationError(f"Failed applying migration v{failed_version}: {exc}") from exc

    write_user_version(db_path, schema_version)
    OfflineStateStore.update_manifest(
        etag=manifest_etag,
        signature=manifest_signature,
        schema_version=schema_version,
        generated_at=generated_at,
    )
    report(
        f"Offline migrations applied successfully. Database schema version is now {schema_version}."
    )
    return MigrationStats(
        applied_versions=tuple(applied_versions),
        previous_version=local_version,
        current_version=schema_version,
        schema_version=schema_version,
        manifest_etag=manifest_etag,
        manifest_generated_at=generated_at,
    )


def _progress_reporter(callback: ProgressCallback | None) -> ProgressCallback:
    def _report(message: str) -> None:
        if callback is not None:
            try:
                callback(message)
            except Exception:  # pragma: no cover - defensive
                logger.debug("Progress callback failed", exc_info=True)
        else:
            logger.info(message)

    return _report


def _manifest_etag_key(scope: str) -> str:
    return f"offline:manifest:{scope}"


def _migrations_etag_key(scope: str) -> str:
    return f"offline:migrations:{scope}"


def _verify_manifest(
    manifest_payload: ManifestPayload,
    signature: str,
    *,
    scope: str,
    schema_version: int,
    expected_kid: str | None,
) -> VerificationResult:
    try:
        return verify_signed_payload(
            manifest_payload,
            signature,
            expected_kind="offline_manifest",
            expected_scope=scope,
            expected_schema_version=schema_version,
            expected_kid=expected_kid,
        )
    except (OfflineSignatureError, OfflineMetadataMismatch, OfflineChecksumMismatch) as exc:
        raise OfflineMigrationError(f"Manifest signature verification failed: {exc}") from exc


def _verify_migrations(
    response: MigrationsResponse,
    scope: str,
    schema_version: int,
    expected_kid: str | None,
) -> list[dict[str, object]]:
    payload = response["payload"]
    signature = response["signature"]
    try:
        verify_signed_payload(
            payload,
            signature,
            expected_kind="offline_migrations",
            expected_scope=scope,
            expected_schema_version=schema_version,
            expected_kid=expected_kid,
        )
    except (OfflineSignatureError, OfflineMetadataMismatch, OfflineChecksumMismatch) as exc:
        raise OfflineMigrationError(f"Migrations signature verification failed: {exc}") from exc

    migrations = payload.get("migrations", [])
    if not isinstance(migrations, list):
        raise OfflineMigrationError("Invalid migrations payload: 'migrations' must be a list.")
    return cast(list[dict[str, object]], migrations)


def _validate_sequence(
    migrations: Iterable[dict[str, object]],
    *,
    expected_start: int,
    expected_end: int,
) -> None:
    expected_version = expected_start
    last_version = expected_start - 1
    for migration in migrations:
        version = _require_int(migration.get("version"), "version")
        if version != expected_version:
            raise OfflineMigrationError(
                f"Unexpected migration version {version}, expected {expected_version}."
            )
        expected_version += 1
        last_version = version

    if last_version < expected_start - 1:
        raise OfflineMigrationError("Server returned no migrations to apply.")
    if last_version != expected_end:
        raise OfflineMigrationError(
            f"Final migration version {last_version} does not match manifest schema_version {expected_end}."
        )


def _ensure_manifest_supported(manifest_payload: ManifestPayload) -> None:
    required_raw = manifest_payload.get("min_app_version")
    if not isinstance(required_raw, str) or not required_raw.strip():
        return

    current_raw = get_app_version()
    try:
        required_version = Version(required_raw)
    except InvalidVersion:
        raise OfflineMigrationError(
            f"Manifest declares an invalid min_app_version '{required_raw}'."
        ) from None

    try:
        current_version = Version(current_raw)
    except InvalidVersion:
        raise OfflineMigrationError(
            f"Desktop client has an invalid version string '{current_raw}'."
        ) from None

    if current_version < required_version:
        raise OfflineMigrationError(
            "Manifest requires desktop version "
            f"{required_version} or newer (current build: {current_version})."
        )


def _require_int(value: object, label: str) -> int:
    if isinstance(value, bool):
        raise OfflineMigrationError(f"Invalid {label}: boolean values not allowed.")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            pass
    raise OfflineMigrationError(f"Invalid {label}: expected integer, got {value!r}.")


def _parse_iso_datetime(raw: object) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        canonical = raw.replace("Z", "+00:00")
        return datetime.fromisoformat(canonical).astimezone(timezone.utc)
    except ValueError:
        return None


__all__ = ["sync_offline_artifacts", "MigrationStats", "OfflineMigrationError"]
