import json
import logging
import os
import random
import re
import signal
import sys
import threading
import time
from typing import Any, Callable

import paho.mqtt.client as mqtt

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("ecoflow-local")

EF_MQTT_HOST = os.getenv("EF_MQTT_HOST", "ecoflow-broker")
EF_MQTT_PORT = int(os.getenv("EF_MQTT_PORT", "1884"))

HA_MQTT_HOST = os.getenv("HA_MQTT_HOST", "127.0.0.1")
HA_MQTT_PORT = int(os.getenv("HA_MQTT_PORT", "1883"))
HA_MQTT_USER = os.getenv("HA_MQTT_USER", "")
HA_MQTT_PASS = os.getenv("HA_MQTT_PASS", "")
HA_DISCOVERY_PREFIX = os.getenv("HA_DISCOVERY_PREFIX", "homeassistant")
BASE_TOPIC = os.getenv("BASE_TOPIC", "ecoflow_local")
OFFLINE_TIMEOUT_SEC = int(os.getenv("OFFLINE_TIMEOUT_SEC", "180"))

TYPECODE_PREFIX = {
    "pdStatus": "pd",
    "mpptStatus": "mppt",
    "emsStatus": "ems",
    "bmsStatus": "bms",
    "invStatus": "inv",
    "bmsSlaveStatus": "bms_slave",
}

SCREEN_TIMEOUT_OPTIONS = {
    "Never": 0,
    "10 sec": 10,
    "30 sec": 30,
    "1 min": 60,
    "5 min": 300,
    "30 min": 1800,
}

TIMEOUT_MIN_OPTIONS = {
    "Never": 0,
    "30 min": 30,
    "1 hr": 60,
    "2 hr": 120,
    "4 hr": 240,
    "6 hr": 360,
    "12 hr": 720,
    "24 hr": 1440,
}

DC_CHARGE_CURRENT_OPTIONS = {
    "4A": 4000,
    "6A": 6000,
    "8A": 8000,
}


def inv_dict(d: dict[str, int]) -> dict[int, str]:
    return {v: k for k, v in d.items()}


SCREEN_TIMEOUT_REV = inv_dict(SCREEN_TIMEOUT_OPTIONS)
TIMEOUT_MIN_REV = inv_dict(TIMEOUT_MIN_OPTIONS)
DC_CHARGE_CURRENT_REV = inv_dict(DC_CHARGE_CURRENT_OPTIONS)


def scale(factor: float, digits: int = 2) -> Callable[[Any], Any]:
    def _fn(v: Any) -> Any:
        if v is None:
            return None
        return round(float(v) * factor, digits)
    return _fn


def remain_minutes(v: Any) -> Any:
    if v is None:
        return None
    iv = int(v)
    if iv < 0 or iv >= 5999:
        return 0
    return iv


# Entity definitions for EcoFlow DELTA 2 (product type 80, R331*)
# Each sensor: (id, name, state_keys_fallback_list, extra_discovery_dict, transform)
SENSORS: list[tuple[str, str, list[str], dict[str, Any], Callable[[Any], Any] | None]] = [
    ("soc", "Battery Level", ["ems.lcdShowSoc", "pd.soc", "bms.soc"], {"device_class": "battery", "unit_of_measurement": "%", "state_class": "measurement"}, None),
    ("main_soc", "Main Battery Level", ["bms.soc"], {"device_class": "battery", "unit_of_measurement": "%", "state_class": "measurement"}, None),
    ("soh", "Battery Health", ["bms.soh"], {"unit_of_measurement": "%", "state_class": "measurement", "entity_category": "diagnostic"}, None),
    ("cycles", "Battery Cycles", ["bms.cycles"], {"state_class": "total_increasing", "entity_category": "diagnostic", "icon": "mdi:battery-sync"}, None),
    ("watts_in", "Total In Power", ["pd.wattsInSum"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("watts_out", "Total Out Power", ["pd.wattsOutSum"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("ac_in_watts", "AC In Power", ["inv.inputWatts", "pd.inputWatts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("ac_out_watts", "AC Out Power", ["inv.outputWatts", "pd.outputWatts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("ac_in_vol", "AC In Voltage", ["inv.acInVol"], {"device_class": "voltage", "unit_of_measurement": "V", "state_class": "measurement"}, scale(0.001, 1)),
    ("ac_out_vol", "AC Out Voltage", ["inv.invOutVol"], {"device_class": "voltage", "unit_of_measurement": "V", "state_class": "measurement"}, scale(0.001, 1)),
    ("solar_in_watts", "Solar In Power", ["mppt.inWatts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("solar_in_vol", "Solar In Voltage", ["mppt.inVol"], {"device_class": "voltage", "unit_of_measurement": "V", "state_class": "measurement"}, scale(0.001, 2)),
    ("solar_in_amp", "Solar In Current", ["mppt.inAmp"], {"device_class": "current", "unit_of_measurement": "A", "state_class": "measurement"}, scale(0.001, 2)),
    ("dc_out_watts", "DC 12V Out Power", ["mppt.outWatts", "pd.carWatts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("typec1_watts", "Type-C 1 Out Power", ["pd.typec1Watts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("typec2_watts", "Type-C 2 Out Power", ["pd.typec2Watts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("usb1_watts", "USB 1 Out Power", ["pd.usb1Watts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("usb2_watts", "USB 2 Out Power", ["pd.usb2Watts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("qc_usb1_watts", "USB QC 1 Out Power", ["pd.qcUsb1Watts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("qc_usb2_watts", "USB QC 2 Out Power", ["pd.qcUsb2Watts"], {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"}, None),
    ("chg_remain_time", "Charge Remaining Time", ["ems.chgRemainTime"], {"device_class": "duration", "unit_of_measurement": "min", "state_class": "measurement"}, remain_minutes),
    ("dsg_remain_time", "Discharge Remaining Time", ["ems.dsgRemainTime"], {"device_class": "duration", "unit_of_measurement": "min", "state_class": "measurement"}, remain_minutes),
    ("battery_temp", "Battery Temperature", ["bms.temp", "bms.minCellTemp"], {"device_class": "temperature", "unit_of_measurement": "°C", "state_class": "measurement"}, None),
    ("inv_out_temp", "Inverter Temperature", ["inv.outTemp"], {"device_class": "temperature", "unit_of_measurement": "°C", "state_class": "measurement", "entity_category": "diagnostic"}, None),
    ("battery_vol", "Battery Voltage", ["bms.vol"], {"device_class": "voltage", "unit_of_measurement": "V", "state_class": "measurement", "entity_category": "diagnostic"}, scale(0.001, 2)),
    ("min_cell_vol", "Min Cell Voltage", ["bms.minCellVol"], {"device_class": "voltage", "unit_of_measurement": "V", "state_class": "measurement", "entity_category": "diagnostic"}, scale(0.001, 3)),
    ("max_cell_vol", "Max Cell Voltage", ["bms.maxCellVol"], {"device_class": "voltage", "unit_of_measurement": "V", "state_class": "measurement", "entity_category": "diagnostic"}, scale(0.001, 3)),
    ("remain_cap", "Remaining Capacity", ["bms.remainCap"], {"unit_of_measurement": "mAh", "state_class": "measurement", "entity_category": "diagnostic"}, None),
    ("full_cap", "Full Capacity", ["bms.fullCap"], {"unit_of_measurement": "mAh", "state_class": "measurement", "entity_category": "diagnostic"}, None),
]

# Switches: (id, name, state_keys, inverted, extra_discovery, cmd_builder(val_0_or_1, state))
SWITCHES: list[tuple[str, str, list[str], bool, dict[str, Any], Callable[[int, dict[str, Any]], dict[str, Any]]]] = [
    (
        "ac_enabled", "AC Output", ["mppt.cfgAcEnabled", "pd.acEnabled"], False,
        {"icon": "mdi:power-socket-eu"},
        lambda v, st: {"moduleType": 5, "operateType": "acOutCfg", "params": {"enabled": v, "out_voltage": -1, "out_freq": 255, "xboost": 255}},
    ),
    (
        "xboost_enabled", "X-Boost", ["mppt.cfgAcXboost"], False,
        {"icon": "mdi:flash", "entity_category": "config"},
        lambda v, st: {"moduleType": 5, "operateType": "acOutCfg", "params": {"enabled": 255, "out_voltage": -1, "out_freq": 255, "xboost": v}},
    ),
    (
        "usb_enabled", "USB Output", ["pd.dcOutState"], False,
        {"icon": "mdi:usb-port"},
        lambda v, st: {"moduleType": 1, "operateType": "dcOutCfg", "params": {"enabled": v}},
    ),
    (
        "dc_enabled", "DC 12V Output", ["pd.carState", "mppt.carState"], False,
        {"icon": "mdi:car-battery"},
        lambda v, st: {"moduleType": 5, "operateType": "mpptCar", "params": {"enabled": v}},
    ),
    (
        "beeper", "Beeper", ["mppt.beepState", "pd.beepMode"], True,
        {"icon": "mdi:volume-high", "entity_category": "config"},
        # quietMode enabled=1 means muted (beeper OFF), enabled=0 means beeper ON
        lambda v, st: {"moduleType": 5, "operateType": "quietMode", "params": {"enabled": 0 if v else 1}},
    ),
    (
        "ac_always_on", "AC Always On", ["pd.acAutoOutConfig"], False,
        {"icon": "mdi:power-cycle", "entity_category": "config"},
        lambda v, st: {"moduleType": 1, "operateType": "acAutoOutConfig", "params": {"acAutoOutConfig": v, "minAcOutSoc": int(st.get("ems.minDsgSoc", 5)) + 5}},
    ),
    (
        "pv_prio", "Solar Priority", ["pd.pvChgPrioSet"], False,
        {"icon": "mdi:solar-power", "entity_category": "config"},
        lambda v, st: {"moduleType": 1, "operateType": "pvChangePrio", "params": {"pvChangeSet": v}},
    ),
    (
        "backup_reserve_enabled", "Backup Reserve", ["pd.watchIsConfig"], False,
        {"icon": "mdi:battery-lock", "entity_category": "config"},
        lambda v, st: {"moduleType": 1, "operateType": "watthConfig", "params": {"isConfig": v, "bpPowerSoc": int(st.get("pd.bpPowerSoc", 50)) if v else 0, "minChgSoc": 0, "minDsgSoc": 0}},
    ),
]

# Numbers: (id, name, state_keys, min_v, max_v, step, unit, extra_discovery, cmd_builder(int_val, state))
NUMBERS: list[tuple[str, str, list[str], int, int, int, str, dict[str, Any], Callable[[int, dict[str, Any]], dict[str, Any]]]] = [
    (
        "ac_chg_watts", "AC Charging Power", ["mppt.cfgChgWatts"], 200, 1200, 50, "W",
        {"icon": "mdi:lightning-bolt", "entity_category": "config", "mode": "slider"},
        lambda v, st: {"moduleType": 5, "operateType": "acChgCfg", "params": {"chgWatts": int(v), "chgPauseFlag": 255}},
    ),
    (
        "max_chg_soc", "Max Charge Level", ["ems.maxChargeSoc"], 50, 100, 1, "%",
        {"icon": "mdi:battery-charging-100", "entity_category": "config", "mode": "slider"},
        lambda v, st: {"moduleType": 2, "operateType": "upsConfig", "params": {"maxChgSoc": int(v)}},
    ),
    (
        "min_dsg_soc", "Min Discharge Level", ["ems.minDsgSoc"], 0, 30, 1, "%",
        {"icon": "mdi:battery-low", "entity_category": "config", "mode": "slider"},
        lambda v, st: {"moduleType": 2, "operateType": "dsgCfg", "params": {"minDsgSoc": int(v)}},
    ),
    (
        "backup_reserve_soc", "Backup Reserve Level", ["pd.bpPowerSoc"], 5, 100, 1, "%",
        {"icon": "mdi:battery-lock-open", "entity_category": "config", "mode": "slider"},
        lambda v, st: {"moduleType": 1, "operateType": "watthConfig", "params": {"isConfig": 1, "bpPowerSoc": int(v), "minDsgSoc": 0, "minChgSoc": 0}},
    ),
]

# Selects: (id, name, state_keys, options_map, rev_map, extra_discovery, cmd_builder(int_val, state))
SELECTS: list[tuple[str, str, list[str], dict[str, int], dict[int, str], dict[str, Any], Callable[[int, dict[str, Any]], dict[str, Any]]]] = [
    (
        "dc_chg_current", "DC Charge Current", ["mppt.dcChgCurrent"], DC_CHARGE_CURRENT_OPTIONS, DC_CHARGE_CURRENT_REV,
        {"icon": "mdi:current-dc", "entity_category": "config"},
        lambda v, st: {"moduleType": 5, "operateType": "dcChgCfg", "params": {"dcChgCfg": int(v)}},
    ),
    (
        "screen_timeout", "Screen Timeout", ["pd.lcdOffSec"], SCREEN_TIMEOUT_OPTIONS, SCREEN_TIMEOUT_REV,
        {"icon": "mdi:monitor-off", "entity_category": "config"},
        lambda v, st: {"moduleType": 1, "operateType": "lcdCfg", "params": {"brighLevel": 255, "delayOff": int(v)}},
    ),
    (
        "unit_timeout", "Unit Timeout", ["pd.standbyMin"], TIMEOUT_MIN_OPTIONS, TIMEOUT_MIN_REV,
        {"icon": "mdi:timer-off-outline", "entity_category": "config"},
        lambda v, st: {"moduleType": 1, "operateType": "standbyTime", "params": {"standbyMin": int(v)}},
    ),
    (
        "ac_timeout", "AC Timeout", ["mppt.acStandbyMins"], TIMEOUT_MIN_OPTIONS, TIMEOUT_MIN_REV,
        {"icon": "mdi:timer-off-outline", "entity_category": "config"},
        lambda v, st: {"moduleType": 5, "operateType": "standbyTime", "params": {"standbyMins": int(v)}},
    ),
    (
        "dc_timeout", "DC Timeout", ["mppt.carStandbyMin"], TIMEOUT_MIN_OPTIONS, TIMEOUT_MIN_REV,
        {"icon": "mdi:timer-off-outline", "entity_category": "config"},
        lambda v, st: {"moduleType": 5, "operateType": "carStandby", "params": {"standbyMins": int(v)}},
    ),
]


class DeviceState:
    def __init__(self, product_type: str, sn: str):
        self.product_type = product_type
        self.sn = sn
        self.sn_low = sn.lower()
        self.data: dict[str, Any] = {}
        self.published: dict[str, Any] = {}
        self.last_seen = 0.0
        self.online = False
        self.discovered = False
        self.sw_version = ""


class EcoFlowBridge:
    def __init__(self) -> None:
        self.devices: dict[str, DeviceState] = {}
        self.lock = threading.Lock()
        self.msg_id = random.randint(100000, 900000)
        self.stop_event = threading.Event()

        self.ef_client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="ecoflow-local-bridge-ef",
            protocol=mqtt.MQTTv5,
        )
        self.ef_client.on_connect = self._on_ef_connect
        self.ef_client.on_message = self._on_ef_message

        self.ha_client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="ecoflow-local-bridge-ha",
            protocol=mqtt.MQTTv5,
        )
        if HA_MQTT_USER:
            self.ha_client.username_pw_set(HA_MQTT_USER, HA_MQTT_PASS)
        self.ha_client.on_connect = self._on_ha_connect
        self.ha_client.on_message = self._on_ha_message

        self.switch_map = {s[0]: s for s in SWITCHES}
        self.number_map = {n[0]: n for n in NUMBERS}
        self.select_map = {s[0]: s for s in SELECTS}

    def _next_id(self) -> int:
        self.msg_id += 1
        return self.msg_id

    def _device_info(self, dev: DeviceState) -> dict[str, Any]:
        model = "DELTA 2" if dev.product_type == "80" or dev.sn.startswith("R331") else f"EcoFlow ({dev.product_type})"
        info: dict[str, Any] = {
            "identifiers": [f"ecoflow_local_{dev.sn}"],
            "name": f"EcoFlow {model}",
            "manufacturer": "EcoFlow",
            "model": model,
            "serial_number": dev.sn,
        }
        if dev.sw_version:
            info["sw_version"] = dev.sw_version
        return info

    def _on_ef_connect(self, client, userdata, flags, rc, properties=None):
        log.info("Connected to EcoFlow local broker (%s:%d), rc=%s", EF_MQTT_HOST, EF_MQTT_PORT, rc)
        client.subscribe("/sys/+/+/thing/property/post")
        client.subscribe("/sys/+/+/thing/property/set_reply")
        client.subscribe("/sys/+/+/thing/property/get_reply")
        client.subscribe("/ota/module/inform/+/+")

    def _on_ha_connect(self, client, userdata, flags, rc, properties=None):
        log.info("Connected to Home Assistant Mosquitto (%s:%d), rc=%s", HA_MQTT_HOST, HA_MQTT_PORT, rc)
        client.subscribe(f"{BASE_TOPIC}/+/set/+")
        client.subscribe(f"{BASE_TOPIC}/+/raw_cmd")
        with self.lock:
            for dev in self.devices.values():
                self._publish_discovery(dev)
                if dev.online:
                    self._pub_ha(f"{BASE_TOPIC}/{dev.sn}/availability", "online", retain=True)
                    self._publish_all_states(dev, force=True)

    def _pub_ha(self, topic: str, payload: Any, retain: bool = False) -> None:
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload, separators=(",", ":"))
        else:
            payload = str(payload)
        self.ha_client.publish(topic, payload, qos=0, retain=retain)

    def _publish_discovery(self, dev: DeviceState) -> None:
        dinfo = self._device_info(dev)
        avail = f"{BASE_TOPIC}/{dev.sn}/availability"

        for eid, name, _keys, extra, _tf in SENSORS:
            cfg = {
                "name": name,
                "unique_id": f"ef_{dev.sn_low}_{eid}",
                "state_topic": f"{BASE_TOPIC}/{dev.sn}/state/{eid}",
                "availability_topic": avail,
                "device": dinfo,
                **extra,
            }
            self._pub_ha(f"{HA_DISCOVERY_PREFIX}/sensor/ef_{dev.sn_low}/{eid}/config", cfg, retain=True)

        for eid, name, _keys, _inv, extra, _cmd in SWITCHES:
            cfg = {
                "name": name,
                "unique_id": f"ef_{dev.sn_low}_{eid}",
                "state_topic": f"{BASE_TOPIC}/{dev.sn}/state/{eid}",
                "command_topic": f"{BASE_TOPIC}/{dev.sn}/set/{eid}",
                "payload_on": "ON",
                "payload_off": "OFF",
                "availability_topic": avail,
                "device": dinfo,
                **extra,
            }
            self._pub_ha(f"{HA_DISCOVERY_PREFIX}/switch/ef_{dev.sn_low}/{eid}/config", cfg, retain=True)

        for eid, name, _keys, min_v, max_v, step, unit, extra, _cmd in NUMBERS:
            cfg = {
                "name": name,
                "unique_id": f"ef_{dev.sn_low}_{eid}",
                "state_topic": f"{BASE_TOPIC}/{dev.sn}/state/{eid}",
                "command_topic": f"{BASE_TOPIC}/{dev.sn}/set/{eid}",
                "min": min_v,
                "max": max_v,
                "step": step,
                "unit_of_measurement": unit,
                "availability_topic": avail,
                "device": dinfo,
                **extra,
            }
            self._pub_ha(f"{HA_DISCOVERY_PREFIX}/number/ef_{dev.sn_low}/{eid}/config", cfg, retain=True)

        for eid, name, _keys, opts, _rev, extra, _cmd in SELECTS:
            cfg = {
                "name": name,
                "unique_id": f"ef_{dev.sn_low}_{eid}",
                "state_topic": f"{BASE_TOPIC}/{dev.sn}/state/{eid}",
                "command_topic": f"{BASE_TOPIC}/{dev.sn}/set/{eid}",
                "options": list(opts.keys()),
                "availability_topic": avail,
                "device": dinfo,
                **extra,
            }
            self._pub_ha(f"{HA_DISCOVERY_PREFIX}/select/ef_{dev.sn_low}/{eid}/config", cfg, retain=True)

        dev.discovered = True
        log.info("Published Home Assistant MQTT Discovery for %s (type %s)", dev.sn, dev.product_type)

    def _first_val(self, data: dict[str, Any], keys: list[str]) -> Any:
        for k in keys:
            if k in data and data[k] is not None:
                return data[k]
        return None

    def _publish_all_states(self, dev: DeviceState, force: bool = False) -> None:
        def emit(eid: str, val: Any) -> None:
            if val is None:
                return
            if force or dev.published.get(eid) != val:
                dev.published[eid] = val
                self._pub_ha(f"{BASE_TOPIC}/{dev.sn}/state/{eid}", val, retain=True)

        for eid, _name, keys, _extra, tf in SENSORS:
            v = self._first_val(dev.data, keys)
            if v is not None and tf is not None:
                v = tf(v)
            emit(eid, v)

        for eid, _name, keys, inverted, _extra, _cmd in SWITCHES:
            v = self._first_val(dev.data, keys)
            if v is not None:
                is_on = (int(v) == 0) if inverted else (int(v) != 0)
                emit(eid, "ON" if is_on else "OFF")

        for eid, _name, keys, *_rest in NUMBERS:
            v = self._first_val(dev.data, keys)
            if v is not None:
                emit(eid, int(round(float(v))))

        for eid, _name, keys, _opts, rev_map, _extra, _cmd in SELECTS:
            v = self._first_val(dev.data, keys)
            if v is not None:
                label = rev_map.get(int(v))
                if label is not None:
                    emit(eid, label)

    def _get_or_create_dev(self, product_type: str, sn: str) -> DeviceState:
        dev = self.devices.get(sn)
        if dev is None:
            dev = DeviceState(product_type, sn)
            self.devices[sn] = dev
        return dev

    def _on_ef_message(self, client, userdata, msg):
        topic = msg.topic
        try:
            payload = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except Exception:
            log.debug("Non-JSON message on %s (%d bytes)", topic, len(msg.payload))
            return

        m_ota = re.match(r"^/ota/module/inform/([^/]+)/([^/]+)$", topic)
        if m_ota:
            ptype, sn = m_ota.groups()
            mods = payload.get("params")
            if isinstance(mods, list):
                with self.lock:
                    dev = self._get_or_create_dev(ptype, sn)
                    for mod in mods:
                        if isinstance(mod, dict) and mod.get("moduleAddr") == 2 and mod.get("moduleVersion"):
                            new_ver = str(mod["moduleVersion"])
                            if dev.sw_version != new_ver:
                                dev.sw_version = new_ver
                                if dev.discovered:
                                    self._publish_discovery(dev)
            return

        m_reply = re.match(r"^/sys/([^/]+)/([^/]+)/thing/property/(set_reply|get_reply)$", topic)
        if m_reply:
            log.info("EcoFlow %s on %s: %s", m_reply.group(3), m_reply.group(2), json.dumps(payload)[:300])
            return

        m_post = re.match(r"^/sys/([^/]+)/([^/]+)/thing/property/post$", topic)
        if not m_post:
            return
        ptype, sn = m_post.groups()
        type_code = payload.get("typeCode", "")
        params = payload.get("params")
        if not isinstance(params, dict):
            return
        prefix = TYPECODE_PREFIX.get(type_code, type_code)

        with self.lock:
            dev = self._get_or_create_dev(ptype, sn)
            dev.last_seen = time.time()
            was_online = dev.online
            dev.online = True
            for k, v in params.items():
                dev.data[f"{prefix}.{k}"] = v
            if not dev.discovered:
                self._publish_discovery(dev)
            if not was_online:
                self._pub_ha(f"{BASE_TOPIC}/{dev.sn}/availability", "online", retain=True)
            self._publish_all_states(dev)

    def _send_ef_set(self, dev: DeviceState, command: dict[str, Any]) -> None:
        full_cmd = {
            "id": self._next_id(),
            "version": "1.0",
            "from": "Android",
            **command,
        }
        topic = f"/sys/{dev.product_type}/{dev.sn}/thing/property/set"
        raw = json.dumps(full_cmd, separators=(",", ":"))
        log.info("Sending SET to %s: %s", topic, raw)
        self.ef_client.publish(topic, raw, qos=1)

    def _on_ha_message(self, client, userdata, msg):
        topic = msg.topic
        raw = msg.payload.decode("utf-8", errors="replace").strip()

        m_raw = re.match(rf"^{re.escape(BASE_TOPIC)}/([^/]+)/raw_cmd$", topic)
        if m_raw:
            sn = m_raw.group(1)
            with self.lock:
                dev = self.devices.get(sn)
            if not dev:
                log.warning("Unknown device %s for raw_cmd", sn)
                return
            try:
                cmd = json.loads(raw)
                self._send_ef_set(dev, cmd)
            except Exception as e:
                log.error("Invalid raw_cmd JSON: %s", e)
            return

        m_set = re.match(rf"^{re.escape(BASE_TOPIC)}/([^/]+)/set/([^/]+)$", topic)
        if not m_set:
            return
        sn, eid = m_set.groups()
        with self.lock:
            dev = self.devices.get(sn)
            state_copy = dict(dev.data) if dev else {}
        if not dev:
            log.warning("Unknown device %s for command %s=%s", sn, eid, raw)
            return

        try:
            if eid in self.switch_map:
                _eid, _name, _keys, _inv, _extra, builder = self.switch_map[eid]
                val = 1 if raw.upper() in ("ON", "1", "TRUE") else 0
                self._send_ef_set(dev, builder(val, state_copy))
            elif eid in self.number_map:
                _eid, _name, _keys, min_v, max_v, *_rest = self.number_map[eid]
                builder = _rest[-1]
                val = max(min_v, min(max_v, int(round(float(raw)))))
                self._send_ef_set(dev, builder(val, state_copy))
            elif eid in self.select_map:
                _eid, _name, _keys, opts, _rev, _extra, builder = self.select_map[eid]
                if raw not in opts:
                    log.warning("Invalid option %r for %s", raw, eid)
                    return
                self._send_ef_set(dev, builder(opts[raw], state_copy))
        except Exception as e:
            log.exception("Failed handling command %s=%s: %s", eid, raw, e)

    def _watchdog(self) -> None:
        while not self.stop_event.wait(15):
            now = time.time()
            with self.lock:
                for dev in self.devices.values():
                    if dev.online and (now - dev.last_seen) > OFFLINE_TIMEOUT_SEC:
                        dev.online = False
                        log.warning("Device %s timed out (>%ds), marking offline", dev.sn, OFFLINE_TIMEOUT_SEC)
                        self._pub_ha(f"{BASE_TOPIC}/{dev.sn}/availability", "offline", retain=True)

    def run(self) -> None:
        self.ef_client.connect_async(EF_MQTT_HOST, EF_MQTT_PORT, keepalive=60)
        self.ha_client.connect_async(HA_MQTT_HOST, HA_MQTT_PORT, keepalive=60)
        self.ef_client.loop_start()
        self.ha_client.loop_start()

        wd = threading.Thread(target=self._watchdog, daemon=True)
        wd.start()

        def _stop(*_args):
            self.stop_event.set()

        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)

        while not self.stop_event.is_set():
            self.stop_event.wait(1)

        with self.lock:
            for dev in self.devices.values():
                self._pub_ha(f"{BASE_TOPIC}/{dev.sn}/availability", "offline", retain=True)
        time.sleep(0.3)
        self.ef_client.loop_stop()
        self.ha_client.loop_stop()


if __name__ == "__main__":
    EcoFlowBridge().run()
