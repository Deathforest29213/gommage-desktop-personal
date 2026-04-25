import importlib
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from utils import compute_device_descriptor, compute_device_fingerprint, get_datadir


def test_get_datadir() -> None:
    """Tests that get_datadir returns a path containing the app name."""
    path = get_datadir()
    if sys.platform == "win32":
        assert "xiramed desktop" in str(path).lower()
    else:
        assert "gommage-desktop" in str(path)


def test_compute_device_fingerprint() -> None:
    """Tests that a fingerprint can be computed."""
    fingerprint = compute_device_fingerprint()
    assert isinstance(fingerprint, str)
    assert len(fingerprint) > 0


def test_compute_device_descriptor() -> None:
    """Tests that a descriptor can be computed."""
    descriptor = compute_device_descriptor()
    assert isinstance(descriptor, str)
    assert len(descriptor) > 0


@patch("utils.platform.system", return_value="Linux")
@patch("utils._run_command", return_value="ID_SERIAL=SERIAL123")
@patch("utils._read_text_file", return_value="test-machine-id")
def test_compute_device_fingerprint_linux(
    mock_read_file: MagicMock, mock_run_command: MagicMock, mock_system: MagicMock
) -> None:
    """Tests fingerprint computation on Linux."""
    fingerprint = compute_device_fingerprint()
    assert isinstance(fingerprint, str)
    mock_read_file.assert_called()
    mock_run_command.assert_called_with(["udevadm", "info", "--query=property", "--name=sda"])


@patch("utils.platform.system", return_value="Darwin")
@patch("utils._run_command")
def test_compute_device_fingerprint_darwin(
    mock_run_command: MagicMock, mock_system: MagicMock
) -> None:
    """Tests fingerprint computation on Darwin."""
    mock_run_command.side_effect = [
        '"IOPlatformUUID" = "TEST-UUID"\n"IOPlatformSerialNumber" = "SERIAL123"',
        "MacBookPro18,2",
        "Provisioning UDID: UDID-1234",
    ]
    fingerprint = compute_device_fingerprint()
    assert isinstance(fingerprint, str)
    mock_run_command.assert_any_call(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
    mock_run_command.assert_any_call(["sysctl", "-n", "hw.model"])
    mock_run_command.assert_any_call(["system_profiler", "SPHardwareDataType"])


@patch("utils.platform.system", return_value="Windows")
@patch("utils._run_command")
def test_compute_device_fingerprint_windows(
    mock_run_command: MagicMock,
    mock_system: MagicMock,
) -> None:
    """Tests fingerprint computation on Windows."""
    # Mock the winreg module and its functions
    mock_winreg = MagicMock()
    key_handle = 1234  # some dummy handle
    mock_winreg.OpenKey.return_value = key_handle
    mock_winreg.QueryValueEx.return_value = ("test-guid", 1)
    mock_run_command.return_value = "SERIAL123"

    def _import_module(name: str, package: str | None = None) -> object:
        if name == "winreg":
            return mock_winreg
        return importlib.import_module(name, package)

    with patch("utils.importlib.import_module", side_effect=_import_module) as mock_import_module:
        fingerprint = compute_device_fingerprint()

    assert isinstance(fingerprint, str)
    mock_import_module.assert_called_with("winreg")
    mock_winreg.OpenKey.assert_called()
    mock_winreg.QueryValueEx.assert_called_with(key_handle, "MachineGuid")
    mock_winreg.CloseKey.assert_called_with(key_handle)
    mock_run_command.assert_called()


@patch("utils.platform.system", return_value="Windows")
@patch("utils._run_command")
def test_compute_device_fingerprint_windows_stable_order_variation(
    mock_run_command: MagicMock,
    mock_system: MagicMock,
) -> None:
    """Windows fingerprint should be stable even if command output ordering changes."""
    mock_winreg = MagicMock()
    key_handle = 4321
    mock_winreg.OpenKey.return_value = key_handle
    mock_winreg.QueryValueEx.return_value = ("TEST-GUID", 1)

    command_calls: dict[str, int] = {}

    def _run(args: list[str]) -> str:
        cmd = args[-1]
        count = command_calls.get(cmd, 0)
        command_calls[cmd] = count + 1
        if "ComputerSystemProduct" in cmd:
            return "UUID-B\nUUID-A" if count == 0 else "uuid-a\nuuid-b"
        if "Win32_BIOS" in cmd:
            return "BIOS-2\nBIOS-1" if count == 0 else "bios-1\nbios-2"
        if "Win32_BaseBoard" in cmd:
            return "BOARD-X"
        return ""

    mock_run_command.side_effect = _run

    def _import_module(name: str, package: str | None = None) -> object:
        if name == "winreg":
            return mock_winreg
        return importlib.import_module(name, package)

    with patch("utils.importlib.import_module", side_effect=_import_module):
        first = compute_device_fingerprint()
        second = compute_device_fingerprint()

    assert first == second


@patch("utils.platform.system", return_value="Windows")
@patch("utils._run_command")
def test_compute_device_fingerprint_windows_stable_when_powershell_varies(
    mock_run_command: MagicMock,
    mock_system: MagicMock,
) -> None:
    """Windows fingerprint should stay stable if PowerShell probes fail intermittently."""
    mock_winreg = MagicMock()
    key_handle = 5555
    mock_winreg.OpenKey.return_value = key_handle
    mock_winreg.QueryValueEx.return_value = ("TEST-GUID", 1)

    command_calls = 0

    def _run(args: list[str]) -> str:
        nonlocal command_calls
        command_calls += 1
        return "SERIAL123" if command_calls == 1 else ""

    mock_run_command.side_effect = _run

    def _import_module(name: str, package: str | None = None) -> object:
        if name == "winreg":
            return mock_winreg
        return importlib.import_module(name, package)

    with patch("utils.importlib.import_module", side_effect=_import_module):
        first = compute_device_fingerprint()
        second = compute_device_fingerprint()

    assert first == second


@patch("utils.platform.system", return_value="Windows")
@patch("utils._run_command", return_value="")
def test_compute_device_fingerprint_windows_deterministic_fallback(
    mock_run_command: MagicMock,
    mock_system: MagicMock,
) -> None:
    """Fallback on Windows must be deterministic when hardware identifiers are unavailable."""
    original_import_module = importlib.import_module

    def _import_module(name: str, package: str | None = None) -> object:
        if name == "winreg":
            raise ImportError("winreg unavailable")
        return original_import_module(name, package)

    with (
        patch("utils.importlib.import_module", side_effect=_import_module),
        patch("utils.uuid.getnode", return_value=0x112233445566),
        patch("utils.platform.release", return_value="10"),
        patch("utils.platform.version", return_value="10.0.19045"),
        patch(
            "utils.platform.uname",
            return_value=SimpleNamespace(
                machine="AMD64",
                processor="Intel64 Family 6 Model 142",
                node="TEST-HOST",
            ),
        ),
    ):
        first = compute_device_fingerprint()
        second = compute_device_fingerprint()

    assert first == second


@patch("utils.get_app_version", return_value="0.0.4")
@patch("utils.platform.machine", return_value="AMD64")
@patch("utils.platform.system", return_value="Windows")
@patch("utils._run_command")
def test_compute_device_descriptor_windows_normalizes_architecture_fallback(
    mock_run_command: MagicMock,
    mock_system: MagicMock,
    mock_machine: MagicMock,
    mock_get_app_version: MagicMock,
) -> None:
    """Windows descriptor fallback should normalize AMD64 to x64."""
    mock_run_command.side_effect = ["10.0.26200", "HP Pavilion x360", ""]
    with patch("utils._DESCRIPTOR_CACHE", None):
        descriptor = compute_device_descriptor()

    assert descriptor == "Windows/10.0.26200 (HP Pavilion x360; x64) XiramedDesktop/0.0.4"
