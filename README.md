[![hacs][hacs-shield]][hacs-url]
[![GitHub Release][releases-shield]](releases)
[![License][license-shield]](LICENSE)

# Home Assistant Ksenia Lares integration

Ksenia Lares 48IP integration for home assistant. Compatible with BTicino alarm systems.

**This integration will set up the following platforms.**

Platform | Description
-- | --
`binary_sensor` | For each zone, defaults to movement sensor. Diagnostic problem sensors for each fault the panel monitors (battery, mains power, power supply, PSTN/GSM/Ethernet/bus, fuses, bus peripherals).
`sensor` | For each partition, showing the ARM status. Indoor/outdoor temperature when the panel reports them; diagnostic battery and power supply voltage (disabled by default, see [Panel diagnostics](#panel-diagnostics)); diagnostic panel clock drift (with web server versions).
`alarm_control_panel` | ARM and disarm based on partitions and scenarios
`switch` | Bypass zones; control outputs; arm/disarm a single partition (disabled by default). See [Zone bypass, outputs and partition control](#zone-bypass-outputs-and-partition-control).

## Requirements
This integration relies on the web interface to be activated, this is not always the case. Please contact your alarm intaller for more information on activation.

## Installation
### Installation via HACS

This integration is available in [HACS][hacs-url] (Home Assistant Community Store).

1. Open HACS
2. Search for and add "Ksenia Lares"
7. Restart Home Assistant
8. In the HA UI go to "Configuration" -> "Integrations" click "+" and search for "Ksenia Lares" or click the button below.

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ksenia_lares)

### Installation directly

1. Using the tool of choice open the directory (folder) for your HA configuration (where you find `configuration.yaml`).
2. If you do not have a `custom_components` directory (folder) there, you need to create it.
3. In the `custom_components` directory (folder) create a new folder called `ksenia_lares`.
4. Download _all_ the files from the `custom_components/ksenia_lares/` directory (folder) in this repository.
5. Place the files you downloaded in the new directory (folder) you created.
6. Restart Home Assistant
7. In the HA UI go to "Configuration" -> "Integrations" click "+" and search for "Ksenia Lares" or click the button below.

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ksenia_lares)

## Configuration
### Mapping Alarm
The KSENIA Lares alarm uses more complex scenarios then the default states of the home assistant alarm (away, night, home). A mapping is needed between the Home Assistant states and the KSENIA Lares scenarios (for activation) and zones/partitions (for state).

Go to [integration](https://my.home-assistant.io/redirect/integration/?domain=ksenia_lares) to setup the mapping. 

### Zone bypass, outputs and partition control
These switches send commands with the PIN stored in the integration options; Home Assistant does not ask for a code. Without a PIN the action fails with an error and no command is sent; when the panel rejects a command, the action also fails with an error.

1. Go to [integration](https://my.home-assistant.io/redirect/integration/?domain=ksenia_lares)
2. Click 'Configure'
3. Enter the PIN code to use. The saved PIN is kept when the field is left empty.

Switch | ON | OFF
-- | -- | --
Zone bypass | Bypass (exclude) the zone | Restore the zone
Partition arm | Arm the partition, with its exit delay | Disarm the partition

The partition switches are **disabled by default**. To use one, open the panel device under Settings -> Devices & services -> Ksenia Lares, select the partition switch (shown when disabled entities are included), open its settings and turn on *Enabled*. They act directly on a single partition and do not activate the scenarios mapped for the alarm control panel. A partition switch is OFF when disarmed and ON during exit delay, while armed, during pre-alarm or in alarm. If the panel reports a missing or unrecognised status, the switch is unavailable.

### Panel diagnostics
Temperatures, voltages, faults and the panel clock are read from the panel every 60 seconds, separately from zones and partitions, so a slow diagnostics page never delays alarm updates. Entities are only created for values and faults the panel reports when the integration is set up.

The battery and power supply voltage sensors are **disabled by default**. The panel reports raw values; the conversion to volts is an empirical factor calibrated on a BTicino BT-4200 16IP between 13.64 and 13.94 V, and not yet verified on Ksenia 48IP/128IP panels. To use them, go to Settings -> Devices & services -> Ksenia Lares, open the panel device, select the voltage entity under *Diagnostic* (shown when hidden/disabled entities are included), open its settings and turn on *Enabled*. Compare the value with a multimeter before relying on it.

[releases-shield]: https://img.shields.io/github/v/release/johnnybegood/ha-ksenia-lares
[license-shield]: https://img.shields.io/github/license/johnnybegood/ha-ksenia-lares
[hacs-shield]: https://img.shields.io/badge/hacs-default-orange.svg
[hacs-url]: https://hacs.xyz/


## HTTP and HTTPS connections

Enter only the panel hostname or IP address in **Host**, and its port in **Port**
(default: 4202). **Use HTTPS** is off by default; existing configurations continue
to use HTTP. Enabling HTTPS does not change the configured port.

For a reverse proxy using standard HTTPS, enter `lares.example.com` as Host,
`443` as Port, and enable **Use HTTPS**. Custom ports are supported. The proxy
must expose the panel at the host root; path prefixes are not supported. Do not
include a scheme, port, path or credentials in Host. Enter IPv6 addresses without
brackets. HTTPS certificate verification remains enabled, so the certificate must
be trusted by Home Assistant and valid for the configured host.
