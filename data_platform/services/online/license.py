from typing import cast

from data_platform import endpoints
from data_platform.services import auth_session
from data_platform.types.license import (
    LicenseActivationResponse,
    LicenseActivationStartRequest,
    LicenseChallengeFinishRequest,
    LicenseChallengeResponse,
    LicenseDeactivationRequest,
    LicenseReadyResponse,
    LicenseTokenRequest,
    LicenseTokenResponse,
)
from pyside_query.adapters import requests_async_adapter


@requests_async_adapter()
def get_license_keys(*, refresh: bool | None = None) -> str:
    query = {"refresh": "1" if refresh else None}
    r = auth_session.get(endpoints.license_keys.get_url(query))
    r.raise_for_status()
    return r.text


@requests_async_adapter()
def license_ready() -> LicenseReadyResponse:
    r = auth_session.get(endpoints.license_ready.get_url())
    r.raise_for_status()
    return cast(LicenseReadyResponse, r.json())


@requests_async_adapter()
def activate_device_start(payload: LicenseActivationStartRequest) -> LicenseChallengeResponse:
    r = auth_session.post(endpoints.activate_license_start.get_url(), json=payload)
    r.raise_for_status()
    return cast(LicenseChallengeResponse, r.json())


@requests_async_adapter()
def activate_device_finish(payload: LicenseChallengeFinishRequest) -> LicenseActivationResponse:
    r = auth_session.post(endpoints.activate_license_finish.get_url(), json=payload)
    r.raise_for_status()
    return cast(LicenseActivationResponse, r.json())


@requests_async_adapter()
def deactivate_device(payload: LicenseDeactivationRequest) -> None:
    r = auth_session.post(endpoints.deactivate_license.get_url(), json=payload)
    r.raise_for_status()


@requests_async_adapter()
def issue_token_start(payload: LicenseTokenRequest) -> LicenseChallengeResponse:
    r = auth_session.post(endpoints.issue_license_token_start.get_url(), json=payload)
    r.raise_for_status()
    return cast(LicenseChallengeResponse, r.json())


@requests_async_adapter()
def issue_token_finish(payload: LicenseChallengeFinishRequest) -> LicenseTokenResponse:
    r = auth_session.post(endpoints.issue_license_token_finish.get_url(), json=payload)
    r.raise_for_status()
    return cast(LicenseTokenResponse, r.json())
