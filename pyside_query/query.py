import asyncio
from collections.abc import Callable
from time import perf_counter
from typing import Generic, TypeVar, cast

from PySide6.QtCore import QObject, QTimer, Signal

from perf import (
    client_request as perf_client_request,
)
from perf import (
    mark as perf_mark,
)
from perf import (
    new_client_request_id,
)
from pyside_query.etags import reset_etag_key_id, set_etag_key_id
from pyside_query.query_client import Key, QueryClient
from pyside_query.query_client.data_models import Fetcher
from pyside_query.query_client.refetch_policy import RefetchPolicy
from pyside_query.query_client.utils import QueryOptions
from utils import QtSignal

D = TypeVar("D")


class Query(Generic[D], QObject):
    updated = cast(QtSignal, Signal(object))
    failed = cast(QtSignal, Signal(object))
    loading_changed = cast(QtSignal, Signal(bool))

    def __init__(
        self,
        key: Key | str,
        fetcher: Fetcher[D],
        *,
        stale_time: float = 45.0,
        background: bool = True,
        refetch_interval_ms: int | None = None,
        retry: int = 2,
        retry_delay: float = 1.0,
        parent: QObject | None = None,
        _autostart: bool = True,
        emit_failed_on_query_client_failed: bool = True,
    ) -> None:
        super().__init__(parent)
        self.key = key  # keep original (Key or str)
        self._fetcher: object = fetcher
        self._options = QueryOptions(
            stale_time=stale_time,
            background=background,
            refetch_interval_ms=refetch_interval_ms,
            retry=retry,
            retry_delay=retry_delay,
        )

        self._data: object | None = None
        self.error: BaseException | None = None
        self.is_loading: bool = False
        self.last_perf_request_id: str | None = None

        self._query_client: QueryClient[object] = RefetchPolicy.instance().query_client
        self._key_id, _ = self._query_client.normalize_key(self.key)
        self._query_client.updated.connect(self._on_query_client_updated)
        self._query_client.failed.connect(self._on_query_client_failed)
        self.emit_failed_on_query_client_failed = emit_failed_on_query_client_failed

        if _autostart:
            QTimer.singleShot(0, lambda: asyncio.create_task(self._ensure()))

    @property
    def key_id(self) -> str:
        return self._key_id

    @property
    def data(self) -> D | None:
        return cast(D | None, self._data)

    def _set_data_object(self, value: object) -> None:
        self._data = value

    def dispose(self) -> None:
        try:
            import sip

            if sip.isdeleted(self):
                return
        except ImportError:
            pass

        try:
            self._query_client.updated.disconnect(self._on_query_client_updated)
        except Exception:
            pass
        try:
            self._query_client.failed.disconnect(self._on_query_client_failed)
        except Exception:
            pass
        self.deleteLater()

    def _is_deleted(self) -> bool:
        try:
            import sip

            return bool(sip.isdeleted(self))
        except Exception:
            return False

    def _safe_emit(self, signal: QtSignal, *args: object) -> None:
        if self._is_deleted():
            return
        try:
            signal.emit(*args)
        except RuntimeError:
            # Signal source can be deleted between checks; ignore.
            return

    async def _ensure(self) -> None:
        await self._run_fetch(**self._options)

    async def ensure(self) -> None:
        await self._ensure()

    async def refetch(self) -> None:
        started = perf_counter()
        request_id = new_client_request_id("qry")
        self.last_perf_request_id = request_id
        self._set_loading(True)
        with perf_client_request(request_id):
            try:
                data = await self._query_client.revalidate(self.key)
                self._set_data_object(data)
                self.error = None
                self.updated.emit(data)
                perf_mark(
                    "desktop.query.refetch",
                    (perf_counter() - started) * 1000.0,
                    key=self._key_id,
                    result="success",
                    request_id=request_id,
                )
            except BaseException as err:
                self.error = err
                self.failed.emit(err)
                perf_mark(
                    "desktop.query.refetch",
                    (perf_counter() - started) * 1000.0,
                    key=self._key_id,
                    result="error",
                    request_id=request_id,
                    error=type(err).__name__,
                )
            finally:
                self._set_loading(False)

    def invalidate(self, *, refetch: bool = True) -> None:
        self._query_client.invalidate(self.key, refetch=refetch)

    def set_data(self, updater: Callable[[object | None], object]) -> None:
        self._query_client.set_data(
            self.key,
            cast(Callable[[object], object], lambda old: updater(old)),
        )

    async def _run_fetch(
        self,
        *,
        stale_time: float,
        background: bool,
        refetch_interval_ms: int | None,
        retry: int,
        retry_delay: float,
    ) -> None:
        if self._is_deleted():
            return
        started = perf_counter()
        request_id = new_client_request_id("qry")
        self.last_perf_request_id = request_id
        self._set_loading(True)
        tok = set_etag_key_id(self._key_id)
        try:
            with perf_client_request(request_id):
                data = await self._query_client.fetch(
                    self.key,
                    cast(Fetcher[object], self._fetcher),
                    stale_time=stale_time,
                    background=background,
                    refetch_interval_ms=refetch_interval_ms,
                    retry=retry,
                    retry_delay=retry_delay,
                )
            if self._is_deleted():
                return
            self._data = data
            self.error = None
            self._safe_emit(self.updated, data)
            perf_mark(
                "desktop.query.fetch",
                (perf_counter() - started) * 1000.0,
                key=self._key_id,
                result="success",
                request_id=request_id,
            )
        except BaseException as err:
            if self._is_deleted():
                return
            self.error = err
            self._safe_emit(self.failed, err)
            perf_mark(
                "desktop.query.fetch",
                (perf_counter() - started) * 1000.0,
                key=self._key_id,
                result="error",
                request_id=request_id,
                error=type(err).__name__,
            )
        finally:
            reset_etag_key_id(tok)
            self._set_loading(False)

    def _set_loading(self, val: bool) -> None:
        if self._is_deleted():
            return
        if self.is_loading != val:
            self.is_loading = val
            self._safe_emit(self.loading_changed, val)

    def _on_query_client_updated(self, kid: str, data: object) -> None:
        if self._is_deleted():
            return
        if kid != self._key_id:
            return
        self._set_data_object(data)
        self.error = None
        self._safe_emit(self.updated, data)

    def _on_query_client_failed(self, kid: str, err: object) -> None:
        if self._is_deleted():
            return
        if kid != self._key_id:
            return
        self.error = err if isinstance(err, BaseException) else RuntimeError(repr(err))
        if self.emit_failed_on_query_client_failed:
            self._safe_emit(self.failed, self.error)


def use_query(
    key: Key | str,
    fetcher: Fetcher[D],
    *,
    stale_time: float = 45.0,
    background: bool = True,
    refetch_interval_ms: int | None = None,
    retry: int = 2,
    retry_delay: float = 1.0,
    parent: QObject | None = None,
) -> Query[D]:
    return Query(
        key,
        fetcher,
        stale_time=stale_time,
        background=background,
        refetch_interval_ms=refetch_interval_ms,
        retry=retry,
        retry_delay=retry_delay,
        parent=parent,
    )
