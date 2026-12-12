"""The plan wattplan publishes: the contract executors depend on.

Executors read only this. Any change that could break an executor changes
``CONTRACT_VERSION``: the minor number for additions, the major for anything
an existing executor might misread.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

CONTRACT_VERSION = "0.1"


@dataclass(frozen=True)
class AssetPlan:
    """One asset's part of a plan.

    ``series`` maps a quantity's name to one value per slot, for example
    ``charge_kwh`` or ``soc_kwh``. Energy is in kWh per slot; states are
    named for when they apply: ``start_soc_kwh`` at the start of the slot,
    ``soc_kwh`` at the end.
    """

    name: str
    kind: str
    series: dict[str, list[float]]


@dataclass(frozen=True)
class Plan:
    """A complete plan for every asset over the horizon."""

    created: datetime
    start: datetime
    slot_minutes: int
    slots: int
    cost_p: float
    assets: list[AssetPlan]
    version: str = field(default=CONTRACT_VERSION)

    def asset(self, name: str) -> AssetPlan:
        for asset in self.assets:
            if asset.name == name:
                return asset
        raise KeyError(name)

    def slot_start(self, index: int) -> datetime:
        return self.start + timedelta(minutes=self.slot_minutes * index)

    def slot_at(self, moment: datetime) -> int | None:
        """The slot covering a moment, or None outside the plan."""
        index = int((moment - self.start) // timedelta(minutes=self.slot_minutes))
        return index if 0 <= index < self.slots else None

    def total(self, kind: str, quantity: str) -> list[float]:
        """One quantity summed over every asset of a kind, per slot."""
        totals = [0.0] * self.slots
        for asset in self.assets:
            if asset.kind == kind:
                for slot, value in enumerate(asset.series[quantity]):
                    totals[slot] += value
        return totals

    def to_dict(self) -> dict[str, Any]:
        """A JSON-ready form, for HA attributes, MQTT or the REST API."""
        data = asdict(self)
        data["created"] = self.created.isoformat()
        data["start"] = self.start.isoformat()
        return data


class BatteryMode(StrEnum):
    """What a battery should be doing in a slot, as most inverters understand it."""

    SELF_USE = "self_use"  # cover the home, store solar surplus
    CHARGE = "charge"  # charge from the grid
    EXPORT = "export"  # discharge beyond the home's needs, to the grid
    HOLD = "hold"  # don't discharge, even though the home needs energy


@dataclass(frozen=True)
class BatteryAction:
    """One slot of a battery's plan, as an action an executor can take.

    ``target_soc_kwh`` is the planned charge at the end of the slot. In
    ``SELF_USE`` and ``HOLD`` the battery should not fall below
    ``floor_soc_kwh``; executors that track the live charge can use it to stop
    a battery covering more of the home than the plan meant.
    """

    start: datetime
    end: datetime
    mode: BatteryMode
    target_soc_kwh: float
    floor_soc_kwh: float
    power_kw: float


def battery_actions(
    plan: Plan, battery: str = "battery", tolerance_kwh: float = 0.01
) -> list[BatteryAction]:
    """Turn a battery's planned flows into an action for each slot.

    The mode comes from how the battery's flows compare with the home's
    solar surplus or shortfall in that slot: charging beyond the surplus means
    charging from the grid, discharging beyond the shortfall means exporting,
    and staying idle through a shortfall means holding.
    """
    series = plan.asset(battery).series
    solar = plan.total("solar", "generate_kwh")
    load = plan.total("load", "use_kwh")
    hours = plan.slot_minutes / 60
    actions = []
    for slot in range(plan.slots):
        surplus = solar[slot] - load[slot]
        charge, discharge = series["charge_kwh"][slot], series["discharge_kwh"][slot]
        before, end_soc = series["start_soc_kwh"][slot], series["soc_kwh"][slot]
        if charge > max(surplus, 0.0) + tolerance_kwh:
            mode, power = BatteryMode.CHARGE, charge / hours
        elif discharge > max(-surplus, 0.0) + tolerance_kwh:
            mode, power = BatteryMode.EXPORT, discharge / hours
        elif discharge <= tolerance_kwh and -surplus > tolerance_kwh:
            mode, power = BatteryMode.HOLD, 0.0
        else:
            mode, power = BatteryMode.SELF_USE, 0.0
        actions.append(
            BatteryAction(
                start=plan.slot_start(slot),
                end=plan.slot_start(slot + 1),
                mode=mode,
                target_soc_kwh=end_soc,
                floor_soc_kwh=min(before, end_soc),
                power_kw=power,
            )
        )
    return actions
