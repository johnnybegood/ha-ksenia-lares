"""Panel log (log10.xml) parsing and the event entity."""
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock

from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from lxml import etree

from custom_components.ksenia_lares.base import LaresBase
from custom_components.ksenia_lares.const import DATA_COORDINATOR, DOMAIN

FIXTURES = Path(__file__).parent / "fixtures"


def _entry(log_id, time="16:00:00", type_="2", event="Inserimento", date="27/11/2026"):
    return {"id": str(log_id), "type": type_, "date": date, "time": time, "event": event,
            "generator": "Partition A", "means": "User 1"}


HISTORY = [_entry(2, "15:06:12"), _entry(1, "15:00:00")]  # Newest first, like the panel.


async def test_logs_parsing():
    client = LaresBase({"host": "panel.invalid", "port": 80, "username": "test", "password": "test"})
    client.get = AsyncMock(return_value=etree.fromstring((FIXTURES / "log10.xml").read_bytes()))
    logs = await client.logs()
    client.get.assert_awaited_once_with("log/log10.xml")
    assert len(logs) == 10
    assert logs[0] == {"id": "1532", "type": "3", "date": "27/11/2026", "time": "15:51:10",
                       "event": "Reset Comunicazioni", "generator": "", "means": ""}
    assert logs[1]["event"] == "Disinserimento"  # Trailing padding removed.
    assert [log["type"] for log in logs].count("4") == 1


async def test_logs_unavailable():
    client = LaresBase({"host": "panel.invalid", "port": 80, "username": "test", "password": "test"})
    client.get = AsyncMock(return_value=None)
    assert await client.logs() is None


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll(hass, freezer):
    """One coordinator poll, 15 s later; refreshed directly to be deterministic."""
    freezer.tick(timedelta(seconds=15))
    coordinator = next(iter(hass.data[DOMAIN].values()))[DATA_COORDINATOR]
    await coordinator.async_refresh()
    await hass.async_block_till_done()


def _state(hass):
    entity_id = er.async_get(hass).async_get_entity_id("event", DOMAIN, "lares_panel_log")
    return hass.states.get(entity_id) if entity_id else None


async def test_history_is_not_fired(hass, entry, panel):
    panel.logs.return_value = HISTORY
    await _setup(hass, entry)
    state = _state(hass)
    assert state.state == "unknown"
    assert state.attributes["friendly_name"] == "Test Lares Panel log"
    assert state.attributes["event_types"] == ["event", "system", "tamper", "other"]


async def test_new_entries_fire_events_oldest_first(hass, entry, panel, freezer):
    panel.logs.return_value = HISTORY
    await _setup(hass, entry)

    fired = []
    hass.bus.async_listen("state_changed", callback(lambda e: fired.append(e.data["new_state"])))
    tamper = _entry(4, "16:05:00", type_="4", event="Sabotaggio Centrale")
    panel.logs.return_value = [tamper, _entry(3, "16:00:00"), *HISTORY]
    await _poll(hass, freezer)

    events = [s for s in fired if s and s.entity_id.startswith("event.")]
    assert [s.attributes["log_id"] for s in events] == ["3", "4"]
    last = _state(hass)
    assert last.attributes["event_type"] == "tamper"
    assert last.attributes["description"] == "Sabotaggio Centrale"
    assert last.attributes["panel_time"] == "16:05:00"
    assert last.attributes["log_type"] == "4"
    first = events[0].attributes
    assert (first["event_type"], first["generator"], first["means"]) == ("event", "Partition A", "User 1")

    # The same entries on the next poll fire nothing.
    state_before = last.state
    await _poll(hass, freezer)
    assert _state(hass).state == state_before


async def test_unknown_type_and_older_entries(hass, entry, panel, freezer):
    panel.logs.return_value = HISTORY
    await _setup(hass, entry)

    # Unseen but older than the newest known entry: not fired.
    panel.logs.return_value = [*HISTORY, _entry(90, "14:00:00")]
    await _poll(hass, freezer)
    assert _state(hass).state == "unknown"

    panel.logs.return_value = [_entry(5, "16:10:00", type_="9", event="?"), *HISTORY]
    await _poll(hass, freezer)
    assert _state(hass).attributes["event_type"] == "other"


async def test_log_failure_and_recovery(hass, entry, panel, freezer):
    panel.logs.return_value = HISTORY
    await _setup(hass, entry)

    panel.zones.return_value = [{"status": "ALARM", "bypass": "UN_BYPASS"}]
    panel.logs.side_effect = AttributeError("malformed")
    await _poll(hass, freezer)
    assert _state(hass).state == "unavailable"
    zone_id = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, "lares_zones_0")
    assert hass.states.get(zone_id).state == "on"

    panel.logs.side_effect = None
    panel.logs.return_value = [_entry(3, "16:00:00"), *HISTORY]
    await _poll(hass, freezer)
    assert _state(hass).attributes["log_id"] == "3"


async def test_empty_first_read_is_not_a_baseline(hass, entry, panel, freezer):
    # Seen on a real panel: a concurrent setup request returned an empty log.
    panel.logs.return_value = []
    await _setup(hass, entry)
    panel.logs.return_value = HISTORY
    await _poll(hass, freezer)
    assert _state(hass).state == "unknown"  # Becomes history, nothing fired.

    panel.logs.return_value = [_entry(3, "16:00:00"), *HISTORY]
    await _poll(hass, freezer)
    assert _state(hass).attributes["log_id"] == "3"


async def test_no_entity_without_log(hass, entry, panel):
    await _setup(hass, entry)  # conftest: logs() returns None.
    assert _state(hass) is None
    assert _sensor(hass) is None


def _sensor(hass):
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "lares_last_log_entry")
    return hass.states.get(entity_id) if entity_id else None


async def test_last_event_sensor_starts_with_newest_entry(hass, entry, panel):
    panel.logs.return_value = HISTORY
    await _setup(hass, entry)
    state = _sensor(hass)
    assert state.state == "Inserimento · Partition A · User 1"
    assert state.attributes["friendly_name"] == "Test Lares Last panel event"
    assert state.attributes["log_id"] == "2"
    assert state.attributes["panel_time"] == "15:06:12"


async def test_last_event_sensor_writes_each_new_entry(hass, entry, panel, freezer):
    panel.logs.return_value = HISTORY
    await _setup(hass, entry)

    states = []

    @callback  # Runs in the event loop, so states are recorded in write order.
    def _record(event):
        if event.data["entity_id"] == _sensor(hass).entity_id:
            states.append(event.data["new_state"].state)

    hass.bus.async_listen("state_changed", _record)
    tamper = {**_entry(4, "16:05:00", type_="4", event="Sabotaggio Centrale"), "generator": "", "means": ""}
    panel.logs.return_value = [tamper, _entry(3, "16:00:00", event="Disinserimento"), *HISTORY]
    await _poll(hass, freezer)

    assert states == ["Disinserimento · Partition A · User 1", "Sabotaggio Centrale"]
    assert _sensor(hass).attributes["log_type"] == "4"

    await _poll(hass, freezer)  # Nothing new: no further states.
    assert len(states) == 2


async def test_last_event_sensor_after_empty_first_read(hass, entry, panel, freezer):
    panel.logs.return_value = []
    await _setup(hass, entry)
    assert _sensor(hass).state == "unknown"

    panel.logs.return_value = HISTORY
    await _poll(hass, freezer)
    assert _sensor(hass).state == "Inserimento · Partition A · User 1"


def test_log_entry_text_is_capped():
    from custom_components.ksenia_lares.coordinator import log_entry_text
    assert len(log_entry_text({**_entry(1), "event": "x" * 300})) == 255
    assert log_entry_text({**_entry(1), "generator": "", "means": ""}) == "Inserimento"
