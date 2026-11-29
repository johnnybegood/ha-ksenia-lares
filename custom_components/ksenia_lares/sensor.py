"""This component provides support for Lares partitions and panel diagnostics."""
from dataclasses import dataclass
from datetime import timedelta

from homeassistant.components.sensor import (
    SensorEntity,
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
)

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfElectricPotential, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import log_entry_attributes, log_entry_text
from .const import (
    DOMAIN,
    DATA_PARTITIONS,
    DATA_STATUS,
    DATA_FAULTS,
    DATA_LOGS,
    DATA_LOG_NEW,
    PARTITION_STATUS_DISARMED,
    PARTITION_STATUS_ARMED,
    PARTITION_STATUS_ARMED_IMMEDIATE,
    PARTITION_STATUS_ARMING,
    PARTITION_STATUS_PENDING,
    PARTITION_STATUS_ALARM,
    DATA_COORDINATOR,
)

SCAN_INTERVAL = timedelta(seconds=10)
DEFAULT_DEVICE_CLASS = "motion"


@dataclass(frozen=True, kw_only=True)
class LaresPanelSensorDescription(SensorEntityDescription):
    """A panel value: `data_key` selects the coordinator data, `key` the value in it."""

    data_key: str


PANEL_SENSORS = (
    LaresPanelSensorDescription(
        key="temperature_indoor",
        translation_key="temperature_indoor",
        data_key=DATA_STATUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    ),
    LaresPanelSensorDescription(
        key="temperature_outdoor",
        translation_key="temperature_outdoor",
        data_key=DATA_STATUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    ),
    LaresPanelSensorDescription(
        key="battery_voltage",
        translation_key="battery_voltage",
        data_key=DATA_FAULTS,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    LaresPanelSensorDescription(
        key="power_supply_voltage",
        translation_key="power_supply_voltage",
        data_key=DATA_FAULTS,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


def _panel_value(data: dict | None, description: LaresPanelSensorDescription):
    """Return a panel value from coordinator data, or None when missing."""
    return ((data or {}).get(description.data_key) or {}).get(description.key)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensors attached to a Lares alarm device from a config entry."""

    coordinator = hass.data[DOMAIN][config_entry.entry_id][DATA_COORDINATOR]
    device_info = await coordinator.client.device_info()
    partition_descriptions = await coordinator.client.partition_descriptions()

    # Fetch initial data so we have data when entities subscribe
    await coordinator.async_refresh()

    async_add_entities(
        LaresSensor(coordinator, idx, partition_descriptions[idx], device_info)
        for idx, zone in enumerate(coordinator.data[DATA_PARTITIONS])
    )

    # Only values the panel reports at setup, e.g. no outdoor probe -> no entity.
    async_add_entities(
        LaresPanelSensor(coordinator, description, device_info)
        for description in PANEL_SENSORS
        if _panel_value(coordinator.data, description) is not None
    )

    if coordinator.data.get(DATA_LOGS) is not None:
        async_add_entities([LaresLastLogSensor(coordinator, device_info)])


class LaresSensor(CoordinatorEntity, SensorEntity):
    """An implementation of a Lares partition sensor."""

    def __init__(self, coordinator, idx, description, device_info) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)

        self._coordinator = coordinator
        self._description = description
        self._idx = idx

        self._attr_icon = "mdi:shield"
        self._attr_device_info = device_info
        self._attr_device_class = SensorDeviceClass.ENUM
        self._attr_options = [
            PARTITION_STATUS_DISARMED,
            PARTITION_STATUS_ARMED,
            PARTITION_STATUS_ARMED_IMMEDIATE,
            PARTITION_STATUS_ARMING,
            PARTITION_STATUS_PENDING,
            PARTITION_STATUS_ALARM,
        ]

        # Hide sensor if it has no description
        is_inactive = not self._description

        self._attr_entity_registry_enabled_default = not is_inactive
        self._attr_entity_registry_visible_default = not is_inactive

    @property
    def unique_id(self):
        """Return Unique ID string."""
        return f"lares_partitions_{self._idx}"

    @property
    def name(self):
        """Return the name of this entity."""
        return self._description

    @property
    def native_value(self):
        """Return the status of this partition."""
        return self._coordinator.data[DATA_PARTITIONS][self._idx]["status"]


class LaresPanelSensor(CoordinatorEntity, SensorEntity):
    """A panel-level measurement, such as a temperature or voltage."""

    _attr_has_entity_name = True
    entity_description: LaresPanelSensorDescription

    def __init__(self, coordinator, description: LaresPanelSensorDescription, device_info) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)

        self.entity_description = description
        self._attr_unique_id = f"lares_{description.key}"
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        """Unavailable while the panel does not report this value."""
        return super().available and self.native_value is not None

    @property
    def native_value(self):
        """Return the current value."""
        return _panel_value(self.coordinator.data, self.entity_description)


class LaresLastLogSensor(CoordinatorEntity, SensorEntity):
    """Text of the latest panel log entry, e.g. 'Disinserimento · Zone A · User'.

    When one poll brings several new entries (arming writes several at once),
    each is written as its own state, so the logbook and history keep all of them.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "last_log_entry"
    _attr_icon = "mdi:text-box-outline"

    def __init__(self, coordinator, device_info) -> None:
        """Initialize with the newest entry already in the panel log."""
        super().__init__(coordinator)

        self._attr_unique_id = "lares_last_log_entry"
        self._attr_device_info = device_info
        logs = coordinator.data.get(DATA_LOGS) or []
        self._show(logs[0] if logs else None)

    def _show(self, entry: dict | None) -> None:
        self._attr_native_value = log_entry_text(entry) if entry else None
        self._attr_extra_state_attributes = log_entry_attributes(entry) if entry else {}

    @property
    def available(self) -> bool:
        """Unavailable while the log cannot be read."""
        return super().available and self.coordinator.data.get(DATA_LOGS) is not None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write one state per new log entry, oldest first."""
        new = self.coordinator.data.get(DATA_LOG_NEW) or []
        if self._attr_native_value is None and not new:
            # Started with an empty log read: show the newest entry once known.
            logs = self.coordinator.data.get(DATA_LOGS) or []
            self._show(logs[0] if logs else None)

        if not new:
            self.async_write_ha_state()
            return

        for entry in new:
            self._show(entry)
            self.async_write_ha_state()
