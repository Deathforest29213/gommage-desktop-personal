import base64
import binascii
import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping

from data_platform.types.license import LicenseActivationResponse, LicenseTokenResponse
from license.secret_store import LicenseSecrets, LicenseSecretStore
from store import Store
from utils import compute_device_fingerprint, get_datadir, init_files

_STATE_FILENAME = "license_state.json"


def _state_file() -> Path:
    return get_datadir() / _STATE_FILENAME


def _dt_to_iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt is not None else None


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _load_state_payload() -> dict[str, object]:
    path = _state_file()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)
            if isinstance(raw, dict):
                return {str(key): value for key, value in raw.items()}
            return {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_state_payload(payload: Mapping[str, object]) -> None:
    init_files()
    path = _state_file()
    try:
        with path.open("w", encoding="utf-8") as fh:
            json.dump(dict(payload), fh, ensure_ascii=True, indent=2)
    except OSError:
        pass


def _get_optional_str(payload: Mapping[str, object], key: str) -> str | None:
    value = payload.get(key)
    return value if isinstance(value, str) else None


def _delete_state_payload() -> None:
    path = _state_file()
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


LOCAL_LICENSE_PLANS: tuple[str, ...] = ("local",)


@dataclass(frozen=True)
class LicenseState:
    license_id: str | None = None
    device_id: str | None = None
    activated_at: datetime | None = None
    revoked_at: datetime | None = None
    token: str | None = None
    token_expires_at: datetime | None = None
    last_token_refreshed_at: datetime | None = None
    license_key_present: bool = False
    plan: str | None = None

    @property
    def is_activated(self) -> bool:
        return bool(
            self.license_id and self.device_id and self.activated_at and self.revoked_at is None
        )

    @property
    def is_local(self) -> bool:
        if not self.plan:
            return False
        normalized = self.plan.lower()
        return any(normalized == candidate for candidate in LOCAL_LICENSE_PLANS)

    def has_valid_token(self, *, buffer_seconds: int = 0) -> bool:
        if not self.token or self.token_expires_at is None:
            return False
        threshold = self.token_expires_at - timedelta(seconds=max(buffer_seconds, 0))
        return datetime.now(timezone.utc) < threshold


def _initial_state() -> LicenseState:
    secrets: LicenseSecrets = LicenseSecretStore.load()
    payload = _load_state_payload()
    return LicenseState(
        license_id=_get_optional_str(payload, "license_id"),
        device_id=compute_device_fingerprint(),
        activated_at=_parse_dt(_get_optional_str(payload, "activated_at")),
        revoked_at=_parse_dt(_get_optional_str(payload, "revoked_at")),
        token=secrets.token,
        token_expires_at=_parse_dt(_get_optional_str(payload, "token_expires_at")),
        last_token_refreshed_at=_parse_dt(_get_optional_str(payload, "last_token_refreshed_at")),
        license_key_present=bool(secrets.license_key),
        plan=_get_optional_str(payload, "plan"),
    )


class LicenseStore:
    license_store = Store(_initial_state())

    @classmethod
    def _persist(cls, state: LicenseState) -> None:
        payload = {
            "license_id": state.license_id,
            "activated_at": _dt_to_iso(state.activated_at),
            "revoked_at": _dt_to_iso(state.revoked_at),
            "token_expires_at": _dt_to_iso(state.token_expires_at),
            "last_token_refreshed_at": _dt_to_iso(state.last_token_refreshed_at),
            "plan": state.plan,
        }
        _save_state_payload(payload)

    @classmethod
    def _set(cls, updater: Callable[[LicenseState], LicenseState]) -> LicenseState:
        new_state = cls.license_store.set(updater)
        cls._persist(new_state)
        return new_state

    @classmethod
    def get_state(cls) -> LicenseState:
        return cls.license_store.get()

    @classmethod
    def get_token(cls) -> str | None:
        return cls.license_store.select(lambda state: state.token)()

    @classmethod
    def clear_token(cls) -> None:
        cls.update_token(token=None, expires_at_epoch=None, refreshed_at=None)

    @classmethod
    def get_license_key(cls) -> str | None:
        return LicenseSecretStore.get_license_key()

    @classmethod
    def get_device_id(cls) -> str | None:
        state = cls.license_store.get()
        if state.device_id:
            return state.device_id

        new_id = compute_device_fingerprint()

        def _update(current: LicenseState) -> LicenseState:
            return replace(current, device_id=new_id)

        updated = cls._set(_update)
        return updated.device_id

    @classmethod
    def set_license_key(cls, license_key: str | None) -> None:
        LicenseSecretStore.set_license_key(license_key)

        def _update(state: LicenseState) -> LicenseState:
            return replace(state, license_key_present=bool(license_key))

        cls._set(_update)

    @classmethod
    def set_activation(
        cls,
        *,
        license_id: str,
        device_id: str,
        activated_at: str,
        revoked_at: str | None,
    ) -> None:
        activated_dt = _parse_dt(activated_at)
        revoked_dt = _parse_dt(revoked_at)
        current_device_id = cls.license_store.get().device_id or compute_device_fingerprint()
        canonical_device_id = current_device_id
        if device_id and device_id != canonical_device_id:
            canonical_device_id = device_id

        def _update(state: LicenseState) -> LicenseState:
            return replace(
                state,
                license_id=license_id,
                device_id=canonical_device_id,
                activated_at=activated_dt,
                revoked_at=revoked_dt,
            )

        cls._set(_update)

    @classmethod
    def apply_activation_response(cls, activation: LicenseActivationResponse) -> None:
        cls.set_activation(
            license_id=activation["license_id"],
            device_id=activation["device_id"],
            activated_at=activation["activated_at"],
            revoked_at=activation.get("revoked_at"),
        )

    @classmethod
    def update_token(
        cls,
        *,
        token: str | None,
        expires_at_epoch: int | None,
        refreshed_at: datetime | None = None,
    ) -> None:
        LicenseSecretStore.set_token(token)
        expires_at_dt = (
            datetime.fromtimestamp(expires_at_epoch, tz=timezone.utc)
            if expires_at_epoch is not None
            else None
        )
        refreshed_dt = (
            refreshed_at.astimezone(timezone.utc)
            if refreshed_at
            else datetime.now(timezone.utc)
            if token
            else None
        )

        def _update(state: LicenseState) -> LicenseState:
            return replace(
                state,
                token=token,
                token_expires_at=expires_at_dt,
                last_token_refreshed_at=refreshed_dt,
            )

        cls._set(_update)

    @classmethod
    def apply_token_response(
        cls, response: LicenseTokenResponse, *, refreshed_at: datetime | None = None
    ) -> None:
        cls.set_plan(_extract_plan_from_token(response["token"]))
        cls.update_token(
            token=response["token"],
            expires_at_epoch=response["expires_at"],
            refreshed_at=refreshed_at,
        )

    @classmethod
    def clear(cls) -> None:
        LicenseSecretStore.clear()
        _delete_state_payload()
        cls._set(lambda _state: _initial_state())

    @classmethod
    def is_local_license(cls) -> bool:
        return cls.license_store.select(lambda state: state.is_local)()

    @classmethod
    def set_plan(cls, plan: str | None) -> None:
        normalized = plan.lower() if plan else None

        def _update(state: LicenseState) -> LicenseState:
            return replace(state, plan=normalized)

        cls._set(_update)


__all__ = ["LicenseStore", "LicenseState", "LOCAL_LICENSE_PLANS"]


def _extract_plan_from_token(token: str) -> str | None:
    try:
        _header, payload_part, _sig = token.split(".", 2)
    except ValueError:
        return None
    padding = "=" * (-len(payload_part) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload_part + padding)
    except (ValueError, binascii.Error):
        return None
    try:
        payload = json.loads(decoded.decode("utf-8"))
    except (ValueError, json.JSONDecodeError):
        return None
    ent = payload.get("ent")
    if isinstance(ent, dict):
        plan = ent.get("plan")
        if isinstance(plan, str):
            return plan
    return None
