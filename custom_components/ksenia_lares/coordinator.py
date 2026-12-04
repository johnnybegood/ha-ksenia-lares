"""The Ksenia Lares data update coordinator."""
from datetime import datetime, timedelta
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
    DATA_LOGS,
    DATA_LOG_NEW,
    DEFAULT_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

# Temperatures, voltages and faults change slowly; the panel's own web UI
# also polls faults less often than zones. Fetch them at most this often.
SLOW_UPDATE_INTERVAL = timedelta(seconds=60)

MAX_STATE_LENGTH = 255  # Home Assistant limit for a state string.


def log_entry_text(entry: dict) -> str:
    """Readable one-line text of a log entry, e.g. 'Disinserimento · Zone A · User'."""
    parts = (entry["event"], entry["generator"], entry["means"])
    return " · ".join(part for part in parts if part)[:MAX_STATE_LENGTH]


def log_entry_attributes(entry: dict) -> dict:
    """Attributes shared by the log event entity and the last-event sensor."""
    return {
        "description": entry["event"],
        "generator": entry["generator"],
        "means": entry["means"],
        "panel_date": entry["date"],
        "panel_time": entry["time"],
        "log_id": entry["id"],
        "log_type": entry["type"],
    }


def _log_key(entry: dict) -> tuple:
    return (entry["id"], entry["date"], entry["time"])


def _log_timestamp(entry: dict) -> datetime | None:
    """Panel-local time of a log entry, or None if it cannot be parsed."""
    try:
        return datetime.strptime(f"{entry['date']} {entry['time']}", "%d/%m/%Y %H:%M:%S")
    except ValueError:
        return None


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
        self._slow_data = {DATA_STATUS: None, DATA_FAULTS: None}
        self._slow_updated = None
        self._log_seen: set[tuple] = set()
        self._log_newest: datetime | None = None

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
            }

        # Every poll: events must be caught before newer ones push them out of log10.
        logs = await self._async_fetch_optional("logs", self.client.logs)

        return {
            DATA_ZONES: zones,
            DATA_PARTITIONS: partitions,
            DATA_OUTPUTS: await self._async_fetch_optional("outputs", self.client.outputs),
            DATA_LOGS: logs,
            DATA_LOG_NEW: self._new_log_entries(logs),
            **self._slow_data,
        }

    def _new_log_entries(self, entries: list[dict] | None) -> list[dict]:
        """Return log entries not seen in earlier polls, oldest first.

        The first non-empty read is history and returns nothing: during setup
        the panel can answer a concurrent request with an empty log, which must
        not make the next read look like ten new entries. Log ids are not
        reliably increasing, so an entry is new when its (id, date, time) was
        not seen and it is not older than the newest entry already seen.
        """
        if not entries:
            return []

        new = []
        if self._log_seen:
            for entry in reversed(entries):
                if _log_key(entry) in self._log_seen:
                    continue
                ts = _log_timestamp(entry)
                if ts is None or self._log_newest is None or ts >= self._log_newest:
                    new.append(entry)

        # Older entries are excluded by the timestamp check, so remembering
        # only the current window keeps this set small.
        self._log_seen = {_log_key(entry) for entry in entries}
        stamps = [ts for ts in map(_log_timestamp, entries) if ts is not None]
        if stamps:
            self._log_newest = max([*stamps, self._log_newest] if self._log_newest else stamps)

        return new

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
