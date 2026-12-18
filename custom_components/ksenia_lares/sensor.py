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
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    DATA_PARTITIONS,
    DATA_STATUS,
    DATA_FAULTS,
    DATA_CLOCK,
    PARTITION_STATUS_DISARMED,
    PARTITION_STATUS_ARMED,
    PARTITION_STATUS_ARMED_IMMEDIATE,
    PARTITION_STATUS_ARMING,
    PARTITION_STATUS_PENDING,
    PARTITION_STATUS_ALARM,
    DATA_COORDINATOR,
    DATA_DIAGNOSTICS_COORDINATOR,
)

SCAN_INTERVAL = timedelta(seconds=10)
DEFAULT_DEVICE_CLASS = "motion"


@dataclass(frozen=True, kw_only=True)
class LaresPanelSensorDescription(SensorEntityDescription):
    """A panel value: `data_key` selects the coordinator data, `key` the value in it.

    `attributes` lists other keys of the same data to expose as attributes.
    """

    data_key: str
    attributes: tuple[str, ...] = ()


# The voltage sensors are disabled by default (manual opt-in): the raw-to-volt
# factor is empirical, calibrated on a BTicino BT-4200 16IP over 13.64-13.94 V,
# and not yet verified on Ksenia 48IP/128IP panels.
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
        entity_registry_enabled_default=False,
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
        entity_registry_enabled_default=False,
    ),
    LaresPanelSensorDescription(
        key="drift",
        translation_key="clock_drift",
        data_key=DATA_CLOCK,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
        attributes=("panel_time", "web_server_firmware", "web_server_html"),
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

    # Diagnostics have their own coordinator (refreshed during entry setup).
    # Only values the panel reports at setup, e.g. no outdoor probe -> no entity.
    diagnostics = hass.data[DOMAIN][config_entry.entry_id][DATA_DIAGNOSTICS_COORDINATOR]
    async_add_entities(
        LaresPanelSensor(diagnostics, description, device_info)
        for description in PANEL_SENSORS
        if _panel_value(diagnostics.data, description) is not None
    )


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
        status = self._coordinator.data[DATA_PARTITIONS][self._idx].get("status")
        # An invalid enum value can interrupt coordinator updates on older HA.
        return status if status in self._attr_options else None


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

    @property
    def extra_state_attributes(self) -> dict | None:
        """Return the related values listed in the description, if any."""
        if not self.entity_description.attributes:
            return None
        data = (self.coordinator.data or {}).get(self.entity_description.data_key) or {}
        return {key: data.get(key) for key in self.entity_description.attributes}
