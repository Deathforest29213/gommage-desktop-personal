from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import sys
from typing import cast
from urllib import request

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from config_constants import KEYRING_KEYS, SERVICE_NAME
from offline.verification import OPS_SIGNING_KID, OPS_SIGNING_PUBLIC_KEY_PEM

BOOTSTRAP_URL = "https://api.xiramed.com/v1/bootstrap"

_BOOTSTRAP_PUBLIC_KEY: RSAPublicKey | Ed25519PublicKey | None = None


def _load_remote_config(url: str, timeout: float) -> tuple[dict[str, object], str]:
    with request.urlopen(url, timeout=timeout) as response:
        raw = response.read().decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Bootstrap response must be a JSON object.")

    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("Bootstrap payload must be a JSON object.")

    signature = data.get("signature")
    if not isinstance(signature, str) or not signature:
        raise ValueError("Bootstrap response missing signature.")

    return payload, signature


def _load_public_key() -> RSAPublicKey | Ed25519PublicKey:
    global _BOOTSTRAP_PUBLIC_KEY
    if _BOOTSTRAP_PUBLIC_KEY is not None:
        return _BOOTSTRAP_PUBLIC_KEY

    key_pem = OPS_SIGNING_PUBLIC_KEY_PEM.strip()
    if "REPLACE_WITH_OPS_SIGNING_PUBLIC_KEY" in key_pem:
        raise RuntimeError(
            "OPS signing public key not configured. Update offline.verification.OPs_SIGNING_PUBLIC_KEY_PEM."
        )

    key = load_pem_public_key(key_pem.encode("utf-8"))
    if not isinstance(key, (RSAPublicKey, Ed25519PublicKey)):
        raise RuntimeError("Unsupported bootstrap signing public key type.")

    _BOOTSTRAP_PUBLIC_KEY = key
    return _BOOTSTRAP_PUBLIC_KEY


def _b64url_decode(data: str, label: str) -> bytes:
    padding_len = (-len(data)) % 4
    try:
        return base64.urlsafe_b64decode(data + ("=" * padding_len))
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"Invalid base64url encoding for {label}.") from exc


def _decode_jws(signature: str) -> tuple[dict[str, object], dict[str, object], bytes, str, str]:
    parts = signature.strip().split(".")
    if len(parts) != 3:
        raise ValueError("Signature must be a compact JWS with three segments.")
    encoded_header, encoded_payload, encoded_signature = parts
    header_bytes = _b64url_decode(encoded_header, "header")
    payload_bytes = _b64url_decode(encoded_payload, "payload")
    signature_bytes = _b64url_decode(encoded_signature, "signature")

    try:
        header = cast(dict[str, object], json.loads(header_bytes.decode("utf-8")))
        payload = cast(dict[str, object], json.loads(payload_bytes.decode("utf-8")))
    except json.JSONDecodeError as exc:
        raise ValueError("Unable to decode JWS header or payload as JSON.") from exc

    return header, payload, signature_bytes, encoded_header, encoded_payload


def _hash_for_alg(alg: str) -> hashes.HashAlgorithm:
    mapping = {
        "RS256": hashes.SHA256(),
        "RS384": hashes.SHA384(),
        "RS512": hashes.SHA512(),
        "PS256": hashes.SHA256(),
        "PS384": hashes.SHA384(),
        "PS512": hashes.SHA512(),
    }
    if alg not in mapping:
        raise ValueError(f"Unsupported RSA algorithm '{alg}'.")
    return mapping[alg]


def _verify_bootstrap_signature(payload: dict[str, object], signature: str) -> None:
    header, signed_payload, signature_bytes, encoded_header, encoded_payload = _decode_jws(
        signature
    )
    alg = str(header.get("alg", "")).upper()
    kid = header.get("kid")
    if kid != OPS_SIGNING_KID:
        raise ValueError(f"Unexpected signing key id '{kid}'.")

    if signed_payload != payload:
        raise ValueError("Bootstrap payload mismatch between response body and signature.")

    public_key = _load_public_key()
    signing_input = ".".join([encoded_header, encoded_payload]).encode("ascii")

    try:
        if isinstance(public_key, Ed25519PublicKey):
            if alg not in {"EDDSA"}:
                raise ValueError(f"Signature declares algorithm '{alg}' but key is Ed25519.")
            public_key.verify(signature_bytes, signing_input)
        elif isinstance(public_key, RSAPublicKey):
            hash_alg = _hash_for_alg(alg)
            if alg.startswith("PS"):
                public_key.verify(
                    signature_bytes,
                    signing_input,
                    padding.PSS(mgf=padding.MGF1(hash_alg), salt_length=padding.PSS.MAX_LENGTH),
                    hash_alg,
                )
            else:
                public_key.verify(signature_bytes, signing_input, padding.PKCS1v15(), hash_alg)
        else:  # pragma: no cover - defensive guard
            raise RuntimeError("Unsupported bootstrap signing public key instance.")
    except InvalidSignature as exc:
        raise ValueError("Bootstrap signature verification failed.") from exc


def bootstrap_config(url: str | None = None, timeout: float = 10.0) -> None:
    """
    Descarga el config inicial desde /v1/bootstrap, verifica su firma y lo guarda en keyring.
    Sobrescribe cualquier valor previo.
    """
    env_url = os.environ.get("GOMMAGE_BOOTSTRAP_URL")
    target_url = (url or env_url or BOOTSTRAP_URL).rstrip("/")
    payload, signature = _load_remote_config(target_url, timeout)
    _verify_bootstrap_signature(payload, signature)

    mapping = {
        "ENVIRONMENT": payload.get("environment", "production"),
        "GOMMAGE_API_URL": payload["api_url"],
        "GOMMAGE_CORE_URL": payload.get("core_url") or payload.get("api_url"),
        "WS_HUB_URL": payload.get("ws_hub_url"),
        "UPDATES_CHANNEL": payload.get("updates_channel", "stable"),
        "UPDATES_ROLLOUT_SECRET": payload.get("updates_rollout_secret"),
        "UPDATES_HTTP_TIMEOUT": str(payload.get("updates_http_timeout", 10)),
        "UPDATES_PUBLIC_KEY_B64": payload["updates_public_key_b64"],
        "UPDATES_MANIFEST_PUBLIC_KEY_B64": payload.get("updates_manifest_public_key_b64"),
        "UPDATES_UPDATER_PATH": payload.get("updates_updater_path"),
    }

    try:
        import keyring

        if sys.platform == "win32":
            from keyring.backends import Windows

            keyring.set_keyring(Windows.WinVaultKeyring())
        elif sys.platform == "darwin":
            from keyring.backends import macOS

            keyring.set_keyring(macOS.Keyring())
    except ModuleNotFoundError as exc:
        raise RuntimeError("keyring package not available") from exc

    for key in KEYRING_KEYS:
        value = mapping.get(key)
        if value is not None:
            keyring.set_password(SERVICE_NAME, key, str(value))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bootstrap secure desktop configuration.")
    parser.add_argument(
        "--url",
        default=os.environ.get("GOMMAGE_BOOTSTRAP_URL", BOOTSTRAP_URL),
        help="Endpoint de bootstrap (por defecto: %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Timeout para la petición HTTP (segundos, por defecto: %(default)s)",
    )
    return parser.parse_args()
