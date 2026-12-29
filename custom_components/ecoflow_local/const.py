"""Constants for EcoFlow Local integration."""

DOMAIN = "ecoflow_local"

CONF_PORT = "port"
CONF_ALLOWED_HOSTS = "allowed_hosts"
CONF_ALLOWED_SERIALS = "allowed_serials"
DEFAULT_PORT = 18883

SIGNAL_NEW_DEVICE = f"{DOMAIN}_new_device"
SIGNAL_DEVICE_UPDATE = f"{DOMAIN}_device_update"

TYPECODE_PREFIX: dict[str, str] = {
    "pdStatus": "pd",
    "mpptStatus": "mppt",
    "emsStatus": "ems",
    "bmsStatus": "bms",
    "invStatus": "inv",
    "bmsSlaveStatus": "bms_slave",
}

SCREEN_TIMEOUT_OPTIONS: dict[str, int] = {
    "Never": 0,
    "10 sec": 10,
    "30 sec": 30,
    "1 min": 60,
    "5 min": 300,
    "30 min": 1800,
}

TIMEOUT_MIN_OPTIONS: dict[str, int] = {
    "Never": 0,
    "30 min": 30,
    "1 hr": 60,
    "2 hr": 120,
    "4 hr": 240,
    "6 hr": 360,
    "12 hr": 720,
    "24 hr": 1440,
}

DC_CHARGE_CURRENT_OPTIONS: dict[str, int] = {
    "4A": 4000,
    "6A": 6000,
    "8A": 8000,
}

AC_FREQ_OPTIONS: dict[str, int] = {
    "50 Hz": 50,
    "60 Hz": 60,
}
