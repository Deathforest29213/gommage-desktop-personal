from data_platform.keys.license import LicenseKey
from data_platform.services.online.license import (
    activate_device_finish,
    activate_device_start,
    deactivate_device,
    get_license_keys,
    issue_token_finish,
    issue_token_start,
    license_ready,
)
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
from pyside_query import Mutation, Query, use_mutation, use_query


def use_license_manifest_query(*, refresh: bool | None = None) -> Query[str]:
    return use_query(
        key=LicenseKey.manifest(),
        fetcher=lambda: get_license_keys(refresh=refresh),
    )


def use_license_ready_query() -> Query[LicenseReadyResponse]:
    return use_query(
        key=LicenseKey.ready(),
        fetcher=license_ready,
    )


def use_activate_license_start_mutation() -> Mutation[
    LicenseChallengeResponse, LicenseActivationStartRequest
]:
    return use_mutation(mutate_fn=activate_device_start)


def use_activate_license_finish_mutation() -> Mutation[
    LicenseActivationResponse, LicenseChallengeFinishRequest
]:
    return use_mutation(mutate_fn=activate_device_finish)


def use_deactivate_license_mutation() -> Mutation[None, LicenseDeactivationRequest]:
    return use_mutation(mutate_fn=deactivate_device)


def use_license_token_start_mutation() -> Mutation[LicenseChallengeResponse, LicenseTokenRequest]:
    return use_mutation(mutate_fn=issue_token_start)


def use_license_token_finish_mutation() -> Mutation[
    LicenseTokenResponse, LicenseChallengeFinishRequest
]:
    return use_mutation(mutate_fn=issue_token_finish)


__all__ = [
    "use_license_manifest_query",
    "use_license_ready_query",
    "use_activate_license_start_mutation",
    "use_activate_license_finish_mutation",
    "use_deactivate_license_mutation",
    "use_license_token_start_mutation",
    "use_license_token_finish_mutation",
]
