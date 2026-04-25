import json
from pathlib import Path

import pytest

from device_security import (
    _generate_private_key,
    _serialize_private_key,
    get_device_proof_material,
    sign_device_challenge,
)


def test_device_security_file_fallback_is_persistent(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    metadata_path = tmp_path / "device_identity.json"
    private_key_path = tmp_path / "device_private_key.pem"

    monkeypatch.setattr("device_security.keyring", None)
    monkeypatch.setattr("device_security._get_datadir", lambda: tmp_path)
    monkeypatch.setattr("device_security._metadata_path", lambda: metadata_path)
    monkeypatch.setattr("device_security._private_key_path", lambda: private_key_path)

    first = get_device_proof_material()
    second = get_device_proof_material()

    assert first.public_key == second.public_key
    assert first.protection == "file"
    assert first.trust_tier == "app"
    assert metadata_path.exists()
    assert private_key_path.exists()


def test_device_security_can_sign_challenge(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    metadata_path = tmp_path / "device_identity.json"
    private_key_path = tmp_path / "device_private_key.pem"

    monkeypatch.setattr("device_security.keyring", None)
    monkeypatch.setattr("device_security._get_datadir", lambda: tmp_path)
    monkeypatch.setattr("device_security._metadata_path", lambda: metadata_path)
    monkeypatch.setattr("device_security._private_key_path", lambda: private_key_path)

    get_device_proof_material()
    signature = sign_device_challenge("challenge-123")

    assert isinstance(signature, str)
    assert len(signature) > 10


def test_device_security_falls_back_when_keyring_write_is_not_readable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    metadata_path = tmp_path / "device_identity.json"
    private_key_path = tmp_path / "device_private_key.pem"

    class BrokenKeyring:
        def get_password(self, service: str, username: str) -> None:
            return None

        def set_password(self, service: str, username: str, password: str) -> None:
            return None

    monkeypatch.setattr("device_security.keyring", BrokenKeyring())
    monkeypatch.setattr("device_security._get_datadir", lambda: tmp_path)
    monkeypatch.setattr("device_security._metadata_path", lambda: metadata_path)
    monkeypatch.setattr("device_security._private_key_path", lambda: private_key_path)

    material = get_device_proof_material()
    signature = sign_device_challenge("challenge-123")

    assert material.protection == "file"
    assert private_key_path.exists()
    assert isinstance(signature, str)
    assert len(signature) > 10


def test_device_security_does_not_rotate_signing_key_when_registered_provider_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    metadata_path = tmp_path / "device_identity.json"
    private_key_path = tmp_path / "device_private_key.pem"

    class BrokenKeyring:
        def get_password(self, service: str, username: str) -> None:
            return None

        def set_password(self, service: str, username: str, password: str) -> None:
            return None

    monkeypatch.setattr("device_security.keyring", BrokenKeyring())
    monkeypatch.setattr("device_security._get_datadir", lambda: tmp_path)
    monkeypatch.setattr("device_security._metadata_path", lambda: metadata_path)
    monkeypatch.setattr("device_security._private_key_path", lambda: private_key_path)

    metadata_path.write_text(
        json.dumps(
            {
                "version": "1",
                "provider": "keyring",
                "protection": "keyring",
                "trust_tier": "os",
                "key_algorithm": "ecdsa-p256-sha256",
                "public_key_sha256": "stale",
            }
        ),
        encoding="utf-8",
    )
    private_key_path.write_text(
        _serialize_private_key(_generate_private_key()),
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="registered keyring"):
        sign_device_challenge("challenge-123")

    persisted = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert persisted["provider"] == "keyring"
