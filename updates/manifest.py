from __future__ import annotations

import base64
import json
from typing import Mapping, MutableMapping

from nacl.signing import SigningKey, VerifyKey


class ManifestSignatureError(ValueError):
    """Raised when the manifest signature is missing or invalid."""


def canonical_json_bytes(payload: Mapping[str, object]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


def sign_manifest_payload(
    signing_key: SigningKey,
    payload: Mapping[str, object],
    *,
    kid: str | None = None,
    typ: str | None = "updates-manifest+jws",
) -> str:
    header = {"alg": "EdDSA"}
    if kid:
        header["kid"] = kid
    if typ:
        header["typ"] = typ
    header_bytes = json.dumps(
        header, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    payload_bytes = canonical_json_bytes(payload)
    header_b64 = _b64url_encode(header_bytes)
    payload_b64 = _b64url_encode(payload_bytes)
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = signing_key.sign(signing_input).signature
    signature_b64 = _b64url_encode(signature)
    return f"{header_b64}.{payload_b64}.{signature_b64}"


def verify_manifest_signature(
    payload: Mapping[str, object], signature_b64: str, public_key_b64: str
) -> bool:
    if _looks_like_jws(signature_b64):
        try:
            _, signed_payload = _verify_manifest_jws(signature_b64, public_key_b64)
        except ManifestSignatureError:
            return False
        return _payloads_match(payload, signed_payload)

    data = canonical_json_bytes(payload)
    try:
        signature = base64.b64decode(signature_b64)
        public_key = base64.b64decode(public_key_b64)
    except Exception:
        return False
    try:
        verify_key = VerifyKey(public_key)
        verify_key.verify(data, signature)
        return True
    except Exception:
        return False


def parse_signed_manifest(
    data: Mapping[str, object], public_key_b64: str
) -> MutableMapping[str, object]:
    payload = data.get("payload")
    signature = data.get("signature")
    if not isinstance(payload, Mapping):
        raise ManifestSignatureError("Manifest payload missing or invalid")
    if not isinstance(signature, str) or not signature:
        raise ManifestSignatureError("Manifest signature missing or invalid")
    if _looks_like_jws(signature):
        _, signed_payload = _verify_manifest_jws(signature, public_key_b64)
        if not isinstance(signed_payload, Mapping):
            raise ManifestSignatureError("Manifest signature payload missing or invalid")
        if not _payloads_match(payload, signed_payload):
            raise ManifestSignatureError("Manifest payload does not match signature")
        return dict(signed_payload)

    if not verify_manifest_signature(payload, signature, public_key_b64):
        raise ManifestSignatureError("Manifest signature verification failed")
    return dict(payload)


def _payloads_match(expected: Mapping[str, object], actual: Mapping[str, object]) -> bool:
    try:
        return canonical_json_bytes(expected) == canonical_json_bytes(actual)
    except (TypeError, ValueError):
        return False


def _looks_like_jws(signature: str) -> bool:
    return signature.count(".") == 2


def _verify_manifest_jws(
    signature: str, public_key_b64: str
) -> tuple[dict[str, object], dict[str, object]]:
    header, payload, signature_bytes, signing_input = _decode_jws(signature)
    alg = header.get("alg")
    if alg not in {"EdDSA", "EDDSA"}:
        raise ManifestSignatureError(f"Unsupported JWS algorithm '{alg}'.")
    try:
        public_key = base64.b64decode(public_key_b64)
    except Exception as exc:
        raise ManifestSignatureError("Manifest public key is not valid base64.") from exc
    try:
        verify_key = VerifyKey(public_key)
        verify_key.verify(signing_input, signature_bytes)
    except Exception as exc:
        raise ManifestSignatureError("Manifest signature verification failed.") from exc
    return header, payload


def _decode_jws(signature: str) -> tuple[dict[str, object], dict[str, object], bytes, bytes]:
    parts = signature.strip().split(".")
    if len(parts) != 3:
        raise ManifestSignatureError("Manifest signature is not a compact JWS.")
    header_b64, payload_b64, signature_b64 = parts
    try:
        header_bytes = _b64url_decode(header_b64)
        payload_bytes = _b64url_decode(payload_b64)
        signature_bytes = _b64url_decode(signature_b64)
    except Exception as exc:
        raise ManifestSignatureError("Manifest signature contains invalid base64url.") from exc

    try:
        header = json.loads(header_bytes)
        payload = json.loads(payload_bytes)
    except json.JSONDecodeError as exc:
        raise ManifestSignatureError("Manifest signature JSON is invalid.") from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise ManifestSignatureError("Manifest signature JSON must be objects.")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    return header, payload, signature_bytes, signing_input


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


__all__ = [
    "ManifestSignatureError",
    "canonical_json_bytes",
    "parse_signed_manifest",
    "sign_manifest_payload",
    "verify_manifest_signature",
]
