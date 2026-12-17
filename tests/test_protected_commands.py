"""Shared PIN handling, rejection, refresh and routing of switch commands."""
from unittest.mock import AsyncMock, patch

from homeassistant.const import Platform
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from lxml import etree
import pytest

from custom_components.ksenia_lares.base import LaresBase
from custom_components.ksenia_lares.const import (
    DATA_OUTPUTS,
    DATA_PARTITIONS,
    DATA_ZONES,
    DOMAIN,
)

PIN = "739182"  # Synthetic credential, matches the entry fixture.
COMMANDS = ("bypass_zone", "set_partition", "set_output", "activate_scenario")

# unique_id -> (client method, expected arguments for turn_on, turn_off)
SWITCHES = {
    "lares_bypass_0": ("bypass_zone", (0, PIN, True), (0, PIN, False)),
    "lares_partition_arm_0": ("set_partition", (0, PIN, True), (0, PIN, False)),
}


async def _setup(hass, entry):
    registry = er.async_get(hass)
    # Partition switches are disabled by default: pre-register as enabled.
    registry.async_get_or_create("switch", DOMAIN, "lares_partition_arm_0", config_entry=entry)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _entity_id(hass, unique_id):
    return er.async_get(hass).async_get_entity_id("switch", DOMAIN, unique_id)


async def _switch(hass, service, unique_id):
    await hass.services.async_call(
        "switch", service, {"entity_id": _entity_id(hass, unique_id)}, blocking=True
    )


def _set_pin(hass, entry, pin):
    options = {key: value for key, value in entry.options.items() if key != "pin"}
    if pin is not ...:
        options["pin"] = pin
    hass.config_entries.async_update_entry(entry, options=options)


@pytest.mark.parametrize("unique_id", SWITCHES)
@pytest.mark.parametrize("service", ["turn_on", "turn_off"])
@pytest.mark.parametrize("pin", [..., None, "", "   "], ids=["missing", "none", "empty", "whitespace"])
async def test_invalid_pin_sends_nothing(hass, entry, panel, unique_id, service, pin):
    _set_pin(hass, entry, pin)
    await _setup(hass, entry)
    with pytest.raises(ServiceValidationError):
        await _switch(hass, service, unique_id)
    for command in COMMANDS:
        getattr(panel, command).assert_not_awaited()


@pytest.mark.parametrize("unique_id", SWITCHES)
@pytest.mark.parametrize("service", ["turn_on", "turn_off"])
async def test_rejected_command_raises(hass, entry, panel, unique_id, service):
    method = SWITCHES[unique_id][0]
    getattr(panel, method).return_value = False
    await _setup(hass, entry)
    zone_polls = panel.zones.await_count

    with pytest.raises(HomeAssistantError) as err:
        await _switch(hass, service, unique_id)
    assert not isinstance(err.value, ServiceValidationError)
    assert PIN not in str(err.value)
    assert panel.zones.await_count == zone_polls  # No refresh after a rejection.


@pytest.mark.parametrize("unique_id", SWITCHES)
@pytest.mark.parametrize(("service", "position"), [("turn_on", 1), ("turn_off", 2)])
async def test_success_routes_and_refreshes(hass, entry, panel, unique_id, service, position):
    method = SWITCHES[unique_id][0]
    getattr(panel, method).return_value = True
    await _setup(hass, entry)
    zone_polls = panel.zones.await_count

    await _switch(hass, service, unique_id)
    await hass.async_block_till_done()

    getattr(panel, method).assert_awaited_once_with(*SWITCHES[unique_id][position])
    # Independent routing: no other command (bypass, partition, output, scenario).
    for command in COMMANDS:
        if command != method:
            getattr(panel, command).assert_not_awaited()
    assert panel.zones.await_count > zone_polls  # Refreshed right after success.


@pytest.mark.parametrize(
    "partitions", [None, "missing", []], ids=["none", "missing", "empty"]
)
async def test_missing_partition_status_keeps_other_switches(hass, entry, panel, partitions, caplog):
    data = {
        DATA_ZONES: [{"status": "NORMAL", "bypass": "UN_BYPASS"}],
        DATA_OUTPUTS: await panel.outputs(),
    }
    if partitions != "missing":
        data[DATA_PARTITIONS] = partitions

    # Only the switch platform: the other platforms' handling of missing
    # partitions is outside this check.
    with (
        patch(
            "custom_components.ksenia_lares.coordinator.LaresDataUpdateCoordinator._async_update_data",
            AsyncMock(return_value=data),
        ),
        patch("custom_components.ksenia_lares.PLATFORMS", [Platform.SWITCH]),
    ):
        await _setup(hass, entry)

    assert "platform for switch" not in caplog.text
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("switch", DOMAIN, "lares_bypass_0")
    assert registry.async_get_entity_id("switch", DOMAIN, "lares_output_0")
    assert hass.states.get(_entity_id(hass, "lares_bypass_0")).state == "off"
    # The pre-registered partition switch is not set up without partition status.
    assert hass.states.get(_entity_id(hass, "lares_partition_arm_0")) is None


@pytest.mark.parametrize("response", [None, etree.fromstring("<other/>")], ids=["no-response", "unexpected"])
async def test_send_command_failure_returns_false(response):
    client = LaresBase({"host": "panel.invalid", "port": 4202, "username": "test", "password": "test"})
    client.get = AsyncMock(return_value=response)
    assert await client.bypass_zone(0, PIN, True) is False
