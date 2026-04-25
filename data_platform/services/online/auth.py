from typing import cast

import requests

from data_platform import endpoints
from data_platform.services import core_session
from data_platform.types.auth import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    RefreshTokenRequest,
    UserInfoResponse,
)
from pyside_query.adapters import requests_async_adapter


@requests_async_adapter()
def login(req: LoginRequest) -> LoginResponse:
    r = requests.post(endpoints.login.get_url(), json=req)
    r.raise_for_status()
    return cast(LoginResponse, r.json())


@requests_async_adapter()
def change_password(req: ChangePasswordRequest) -> None:
    r = core_session.post(endpoints.change_password.get_url(), json=req)
    r.raise_for_status()


@requests_async_adapter()
def refresh_token(req: RefreshTokenRequest) -> LoginResponse:
    r = requests.post(endpoints.refresh_token.get_url(), json=req)
    r.raise_for_status()
    return cast(LoginResponse, r.json())


@requests_async_adapter()
def info_user() -> UserInfoResponse:
    r = core_session.get(endpoints.info_user.get_url())
    r.raise_for_status()
    return cast(UserInfoResponse, r.json())
