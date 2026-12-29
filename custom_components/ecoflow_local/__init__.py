"""EcoFlow Local integration for Home Assistant."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady

from .const import (
    CONF_ALLOWED_HOSTS,
    CONF_ALLOWED_SERIALS,
    CONF_PORT,
    DEFAULT_PORT,
    DOMAIN,
)
from .coordinator import EcoFlowLocalCoordinator
from .mqtt_server import parse_allowed_networks, parse_allowed_serials

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.SELECT,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up EcoFlow Local from a config entry."""
    port = int(entry.data.get(CONF_PORT, DEFAULT_PORT))
    raw_hosts = entry.data.get(CONF_ALLOWED_HOSTS, "")
    raw_serials = entry.data.get(CONF_ALLOWED_SERIALS, "")
    try:
        allowed_networks = parse_allowed_networks(str(raw_hosts))
        allowed_serials = parse_allowed_serials(str(raw_serials))
    except ValueError as err:
        raise ConfigEntryError(
            "EcoFlow Local requires valid allowed source IP(s) and device serial number(s); "
            f"reconfigure the integration ({err})"
        ) from err

    coordinator = EcoFlowLocalCoordinator(
        hass,
        entry.entry_id,
        port,
        allowed_networks=allowed_networks,
        allowed_serials=allowed_serials,
    )
    try:
        await coordinator.async_start()
    except OSError as err:
        raise ConfigEntryNotReady(
            f"Unable to bind EcoFlow Local MQTT TLS server on port {port}: {err}"
        ) from err

    async def _async_stop_on_shutdown(_event: Event) -> None:
        await coordinator.async_stop()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop_on_shutdown)
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    coordinator: EcoFlowLocalCoordinator | None = hass.data.get(DOMAIN, {}).pop(
        entry.entry_id, None
    )
    if coordinator is not None:
        await coordinator.async_stop()
    return unload_ok
