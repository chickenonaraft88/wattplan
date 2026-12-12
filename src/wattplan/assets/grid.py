"""The grid connection: import and export at the tariff's prices."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..contract import AssetPlan
from ..model import Model


@dataclass
class Grid:
    """Import and export through one meter, with prices in pence per kWh."""

    import_price_p: Sequence[float]
    export_price_p: Sequence[float]
    max_import_kw: float = 25.0
    max_export_kw: float = 25.0
    name: str = "grid"
    kind: str = "grid"

    def prices(self, model: Model) -> tuple[tuple[float, ...], tuple[float, ...]]:
        horizon = model.horizon
        return (
            horizon.series(f"{self.name} import prices", self.import_price_p),
            horizon.series(f"{self.name} export prices", self.export_price_p),
        )

    def build(self, model: Model) -> None:
        import_p, export_p = self.prices(model)
        hours = model.horizon.slot_hours
        import_cap, export_cap = self.max_import_kw * hours, self.max_export_kw * hours
        self._import = model.variables(ub=import_cap)
        self._export = model.variables(ub=export_cap)
        for slot in range(model.horizon.slots):
            model.supply(slot, self._import[slot] - self._export[slot])
        model.cost(model.total(self._import[s] * import_p[s] for s in range(len(import_p))))
        model.cost(model.total(-self._export[s] * export_p[s] for s in range(len(export_p))))

        # A meter cannot import and export at once. That only matters where
        # exporting pays more than importing costs: elsewhere doing both just
        # loses money, so the plan never does. Only those slots need a binary.
        risky = [s for s in range(len(import_p)) if export_p[s] > import_p[s]]
        if risky:
            importing = model.binaries(len(risky))
            for flag, slot in zip(importing, risky, strict=True):
                model.constrain(self._import[slot] <= import_cap * flag)
                model.constrain(self._export[slot] <= export_cap * (1 - flag))

    def read(self, model: Model) -> AssetPlan:
        return AssetPlan(
            self.name,
            self.kind,
            {"import_kwh": model.values(self._import), "export_kwh": model.values(self._export)},
        )
