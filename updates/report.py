from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Literal, Mapping

import requests

from config import settings
from updates.state import load_update_state
from utils import compute_device_fingerprint

logger = logging.getLogger(__name__)

TelemetryOS = Literal["win", "mac", "linux"]
TelemetryArch = Literal["x64", "arm64"]
TelemetryResult = Literal["download_success", "download_error", "apply_success", "apply_error"]


def _report_url() -> str:
    base = settings.GOMMAGE_API_URL.rstrip("/")
    return f"{base}/updates/report"


def send_report(
    result: TelemetryResult,
    manifest: Mapping[str, object],
    error_code: str | None = None,
) -> None:
    channel_value = manifest.get("channel", getattr(settings, "UPDATES_CHANNEL", "stable"))
    channel = channel_value if isinstance(channel_value, str) else str(channel_value)
    version_value = manifest.get("version", "")
    version = version_value if isinstance(version_value, str) else str(version_value)
    state = load_update_state()
    os_name, arch_name = get_current_platform()
    payload: dict[str, object] = {
        "channel": channel,
        "version": version,
        "previous_version": state.last_version,
        "os": os_name,
        "arch": arch_name,
        "result": result,
        "error_code": error_code,
        "device_id": compute_device_fingerprint(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    try:
        requests.post(
            _report_url(),
            json=payload,
            timeout=getattr(settings, "UPDATES_HTTP_TIMEOUT", 10),
        )
    except Exception as exc:  # pragma: no cover - best effort
        logger.warning("Failed to send update report: %s", exc, exc_info=False)


def get_current_platform() -> tuple[TelemetryOS, TelemetryArch]:
    from typing import cast

    from updates.service import get_current_platform as svc_platform

    return cast(tuple[TelemetryOS, TelemetryArch], svc_platform())


__all__ = ["send_report"]
