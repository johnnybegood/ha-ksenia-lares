"""generalInfo.xml is read once per client, failures are retried."""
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
    return LaresBase({"host": "panel.invalid", "port": 80, "username": "test", "password": "test"})


async def test_general_info_read_once():
    client = _client()
    client.get = AsyncMock(return_value=etree.fromstring(GENERAL_INFO))
    with patch("custom_components.ksenia_lares.base.get_mac_address", return_value=None) as mac:
        device_infos = [await client.device_info() for _ in range(5)]
        assert await client.get_model() == "16IP"
        info = await client.info()
    client.get.assert_awaited_once_with("info/generalInfo.xml")
    mac.assert_called_once()
    assert all(d == device_infos[0] for d in device_infos)
    assert device_infos[0]["sw_version"] == "1.6.1265"
    assert info["id"] == "panel.invalid:80"

    info["name"] = "changed"  # Callers get a copy, not the cache.
    assert (await client.info())["name"] == "Test 16IP"


async def test_failed_read_is_retried():
    client = _client()
    client.get = AsyncMock(side_effect=[None, etree.fromstring(GENERAL_INFO)])
    with patch("custom_components.ksenia_lares.base.get_mac_address", return_value=None):
        assert await client.info() is None
        assert (await client.info())["name"] == "Test 16IP"
        assert (await client.info())["name"] == "Test 16IP"
    assert client.get.await_count == 2
