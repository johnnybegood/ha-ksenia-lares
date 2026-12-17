"""Per-partition arm/disarm switches (setArmPartition)."""
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.ksenia_lares.const import DOMAIN

PIN = "739182"  # Synthetic credential, matches the entry fixture.
UNIQUE_ID = "lares_partition_arm_0"


async def _setup(hass, entry, enable=True):
    registry = er.async_get(hass)
    if enable:
        # Disabled by default: pre-register the entity as enabled, as a user would.
        registry.async_get_or_create("switch", DOMAIN, UNIQUE_ID, config_entry=entry)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return registry.async_get_entity_id("switch", DOMAIN, UNIQUE_ID)


async def _switch(hass, service, entity_id):
    await hass.services.async_call("switch", service, {"entity_id": entity_id}, blocking=True)


async def test_disabled_by_default(hass, entry, panel):
    entity_id = await _setup(hass, entry, enable=False)
    registry_entry = er.async_get(hass).async_get(entity_id)
    assert registry_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(entity_id) is None


async def test_name_and_unnamed_partitions(hass, entry, panel):
    panel.partition_descriptions.return_value = ["Test partition", ""]
    panel.partitions.return_value = [{"status": "DISARMED"}, {"status": "DISARMED"}]
    entity_id = await _setup(hass, entry)
    assert er.async_get(hass).async_get(entity_id).original_name == "Arm Test partition"
    # A partition without a description gets no switch.
    assert er.async_get(hass).async_get_entity_id("switch", DOMAIN, "lares_partition_arm_1") is None


@pytest.mark.parametrize(("status", "state"), [
    ("DISARMED", "off"), ("EXIT", "on"), ("ARMED", "on"), ("ARMED_IMMEDIATE", "on"),
    ("PREALARM", "on"), ("ALARM", "on"),
    ("UNRECOGNISED", "unavailable"), ("", "unavailable"), (None, "unavailable"),
])
async def test_state_from_partition(hass, entry, panel, status, state):
    panel.partitions.return_value = [{"status": status}]
    entity_id = await _setup(hass, entry)
    assert hass.states.get(entity_id).state == state
    sensor_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "lares_partitions_0")
    expected = "unknown" if state == "unavailable" else status
    assert hass.states.get(sensor_id).state == expected


@pytest.mark.parametrize(("service", "arm"), [("turn_on", True), ("turn_off", False)])
async def test_command_success(hass, entry, panel, service, arm):
    panel.set_partition.return_value = True
    entity_id = await _setup(hass, entry)
    await _switch(hass, service, entity_id)
    panel.set_partition.assert_awaited_once_with(0, PIN, arm)


@pytest.mark.parametrize("service", ["turn_on", "turn_off"])
async def test_command_rejected(hass, entry, panel, service):
    panel.set_partition.return_value = False
    entity_id = await _setup(hass, entry)
    with pytest.raises(HomeAssistantError) as err:
        await _switch(hass, service, entity_id)
    assert not isinstance(err.value, ServiceValidationError)
    assert PIN not in str(err.value)


@pytest.mark.parametrize("service", ["turn_on", "turn_off"])
async def test_command_requires_pin(hass, entry, panel, service):
    options = {key: value for key, value in entry.options.items() if key != "pin"}
    hass.config_entries.async_update_entry(entry, options=options)
    entity_id = await _setup(hass, entry)
    with pytest.raises(ServiceValidationError):
        await _switch(hass, service, entity_id)
    panel.set_partition.assert_not_awaited()
