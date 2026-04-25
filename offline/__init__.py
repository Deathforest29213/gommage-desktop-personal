"""
Offline support utilities.

The actual implementations live in ``offline.verification`` and
``offline.migrator``. Importing those modules eagerly at package import time
creates circular import issues (e.g. config -> bootstrap -> offline ->
data_platform -> config). We therefore lazily expose their public symbols here.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

_VERIFICATION_EXPORTS = {
    "VerificationResult",
    "OfflineVerificationError",
    "OfflineSignatureError",
    "OfflineMetadataMismatch",
    "OfflineChecksumMismatch",
    "configure_offline_public_key",
    "canonicalize_payload",
    "verify_signed_payload",
    "verify_signed_bytes",
    "OPS_SIGNING_PUBLIC_KEY_PEM",
    "OPS_SIGNING_KID",
}

_MIGRATOR_EXPORTS = {
    "MigrationStats",
    "OfflineMigrationError",
    "sync_offline_artifacts",
}

__all__ = sorted(_VERIFICATION_EXPORTS | _MIGRATOR_EXPORTS)

if TYPE_CHECKING:
    from .migrator import (  # noqa: F401
        MigrationStats,
        OfflineMigrationError,
        sync_offline_artifacts,
    )
    from .verification import (  # noqa: F401
        OPS_SIGNING_KID,
        OPS_SIGNING_PUBLIC_KEY_PEM,
        OfflineChecksumMismatch,
        OfflineMetadataMismatch,
        OfflineSignatureError,
        OfflineVerificationError,
        VerificationResult,
        canonicalize_payload,
        configure_offline_public_key,
        verify_signed_bytes,
        verify_signed_payload,
    )


def _load_symbol(module_name: str, symbol: str) -> object:
    module = import_module(module_name)
    value = getattr(module, symbol)
    globals()[symbol] = value  # Cache for future access
    return value


def __getattr__(name: str) -> object:  # pragma: no cover - import hook
    if name in _VERIFICATION_EXPORTS:
        return _load_symbol("offline.verification", name)
    if name in _MIGRATOR_EXPORTS:
        return _load_symbol("offline.migrator", name)
    raise AttributeError(f"module 'offline' has no attribute '{name}'") from None


def __dir__() -> list[str]:  # pragma: no cover - convenience helper
    return sorted(globals().keys() | _VERIFICATION_EXPORTS | _MIGRATOR_EXPORTS)
