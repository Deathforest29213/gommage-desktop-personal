import asyncio
import json
from asyncio import Lock
from collections.abc import Awaitable, Callable, Iterable
from time import perf_counter
from typing import Generic, TypeVar, cast

from PySide6.QtCore import QObject, QTimer, Signal

from perf import mark as perf_mark
from pyside_query.query import Query
from pyside_query.query_client import Key, QueryClient
from pyside_query.query_client.refetch_policy import RefetchPolicy
from pyside_query.query_client.utils import QueryOptions
from pyside_query.utils import _to_primitive
from utils import QtSignal

PageParam = TypeVar("PageParam")
DataT = TypeVar("DataT")
ItemT = TypeVar("ItemT")


def _page_key(base_key: Key | str, page_param: PageParam) -> Key | str:
    if isinstance(base_key, Key):
        if page_param is None:
            return base_key.extend("page", "first")
        return base_key.extend("page", {"param": page_param})
    suffix = (
        "first"
        if page_param is None
        else json.dumps(_to_primitive(page_param), sort_keys=True, separators=(",", ":"))
    )
    return f"{base_key}|page:{suffix}"


class InfiniteQuery(Generic[DataT, ItemT, PageParam], QObject):
    updated = cast(QtSignal, Signal(object))
    failed = cast(QtSignal, Signal(object))
    loading_changed = cast(QtSignal, Signal(object))
    fetching_next_changed = cast(QtSignal, Signal(object))

    def __init__(
        self,
        base_key: Key | str,
        fetch_page: Callable[[PageParam], Awaitable[DataT]],
        get_next_page_param: Callable[[DataT, list[DataT]], PageParam | None],
        *,
        initial_page_param: PageParam,
        items_selector: Callable[[DataT], Iterable[ItemT]],
        stale_time: float = 45.0,
        retry: int = 2,
        retry_delay: float = 1.0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.base_key: Key | str = base_key
        self.fetch_page = fetch_page
        self.get_next_page_param = get_next_page_param
        self.items_selector = items_selector
        self.opts = QueryOptions(
            stale_time=stale_time,
            background=True,
            refetch_interval_ms=None,
            retry=retry,
            retry_delay=retry_delay,
        )

        self.queries: list[Query[DataT]] = []
        self.pages: list[DataT | None] = []
        self._page_params: list[PageParam | None] = []
        self.items: list[ItemT] = []
        self.error: BaseException | None = None
        self.is_loading: bool = False
        self.is_fetching_next_page: bool = False
        self.has_next_page: bool | None = None
        self.last_perf_request_id: str | None = None
        self._fetch_lock: Lock = Lock()

        self._append_page(initial_page_param)
        QTimer.singleShot(0, lambda: asyncio.create_task(self._ensure_first()))

    async def fetch_next_page(self) -> None:
        started = perf_counter()
        async with self._fetch_lock:
            if self.is_fetching_next_page or self.has_next_page is False:
                perf_mark(
                    "desktop.infinite_query.fetch_next_page",
                    (perf_counter() - started) * 1000.0,
                    base_key=self.base_key,
                    result="skipped",
                    has_next_page=self.has_next_page,
                )
                return
            self._set_fetching_next(True)

            last = None
            for page in reversed(self.pages):
                if page is not None:
                    last = page
                    break

            next_param = (
                self.get_next_page_param(last, [page for page in self.pages if page is not None])
                if last is not None
                else None
            )
            if last is None:
                self._set_fetching_next(False)
                perf_mark(
                    "desktop.infinite_query.fetch_next_page",
                    (perf_counter() - started) * 1000.0,
                    base_key=self.base_key,
                    result="missing_last_page",
                )
                return
            if next_param is None:
                self.has_next_page = False
                self._set_fetching_next(False)
                perf_mark(
                    "desktop.infinite_query.fetch_next_page",
                    (perf_counter() - started) * 1000.0,
                    base_key=self.base_key,
                    result="no_next_page",
                )
                return
            if next_param in self._page_params:
                self.has_next_page = False
                self._set_fetching_next(False)
                perf_mark(
                    "desktop.infinite_query.fetch_next_page",
                    (perf_counter() - started) * 1000.0,
                    base_key=self.base_key,
                    result="duplicate_next_param",
                )
                return

            query = self._append_page(next_param)
            try:
                await query.ensure()
                self.last_perf_request_id = getattr(query, "last_perf_request_id", None)
                perf_mark(
                    "desktop.infinite_query.fetch_next_page",
                    (perf_counter() - started) * 1000.0,
                    base_key=self.base_key,
                    result="success",
                    pages=len(self.queries),
                    request_id=self.last_perf_request_id,
                )
            finally:
                self._set_fetching_next(False)

    async def refetch_all(self) -> None:
        started = perf_counter()
        self._set_loading(True)
        try:
            for query in self.queries:
                await query.refetch()
                self.last_perf_request_id = getattr(query, "last_perf_request_id", None)
        finally:
            self._set_loading(False)
            perf_mark(
                "desktop.infinite_query.refetch_all",
                (perf_counter() - started) * 1000.0,
                base_key=self.base_key,
                pages=len(self.queries),
            )

    def reset(self, *, keep_first: bool = True) -> None:
        if keep_first and self.queries:
            self._reconnect_single(0)
            self.pages = [None]
            if self._page_params:
                self._page_params = [self._page_params[0]]
            self.items = []
            self.has_next_page = None
            asyncio.create_task(self.queries[0].ensure())
        else:
            for query in self.queries:
                query.dispose()
            self.queries.clear()
            self.pages.clear()
            self._page_params.clear()
            self.items.clear()
            self.has_next_page = None
            self.updated.emit([])

    def _append_page(self, page_param: PageParam) -> Query[DataT]:
        key = _page_key(self.base_key, page_param)

        def _fetcher() -> Awaitable[DataT]:
            return self.fetch_page(page_param)

        query = Query(
            key,
            _fetcher,
            parent=self,
            _autostart=False,
            **self.opts,
        )
        idx = len(self.queries)
        self.queries.append(query)
        self.pages.append(None)
        self._page_params.append(page_param)

        def _on_update(*, _i: int = idx, _q: Query[DataT] = query) -> None:
            self._on_page_update(_i, _q)

        query.updated.connect(_on_update)
        query.failed.connect(lambda e: self._on_page_failed(e))
        query.loading_changed.connect(lambda b: self._maybe_update_overall_loading())
        return query

    async def _ensure_first(self) -> None:
        started = perf_counter()
        self._set_loading(True)
        try:
            if not self.queries:
                perf_mark(
                    "desktop.infinite_query.ensure_first.skipped",
                    (perf_counter() - started) * 1000.0,
                    base_key=self.base_key,
                    result="missing_first_query",
                )
                return
            first_query = self.queries[0]
            await first_query.ensure()
            self.last_perf_request_id = getattr(first_query, "last_perf_request_id", None)
        finally:
            self._set_loading(False)
            perf_mark(
                "desktop.infinite_query.ensure_first",
                (perf_counter() - started) * 1000.0,
                base_key=self.base_key,
                request_id=self.last_perf_request_id,
            )

    def _on_page_update(self, idx: int, query: Query[DataT]) -> None:
        started = perf_counter()
        self.error = None
        if idx < len(self.pages):
            self.pages[idx] = query.data
        last = None
        for page in reversed(self.pages):
            if page is not None:
                last = page
                break
        if last is not None:
            self.has_next_page = (
                self.get_next_page_param(last, [page for page in self.pages if page is not None])
                is not None
            )

        items: list[ItemT] = []
        for page in self.pages:
            if page is None:
                continue
            try:
                chunk = self.items_selector(page) or []
            except Exception:
                chunk = []
            items.extend(chunk)
        self.items = items
        self.last_perf_request_id = getattr(query, "last_perf_request_id", None)
        self.updated.emit(items)
        perf_mark(
            "desktop.infinite_query.page_update",
            (perf_counter() - started) * 1000.0,
            base_key=self.base_key,
            page_index=idx,
            pages=len(self.pages),
            items=len(items),
            request_id=self.last_perf_request_id,
        )

    def _on_page_failed(self, err: BaseException) -> None:
        self.error = err
        self.failed.emit(err)

    def _maybe_update_overall_loading(self) -> None:
        any_loading = any(getattr(query, "is_loading", False) for query in self.queries)
        self._set_loading(any_loading)

    def _set_loading(self, value: bool) -> None:
        if self.is_loading != value:
            self.is_loading = value
            self.loading_changed.emit(value)

    def _set_fetching_next(self, value: bool) -> None:
        if self.is_fetching_next_page != value:
            self.is_fetching_next_page = value
            self.fetching_next_changed.emit(value)

    def _reconnect_single(self, keep_idx: int) -> None:
        keep = self.queries[keep_idx]
        for idx, query in enumerate(list(self.queries)):
            if idx == keep_idx:
                continue
            query.dispose()
        self.queries = [keep]
        if self._page_params:
            self._page_params = [self._page_params[keep_idx]]

    def invalidate(self, *, refetch: bool = True) -> None:
        query_client = cast(QueryClient[DataT], RefetchPolicy.instance().query_client)
        query_client.invalidate(self.base_key, refetch=refetch, exact=False)

    def dispose(self) -> None:
        try:
            import sip
        except ImportError:
            sip = None

        for query in self.queries:
            try:
                if sip and sip.isdeleted(query):
                    continue
                query.dispose()
            except RuntimeError:
                pass
        self.queries.clear()
        self.pages.clear()
        self._page_params.clear()
        self.items.clear()
        self.has_next_page = None


def use_infinite_query(
    base_key: Key | str,
    fetch_page: Callable[[PageParam], Awaitable[DataT]],
    get_next_page_param: Callable[[DataT, list[DataT]], PageParam | None],
    *,
    initial_page_param: PageParam,
    items_selector: Callable[[DataT], Iterable[ItemT]],
    stale_time: float = 45.0,
    retry: int = 2,
    retry_delay: float = 1.0,
    parent: QObject | None = None,
) -> InfiniteQuery[DataT, ItemT, PageParam]:
    return InfiniteQuery(
        base_key,
        fetch_page,
        get_next_page_param,
        initial_page_param=initial_page_param,
        items_selector=items_selector,
        stale_time=stale_time,
        retry=retry,
        retry_delay=retry_delay,
        parent=parent,
    )
