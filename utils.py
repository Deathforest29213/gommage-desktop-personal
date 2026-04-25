import hashlib
import importlib
import os
import pathlib
import platform
import re
import subprocess
import sys
import uuid
from datetime import date
from typing import Callable, ClassVar, Protocol, TypeVar, cast
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent

from app_version import get_app_version


def get_loading_gif_path(theme: str) -> str:
    variant = "dark" if theme == "dark" else "light"
    return str(pathlib.Path("assets") / "gif" / f"button_loading_{variant}.gif")


def get_datadir() -> pathlib.Path:
    home = pathlib.Path.home()
    if sys.platform == "linux":
        return home / ".local" / "share" / "gommage-desktop"
    elif sys.platform == "darwin":
        return home / "Library" / "Application Support" / "gommage-desktop"
    else:
        return home / "AppData" / "Local" / "Xiramed Desktop"


def init_files() -> None:
    data_dir = get_datadir()
    if not os.path.exists(data_dir):
        os.makedirs(data_dir)


_DESCRIPTOR_CACHE: str | None = None


T = TypeVar("T")


class SingletonMeta(type):
    _instances: ClassVar[dict[type[object], object]] = {}

    def __call__(cls: type[T], *args: object, **kwargs: object) -> T:
        cache = SingletonMeta._instances
        if cls not in cache:
            inst = cast(T, type.__call__(cls, *args, **kwargs))
            cache[cls] = inst
        return cast(T, cache[cls])


class QtSignal(Protocol):
    def connect(self, slot: object, /, *args: object, **kwargs: object) -> object: ...
    def emit(self, *args: object, **kwargs: object) -> None: ...


def coalesce_date(d: date | None, default: date = date.max) -> date:
    return d if d is not None else default


def get_query_param(url: str, query_param: str) -> str | None:
    parsed_url = urlparse(url)
    query_params = parse_qs(parsed_url.query)
    values = query_params.get(query_param)
    if not values:
        return None
    return values[0]


def handle_enter_escape(
    event: QKeyEvent,
    on_enter: Callable[[], None],
    on_escape: Callable[[], None] | None = None,
) -> bool:
    """
    Detecta Enter/Escape para disparar callbacks en formularios.
    Devuelve True si la tecla fue consumida.
    """
    if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        on_enter()
        event.accept()
        return True

    if on_escape is not None and event.key() == Qt.Key.Key_Escape:
        on_escape()
        event.accept()
        return True

    return False


def _read_text_file(path: str) -> str:
    try:
        return pathlib.Path(path).read_text(encoding="utf-8").strip()
    except (FileNotFoundError, OSError, UnicodeDecodeError):
        return ""


def _run_command(args: list[str]) -> str:
    try:
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
            if startupinfo_cls is not None:
                startupinfo = startupinfo_cls()
                startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
                startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
                completed = subprocess.run(
                    args,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=2,
                    startupinfo=startupinfo,
                    creationflags=creationflags,
                )
            else:
                completed = subprocess.run(
                    args,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=2,
                    creationflags=creationflags,
                )
        else:
            completed = subprocess.run(
                args,
                capture_output=True,
                text=True,
                check=False,
                timeout=2,
            )
        return completed.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _parse_os_release(text: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip().strip('"')
    return data


def _descriptor_part(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.split())


def _normalize_identifier(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(str(value).strip().split())


def _normalize_architecture(value: str | None) -> str:
    normalized = _normalize_identifier(value)
    lowered = normalized.lower()
    if lowered in {"x64", "amd64", "x86_64"}:
        return "x64"
    if lowered in {"arm64", "aarch64"}:
        return "arm64"
    if lowered in {"x86", "i386", "i686"}:
        return "x86"
    return normalized


def _is_invalid_windows_identifier(value: str | None) -> bool:
    normalized = _normalize_identifier(value).strip("'\"")
    if not normalized:
        return True

    lowered = normalized.lower()
    if lowered in {
        "none",
        "null",
        "serialnumber",
        "processorid",
        "uuid",
        "to be filled by o.e.m.",
        "to be filled by oem",
        "default string",
        "system serial number",
        "unknown",
    }:
        return True

    compact = re.sub(r"[^0-9a-f]", "", lowered)
    if compact and (set(compact) <= {"0"} or set(compact) <= {"f"}):
        return True
    return False


def _fallback_fingerprint_source() -> str:
    # Deterministic fallback when hardware identifiers are unavailable.
    mac = uuid.getnode()
    uname = platform.uname()
    parts = [
        platform.system(),
        platform.release(),
        platform.version(),
        _normalize_architecture(uname.machine),
        uname.processor,
        uname.node,
    ]
    if mac:
        parts.append(f"{mac:012x}")
    return "::".join(part for part in (_normalize_identifier(p) for p in parts) if part)


def compute_device_fingerprint() -> str:
    system = platform.system().lower()
    identifiers: list[str] = []

    if system == "linux":
        for candidate in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            machine_id = _read_text_file(candidate)
            if machine_id:
                identifiers.append(machine_id)
                break
        for path in (
            "/sys/class/dmi/id/product_uuid",
            "/sys/class/dmi/id/product_serial",
            "/sys/class/dmi/id/board_serial",
        ):
            value = _read_text_file(path)
            if value and value.lower() not in {"unknown", "none"}:
                identifiers.append(value)
        output = _run_command(["udevadm", "info", "--query=property", "--name=sda"])
        for line in output.splitlines():
            if not line.startswith("ID_SERIAL="):
                continue
            value = line.split("=", 1)[-1].strip()
            if value and value.lower() not in {"unknown", "none"}:
                identifiers.append(value)
    elif system == "windows":
        machine_guid_identifier = ""
        winreg_module = None
        try:
            winreg_module = importlib.import_module("winreg")
        except Exception:
            winreg_module = None
        if winreg_module is not None:
            try:
                open_key = cast(
                    Callable[[object, str], object] | None,
                    getattr(winreg_module, "OpenKey", None),
                )
                hkey_local_machine = getattr(winreg_module, "HKEY_LOCAL_MACHINE", None)
                query_value_ex = cast(
                    Callable[[object, str], tuple[object, object]] | None,
                    getattr(winreg_module, "QueryValueEx", None),
                )
                close_key = cast(
                    Callable[[object], None] | None,
                    getattr(winreg_module, "CloseKey", None),
                )
                if (
                    open_key is not None
                    and query_value_ex is not None
                    and hkey_local_machine is not None
                ):
                    key_handle = open_key(hkey_local_machine, r"SOFTWARE\Microsoft\Cryptography")
                    try:
                        machine_guid, _ = query_value_ex(key_handle, "MachineGuid")
                        machine_guid_value = _normalize_identifier(str(machine_guid)).strip("'\"")
                        if not _is_invalid_windows_identifier(machine_guid_value):
                            machine_guid_identifier = f"machine_guid:{machine_guid_value.lower()}"
                    finally:
                        if close_key is not None:
                            close_key(key_handle)
            except Exception:
                pass
        if machine_guid_identifier:
            # Prefer a single stable Windows identifier instead of hashing a
            # variable set of partially successful probes.
            identifiers.append(machine_guid_identifier)
        else:
            powershell_commands: list[tuple[str, str]] = [
                (
                    "csproduct_uuid",
                    "Get-CimInstance Win32_ComputerSystemProduct | Select-Object -ExpandProperty UUID",
                ),
                (
                    "bios_serial",
                    "Get-CimInstance Win32_BIOS | Select-Object -ExpandProperty SerialNumber",
                ),
                (
                    "baseboard_serial",
                    "Get-CimInstance Win32_BaseBoard | Select-Object -ExpandProperty SerialNumber",
                ),
            ]
            for label, cmd in powershell_commands:
                output = _run_command(["powershell", "-NoProfile", "-Command", cmd])
                values: set[str] = set()
                for line in output.splitlines():
                    value = _normalize_identifier(line).strip("'\"")
                    if _is_invalid_windows_identifier(value):
                        continue
                    values.add(value.lower())
                if values:
                    identifiers.append(f"{label}:{sorted(values)[0]}")
                    break
    elif system == "darwin":
        output = _run_command(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
        for key in ("IOPlatformUUID", "IOPlatformSerialNumber"):
            match = re.search(rf'"{key}"\s*=\s*"([^"]+)"', output)
            if match:
                identifiers.append(match.group(1).strip())

        model = _run_command(["sysctl", "-n", "hw.model"]).strip()
        if model:
            identifiers.append(model)

        profiler_output = _run_command(["system_profiler", "SPHardwareDataType"])
        match = re.search(r"Provisioning UDID:\s*([^\s]+)", profiler_output)
        if match:
            identifiers.append(match.group(1).strip())
    else:
        mac = uuid.getnode()
        if mac:
            identifiers.append(f"{mac:012x}")

        uname = platform.uname()
        identifiers.append(
            "-".join(filter(None, [uname.system, uname.node, uname.machine, uname.processor]))
        )

    raw = "::".join(i for i in identifiers if i)
    if not raw:
        raw = _fallback_fingerprint_source()
    if not raw:
        raw = "device-fingerprint-unavailable"

    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    fingerprint = f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"
    fingerprint = fingerprint.upper()
    return fingerprint


def compute_device_descriptor() -> str:
    global _DESCRIPTOR_CACHE
    if _DESCRIPTOR_CACHE:
        return _DESCRIPTOR_CACHE

    system = platform.system().lower()
    app_name = "XiramedDesktop"
    try:
        app_version = get_app_version()
    except Exception:
        app_version = "unknown"

    os_label = "Unknown"
    detail_parts: list[str] = []

    if system == "darwin":
        os_version = _descriptor_part(_run_command(["sw_vers", "-productVersion"]))
        model = _descriptor_part(_run_command(["sysctl", "-n", "hw.model"]))
        arch = _descriptor_part(_run_command(["uname", "-m"]))
        os_label = f"macOS/{os_version}" if os_version else "macOS"
        if model:
            detail_parts.append(model)
        if arch:
            detail_parts.append(arch)
    elif system == "windows":
        os_version = _descriptor_part(
            _run_command(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_OperatingSystem | Select-Object -ExpandProperty Version",
                ]
            )
        )
        model = _descriptor_part(
            _run_command(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_ComputerSystem | Select-Object -ExpandProperty Model",
                ]
            )
        )
        arch_width = _descriptor_part(
            _run_command(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-CimInstance Win32_Processor).AddressWidth",
                ]
            )
        )
        arch = ""
        if arch_width.isdigit():
            arch = "x64" if int(arch_width) >= 64 else "x86"
        if not arch:
            arch = _normalize_architecture(platform.machine())
        os_label = f"Windows/{os_version}" if os_version else "Windows"
        if model:
            detail_parts.append(model)
        if arch:
            detail_parts.append(arch)
    elif system == "linux":
        release_data = _parse_os_release(_read_text_file("/etc/os-release"))
        distro_name = _descriptor_part(release_data.get("NAME"))
        distro_version = _descriptor_part(
            release_data.get("VERSION_ID") or release_data.get("VERSION")
        )
        distro_label = f"{distro_name}{distro_version}" if distro_name else distro_version
        kernel = _descriptor_part(platform.release())
        arch = _descriptor_part(platform.machine())
        os_label = f"Linux/{distro_label}" if distro_label else "Linux"
        if kernel:
            detail_parts.append(f"Kernel/{kernel}")
        if arch:
            detail_parts.append(arch)
    else:
        os_label = _descriptor_part(platform.system()) or "Unknown"
        arch = _descriptor_part(platform.machine())
        if arch:
            detail_parts.append(arch)

    detail = f" ({'; '.join(detail_parts)})" if detail_parts else ""
    descriptor = f"{os_label}{detail} {app_name}/{app_version}"
    _DESCRIPTOR_CACHE = descriptor
    return descriptor
