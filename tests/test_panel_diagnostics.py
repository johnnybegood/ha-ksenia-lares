"""Panel temperatures, voltages and faults (laresStatus.xml, faults.xml)."""
import asyncio
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.helpers import entity_registry as er
from lxml import etree
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.ksenia_lares.base import LaresBase, _parse_temperature, _parse_voltage
from custom_components.ksenia_lares.const import (
    DATA_COORDINATOR,
    DATA_DIAGNOSTICS_COORDINATOR,
    DOMAIN,
)

FIXTURES = Path(__file__).parent / "fixtures"
MONITORED = {
    "low_battery", "bad_battery", "no_power_supply", "ko_power_supply", "low_power_supply",
    "ko_pstn", "ko_eth", "ko_bus", "ko_fuses", "bus_peripherals",
}  # Everything in the fixture except GSM, which that panel does not monitor.


def _xml(name):
    return etree.fromstring((FIXTURES / name).read_bytes())


def _client(name):
    client = LaresBase({"host": "panel.invalid", "port": 4202, "username": "test", "password": "test"})
    client.get = AsyncMock(return_value=_xml(name))
    return client


# --- Parsing (real client, captured panel responses) ---

async def test_lares_status_parsing():
    client = _client("laresStatus.xml")
    assert await client.lares_status() == {"temperature_indoor": 20.8, "temperature_outdoor": 8.5}
    client.get.assert_awaited_once_with("state/laresStatus.xml")


async def test_faults_parsing():
    client = _client("faults.xml")
    faults = await client.faults()
    client.get.assert_awaited_once_with("faults/faults.xml")
    assert {key for key, enabled in faults["enabled"].items() if enabled} == MONITORED
    assert faults["enabled"]["ko_gsm"] is False
    assert not any(faults["active"].values())
    assert faults["battery_voltage"] == 13.67
    assert faults["power_supply_voltage"] == 13.94


async def test_missing_pages_return_none():
    client = LaresBase({"host": "panel.invalid", "port": 4202, "username": "test", "password": "test"})
    client.get = AsyncMock(return_value=None)
    assert await client.lares_status() is None
    assert await client.faults() is None


@pytest.mark.parametrize(("raw", "volts"), [
    # Keypad readings recorded against raw values on a BT-4200 16IP.
    ("56755", 13.69), ("56565", 13.64), ("56572", 13.65), ("57748", 13.93), ("57784", 13.94),
    ("", None), (None, None), ("n/a", None),
])
def test_voltage_conversion(raw, volts):
    assert _parse_voltage(raw) == volts


@pytest.mark.parametrize(("text", "value"), [
    (" +20.8 C", 20.8), ("  +8.5 C", 8.5), ("-3.0 C", -3.0), ("21", 21.0),
    ("", None), (None, None), ("--- C", None),
])
def test_temperature_parsing(text, value):
    assert _parse_temperature(text) == value


# --- Entities (mocked client) ---

STATUS = {"temperature_indoor": 20.8, "temperature_outdoor": 8.5}
VOLTAGES = ("lares_battery_voltage", "lares_power_supply_voltage")


def _faults(**active):
    return {
        "enabled": {"low_battery": True, "no_power_supply": True, "ko_gsm": False},
        "active": {"low_battery": False, "no_power_supply": False, "ko_gsm": False, **active},
        "battery_voltage": 13.67,
        "power_supply_voltage": 13.94,
    }


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _coordinator(hass, key):
    return next(iter(hass.data[DOMAIN].values()))[key]


async def _poll(hass, freezer, key=DATA_COORDINATOR, seconds=15):
    """One poll of a coordinator after `seconds`; refreshed directly to be deterministic."""
    freezer.tick(timedelta(seconds=seconds))
    await _coordinator(hass, key).async_refresh()
    await hass.async_block_till_done()


async def _poll_diagnostics(hass, freezer):
    await _poll(hass, freezer, DATA_DIAGNOSTICS_COORDINATOR, seconds=61)


def _state(hass, domain, unique_id):
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, unique_id)
    return hass.states.get(entity_id) if entity_id else None


async def test_panel_entities(hass, entry, panel, freezer):
    panel.lares_status.return_value = STATUS
    panel.faults.return_value = _faults()
    await _setup(hass, entry)

    indoor = _state(hass, "sensor", "lares_temperature_indoor")
    assert indoor.state == "20.8"
    assert indoor.attributes["unit_of_measurement"] == "°C"
    assert indoor.attributes["friendly_name"] == "Test Lares Indoor temperature"
    assert _state(hass, "sensor", "lares_temperature_outdoor").state == "8.5"

    low_battery = _state(hass, "binary_sensor", "lares_fault_low_battery")
    assert low_battery.state == "off"
    assert low_battery.attributes["device_class"] == "problem"
    assert low_battery.attributes["friendly_name"] == "Test Lares Battery low"
    assert _state(hass, "binary_sensor", "lares_fault_no_power_supply").state == "off"
    # Not monitored by the panel -> no entity.
    assert _state(hass, "binary_sensor", "lares_fault_ko_gsm") is None

    registry = er.async_get(hass)
    for domain, unique_id in [("sensor", "lares_battery_voltage"), ("binary_sensor", "lares_fault_low_battery")]:
        entity_id = registry.async_get_entity_id(domain, DOMAIN, unique_id)
        assert registry.async_get(entity_id).entity_category == er.EntityCategory.DIAGNOSTIC

    panel.faults.return_value = _faults(low_battery=True)
    await _poll_diagnostics(hass, freezer)
    assert _state(hass, "binary_sensor", "lares_fault_low_battery").state == "on"


async def test_48ip_battery_fault_with_mains_ok(hass, entry, panel):
    """The 48IP reports a bad battery even with mains OK and no low-battery flag."""
    panel.faults.return_value = await _client("faults_48ip_bad_battery.xml").faults()
    await _setup(hass, entry)

    fault = _state(hass, "binary_sensor", "lares_fault_bad_battery")
    assert fault.state == "on"
    assert fault.attributes["device_class"] == "problem"
    for key in ("low_battery", "no_power_supply", "ko_power_supply", "low_power_supply"):
        assert _state(hass, "binary_sensor", f"lares_fault_{key}").state == "off"


async def test_voltage_sensors_disabled_until_enabled(hass, entry, panel):
    panel.lares_status.return_value = STATUS
    panel.faults.return_value = _faults()
    await _setup(hass, entry)

    registry = er.async_get(hass)
    for unique_id in VOLTAGES:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique_id)
        assert registry.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(entity_id) is None
        # Manual opt-in, as from the entity settings in the UI.
        registry.async_update_entity(entity_id, disabled_by=None)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert _state(hass, "sensor", "lares_battery_voltage").state == "13.67"
    assert _state(hass, "sensor", "lares_power_supply_voltage").state == "13.94"
    assert _state(hass, "sensor", "lares_battery_voltage").attributes["unit_of_measurement"] == "V"


async def test_diagnostics_polled_by_own_coordinator(hass, entry, panel, freezer):
    panel.lares_status.return_value = STATUS
    panel.faults.return_value = _faults()
    await _setup(hass, entry)
    status_calls, fault_calls = panel.lares_status.await_count, panel.faults.await_count
    zone_calls = panel.zones.await_count
    assert _coordinator(hass, DATA_DIAGNOSTICS_COORDINATOR).update_interval == timedelta(seconds=60)

    panel.faults.return_value = _faults(low_battery=True)
    await _poll(hass, freezer)  # Alarm poll: zones only.
    assert panel.zones.await_count > zone_calls
    assert (panel.lares_status.await_count, panel.faults.await_count) == (status_calls, fault_calls)
    # Previous values are kept until the next diagnostics poll.
    assert _state(hass, "binary_sensor", "lares_fault_low_battery").state == "off"
    assert _state(hass, "sensor", "lares_temperature_indoor").state == "20.8"

    freezer.tick(timedelta(seconds=50))  # 65 s since setup.
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert panel.lares_status.await_count > status_calls
    assert panel.faults.await_count > fault_calls
    assert _state(hass, "binary_sensor", "lares_fault_low_battery").state == "on"


async def test_stalled_diagnostics_do_not_delay_zones(hass, entry, panel, freezer):
    panel.lares_status.return_value = STATUS
    panel.faults.return_value = _faults()
    await _setup(hass, entry)

    release = asyncio.Event()

    async def stalled():
        await release.wait()
        return STATUS

    panel.lares_status.side_effect = stalled
    diagnostics = hass.async_create_task(
        _coordinator(hass, DATA_DIAGNOSTICS_COORDINATOR).async_refresh()
    )
    await asyncio.sleep(0)
    assert panel.lares_status.await_count == 2  # The diagnostics request is in flight.

    # A zone change is published while the diagnostics request is stalled.
    panel.zones.return_value = [{"status": "ALARM", "bypass": "UN_BYPASS"}]
    panel.partitions.return_value = [{"status": "ALARM"}]
    async with asyncio.timeout(1):
        await _coordinator(hass, DATA_COORDINATOR).async_refresh()
    assert _state(hass, "binary_sensor", "lares_zones_0").state == "on"
    assert _state(hass, "sensor", "lares_partitions_0").state == "ALARM"
    assert not diagnostics.done()

    release.set()
    await diagnostics
    await hass.async_block_till_done()
    assert _state(hass, "sensor", "lares_temperature_indoor").state == "20.8"


async def test_timed_out_diagnostics_become_unavailable(hass, entry, panel):
    # No `freezer` here: the request timeout needs a running clock.
    panel.lares_status.return_value = STATUS
    panel.faults.return_value = _faults()
    await _setup(hass, entry)

    async def hang():
        await asyncio.Event().wait()

    panel.lares_status.side_effect = hang
    panel.faults.side_effect = hang
    with patch("custom_components.ksenia_lares.coordinator.DEFAULT_TIMEOUT", 0.01):
        async with asyncio.timeout(5):
            await _coordinator(hass, DATA_DIAGNOSTICS_COORDINATOR).async_refresh()
    await hass.async_block_till_done()

    assert _state(hass, "sensor", "lares_temperature_indoor").state == "unavailable"
    assert _state(hass, "binary_sensor", "lares_fault_low_battery").state == "unavailable"
    panel.zones.return_value = [{"status": "ALARM", "bypass": "UN_BYPASS"}]
    await _coordinator(hass, DATA_COORDINATOR).async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor", "lares_zones_0").state == "on"


async def test_diagnostics_stop_polling_after_unload(hass, entry, panel, freezer):
    panel.lares_status.return_value = STATUS
    panel.faults.return_value = _faults()
    await _setup(hass, entry)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    status_calls, fault_calls = panel.lares_status.await_count, panel.faults.await_count

    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert (panel.lares_status.await_count, panel.faults.await_count) == (status_calls, fault_calls)


async def test_no_entities_when_pages_unavailable(hass, entry, panel):
    await _setup(hass, entry)  # conftest: lares_status/faults return None.
    assert _state(hass, "sensor", "lares_temperature_indoor") is None
    assert _state(hass, "binary_sensor", "lares_fault_low_battery") is None
    assert _state(hass, "binary_sensor", "lares_zones_0").state == "off"


async def test_missing_outdoor_probe_creates_no_entity(hass, entry, panel):
    panel.lares_status.return_value = {"temperature_indoor": 20.8, "temperature_outdoor": None}
    await _setup(hass, entry)
    assert _state(hass, "sensor", "lares_temperature_indoor").state == "20.8"
    assert _state(hass, "sensor", "lares_temperature_outdoor") is None


async def test_fault_failure_does_not_block_zones(hass, entry, panel, freezer):
    panel.lares_status.return_value = STATUS
    panel.faults.return_value = _faults()
    await _setup(hass, entry)

    panel.zones.return_value = [{"status": "ALARM", "bypass": "UN_BYPASS"}]
    panel.faults.side_effect = AttributeError("'NoneType' object has no attribute 'text'")
    panel.lares_status.return_value = None
    await _poll(hass, freezer)
    await _poll_diagnostics(hass, freezer)

    assert _state(hass, "binary_sensor", "lares_zones_0").state == "on"
    assert _state(hass, "binary_sensor", "lares_fault_low_battery").state == "unavailable"
    assert _state(hass, "sensor", "lares_temperature_indoor").state == "unavailable"
