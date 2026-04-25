from __future__ import annotations

from asyncio import AbstractEventLoop
from typing import Awaitable, Callable, ParamSpec, TypeVar

from PySide6.QtCore import QCoreApplication

T = TypeVar("T")
P = ParamSpec("P")

def QEventLoop(app: QCoreApplication) -> AbstractEventLoop: ...
def run(awaitable: Awaitable[T]) -> T: ...
def asyncSlot(
    *types: object,
) -> Callable[[Callable[P, Awaitable[object]]], Callable[P, None]]: ...
