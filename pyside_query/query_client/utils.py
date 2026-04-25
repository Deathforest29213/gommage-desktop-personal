import asyncio
import errno
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Iterable, Iterator, TypedDict, cast

from PySide6.QtCore import QObject

from pyside_query.adapters import ServiceHTTP, ServiceNetwork, ServiceTimeout

if TYPE_CHECKING:
    from pyside_query.query import Query


class QueryOptions(TypedDict, total=False):
    stale_time: float
    background: bool
    refetch_interval_ms: int | None
    retry: int
    retry_delay: float


class RefetchPolicyOptions(TypedDict, total=False):
    base_delay: float
    max_delay: float
    jitter: float
    parent: QObject | None


class QueryBag:
    def __init__(self, *sources: object) -> None:
        self.sources: list[object] = list(sources)

    def __iter__(self) -> Iterator["Query[object]"]:
        for source in self.sources:
            current = source() if callable(source) else source
            if current is None:
                continue
            if isinstance(current, Iterable):
                for item in current:
                    yield cast("Query[object]", item)
            else:
                yield cast("Query[object]", current)


def _retry_after_seconds_from_headers(headers: dict[str, str] | None) -> float | None:
    if not headers:
        return None
    ra = None
    try:
        ra = headers.get("Retry-After") or headers.get("retry-after")
    except Exception:
        pass
    if not ra:
        return None
    try:
        secs = float(ra)
        return max(0.0, secs)
    except Exception:
        pass
    try:
        dt = parsedate_to_datetime(str(ra))
        now = datetime.now(dt.tzinfo or timezone.utc)
        secs = (dt - now).total_seconds()
        return max(0.0, secs)
    except Exception:
        return None


def _extract_status_and_headers(err: object) -> tuple[int | None, dict[str, str] | None]:
    for attr in ("status_code", "status"):
        sc = getattr(err, attr, None)
        if isinstance(sc, int):
            headers = getattr(err, "headers", None)
            if not headers:
                resp = getattr(err, "response", None)
                headers = getattr(resp, "headers", None) if resp is not None else None
            return sc, headers
    resp = getattr(err, "response", None)
    if resp is not None:
        sc = getattr(resp, "status_code", None) or getattr(resp, "status", None)
        headers = getattr(resp, "headers", None)
        if isinstance(sc, int):
            return sc, headers
    return None, None


def _is_transient(err: object) -> tuple[bool, float | None]:
    if isinstance(err, asyncio.CancelledError):
        return False, None

    if isinstance(err, (ServiceNetwork, ServiceTimeout)):
        return True, None
    if isinstance(err, ServiceHTTP):
        sc = getattr(err, "status_code", None)
        if isinstance(sc, int):
            if sc in (408, 429) or 500 <= sc < 600:
                headers = getattr(err, "headers", None)
                if headers is None and hasattr(err, "body"):
                    pass
                return True, _retry_after_seconds_from_headers(headers)
            return False, None

    sc, headers = _extract_status_and_headers(err)
    if isinstance(sc, int):
        if sc in (408, 429) or 500 <= sc < 600:
            return True, _retry_after_seconds_from_headers(headers)
        return False, None

    if isinstance(err, OSError):
        if err.errno in {
            errno.ECONNRESET,
            errno.ECONNREFUSED,
            errno.ETIMEDOUT,
            errno.ENETUNREACH,
            errno.EHOSTUNREACH,
            errno.EPIPE,
        }:
            return True, None

    name = err.__class__.__name__
    if name in {
        "ConnectTimeout",
        "ReadTimeout",
        "WriteTimeout",
        "TimeoutError",
        "TimeoutException",
    }:
        return True, None

    s = str(err).lower()
    if any(k in s for k in ("timeout", "timed out", "temporarily unavailable", "connection reset")):
        return True, None

    return False, None
