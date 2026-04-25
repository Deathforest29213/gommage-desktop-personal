from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nacl.signing import SigningKey  # noqa: E402

from scripts.release.utils import read_app_version  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build installer release payload JSON.")
    parser.add_argument("--channel", required=True, help="Release channel (stable/beta)")
    parser.add_argument("--base-url", required=True, help="Base URL where installers are hosted")
    parser.add_argument("--version", help="Override app version")
    parser.add_argument("--notes-url", help="Release notes URL")
    parser.add_argument(
        "--artifact-type",
        default="installer",
        help="Asset type label (default: installer)",
    )
    parser.add_argument("--rollout", type=int, help="Rollout percentage (0-100)")
    parser.add_argument(
        "--asset",
        action="append",
        nargs=3,
        metavar=("OS", "ARCH", "PATH"),
        required=True,
        help="Asset entry: <os> <arch> <path>",
    )
    parser.add_argument("--output", required=True, help="Output payload path")
    parser.add_argument("--private-key-b64", help="Ed25519 signing key (base64)")
    return parser.parse_args()


def _load_signing_key(value: str) -> SigningKey:
    raw = base64.b64decode(value)
    if len(raw) == 64:
        raw = raw[:32]
    if len(raw) != 32:
        raise RuntimeError("Signing key must be 32-byte seed (base64).")
    return SigningKey(raw)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sign_file(key: SigningKey, path: Path) -> str:
    data = path.read_bytes()
    signature = key.sign(data).signature
    return base64.b64encode(signature).decode("ascii")


def _load_key(args: argparse.Namespace) -> SigningKey:
    key_b64 = (
        args.private_key_b64
        or os.environ.get("INSTALLER_SIGNING_KEY_B64")
        or os.environ.get("UPDATES_SIGNING_KEY_B64")
    )
    if not key_b64:
        raise RuntimeError(
            "Missing signing key. Use --private-key-b64 or INSTALLER_SIGNING_KEY_B64."
        )
    return _load_signing_key(key_b64)


def main() -> None:
    args = parse_args()
    version = args.version or read_app_version()
    base_url = args.base_url.rstrip("/")
    signing_key = _load_key(args)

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
                "url": f"{base_url}/{path.name}",
                "sha256": _sha256_file(path),
                "sig_ed25519": _sign_file(signing_key, path),
                "size_bytes": path.stat().st_size,
            }
        )

    payload: dict[str, object] = {
        "channel": args.channel,
        "version": version,
        "assets": assets,
    }
    if args.rollout is not None:
        payload["rollout"] = args.rollout
    if args.notes_url:
        payload["notes_url"] = args.notes_url

    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
