"""The Ksenia Lares data update coordinators."""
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
    DIAGNOSTICS_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


async def _async_fetch_optional(name, fetch):
    """Fetch optional data separately, so a failure cannot block other data.

    Returns None when the data is slow or malformed; the dependent entities
    then become unavailable while the rest keeps updating.
    """
    try:
        async with async_timeout.timeout(DEFAULT_TIMEOUT):
            return await fetch()
    except Exception as err:  # pylint: disable=broad-except
        _LOGGER.debug("Failed to update %s: %s", name, type(err).__name__)
        return None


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
    """Coordinate the alarm data updates (zones, partitions, outputs)."""

    def __init__(self, hass: HomeAssistant, client: LaresBase, scan_interval: int = DEFAULT_SCAN_INTERVAL) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            name="Ksenia Lares",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.client = client

    async def _async_update_data(self) -> dict:
        """Fetch data from Ksenia Lares client."""
        async with async_timeout.timeout(DEFAULT_TIMEOUT):
            zones = await self.client.zones()
            partitions = await self.client.partitions()

        return {
            DATA_ZONES: zones,
            DATA_PARTITIONS: partitions,
            DATA_OUTPUTS: await _async_fetch_optional("outputs", self.client.outputs),
        }


class LaresDiagnosticsCoordinator(DataUpdateCoordinator):
    """Coordinate the slow panel diagnostics (temperatures, voltages, faults, clock).

    Kept separate from the alarm coordinator so that slow or stalled
    diagnostics requests never delay publication of zone and partition
    updates. The values change slowly, and the panel's own web UI also polls
    faults less often than zones.
    """

    def __init__(self, hass: HomeAssistant, client: LaresBase) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            name="Ksenia Lares diagnostics",
            update_interval=DIAGNOSTICS_SCAN_INTERVAL,
        )
        self.client = client

    async def _async_update_data(self) -> dict:
        """Fetch panel status, faults and clock; each one may be missing (None)."""
        return {
            DATA_STATUS: await _async_fetch_optional("status", self.client.lares_status),
            DATA_FAULTS: await _async_fetch_optional("faults", self.client.faults),
            DATA_CLOCK: _with_drift(await _async_fetch_optional("clock", self.client.panel_clock)),
        }
