"""Set up wattplan from the UI: pick the inverter, battery size and inputs."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .const import (
    CONF_CAPACITY_KWH,
    CONF_EXPORT_RATES,
    CONF_IMPORT_RATES,
    CONF_LOAD_ENERGY,
    CONF_RESERVE_PCT,
    CONF_SOLAR_FORECAST,
    CONF_SOLAX_ENTRY,
    CONF_WEAR_COST_P,
    DEFAULT_RESERVE_PCT,
    DEFAULT_WEAR_COST_P,
    DOMAIN,
)
from .solax_modbus_solis import hub_keys

SOLAX_DOMAIN = "solax_modbus"


def _schema(hubs: list[selector.SelectOptionDict]) -> vol.Schema:
    # A dropdown rather than ConfigEntrySelector: the frontend can't start a form whose
    # required field is a config entry selector, and shows it empty.
    hub = selector.SelectSelector(selector.SelectSelectorConfig(options=hubs))
    rates = selector.EntitySelector(
        selector.EntitySelectorConfig(domain="event", integration="octopus_energy", multiple=True)
    )
    return vol.Schema(
        {
            vol.Required(CONF_SOLAX_ENTRY, default=hubs[0]["value"]): hub,
            vol.Required(CONF_CAPACITY_KWH): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.5, max=200, step=0.1, unit_of_measurement="kWh", mode="box"
                )
            ),
            vol.Required(CONF_RESERVE_PCT, default=DEFAULT_RESERVE_PCT): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=100, step=1, unit_of_measurement="%")
            ),
            vol.Required(CONF_WEAR_COST_P, default=DEFAULT_WEAR_COST_P): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=50, step=0.1, unit_of_measurement="p/kWh", mode="box"
                )
            ),
            vol.Required(CONF_IMPORT_RATES): rates,
            vol.Optional(CONF_EXPORT_RATES): rates,
            vol.Required(CONF_LOAD_ENERGY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy")
            ),
            vol.Optional(CONF_SOLAR_FORECAST): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", integration="solcast_solar", multiple=True
                )
            ),
        }
    )


class WattplanConfigFlow(ConfigFlow, domain=DOMAIN):
    """One wattplan per inverter."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        hubs = [
            selector.SelectOptionDict(value=entry.entry_id, label=entry.title)
            for entry in self.hass.config_entries.async_entries(SOLAX_DOMAIN)
        ]
        if not hubs:
            return self.async_abort(reason="no_solax_modbus")
        errors: dict[str, str] = {}
        if user_input is not None:
            entry_id = user_input[CONF_SOLAX_ENTRY]
            await self.async_set_unique_id(entry_id)
            self._abort_if_unique_id_configured()
            solax = self.hass.config_entries.async_get_entry(entry_id)
            keys = hub_keys(er.async_get(self.hass), solax) if solax else {}
            if "timed_charge_current" not in keys:
                errors[CONF_SOLAX_ENTRY] = "no_timed_charge"
            else:
                return self.async_create_entry(title=solax.title, data=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_schema(hubs), user_input or {}),
            errors=errors,
        )
