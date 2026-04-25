import base64
import hashlib
import json
import os
import pathlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

try:
    import keyring
except Exception:  # pragma: no cover - optional at runtime
    keyring = None

_METADATA_FILENAME = "device_identity.json"
_PRIVATE_KEY_FILENAME = "device_private_key.pem"
_KEYRING_SERVICE = "gommage-desktop-device"
_KEYRING_ENTRY = "device-private-key"
_SCHEMA_VERSION = 1
_KEY_ALGORITHM = "ecdsa-p256-sha256"


@dataclass(frozen=True)
class DeviceProofMaterial:
    public_key: str
    key_algorithm: str
    protection: str
    trust_tier: str
    hardware_signals: dict[str, str]


def _metadata_path() -> Path:
    return _get_datadir() / _METADATA_FILENAME


def _private_key_path() -> Path:
    return _get_datadir() / _PRIVATE_KEY_FILENAME


def _get_datadir() -> Path:
    home = pathlib.Path.home()
    if sys.platform == "linux":
        return home / ".local" / "share" / "gommage-desktop"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "gommage-desktop"
    return home / "AppData" / "Local" / "Xiramed Desktop"


def _init_files() -> None:
    _get_datadir().mkdir(parents=True, exist_ok=True)


def _load_metadata() -> dict[str, str]:
    path = _metadata_path()
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if isinstance(v, (str, int, float))}


def _save_metadata(payload: dict[str, str]) -> None:
    _init_files()
    path = _metadata_path()
    path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")


def _serialize_private_key(private_key: ec.EllipticCurvePrivateKey) -> str:
    payload = cast(
        bytes,
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ),
    )
    return payload.decode("utf-8")


def _load_private_key(pem: str) -> ec.EllipticCurvePrivateKey | None:
    try:
        key = serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
    except (TypeError, ValueError):
        return None
    return key if isinstance(key, ec.EllipticCurvePrivateKey) else None


def _public_key_pem(private_key: ec.EllipticCurvePrivateKey) -> str:
    payload = cast(
        bytes,
        private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ),
    )
    return payload.decode("utf-8")


def _public_key_fingerprint(public_key_pem: str) -> str:
    key = serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
    der = key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return hashlib.sha256(der).hexdigest()


def _load_keyring_private_key() -> ec.EllipticCurvePrivateKey | None:
    if keyring is None:
        return None
    try:
        stored = keyring.get_password(_KEYRING_SERVICE, _KEYRING_ENTRY)
    except Exception:
        return None
    if not stored:
        return None
    return _load_private_key(stored)


def _save_keyring_private_key(private_key: ec.EllipticCurvePrivateKey) -> bool:
    if keyring is None:
        return False
    try:
        keyring.set_password(_KEYRING_SERVICE, _KEYRING_ENTRY, _serialize_private_key(private_key))
        return True
    except Exception:
        return False


def _load_file_private_key() -> ec.EllipticCurvePrivateKey | None:
    path = _private_key_path()
    if not path.exists():
        return None
    try:
        pem = path.read_text(encoding="utf-8")
    except OSError:
        return None
    return _load_private_key(pem)


def _save_file_private_key(private_key: ec.EllipticCurvePrivateKey) -> bool:
    _init_files()
    path = _private_key_path()
    try:
        path.write_text(_serialize_private_key(private_key), encoding="utf-8")
        os.chmod(path, 0o600)
        return True
    except OSError:
        return False


def _generate_private_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def _material_from_private_key(
    private_key: ec.EllipticCurvePrivateKey,
    *,
    protection: str,
    trust_tier: str,
) -> DeviceProofMaterial:
    return DeviceProofMaterial(
        public_key=_public_key_pem(private_key),
        key_algorithm=_KEY_ALGORITHM,
        protection=protection,
        trust_tier=trust_tier,
        hardware_signals={},
    )


def _persist_metadata(*, provider: str, material: DeviceProofMaterial) -> None:
    _save_metadata(
        {
            "version": str(_SCHEMA_VERSION),
            "provider": provider,
            "protection": material.protection,
            "trust_tier": material.trust_tier,
            "key_algorithm": material.key_algorithm,
            "public_key_sha256": _public_key_fingerprint(material.public_key),
        }
    )


def _ensure_keyring_material(create_if_missing: bool) -> tuple[DeviceProofMaterial, str] | None:
    private_key = _load_keyring_private_key()
    if private_key is None and create_if_missing:
        generated = _generate_private_key()
        if _save_keyring_private_key(generated):
            private_key = _load_keyring_private_key()
    if private_key is None:
        return None
    return _material_from_private_key(private_key, protection="keyring", trust_tier="os"), "keyring"


def _ensure_file_material(create_if_missing: bool) -> tuple[DeviceProofMaterial, str] | None:
    private_key = _load_file_private_key()
    if private_key is None and create_if_missing:
        generated = _generate_private_key()
        if _save_file_private_key(generated):
            private_key = generated
    if private_key is None:
        return None
    return _material_from_private_key(private_key, protection="file", trust_tier="app"), "file"


def get_device_proof_material() -> DeviceProofMaterial:
    metadata = _load_metadata()
    preferred = metadata.get("provider")
    providers = [preferred] if preferred in {"keyring", "file"} else []
    providers.extend(name for name in ("keyring", "file") if name not in providers)

    for provider in providers:
        if provider == "keyring":
            resolved = _ensure_keyring_material(create_if_missing=False)
        else:
            resolved = _ensure_file_material(create_if_missing=False)
        if resolved is not None:
            material, provider_name = resolved
            _persist_metadata(provider=provider_name, material=material)
            return material

    for provider in providers:
        if provider == "keyring":
            resolved = _ensure_keyring_material(create_if_missing=True)
        else:
            resolved = _ensure_file_material(create_if_missing=True)
        if resolved is not None:
            material, provider_name = resolved
            _persist_metadata(provider=provider_name, material=material)
            return material

    raise RuntimeError("Unable to provision device proof material")


def _load_signing_key() -> ec.EllipticCurvePrivateKey:
    metadata = _load_metadata()
    provider = metadata.get("provider")
    if provider == "keyring":
        private_key = _load_keyring_private_key()
        if private_key is not None:
            return private_key
        raise RuntimeError("Unable to load registered keyring device signing key")
    if provider == "file":
        private_key = _load_file_private_key()
        if private_key is not None:
            return private_key
        raise RuntimeError("Unable to load registered file device signing key")

    keyring_key = _load_keyring_private_key()
    if keyring_key is not None:
        return keyring_key
    file_key = _load_file_private_key()
    if file_key is not None:
        return file_key
    raise RuntimeError("Unable to load device signing key")


def sign_device_challenge(challenge: str) -> str:
    private_key = _load_signing_key()
    signature = private_key.sign(challenge.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
    return base64.b64encode(signature).decode("ascii")


__all__ = ["DeviceProofMaterial", "get_device_proof_material", "sign_device_challenge"]
