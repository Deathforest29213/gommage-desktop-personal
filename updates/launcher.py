from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from app_version import get_app_version
from config import settings
from gui.utils import get_resource
from updates.state import (
    clear_pending_update,
    load_update_state,
    mark_installing,
)
from utils import get_datadir


class UpdaterNotFoundError(RuntimeError):
    """Raised when the updater binary cannot be located."""


def _candidate_paths() -> Sequence[Path]:
    configured = getattr(settings, "UPDATES_UPDATER_PATH", None)
    paths: list[Path] = []
    if configured:
        paths.append(Path(configured).expanduser())
    datadir = get_datadir()
    paths.append(datadir / "Updater.exe")
    paths.append(datadir / "Updater")
    executable_dir = Path(sys.executable).parent
    paths.append(executable_dir / "Updater.exe")
    paths.append(executable_dir / "Updater")
    resource_path = Path(get_resource("Updater"))
    paths.append(resource_path)
    resource_win = Path(get_resource("Updater.exe"))
    paths.append(resource_win)
    return paths


def resolve_updater_path() -> Path:
    for path in _candidate_paths():
        if path and path.exists() and path.is_file():
            return path
    raise UpdaterNotFoundError("Updater binary not found. Configure UPDATES_UPDATER_PATH.")


def _restart_command() -> str:
    executable = "Xiramed.exe" if sys.platform == "win32" else "Xiramed"
    return str(Path("Current") / executable)


def launch_updater(
    package_path: Path,
    channel: str,
    target_version: str,
    expected_sha256: str,
    expected_signature: str,
) -> subprocess.Popen[bytes]:
    updater_path = resolve_updater_path()
    datadir = get_datadir()
    log_file = datadir / "updates" / "updater.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    args = [
        str(updater_path),
        "--package",
        str(package_path),
        "--channel",
        channel,
        "--target-version",
        target_version,
        "--current-version",
        get_app_version(),
        "--pid",
        str(os.getpid()),
        "--expected-sha256",
        expected_sha256,
        "--expected-sig-ed25519",
        expected_signature,
        "--restart",
        _restart_command(),
    ]
    env = os.environ.copy()
    log_handle = log_file.open("a", encoding="utf-8")
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
        if startupinfo_cls is not None:
            startupinfo = startupinfo_cls()
            startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
            startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
            proc = subprocess.Popen(
                args,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                env=env,
                startupinfo=startupinfo,
                creationflags=creationflags,
            )
        else:
            proc = subprocess.Popen(
                args,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=creationflags,
            )
    else:
        proc = subprocess.Popen(
            args,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=env,
        )
    return proc


def mark_update_started() -> None:
    state = load_update_state()
    mark_installing(state)


def mark_update_complete() -> None:
    state = load_update_state()
    clear_pending_update(state)


__all__ = [
    "launch_updater",
    "resolve_updater_path",
    "UpdaterNotFoundError",
    "mark_update_started",
    "mark_update_complete",
]
