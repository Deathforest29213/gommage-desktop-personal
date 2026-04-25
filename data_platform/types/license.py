from typing import NotRequired, TypedDict


class LicenseReadyResponse(TypedDict):
    ok: bool


class LicenseChallengeResponse(TypedDict):
    challenge_id: str
    challenge: str
    expires_at: int


class LicenseChallengeFinishRequest(TypedDict):
    challenge_id: str
    challenge_signature: str


class LicenseActivationStartRequest(TypedDict):
    license_key: str
    app_id: str
    device_id: str
    device_descriptor: NotRequired[str]
    device_public_key: str
    device_key_algorithm: str
    device_protection: NotRequired[str]
    device_trust_tier: NotRequired[str]
    hardware_signals: NotRequired[dict[str, str]]


class LicenseActivationResponse(TypedDict):
    id: str
    license_id: str
    device_id: str
    device_descriptor: NotRequired[str]
    device_kind: str
    mobile_seat_id: str | None
    activated_at: str
    revoked_at: str | None


class LicenseDeactivationRequest(TypedDict):
    license_key: str
    app_id: str
    device_id: str
    device_descriptor: NotRequired[str]


class LicenseTokenRequest(TypedDict):
    license_key: str
    app_id: str
    device_id: str
    device_descriptor: NotRequired[str]
    requested_ttl_seconds: NotRequired[int]


class LicenseTokenResponse(TypedDict):
    token: str
    expires_at: int
