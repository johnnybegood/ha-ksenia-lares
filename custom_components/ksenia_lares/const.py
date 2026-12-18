"""Constants for the Ksenia Lares Alarm integration."""
from datetime import timedelta

DOMAIN = "ksenia_lares"
MANUFACTURER = "KSENIA"
DEFAULT_TIMEOUT = 10

DATA_ZONES = "ZONES"
DATA_PARTITIONS = "PARTITIONS"
DATA_OUTPUTS = "OUTPUTS"
DATA_STATUS = "STATUS"
DATA_FAULTS = "FAULTS"
DATA_CLOCK = "CLOCK"

# faults.xml: entity key -> (path of the fault flag, tag under <enabled>).
# A flag is "1" while the fault is active; the <enabled> tag says whether
# the panel monitors that fault at all.
FAULT_FIELDS = {
    "low_battery": ("battery/low", "lowBattery"),
    "bad_battery": ("battery/bad", "badBattery"),
    "no_power_supply": ("powerSupply/no", "noPowerSupply"),
    "ko_power_supply": ("powerSupply/ko", "koPowerSupply"),
    "low_power_supply": ("powerSupply/low", "lowPowerSupply"),
    "ko_gsm": ("gsm/networkKo", "koGsm"),
    "ko_pstn": ("pstn/networkKo", "koPstn"),
    "ko_eth": ("ethernet/networkKo", "koEth"),
    "ko_bus": ("bus/networkKo", "koBus"),
    "ko_fuses": ("fuses/ko", "koFuses"),
}
FAULT_BUS_PERIPHERALS = "bus_peripherals"

# Raw voltage readings in faults.xml divided by this give volts. Empirical:
# calibrated against keypad readings (13.64-13.94 V) on a BT-4200 16IP.
VOLTAGE_RAW_PER_VOLT = 4145.6

ZONE_STATUS_ALARM = "ALARM"
ZONE_STATUS_NORMAL = "NORMAL"
ZONE_STATUS_NOT_USED = "NOT_USED"

ZONE_BYPASS_OFF = "UN_BYPASS"
ZONE_BYPASS_ON = "BYPASS"

OUTPUT_STATUS_ON = "ON"
OUTPUT_STATUS_OFF = "OFF"
OUTPUT_TYPE_NOT_USED = "NOT_USED"
# Value sent to the panel to turn a (digital) output on. Analog outputs
# accept the full 0-255 range; we only do basic on/off control here.
OUTPUT_ON_VALUE = 255
OUTPUT_OFF_VALUE = 0

PARTITION_STATUS_DISARMED = "DISARMED"
PARTITION_STATUS_ARMED = "ARMED"
PARTITION_STATUS_ARMED_IMMEDIATE = "ARMED_IMMEDIATE"
PARTITION_STATUS_ARMING = "EXIT"
PARTITION_STATUS_PENDING = "PREALARM"
PARTITION_STATUS_ALARM = "ALARM"

# setArmPartition partitionValue (seen in captures of the panel's web UI).
PARTITION_ARM_VALUE = 1  # Arm with exit delay.
PARTITION_DISARM_VALUE = 3

CONF_PIN = "pin"
CONF_SCAN_INTERVAL = "scan_interval"
DEFAULT_SCAN_INTERVAL = 10
# Temperatures, voltages and faults are polled by their own coordinator.
DIAGNOSTICS_SCAN_INTERVAL = timedelta(seconds=60)

CONF_PARTITION_AWAY = "partition_away"
CONF_PARTITION_HOME = "partition_home"
CONF_PARTITION_NIGHT = "partition_night"

CONF_SCENARIO_AWAY = "scenario_away"
CONF_SCENARIO_HOME = "scenario_home"
CONF_SCENARIO_NIGHT = "scenario_night"
CONF_SCENARIO_DISARM = "scenario_disarm"

DATA_COORDINATOR = "coordinator"
DATA_DIAGNOSTICS_COORDINATOR = "diagnostics_coordinator"
DATA_UPDATE_LISTENER = "update_listener"
