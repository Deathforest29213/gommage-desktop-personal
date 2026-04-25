from __future__ import annotations

import platform
import subprocess
from pathlib import Path
from typing import Iterable


def desktop_root() -> Path:
    return Path(__file__).resolve().parents[2]


def read_app_version(root: Path | None = None) -> str:
    root = root or desktop_root()
    version_path = root / "app_version.py"
    text = version_path.read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("APP_VERSION") and "=" in line:
            _, value = line.split("=", 1)
            return value.strip().strip('"').strip("'")
    raise RuntimeError("APP_VERSION not found in app_version.py")


def run(cmd: Iterable[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    result = subprocess.run(list(cmd), cwd=cwd, env=env, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(cmd)}")


def current_platform_tag() -> tuple[str, str]:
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


def to_goos(os_tag: str) -> str:
    if os_tag == "win":
        return "windows"
    if os_tag == "mac":
        return "darwin"
    return os_tag


def to_goarch(arch_tag: str) -> str:
    if arch_tag == "x64":
        return "amd64"
    return arch_tag
