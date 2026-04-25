from __future__ import annotations

import hashlib
import hmac
import logging
import platform
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Mapping, Sequence, Tuple, cast

import requests

from app_version import get_app_version
from config import settings
from updates.download import ProgressCallback, download_asset
from updates.manifest import ManifestSignatureError, parse_signed_manifest
from updates.state import (
    UpdateState,
    load_update_state,
    save_update_state,
    set_pending_update,
    touch_last_checked,
)

logger = logging.getLogger(__name__)


ManifestMapping = Mapping[str, object]


@dataclass(slots=True)
class UpdateCheckResult:
    status: "UpdateStatus"
    manifest: ManifestMapping | None = None
    error: str | None = None
    etag: str | None = None


class UpdateStatus(str, Enum):
    UP_TO_DATE = "up_to_date"
    UPDATE_AVAILABLE = "update_available"
    NOT_MODIFIED = "not_modified"
    ERROR = "error"


def _manifest_url(channel: str) -> str:
    base = settings.GOMMAGE_API_URL.rstrip("/")
    return f"{base}/updates/{channel}/manifest.json"


def _in_rollout(identifier: str, manifest: ManifestMapping) -> bool:
    rollout_value = manifest.get("rollout", 100)
    rollout = 100
    if isinstance(rollout_value, int) and not isinstance(rollout_value, bool):
        rollout = rollout_value
    elif isinstance(rollout_value, str):
        try:
            rollout = int(rollout_value.strip())
        except ValueError:
            rollout = 100
    rollout = max(0, min(rollout, 100))
    if rollout >= 100:
        return True
    secret = getattr(settings, "UPDATES_ROLLOUT_SECRET", None)
    if not secret:
        return True
    if not identifier:
        return False
    digest = hmac.new(secret.encode("utf-8"), identifier.encode("utf-8"), hashlib.sha256).digest()
    bucket = int.from_bytes(digest[:4], byteorder="big") % 100
    return bucket < rollout


def _device_identifier() -> str:
    try:
        from utils import compute_device_fingerprint
    except ImportError:
        return ""
    try:
        return compute_device_fingerprint()
    except Exception:  # pragma: no cover - defensive
        return ""


def fetch_manifest(
    channel: str, etag: str | None
) -> tuple[ManifestMapping | None, str | None, int]:
    headers = {}
    if etag:
        headers["If-None-Match"] = etag
    response = requests.get(
        _manifest_url(channel),
        headers=headers,
        timeout=getattr(settings, "UPDATES_HTTP_TIMEOUT", 10),
    )
    if response.status_code == 304:
        return None, etag, response.status_code
    response.raise_for_status()
    new_etag = response.headers.get("ETag")
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("Manifest response is not a JSON object")
    public_key = getattr(settings, "UPDATES_MANIFEST_PUBLIC_KEY_B64", None)
    if not public_key:
        raise ValueError("UPDATES_MANIFEST_PUBLIC_KEY_B64 is not configured")
    try:
        payload = parse_signed_manifest(data, public_key)
    except ManifestSignatureError as exc:
        raise ValueError(str(exc)) from exc
    return cast(dict[str, object], payload), new_etag, response.status_code


def check_for_updates() -> UpdateCheckResult:
    channel = getattr(settings, "UPDATES_CHANNEL", "stable")
    state: UpdateState = load_update_state()
    try:
        manifest, etag, status_code = fetch_manifest(channel, state.etag)
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Failed to fetch manifest: %s", exc)
        state = touch_last_checked(state, state.last_version)
        save_update_state(state)
        return UpdateCheckResult(UpdateStatus.ERROR, error=str(exc))

    if status_code == 304:
        logger.info("Manifest not modified (channel=%s)", channel)
        state = touch_last_checked(state, state.last_version)
        save_update_state(state)
        return UpdateCheckResult(UpdateStatus.NOT_MODIFIED, etag=state.etag)

    if manifest is None:
        state = touch_last_checked(state, state.last_version)
        save_update_state(state)
        return UpdateCheckResult(UpdateStatus.ERROR, error="Manifest payload missing")

    state.etag = etag
    version_for_state = manifest.get("version")
    state = touch_last_checked(
        state,
        version_for_state if isinstance(version_for_state, str) else None,
    )
    save_update_state(state)

    current_version = get_app_version()
    manifest_version_obj = manifest.get("version")
    if not isinstance(manifest_version_obj, str) or not manifest_version_obj:
        return UpdateCheckResult(
            UpdateStatus.ERROR, manifest=manifest, etag=etag, error="Manifest missing version"
        )
    manifest_version = manifest_version_obj

    if manifest_version == current_version:
        logger.info("Application already on latest version (%s)", current_version)
        return UpdateCheckResult(UpdateStatus.UP_TO_DATE, manifest=manifest, etag=etag)

    identifier = _device_identifier()
    if not _in_rollout(identifier, manifest):
        logger.info("Device outside rollout percentage for version %s", manifest_version)
        return UpdateCheckResult(UpdateStatus.UP_TO_DATE, manifest=manifest, etag=etag)

    logger.info("Update available: %s -> %s", current_version, manifest_version)
    return UpdateCheckResult(UpdateStatus.UPDATE_AVAILABLE, manifest=manifest, etag=etag)


def get_current_platform() -> Tuple[str, str]:
    system = platform.system().lower()
    arch = platform.machine().lower()
    if "windows" in system:
        os_name = "win"
    elif "darwin" in system or "mac" in system:
        os_name = "mac"
    elif "linux" in system:
        os_name = "linux"
    else:
        os_name = system

    if arch in ("x86_64", "amd64"):
        machine = "x64"
    elif arch in ("arm64", "aarch64"):
        machine = "arm64"
    else:
        machine = arch
    return os_name, machine


def _select_asset(manifest: ManifestMapping) -> Mapping[str, object]:
    assets_obj = manifest.get("assets", [])
    if not isinstance(assets_obj, Sequence):
        raise ValueError("Manifest assets field is not a sequence")
    target_os, target_arch = get_current_platform()
    for candidate in assets_obj:
        if not isinstance(candidate, Mapping):
            continue
        os_value = candidate.get("os")
        arch_value = candidate.get("arch")
        if os_value == target_os and arch_value == target_arch:
            return candidate
    raise ValueError(f"No asset found for os={target_os} arch={target_arch}")


def download_update(manifest: ManifestMapping, progress_cb: ProgressCallback | None = None) -> Path:
    asset = _select_asset(manifest)
    package_path = download_asset(asset, progress_cb=progress_cb)
    version_value = manifest.get("version")
    version = version_value if isinstance(version_value, str) else ""
    if not version:
        raise ValueError("Manifest missing version")
    channel_value = manifest.get("channel", getattr(settings, "UPDATES_CHANNEL", "stable"))
    channel = str(channel_value) if not isinstance(channel_value, str) else channel_value
    state = load_update_state()
    set_pending_update(state, channel=channel, version=version, package_path=package_path)
    return package_path


__all__ = [
    "UpdateCheckResult",
    "UpdateStatus",
    "check_for_updates",
    "download_update",
    "get_current_platform",
]
