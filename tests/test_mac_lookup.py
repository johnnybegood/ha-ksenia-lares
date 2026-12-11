"""The MAC lookup (getmac) runs outside the event loop."""
import threading
from unittest.mock import AsyncMock, patch

from lxml import etree

from custom_components.ksenia_lares.base import LaresBase

GENERAL_INFO = b"""<?xml version="1.0" encoding="ISO-8859-1"?>
<generalInfo>
    <productName>Test 16IP</productName>
    <productHighRevision>1</productHighRevision>
    <productLowRevision>6</productLowRevision>
    <productBuildRevision>1265</productBuildRevision>
    <info1>Test</info1>
</generalInfo>"""


def _client():
    client = LaresBase({"host": "panel.invalid", "port": 80, "username": "test", "password": "test"})
    client.get = AsyncMock(return_value=etree.fromstring(GENERAL_INFO))
    return client


async def test_mac_lookup_off_event_loop():
    loop_thread = threading.current_thread()
    calls = []

    def fake_get_mac_address(ip):
        calls.append((ip, threading.current_thread()))
        return "00:11:22:33:44:55"

    with patch("custom_components.ksenia_lares.base.get_mac_address", side_effect=fake_get_mac_address):
        info = await _client().info()

    assert [ip for ip, _ in calls] == ["panel.invalid"]
    assert calls[0][1] is not loop_thread
    assert info["mac"] == "00:11:22:33:44:55"
    assert info["id"] == "00:11:22:33:44:55"


async def test_mac_not_found_falls_back_to_host_port():
    with patch("custom_components.ksenia_lares.base.get_mac_address", return_value=None):
        info = await _client().info()
    assert info["mac"] is None
    assert info["id"] == "panel.invalid:80"
