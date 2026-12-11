"""The Ksenia Lares data update coordinator."""
from datetime import datetime, timedelta, timezone
import logging
import async_timeout

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .base import LaresBase
from .const import (
    DEFAULT_TIMEOUT,
    DATA_PARTITIONS,
    DATA_ZONES,
    DATA_OUTPUTS,
    DATA_STATUS,
    DATA_FAULTS,
    DATA_CLOCK,
    DEFAULT_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

# Temperatures, voltages and faults change slowly; the panel's own web UI
# also polls faults less often than zones. Fetch them at most this often.
SLOW_UPDATE_INTERVAL = timedelta(seconds=60)


def _with_drift(clock: dict | None) -> dict | None:
    """Add the panel clock drift (seconds, panel minus Home Assistant local time).

    The panel timestamp is its local wall-clock time encoded as UTC, so it is
    compared with Home Assistant's local time, both without time zone.
    """
    if not clock or clock.get("timestamp") is None:
        return clock
    panel = datetime.fromtimestamp(clock["timestamp"], timezone.utc).replace(tzinfo=None)
    local_now = dt_util.now().replace(tzinfo=None, microsecond=0)
    return {
        **clock,
        "drift": round((panel - local_now).total_seconds()),
        "panel_time": panel.isoformat(),
    }


class LaresDataUpdateCoordinator(DataUpdateCoordinator):
    """Coordinate for data updates from Ksenia Lares."""

    def __init__(self, hass: HomeAssistant, client: LaresBase, scan_interval: int = DEFAULT_SCAN_INTERVAL) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            name="Ksenia Lares",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.client = client
        self._slow_data = {DATA_STATUS: None, DATA_FAULTS: None, DATA_CLOCK: None}
        self._slow_updated = None

    async def _async_update_data(self) -> dict:
        """Fetch data from Ksenia Lares client."""
        async with async_timeout.timeout(DEFAULT_TIMEOUT):
            zones = await self.client.zones()
            partitions = await self.client.partitions()

        now = dt_util.utcnow()
        if self._slow_updated is None or now - self._slow_updated >= SLOW_UPDATE_INTERVAL:
            # A failed fetch is retried on the next slow update, not every poll.
            self._slow_updated = now
            self._slow_data = {
                DATA_STATUS: await self._async_fetch_optional("status", self.client.lares_status),
                DATA_FAULTS: await self._async_fetch_optional("faults", self.client.faults),
                DATA_CLOCK: _with_drift(
                    await self._async_fetch_optional("clock", self.client.panel_clock)
                ),
            }

        return {
            DATA_ZONES: zones,
            DATA_PARTITIONS: partitions,
            DATA_OUTPUTS: await self._async_fetch_optional("outputs", self.client.outputs),
            **self._slow_data,
        }

    async def _async_fetch_optional(self, name, fetch):
        """Fetch optional data separately, so a failure cannot block alarm updates.

        Returns None when the data is slow or malformed; the dependent entities
        then become unavailable while zones and partitions keep updating.
        """
        try:
            async with async_timeout.timeout(DEFAULT_TIMEOUT):
                return await fetch()
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.debug("Failed to update %s: %s", name, type(err).__name__)
            return None
