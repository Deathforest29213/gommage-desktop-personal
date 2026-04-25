from threading import RLock
from typing import Callable, Generic, List, TypeVar

T = TypeVar("T")
U = TypeVar("U")


class Store(Generic[T]):
    def __init__(self, initial: T):
        self._state = initial
        self._subs: List[Callable[[T, T], None]] = []
        self._lock = RLock()

    def get(self) -> T:
        with self._lock:
            return self._state

    def set(self, updater: Callable[[T], T] | T) -> T:
        with self._lock:
            prev = self._state
            nxt = updater(prev) if callable(updater) else updater
            if nxt != prev:
                self._state = nxt
                for cb in list(self._subs):
                    try:
                        cb(self._state, prev)
                    except Exception:
                        pass
            return self._state

    def subscribe(self, cb: Callable[[T, T], None]) -> Callable[[], None]:
        with self._lock:
            self._subs.append(cb)

        def unsubscribe() -> None:
            with self._lock:
                try:
                    self._subs.remove(cb)
                except ValueError:
                    pass

        return unsubscribe

    def select(self, selector: Callable[[T], U]) -> Callable[[], U]:
        def getter() -> U:
            with self._lock:
                return selector(self._state)

        return getter
