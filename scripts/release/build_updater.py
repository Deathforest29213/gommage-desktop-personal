from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.release.utils import (  # noqa: E402
    current_platform_tag,
    run,
    to_goarch,
    to_goos,
)


def build(args: argparse.Namespace) -> Path:
    updater_root = Path(args.updater_repo).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    os_tag, arch_tag = current_platform_tag()
    goos = to_goos(os_tag)
    goarch = to_goarch(arch_tag)

    exe_name = str(args.output_name)
    if goos == "windows" and not exe_name.lower().endswith(".exe"):
        exe_name += ".exe"
    output_path = output_dir / exe_name

    env = os.environ.copy()
    env.update({"GOOS": goos, "GOARCH": goarch, "CGO_ENABLED": "1"})

    public_key = env.get("UPDATES_PUBLIC_KEY_B64", "").strip()
    if not public_key:
        raise RuntimeError("UPDATES_PUBLIC_KEY_B64 is required to build the updater.")
    ldflags = f"-s -w -X main.updatesPublicKeyB64={public_key}"
    cmd = ["go", "build", "-trimpath", "-ldflags", ldflags, "-o", str(output_path), "./cmd/updater"]
    run(cmd, cwd=updater_root, env=env)
    return output_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the updater binary (Go).")
    parser.add_argument("--updater-repo", default="../gommage-updater", help="Path to updater repo")
    parser.add_argument("--output-dir", default="../gommage-updater/dist", help="Output directory")
    parser.add_argument("--output-name", default="Updater", help="Output binary name")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    build(args)


if __name__ == "__main__":
    main()
