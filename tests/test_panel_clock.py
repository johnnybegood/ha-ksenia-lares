"""Panel clock drift and web server versions (generalInfo.xml)."""
import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

from homeassistant.helpers import entity_registry as er
from lxml import etree

from custom_components.ksenia_lares.base import LaresBase
from custom_components.ksenia_lares.const import (
    DATA_COORDINATOR,
    DATA_DIAGNOSTICS_COORDINATOR,
    DOMAIN,
)

# Values from a real BT-4200 16IP response: read at 22:40:29 Europe/Rome
# (21:40:29 UTC), the panel reported 22:39:48 local time encoded as UTC.
PANEL_TIMESTAMP = 1795819188
READ_AT_UTC = "2026-11-27 21:40:29+00:00"

GENERAL_INFO = f"""<?xml version="1.0" encoding="ISO-8859-1"?>
<generalInfo>
    <productName>Test 16IP</productName>
    <productHighRevision>1</productHighRevision>
    <productLowRevision>6</productLowRevision>
    <productBuildRevision>1265</productBuildRevision>
    <webServerFW>1.0.0.15</webServerFW>
    <webServerHTML>1.1.34</webServerHTML>
    <info1>Test</info1>
    <info2>Test</info2>
    <timestamp>{PANEL_TIMESTAMP}</timestamp>
</generalInfo>""".encode()

CLOCK = {"timestamp": PANEL_TIMESTAMP, "web_server_firmware": "1.0.0.15", "web_server_html": "1.1.34"}


def _client(xml):
    client = LaresBase({"host": "panel.invalid", "port": 80, "username": "test", "password": "test"})
    client.get = AsyncMock(return_value=etree.fromstring(xml))
    return client


async def test_panel_clock_parsing():
    client = _client(GENERAL_INFO)
    assert await client.panel_clock() == CLOCK
    client.get.assert_awaited_once_with("info/generalInfo.xml")


async def test_panel_clock_missing_values():
    clock = await _client(b"<generalInfo><timestamp>n/a</timestamp></generalInfo>").panel_clock()
    assert clock == {"timestamp": None, "web_server_firmware": None, "web_server_html": None}


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _state(hass):
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "lares_drift")
    return hass.states.get(entity_id) if entity_id else None


async def test_clock_drift_sensor(hass, entry, panel, freezer):
    await hass.config.async_set_time_zone("Europe/Rome")
    freezer.move_to(READ_AT_UTC)
    panel.panel_clock.return_value = CLOCK
    await _setup(hass, entry)

    state = _state(hass)
    assert state.state == "-41"  # Panel 41 s behind Home Assistant.
    assert state.attributes["unit_of_measurement"] == "s"
    assert state.attributes["friendly_name"] == "Test Lares Panel clock drift"
    assert state.attributes["panel_time"] == "2026-11-27T22:39:48"
    assert state.attributes["web_server_firmware"] == "1.0.0.15"
    assert state.attributes["web_server_html"] == "1.1.34"
    registry_entry = er.async_get(hass).async_get(state.entity_id)
    assert registry_entry.entity_category == er.EntityCategory.DIAGNOSTIC


async def test_no_sensor_without_clock(hass, entry, panel):
    await _setup(hass, entry)  # conftest: panel_clock() returns None.
    assert _state(hass) is None


async def test_no_sensor_without_timestamp(hass, entry, panel):
    panel.panel_clock.return_value = {**CLOCK, "timestamp": None}
    await _setup(hass, entry)
    assert _state(hass) is None


def _coordinator(hass, key):
    return next(iter(hass.data[DOMAIN].values()))[key]


async def test_clock_refreshed_by_diagnostics_coordinator(hass, entry, panel, freezer):
    await hass.config.async_set_time_zone("Europe/Rome")
    freezer.move_to(READ_AT_UTC)
    panel.panel_clock.return_value = CLOCK
    await _setup(hass, entry)
    clock_reads = panel.panel_clock.await_count

    # The alarm poll does not read the clock.
    freezer.tick(timedelta(seconds=10))
    await _coordinator(hass, DATA_COORDINATOR).async_refresh()
    await hass.async_block_till_done()
    assert panel.panel_clock.await_count == clock_reads
    assert _state(hass).state == "-41"

    # The diagnostics poll does: panel clock adjusted to Home Assistant's time.
    freezer.tick(timedelta(seconds=50))
    panel.panel_clock.return_value = {**CLOCK, "timestamp": PANEL_TIMESTAMP + 101}
    await _coordinator(hass, DATA_DIAGNOSTICS_COORDINATOR).async_refresh()
    await hass.async_block_till_done()
    assert panel.panel_clock.await_count == clock_reads + 1
    assert _state(hass).state == "0"


async def test_stalled_clock_does_not_delay_zones(hass, entry, panel):
    panel.panel_clock.return_value = CLOCK
    await _setup(hass, entry)

    release = asyncio.Event()

    async def stalled():
        await release.wait()
        return CLOCK

    panel.panel_clock.side_effect = stalled
    diagnostics = hass.async_create_task(
        _coordinator(hass, DATA_DIAGNOSTICS_COORDINATOR).async_refresh()
    )
    await asyncio.sleep(0)

    panel.zones.return_value = [{"status": "ALARM", "bypass": "UN_BYPASS"}]
    async with asyncio.timeout(1):
        await _coordinator(hass, DATA_COORDINATOR).async_refresh()
    # No block_till_done here: it would also wait for the stalled request.
    zone = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, "lares_zones_0")
    assert hass.states.get(zone).state == "on"
    assert not diagnostics.done()

    release.set()
    await diagnostics
