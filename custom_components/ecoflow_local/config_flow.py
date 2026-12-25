"""Config flow for EcoFlow Local."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import CONF_PORT, DEFAULT_PORT, DOMAIN


class EcoFlowLocalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for EcoFlow Local."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            port = int(user_input[CONF_PORT])
            await self.async_set_unique_id(f"ecoflow_local_{port}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=f"EcoFlow Local (:{port})",
                data={CONF_PORT: port},
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1024, max=65535)
                )
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)
