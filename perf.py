from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Iterator
from uuid import uuid4

_CLIENT_REQUEST_ID: ContextVar[str | None] = ContextVar(
    "desktop_perf_client_request_id",
    default=None,
)


def is_enabled() -> bool:
    return False


def current_client_request_id() -> str | None:
    return _CLIENT_REQUEST_ID.get()


def new_client_request_id(prefix: str | None = None) -> str:
    request_id = uuid4().hex
    if prefix:
        return f"{prefix}-{request_id}"
    return request_id


def set_client_request_id(request_id: str | None) -> Token[str | None]:
    return _CLIENT_REQUEST_ID.set(request_id)


def reset_client_request_id(token: Token[str | None]) -> None:
    _CLIENT_REQUEST_ID.reset(token)


@contextmanager
def client_request(request_id: str | None) -> Iterator[None]:
    token = set_client_request_id(request_id)
    try:
        yield
    finally:
        reset_client_request_id(token)


def mark(label: str, duration_ms: float, **fields: object) -> None:
    return


@contextmanager
def span(label: str, **fields: object) -> Iterator[None]:
    yield
