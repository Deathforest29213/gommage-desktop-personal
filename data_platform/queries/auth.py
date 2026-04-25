from data_platform.keys.auth import UserInfoKey
from data_platform.services.online.auth import (
    change_password,
    info_user,
    login,
    refresh_token,
)
from data_platform.types.auth import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    RefreshTokenRequest,
    UserInfoResponse,
)
from pyside_query import Mutation, Query, use_mutation, use_query
from pyside_query.query_client import Key


def use_login_mutation() -> Mutation[LoginResponse, LoginRequest]:
    return use_mutation(
        mutate_fn=login,
        invalidate=lambda data: [Key.master()],
    )


def use_mutation_new_password_query() -> Mutation[None, ChangePasswordRequest]:
    return use_mutation(
        mutate_fn=change_password,
    )


def use_info_user_query() -> Query[UserInfoResponse]:
    return use_query(
        key=UserInfoKey.me(),
        fetcher=lambda: info_user(),
    )


def use_refresh_token_mutation() -> Mutation[LoginResponse, RefreshTokenRequest]:
    return use_mutation(
        mutate_fn=refresh_token,
        invalidate=lambda data: [Key.master()],
    )
