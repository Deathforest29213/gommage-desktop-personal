import asyncio
import functools
from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Generic, ParamSpec, TypeVar, overload

import requests

from perf import mark as perf_mark


class ServiceError(Exception):
    pass


class ServiceNetwork(ServiceError):
    pass


class ServiceTimeout(ServiceError):
    pass


TBody = TypeVar("TBody")
D = TypeVar("D")
R = TypeVar("R")
P = ParamSpec("P")


class ServiceHTTP(ServiceError, Generic[TBody]):
    def __init__(self, status_code: int, body: TBody | None = None, message: str | None = None):
        super().__init__(message or f"HTTP {status_code}")
        self.status_code = status_code
        self.body = body


class NotModified(Exception):
    pass


def get_http_error_status_and_body(
    err: requests.HTTPError,
) -> tuple[int, list[object] | dict[str, object] | None]:
    res = err.response
    status: int = getattr(res, "status_code", -1)
    body: list[object] | dict[str, object] | str | None = None
    if res is not None:
        try:
            body = res.json()
        except Exception:
            try:
                body = res.text
            except Exception:
                body = None
    if isinstance(body, str):
        return status, {"message": body}
    return status, body


def _call_sync_with_mapping(
    func: Callable[P, D], map_errors: bool, *args: P.args, **kwargs: P.kwargs
) -> D:
    try:
        return func(*args, **kwargs)
    except requests.Timeout as err:
        if map_errors:
            raise ServiceTimeout(str(err)) from None
        raise
    except requests.ConnectionError as err:
        if map_errors:
            raise ServiceNetwork(str(err)) from None
        raise
    except requests.HTTPError as err:
        if map_errors:
            status, body = get_http_error_status_and_body(err)
            print(status, body, str(err))
            raise ServiceHTTP(status, body, str(err)) from None
        raise
    except requests.RequestException as e:
        if map_errors:
            raise ServiceError(str(e)) from None
        raise


def _parse_response(
    resp: D,
    *,
    select: Callable[[D], R] | None,
    raise_for_status: bool,
    map_errors: bool,
) -> D | R:
    if isinstance(resp, requests.Response) and resp.status_code == 304:
        raise NotModified()

    if isinstance(resp, requests.Response) and raise_for_status:
        try:
            resp.raise_for_status()
        except requests.HTTPError as err:
            if map_errors:
                status, body = get_http_error_status_and_body(err)
                raise ServiceHTTP(status, body, str(err)) from None
            raise

    return select(resp) if select else resp


@overload
def requests_async_adapter(
    *,
    select: None = ...,
    raise_for_status: bool = True,
    map_errors: bool = True,
) -> Callable[[Callable[P, D]], Callable[P, Awaitable[D]]]: ...
@overload
def requests_async_adapter(
    *,
    select: Callable[[D], R],
    raise_for_status: bool = True,
    map_errors: bool = True,
) -> Callable[[Callable[P, D]], Callable[P, Awaitable[R]]]: ...


def requests_async_adapter(
    *,
    select: Callable[[D], R] | None = None,
    raise_for_status: bool = True,
    map_errors: bool = True,
) -> Callable[[Callable[P, D]], Callable[P, Awaitable[D | R]]]:
    def decorator(fn: Callable[P, D]) -> Callable[P, Awaitable[D | R]]:
        @functools.wraps(fn)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> Awaitable[D | R]:
            async def _coro() -> D | R:
                started = perf_counter()

                def _sync() -> D | R:
                    resp = _call_sync_with_mapping(fn, map_errors, *args, **kwargs)
                    return _parse_response(
                        resp,
                        select=select,
                        raise_for_status=raise_for_status,
                        map_errors=map_errors,
                    )

                try:
                    result = await asyncio.to_thread(_sync)
                    perf_mark(
                        "desktop.adapter.call",
                        (perf_counter() - started) * 1000.0,
                        function=f"{fn.__module__}.{fn.__name__}",
                        result="success",
                    )
                    return result
                except BaseException as exc:
                    perf_mark(
                        "desktop.adapter.call",
                        (perf_counter() - started) * 1000.0,
                        function=f"{fn.__module__}.{fn.__name__}",
                        result="error",
                        error=type(exc).__name__,
                    )
                    raise

            return _coro()

        return wrapper

    return decorator
