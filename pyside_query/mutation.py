import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable, Iterable, Sequence
from time import perf_counter
from typing import Generic, TypeVar, cast

from PySide6.QtCore import QObject, Signal

from perf import (
    client_request as perf_client_request,
)
from perf import (
    mark as perf_mark,
)
from perf import (
    new_client_request_id,
)
from pyside_query.etags import etag_store, reset_etag_key_id, set_etag_key_id
from pyside_query.idempotency import reset_idempotency, set_idempotency
from pyside_query.query_client import Key, QueryClient
from pyside_query.query_client.refetch_policy import RefetchPolicy
from pyside_query.utils import (
    Slot_typed,
    _to_primitive,
)
from utils import QtSignal

V = TypeVar("V")
D = TypeVar("D")

MutateFn = Callable[[V], Awaitable[D]]
KeyLike = Key | str
KeyProvider = Callable[[V], Iterable[KeyLike] | Sequence[KeyLike] | KeyLike | None]
OptimisticFn = Callable[[V], Iterable[tuple[KeyLike, Callable[[D | None], D]]]]
IdemOpt = bool | str | Callable[[V], str]


def _stable_json(data: V) -> str:
    return json.dumps(_to_primitive(data), sort_keys=True, separators=(",", ":"))


def _default_idem_key(name: str, variables: V) -> str:
    h = hashlib.sha256()
    h.update(name.encode("utf-8"))
    h.update(b"|")
    h.update(_stable_json(variables).encode("utf-8"))
    return h.hexdigest()


class Mutation(Generic[D, V], QObject):
    succeeded = cast(QtSignal, Signal(object))
    failed = cast(QtSignal, Signal(object))
    settled = cast(QtSignal, Signal(object))
    pending_changed = cast(QtSignal, Signal(object))

    def __init__(
        self,
        mutate_fn: MutateFn[V, D],
        *,
        optimistic: OptimisticFn[V, D] | None = None,
        invalidate: KeyProvider[V] | None = None,
        etag_from: KeyProvider[V] | None = None,
        refetch: KeyProvider[V] | None = None,
        retry: int = 0,
        retry_delay: float = 1.0,
        idempotency: IdemOpt[V] = True,
        idempotency_header: str = "Idempotency-Key",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._function = mutate_fn
        self._optimistic = optimistic
        self._invalidate = invalidate or refetch
        self._etag_from = etag_from
        self._retry = max(0, int(retry))
        self._retry_delay = float(retry_delay)
        self._idem_opt: IdemOpt[V] = idempotency
        self._idem_header = idempotency_header

        self.data: D | None = None
        self.error: BaseException | None = None
        self.is_pending: bool = False

        self._query_client: QueryClient[D | None] = RefetchPolicy.instance().query_client

    async def mutate(self, variables: V) -> D | None:
        started = perf_counter()
        request_id = new_client_request_id("mut")
        self._set_pending(True)
        rollback_funcs: list[Callable[[], None]] = []

        if self._optimistic:
            try:
                for key, updater in self._optimistic(variables) or []:
                    prev = self._query_client.get_data(key)
                    self._query_client.set_data(key, updater)

                    def make_rollback(k: KeyLike, snap: D | None) -> Callable[[], None]:
                        def _rollback() -> None:
                            self._query_client.set_data(k, lambda _old: snap)

                        return _rollback

                    rollback_funcs.append(make_rollback(key, prev))
            except Exception as err:
                self._set_pending(False)
                self.error = err
                self.failed.emit(err)
                self.settled.emit(True)
                return None

        tok_etag = None
        if self._etag_from is not None:
            kid = self._pick_etag_kid(self._etag_from, variables)
            if kid:
                tok_etag = set_etag_key_id(kid)

        idem_key = None
        if self._idem_opt:
            if isinstance(self._idem_opt, str):
                idem_key = self._idem_opt
            elif callable(self._idem_opt):
                idem_key = self._idem_opt(variables)
            else:
                name = getattr(self._function, "__name__", "mutate")
                idem_key = _default_idem_key(name, variables)

        tok_key = tok_hdr = None
        idem_key = None
        if self._idem_opt:
            if isinstance(self._idem_opt, str):
                idem_key = self._idem_opt
            elif callable(self._idem_opt):
                idem_key = self._idem_opt(variables)
            else:
                name = getattr(self._function, "__name__", "mutate")
                idem_key = _default_idem_key(name, variables)

        tok_key = tok_hdr = None
        if idem_key:
            tok_key, tok_hdr = set_idempotency(idem_key, self._idem_header)

        try:
            with perf_client_request(request_id):
                result = await self._run_with_retries(variables)
                self.data = result
                self.error = None
                self.succeeded.emit(result)

                invalidate_started = perf_counter()
                invalidated = 0
                if self._invalidate:
                    keys = self._keys_from(self._invalidate, variables)
                    for k in keys:
                        self._query_client.invalidate(k, refetch=True)
                        invalidated += 1
                perf_mark(
                    "desktop.mutation.invalidate",
                    (perf_counter() - invalidate_started) * 1000.0,
                    mutation=getattr(self._function, "__name__", "mutate"),
                    keys=invalidated,
                    request_id=request_id,
                )

                perf_mark(
                    "desktop.mutation.total",
                    (perf_counter() - started) * 1000.0,
                    mutation=getattr(self._function, "__name__", "mutate"),
                    result="success",
                    request_id=request_id,
                )
                return result

        except BaseException as err:
            self.error = err
            for roll_back in reversed(rollback_funcs):
                try:
                    roll_back()
                except Exception:
                    pass
            self.failed.emit(err)
            perf_mark(
                "desktop.mutation.total",
                (perf_counter() - started) * 1000.0,
                mutation=getattr(self._function, "__name__", "mutate"),
                result="error",
                request_id=request_id,
                error=type(err).__name__,
            )
            return None

        finally:
            if tok_key is not None and tok_hdr is not None:
                reset_idempotency(tok_key, tok_hdr)
            if tok_etag is not None:
                reset_etag_key_id(tok_etag)
            self._set_pending(False)
            self.settled.emit(True)

    @Slot_typed(object)
    def mutate_fire_and_forget(self, variables: V) -> None:
        asyncio.create_task(self.mutate(variables))

    def _set_pending(self, value: bool) -> None:
        if self.is_pending != value:
            self.is_pending = value
            self.pending_changed.emit(value)

    async def _run_with_retries(self, variables: V) -> D:
        attempt = 0
        while True:
            try:
                return await self._function(variables)
            except BaseException:
                if attempt >= self._retry:
                    raise
                delay = min(self._retry_delay * (2**attempt), 30.0)
                await asyncio.sleep(delay)
                attempt += 1

    @staticmethod
    def _keys_from(provider: KeyProvider[V], variables: V) -> list[KeyLike]:
        out = provider(variables)
        if out is None:
            return []
        if isinstance(out, (Key, str)):
            return [out]
        return [key for key in out if key]

    def _pick_etag_kid(self, provider: KeyProvider[V], variables: V) -> str | None:
        out = provider(variables)
        if out is None:
            return None

        if isinstance(out, (Key, str)):
            candidates: list[KeyLike] = [out]
        else:
            candidates = [k for k in out if k]

        best_kid: str | None = None
        first_kid: str | None = None

        for k in candidates:
            kid, _tokens = self._query_client.normalize_key(k)
            if first_kid is None:
                first_kid = kid
            if etag_store.get(kid):
                best_kid = kid
                break

        return best_kid or first_kid


def use_mutation(
    mutate_fn: MutateFn[V, D],
    *,
    optimistic: OptimisticFn[V, D] | None = None,
    invalidate: KeyProvider[V] | None = None,
    etag_from: KeyProvider[V] | None = None,
    refetch: KeyProvider[V] | None = None,
    retry: int = 0,
    retry_delay: float = 1.0,
    idempotency: IdemOpt[V] = True,
    idempotency_header: str = "Idempotency-Key",
    parent: QObject | None = None,
) -> Mutation[D, V]:
    return Mutation(
        mutate_fn,
        optimistic=optimistic,
        etag_from=etag_from,
        invalidate=invalidate or refetch,
        retry=retry,
        retry_delay=retry_delay,
        idempotency=idempotency,
        idempotency_header=idempotency_header,
        parent=parent,
    )
