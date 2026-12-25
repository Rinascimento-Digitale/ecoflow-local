"""Select platform for EcoFlow Local."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    AC_FREQ_OPTIONS,
    DC_CHARGE_CURRENT_OPTIONS,
    DOMAIN,
    SCREEN_TIMEOUT_OPTIONS,
    SIGNAL_NEW_DEVICE,
    TIMEOUT_MIN_OPTIONS,
)
from .coordinator import EcoFlowLocalCoordinator
from .entity import EcoFlowLocalEntity


@dataclass(frozen=True, kw_only=True)
class EcoFlowSelectDescription(SelectEntityDescription):
    """Describes an EcoFlow Local select entity."""

    data_keys: tuple[str, ...]
    options_map: dict[str, int]
    cmd_builder: Callable[[int, dict[str, Any]], dict[str, Any]]


SELECTS: tuple[EcoFlowSelectDescription, ...] = (
    EcoFlowSelectDescription(
        key="dc_chg_current", name="DC Charge Current", data_keys=("mppt.dcChgCurrent",),
        options_map=DC_CHARGE_CURRENT_OPTIONS, options=list(DC_CHARGE_CURRENT_OPTIONS),
        icon="mdi:current-dc", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 5, "operateType": "dcChgCfg", "params": {"dcChgCfg": v}},
    ),
    EcoFlowSelectDescription(
        key="screen_timeout", name="Screen Timeout", data_keys=("pd.lcdOffSec",),
        options_map=SCREEN_TIMEOUT_OPTIONS, options=list(SCREEN_TIMEOUT_OPTIONS),
        icon="mdi:monitor-off", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 1, "operateType": "lcdCfg", "params": {"brighLevel": 255, "delayOff": v}},
    ),
    EcoFlowSelectDescription(
        key="unit_timeout", name="Unit Timeout", data_keys=("pd.standbyMin",),
        options_map=TIMEOUT_MIN_OPTIONS, options=list(TIMEOUT_MIN_OPTIONS),
        icon="mdi:timer-off-outline", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 1, "operateType": "standbyTime", "params": {"standbyMin": v}},
    ),
    EcoFlowSelectDescription(
        key="ac_timeout", name="AC Timeout", data_keys=("mppt.acStandbyMins",),
        options_map=TIMEOUT_MIN_OPTIONS, options=list(TIMEOUT_MIN_OPTIONS),
        icon="mdi:timer-off-outline", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 5, "operateType": "standbyTime", "params": {"standbyMins": v}},
    ),
    EcoFlowSelectDescription(
        key="dc_timeout", name="DC Timeout", data_keys=("mppt.carStandbyMin",),
        options_map=TIMEOUT_MIN_OPTIONS, options=list(TIMEOUT_MIN_OPTIONS),
        icon="mdi:timer-off-outline", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 5, "operateType": "carStandby", "params": {"standbyMins": v}},
    ),
    EcoFlowSelectDescription(
        key="ac_out_freq", name="AC Output Frequency", data_keys=("mppt.cfgAcOutFreq",),
        options_map=AC_FREQ_OPTIONS, options=list(AC_FREQ_OPTIONS),
        icon="mdi:sine-wave", entity_category=EntityCategory.CONFIG,
        cmd_builder=lambda v, st: {"moduleType": 5, "operateType": "acOutCfg", "params": {"enabled": 255, "out_voltage": -1, "out_freq": v, "xboost": 255}},
    ),
)


class EcoFlowLocalSelect(EcoFlowLocalEntity, SelectEntity):
    """Select entity for an EcoFlow Local device."""

    entity_description: EcoFlowSelectDescription

    def __init__(
        self,
        coordinator: EcoFlowLocalCoordinator,
        sn: str,
        description: EcoFlowSelectDescription,
    ) -> None:
        super().__init__(coordinator, sn, description.key)
        self.entity_description = description
        self._rev = {v: k for k, v in description.options_map.items()}

    @property
    def current_option(self) -> str | None:
        dev = self._dev
        if dev is None:
            return None
        val = dev.first(self.entity_description.data_keys)
        if val is None:
            return None
        return self._rev.get(int(val))

    async def async_select_option(self, option: str) -> None:
        val = self.entity_description.options_map.get(option)
        if val is None:
            return
        dev = self._dev
        state = dict(dev.data) if dev else {}
        await self._coordinator.async_send_command(
            self._sn, self.entity_description.cmd_builder(val, state)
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
        async_add_entities([EcoFlowLocalSelect(coordinator, sn, desc) for desc in SELECTS])

    for sn in list(coordinator.devices):
        _add_device(sn)

    entry.async_on_unload(
        async_dispatcher_connect(hass, f"{SIGNAL_NEW_DEVICE}_{entry.entry_id}", _add_device)
    )
