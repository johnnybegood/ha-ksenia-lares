"""Alarm control panel state derived from partition statuses."""
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.ksenia_lares.const import DOMAIN


async def _panel_state(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "alarm_control_panel", DOMAIN, "lares_panel_Test_Lares"
    )
    return hass.states.get(entity_id).state


@pytest.mark.parametrize(("status", "state"), [
    ("DISARMED", "disarmed"),
    ("EXIT", "arming"),
    ("ARMED", "armed_away"),  # The entry maps "Test partition" to away.
    ("ARMED_IMMEDIATE", "armed_away"),
    ("PREALARM", "pending"),
    ("ALARM", "triggered"),
])
async def test_state_from_partition(hass, entry, panel, status, state):
    panel.partitions.return_value = [{"status": status}]
    assert await _panel_state(hass, entry) == state


@pytest.mark.parametrize(("statuses", "state"), [
    (["ARMED", "ALARM"], "triggered"),  # Alarm on an unmapped partition still counts.
    (["DISARMED", "ALARM"], "triggered"),
    (["EXIT", "PREALARM"], "pending"),
    (["PREALARM", "ALARM"], "triggered"),
])
async def test_alarm_takes_precedence(hass, entry, panel, statuses, state):
    panel.partition_descriptions.return_value = ["Test partition", "Other partition"]
    panel.partitions.return_value = [{"status": status} for status in statuses]
    assert await _panel_state(hass, entry) == state
