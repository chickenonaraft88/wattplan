"""Turn a set of assets into a plan."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from .assets.base import Asset
from .assets.grid import Grid
from .contract import Plan
from .model import Horizon, Model, PlanningError


def plan(horizon: Horizon, assets: Sequence[Asset], now: datetime | None = None) -> Plan:
    """Find the cheapest plan for these assets over the horizon."""
    names = [asset.name for asset in assets]
    if len(set(names)) != len(names):
        raise PlanningError(f"Asset names must be unique: {names}")

    model = Model(horizon)
    model.reference_price_p = _reference_price(model, assets)
    for asset in assets:
        asset.build(model)
    cost = model.solve()
    return Plan(
        created=now or datetime.now(UTC),
        start=horizon.start,
        slot_minutes=horizon.slot_minutes,
        slots=horizon.slots,
        cost_p=cost,
        assets=[asset.read(model) for asset in assets],
    )


def _reference_price(model: Model, assets: Sequence[Asset]) -> float:
    """The cheapest import price in the horizon: what stored energy costs to replace."""
    prices = [min(asset.prices(model)[0]) for asset in assets if isinstance(asset, Grid)]
    return min(prices, default=0.0)
