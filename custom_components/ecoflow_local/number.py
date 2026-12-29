"""Number platform for EcoFlow Local."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_NEW_DEVICE
from .coordinator import EcoFlowLocalCoordinator, require_state_int
from .entity import EcoFlowLocalEntity


@dataclass(frozen=True, kw_only=True)
class EcoFlowNumberDescription(NumberEntityDescription):
    """Describes an EcoFlow Local number entity."""

    data_keys: tuple[str, ...]
    cmd_builder: Callable[[int, dict[str, Any]], dict[str, Any]]


NUMBERS: tuple[EcoFlowNumberDescription, ...] = (
    EcoFlowNumberDescription(
        key="ac_chg_watts", name="AC Charging Power", data_keys=("mppt.cfgChgWatts",),
        native_min_value=200, native_max_value=1200, native_step=50,
        native_unit_of_measurement=UnitOfPower.WATT, mode=NumberMode.SLIDER,
        icon="mdi:lightning-bolt", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 5, "operateType": "acChgCfg", "params": {"chgWatts": v, "chgPauseFlag": 255}},
    ),
    EcoFlowNumberDescription(
        key="max_chg_soc", name="Max Charge Level", data_keys=("ems.maxChargeSoc",),
        native_min_value=50, native_max_value=100, native_step=1,
        native_unit_of_measurement=PERCENTAGE, mode=NumberMode.SLIDER,
        icon="mdi:battery-charging-100", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 2, "operateType": "upsConfig", "params": {"maxChgSoc": v}},
    ),
    EcoFlowNumberDescription(
        key="min_dsg_soc", name="Min Discharge Level", data_keys=("ems.minDsgSoc",),
        native_min_value=0, native_max_value=30, native_step=1,
        native_unit_of_measurement=PERCENTAGE, mode=NumberMode.SLIDER,
        icon="mdi:battery-low", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 2, "operateType": "dsgCfg", "params": {"minDsgSoc": v}},
    ),
    EcoFlowNumberDescription(
        key="backup_reserve_soc", name="Backup Reserve Level", data_keys=("pd.bpPowerSoc",),
        native_min_value=5, native_max_value=100, native_step=1,
        native_unit_of_measurement=PERCENTAGE, mode=NumberMode.SLIDER,
        icon="mdi:battery-lock-open", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 1, "operateType": "watthConfig", "params": {"isConfig": 1, "bpPowerSoc": v, "minDsgSoc": 0, "minChgSoc": 0}},
    ),
    EcoFlowNumberDescription(
        key="screen_brightness", name="Screen Brightness", data_keys=("pd.brightLevel",),
        native_min_value=0, native_max_value=3, native_step=1,
        mode=NumberMode.SLIDER, icon="mdi:brightness-6", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 1, "operateType": "lcdCfg", "params": {"brighLevel": v, "delayOff": require_state_int(st, "pd.lcdOffSec")}},
    ),
)


class EcoFlowLocalNumber(EcoFlowLocalEntity, NumberEntity):
    """Number entity for an EcoFlow Local device."""

    entity_description: EcoFlowNumberDescription

    def __init__(
        self,
        coordinator: EcoFlowLocalCoordinator,
        sn: str,
        description: EcoFlowNumberDescription,
    ) -> None:
        super().__init__(coordinator, sn, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        dev = self._dev
        if dev is None:
            return None
        val = dev.first(self.entity_description.data_keys)
        return float(val) if val is not None else None

    async def async_set_native_value(self, value: float) -> None:
        dev = self._dev
        state = dict(dev.data) if dev else {}
        await self._coordinator.async_send_command(
            self._sn, self.entity_description.cmd_builder(int(round(value)), state)
        )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: EcoFlowLocalCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    @callback
    def _add_device(sn: str) -> None:
        if sn in known:
            return
        known.add(sn)
        async_add_entities([EcoFlowLocalNumber(coordinator, sn, desc) for desc in NUMBERS])

    for sn in list(coordinator.devices):
        _add_device(sn)

    entry.async_on_unload(
        async_dispatcher_connect(hass, f"{SIGNAL_NEW_DEVICE}_{entry.entry_id}", _add_device)
    )
