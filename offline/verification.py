from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from typing import Mapping, cast

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

# OPS signing key (Ed25519, used to sign offline artifacts).
OPS_SIGNING_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAcbBleb6mHJKs4PBYSLpTagyv7x6bEy9qDzeayC2f7+o=
-----END PUBLIC KEY-----
"""
OPS_SIGNING_KID = "2lVExEyq7O92jj9NB6gzwI7OcFT38xNLynnhHYyA0QY"

_JSON_INDENT = 2
_PUBLIC_KEY: RSAPublicKey | Ed25519PublicKey | None = None


class OfflineVerificationError(RuntimeError):
    """Base class for offline verification failures."""


class OfflineSignatureError(OfflineVerificationError):
    """Raised when the JWS signature cannot be verified or parsed."""


class OfflineChecksumMismatch(OfflineVerificationError):
    """Raised when the signed SHA-256 digest does not match the payload."""


class OfflineMetadataMismatch(OfflineVerificationError):
    """Raised when signed metadata does not match the expected values."""


@dataclass(frozen=True)
class VerificationResult:
    metadata: dict[str, object]
    header: dict[str, object]
    canonical_bytes: bytes


def canonicalize_payload(payload: Mapping[str, object]) -> bytes:
    try:
        canonical_source = dict(payload)
        canonical_source.pop("sha256", None)
        json_text = json.dumps(canonical_source, ensure_ascii=False, indent=_JSON_INDENT)
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive guard
        raise OfflineVerificationError("Payload is not JSON serialisable") from exc
    return json_text.encode("utf-8")


def verify_signed_payload(
    payload: Mapping[str, object],
    signature: str,
    *,
    expected_kind: str,
    expected_scope: str | None = None,
    expected_schema_version: int | None = None,
    expected_kid: str | None = None,
) -> VerificationResult:
    canonical_bytes = canonicalize_payload(payload)
    return verify_signed_bytes(
        canonical_bytes,
        signature,
        expected_kind=expected_kind,
        expected_scope=expected_scope,
        expected_schema_version=expected_schema_version,
        expected_kid=expected_kid,
    )


def verify_signed_bytes(
    canonical_bytes: bytes,
    signature: str,
    *,
    expected_kind: str,
    expected_scope: str | None = None,
    expected_schema_version: int | None = None,
    expected_kid: str | None = None,
) -> VerificationResult:
    header, metadata, signature_bytes, encoded_header, encoded_payload = _decode_jws(signature)

    alg = cast(str | None, header.get("alg"))
    if alg not in {"RS256", "PS256", "EdDSA", "EDDSA"}:
        raise OfflineSignatureError(f"Unsupported JWS algorithm '{alg}'.")

    if expected_kid is not None:
        actual_kid = cast(str | None, header.get("kid"))
        if actual_kid != expected_kid:
            raise OfflineMetadataMismatch(
                f"Unexpected signing key id '{actual_kid}'. Expected '{expected_kid}'."
            )

    public_key = _load_public_key()
    signing_input = ".".join([encoded_header, encoded_payload]).encode("ascii")
    if isinstance(public_key, RSAPublicKey):
        if alg not in {"RS256", "PS256"}:
            raise OfflineSignatureError("Signature declares EdDSA but PEM is RSA.")
        try:
            if alg == "PS256":
                public_key.verify(
                    signature_bytes,
                    signing_input,
                    padding.PSS(
                        mgf=padding.MGF1(hashes.SHA256()),
                        salt_length=padding.PSS.MAX_LENGTH,
                    ),
                    hashes.SHA256(),
                )
            else:
                public_key.verify(
                    signature_bytes,
                    signing_input,
                    padding.PKCS1v15(),
                    hashes.SHA256(),
                )
        except InvalidSignature as exc:  # pragma: no cover - requires real key
            raise OfflineSignatureError("Offline artifact signature verification failed.") from exc
    elif isinstance(public_key, Ed25519PublicKey):
        if alg not in {"EdDSA", "EDDSA"}:
            raise OfflineSignatureError("Signature declares RS256 but PEM is Ed25519.")
        try:
            public_key.verify(signature_bytes, signing_input)
        except InvalidSignature as exc:  # pragma: no cover - requires real key
            raise OfflineSignatureError("Offline artifact signature verification failed.") from exc
    else:  # pragma: no cover - configuration error
        raise OfflineVerificationError("Unsupported offline signing public key type.")

    checksum = metadata.get("sha256")
    if not isinstance(checksum, str):
        raise OfflineSignatureError("Signed payload is missing a 'sha256' digest.")

    actual_digest = hashlib.sha256(canonical_bytes).hexdigest()
    if checksum != actual_digest:
        raise OfflineChecksumMismatch(
            f"Checksum mismatch. Signed sha256={checksum}, computed={actual_digest}."
        )

    _validate_metadata(
        metadata,
        expected_kind=expected_kind,
        expected_scope=expected_scope,
        expected_schema_version=expected_schema_version,
    )

    return VerificationResult(metadata=metadata, header=header, canonical_bytes=canonical_bytes)


def configure_offline_public_key(pem: str) -> None:
    """Override the offline signing public key (useful for tests)."""
    global OPS_SIGNING_PUBLIC_KEY_PEM, _PUBLIC_KEY
    OPS_SIGNING_PUBLIC_KEY_PEM = pem
    _PUBLIC_KEY = None


def _validate_metadata(
    metadata: dict[str, object],
    *,
    expected_kind: str,
    expected_scope: str | None,
    expected_schema_version: int | None,
) -> None:
    kind = metadata.get("kind")
    if kind != expected_kind:
        raise OfflineMetadataMismatch(
            f"Unexpected artifact kind '{kind}'. Expected '{expected_kind}'."
        )

    if expected_scope is not None:
        scope = metadata.get("scope")
        if scope != expected_scope:
            raise OfflineMetadataMismatch(
                f"Unexpected artifact scope '{scope}'. Expected '{expected_scope}'."
            )

    if expected_schema_version is not None:
        schema_version = metadata.get("schema_version")
        if schema_version != expected_schema_version:
            raise OfflineMetadataMismatch(
                f"Unexpected schema_version '{schema_version}'. "
                f"Expected '{expected_schema_version}'."
            )


def _decode_jws(signature: str) -> tuple[dict[str, object], dict[str, object], bytes, str, str]:
    parts = signature.strip().split(".")
    if len(parts) != 3:
        raise OfflineSignatureError("Signature must be a compact JWS with three segments.")
    header_b64, payload_b64, signature_b64 = parts
    header_bytes = _b64url_decode(header_b64, "header")
    payload_bytes = _b64url_decode(payload_b64, "payload")
    signature_bytes = _b64url_decode(signature_b64, "signature")

    try:
        header = cast(dict[str, object], json.loads(header_bytes))
        payload = cast(dict[str, object], json.loads(payload_bytes))
    except json.JSONDecodeError as exc:
        raise OfflineSignatureError("Unable to decode JWS header or payload as JSON.") from exc

    return header, payload, signature_bytes, header_b64, payload_b64


def _b64url_decode(data: str, label: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    try:
        return base64.urlsafe_b64decode(data + padding)
    except (ValueError, binascii.Error) as exc:
        raise OfflineSignatureError(f"Invalid base64url encoding in JWS {label}.") from exc


def _load_public_key() -> RSAPublicKey | Ed25519PublicKey:
    global _PUBLIC_KEY
    if _PUBLIC_KEY is not None:
        return _PUBLIC_KEY

    pem = OPS_SIGNING_PUBLIC_KEY_PEM.strip()
    if "REPLACE_WITH_OPS_SIGNING_PUBLIC_KEY" in pem:
        raise OfflineVerificationError(
            "Offline signing public key not configured. "
            "Update 'OPS_SIGNING_PUBLIC_KEY_PEM' in offline.verification."
        )

    try:
        key = load_pem_public_key(pem.encode("utf-8"))
    except ValueError as exc:  # pragma: no cover - configuration error
        raise OfflineVerificationError("Invalid PEM data for offline signing public key.") from exc

    if not isinstance(key, (RSAPublicKey, Ed25519PublicKey)):  # pragma: no cover
        raise OfflineVerificationError("Unsupported offline signing public key type.")

    _PUBLIC_KEY = key
    return _PUBLIC_KEY


__all__ = [
    "VerificationResult",
    "OfflineVerificationError",
    "OfflineSignatureError",
    "OfflineChecksumMismatch",
    "OfflineMetadataMismatch",
    "configure_offline_public_key",
    "canonicalize_payload",
    "verify_signed_payload",
    "verify_signed_bytes",
    "OPS_SIGNING_PUBLIC_KEY_PEM",
    "OPS_SIGNING_KID",
]
