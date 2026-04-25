from typing import Literal, TypeVar

import qasync
from PySide6.QtCore import QObject

from pyside_query.query import Query
from pyside_query.query_client import Key
from pyside_query.query_client.data_models import Fetcher

Strategy = Literal["network-only", "cache-first", "cache-and-network"]
D = TypeVar("D")


class LazyQuery(Query[D]):
    def __init__(
        self,
        key: Key | str,
        fetcher: Fetcher[D],
        *,
        stale_time: float = 45.0,
        retry: int = 2,
        retry_delay: float = 1.0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(
            key,
            fetcher,
            stale_time=stale_time,
            background=True,
            refetch_interval_ms=None,
            retry=retry,
            retry_delay=retry_delay,
            parent=parent,
            _autostart=False,
            emit_failed_on_query_client_failed=False,
        )
        self.disable_focus_refetch = True

    async def execute(self, *, strategy: Strategy = "network-only") -> None:
        if strategy == "cache-first":
            if self._query_client.get_data(self.key) is not None and self._query_client.is_fresh(
                self.key
            ):
                self._set_data_object(self._query_client.get_data(self.key))
                self.error = None
                self.updated.emit()
                return

        if strategy == "cache-and-network":
            if (cached := self._query_client.get_data(self.key)) is not None:
                self._set_data_object(cached)
                self.error = None
                self.updated.emit()
            await self._run_fetch(
                stale_time=self._options["stale_time"],
                background=True,
                refetch_interval_ms=None,
                retry=self._options["retry"],
                retry_delay=self._options["retry_delay"],
            )
            return

        await self._run_fetch(
            stale_time=self._options["stale_time"],
            background=False,
            refetch_interval_ms=None,
            retry=self._options["retry"],
            retry_delay=self._options["retry_delay"],
        )

    @qasync.asyncSlot()
    async def fire(self) -> None:
        await self.execute(strategy="network-only")


def use_lazy_query(
    key: Key | str,
    fetcher: Fetcher[D],
    *,
    stale_time: float = 45.0,
    retry: int = 2,
    retry_delay: float = 1.0,
    parent: QObject | None = None,
) -> LazyQuery[D]:
    return LazyQuery(
        key,
        fetcher,
        stale_time=stale_time,
        retry=retry,
        retry_delay=retry_delay,
        parent=parent,
    )
