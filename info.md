# Home Assistant Ksenia Lares integration
Ksenia Lares 48IP integration for home assistant. Compatible with BTicino alarm systems.

**This integration will set up the following platforms.**

Platform | Description
-- | --
`binary_sensor` | For each zone, defaults to movement sensor.
`sensor` | For each partition, showing the ARM status. 
`alarm_control_panel` | ARM and disarm based on partitions and scenarios
`switch` | Bypass zones; control outputs; arm/disarm a single partition (disabled by default)

## Requirements
This integration relies on the web interface to be activated, this is not always the case. Please contact your alarm intaller for more information on activation.

## Configuration
Follow configuration can optionally be done, after integration setup.

### Mapping Alarm
The KSENIA Lares alarm uses more complex scenarios then the default states of the home assistant alarm (away, night, home). A mapping is needed between the Home Assistant states and the KSENIA Lares scenarios (for activation) and zones/partitions (for state).

### Zone bypass, outputs and partition control
These switches send commands with the PIN stored in the integration options; Home Assistant does not ask for a code. Without a PIN the action fails with an error and no command is sent; when the panel rejects a command, the action also fails with an error.

1. Open the integration and click 'Configure'.
2. Enter the PIN code to use. The saved PIN is kept when the field is left empty.

Switch | ON | OFF
-- | -- | --
Zone bypass | Bypass (exclude) the zone | Restore the zone
Partition arm | Arm the partition, with its exit delay | Disarm the partition

The partition switches are **disabled by default**. To use one, open the panel device under Settings -> Devices & services -> Ksenia Lares, select the partition switch (shown when disabled entities are included), open its settings and turn on *Enabled*. They act directly on a single partition and do not activate the scenarios mapped for the alarm control panel. A partition switch is OFF when disarmed and ON during exit delay, while armed, during pre-alarm or in alarm. If the panel reports a missing or unrecognised status, the switch is unavailable.
