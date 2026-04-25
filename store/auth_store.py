import base64
import binascii
import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

from auth.token_store import TokenBundle, TokenStore
from store import Store

_DEFAULT_PRODUCT = "xiramed"


@dataclass(frozen=True)
class AuthState:
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str | None = None
    access_expires_at: datetime | None = None
    roles_by_product: dict[str, list[str]] = field(default_factory=dict)
    feature_flags: list[str] = field(default_factory=list)
    ui_capabilities_by_product: dict[str, list[str]] = field(default_factory=dict)
    scopes: dict[str, list[str]] = field(default_factory=dict)

    @property
    def is_authenticated(self) -> bool:
        return bool(self.access_token)


def _decode_jwt_payload(token: str | None) -> dict[str, object] | None:
    if not token:
        return None

    parts = token.split(".")
    if len(parts) != 3:
        return None

    payload_segment = parts[1]
    padding = "=" * (-len(payload_segment) % 4)
    try:
        payload_bytes = base64.urlsafe_b64decode(payload_segment + padding)
        payload_raw = json.loads(payload_bytes.decode("utf-8"))
    except (binascii.Error, json.JSONDecodeError, UnicodeDecodeError):
        return None

    if not isinstance(payload_raw, dict):
        return None
    return payload_raw


def _decode_jwt_expiry(token: str | None) -> datetime | None:
    payload_raw = _decode_jwt_payload(token)
    if payload_raw is None:
        return None
    exp_value = payload_raw.get("exp")
    if isinstance(exp_value, (int, float)):
        try:
            return datetime.fromtimestamp(float(exp_value), tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    return None


def _decode_string_map_list(payload_raw: dict[str, object], key: str) -> dict[str, list[str]]:
    raw_value = payload_raw.get(key)
    if not isinstance(raw_value, dict):
        return {}
    parsed: dict[str, list[str]] = {}
    for product, values in raw_value.items():
        if not isinstance(product, str) or not isinstance(values, list):
            continue
        parsed[product] = [value for value in values if isinstance(value, str)]
    return parsed


def _decode_string_list(payload_raw: dict[str, object], key: str) -> list[str]:
    raw_value = payload_raw.get(key)
    if not isinstance(raw_value, list):
        return []
    return [value for value in raw_value if isinstance(value, str)]


def _initial_state() -> AuthState:
    bundle: TokenBundle = TokenStore.load()
    payload = _decode_jwt_payload(bundle.access) or {}
    return AuthState(
        access_token=bundle.access,
        refresh_token=bundle.refresh,
        token_type=bundle.token_type,
        access_expires_at=_decode_jwt_expiry(bundle.access),
        roles_by_product=_decode_string_map_list(payload, "roles"),
        feature_flags=_decode_string_list(payload, "feature_flags"),
        ui_capabilities_by_product=_decode_string_map_list(payload, "ui_capabilities"),
        scopes=_decode_string_map_list(payload, "scopes"),
    )


class AuthStore:
    _auth_store: Store[AuthState] | None = None

    @classmethod
    def _get_store(cls) -> Store[AuthState]:
        if cls._auth_store is None:
            cls._auth_store = Store(_initial_state())
        return cls._auth_store

    @classmethod
    def set_tokens(
        cls, *, access: str | None, refresh: str | None = None, token_type: str | None = None
    ) -> None:
        payload = _decode_jwt_payload(access) or {}

        def _update(state: AuthState) -> AuthState:
            next_refresh = refresh if refresh is not None else state.refresh_token
            next_type = token_type if token_type is not None else state.token_type
            return replace(
                state,
                access_token=access,
                refresh_token=next_refresh,
                token_type=next_type,
                access_expires_at=_decode_jwt_expiry(access),
                roles_by_product=_decode_string_map_list(payload, "roles"),
                feature_flags=_decode_string_list(payload, "feature_flags"),
                ui_capabilities_by_product=_decode_string_map_list(payload, "ui_capabilities"),
                scopes=_decode_string_map_list(payload, "scopes"),
            )

        new_state = cls._get_store().set(_update)
        TokenStore.save(new_state.access_token, new_state.refresh_token, new_state.token_type)

    @classmethod
    def get_access_token(cls) -> str | None:
        return cls._get_store().select(lambda state: state.access_token)()

    @classmethod
    def get_refresh_token(cls) -> str | None:
        return cls._get_store().select(lambda state: state.refresh_token)()

    @classmethod
    def get_access_expiration(cls) -> datetime | None:
        return cls._get_store().select(lambda state: state.access_expires_at)()

    @classmethod
    def get_state(cls) -> AuthState:
        return cls._get_store().get()

    @classmethod
    def get_roles(cls, *, product: str = _DEFAULT_PRODUCT) -> list[str]:
        return cls._get_store().select(lambda state: state.roles_by_product.get(product, []))()

    @classmethod
    def get_feature_flags(cls) -> list[str]:
        return cls._get_store().select(lambda state: state.feature_flags)()

    @classmethod
    def get_ui_capabilities(cls, *, product: str = _DEFAULT_PRODUCT) -> list[str]:
        return cls._get_store().select(
            lambda state: state.ui_capabilities_by_product.get(product, [])
        )()

    @classmethod
    def has_ui_capability(cls, capability: str, *, product: str = _DEFAULT_PRODUCT) -> bool:
        if not capability:
            return True
        return capability in cls.get_ui_capabilities(product=product)

    @classmethod
    def has_any_ui_capability(
        cls, capabilities: list[str], *, product: str = _DEFAULT_PRODUCT
    ) -> bool:
        if not capabilities:
            return True
        current = set(cls.get_ui_capabilities(product=product))
        return any(capability in current for capability in capabilities)

    @classmethod
    def is_access_token_valid(cls, *, buffer_seconds: int = 0) -> bool:
        state = cls._get_store().get()
        expiry = state.access_expires_at
        if not state.access_token or expiry is None:
            return False
        threshold = expiry - timedelta(seconds=max(buffer_seconds, 0))
        return datetime.now(timezone.utc) < threshold

    @classmethod
    def clear_tokens(cls) -> None:
        cls._get_store().set(AuthState())
        TokenStore.clear()
