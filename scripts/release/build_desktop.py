from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.release.utils import (  # noqa: E402
    current_platform_tag,
    desktop_root,
    read_app_version,
    run,
)


def build(args: argparse.Namespace) -> None:
    root = desktop_root()
    version = args.version or read_app_version(root)
    os_tag, _ = current_platform_tag()

    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "main.py",
        "--standalone",
        "--enable-plugin=pyside6",
        "--include-package=offline",
        "--include-data-dir=gui=gui",
        "--include-data-dir=assets=assets",
        f"--output-dir={args.output_dir}",
        f"--output-filename={args.output_name}",
    ]

    if os_tag == "win":
        cmd.extend(
            [
                f"--product-version={version}",
                f"--company-name={args.company_name}",
                "--include-module=keyring.backends.Windows",
                "--include-module=win32ctypes.core",
                "--windows-console-mode=disable",
            ]
        )
        if args.icon_ico:
            cmd.append(f"--windows-icon-from-ico={args.icon_ico}")

    cmd.extend(args.extra_arg or [])
    run(cmd, cwd=root)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the desktop app with Nuitka.")
    parser.add_argument("--version", help="Override app version (defaults to app_version.py)")
    parser.add_argument("--output-dir", default="dist", help="Nuitka output directory")
    parser.add_argument("--output-name", default="Xiramed", help="Executable base name")
    parser.add_argument("--company-name", default="Xiramed", help="Company name for Windows")
    parser.add_argument("--icon-ico", default="assets/gommage.ico", help="Windows icon path")
    parser.add_argument(
        "--extra-arg",
        action="append",
        help="Extra Nuitka args (repeatable)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    build(args)


if __name__ == "__main__":
    main()
