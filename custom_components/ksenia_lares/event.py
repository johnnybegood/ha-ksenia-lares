"""Panel log (log10.xml) as an event entity."""
import logging

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DATA_COORDINATOR,
    DATA_LOGS,
    DATA_LOG_NEW,
    DOMAIN,
    LOG_EVENT_OTHER,
    LOG_EVENT_TYPES,
)
from .coordinator import log_entry_attributes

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


class LaresLogEvent(CoordinatorEntity, EventEntity):
    """Fires one event per new panel log entry (detected by the coordinator)."""

    _attr_has_entity_name = True
    _attr_translation_key = "panel_log"
    _attr_event_types = [*LOG_EVENT_TYPES.values(), LOG_EVENT_OTHER]

    def __init__(self, coordinator, device_info) -> None:
        """Initialize the event entity."""
        super().__init__(coordinator)

        self._attr_unique_id = "lares_panel_log"
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        """Unavailable while the log cannot be read."""
        return super().available and self.coordinator.data.get(DATA_LOGS) is not None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire events for new log entries, oldest first."""
        new = self.coordinator.data.get(DATA_LOG_NEW) or []
        if not new:
            self.async_write_ha_state()
            return

        for entry in new:
            _LOGGER.debug("Panel log entry %s (type %s)", entry["id"], entry["type"])
            self._trigger_event(
                LOG_EVENT_TYPES.get(entry["type"], LOG_EVENT_OTHER),
                log_entry_attributes(entry),
            )
            self.async_write_ha_state()
