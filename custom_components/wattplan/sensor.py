"""Publish the plan: the current battery action and the planned cost."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from wattplan.contract import BatteryMode, battery_actions

from . import WattplanEntry
from .coordinator import WattplanCoordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: WattplanEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([BatteryActionSensor(entry), PlannedCostSensor(entry)])


class _Base(CoordinatorEntity[WattplanCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, entry: WattplanEntry, key: str) -> None:
        super().__init__(entry.runtime_data.coordinator)
        self._runtime = entry.runtime_data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = entry.runtime_data.device_info


class BatteryActionSensor(_Base):
    """What the plan has the battery doing now, and what the executor last did."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [mode.value for mode in BatteryMode]

    def __init__(self, entry: WattplanEntry) -> None:
        super().__init__(entry, "battery_action")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self._runtime.signal, self.async_write_ha_state)
        )

    def _action(self):
        plan = self.coordinator.data
        slot = plan.slot_at(dt_util.utcnow()) if plan else None
        return None if slot is None else battery_actions(plan)[slot]

    @property
    def native_value(self) -> str | None:
        action = self._action()
        return None if action is None else action.mode.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        action = self._action()
        settings = self._runtime.bridge.settings
        return {
            "target_soc_kwh": None if action is None else round(action.target_soc_kwh, 2),
            "power_kw": None if action is None else round(action.power_kw, 2),
            "controlling": self._runtime.controlling,
            "executor_reason": settings.reason if settings else None,
        }


class PlannedCostSensor(_Base):
    """The plan's cost over its horizon, with the plan itself as attributes."""

    _attr_native_unit_of_measurement = "GBP"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"slots"})

    def __init__(self, entry: WattplanEntry) -> None:
        super().__init__(entry, "planned_cost")

    @property
    def native_value(self) -> float | None:
        plan = self.coordinator.data
        return None if plan is None else round(plan.cost_p / 100, 4)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        plan = self.coordinator.data
        if plan is None:
            return {}
        battery = plan.asset("battery").series
        grid = plan.asset("grid").series
        return {
            "created": plan.created.isoformat(),
            "contract_version": plan.version,
            "slots": [
                {
                    "start": plan.slot_start(i).isoformat(),
                    "mode": action.mode.value,
                    "soc_kwh": round(battery["soc_kwh"][i], 2),
                    "import_kwh": round(grid["import_kwh"][i], 2),
                    "export_kwh": round(grid["export_kwh"][i], 2),
                }
                for i, action in enumerate(battery_actions(plan))
            ],
        }
