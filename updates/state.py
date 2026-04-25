from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

from utils import get_datadir, init_files


@dataclass(slots=True)
class UpdateState:
    etag: str | None = None
    last_version: str | None = None
    last_checked_at: str | None = None
    pending_version: str | None = None
    pending_channel: str | None = None
    pending_package: str | None = None
    pending_created_at: str | None = None
    status: str | None = None
    last_error: str | None = None


STATE_FILENAME = "update_state.json"


def _state_path() -> Path:
    return get_datadir() / STATE_FILENAME


def _optional_str(value: object | None) -> str | None:
    return str(value) if isinstance(value, str) else None


def load_update_state() -> UpdateState:
    path = _state_path()
    if not path.exists():
        return UpdateState()
    try:
        raw_payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return UpdateState()
    if not isinstance(raw_payload, dict):
        return UpdateState()
    payload = cast(dict[str, object], raw_payload)
    return UpdateState(
        etag=_optional_str(payload.get("etag")),
        last_version=_optional_str(payload.get("last_version")),
        last_checked_at=_optional_str(payload.get("last_checked_at")),
        pending_version=_optional_str(payload.get("pending_version")),
        pending_channel=_optional_str(payload.get("pending_channel")),
        pending_package=_optional_str(payload.get("pending_package")),
        pending_created_at=_optional_str(payload.get("pending_created_at")),
        status=_optional_str(payload.get("status")),
        last_error=_optional_str(payload.get("last_error")),
    )


def save_update_state(state: UpdateState) -> None:
    init_files()
    path = _state_path()
    payload = asdict(state)
    try:
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        # Best-effort; ignore persistence errors to avoid breaking startup.
        return


def touch_last_checked(state: UpdateState, version: str | None) -> UpdateState:
    state.last_checked_at = datetime.now(timezone.utc).isoformat()
    state.last_version = version or state.last_version
    return state


def set_pending_update(
    state: UpdateState,
    *,
    channel: str,
    version: str,
    package_path: Path,
) -> UpdateState:
    state.pending_channel = channel
    state.pending_version = version
    state.pending_package = str(package_path)
    state.pending_created_at = datetime.now(timezone.utc).isoformat()
    state.status = "ready"
    state.last_error = None
    save_update_state(state)
    return state


def clear_pending_update(state: UpdateState) -> UpdateState:
    state.pending_channel = None
    state.pending_version = None
    state.pending_package = None
    state.pending_created_at = None
    state.status = None
    state.last_error = None
    save_update_state(state)
    return state


def mark_installing(state: UpdateState) -> UpdateState:
    state.status = "installing"
    save_update_state(state)
    return state


def mark_failed(state: UpdateState, message: str | None = None) -> UpdateState:
    state.status = "failed"
    state.last_error = message
    save_update_state(state)
    return state


def mark_applied(state: UpdateState) -> UpdateState:
    state.status = "applied"
    state.last_error = None
    save_update_state(state)
    return state


__all__ = [
    "UpdateState",
    "load_update_state",
    "save_update_state",
    "touch_last_checked",
    "set_pending_update",
    "clear_pending_update",
    "mark_installing",
    "mark_failed",
    "mark_applied",
]
