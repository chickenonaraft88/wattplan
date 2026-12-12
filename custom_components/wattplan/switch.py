"""The switch that lets wattplan drive the inverter. Off until turned on."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import WattplanEntry


async def async_setup_entry(
    hass: HomeAssistant, entry: WattplanEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([ControlSwitch(entry)])


class ControlSwitch(SwitchEntity, RestoreEntity):
    """On: follow the plan. Off: clear the inverter's windows and leave it in self-use."""

    _attr_has_entity_name = True
    _attr_translation_key = "control"

    def __init__(self, entry: WattplanEntry) -> None:
        self._runtime = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_control"
        self._attr_device_info = entry.runtime_data.device_info

    @property
    def is_on(self) -> bool:
        return self._runtime.controlling

    async def async_added_to_hass(self) -> None:
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            await self._runtime.set_control(True)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._runtime.set_control(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._runtime.set_control(False)
        self.async_write_ha_state()
