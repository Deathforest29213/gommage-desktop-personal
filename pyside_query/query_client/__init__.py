import asyncio
import time
from collections.abc import Callable
from typing import Generic, TypeVar

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from perf import mark as perf_mark
from pyside_query.adapters import NotModified
from pyside_query.query_client.data_models import Fetcher, _Entry
from pyside_query.query_client.keys import _DELIM, Key

KeyLike = str | Key
D = TypeVar("D")


class QueryClient(Generic[D], QObject):
    updated = Signal(str, object)
    failed = Signal(str, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._cache: dict[str, _Entry[D]] = {}
        self._index: dict[str, set[str]] = {}
        self._shutting_down = False

    @staticmethod
    def normalize_key(key: KeyLike) -> tuple[str, tuple[str, ...] | None]:
        if isinstance(key, Key):
            return key.id, key.tokens
        return str(key), None

    def _index_key(self, kid: str, tokens: tuple[str, ...]) -> None:
        for i in range(1, len(tokens) + 1):
            pref = _DELIM.join(tokens[:i])
            self._index.setdefault(pref, set()).add(kid)

    def _entry(self, kid: str, tokens: tuple[str, ...] | None = None) -> _Entry[D]:
        entry = self._cache.get(kid)
        if entry is None:
            entry = _Entry[D]()
            self._cache[kid] = entry
            if tokens is not None:
                self._index_key(kid, tokens)
        return entry

    def get_data(self, key: KeyLike) -> D | None:
        kid, toks = self.normalize_key(key)
        return self._entry(kid, toks).data

    def is_fresh(self, key: KeyLike) -> bool:
        kid, toks = self.normalize_key(key)
        entry = self._entry(kid, toks)
        return (time.monotonic() - entry.updated_at) < entry.stale_time

    def should_revalidate(self, key: KeyLike) -> bool:
        kid, toks = self.normalize_key(key)
        entry = self._entry(kid, toks)
        if entry.fetcher is None:
            return False
        if entry.in_flight is not None:
            return False
        if entry.data is not None and self.is_fresh(kid):
            return False
        return True

    def _setup_timer(self, kid: str, interval_ms: int | None) -> None:
        if self._shutting_down:
            return
        entry = self._entry(kid)
        if entry.timer:
            if interval_ms is None or interval_ms != entry.refetch_interval_ms:
                entry.timer.stop()
                entry.timer.deleteLater()
                entry.timer = None
        if interval_ms and interval_ms > 0 and entry.timer is None:
            timer = QTimer(self)
            timer.setInterval(interval_ms)
            timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
            timer.timeout.connect(lambda k=kid: asyncio.create_task(self.revalidate(k)))
            timer.start()
            entry.timer = timer
            entry.refetch_interval_ms = interval_ms

    async def fetch(
        self,
        key: KeyLike,
        fetcher: Fetcher[D],
        *,
        stale_time: float = 30.0,
        background: bool = True,
        refetch_interval_ms: int | None = None,
        retry: int = 2,
        retry_delay: float = 1.0,
    ) -> D | None:
        started = time.perf_counter()
        kid, toks = self.normalize_key(key)
        entry = self._entry(kid, toks)
        if self._shutting_down:
            return entry.data
        entry.stale_time = stale_time
        entry.fetcher = fetcher
        entry.retry = retry
        entry.retry_delay = retry_delay
        self._setup_timer(kid, refetch_interval_ms)

        if entry.data is not None and self.is_fresh(kid):
            perf_mark(
                "desktop.query_client.fetch",
                (time.perf_counter() - started) * 1000.0,
                key=kid,
                result="fresh_cache",
                background=background,
            )
            return entry.data

        if entry.in_flight:
            if background and entry.data is not None:
                perf_mark(
                    "desktop.query_client.fetch",
                    (time.perf_counter() - started) * 1000.0,
                    key=kid,
                    result="in_flight_cached",
                    background=background,
                )
                return entry.data
            await entry.in_flight
            if entry.error:
                perf_mark(
                    "desktop.query_client.fetch",
                    (time.perf_counter() - started) * 1000.0,
                    key=kid,
                    result="in_flight_error",
                    background=background,
                )
                raise entry.error
            perf_mark(
                "desktop.query_client.fetch",
                (time.perf_counter() - started) * 1000.0,
                key=kid,
                result="in_flight_wait",
                background=background,
            )
            return entry.data

        async def _run_fetch() -> None:
            attempt = 0
            while True:
                try:
                    fetch_started = time.perf_counter()
                    data = await fetcher()
                    entry.data = data
                    entry.error = None
                    entry.updated_at = time.monotonic()
                    self.updated.emit(kid, data)
                    perf_mark(
                        "desktop.query_client.fetcher",
                        (time.perf_counter() - fetch_started) * 1000.0,
                        key=kid,
                        attempt=attempt + 1,
                        result="success",
                    )
                    return
                except NotModified:
                    entry.error = None
                    entry.updated_at = time.monotonic()
                    self.updated.emit(kid, entry.data)
                    perf_mark(
                        "desktop.query_client.fetcher",
                        (time.perf_counter() - fetch_started) * 1000.0,
                        key=kid,
                        attempt=attempt + 1,
                        result="not_modified",
                    )
                    return
                except BaseException as exc:
                    entry.error = exc
                    self.failed.emit(kid, exc)
                    perf_mark(
                        "desktop.query_client.fetcher",
                        (time.perf_counter() - fetch_started) * 1000.0,
                        key=kid,
                        attempt=attempt + 1,
                        result="error",
                        error=type(exc).__name__,
                    )
                    if isinstance(exc, asyncio.CancelledError) or self._shutting_down:
                        return
                    if attempt >= retry:
                        return
                    attempt += 1
                    await asyncio.sleep(min(entry.retry_delay * (2 ** (attempt - 1)), 30.0))

        entry.in_flight = asyncio.create_task(_run_fetch())

        if background and entry.data is not None:
            entry.in_flight.add_done_callback(lambda _t: setattr(entry, "in_flight", None))
            perf_mark(
                "desktop.query_client.fetch",
                (time.perf_counter() - started) * 1000.0,
                key=kid,
                result="background_cached",
                background=background,
            )
            return entry.data

        try:
            await entry.in_flight
            if entry.error:
                raise entry.error
            perf_mark(
                "desktop.query_client.fetch",
                (time.perf_counter() - started) * 1000.0,
                key=kid,
                result="success",
                background=background,
            )
            return entry.data
        finally:
            entry.in_flight = None

    async def revalidate(self, key: KeyLike) -> D | None:
        started = time.perf_counter()
        kid, toks = self.normalize_key(key)
        entry = self._entry(kid, toks)
        if self._shutting_down:
            return entry.data
        if not entry.fetcher:
            perf_mark(
                "desktop.query_client.revalidate",
                (time.perf_counter() - started) * 1000.0,
                key=kid,
                result="missing_fetcher",
            )
            return entry.data
        try:
            data = await self.fetch(
                kid,  # pass the same id
                entry.fetcher,
                stale_time=entry.stale_time,
                background=False,
                refetch_interval_ms=entry.refetch_interval_ms,
                retry=entry.retry,
                retry_delay=entry.retry_delay,
            )
            perf_mark(
                "desktop.query_client.revalidate",
                (time.perf_counter() - started) * 1000.0,
                key=kid,
                result="success",
            )
            return data
        except BaseException:
            perf_mark(
                "desktop.query_client.revalidate",
                (time.perf_counter() - started) * 1000.0,
                key=kid,
                result="error",
            )
            return None

    @staticmethod
    def _is_master_key(key: KeyLike) -> bool:
        if isinstance(key, Key):
            return getattr(key, "is_master", False)
        return isinstance(key, str) and key == "*"

    def invalidate(self, key: KeyLike, *, refetch: bool = False, exact: bool = False) -> None:
        if self._shutting_down:
            return
        started = time.perf_counter()
        if self._is_master_key(key):
            targets = list(self._cache.keys())
        else:
            kid, toks = self.normalize_key(key)
            if exact or toks is None:
                targets = [kid] if kid in self._cache else []
            else:
                pref = _DELIM.join(toks)
                targets = list(self._index.get(pref, []))

        for tid in targets:
            entry = self._cache.get(tid)
            if not entry:
                continue
            entry.updated_at = 0.0
            if refetch and entry.fetcher:
                asyncio.create_task(self.revalidate(tid))
        perf_mark(
            "desktop.query_client.invalidate",
            (time.perf_counter() - started) * 1000.0,
            key=key,
            exact=exact,
            refetch=refetch,
            targets=len(targets),
        )

    def shutdown(self) -> None:
        self._shutting_down = True
        for entry in self._cache.values():
            timer = entry.timer
            if timer is not None:
                try:
                    timer.stop()
                    timer.deleteLater()
                except Exception:
                    pass
                entry.timer = None
            entry.fetcher = None
            in_flight = entry.in_flight
            if in_flight is not None and not in_flight.done():
                in_flight.cancel()

    def set_data(self, key: KeyLike, updater: Callable[[D | None], D | None]) -> None:
        kid, toks = self.normalize_key(key)
        entry = self._entry(kid, toks)
        entry.data = updater(entry.data)
        entry.updated_at = time.monotonic()
        self.updated.emit(kid, entry.data)
