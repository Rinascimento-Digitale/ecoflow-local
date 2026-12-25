"""Base entity for EcoFlow Local."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_DEVICE_UPDATE
from .coordinator import EcoFlowDeviceState, EcoFlowLocalCoordinator


class EcoFlowLocalEntity(Entity):
    """Base entity linked to a locally connected EcoFlow device."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, coordinator: EcoFlowLocalCoordinator, sn: str, key: str) -> None:
        self._coordinator = coordinator
        self._sn = sn
        self._attr_unique_id = f"ef_{sn.lower()}_{key}"

    @property
    def _dev(self) -> EcoFlowDeviceState | None:
        return self._coordinator.devices.get(self._sn)

    @property
    def available(self) -> bool:
        dev = self._dev
        return bool(dev and dev.connected)

    @property
    def device_info(self) -> DeviceInfo:
        dev = self._dev
        model = dev.model if dev else "DELTA 2"
        info = DeviceInfo(
            identifiers={(DOMAIN, self._sn)},
            name=f"EcoFlow {model}",
            manufacturer="EcoFlow",
            model=model,
            serial_number=self._sn,
        )
        if dev and dev.sw_version:
            info["sw_version"] = dev.sw_version
        return info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_DEVICE_UPDATE}_{self._sn}",
                self._handle_update,
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
