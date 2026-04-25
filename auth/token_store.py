import logging
from dataclasses import dataclass
from typing import Dict, Final

logger = logging.getLogger(__name__)


class KeyringNotAvailableError(RuntimeError):
    """Raised when keyring is not available."""


try:
    import keyring
    from keyring.errors import NoKeyringError
except Exception:
    keyring = None
    NoKeyringError = None

_MEMORY_STORE: Dict[str, str] = {}


@dataclass(frozen=True)
class TokenBundle:
    access: str | None = None
    refresh: str | None = None
    token_type: str | None = None


class TokenStore:
    """Persist authentication tokens using the OS keyring backend.

    Includes chunking logic to support large tokens on restrictive backends (e.g., Windows CredMan).
    """

    _SERVICE_NAME: Final[str] = "gommage-desktop"
    _ACCESS_KEY: Final[str] = "access-token"
    _REFRESH_KEY: Final[str] = "refresh-token"
    _TYPE_KEY: Final[str] = "token-type"
    _CHUNK_SIZE: int = 500
    _CHUNK_PREFIX: str = "CHUNKED:"
    _use_memory_store: bool = False

    @classmethod
    def init(cls, use_memory_store: bool = False) -> None:
        cls._use_memory_store = use_memory_store

    @classmethod
    def load(cls) -> TokenBundle:
        if cls._use_memory_store:
            return cls._load_from_memory()
        if keyring is None:
            raise KeyringNotAvailableError("Keyring is not available.")
        try:
            access = cls._get_chunked(cls._ACCESS_KEY)
            refresh = cls._get_chunked(cls._REFRESH_KEY)
            token_type = cls._get_chunked(cls._TYPE_KEY)
            return TokenBundle(access=access, refresh=refresh, token_type=token_type)
        except Exception as e:
            logger.error(f"Failed to load tokens from keyring: {e}")
            if cls._use_memory_store or (NoKeyringError and isinstance(e, NoKeyringError)):
                return cls._load_from_memory()
            raise

    @classmethod
    def save(cls, access: str | None, refresh: str | None, token_type: str | None) -> None:
        if cls._use_memory_store:
            cls._save_to_memory(access, refresh, token_type)
            return

        if keyring is None:
            raise KeyringNotAvailableError("Keyring is not available.")
        try:
            cls._set_or_delete_chunked(cls._ACCESS_KEY, access)
            cls._set_or_delete_chunked(cls._REFRESH_KEY, refresh)
            cls._set_or_delete_chunked(cls._TYPE_KEY, token_type)
        except Exception as e:
            logger.error(f"Failed to save tokens to keyring: {e}")
            if cls._use_memory_store or (NoKeyringError and isinstance(e, NoKeyringError)):
                cls._save_to_memory(access, refresh, token_type)
            else:
                raise

    @classmethod
    def clear(cls) -> None:
        if cls._use_memory_store:
            cls._clear_memory()
            return
        if keyring is None:
            raise KeyringNotAvailableError("Keyring is not available.")
        for key in (cls._ACCESS_KEY, cls._REFRESH_KEY, cls._TYPE_KEY):
            try:
                cls._delete_chunked(key)
            except Exception as e:
                logger.error(f"Failed to delete token from keyring: {e}")

    @classmethod
    def _set_or_delete_chunked(cls, key: str, value: str | None) -> None:
        if value is None:
            cls._delete_chunked(key)
        else:
            cls._save_chunked(key, value)

    @classmethod
    def _save_chunked(cls, key: str, value: str) -> None:
        # First, clear any existing value to avoid stale chunks
        try:
            cls._delete_chunked(key)
        except Exception:
            pass  # Ignore deletion errors during save

        if len(value) <= cls._CHUNK_SIZE:
            keyring.set_password(cls._SERVICE_NAME, key, value)
            return

        chunks = [value[i : i + cls._CHUNK_SIZE] for i in range(0, len(value), cls._CHUNK_SIZE)]
        count = len(chunks)

        # Save manifest
        manifest = f"{cls._CHUNK_PREFIX}{count}"
        keyring.set_password(cls._SERVICE_NAME, key, manifest)

        # Save chunks
        for i, chunk in enumerate(chunks):
            chunk_key = f"{key}|chunk|{i}"
            keyring.set_password(cls._SERVICE_NAME, chunk_key, chunk)

    @classmethod
    def _get_chunked(cls, key: str) -> str | None:
        value = keyring.get_password(cls._SERVICE_NAME, key)
        if value is None:
            return None

        if not value.startswith(cls._CHUNK_PREFIX):
            return value  # type: ignore[no-any-return]

        try:
            count = int(value[len(cls._CHUNK_PREFIX) :])
        except ValueError:
            return value  # type: ignore[no-any-return]  # Fallback if malformed

        parts = []
        for i in range(count):
            chunk_key = f"{key}|chunk|{i}"
            part = keyring.get_password(cls._SERVICE_NAME, chunk_key)
            if part is None:
                # Corrupted or missing chunk
                return None
            parts.append(part)
        return "".join(parts)

    @classmethod
    def _delete_chunked(cls, key: str) -> None:
        value = keyring.get_password(cls._SERVICE_NAME, key)
        # Always try to delete the main key
        try:
            keyring.delete_password(cls._SERVICE_NAME, key)
        except Exception:
            pass  # Might not exist

        if value and value.startswith(cls._CHUNK_PREFIX):
            try:
                count = int(value[len(cls._CHUNK_PREFIX) :])
                for i in range(count):
                    chunk_key = f"{key}|chunk|{i}"
                    try:
                        keyring.delete_password(cls._SERVICE_NAME, chunk_key)
                    except Exception:
                        pass
            except ValueError:
                pass

    # Memory Helpers

    @classmethod
    def _load_from_memory(cls) -> TokenBundle:
        return TokenBundle(
            access=_MEMORY_STORE.get(cls._ACCESS_KEY),
            refresh=_MEMORY_STORE.get(cls._REFRESH_KEY),
            token_type=_MEMORY_STORE.get(cls._TYPE_KEY),
        )

    @classmethod
    def _save_to_memory(
        cls, access: str | None, refresh: str | None, token_type: str | None
    ) -> None:
        cls._memory_set(cls._ACCESS_KEY, access)
        cls._memory_set(cls._REFRESH_KEY, refresh)
        cls._memory_set(cls._TYPE_KEY, token_type)

    @classmethod
    def _clear_memory(cls) -> None:
        cls._memory_clear(cls._ACCESS_KEY)
        cls._memory_clear(cls._REFRESH_KEY)
        cls._memory_clear(cls._TYPE_KEY)

    @staticmethod
    def _memory_set(key: str, value: str | None) -> None:
        if value is None:
            _MEMORY_STORE.pop(key, None)
        else:
            _MEMORY_STORE[key] = value

    @staticmethod
    def _memory_clear(key: str) -> None:
        _MEMORY_STORE.pop(key, None)
