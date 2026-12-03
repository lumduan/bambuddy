"""BAMBUDDY_DEV_MODE_PROBE=off: the developer-mode probe must not publish anything.

The probe is an ams_filament_setting (a write). Owners who want Bambuddy to stay read-only
on its own, for example while a print started from Bambu Studio is running, switch it off.
"""

import json
from unittest.mock import MagicMock

import pytest

from backend.app.services import bambu_mqtt
from backend.app.services.bambu_mqtt import BambuMQTTClient


@pytest.fixture
def client():
    c = BambuMQTTClient(ip_address="192.168.1.100", serial_number="TEST123", access_code="12345678")
    c._client = MagicMock()
    c.state.connected = True
    return c


def test_probe_publishes_when_enabled(client, monkeypatch):
    monkeypatch.setattr(bambu_mqtt, "DEV_MODE_PROBE_ENABLED", True)
    client._probe_developer_mode()
    assert client._client.publish.call_count == 1
    payload = json.loads(client._client.publish.call_args.args[1])
    assert payload["print"]["command"] == "ams_filament_setting"
    assert client._dev_mode_probed is True


def test_probe_sends_nothing_when_disabled(client, monkeypatch):
    monkeypatch.setattr(bambu_mqtt, "DEV_MODE_PROBE_ENABLED", False)
    client._dev_mode_needs_probe = True
    client._probe_developer_mode()
    client._probe_developer_mode()  # a second call (retry path) stays silent too
    client._client.publish.assert_not_called()
    assert client._dev_mode_probed is True
    assert client._dev_mode_needs_probe is False
    assert client.state.developer_mode is None


@pytest.mark.parametrize(
    "value,expected",
    [("off", False), ("0", False), ("False", False), ("no", False), ("on", True), ("", True), ("1", True)],
)
def test_env_parsing(value, expected, monkeypatch):
    import importlib

    monkeypatch.setenv("BAMBUDDY_DEV_MODE_PROBE", value)
    try:
        assert importlib.reload(bambu_mqtt).DEV_MODE_PROBE_ENABLED is expected
    finally:
        monkeypatch.delenv("BAMBUDDY_DEV_MODE_PROBE")
        importlib.reload(bambu_mqtt)
