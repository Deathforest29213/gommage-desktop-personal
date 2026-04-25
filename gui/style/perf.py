from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Iterator

_CURRENT_CYCLE: ContextVar[int | None] = ContextVar("theme_perf_cycle", default=None)


def is_enabled() -> bool:
    return False


def set_cycle(cycle_id: int) -> Token[int | None]:
    return _CURRENT_CYCLE.set(cycle_id)


def reset_cycle(token: Token[int | None]) -> None:
    _CURRENT_CYCLE.reset(token)


def current_cycle() -> int | None:
    return _CURRENT_CYCLE.get()


def mark(label: str, duration_ms: float, **fields: object) -> None:
    return


@contextmanager
def span(label: str, **fields: object) -> Iterator[None]:
    yield
