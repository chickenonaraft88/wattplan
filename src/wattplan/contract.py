"""The plan wattplan publishes: the contract executors depend on.

Executors read only this. Any change that could break an executor changes
``CONTRACT_VERSION``: the minor number for additions, the major for anything
an existing executor might misread.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

CONTRACT_VERSION = "0.1"


@dataclass(frozen=True)
class AssetPlan:
    """One asset's part of a plan.

    ``series`` maps a quantity's name to one value per slot, for example
    ``charge_kwh`` or ``soc_kwh``. Energy is in kWh per slot; states such as
    ``soc_kwh`` are the value at the end of the slot.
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

    def to_dict(self) -> dict[str, Any]:
        """A JSON-ready form, for HA attributes, MQTT or the REST API."""
        data = asdict(self)
        data["created"] = self.created.isoformat()
        data["start"] = self.start.isoformat()
        return data
