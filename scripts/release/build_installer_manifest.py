from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.release.utils import read_app_version  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build installer manifest JSON.")
    parser.add_argument("--channel", required=True, help="Release channel (stable/beta)")
    parser.add_argument("--base-url", required=True, help="Base URL where installers are hosted")
    parser.add_argument("--version", help="Override app version")
    parser.add_argument("--released-at", help="Release timestamp (ISO 8601, defaults to now UTC)")
    parser.add_argument("--notes-url", help="Release notes URL")
    parser.add_argument(
        "--artifact-type",
        default="installer",
        help="Asset type label (default: installer)",
    )
    parser.add_argument(
        "--asset",
        action="append",
        nargs=3,
        metavar=("OS", "ARCH", "PATH"),
        required=True,
        help="Asset entry: <os> <arch> <path>",
    )
    parser.add_argument("--output", required=True, help="Output manifest path")
    return parser.parse_args()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> None:
    args = parse_args()
    version = args.version or read_app_version()
    base_url = args.base_url.rstrip("/")
    released_at = args.released_at or _now_utc_iso()

    assets: list[dict[str, object]] = []
    for os_tag, arch_tag, path_str in args.asset:
        path = Path(path_str).resolve()
        if not path.exists() or not path.is_file():
            raise RuntimeError(f"Asset not found: {path}")
        assets.append(
            {
                "os": os_tag,
                "arch": arch_tag,
                "artifact_type": args.artifact_type,
                "filename": path.name,
                "url": f"{base_url}/{path.name}",
                "sha256": _sha256_file(path),
                "size_bytes": path.stat().st_size,
            }
        )

    payload: dict[str, object] = {
        "channel": args.channel,
        "version": version,
        "released_at": released_at,
        "assets": assets,
    }
    if args.notes_url:
        payload["notes_url"] = args.notes_url

    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
