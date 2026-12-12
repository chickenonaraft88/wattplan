import time
from datetime import UTC, datetime

import pytest

from wattplan import Horizon, PlanningError, plan
from wattplan.assets import Battery, Grid, Load, Solar
from wattplan.plugins import ASSET_GROUP, available

START = datetime(2026, 12, 13, tzinfo=UTC)
TOL = 1e-6


def battery(**overrides):
    values = dict(capacity_kwh=10, soc_kwh=0, max_charge_kw=4, max_discharge_kw=4)
    values.update(overrides)
    return Battery(**values)


def two_price_day(slots=8, cheap=7.0, dear=30.0):
    """Cheap first half, dear second half."""
    return [cheap] * (slots // 2) + [dear] * (slots - slots // 2)


def test_without_a_battery_the_grid_covers_load_net_of_solar():
    horizon = Horizon(START, slots=4)
    result = plan(
        horizon,
        [Load([1, 1, 1, 1]), Solar([0, 0.5, 2, 0]), Grid([10] * 4, [5] * 4)],
    )
    grid = result.asset("grid").series
    assert grid["import_kwh"] == pytest.approx([1, 0.5, 0, 1])
    assert grid["export_kwh"] == pytest.approx([0, 0, 1, 0])
    assert result.cost_p == pytest.approx(25 - 5)


def test_battery_charges_cheap_and_discharges_dear():
    horizon = Horizon(START, slots=8)
    prices = two_price_day()
    assets = [Load([1] * 8), Grid(prices, [0] * 8), battery()]
    result = plan(horizon, assets)
    bat = result.asset("battery").series
    assert sum(bat["charge_kwh"][:4]) > 3
    assert sum(bat["discharge_kwh"][4:]) == pytest.approx(4)  # covers all dear load
    assert result.cost_p < sum(prices)  # better than no battery


def test_energy_balances_and_limits_hold_in_every_slot():
    horizon = Horizon(START, slots=8)
    load, sun = [0.6, 0.8, 1.2, 0.4, 0.3, 1.5, 2.0, 0.9], [0, 0, 1, 3, 2.5, 0.5, 0, 0]
    bat = battery(capacity_kwh=5, soc_kwh=2, reserve_kwh=1, max_charge_kw=3)
    result = plan(horizon, [Load(load), Solar(sun), Grid(two_price_day(), [4] * 8), bat])
    g, b = result.asset("grid").series, result.asset("battery").series
    for s in range(8):
        supplied = g["import_kwh"][s] - g["export_kwh"][s] + sun[s]
        supplied += b["discharge_kwh"][s] - b["charge_kwh"][s]
        assert supplied == pytest.approx(load[s], abs=TOL)
        assert 1 - TOL <= b["soc_kwh"][s] <= 5 + TOL
        assert b["charge_kwh"][s] <= 3 * 0.5 + TOL


def test_never_imports_and_exports_at_once_when_export_pays_more():
    horizon = Horizon(START, slots=4)
    result = plan(horizon, [Load([0.5] * 4), Grid([10] * 4, [15] * 4)])
    g = result.asset("grid").series
    for imported, exported in zip(g["import_kwh"], g["export_kwh"], strict=True):
        assert min(imported, exported) == pytest.approx(0, abs=TOL)


def test_a_high_wear_cost_leaves_the_battery_alone():
    horizon = Horizon(START, slots=8)
    assets = [Load([1] * 8), Grid(two_price_day(), [0] * 8), battery(wear_cost_p=50)]
    bat = plan(horizon, assets).asset("battery").series
    assert sum(bat["discharge_kwh"]) == pytest.approx(0, abs=TOL)


def test_inputs_must_cover_the_horizon():
    with pytest.raises(PlanningError, match="3 values for 4 slots"):
        plan(Horizon(START, slots=4), [Load([1, 1, 1]), Grid([10] * 4, [0] * 4)])


def test_plan_serialises_with_its_contract_version():
    result = plan(Horizon(START, slots=2), [Load([1, 1]), Grid([10, 10], [0, 0])])
    data = result.to_dict()
    assert data["version"] == "0.1"
    assert data["start"] == START.isoformat()
    assert data["assets"][1]["series"]["import_kwh"] == pytest.approx([1, 1])


def test_a_two_day_plan_is_fast():
    slots = 96
    prices = [7.0 if s % 48 < 12 else 30.0 for s in range(slots)]
    assets = [
        Load([0.4] * slots),
        Solar([0.0] * slots),
        Grid(prices, [15.0 if s % 48 > 34 else 4.0 for s in range(slots)]),
        battery(capacity_kwh=16, max_charge_kw=5, max_discharge_kw=5, wear_cost_p=3),
    ]
    began = time.perf_counter()
    plan(Horizon(START, slots=slots), assets)
    assert time.perf_counter() - began < 1.0


def test_built_in_assets_are_registered_as_plugins():
    assert {"battery", "grid", "load", "solar"} <= set(available(ASSET_GROUP))
