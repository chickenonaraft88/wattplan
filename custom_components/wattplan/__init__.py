"""wattplan for Home Assistant.

A thin layer over the wattplan package: it reads Home Assistant entities as
inputs, publishes the plan, and, when control is switched on, drives the
inverter through its executor. All planning and decisions live in the
package, which has no Home Assistant imports.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import _bundle  # noqa: F401  # first: makes the bundled package importable
from .const import CONF_CAPACITY_KWH, CONF_SOLAX_ENTRY, CONTROL_INTERVAL, DOMAIN, PLAN_MAX_AGE
from .coordinator import WattplanCoordinator
from .solax_modbus_solis import SolisBridge

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR, Platform.SWITCH]


@dataclass
class Runtime:
    """What one wattplan entry keeps while loaded."""

    hass: HomeAssistant
    entry_id: str
    coordinator: WattplanCoordinator
    bridge: SolisBridge
    controlling: bool = False
    unsubscribe: list[Callable[[], None]] = field(default_factory=list)

    @property
    def device_info(self) -> DeviceInfo:
        """One service device per entry, so entities are named wattplan_*."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.entry_id)},
            name="wattplan",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def signal(self) -> str:
        """Dispatched after each control run, so entities can update."""
        return f"{DOMAIN}_control_{self.entry_id}"

    async def tick(self, _now: datetime | None = None) -> None:
        if not self.controlling or self.coordinator.data is None:
            return
        now = dt_util.utcnow()
        plan = self.coordinator.data
        try:
            if now - plan.created > PLAN_MAX_AGE:
                await self.bridge.release("The plan is out of date: planning keeps failing")
            else:
                await self.bridge.control(plan, now)
        except Exception:
            _LOGGER.exception("Controlling the inverter failed")
        async_dispatcher_send(self.hass, self.signal)

    async def set_control(self, on: bool) -> None:
        """Start or stop driving the inverter. Stopping clears its windows."""
        self.controlling = on
        if on:
            await self.tick()
        else:
            await self.bridge.release("Control switched off")
            async_dispatcher_send(self.hass, self.signal)


type WattplanEntry = ConfigEntry[Runtime]


async def async_setup_entry(hass: HomeAssistant, entry: WattplanEntry) -> bool:
    bridge = SolisBridge(hass, entry.data[CONF_SOLAX_ENTRY], entry.data[CONF_CAPACITY_KWH])
    coordinator = WattplanCoordinator(hass, entry, bridge)
    runtime = Runtime(hass, entry.entry_id, coordinator, bridge)
    entry.runtime_data = runtime
    await coordinator.async_config_entry_first_refresh()

    async def on_stop(_event: Event) -> None:
        if runtime.controlling:
            await bridge.release("Home Assistant is stopping")

    runtime.unsubscribe += [
        async_track_time_interval(hass, runtime.tick, CONTROL_INTERVAL),
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, on_stop),
    ]
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WattplanEntry) -> bool:
    runtime = entry.runtime_data
    for unsubscribe in runtime.unsubscribe:
        unsubscribe()
    if runtime.controlling:
        await runtime.bridge.release("wattplan was unloaded")
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
