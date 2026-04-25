from typing import NotRequired, TypedDict


class LoginRequest(TypedDict):
    rut: str
    password: str


class LoginResponse(TypedDict):
    access_token: str
    refresh_token: str
    token_type: str
    must_change_password: bool
    feature_flags: NotRequired[list[str]]
    ui_capabilities: NotRequired[dict[str, list[str]]]


class RefreshTokenRequest(TypedDict):
    refresh_token: str


class ChangePasswordRequest(TypedDict):
    password: str
    new_password: str


class UserInfoResponse(TypedDict):
    rut: str
    email: str
    full_name: str
    disabled: bool
    business_id: str
    business_name: str
    role: NotRequired[str | None]
