"""A home battery."""

from __future__ import annotations

from dataclasses import dataclass

from ..contract import AssetPlan
from ..model import Model, PlanningError


@dataclass
class Battery:
    """A battery with fixed efficiencies and rate limits.

    ``wear_cost_p`` is charged per kWh discharged. ``end_value_p`` is what a
    kWh left in the battery at the end of the horizon is worth; by default
    the cheapest import price in the horizon, so the plan neither drains the
    battery for nothing at the end nor fills it for no reason.
    """

    capacity_kwh: float
    soc_kwh: float
    max_charge_kw: float
    max_discharge_kw: float
    reserve_kwh: float = 0.0
    charge_efficiency: float = 0.95
    discharge_efficiency: float = 0.95
    wear_cost_p: float = 0.0
    end_value_p: float | None = None
    name: str = "battery"
    kind: str = "battery"

    def __post_init__(self):
        if not 0 <= self.reserve_kwh <= self.capacity_kwh:
            raise PlanningError(f"{self.name}: reserve must be between 0 and capacity")
        if not 0 <= self.soc_kwh <= self.capacity_kwh:
            raise PlanningError(f"{self.name}: charge must be between 0 and capacity")
        for value in (self.charge_efficiency, self.discharge_efficiency):
            if not 0 < value <= 1:
                raise PlanningError(f"{self.name}: efficiencies must be in (0, 1]")

    def build(self, model: Model) -> None:
        slots, hours = model.horizon.slots, model.horizon.slot_hours
        self._charge = model.variables(ub=self.max_charge_kw * hours)
        self._discharge = model.variables(ub=self.max_discharge_kw * hours)
        # A battery that starts below its reserve may stay there, but not sink lower.
        floor = min(self.reserve_kwh, self.soc_kwh)
        self._stored = model.variables(lb=floor, ub=self.capacity_kwh)

        before = self.soc_kwh
        for slot in range(slots):
            model.constrain(
                self._stored[slot]
                == before
                + self._charge[slot] * self.charge_efficiency
                - self._discharge[slot] * (1 / self.discharge_efficiency)
            )
            model.supply(slot, self._discharge[slot] - self._charge[slot])
            before = self._stored[slot]

        if self.wear_cost_p:
            model.cost(model.total(self._discharge[s] * self.wear_cost_p for s in range(slots)))
        end_value = model.reference_price_p if self.end_value_p is None else self.end_value_p
        model.cost(-(self._stored[slots - 1] - self.soc_kwh) * end_value)

    def read(self, model: Model) -> AssetPlan:
        stored = model.values(self._stored)
        return AssetPlan(
            self.name,
            self.kind,
            {
                "charge_kwh": model.values(self._charge),
                "discharge_kwh": model.values(self._discharge),
                "start_soc_kwh": [self.soc_kwh, *stored[:-1]],
                "soc_kwh": stored,
            },
        )
