from dataclasses import dataclass
from typing import Dict, Final

try:
    import keyring
except Exception:  # pragma: no cover - keyring puede no estar disponible
    keyring = None

_MEMORY_STORE: Dict[str, str] = {}


@dataclass(frozen=True)
class LicenseSecrets:
    license_key: str | None = None
    token: str | None = None


class LicenseSecretStore:
    """Persiste los secretos de licencias usando el backend del sistema."""

    _SERVICE_NAME: Final[str] = "gommage-desktop-license"
    _LICENSE_KEY_ENTRY: Final[str] = "license-key"
    _TOKEN_ENTRY: Final[str] = "license-token"

    @classmethod
    def load(cls) -> LicenseSecrets:
        if keyring is None:
            return LicenseSecrets(
                license_key=_MEMORY_STORE.get(cls._LICENSE_KEY_ENTRY),
                token=_MEMORY_STORE.get(cls._TOKEN_ENTRY),
            )
        try:
            license_key = keyring.get_password(cls._SERVICE_NAME, cls._LICENSE_KEY_ENTRY)
            token = keyring.get_password(cls._SERVICE_NAME, cls._TOKEN_ENTRY)
            return LicenseSecrets(license_key=license_key, token=token)
        except Exception:
            return LicenseSecrets(
                license_key=_MEMORY_STORE.get(cls._LICENSE_KEY_ENTRY),
                token=_MEMORY_STORE.get(cls._TOKEN_ENTRY),
            )

    @classmethod
    def get_license_key(cls) -> str | None:
        return cls.load().license_key

    @classmethod
    def get_token(cls) -> str | None:
        return cls.load().token

    @classmethod
    def set_license_key(cls, value: str | None) -> None:
        cls._set_or_delete(cls._LICENSE_KEY_ENTRY, value)

    @classmethod
    def set_token(cls, value: str | None) -> None:
        cls._set_or_delete(cls._TOKEN_ENTRY, value)

    @classmethod
    def clear(cls) -> None:
        cls.set_license_key(None)
        cls.set_token(None)

    @classmethod
    def _set_or_delete(cls, key: str, value: str | None) -> None:
        if keyring is None:
            cls._memory_set(key, value)
            return
        try:
            if value is None:
                keyring.delete_password(cls._SERVICE_NAME, key)
            else:
                keyring.set_password(cls._SERVICE_NAME, key, value)
        except Exception:
            cls._memory_set(key, value)

    @staticmethod
    def _memory_set(key: str, value: str | None) -> None:
        if value is None:
            _MEMORY_STORE.pop(key, None)
        else:
            _MEMORY_STORE[key] = value


__all__ = ["LicenseSecretStore", "LicenseSecrets"]
