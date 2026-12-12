"""Connect the Solis executor to wills106's SolaX Modbus entities.

All decisions are in ``wattplan.executors.solax_modbus_solis``. This only
finds the entities by key, reads them, and writes what has changed.
"""

from __future__ import annotations

import logging
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from wattplan import Plan
from wattplan.executors.solax_modbus_solis import (
    SolisConfig,
    SolisFeatures,
    SolisSettings,
    SolisState,
    Write,
    decide,
    entity_keys,
    pending,
    self_use,
    writes,
)

_LOGGER = logging.getLogger(__name__)

SERVICES = {
    "number": lambda value: ("set_value", {"value": value}),
    "select": lambda value: ("select_option", {"option": value}),
    "switch": lambda value: ("turn_on" if value else "turn_off", {}),
    "button": lambda value: ("press", {}),
}


def hub_keys(registry: er.EntityRegistry, entry: ConfigEntry) -> dict[str, er.RegistryEntry]:
    """The hub's enabled entities by SolaX Modbus key."""
    name = entry.options.get(CONF_NAME) or entry.data.get(CONF_NAME, "")
    entries = {
        e.unique_id: e
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if e.disabled_by is None
    }
    return {key: entries[uid] for key, uid in entity_keys(entries, name).items()}


class SolisBridge:
    """Reads and drives one SolaX Modbus hub."""

    def __init__(self, hass: HomeAssistant, solax_entry_id: str, capacity_kwh: float) -> None:
        self.hass = hass
        self.solax_entry_id = solax_entry_id
        self.capacity_kwh = capacity_kwh
        self.settings: SolisSettings | None = None
        self._keys: dict[str, er.RegistryEntry] = {}
        self._features: SolisFeatures | None = None
        self._written_once = False

    def _refresh(self) -> None:
        entry = self.hass.config_entries.async_get_entry(self.solax_entry_id)
        if entry is None:
            raise RuntimeError("The SolaX Modbus integration this uses has been removed")
        self._keys = hub_keys(er.async_get(self.hass), entry)
        self._features = SolisFeatures.detect(self._keys)

    def value(self, key: str) -> str | None:
        """An entity's state by key, or None if it's missing or unavailable."""
        entry = self._keys.get(key)
        state = self.hass.states.get(entry.entity_id) if entry else None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return state.state

    def number(self, key: str) -> float | None:
        value = self.value(key)
        try:
            return None if value is None else float(value)
        except ValueError:
            return None

    def state(self) -> SolisState | None:
        """The live readings, or None while any is unavailable."""
        if not self._keys:
            self._refresh()
        soc = self.number("battery_soc")
        voltage = self.number("battery_voltage")
        charge_a = self.number("bms_battery_charge_limit")
        discharge_a = self.number("bms_battery_discharge_limit")
        if None in (soc, voltage, charge_a, discharge_a) or not voltage:
            return None
        return SolisState(
            soc_kwh=self.capacity_kwh * soc / 100,
            capacity_kwh=self.capacity_kwh,
            battery_voltage=voltage,
            charge_limit_a=charge_a,
            discharge_limit_a=discharge_a,
        )

    def reserve_pct(self) -> float | None:
        """The inverter's own minimum charge level, where it has one."""
        return self.number("battery_minimum_soc")

    async def control(self, plan: Plan, now: datetime) -> SolisSettings | None:
        """Put the inverter in the state the plan wants now."""
        live = self.state()
        if live is None:
            _LOGGER.warning("Inverter readings are unavailable; leaving it alone")
            return None
        config = SolisConfig(timezone=str(self.hass.config.time_zone))
        settings = decide(plan, now, live, config)
        await self._apply(settings)
        return settings

    async def release(self, reason: str) -> None:
        """Clear every window and go back to self-use."""
        if not self._keys:
            self._refresh()
        await self._apply(self_use(reason))

    async def _apply(self, settings: SolisSettings) -> None:
        if self._features is None:
            self._refresh()
        assert self._features is not None
        wanted = writes(settings, self._features)
        current = {w.key: self._current(w) for w in wanted}
        todo = pending(wanted, current, force=not self._written_once)
        if todo:
            _LOGGER.info("%s: %d writes", settings.reason, len(todo))
        for write in todo:
            await self._write(write)
        self._written_once = True
        self.settings = settings

    def _current(self, write: Write) -> object:
        if write.platform == "switch":
            value = self.value(write.key)
            return None if value is None else value == "on"
        return self.value(write.key)

    async def _write(self, write: Write) -> None:
        entry = self._keys.get(write.key)
        if entry is None:
            _LOGGER.warning("No enabled SolaX Modbus entity for %s; skipped", write.key)
            return
        service, data = SERVICES[write.platform](write.value)
        await self.hass.services.async_call(
            write.platform,
            service,
            {"entity_id": entry.entity_id, **data},
            blocking=True,
        )
