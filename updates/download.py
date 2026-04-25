from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable, Mapping
from urllib.parse import urlparse

import requests

from config import settings
from updates.verification import verify_sha256, verify_signature
from utils import get_datadir, init_files

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int | None], None]


def _updates_dir() -> Path:
    return get_datadir() / "updates"


def _ensure_updates_dir() -> Path:
    init_files()
    updates_dir = _updates_dir()
    updates_dir.mkdir(parents=True, exist_ok=True)
    return updates_dir


def _filename_from_url(url: str) -> str:
    parsed = urlparse(url)
    name = os.path.basename(parsed.path)
    return name or "update_package.zip"


def _require_str(asset: Mapping[str, object], key: str) -> str:
    value = asset.get(key)
    if isinstance(value, str) and value:
        return value
    raise ValueError(f"Invalid or missing asset field: {key}")


def _optional_int(asset: Mapping[str, object], key: str) -> int | None:
    value = asset.get(key)
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def download_asset(
    asset: Mapping[str, object], progress_cb: ProgressCallback | None = None
) -> Path:
    url = _require_str(asset, "url")
    sha256_expected = _require_str(asset, "sha256").lower()
    signature_b64 = _require_str(asset, "sig_ed25519")
    expected_size = _optional_int(asset, "size_bytes")

    dest_dir = _ensure_updates_dir()
    target_path = dest_dir / _filename_from_url(url)
    temp_path = target_path.with_suffix(target_path.suffix + ".tmp")

    logger.info("Downloading update asset from %s", url)
    try:
        response = requests.get(
            url, stream=True, timeout=getattr(settings, "UPDATES_HTTP_TIMEOUT", 10)
        )
        response.raise_for_status()
        total = None
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                total = int(content_length)
            except ValueError:
                total = None
        if not total and expected_size:
            total = expected_size
        downloaded = 0
        with temp_path.open("wb") as file:
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                file.write(chunk)
                downloaded += len(chunk)
                if progress_cb:
                    progress_cb(downloaded, total)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    if not verify_sha256(temp_path, sha256_expected):
        temp_path.unlink(missing_ok=True)
        raise ValueError("Downloaded asset failed SHA256 validation")

    public_key = getattr(settings, "UPDATES_PUBLIC_KEY_B64", None)
    if not public_key:
        temp_path.unlink(missing_ok=True)
        raise ValueError("UPDATES_PUBLIC_KEY_B64 is not configured")

    try:
        signature_ok = verify_signature(temp_path, signature_b64, public_key)
    except Exception:
        signature_ok = False
    if not signature_ok:
        temp_path.unlink(missing_ok=True)
        raise ValueError("Downloaded asset failed signature verification")

    temp_path.replace(target_path)
    logger.info("Update asset stored at %s", target_path)
    return target_path


__all__ = ["download_asset", "ProgressCallback"]
