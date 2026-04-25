from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
from argparse import Namespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nacl.signing import SigningKey  # noqa: E402

from scripts.release import (  # noqa: E402
    build_desktop,
    build_updater,
    package_update,
)
from scripts.release.utils import (  # noqa: E402
    current_platform_tag,
    desktop_root,
    read_app_version,
)


def find_latest_dist(dist_dir: Path) -> Path:
    candidates = list(dist_dir.glob("*.dist"))
    if not candidates:
        raise RuntimeError(f"No .dist directory found in {dist_dir}")
    return max(candidates, key=lambda p: p.stat().st_mtime)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build, package, and sign an update release.")
    parser.add_argument("--channel", required=True, help="Release channel (stable/beta)")
    parser.add_argument("--base-url", required=True, help="Base URL where artifacts will be hosted")
    parser.add_argument("--notes-url", help="Release notes URL")
    parser.add_argument("--rollout", type=int, help="Rollout percentage (0-100)")
    parser.add_argument("--artifact-type", default="desktop", help="Asset type label")
    parser.add_argument("--version", help="Override app version")
    parser.add_argument("--os", help="OS tag (win/mac/linux)")
    parser.add_argument("--arch", help="Arch tag (x64/arm64)")
    parser.add_argument("--input-dir", help="Path to built .dist directory")
    parser.add_argument(
        "--output-dir", default="dist/updates", help="Output directory for ZIP/payload"
    )
    parser.add_argument("--zip-output", help="Explicit ZIP output path")
    parser.add_argument("--payload-output", help="Explicit release payload output path")
    parser.add_argument("--skip-build-desktop", action="store_true", help="Skip desktop build")
    parser.add_argument("--skip-build-updater", action="store_true", help="Skip updater build")
    parser.add_argument("--updater-repo", default="../gommage-updater", help="Updater repo path")
    parser.add_argument(
        "--updater-output-dir", default="../gommage-updater/dist", help="Updater output dir"
    )
    parser.add_argument("--updater-path", help="Path to existing updater binary")
    parser.add_argument("--private-key-b64", help="Ed25519 signing key (base64)")
    parser.add_argument("--extra-nuitka-arg", action="append", help="Extra args for Nuitka")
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


def _build_release_payload(
    args: argparse.Namespace,
    *,
    zip_path: Path,
    version: str,
    target_os: str,
    target_arch: str,
) -> dict[str, object]:
    if args.base_url:
        base = args.base_url.rstrip("/")
        asset_url = f"{base}/{zip_path.name}"
    else:
        raise RuntimeError("Provide --base-url.")

    key_b64 = args.private_key_b64 or os.environ.get("UPDATES_SIGNING_KEY_B64")
    if not key_b64:
        raise RuntimeError(
            "Missing zip signing key. Use --private-key-b64 or UPDATES_SIGNING_KEY_B64."
        )
    key = _load_signing_key(key_b64)

    payload: dict[str, object] = {
        "version": version,
        "channel": args.channel,
        "assets": [
            {
                "os": target_os,
                "arch": target_arch,
                "artifact_type": args.artifact_type,
                "url": asset_url,
                "sha256": _sha256_file(zip_path),
                "sig_ed25519": _sign_file(key, zip_path),
                "size_bytes": zip_path.stat().st_size,
            }
        ],
    }

    if args.rollout is not None:
        payload["rollout"] = args.rollout
    if args.notes_url:
        payload["notes_url"] = args.notes_url
    return payload


def main() -> None:
    args = parse_args()
    root = desktop_root()
    version = args.version or read_app_version(root)
    os_tag, arch_tag = current_platform_tag()
    target_os = args.os or os_tag
    target_arch = args.arch or arch_tag

    if not args.skip_build_desktop:
        build_desktop.build(
            Namespace(
                version=version,
                output_dir="dist",
                output_name="Xiramed",
                company_name="Xiramed",
                icon_ico="assets/gommage.ico",
                extra_arg=args.extra_nuitka_arg,
            )
        )

    updater_path: Path | None = None
    if args.updater_path:
        updater_path = Path(args.updater_path).resolve()
    elif not args.skip_build_updater:
        if target_os != os_tag or target_arch != arch_tag:
            raise RuntimeError(
                "Updater build must run on the target platform. "
                "Pass --updater-path or build on the target OS/arch."
            )
        updater_path = build_updater.build(
            Namespace(
                updater_repo=args.updater_repo,
                output_dir=args.updater_output_dir,
                output_name="Updater",
            )
        )

    input_dir = (
        Path(args.input_dir).resolve() if args.input_dir else find_latest_dist(root / "dist")
    )

    zip_path = package_update.package(
        Namespace(
            input_dir=str(input_dir),
            output=args.zip_output,
            output_dir=args.output_dir,
            version=version,
            os=target_os,
            arch=target_arch,
            exe_name=None,
            updater=str(updater_path) if updater_path else None,
            updater_name=None,
        )
    )

    payload = _build_release_payload(
        args,
        zip_path=Path(zip_path),
        version=version,
        target_os=target_os,
        target_arch=target_arch,
    )
    payload_path = (
        Path(args.payload_output)
        if args.payload_output
        else Path(args.output_dir) / f"release-payload-{args.channel}.json"
    )
    payload_path.parent.mkdir(parents=True, exist_ok=True)
    payload_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(zip_path)
    print(payload_path)


if __name__ == "__main__":
    main()
