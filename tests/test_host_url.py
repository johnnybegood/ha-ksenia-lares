"""Bare hosts, explicit ports and HTTPS preserve legacy connections and identity."""
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
from homeassistant.const import CONF_SSL
from lxml import etree
import pytest

from custom_components.ksenia_lares.base import LaresBase

GENERAL_INFO = (
    "<generalInfo><productName>Lares 4.0 48IP</productName><info1>test</info1>"
    "<productHighRevision>1</productHighRevision><productLowRevision>2</productLowRevision>"
    "<productBuildRevision>3</productBuildRevision></generalInfo>"
)
CASES = [
    ("192.0.2.10", 4202, None, "http://192.0.2.10:4202"),
    ("panel.local", 8080, False, "http://panel.local:8080"),
    ("lares.example.com", 443, True, "https://lares.example.com:443"),
    ("lares.example.com", 8443, True, "https://lares.example.com:8443"),
    ("192.0.2.10", 4202, True, "https://192.0.2.10:4202"),
    ("2001:db8::1", 8443, True, "https://[2001:db8::1]:8443"),
]


def _client(host, port, ssl):
    data = {"host": host, "port": port, "username": "test", "password": "test"}
    if ssl is not None:
        data[CONF_SSL] = ssl
    return LaresBase(data)


@pytest.mark.parametrize(("host", "port", "ssl", "base_url"), CASES)
async def test_request_url(host, port, ssl, base_url):
    session = MagicMock()
    session.get.return_value.__aenter__.return_value.read = AsyncMock(return_value=b"<cmd/>")
    with patch("custom_components.ksenia_lares.base.aiohttp.ClientSession") as session_class:
        session_class.return_value.__aenter__.return_value = session
        assert (await _client(host, port, ssl).get("info/generalInfo.xml")).tag == "cmd"
    # No SSL override: aiohttp's default certificate verification remains enabled.
    session_class.assert_called_once_with(auth=aiohttp.BasicAuth("test", "test"))
    session.get.assert_called_once_with(url=f"{base_url}/xml/info/generalInfo.xml")


@pytest.mark.parametrize("mac", [None, "aa:bb:cc:dd:ee:ff"])
@pytest.mark.parametrize(("host", "port", "ssl", "base_url"), CASES)
async def test_device_identity(host, port, ssl, base_url, mac):
    client = _client(host, port, ssl)
    client.get = AsyncMock(return_value=etree.fromstring(GENERAL_INFO))
    with patch("custom_components.ksenia_lares.base.get_mac_address", return_value=mac) as get_mac:
        info = await client.device_info()
    get_mac.assert_called_once_with(ip=host)
    assert info["identifiers"] == {("ksenia_lares", mac or f"{host}:{port}")}
    assert info["configuration_url"] == base_url
