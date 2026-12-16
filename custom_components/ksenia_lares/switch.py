"""Lares zone bypass, output and partition arm/disarm switches."""
import logging
from datetime import timedelta

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import LaresDataUpdateCoordinator
from .const import (
    DOMAIN,
    DATA_ZONES,
    DATA_OUTPUTS,
    DATA_PARTITIONS,
    PARTITION_STATUS_DISARMED,
    PARTITION_STATUS_ARMED,
    PARTITION_STATUS_ARMED_IMMEDIATE,
    PARTITION_STATUS_ARMING,
    PARTITION_STATUS_PENDING,
    PARTITION_STATUS_ALARM,
    ZONE_BYPASS_ON,
    ZONE_STATUS_NOT_USED,
    OUTPUT_STATUS_ON,
    OUTPUT_TYPE_NOT_USED,
    DATA_COORDINATOR,
    CONF_PIN,
)

_LOGGER = logging.getLogger(__name__)
SCAN_INTERVAL = timedelta(seconds=10)

_KNOWN_PARTITION_STATUSES = frozenset({
    PARTITION_STATUS_DISARMED,
    PARTITION_STATUS_ARMED,
    PARTITION_STATUS_ARMED_IMMEDIATE,
    PARTITION_STATUS_ARMING,
    PARTITION_STATUS_PENDING,
    PARTITION_STATUS_ALARM,
})


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up zone bypass switches for zones in the Lares alarm device from a config entry."""

    coordinator = hass.data[DOMAIN][config_entry.entry_id][DATA_COORDINATOR]
    device_info = await coordinator.client.device_info()
    zone_descriptions = await coordinator.client.zone_descriptions()
    output_descriptions = await coordinator.client.output_descriptions()
    options = { CONF_PIN: config_entry.options.get(CONF_PIN)}

    # Fetch initial data so we have data when entities subscribe
    await coordinator.async_refresh()

    async_add_entities(
        LaresBypassSwitch(coordinator, idx, zone_descriptions[idx], device_info, options)
        for idx, zone in enumerate(coordinator.data[DATA_ZONES])
    )

    # Outputs are optional: missing or short metadata must not prevent the
    # bypass switches above, and each entity keeps its status-list index.
    output_descriptions = output_descriptions or []
    async_add_entities(
        LaresOutputSwitch(
            coordinator,
            idx,
            output_descriptions[idx] if idx < len(output_descriptions) else f"Output {idx + 1}",
            device_info,
            options,
        )
        for idx, output in enumerate(coordinator.data.get(DATA_OUTPUTS) or [])
    )

    # One arm/disarm switch per named partition; disabled by default (opt-in).
    # Missing partition status must not prevent the switches above.
    partition_descriptions = await coordinator.client.partition_descriptions() or []
    partitions = (coordinator.data or {}).get(DATA_PARTITIONS) or []
    async_add_entities(
        LaresPartitionArmSwitch(coordinator, idx, description, device_info, options)
        for idx, description in enumerate(partition_descriptions)
        if description and idx < len(partitions)
    )


async def _async_send_protected_command(coordinator, pin, send, what: str) -> None:
    """Validate the stored PIN, send a panel command and refresh on success.

    `send` is called with the PIN and returns whether the panel accepted the
    command. Errors never include the PIN.
    """
    if pin is None or not str(pin).strip():
        raise ServiceValidationError(
            f"A PIN must be configured in the integration options to control {what}"
        )

    if not await send(pin):
        raise HomeAssistantError(f"The panel rejected the command for {what}")

    await coordinator.async_request_refresh()


class LaresBypassSwitch(CoordinatorEntity, SwitchEntity):
    """An implementation of a Lares zone bypass switch."""

    _attr_translation_key = "bypass"
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:shield-off"

    def __init__(self, coordinator: LaresDataUpdateCoordinator, idx: int, description: str, device_info: dict, options: dict) -> None:
        """Initialize the switch."""
        super().__init__(coordinator)

        self._coordinator = coordinator
        self._idx = idx
        self._pin = options[CONF_PIN]

        self._attr_unique_id = f"lares_bypass_{self._idx}"
        self._attr_device_info = device_info
        self._attr_name = description

        is_used = (
            self._coordinator.data[DATA_ZONES][self._idx]["status"] != ZONE_STATUS_NOT_USED
        )

        self._attr_entity_registry_enabled_default = is_used
        self._attr_entity_registry_visible_default = is_used

    @property
    def is_on(self) -> bool | None:
        """Return true if the zone is bypassed."""
        status = self._coordinator.data[DATA_ZONES][self._idx]["bypass"]
        return status == ZONE_BYPASS_ON

    async def async_turn_on(self, **kwargs):
        """Bypass the zone."""
        await self._async_bypass(True)

    async def async_turn_off(self, **kwargs):
        """Restore (unbypass) the zone."""
        await self._async_bypass(False)

    async def _async_bypass(self, bypass: bool) -> None:
        await _async_send_protected_command(
            self._coordinator,
            self._pin,
            lambda pin: self._coordinator.client.bypass_zone(self._idx, pin, bypass),
            f"zone {self._idx + 1}",
        )


class LaresOutputSwitch(CoordinatorEntity, SwitchEntity):
    """An implementation of a Lares output (automation) switch."""

    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_icon = "mdi:export"

    def __init__(self, coordinator: LaresDataUpdateCoordinator, idx: int, description: str, device_info: dict, options: dict) -> None:
        """Initialize the switch."""
        super().__init__(coordinator)

        self._coordinator = coordinator
        self._idx = idx
        self._pin = options[CONF_PIN]

        self._attr_unique_id = f"lares_output_{self._idx}"
        self._attr_device_info = device_info
        self._attr_name = description

        output = self._output

        # Only outputs that are in use and remotely controllable are shown by
        # default; everything else stays hidden+disabled in the registry.
        is_controllable = bool(
            output
            and output["type"] != OUTPUT_TYPE_NOT_USED
            and output["remoteControl"]
        )

        self._attr_entity_registry_enabled_default = is_controllable
        self._attr_entity_registry_visible_default = is_controllable

    @property
    def _output(self) -> dict | None:
        """Return this output's latest status, or None when it is absent."""
        outputs = (self._coordinator.data or {}).get(DATA_OUTPUTS)
        if outputs is None or self._idx >= len(outputs):
            return None
        return outputs[self._idx]

    @property
    def is_on(self) -> bool | None:
        """Return true if the output is on."""
        output = self._output
        if output is None:
            return None
        return output["status"] == OUTPUT_STATUS_ON

    @property
    def available(self) -> bool:
        """Return True if the last update succeeded and the output is in use."""
        output = self._output
        return (
            super().available
            and output is not None
            and output["type"] != OUTPUT_TYPE_NOT_USED
        )

    async def async_turn_on(self, **kwargs):
        """Turn the output on."""
        await self._async_set_output(True)

    async def async_turn_off(self, **kwargs):
        """Turn the output off."""
        await self._async_set_output(False)

    async def _async_set_output(self, turn_on: bool) -> None:
        """Send the output command and surface failures to the caller."""
        await _async_send_protected_command(
            self._coordinator,
            self._pin,
            lambda pin: self._coordinator.client.set_output(self._idx, pin, turn_on),
            f"output {self._idx + 1}",
        )


class LaresPartitionArmSwitch(CoordinatorEntity, SwitchEntity):
    """Arm (with exit delay) or disarm a single partition.

    On while arming, armed, pending or in alarm. Unknown states are unavailable.
    Disabled by default: arming bypasses the scenario mapping of the alarm
    panel, so users opt in per partition. Uses the PIN from the options.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "partition_arm"
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_icon = "mdi:shield-lock-outline"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: LaresDataUpdateCoordinator, idx: int, description: str, device_info: dict, options: dict) -> None:
        """Initialize the switch."""
        super().__init__(coordinator)

        self._idx = idx
        self._pin = options[CONF_PIN]

        self._attr_unique_id = f"lares_partition_arm_{idx}"
        self._attr_device_info = device_info
        self._attr_translation_placeholders = {"partition": description}

    @property
    def _status(self) -> str | None:
        partitions = (self.coordinator.data or {}).get(DATA_PARTITIONS) or []
        if self._idx >= len(partitions):
            return None
        status = partitions[self._idx].get("status")
        return status if status in _KNOWN_PARTITION_STATUSES else None

    @property
    def available(self) -> bool:
        """Unavailable while the partition status is unknown."""
        return super().available and self._status is not None

    @property
    def is_on(self) -> bool | None:
        """Return the arm state, or None for an unrecognised status."""
        status = self._status
        return None if status is None else status != PARTITION_STATUS_DISARMED

    async def async_turn_on(self, **kwargs):
        """Arm the partition."""
        await self._async_set(True)

    async def async_turn_off(self, **kwargs):
        """Disarm the partition."""
        await self._async_set(False)

    async def _async_set(self, arm: bool) -> None:
        """Send the command and surface failures to the caller."""
        await _async_send_protected_command(
            self.coordinator,
            self._pin,
            lambda pin: self.coordinator.client.set_partition(self._idx, pin, arm),
            f"partition {self._idx + 1}",
        )