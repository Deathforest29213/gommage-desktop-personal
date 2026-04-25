from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple, Type, cast

from pydantic import ValidationError, field_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from config_constants import KEYRING_KEYS, SERVICE_NAME


class ENVS:
    PRODUCTION = "production"
    DEV = "dev"


class Settings(BaseSettings):
    ENVIRONMENT: str = ENVS.DEV
    GOMMAGE_API_URL: str = "https://api.gommage.com"
    GOMMAGE_CORE_URL: str = "https://core.gommage.com"
    WS_HUB_URL: Optional[str] = "https://ws.xiramed.com"
    UPDATES_CHANNEL: str = "stable"
    UPDATES_ROLLOUT_SECRET: Optional[str] = None
    UPDATES_HTTP_TIMEOUT: int = 10
    UPDATES_PUBLIC_KEY_B64: Optional[str] = None
    UPDATES_MANIFEST_PUBLIC_KEY_B64: Optional[str] = None
    UPDATES_UPDATER_PATH: Optional[str] = None

    model_config = SettingsConfigDict(
        env_prefix="",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: Type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> Tuple[PydanticBaseSettingsSource, ...]:
        class KeyringSettingsSource(PydanticBaseSettingsSource):
            model_config = SettingsConfigDict(
                env_prefix="",
                env_file=".env",
                env_file_encoding="utf-8",
                extra="ignore",
            )

            def __call__(self) -> dict[str, str]:
                try:
                    import keyring
                except Exception:
                    return {}

                payload: dict[str, str] = {}
                for key in KEYRING_KEYS:
                    try:
                        value = keyring.get_password(SERVICE_NAME, key)
                    except Exception:
                        value = None
                    if value:
                        payload[key] = value
                return payload

            def get_field_value(
                self, field: FieldInfo, field_name: str
            ) -> tuple[str | None, str, bool]:
                try:
                    import keyring
                except Exception:
                    return None, "", False
                if field_name not in KEYRING_KEYS:
                    return None, "", False
                try:
                    value = keyring.get_password(SERVICE_NAME, field_name)
                except Exception:
                    value = None
                if value:
                    return value, field_name, True
                return None, "", False

        return (
            init_settings,
            env_settings,
            dotenv_settings,
            KeyringSettingsSource(settings_cls),
            file_secret_settings,
        )

    @field_validator("GOMMAGE_API_URL", "GOMMAGE_CORE_URL", mode="after")
    @classmethod
    def _normalize_api_url(cls, value: str) -> str:
        url = value.strip()
        if not url:
            raise ValueError("GOMMAGE_API_URL cannot be empty.")

        url = url.rstrip("/")
        lowered = url.lower()

        is_local = any(
            host in lowered
            for host in ("localhost", "127.0.0.1", "0.0.0.0", "192.168.", "172.16.", "10.")
        )

        if lowered.startswith("http://") and not is_local:
            url = "https://" + url[7:]
        elif not lowered.startswith(("http://", "https://")):
            url = "https://" + url

        return url

    @field_validator("WS_HUB_URL", mode="after")
    @classmethod
    def _normalize_ws_hub_url(cls, value: str | None) -> str | None:
        if value is None:
            return None

        url = value.strip()
        if not url:
            return None

        url = url.rstrip("/")
        lowered = url.lower()

        is_local = any(
            host in lowered
            for host in ("localhost", "127.0.0.1", "0.0.0.0", "192.168.", "172.16.", "10.")
        )

        if lowered.startswith("http://") and not is_local:
            url = "https://" + url[7:]
        elif not lowered.startswith(("http://", "https://")):
            url = "https://" + url

        return url


_BOOTSTRAP_ATTEMPTED = False
_BOOTSTRAP_LAST_REFRESH_KEY = "BOOTSTRAP_LAST_REFRESH"
_BOOTSTRAP_REFRESH_HOURS = int(os.environ.get("GOMMAGE_BOOTSTRAP_REFRESH_HOURS", "24"))
_BOOTSTRAP_TIMEOUT = float(os.environ.get("GOMMAGE_BOOTSTRAP_TIMEOUT", "8"))


def _keyring_get(key: str) -> str | None:
    try:
        import keyring
    except Exception:
        return None
    try:
        return cast(Optional[str], keyring.get_password(SERVICE_NAME, key))
    except Exception:
        return None


def _keyring_set(key: str, value: str) -> None:
    try:
        import keyring
    except Exception:
        return
    try:
        keyring.set_password(SERVICE_NAME, key, value)
    except Exception:
        return


def _parse_bootstrap_timestamp(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _is_timeout_error(exc: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, TimeoutError):
            return True
        current = current.__cause__ or current.__context__
    lowered = str(exc).lower()
    return "timed out" in lowered or "timeout" in lowered


def _should_refresh_bootstrap() -> bool:
    if os.environ.get("GOMMAGE_BOOTSTRAP_REFRESH") == "1":
        return True
    last = _parse_bootstrap_timestamp(_keyring_get(_BOOTSTRAP_LAST_REFRESH_KEY))
    if last is None:
        return True
    now = datetime.now(timezone.utc)
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return now - last >= timedelta(hours=_BOOTSTRAP_REFRESH_HOURS)


def _maybe_bootstrap(*, force: bool = False) -> None:
    global _BOOTSTRAP_ATTEMPTED
    if _BOOTSTRAP_ATTEMPTED and not force:
        return
    if not force and not _should_refresh_bootstrap():
        return
    _BOOTSTRAP_ATTEMPTED = True
    try:
        from bootstrap import bootstrap_config
    except Exception as exc:  # pragma: no cover - bootstrap unavailable
        logging.warning("Bootstrap import failed: %s", exc)
        return

    try:
        bootstrap_config(timeout=_BOOTSTRAP_TIMEOUT)
        _keyring_set(_BOOTSTRAP_LAST_REFRESH_KEY, datetime.now(timezone.utc).isoformat())
    except Exception as exc:  # pragma: no cover - runtime bootstrap failure
        if _is_timeout_error(exc):
            logging.info("Bootstrap run timed out: %s", exc)
        else:
            logging.warning("Bootstrap run failed: %s", exc)


def _load_settings() -> Settings:
    _maybe_bootstrap()
    try:
        return Settings()
    except ValidationError:
        _maybe_bootstrap(force=True)
        return Settings()


settings = _load_settings()
