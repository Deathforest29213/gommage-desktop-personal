from asyncio import Task
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from PySide6.QtCore import QTimer

T = TypeVar("T")
T_co = TypeVar("T_co", covariant=True)


class Fetcher(Protocol[T_co]):
    def __call__(self) -> Awaitable[T_co]: ...


@dataclass
class _Entry(Generic[T]):
    data: T | None = None
    error: None | BaseException = None
    updated_at: float = 0.0
    stale_time: float = 30.0
    fetcher: Fetcher[T] | None = None
    in_flight: None | Task[None] = None
    timer: None | QTimer = None
    refetch_interval_ms: None | int = None
    retry: int = 2
    retry_delay: float = 1
