from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from pytest import FixtureRequest

from store.license_store import LicenseState, LicenseStore


@pytest.fixture(autouse=True)
def reset_license_store() -> Generator[None, None, None]:
    """Reset the license store singleton before each test."""
    LicenseStore.license_store.set(LicenseState())
    yield


@pytest.fixture
def mock_secret_store(request: FixtureRequest) -> Generator[MagicMock, None, None]:
    with patch("store.license_store.LicenseSecretStore", autospec=True) as mock:
        yield mock


@pytest.fixture
def mock_file_io(
    request: FixtureRequest,
) -> Generator[tuple[MagicMock, MagicMock, MagicMock], None, None]:
    with (
        patch("store.license_store._load_state_payload", return_value={}) as mock_load,
        patch("store.license_store._save_state_payload") as mock_save,
        patch("store.license_store._delete_state_payload") as mock_delete,
    ):
        yield mock_load, mock_save, mock_delete


def test_license_store_set_license_key(
    mock_secret_store: MagicMock, mock_file_io: tuple[MagicMock, MagicMock, MagicMock]
) -> None:
    LicenseStore.set_license_key("test_key")
    mock_secret_store.set_license_key.assert_called_with("test_key")
    assert LicenseStore.get_state().license_key_present


def test_license_store_update_token(
    mock_secret_store: MagicMock, mock_file_io: tuple[MagicMock, MagicMock, MagicMock]
) -> None:
    expires_at = int(datetime.now(timezone.utc).timestamp()) + 3600
    LicenseStore.update_token(token="test_token", expires_at_epoch=expires_at)
    mock_secret_store.set_token.assert_called_with("test_token")
    state = LicenseStore.get_state()
    assert state.token == "test_token"
    assert state.token_expires_at is not None


def test_license_store_clear(
    mock_secret_store: MagicMock, mock_file_io: tuple[MagicMock, MagicMock, MagicMock]
) -> None:
    _, mock_save, mock_delete = mock_file_io
    LicenseStore.clear()
    mock_secret_store.clear.assert_called_once()
    mock_delete.assert_called_once()
    # The store is reset to its initial state, which may involve a save
    assert mock_save.called


def test_license_store_has_valid_token() -> None:
    now = datetime.now(timezone.utc)
    state = LicenseState(token="valid_token", token_expires_at=now + timedelta(hours=1))
    assert state.has_valid_token()
    assert not state.has_valid_token(buffer_seconds=3700)
