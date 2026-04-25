import base64
import json
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from pytest import FixtureRequest

from auth.token_store import TokenBundle
from store.auth_store import AuthStore


@pytest.fixture(autouse=True)
def reset_auth_store() -> Generator[None, None, None]:
    """Reset the auth store singleton before each test."""
    AuthStore._auth_store = None
    yield


@pytest.fixture
def mock_token_store(request: FixtureRequest) -> Generator[MagicMock, None, None]:
    with patch("store.auth_store.TokenStore", autospec=True) as mock:
        # Default to an unauthenticated state
        mock.load.return_value = TokenBundle(access=None, refresh=None, token_type=None)
        yield mock


def test_auth_store_initial_state_authenticated(mock_token_store: MagicMock) -> None:
    mock_token_store.load.return_value = TokenBundle(
        access="access_token", refresh="refresh_token", token_type="bearer"
    )
    # The store is initialized on first use
    assert AuthStore.get_state().is_authenticated


def test_auth_store_set_tokens(mock_token_store: MagicMock) -> None:
    AuthStore.set_tokens(access="new_access_token")
    assert AuthStore.get_access_token() == "new_access_token"
    # Since the store started empty, refresh and type should be None
    mock_token_store.save.assert_called_with("new_access_token", None, None)


def test_auth_store_clear_tokens(mock_token_store: MagicMock) -> None:
    # Start with an authenticated state
    mock_token_store.load.return_value = TokenBundle(
        access="access", refresh="refresh", token_type="bearer"
    )
    AuthStore.get_state()  # Initialize the store

    AuthStore.clear_tokens()
    assert not AuthStore.get_state().is_authenticated
    mock_token_store.clear.assert_called_once()


def test_auth_store_is_access_token_valid(mock_token_store: MagicMock) -> None:
    future_expiry = datetime.now(timezone.utc) + timedelta(hours=1)
    future_expiry_ts = int(future_expiry.timestamp())
    payload = json.dumps({"exp": future_expiry_ts}).encode("utf-8")
    encoded_payload = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("utf-8")
    token = f"header.{encoded_payload}.signature"

    AuthStore.set_tokens(access=token)
    assert AuthStore.is_access_token_valid()
    assert AuthStore.is_access_token_valid(buffer_seconds=3500)
    assert not AuthStore.is_access_token_valid(buffer_seconds=3700)


def test_auth_store_decodes_ui_capabilities_and_roles(
    mock_token_store: MagicMock,
) -> None:
    future_expiry = datetime.now(timezone.utc) + timedelta(hours=1)
    future_expiry_ts = int(future_expiry.timestamp())
    payload = json.dumps(
        {
            "exp": future_expiry_ts,
            "roles": {"xiramed": ["admin"]},
            "feature_flags": ["inventory", "analytics"],
            "ui_capabilities": {"xiramed": ["tab:inventory", "widget:profile:analytics"]},
            "scopes": {"xiramed:location": ["1", "2"]},
        }
    ).encode("utf-8")
    encoded_payload = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("utf-8")
    token = f"header.{encoded_payload}.signature"

    AuthStore.set_tokens(access=token)

    state = AuthStore.get_state()
    assert state.roles_by_product == {"xiramed": ["admin"]}
    assert state.feature_flags == ["inventory", "analytics"]
    assert state.ui_capabilities_by_product == {
        "xiramed": ["tab:inventory", "widget:profile:analytics"]
    }
    assert state.scopes == {"xiramed:location": ["1", "2"]}
    assert AuthStore.get_roles() == ["admin"]
    assert AuthStore.get_feature_flags() == ["inventory", "analytics"]
    assert AuthStore.get_ui_capabilities() == [
        "tab:inventory",
        "widget:profile:analytics",
    ]
    assert AuthStore.has_ui_capability("tab:inventory")
    assert AuthStore.has_any_ui_capability(["tab:expiring", "tab:inventory"])
