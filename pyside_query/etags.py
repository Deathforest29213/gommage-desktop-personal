from contextvars import ContextVar, Token
from threading import Lock

_current_key_id: ContextVar[str | None] = ContextVar("pysideq.etag.key_id", default=None)


def set_etag_key_id(key_id: str | None) -> Token[str | None]:
    return _current_key_id.set(key_id)


def reset_etag_key_id(token: Token[str | None]) -> None:
    _current_key_id.reset(token)


def current_etag_key_id() -> str | None:
    return _current_key_id.get()


class ETagStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._etags: dict[str, str] = {}

    def get(self, key_id: str) -> str | None:
        with self._lock:
            return self._etags.get(key_id)

    def set(self, key_id: str, etag: str) -> None:
        with self._lock:
            self._etags[key_id] = etag

    def clear(self, key_id: str) -> None:
        with self._lock:
            self._etags.pop(key_id, None)


etag_store = ETagStore()
