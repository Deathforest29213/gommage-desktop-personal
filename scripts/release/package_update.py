from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.release.utils import current_platform_tag, read_app_version  # noqa: E402


def add_tree(zipf: zipfile.ZipFile, base_dir: Path) -> None:
    for path in base_dir.rglob("*"):
        if path.is_dir():
            continue
        arcname = path.relative_to(base_dir).as_posix()
        zipf.write(path, arcname)


def package(args: argparse.Namespace) -> Path:
    input_dir = Path(args.input_dir).resolve()
    if not input_dir.exists() or not input_dir.is_dir():
        raise RuntimeError(f"Input dir not found: {input_dir}")

    version = args.version or read_app_version()
    os_tag, arch_tag = current_platform_tag()
    target_os = args.os or os_tag
    target_arch = args.arch or arch_tag

    exe_name = args.exe_name
    if exe_name is None:
        exe_name = "Xiramed.exe" if target_os == "win" else "Xiramed"

    exe_path = input_dir / exe_name
    if not exe_path.exists():
        raise RuntimeError(f"Executable not found: {exe_path}")

    output = Path(args.output) if args.output else None
    if output is None:
        out_dir = Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        output = out_dir / f"app-{version}-{target_os}-{target_arch}.zip"
    output = output.resolve()

    updater_path = Path(args.updater).resolve() if args.updater else None
    updater_name = args.updater_name
    if updater_path:
        if not updater_path.exists():
            raise RuntimeError(f"Updater not found: {updater_path}")
        if updater_name is None:
            updater_name = "Updater.exe" if target_os == "win" else "Updater"

    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zipf:
        add_tree(zipf, input_dir)
        if updater_path and updater_name:
            existing = input_dir / updater_name
            if not existing.exists():
                zipf.write(updater_path, updater_name)

    return output


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a flat update ZIP package.")
    parser.add_argument("--input-dir", required=True, help="Path to the built app directory")
    parser.add_argument("--output", help="Output ZIP path")
    parser.add_argument("--output-dir", default="dist/updates", help="Default output dir")
    parser.add_argument("--version", help="Override version (defaults to app_version.py)")
    parser.add_argument("--os", help="OS tag (win/mac/linux)")
    parser.add_argument("--arch", help="Arch tag (x64/arm64)")
    parser.add_argument("--exe-name", help="Executable name inside the package")
    parser.add_argument("--updater", help="Path to Updater binary to include")
    parser.add_argument("--updater-name", help="Name of updater inside the package")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out = package(args)
    print(out)


if __name__ == "__main__":
    main()
