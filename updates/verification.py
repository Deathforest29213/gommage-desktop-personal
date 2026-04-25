from __future__ import annotations

import base64
import hashlib
from pathlib import Path


def verify_sha256(path: Path, expected_hex: str) -> bool:
    hasher = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest() == expected_hex.lower()


def verify_signature(path: Path, signature_b64: str, public_key_b64: str) -> bool:
    from nacl.signing import VerifyKey

    try:
        verify_key = VerifyKey(base64.b64decode(public_key_b64, validate=True))
        data = path.read_bytes()
        signature = base64.b64decode(signature_b64, validate=True)
        verify_key.verify(data, signature)
        return True
    except Exception:
        return False


__all__ = ["verify_sha256", "verify_signature"]
