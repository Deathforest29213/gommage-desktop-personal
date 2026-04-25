from collections.abc import Generator
from unittest.mock import patch

import pytest

from auth.token_store import KeyringNotAvailableError, TokenStore


@pytest.fixture(autouse=True)
def memory_token_store() -> Generator[None, None, None]:
    """Fixture to initialize the token store to use the in-memory store."""
    TokenStore.init(use_memory_store=True)
    yield
    TokenStore.init(use_memory_store=False)


def test_save_and_load() -> None:
    """Tests that tokens can be saved and loaded."""
    TokenStore.save(access="access", refresh="refresh", token_type="bearer")
    tokens = TokenStore.load()
    assert tokens.access == "access"
    assert tokens.refresh == "refresh"
    assert tokens.token_type == "bearer"


def test_clear() -> None:
    """Tests that tokens can be cleared."""
    TokenStore.save(access="access", refresh="refresh", token_type="bearer")
    TokenStore.clear()
    tokens = TokenStore.load()
    assert tokens.access is None
    assert tokens.refresh is None
    assert tokens.token_type is None


def test_memory_mode_does_not_touch_keyring() -> None:
    fake_keyring = object()
    with patch("auth.token_store.keyring", fake_keyring):
        TokenStore.init(use_memory_store=True)
        TokenStore.save(access="a", refresh="r", token_type="bearer")
        assert TokenStore.load().access == "a"
        TokenStore.clear()
        assert TokenStore.load().access is None


def test_keyring_not_available() -> None:
    """Tests that the token store can be used when keyring is not available."""
    with patch("auth.token_store.keyring", None):
        TokenStore.save(access="access", refresh="refresh", token_type="bearer")
        tokens = TokenStore.load()
        assert tokens.access == "access"
        assert tokens.refresh == "refresh"
        assert tokens.token_type == "bearer"
        TokenStore.clear()
        tokens = TokenStore.load()
        assert tokens.access is None
        assert tokens.refresh is None
        assert tokens.token_type is None


def test_keyring_raises_error() -> None:
    """Tests that the token store raises an error when keyring is not available."""
    TokenStore.init(use_memory_store=False)
    with patch("auth.token_store.keyring", None):
        with pytest.raises(KeyringNotAvailableError):
            TokenStore.save(access="access", refresh="refresh", token_type="bearer")
    TokenStore.init(use_memory_store=True)
