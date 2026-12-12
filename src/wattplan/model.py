"""A thin wrapper over HiGHS that assets build the plan's optimisation into.

Every asset adds its own variables and limits, says how much energy it puts
into or takes out of the home in each slot, and adds its own costs. The model
then requires the home to balance in every slot and minimises the total cost.

Units throughout: energy in kWh per slot, money in pence.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import highspy

INF = highspy.kHighsInf


class PlanningError(Exception):
    """Raised when a plan cannot be made."""


@dataclass(frozen=True)
class Horizon:
    """The slots a plan covers."""

    start: datetime
    slots: int = 96
    slot_minutes: int = 30

    def __post_init__(self):
        if self.start.tzinfo is None:
            raise PlanningError("Horizon start must be timezone-aware")
        if self.slots < 1 or self.slot_minutes < 1:
            raise PlanningError("Horizon needs at least one slot of at least a minute")

    @property
    def slot_hours(self) -> float:
        return self.slot_minutes / 60

    def slot_start(self, index: int) -> datetime:
        return self.start + timedelta(minutes=self.slot_minutes * index)

    def series(self, name: str, values: Sequence[float]) -> tuple[float, ...]:
        """Check that a per-slot input covers the horizon exactly."""
        values = tuple(float(v) for v in values)
        if len(values) != self.slots:
            raise PlanningError(f"{name} has {len(values)} values for {self.slots} slots")
        return values


class Model:
    """The optimisation problem for one plan."""

    def __init__(self, horizon: Horizon):
        self.horizon = horizon
        self.highs = highspy.Highs()
        self.highs.setOptionValue("output_flag", False)
        self._balance: list[list] = [[] for _ in range(horizon.slots)]
        self._costs: list = []
        # What a kWh is worth at the end of the horizon, when an asset has no
        # better idea. The planner sets it from the tariffs before building.
        self.reference_price_p = 0.0

    def variables(self, lb: float | Sequence[float] = 0.0, ub: float | Sequence[float] = INF):
        """One continuous variable per slot."""
        return self.highs.addVariables(self.horizon.slots, lb=lb, ub=ub)

    def variable(self, lb: float = 0.0, ub: float = INF):
        return self.highs.addVariable(lb=lb, ub=ub)

    def binaries(self, count: int):
        return self.highs.addBinaries(count)

    def constrain(self, constraint) -> None:
        self.highs.addConstr(constraint)

    def supply(self, slot: int, energy) -> None:
        """Energy an asset puts into the home in a slot (negative takes it out)."""
        self._balance[slot].append(energy)

    def cost(self, pence) -> None:
        """Add to the total the plan minimises."""
        self._costs.append(pence)

    @staticmethod
    def total(terms: Iterable):
        return highspy.Highs.qsum(terms)

    def solve(self) -> float:
        """Balance every slot, minimise cost, and return the cost in pence."""
        for terms in self._balance:
            if not terms:
                raise PlanningError("No asset supplies or uses energy")
            self.constrain(self.total(terms) == 0)
        self.highs.minimize(self.total(self._costs))
        status = self.highs.getModelStatus()
        if status != highspy.HighsModelStatus.kOptimal:
            raise PlanningError(f"No plan found: {self.highs.modelStatusToString(status)}")
        return self.highs.getInfo().objective_function_value

    def values(self, variables) -> list[float]:
        return [float(v) for v in self.highs.vals(variables)]

    def value(self, variable) -> float:
        return float(self.highs.val(variable))
