import os
from typing import Callable, Iterable

import requests
from requests.auth import AuthBase

from perf import current_client_request_id
from perf import is_enabled as perf_enabled
from perf import mark as perf_mark
from pyside_query.etags import current_etag_key_id, etag_store
from pyside_query.idempotency import current_idempotency_header
from store.auth_store import AuthStore
from store.license_store import LicenseStore

_IDEM_METHODS = {"POST", "PATCH"}
_IF_NONE_METHODS = {"GET", "HEAD"}
_IF_MATCH_METHODS = {"PUT", "PATCH", "DELETE"}
_LICENSE_HEADER = "X-License-Token"
_CLIENT_REQUEST_HEADER = "X-Client-Request-ID"

LicenseFailureHandler = Callable[[requests.Response], None]
_license_failure_handlers: list[LicenseFailureHandler] = []


def _http_debug_enabled() -> bool:
    return os.environ.get("BAR_CODE_HTTP_DEBUG", "0") == "1"


def register_license_failure_handler(handler: LicenseFailureHandler) -> Callable[[], None]:
    """Register a callback that runs when the backend rejects the licence token."""
    _license_failure_handlers.append(handler)

    def _unsubscribe() -> None:
        try:
            _license_failure_handlers.remove(handler)
        except ValueError:
            pass

    return _unsubscribe


def _notify_license_failure(response: requests.Response) -> None:
    for handler in list(_license_failure_handlers):
        try:
            handler(response)
        except Exception:
            continue


class IdempotentSession(requests.Session):
    def __init__(self) -> None:
        super().__init__()
        self._debug_http = _http_debug_enabled()
        hooks = self.hooks.setdefault("response", [])
        hooks.append(self._capture_etag)
        hooks.append(self._detect_license_failure)
        hooks.append(self._log_perf_exchange)
        hooks.append(self._log_http_exchange)

    def prepare_request(self, request: requests.Request) -> requests.PreparedRequest:
        prepared = super().prepare_request(request)

        if (prepared.method or "").upper() in _IDEM_METHODS:
            idem = current_idempotency_header()
            for key, value in idem.items():
                prepared.headers[key] = value

        key_id = current_etag_key_id()
        if key_id:
            method = (prepared.method or "").upper()
            cached = etag_store.get(key_id)
            if cached:
                if method in _IF_NONE_METHODS:
                    prepared.headers["If-None-Match"] = cached
                elif method in _IF_MATCH_METHODS:
                    prepared.headers["If-Match"] = cached

        client_request_id = current_client_request_id()
        if client_request_id and _CLIENT_REQUEST_HEADER not in prepared.headers:
            prepared.headers[_CLIENT_REQUEST_HEADER] = client_request_id

        return prepared

    @staticmethod
    def _capture_etag(response: requests.Response, *args: object, **kwargs: object) -> None:
        etag = response.headers.get("ETag")
        if not etag:
            return
        key_id = current_etag_key_id()
        if key_id:
            etag_store.set(key_id, etag)

    @staticmethod
    def _detect_license_failure(
        response: requests.Response, *args: object, **kwargs: object
    ) -> None:
        if response.status_code not in (401, 403):
            return
        request = getattr(response, "request", None)
        if request is None:
            return
        if not request.headers.get(_LICENSE_HEADER):
            return
        _notify_license_failure(response)

    @staticmethod
    def _log_perf_exchange(response: requests.Response, *args: object, **kwargs: object) -> None:
        if not perf_enabled():
            return
        request = getattr(response, "request", None)
        if request is None:
            return
        perf_mark(
            "desktop.http.response",
            response.elapsed.total_seconds() * 1000.0,
            method=request.method,
            url=request.url,
            status=response.status_code,
            client_request_id=request.headers.get(_CLIENT_REQUEST_HEADER),
            server_request_id=response.headers.get("X-Request-ID"),
        )

    def _log_http_exchange(
        self, response: requests.Response, *args: object, **kwargs: object
    ) -> None:
        if not self._debug_http:
            return
        request = getattr(response, "request", None)
        if request is None:
            return
        try:
            req_body: str | bytes | None = request.body
        except Exception:  # noqa: BLE001
            req_body = None
        if isinstance(req_body, bytes):
            try:
                req_body = req_body.decode("utf-8")
            except Exception:  # noqa: BLE001
                req_body = "<binary>"
        try:
            resp_body = response.text
        except Exception:  # noqa: BLE001
            resp_body = None

        message = [
            "\n==== HTTP Request ====",
            f"{request.method} {request.url}",
            "-- Headers --",
        ]
        for key, value in request.headers.items():
            message.append(f"{key}: {value}")
        if req_body:
            message.append("-- Body --")
            message.append(str(req_body))
        message.extend(
            [
                "==== HTTP Response ====",
                f"Status: {response.status_code}",
                "-- Headers --",
            ]
        )
        for key, value in response.headers.items():
            message.append(f"{key}: {value}")
        if resp_body:
            message.append("-- Body --")
            message.append(resp_body)
        message.append("=======================\n")
        print("\n".join(message))


class BearerAuth(AuthBase):
    def __init__(
        self,
        token_getter: Callable[[], str | None],
        extra_headers: Iterable[Callable[[], tuple[str, str] | None]] | None = None,
    ):
        self._token_getter = token_getter
        self._extra_headers = list(extra_headers or [])

    def __call__(self, r: requests.PreparedRequest) -> requests.PreparedRequest:
        token = self._token_getter()
        if token:
            r.headers["Authorization"] = f"Bearer {token}"
        for supplier in self._extra_headers:
            header = supplier()
            if header is None:
                continue
            key, value = header
            r.headers[key] = value
        if _http_debug_enabled():
            body = r.body
            if isinstance(body, bytes):
                try:
                    body = body.decode("utf-8")
                except Exception:  # noqa: BLE001
                    body = "<binary>"
            message = [
                "\n==== HTTP Auth Debug ====",
                f"{r.method} {r.url}",
                f"Authorization: {token or '<empty>'}",
            ]
            license_token = r.headers.get(_LICENSE_HEADER)
            if license_token:
                message.append(f"{_LICENSE_HEADER}: {license_token}")
            if body:
                message.append("-- Body --")
                message.append(str(body))
            message.append("=========================\n")
            print("\n".join(message))
        return r


def _license_header_supplier() -> tuple[str, str] | None:
    token = LicenseStore.get_token()
    if not token:
        return None
    return _LICENSE_HEADER, token


auth_session = IdempotentSession()
auth_session.auth = BearerAuth(
    AuthStore.get_access_token, extra_headers=(_license_header_supplier,)
)

core_session = IdempotentSession()
core_session.auth = BearerAuth(AuthStore.get_access_token)

platform_session = IdempotentSession()

__all__ = [
    "auth_session",
    "core_session",
    "platform_session",
    "BearerAuth",
    "IdempotentSession",
    "register_license_failure_handler",
]
