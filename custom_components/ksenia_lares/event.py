"""Panel log (log10.xml) as an event entity."""
from datetime import datetime
import logging

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DATA_COORDINATOR, DATA_LOGS, DOMAIN, LOG_EVENT_OTHER, LOG_EVENT_TYPES

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the panel log event entity when the panel serves its log."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id][DATA_COORDINATOR]
    device_info = await coordinator.client.device_info()

    # Fetch initial data so we have data when entities subscribe
    await coordinator.async_refresh()

    if coordinator.data.get(DATA_LOGS) is not None:
        async_add_entities([LaresLogEvent(coordinator, device_info)])


def _key(entry: dict) -> tuple:
    return (entry["id"], entry["date"], entry["time"])


def _timestamp(entry: dict) -> datetime | None:
    """Panel-local time of a log entry, or None if it cannot be parsed."""
    try:
        return datetime.strptime(f"{entry['date']} {entry['time']}", "%d/%m/%Y %H:%M:%S")
    except ValueError:
        return None


class LaresLogEvent(CoordinatorEntity, EventEntity):
    """Fires one event per new panel log entry.

    The first non-empty log read is history and is not fired: during setup
    the panel can answer a concurrent request with an empty log, which must
    not make the next read look like ten new events. Log ids are not reliably
    increasing, so an entry is new when its (id, date, time) was not seen
    before and it is not older than the newest entry already seen.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "panel_log"
    _attr_event_types = [*LOG_EVENT_TYPES.values(), LOG_EVENT_OTHER]

    def __init__(self, coordinator, device_info) -> None:
        """Initialize the event entity with the current log as history."""
        super().__init__(coordinator)

        self._attr_unique_id = "lares_panel_log"
        self._attr_device_info = device_info
        self._seen: set[tuple] = set()
        self._newest: datetime | None = None
        self._remember(coordinator.data.get(DATA_LOGS) or [])

    def _remember(self, entries: list[dict]) -> None:
        self._seen.update(_key(entry) for entry in entries)
        stamps = [ts for ts in map(_timestamp, entries) if ts is not None]
        if stamps:
            self._newest = max([*stamps, self._newest] if self._newest else stamps)

    def _is_new(self, entry: dict) -> bool:
        if _key(entry) in self._seen:
            return False
        ts = _timestamp(entry)
        return ts is None or self._newest is None or ts >= self._newest

    @property
    def available(self) -> bool:
        """Unavailable while the log cannot be read."""
        return super().available and self.coordinator.data.get(DATA_LOGS) is not None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire events for new log entries, oldest first."""
        entries = self.coordinator.data.get(DATA_LOGS)
        if entries is None:
            self.async_write_ha_state()
            return

        if not self._seen:
            # No history yet (empty reads so far): this read becomes the history.
            self._remember(entries)
            self.async_write_ha_state()
            return

        new = [entry for entry in reversed(entries) if self._is_new(entry)]
        self._remember(entries)

        if not new:
            self.async_write_ha_state()
            return

        for entry in new:
            _LOGGER.debug("Panel log entry %s (type %s)", entry["id"], entry["type"])
            self._trigger_event(
                LOG_EVENT_TYPES.get(entry["type"], LOG_EVENT_OTHER),
                {
                    "description": entry["event"],
                    "generator": entry["generator"],
                    "means": entry["means"],
                    "panel_date": entry["date"],
                    "panel_time": entry["time"],
                    "log_id": entry["id"],
                    "log_type": entry["type"],
                },
            )
            self.async_write_ha_state()
