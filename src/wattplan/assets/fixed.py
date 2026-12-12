"""Assets whose energy is forecast rather than decided: household load and solar."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..contract import AssetPlan
from ..model import Model


@dataclass
class Load:
    """Household use the plan cannot move, in kWh per slot."""

    forecast_kwh: Sequence[float]
    name: str = "load"
    kind: str = "load"

    def build(self, model: Model) -> None:
        self._kwh = model.horizon.series(f"{self.name} forecast", self.forecast_kwh)
        for slot, kwh in enumerate(self._kwh):
            model.supply(slot, -kwh)

    def read(self, model: Model) -> AssetPlan:
        return AssetPlan(self.name, self.kind, {"use_kwh": list(self._kwh)})


@dataclass
class Solar:
    """Solar generation, in kWh per slot.

    With ``curtailable`` the plan may generate less than the forecast, which
    is worth it only when exporting costs money.
    """

    forecast_kwh: Sequence[float]
    curtailable: bool = False
    name: str = "solar"
    kind: str = "solar"

    def build(self, model: Model) -> None:
        kwh = model.horizon.series(f"{self.name} forecast", self.forecast_kwh)
        if self.curtailable:
            self._generate = model.variables(lb=0.0, ub=list(kwh))
            for slot in range(model.horizon.slots):
                model.supply(slot, self._generate[slot])
        else:
            self._kwh = kwh
            for slot, value in enumerate(kwh):
                model.supply(slot, value)

    def read(self, model: Model) -> AssetPlan:
        generated = model.values(self._generate) if self.curtailable else list(self._kwh)
        return AssetPlan(self.name, self.kind, {"generate_kwh": generated})
