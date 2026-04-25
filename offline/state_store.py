from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

from utils import get_datadir, init_files

_STATE_FILENAME = "offline_state.json"
_USER_VERSION_PRAGMA = "PRAGMA user_version"


def _state_file() -> Path:
    return get_datadir() / _STATE_FILENAME


def _load_payload() -> dict[str, object]:
    path = _state_file()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)
            if isinstance(raw, dict):
                return {str(k): v for k, v in raw.items()}
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_payload(payload: Mapping[str, object]) -> None:
    init_files()
    path = _state_file()
    try:
        with path.open("w", encoding="utf-8") as fh:
            json.dump(dict(payload), fh, ensure_ascii=True, indent=2)
    except OSError:
        pass


def _to_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _to_str(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _to_dt(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        canonical = value.replace("Z", "+00:00")
        return datetime.fromisoformat(canonical).astimezone(timezone.utc)
    except ValueError:
        return None


@dataclass(frozen=True)
class OfflineState:
    manifest_etag: str | None = None
    manifest_signature: str | None = None
    schema_version: int | None = None
    generated_at: datetime | None = None
    last_synced_at: datetime | None = None


def _initial_state() -> OfflineState:
    payload = _load_payload()
    return OfflineState(
        manifest_etag=_to_str(payload.get("manifest_etag")),
        manifest_signature=_to_str(payload.get("manifest_signature")),
        schema_version=_to_int(payload.get("schema_version")),
        generated_at=_to_dt(payload.get("generated_at")),
        last_synced_at=_to_dt(payload.get("last_synced_at")),
    )


class OfflineStateStore:
    _state: OfflineState = _initial_state()

    @classmethod
    def _commit(cls, updater: Callable[[OfflineState], OfflineState]) -> OfflineState:
        new_state = updater(cls._state)
        cls._state = new_state
        _save_payload(
            {
                "manifest_etag": new_state.manifest_etag,
                "manifest_signature": new_state.manifest_signature,
                "schema_version": new_state.schema_version,
                "generated_at": (
                    new_state.generated_at.isoformat() if new_state.generated_at else None
                ),
                "last_synced_at": (
                    new_state.last_synced_at.isoformat() if new_state.last_synced_at else None
                ),
            }
        )
        return new_state

    @classmethod
    def get_state(cls) -> OfflineState:
        return cls._state

    @classmethod
    def update_manifest(
        cls,
        *,
        etag: str | None,
        signature: str | None,
        schema_version: int | None,
        generated_at: datetime | None,
    ) -> OfflineState:
        return cls._commit(
            lambda state: replace(
                state,
                manifest_etag=etag or state.manifest_etag,
                manifest_signature=signature or state.manifest_signature,
                schema_version=schema_version
                if schema_version is not None
                else state.schema_version,
                generated_at=generated_at or state.generated_at,
                last_synced_at=datetime.now(timezone.utc),
            )
        )

    @classmethod
    def clear(cls) -> OfflineState:
        cls._state = _initial_state()
        _save_payload(
            {
                "manifest_etag": cls._state.manifest_etag,
                "manifest_signature": cls._state.manifest_signature,
                "schema_version": cls._state.schema_version,
                "generated_at": (
                    cls._state.generated_at.isoformat() if cls._state.generated_at else None
                ),
                "last_synced_at": (
                    cls._state.last_synced_at.isoformat() if cls._state.last_synced_at else None
                ),
            }
        )
        return cls._state


def read_user_version(db_path: Path) -> int | None:
    if not db_path.exists():
        return OfflineStateStore.get_state().schema_version
    try:
        conn = sqlite3.connect(db_path)
        try:
            cursor = conn.execute(_USER_VERSION_PRAGMA)
            row = cursor.fetchone()
            if row is None:
                return OfflineStateStore.get_state().schema_version
            version = row[0]
            if isinstance(version, int) and version > 0:
                return version
        finally:
            conn.close()
    except sqlite3.Error:
        return OfflineStateStore.get_state().schema_version
    return OfflineStateStore.get_state().schema_version


def write_user_version(db_path: Path, version: int) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(f"PRAGMA user_version = {int(version)}")
        conn.commit()
    finally:
        conn.close()


__all__ = ["OfflineState", "OfflineStateStore", "read_user_version", "write_user_version"]
