"""Config flow for EcoFlow Local."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import (
    CONF_ALLOWED_HOSTS,
    CONF_ALLOWED_SERIALS,
    CONF_PORT,
    DEFAULT_PORT,
    DOMAIN,
)
from .mqtt_server import parse_allowed_networks, parse_allowed_serials


def _validate_access(
    user_input: dict[str, Any],
) -> tuple[dict[str, str], str, str]:
    errors: dict[str, str] = {}
    raw_hosts = str(user_input.get(CONF_ALLOWED_HOSTS, "")).strip()
    raw_serials = str(user_input.get(CONF_ALLOWED_SERIALS, "")).strip()
    norm_hosts = raw_hosts
    norm_serials = raw_serials

    try:
        networks = parse_allowed_networks(raw_hosts)
        norm_hosts = ", ".join(str(net) for net in networks)
    except ValueError:
        errors[CONF_ALLOWED_HOSTS] = "invalid_allowed_hosts"

    try:
        serials = parse_allowed_serials(raw_serials)
        norm_serials = ", ".join(sorted(serials))
    except ValueError:
        errors[CONF_ALLOWED_SERIALS] = "invalid_allowed_serials"

    return errors, norm_hosts, norm_serials


class EcoFlowLocalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for EcoFlow Local."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, norm_hosts, norm_serials = _validate_access(user_input)
            if not errors:
                port = int(user_input[CONF_PORT])
                await self.async_set_unique_id(f"ecoflow_local_{port}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"EcoFlow Local (:{port})",
                    data={
                        CONF_PORT: port,
                        CONF_ALLOWED_HOSTS: norm_hosts,
                        CONF_ALLOWED_SERIALS: norm_serials,
                    },
                )

        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(
                    vol.Coerce(int), vol.Range(min=1024, max=65535)
                ),
                vol.Required(
                    CONF_ALLOWED_HOSTS, default=defaults.get(CONF_ALLOWED_HOSTS, "")
                ): str,
                vol.Required(
                    CONF_ALLOWED_SERIALS, default=defaults.get(CONF_ALLOWED_SERIALS, "")
                ): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, norm_hosts, norm_serials = _validate_access(user_input)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_ALLOWED_HOSTS: norm_hosts,
                        CONF_ALLOWED_SERIALS: norm_serials,
                    },
                )

        current_hosts = (user_input or {}).get(
            CONF_ALLOWED_HOSTS,
            entry.data.get(CONF_ALLOWED_HOSTS, ""),
        )
        current_serials = (user_input or {}).get(
            CONF_ALLOWED_SERIALS,
            entry.data.get(CONF_ALLOWED_SERIALS, ""),
        )
        schema = vol.Schema(
            {
                vol.Required(CONF_ALLOWED_HOSTS, default=current_hosts): str,
                vol.Required(CONF_ALLOWED_SERIALS, default=current_serials): str,
            }
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=schema, errors=errors
        )
