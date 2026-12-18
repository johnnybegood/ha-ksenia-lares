"""Base component for Lares"""
import asyncio
from functools import partial
import logging
import re
from typing import Any

import aiohttp
from getmac import get_mac_address
from lxml import etree
from lxml.etree import Element

from homeassistant.const import CONF_SSL
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, format_mac

from .const import (
    DOMAIN,
    MANUFACTURER,
    OUTPUT_ON_VALUE,
    OUTPUT_OFF_VALUE,
    PARTITION_ARM_VALUE,
    PARTITION_DISARM_VALUE,
    FAULT_FIELDS,
    FAULT_BUS_PERIPHERALS,
    VOLTAGE_RAW_PER_VOLT,
)

_LOGGER = logging.getLogger(__name__)

_TEMPERATURE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*C?\s*$")


def _parse_temperature(text: str | None) -> float | None:
    """Parse a panel temperature such as ' +20.8 C'; None if absent or invalid."""
    match = _TEMPERATURE.match(text or "")
    return float(match.group(1)) if match else None


def _parse_voltage(text: str | None) -> float | None:
    """Convert a raw faults.xml voltage reading to volts; None if invalid."""
    try:
        return round(int(text) / VOLTAGE_RAW_PER_VOLT, 2)
    except (TypeError, ValueError):
        return None


class LaresBase:
    """The implementation of the Lares base class."""

    def __init__(self, data: dict) -> None:
        username = data["username"]
        password = data["password"]
        host = data["host"]
        port = data["port"]

        self._auth = aiohttp.BasicAuth(username, password)

        self._ip = host
        self._port = port
        scheme = "https" if data.get(CONF_SSL, False) else "http"
        # IPv6 literals need brackets in URLs, but keep the stored identity intact.
        url_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
        self._host = f"{scheme}://{url_host}:{port}"

        self._model = None
        self._info = None
        self._zone_descriptions = None
        self._partition_descriptions = None
        self._scenario_descriptions = None
        self._output_descriptions = None

    async def info(self) -> dict | None:
        """Get general info.

        Cached after the first successful read, like the description lists:
        setup asks for it once per platform, and each read also resolves the
        MAC address. A failed read is not cached, so it is retried.
        """
        if self._info is not None:
            return dict(self._info)

        response = await self.get("info/generalInfo.xml")

        if response is None:
            return None

        # getmac reads the ARP table and may run system commands: keep it
        # off the event loop.
        mac = await asyncio.get_running_loop().run_in_executor(
            None, partial(get_mac_address, ip=self._ip)
        )
        unique_id = str(mac)

        if mac is None:
            # Fallback to IP addresses when MAC cannot be determined
            unique_id = f"{self._ip}:{self._port}"

        info = {
            "mac": mac,
            "id": unique_id,
            "name": response.xpath("/generalInfo/productName")[0].text,
            "info": response.xpath("/generalInfo/info1")[0].text,
            "version": response.xpath("/generalInfo/productHighRevision")[0].text,
            "revision": response.xpath("/generalInfo/productLowRevision")[0].text,
            "build": response.xpath("/generalInfo/productBuildRevision")[0].text,
        }

        self._info = info
        return dict(info)

    async def device_info(self) -> dict | None:
        """Get device info"""
        device_info = await self.info()

        if device_info is None:
            return None

        info = {
            "identifiers": {(DOMAIN, device_info["id"])},
            "name": device_info["name"],
            "manufacturer": MANUFACTURER,
            "model": device_info["name"],
            "sw_version": f'{device_info["version"]}.{device_info["revision"]}.{device_info["build"]}',
            "configuration_url": self._host
        }

        mac = device_info["mac"]

        if mac is not None:
            info["connections"] = {(CONNECTION_NETWORK_MAC, format_mac(mac))}

        return info

    async def zone_descriptions(self):
        """Get available zones"""
        model = await self.get_model()
        if self._zone_descriptions is None:
            self._zone_descriptions = await self.get_descriptions(
                f"zones/zonesDescription{model}.xml", "/zonesDescription/zone"
            )

        return self._zone_descriptions

    async def zones(self):
        """Get available zones"""
        model = await self.get_model()
        response = await self.get(f"zones/zonesStatus{model}.xml")

        if response is None:
            return None

        zones = response.xpath("/zonesStatus/zone")

        return [
            {
                "status": zone.find("status").text,
                "bypass": zone.find("bypass").text,
            }
            for zone in zones
        ]

    async def partition_descriptions(self):
        """Get available partitions"""
        model = await self.get_model()

        if self._partition_descriptions is None:
            self._partition_descriptions = await self.get_descriptions(
                f"partitions/partitionsDescription{model}.xml",
                "/partitionsDescription/partition",
            )

        return self._partition_descriptions

    async def partitions(self):
        """Get status of partitions"""
        model = await self.get_model()
        response = await self.get(f"partitions/partitionsStatus{model}.xml")

        if response is None:
            return None

        partitions = response.xpath("/partitionsStatus/partition")

        return [
            {
                "status": partition.text,
            }
            for partition in partitions
        ]

    async def output_descriptions(self):
        """Get available outputs"""
        model = await self.get_model()

        if self._output_descriptions is None:
            self._output_descriptions = await self.get_descriptions(
                f"outputs/outputsDescription{model}.xml", "/outputsDescription/output"
            )

        return self._output_descriptions

    async def outputs(self):
        """Get status of outputs"""
        model = await self.get_model()
        response = await self.get(f"outputs/outputsStatus{model}.xml")

        if response is None:
            return None

        outputs = response.xpath("/outputsStatus/output")

        return [
            {
                "status": output.find("status").text,
                "type": output.find("type").text,
                "value": output.find("value").text,
                "noPin": output.find("noPIN").text == "TRUE",
                "remoteControl": output.find("remoteControl").text == "TRUE",
            }
            for output in outputs
        ]

    async def scenarios(self):
        """Get status of scenarios"""
        response = await self.get("scenarios/scenariosOptions.xml")

        if response is None:
            return None

        scenarios = response.xpath("/scenariosOptions/scenario")

        return [
            {
                "id": idx,
                "enabled": scenario.find("abil").text == "TRUE",
                "noPin": scenario.find("nopin").text == "TRUE",
            }
            for idx, scenario in enumerate(scenarios)
        ]

    async def scenario_descriptions(self):
        """Get descriptions of scenarios"""
        if self._scenario_descriptions is None:
            self._scenario_descriptions = await self.get_descriptions(
                "scenarios/scenariosDescription.xml", "/scenariosDescription/scenario"
            )

        return self._scenario_descriptions

    async def panel_clock(self) -> dict | None:
        """Get the panel clock and web server versions from generalInfo.xml.

        The timestamp is the panel's local wall-clock time encoded as if it
        were UTC (seconds since the epoch), not a real UTC timestamp.
        """
        response = await self.get("info/generalInfo.xml")

        if response is None:
            return None

        try:
            timestamp = int((response.findtext("timestamp") or "").strip())
        except ValueError:
            timestamp = None

        return {
            "timestamp": timestamp,
            "web_server_firmware": (response.findtext("webServerFW") or "").strip() or None,
            "web_server_html": (response.findtext("webServerHTML") or "").strip() or None,
        }

    async def lares_status(self) -> dict | None:
        """Get panel status: indoor and outdoor temperature."""
        response = await self.get("state/laresStatus.xml")

        if response is None:
            return None

        return {
            "temperature_indoor": _parse_temperature(response.findtext("temperature/indoor")),
            "temperature_outdoor": _parse_temperature(response.findtext("temperature/outdoor")),
        }

    async def faults(self) -> dict | None:
        """Get fault flags, which faults the panel monitors, and voltages."""
        response = await self.get("faults/faults.xml")

        if response is None:
            return None

        enabled = {}
        active = {}
        for key, (path, enabled_tag) in FAULT_FIELDS.items():
            value = response.findtext(path)
            if value is None:
                continue
            enabled[key] = (response.findtext(f"enabled/{enabled_tag}") or "").strip() == "1"
            active[key] = value.strip() == "1"

        peripherals = response.findtext("busPeripherals")
        if peripherals is not None:
            enabled[FAULT_BUS_PERIPHERALS] = True
            active[FAULT_BUS_PERIPHERALS] = peripherals.strip() != "OK"

        return {
            "enabled": enabled,
            "active": active,
            "battery_voltage": _parse_voltage(response.findtext("battery/voltage")),
            "power_supply_voltage": _parse_voltage(response.findtext("powerSupply/voltage")),
        }

    async def activate_scenario(self, scenario: int, code: str) -> bool:
        """Activate the given scenarios, requires the alarm code"""
        params = {
            "macroId": scenario
        }

        return await self.send_command("setMacro", code, params)

    async def bypass_zone(self, zone: int, code: str, bypass: bool) -> bool:
        """Activate the given scenarios, requires the alarm code"""
        params = {
            "zoneId": zone + 1, #Lares uses index starting with 1
            "zoneValue": 1 if bypass else 0
        }

        return await self.send_command("setByPassZone", code, params)

    async def set_output(self, output: int, code: str, turn_on: bool) -> bool:
        """Switch the given output on or off, requires the alarm code"""
        params = {
            "outputId": output,  # Lares outputs are 0-indexed in setOutput
            "outputValue": OUTPUT_ON_VALUE if turn_on else OUTPUT_OFF_VALUE,
        }

        return await self.send_command("setOutput", code, params)

    async def set_partition(self, partition: int, code: str, arm: bool) -> bool:
        """Arm (with exit delay) or disarm a single partition, requires the alarm code"""
        params = {
            "partitionId": partition,  # 0-indexed, like partitionsStatus
            "partitionValue": PARTITION_ARM_VALUE if arm else PARTITION_DISARM_VALUE,
        }

        return await self.send_command("setArmPartition", code, params)

    async def get_descriptions(self, path: str, element: str) -> dict | None:
        """Get descriptions"""
        response = await self.get(path)

        if response is None:
            return None

        content = response.xpath(element)
        return [item.text for item in content]

    async def get_model(self) -> str:
        """Get model information"""
        if self._model is None:
            info = await self.info()
            if info["name"].endswith("128IP"):
                self._model = "128IP"
            elif info["name"].endswith("48IP"):
                self._model = "48IP"
            else:
                self._model = "16IP"

        return self._model

    async def send_command(self, command: str, code: str, params: dict[str, int]) -> bool:
        """Send Command"""
        urlparam = "".join(f'&{k}={v}' for k,v in params.items())
        path = f"cmd/cmdOk.xml?cmd={command}&pin={code}&redirectPage=/xml/cmd/cmdError.xml{urlparam}"

        _LOGGER.debug("Sending command %s", command)

        # No response (connection error) or an unexpected document counts as
        # a failed command instead of raising.
        response = await self.get(path)
        cmd = response.xpath("/cmd") if response is not None else []

        if not cmd or cmd[0].text != "cmdSent":
            _LOGGER.error("Command %s failed", command)
            return False

        return True

    async def get(self, path):
        """Generic send method."""
        url = f"{self._host}/xml/{path}"

        try:
            async with aiohttp.ClientSession(auth=self._auth) as session:
                async with session.get(url=url) as response:
                    xml = await response.read()
                    content = etree.fromstring(xml)
                    return content

        except aiohttp.ClientConnectorError as conn_err:
            _LOGGER.debug("Host %s: Connection error %s", self._host, str(conn_err))
        except:  # pylint: disable=bare-except
            _LOGGER.debug("Host %s: Unknown exception occurred", self._host)
        return None
