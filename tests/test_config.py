from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

import bootstrap
import config as config_module
from config import Settings, _is_timeout_error, _load_settings, _maybe_bootstrap


def test_settings_load_from_env() -> None:
    with patch.dict(
        "os.environ",
        {
            "GOMMAGE_API_URL": "http://test.com",
            "GOMMAGE_CORE_URL": "http://core.test",
            "WS_HUB_URL": "http://ws.test",
        },
    ):
        settings = Settings()
        assert settings.GOMMAGE_API_URL == "https://test.com"
        assert settings.GOMMAGE_CORE_URL == "https://core.test"
        assert settings.WS_HUB_URL == "https://ws.test"


def test_normalize_api_url() -> None:
    assert Settings._normalize_api_url("http://test.com") == "https://test.com"
    assert Settings._normalize_api_url("https://test.com") == "https://test.com"
    assert Settings._normalize_api_url("http://localhost:8000") == "http://localhost:8000"
    with pytest.raises(ValueError):
        Settings._normalize_api_url("")


def test_normalize_ws_hub_url() -> None:
    assert Settings._normalize_ws_hub_url("http://ws.test") == "https://ws.test"
    assert Settings._normalize_ws_hub_url("https://ws.test/") == "https://ws.test"
    assert Settings._normalize_ws_hub_url("http://localhost:8080") == "http://localhost:8080"
    assert Settings._normalize_ws_hub_url("") is None


@patch("config.Settings")
@patch("config._maybe_bootstrap")
def test_load_settings_bootstrap_fallback(
    mock_bootstrap: MagicMock, mock_settings: MagicMock
) -> None:
    mock_settings.side_effect = [
        ValidationError.from_exception_data(title="Test", line_errors=[]),
        MagicMock(),
    ]
    _load_settings()
    assert mock_bootstrap.call_count == 2
    mock_bootstrap.assert_any_call()
    mock_bootstrap.assert_any_call(force=True)


def test_is_timeout_error_detects_nested_timeout() -> None:
    try:
        try:
            raise TimeoutError("The read operation timed out")
        except TimeoutError as exc:
            raise RuntimeError("wrapper") from exc
    except RuntimeError as wrapped:
        assert _is_timeout_error(wrapped)


@patch("config._should_refresh_bootstrap", return_value=True)
@patch("config.logging.info")
@patch("config.logging.warning")
def test_maybe_bootstrap_timeout_logs_info(
    mock_warning: MagicMock,
    mock_info: MagicMock,
    _mock_should_refresh: MagicMock,
) -> None:
    config_module._BOOTSTRAP_ATTEMPTED = False
    with patch.object(bootstrap, "bootstrap_config", side_effect=TimeoutError("timed out")):
        _maybe_bootstrap()
    mock_info.assert_called_once()
    mock_warning.assert_not_called()


@patch("config._should_refresh_bootstrap", return_value=True)
@patch("config.logging.info")
@patch("config.logging.warning")
def test_maybe_bootstrap_non_timeout_logs_warning(
    mock_warning: MagicMock,
    mock_info: MagicMock,
    _mock_should_refresh: MagicMock,
) -> None:
    config_module._BOOTSTRAP_ATTEMPTED = False
    with patch.object(bootstrap, "bootstrap_config", side_effect=RuntimeError("bad signature")):
        _maybe_bootstrap()
    mock_warning.assert_called_once()
    mock_info.assert_not_called()
