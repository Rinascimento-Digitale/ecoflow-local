"""Coordinator managing local EcoFlow devices and the embedded MQTT TLS broker."""

from __future__ import annotations

import json
import logging
import random
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import DOMAIN, SIGNAL_DEVICE_UPDATE, SIGNAL_NEW_DEVICE, TYPECODE_PREFIX
from .mqtt_server import EcoFlowMqttServer, IPNetwork, ensure_self_signed_cert

_LOGGER = logging.getLogger(__name__)


def require_state_int(state: dict[str, Any], key: str) -> int:
    """Return an integer value reported by the device or raise HomeAssistantError."""
    val = state.get(key)
    if val is None:
        raise HomeAssistantError(
            f"Cannot apply setting because the device has not reported '{key}' yet"
        )
    return int(val)

_RE_POST = re.compile(r"^/sys/([^/]+)/([^/]+)/thing/property/post$")
_RE_REPLY = re.compile(r"^/sys/([^/]+)/([^/]+)/thing/property/(set_reply|get_reply)$")
_RE_OTA = re.compile(r"^/ota/module/inform/([^/]+)/([^/]+)$")


@dataclass
class EcoFlowDeviceState:
    """State for a single locally connected EcoFlow device."""

    product_type: str
    sn: str
    client_id: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    sw_version: str = ""
    connected: bool = True
    discovered: bool = False

    @property
    def model(self) -> str:
        if self.product_type == "80" or self.sn.startswith("R331"):
            return "DELTA 2"
        return f"EcoFlow ({self.product_type})"

    def first(self, keys: tuple[str, ...]) -> Any:
        for k in keys:
            if k in self.data and self.data[k] is not None:
                return self.data[k]
        return None


class EcoFlowLocalCoordinator:
    """Coordinates the local MQTT TLS server and device states."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        port: int,
        allowed_networks: tuple[IPNetwork, ...],
        allowed_serials: frozenset[str],
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.port = port
        self._allowed_networks = allowed_networks
        self._allowed_serials = allowed_serials
        self.devices: dict[str, EcoFlowDeviceState] = {}
        self._client_to_sns: dict[str, set[str]] = {}
        self._msg_id = random.randint(100000, 900000)
        self._server: EcoFlowMqttServer | None = None

    async def async_start(self) -> None:
        cert_dir = Path(self.hass.config.path(".storage", DOMAIN, "certs"))
        cert_path, key_path = await self.hass.async_add_executor_job(
            ensure_self_signed_cert, cert_dir
        )
        self._server = EcoFlowMqttServer(
            host="0.0.0.0",
            port=self.port,
            cert_path=cert_path,
            key_path=key_path,
            on_message=self._handle_message,
            on_connect=self._handle_connect,
            on_disconnect=self._handle_disconnect,
            allowed_networks=self._allowed_networks,
        )
        await self._server.start()

    async def async_stop(self) -> None:
        if self._server is not None:
            await self._server.stop()
            self._server = None

    def _handle_connect(self, client_id: str) -> None:
        sns = set(self._client_to_sns.get(client_id, ()))
        if client_id in self.devices:
            sns.add(client_id)
        for sn in sns:
            dev = self.devices.get(sn)
            if dev is not None:
                dev.connected = True
                async_dispatcher_send(self.hass, f"{SIGNAL_DEVICE_UPDATE}_{sn}")

    def _handle_disconnect(self, client_id: str) -> None:
        sns = set(self._client_to_sns.get(client_id, ()))
        if client_id in self.devices:
            sns.add(client_id)
        for sn in sns:
            dev = self.devices.get(sn)
            if dev is not None:
                dev.connected = False
                async_dispatcher_send(self.hass, f"{SIGNAL_DEVICE_UPDATE}_{sn}")

    def _bind_client(self, dev: EcoFlowDeviceState, client_id: str) -> None:
        if not client_id:
            return
        if dev.client_id and dev.client_id != client_id:
            old_set = self._client_to_sns.get(dev.client_id)
            if old_set is not None:
                old_set.discard(dev.sn)
        dev.client_id = client_id
        self._client_to_sns.setdefault(client_id, set()).add(dev.sn)

    def _handle_message(self, client_id: str, topic: str, payload_bytes: bytes) -> None:
        try:
            payload = json.loads(payload_bytes.decode("utf-8", errors="replace"))
        except Exception:
            return

        if not isinstance(payload, dict):
            return

        m_ota = _RE_OTA.match(topic)
        if m_ota:
            ptype, sn = m_ota.groups()
            if not self._is_serial_allowed(sn):
                _LOGGER.warning("Ignoring OTA message for unconfigured EcoFlow serial %s", sn)
                return
            dev = self._ensure_device(ptype, sn)
            self._bind_client(dev, client_id)
            mods = payload.get("params")
            if isinstance(mods, list):
                for mod in mods:
                    if isinstance(mod, dict) and mod.get("moduleAddr") == 2 and mod.get("moduleVersion"):
                        dev.sw_version = str(mod["moduleVersion"])
            return

        m_reply = _RE_REPLY.match(topic)
        if m_reply:
            if not self._is_serial_allowed(m_reply.group(2)):
                return
            _LOGGER.debug("EcoFlow %s for %s: %s", m_reply.group(3), m_reply.group(2), payload)
            return

        m_post = _RE_POST.match(topic)
        if not m_post:
            return
        ptype, sn = m_post.groups()
        if not self._is_serial_allowed(sn):
            _LOGGER.warning("Ignoring telemetry for unconfigured EcoFlow serial %s", sn)
            return
        params = payload.get("params")
        if not isinstance(params, dict):
            return

        dev = self._ensure_device(ptype, sn)
        self._bind_client(dev, client_id)
        dev.connected = True
        tc = payload.get("typeCode")
        type_code = str(tc) if tc is not None else ""
        prefix = TYPECODE_PREFIX.get(type_code, type_code)
        for k, v in params.items():
            dev.data[f"{prefix}.{k}"] = v

        if not dev.discovered:
            dev.discovered = True
            async_dispatcher_send(self.hass, f"{SIGNAL_NEW_DEVICE}_{self.entry_id}", sn)
        async_dispatcher_send(self.hass, f"{SIGNAL_DEVICE_UPDATE}_{sn}")

    def _is_serial_allowed(self, sn: str) -> bool:
        return sn.upper() in self._allowed_serials

    def _ensure_device(self, product_type: str, sn: str) -> EcoFlowDeviceState:
        dev = self.devices.get(sn)
        if dev is None:
            dev = EcoFlowDeviceState(product_type=product_type, sn=sn, connected=True)
            self.devices[sn] = dev
        return dev

    async def async_send_command(self, sn: str, command: dict[str, Any]) -> bool:
        dev = self.devices.get(sn)
        if dev is None or self._server is None:
            return False
        self._msg_id += 1
        full_cmd = {
            "id": self._msg_id,
            "version": "1.0",
            "from": "Android",
            **command,
        }
        topic = f"/sys/{dev.product_type}/{dev.sn}/thing/property/set"
        raw = json.dumps(full_cmd, separators=(",", ":")).encode("utf-8")
        target_cid = dev.client_id or dev.sn
        _LOGGER.debug("Sending SET to %s (client_id=%s): %s", topic, target_cid, raw.decode("utf-8"))
        return await self._server.publish(target_cid, topic, raw, qos=1)
