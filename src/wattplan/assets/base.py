"""The interface every asset plugin implements."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..contract import AssetPlan
from ..model import Model


@runtime_checkable
class Asset(Protocol):
    """Something that supplies, uses or stores energy.

    ``build`` adds the asset's variables, limits and costs to the model and
    calls ``model.supply`` for every slot it puts energy into or takes energy
    out of the home. ``read`` turns the solved model into the asset's part of
    the plan. An asset only touches its own variables: everything it shares
    with other assets goes through the energy balance.
    """

    name: str
    kind: str

    def build(self, model: Model) -> None: ...

    def read(self, model: Model) -> AssetPlan: ...
