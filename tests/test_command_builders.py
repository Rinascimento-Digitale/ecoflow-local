"""Tests for EcoFlow Local command builders and coordinator serial filtering."""

from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest


def _install_ha_stubs() -> type[Exception]:
    """Install minimal Home Assistant module stubs so component modules import cleanly."""
    ha = types.ModuleType("homeassistant")
    core = types.ModuleType("homeassistant.core")
    exceptions = types.ModuleType("homeassistant.exceptions")
    const = types.ModuleType("homeassistant.const")
    config_entries = types.ModuleType("homeassistant.config_entries")
    helpers = types.ModuleType("homeassistant.helpers")
    helpers.__path__ = []
    device_registry = types.ModuleType("homeassistant.helpers.device_registry")
    dispatcher = types.ModuleType("homeassistant.helpers.dispatcher")
    entity_mod = types.ModuleType("homeassistant.helpers.entity")
    entity_platform = types.ModuleType("homeassistant.helpers.entity_platform")
    components = types.ModuleType("homeassistant.components")
    switch_mod = types.ModuleType("homeassistant.components.switch")
    number_mod = types.ModuleType("homeassistant.components.number")

    class HomeAssistantError(Exception):
        pass

    class ConfigEntryError(HomeAssistantError):
        pass

    class ConfigEntryNotReady(HomeAssistantError):
        pass

    class HomeAssistant:
        pass

    class Event:
        pass

    class Platform:
        SENSOR = "sensor"
        SWITCH = "switch"
        NUMBER = "number"
        SELECT = "select"

    def callback(func: Any) -> Any:
        return func

    class EntityCategory:
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    class UnitOfPower:
        WATT = "W"

    class NumberMode:
        SLIDER = "slider"

    class _BaseDesc:
        def __init__(self, **kwargs: Any) -> None:
            for k, v in kwargs.items():
                setattr(self, k, v)

    from dataclasses import dataclass

    @dataclass(frozen=True, kw_only=True)
    class EntityDescription:
        key: str
        name: str | None = None
        icon: str | None = None
        entity_category: Any = None

    @dataclass(frozen=True, kw_only=True)
    class SwitchEntityDescription(EntityDescription):
        pass

    @dataclass(frozen=True, kw_only=True)
    class NumberEntityDescription(EntityDescription):
        native_min_value: float | None = None
        native_max_value: float | None = None
        native_step: float | None = None
        native_unit_of_measurement: str | None = None
        mode: Any = None

    class Entity:
        pass

    class SwitchEntity(Entity):
        pass

    class NumberEntity(Entity):
        pass

    class DeviceInfo(dict):
        pass

    core.HomeAssistant = HomeAssistant
    core.Event = Event
    core.callback = callback
    exceptions.HomeAssistantError = HomeAssistantError
    exceptions.ConfigEntryError = ConfigEntryError
    exceptions.ConfigEntryNotReady = ConfigEntryNotReady
    const.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
    const.Platform = Platform
    const.EntityCategory = EntityCategory
    const.PERCENTAGE = "%"
    const.UnitOfPower = UnitOfPower
    config_entries.ConfigEntry = object
    dispatcher.async_dispatcher_send = lambda *args, **kwargs: None
    dispatcher.async_dispatcher_connect = lambda *args, **kwargs: (lambda: None)
    device_registry.DeviceInfo = DeviceInfo
    entity_mod.DeviceInfo = DeviceInfo
    entity_mod.Entity = Entity
    entity_platform.AddEntitiesCallback = Any
    switch_mod.SwitchEntity = SwitchEntity
    switch_mod.SwitchEntityDescription = SwitchEntityDescription
    number_mod.NumberEntity = NumberEntity
    number_mod.NumberEntityDescription = NumberEntityDescription
    number_mod.NumberMode = NumberMode

    modules = {
        "homeassistant": ha,
        "homeassistant.core": core,
        "homeassistant.exceptions": exceptions,
        "homeassistant.const": const,
        "homeassistant.config_entries": config_entries,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.device_registry": device_registry,
        "homeassistant.helpers.dispatcher": dispatcher,
        "homeassistant.helpers.entity": entity_mod,
        "homeassistant.helpers.entity_platform": entity_platform,
        "homeassistant.components": components,
        "homeassistant.components.switch": switch_mod,
        "homeassistant.components.number": number_mod,
    }
    for name, mod in modules.items():
        sys.modules.setdefault(name, mod)
    return sys.modules["homeassistant.exceptions"].HomeAssistantError


def _load_component_modules() -> tuple[Any, Any, Any, type[Exception]]:
    ha_error = _install_ha_stubs()
    repo_root = str(Path(__file__).resolve().parents[1])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    coord_mod = importlib.import_module("custom_components.ecoflow_local.coordinator")
    switch_mod = importlib.import_module("custom_components.ecoflow_local.switch")
    number_mod = importlib.import_module("custom_components.ecoflow_local.number")
    return coord_mod, switch_mod, number_mod, ha_error


def test_switch_cmd_builders_require_reported_state() -> None:
    _, switch_mod, _, ha_error = _load_component_modules()
    by_key = {d.key: d for d in switch_mod.SWITCHES}

    # ac_always_on requires ems.minDsgSoc
    with pytest.raises(ha_error):
        by_key["ac_always_on"].cmd_builder(1, {})
    assert by_key["ac_always_on"].cmd_builder(1, {"ems.minDsgSoc": 15})["params"] == {
        "acAutoOutConfig": 1,
        "minAcOutSoc": 20,
    }

    # backup_reserve_enabled requires pd.bpPowerSoc when enabling, not when disabling
    with pytest.raises(ha_error):
        by_key["backup_reserve_enabled"].cmd_builder(1, {})
    assert by_key["backup_reserve_enabled"].cmd_builder(1, {"pd.bpPowerSoc": 35})["params"] == {
        "isConfig": 1,
        "bpPowerSoc": 35,
        "minChgSoc": 0,
        "minDsgSoc": 0,
    }
    assert by_key["backup_reserve_enabled"].cmd_builder(0, {})["params"] == {
        "isConfig": 0,
        "bpPowerSoc": 0,
        "minChgSoc": 0,
        "minDsgSoc": 0,
    }

    # ac_chg_pause requires mppt.cfgChgWatts
    with pytest.raises(ha_error):
        by_key["ac_chg_pause"].cmd_builder(1, {})
    with pytest.raises(ha_error):
        by_key["ac_chg_pause"].cmd_builder(0, {"mppt.cfgChgWatts": None})
    assert by_key["ac_chg_pause"].cmd_builder(1, {"mppt.cfgChgWatts": 800})["params"] == {
        "chgWatts": 800,
        "chgPauseFlag": 1,
    }


def test_number_cmd_builder_requires_reported_state() -> None:
    _, _, number_mod, ha_error = _load_component_modules()
    by_key = {d.key: d for d in number_mod.NUMBERS}

    with pytest.raises(ha_error):
        by_key["screen_brightness"].cmd_builder(2, {})
    assert by_key["screen_brightness"].cmd_builder(2, {"pd.lcdOffSec": 60})["params"] == {
        "brighLevel": 2,
        "delayOff": 60,
    }


def test_coordinator_ignores_unconfigured_serials() -> None:
    coord_mod, _, _, _ = _load_component_modules()
    mqtt_mod = importlib.import_module("custom_components.ecoflow_local.mqtt_server")

    coord = coord_mod.EcoFlowLocalCoordinator(
        hass=None,
        entry_id="test_entry",
        port=18883,
        allowed_networks=mqtt_mod.parse_allowed_networks("192.168.1.1"),
        allowed_serials=mqtt_mod.parse_allowed_serials("R331ALLOWED"),
    )

    payload = json.dumps({"typeCode": "pdStatus", "params": {"soc": 80}}).encode()
    coord._handle_message("cid1", "/sys/80/R331ROGUE/thing/property/post", payload)
    assert "R331ROGUE" not in coord.devices

    coord._handle_message("cid2", "/sys/80/R331ALLOWED/thing/property/post", payload)
    assert "R331ALLOWED" in coord.devices
    assert coord.devices["R331ALLOWED"].data["pd.soc"] == 80
