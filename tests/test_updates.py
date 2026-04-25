import base64
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests
from nacl.signing import SigningKey

from updates import UpdateStatus, check_for_updates
from updates.manifest import ManifestSignatureError, parse_signed_manifest, sign_manifest_payload
from updates.state import UpdateState
from updates.verification import verify_signature


@patch("updates.service._in_rollout", return_value=False)
@patch("updates.service.fetch_manifest")
@patch("app_version.get_app_version", return_value="1.0.0")
@patch("updates.state.load_update_state")
def test_check_for_updates_up_to_date(
    mock_load_state: MagicMock,
    mock_get_version: MagicMock,
    mock_fetch: MagicMock,
    mock_rollout: MagicMock,
) -> None:
    mock_load_state.return_value = UpdateState()
    mock_fetch.return_value = ({"version": "1.0.0"}, "etag", 200)

    result = check_for_updates()
    assert result.status == UpdateStatus.UP_TO_DATE


@patch("updates.service.fetch_manifest")
@patch("app_version.get_app_version", return_value="1.0.0")
@patch("updates.state.load_update_state")
def test_check_for_updates_not_modified(
    mock_load_state: MagicMock, mock_get_version: MagicMock, mock_fetch: MagicMock
) -> None:
    mock_load_state.return_value = UpdateState()
    mock_fetch.return_value = (None, "etag", 304)

    result = check_for_updates()
    assert result.status == UpdateStatus.NOT_MODIFIED


@patch("updates.service._in_rollout", return_value=True)
@patch("updates.service.fetch_manifest")
@patch("app_version.get_app_version", return_value="1.0.0")
@patch("updates.state.load_update_state")
def test_check_for_updates_new_update(
    mock_load_state: MagicMock,
    mock_get_version: MagicMock,
    mock_fetch: MagicMock,
    mock_rollout: MagicMock,
) -> None:
    mock_load_state.return_value = UpdateState()
    mock_fetch.return_value = ({"version": "1.1.0"}, "etag", 200)

    result = check_for_updates()
    assert result.status == UpdateStatus.UPDATE_AVAILABLE
    assert result.manifest is not None
    assert result.manifest["version"] == "1.1.0"


@patch("updates.service._in_rollout", return_value=False)
@patch("updates.service.fetch_manifest")
@patch("app_version.get_app_version", return_value="1.0.0")
@patch("updates.state.load_update_state")
def test_check_for_updates_rollout(
    mock_load_state: MagicMock,
    mock_get_version: MagicMock,
    mock_fetch: MagicMock,
    mock_rollout: MagicMock,
) -> None:
    mock_load_state.return_value = UpdateState()
    mock_fetch.return_value = ({"version": "1.1.0"}, "etag", 200)

    result = check_for_updates()
    assert result.status == UpdateStatus.UP_TO_DATE


@patch("updates.service.fetch_manifest")
@patch("app_version.get_app_version", return_value="1.0.0")
@patch("updates.state.load_update_state")
def test_check_for_updates_error(
    mock_load_state: MagicMock, mock_get_version: MagicMock, mock_fetch: MagicMock
) -> None:
    mock_load_state.return_value = UpdateState()
    mock_fetch.side_effect = requests.RequestException("Network error")

    result = check_for_updates()
    assert result.status == UpdateStatus.ERROR
    assert result.error == "Network error"


@patch("updates.service.fetch_manifest")
@patch("app_version.get_app_version", return_value="1.0.0")
@patch("updates.state.load_update_state")
def test_check_for_updates_invalid_rollout_value(
    mock_load_state: MagicMock, mock_get_version: MagicMock, mock_fetch: MagicMock
) -> None:
    mock_load_state.return_value = UpdateState()
    mock_fetch.return_value = ({"version": "1.1.0", "rollout": "invalid"}, "etag", 200)

    result = check_for_updates()
    assert result.status == UpdateStatus.UPDATE_AVAILABLE


def test_verify_signature_invalid_base64_returns_false(tmp_path: Path) -> None:
    artifact_path = tmp_path / "artifact.bin"
    artifact_path.write_bytes(b"content")
    assert verify_signature(artifact_path, "***bad***", "***bad***") is False


def test_parse_signed_manifest_accepts_jws() -> None:
    payload = {"version": "1.0.0", "assets": []}
    signing_key = SigningKey.generate()
    signature = sign_manifest_payload(
        signing_key, payload, kid="test-kid", typ="updates-manifest+jws"
    )
    public_key_b64 = base64.b64encode(bytes(signing_key.verify_key)).decode("ascii")
    parsed = parse_signed_manifest(
        {"payload": payload, "signature": signature},
        public_key_b64,
    )
    assert parsed["version"] == "1.0.0"

    with pytest.raises(ManifestSignatureError):
        parse_signed_manifest(
            {"payload": {"version": "2.0.0", "assets": []}, "signature": signature},
            public_key_b64,
        )
