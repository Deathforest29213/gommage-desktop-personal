"""Auto-update support for the desktop application."""

from .service import (
    UpdateCheckResult,
    UpdateStatus,
    check_for_updates,
    download_update,
    get_current_platform,
)

__all__ = [
    "UpdateCheckResult",
    "UpdateStatus",
    "check_for_updates",
    "download_update",
    "get_current_platform",
]
