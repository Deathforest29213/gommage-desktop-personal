from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
from pytest import FixtureRequest

from license.secret_store import LicenseSecretStore


@pytest.fixture
def mock_keyring(request: FixtureRequest) -> Generator[MagicMock, None, None]:
    with patch("license.secret_store.keyring") as mock:
        yield mock


def test_license_secret_store_load(mock_keyring: MagicMock) -> None:
    mock_keyring.get_password.side_effect = ["test_key", "test_token"]
    secrets = LicenseSecretStore.load()
    assert secrets.license_key == "test_key"
    assert secrets.token == "test_token"
    mock_keyring.get_password.assert_any_call(
        LicenseSecretStore._SERVICE_NAME, LicenseSecretStore._LICENSE_KEY_ENTRY
    )
    mock_keyring.get_password.assert_any_call(
        LicenseSecretStore._SERVICE_NAME, LicenseSecretStore._TOKEN_ENTRY
    )


def test_license_secret_store_set_license_key(mock_keyring: MagicMock) -> None:
    LicenseSecretStore.set_license_key("new_key")
    mock_keyring.set_password.assert_called_with(
        LicenseSecretStore._SERVICE_NAME, LicenseSecretStore._LICENSE_KEY_ENTRY, "new_key"
    )


def test_license_secret_store_set_token(mock_keyring: MagicMock) -> None:
    LicenseSecretStore.set_token("new_token")
    mock_keyring.set_password.assert_called_with(
        LicenseSecretStore._SERVICE_NAME, LicenseSecretStore._TOKEN_ENTRY, "new_token"
    )


def test_license_secret_store_clear(mock_keyring: MagicMock) -> None:
    LicenseSecretStore.clear()
    mock_keyring.delete_password.assert_any_call(
        LicenseSecretStore._SERVICE_NAME, LicenseSecretStore._LICENSE_KEY_ENTRY
    )
    mock_keyring.delete_password.assert_any_call(
        LicenseSecretStore._SERVICE_NAME, LicenseSecretStore._TOKEN_ENTRY
    )
