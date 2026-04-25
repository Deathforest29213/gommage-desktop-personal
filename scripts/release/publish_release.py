from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Mapping

import requests


def _normalize_api_base(value: str) -> str:
    base = value.strip().rstrip("/")
    if not base.endswith("/v1"):
        base = f"{base}/v1"
    return base


def _read_payload(path: Path, *, default_artifact_type: str) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError("Release payload must be a JSON object.")
    if "channel" not in data or "version" not in data:
        raise RuntimeError("Release payload missing channel/version.")
    assets = data.get("assets")
    if not isinstance(assets, list) or not assets:
        raise RuntimeError("Release payload missing assets.")
    for asset in assets:
        if not isinstance(asset, dict):
            raise RuntimeError("Asset entry must be an object.")
        asset.setdefault("artifact_type", default_artifact_type)
    return data


def _request(
    method: str,
    url: str,
    *,
    token: str,
    payload: Mapping[str, object] | None = None,
    timeout: int = 15,
) -> dict[str, object]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": str(uuid.uuid4()),
    }
    response = requests.request(
        method,
        url,
        headers=headers,
        json=payload,
        timeout=timeout,
    )
    if not response.ok:
        detail = response.text.strip()
        raise RuntimeError(f"API error {response.status_code}: {detail}")
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected response from {url}")
    return data


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Publish a release to the API.")
    parser.add_argument("payload", help="Path to release-payload-<channel>.json")
    parser.add_argument("--api-base", help="Base API URL (defaults to GOMMAGE_API_URL)")
    parser.add_argument("--token", help="Platform JWT (defaults to PLATFORM_JWT)")
    parser.add_argument(
        "--kind",
        default="updates",
        choices=("updates", "installer"),
        help="Release kind (default: updates)",
    )
    parser.add_argument(
        "--state",
        default="live",
        choices=("draft", "staged", "live"),
        help="Release state to apply (default: live)",
    )
    parser.add_argument(
        "--skip-sign",
        action="store_true",
        help="Do not sign manifest when setting state",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=15,
        help="HTTP timeout in seconds (default: 15)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    payload_path = Path(args.payload).resolve()
    if not payload_path.exists():
        raise RuntimeError(f"Payload not found: {payload_path}")

    api_base = args.api_base or os.environ.get("GOMMAGE_API_URL") or ""
    if not api_base:
        raise RuntimeError("Missing API base URL (use --api-base or GOMMAGE_API_URL).")
    api_base = _normalize_api_base(api_base)

    token = args.token or os.environ.get("PLATFORM_JWT") or ""
    if not token:
        raise RuntimeError("Missing platform token (use --token or PLATFORM_JWT).")

    default_artifact_type = "installer" if args.kind == "installer" else "desktop"
    payload = _read_payload(payload_path, default_artifact_type=default_artifact_type)

    release_payload: dict[str, object] = {
        "channel": payload["channel"],
        "version": payload["version"],
        "notes_url": payload.get("notes_url"),
        "assets": payload["assets"],
    }

    ops_prefix = "installers" if args.kind == "installer" else "updates"
    create_url = f"{api_base}/ops/{ops_prefix}/releases"
    release = _request(
        "POST", create_url, token=token, payload=release_payload, timeout=args.timeout
    )
    release_id = release.get("id")
    if not isinstance(release_id, str) or not release_id:
        raise RuntimeError("Release creation did not return an id.")

    rollout_raw = payload.get("rollout")
    rollout: int | None = None
    if isinstance(rollout_raw, bool):
        rollout = int(rollout_raw)
    elif isinstance(rollout_raw, int):
        rollout = rollout_raw
    elif isinstance(rollout_raw, str) and rollout_raw.strip().isdigit():
        rollout = int(rollout_raw.strip())

    if rollout is not None:
        rollout_url = f"{api_base}/ops/{ops_prefix}/releases/{release_id}/rollout"
        _request(
            "PUT",
            rollout_url,
            token=token,
            payload={"rollout_percentage": rollout},
            timeout=args.timeout,
        )

    state_url = f"{api_base}/ops/{ops_prefix}/releases/{release_id}/state"
    _request(
        "PUT",
        state_url,
        token=token,
        payload={"state": args.state, "sign_manifest": not args.skip_sign},
        timeout=args.timeout,
    )

    print(release_id)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise
