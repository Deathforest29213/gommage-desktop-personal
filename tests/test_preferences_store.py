from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
from pytest import FixtureRequest

from store.preferences_store import PreferencesState, PreferencesStore, _initial_state


@pytest.fixture(autouse=True)
def reset_preferences_store() -> Generator[None, None, None]:
    """Reset the preferences store singleton before each test."""
    PreferencesStore._store.set(PreferencesState())
    yield


@pytest.fixture
def mock_file_io(request: FixtureRequest) -> Generator[tuple[MagicMock, MagicMock], None, None]:
    with (
        patch("store.preferences_store._load_preferences_payload", return_value={}) as mock_load,
        patch("store.preferences_store._save_preferences_payload") as mock_save,
    ):
        yield mock_load, mock_save


def test_preferences_store_get_theme(mock_file_io: tuple[MagicMock, MagicMock]) -> None:
    mock_load, _ = mock_file_io
    mock_load.return_value = {"theme": "dark"}
    # Re-initialize the store to pick up the mocked payload
    PreferencesStore._store.set(_initial_state())
    assert PreferencesStore.get_theme() == "dark"


def test_preferences_store_set_theme(mock_file_io: tuple[MagicMock, MagicMock]) -> None:
    _, mock_save = mock_file_io
    PreferencesStore.set_theme("dark")
    assert PreferencesStore.get_theme() == "dark"
    mock_save.assert_called_with({"theme": "dark"})


def test_preferences_store_initial_state_light_by_default(
    mock_file_io: tuple[MagicMock, MagicMock],
) -> None:
    assert PreferencesStore.get_theme() == "light"
