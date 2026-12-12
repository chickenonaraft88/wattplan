from datetime import UTC, datetime, time, timedelta

import pytest

from wattplan import Horizon, plan
from wattplan.assets import Battery, Grid, Load, Solar
from wattplan.contract import AssetPlan, BatteryMode, Plan, battery_actions
from wattplan.executors.solis import NO_WINDOW, SolisConfig, decide

# 13 Dec is GMT, so local time matches UTC; summer tests set their own start.
START = datetime(2026, 12, 13, 1, 0, tzinfo=UTC)
CONFIG = SolisConfig(battery_voltage=50, max_charge_current_a=60, max_discharge_current_a=60)


def hand_plan(slots, start=START):
    """A plan built from (load, solar, charge, discharge) per slot, starting at 5 kWh."""
    soc, starts, ends = 5.0, [], []
    for _, _, charge, discharge in slots:
        starts.append(soc)
        soc += charge - discharge
        ends.append(soc)
    column = lambda i: [float(s[i]) for s in slots]  # noqa: E731
    return Plan(
        created=start,
        start=start,
        slot_minutes=30,
        slots=len(slots),
        cost_p=0.0,
        assets=[
            AssetPlan("load", "load", {"use_kwh": column(0)}),
            AssetPlan("solar", "solar", {"generate_kwh": column(1)}),
            AssetPlan(
                "battery",
                "battery",
                {
                    "charge_kwh": column(2),
                    "discharge_kwh": column(3),
                    "start_soc_kwh": starts,
                    "soc_kwh": ends,
                },
            ),
        ],
    )


def at(slot, minutes=5, start=START):
    return start + timedelta(minutes=30 * slot + minutes)


def test_actions_follow_flows_against_the_home():
    actions = battery_actions(
        hand_plan(
            [
                (0.5, 0.0, 1.5, 0.0),  # charging beyond any surplus: from the grid
                (0.5, 0.0, 0.0, 2.0),  # discharging beyond the shortfall: export
                (0.5, 0.0, 0.0, 0.0),  # idle through a shortfall: hold
                (0.5, 0.0, 0.0, 0.5),  # covering the home: self-use
                (0.2, 1.0, 0.8, 0.0),  # storing solar surplus: self-use
            ]
        )
    )
    assert [a.mode for a in actions] == [
        BatteryMode.CHARGE,
        BatteryMode.EXPORT,
        BatteryMode.HOLD,
        BatteryMode.SELF_USE,
        BatteryMode.SELF_USE,
    ]
    assert actions[0].power_kw == pytest.approx(3.0)
    assert actions[0].target_soc_kwh == pytest.approx(6.5)
    assert actions[1].power_kw == pytest.approx(4.0)


def test_charge_sets_a_window_for_the_slot_at_the_planned_current():
    settings = decide(hand_plan([(0.5, 0, 1.5, 0)]), at(0), soc_kwh=5.0, config=CONFIG)
    assert settings.charge_window == (time(1, 0), time(1, 30))
    assert settings.charge_current_a == pytest.approx(60.0)  # 3 kW at 50 V
    assert settings.discharge_window == NO_WINDOW


def test_charge_stops_at_the_target():
    settings = decide(hand_plan([(0.5, 0, 1.5, 0)]), at(0, 25), soc_kwh=6.5, config=CONFIG)
    assert settings.charge_current_a == 0.0
    assert settings.charge_window == (time(1, 0), time(1, 30))  # held, not discharging
    assert "target" in settings.reason


def test_current_is_capped():
    config = SolisConfig(battery_voltage=50, max_charge_current_a=40, max_discharge_current_a=40)
    settings = decide(hand_plan([(0.5, 0, 1.5, 0)]), at(0), soc_kwh=5.0, config=config)
    assert settings.charge_current_a == 40.0


def test_export_sets_a_discharge_window_and_stops_at_the_target():
    exporting = hand_plan([(0.5, 0, 0, 2.0)])
    settings = decide(exporting, at(0), soc_kwh=5.0, config=CONFIG)
    assert settings.discharge_window == (time(1, 0), time(1, 30))
    assert settings.discharge_current_a == pytest.approx(60.0)  # 4 kW capped at 60 A
    done = decide(exporting, at(0, 25), soc_kwh=3.0, config=CONFIG)
    assert done.discharge_window == NO_WINDOW
    assert done.charge_current_a == 0.0 and done.charge_window != NO_WINDOW


def test_hold_is_a_zero_amp_charge_window():
    settings = decide(hand_plan([(0.5, 0, 0, 0)]), at(0), soc_kwh=5.0, config=CONFIG)
    assert settings.charge_window == (time(1, 0), time(1, 30))
    assert settings.charge_current_a == 0.0


def test_self_use_holds_once_the_planned_share_is_used():
    partial = hand_plan([(1.0, 0, 0, 0.4)])  # battery covers 0.4 of 1.0 kWh
    assert decide(partial, at(0), soc_kwh=5.0, config=CONFIG).charge_window == NO_WINDOW
    held = decide(partial, at(0, 20), soc_kwh=4.6, config=CONFIG)
    assert held.charge_window != NO_WINDOW and held.charge_current_a == 0.0


def test_self_use_storing_solar_is_never_held():
    sunny = hand_plan([(0.2, 1.0, 0.8, 0)])
    settings = decide(sunny, at(0), soc_kwh=5.0, config=CONFIG)
    assert settings.charge_window == NO_WINDOW and settings.discharge_window == NO_WINDOW


def test_outside_the_plan_falls_back_to_self_use():
    settings = decide(hand_plan([(0.5, 0, 1.5, 0)]), at(3), soc_kwh=5.0, config=CONFIG)
    assert settings.charge_window == NO_WINDOW and settings.discharge_window == NO_WINDOW
    assert settings.reason == "No plan covers now"


def test_windows_are_in_local_time_and_never_reach_midnight():
    summer = datetime(2026, 7, 1, 22, 30, tzinfo=UTC)  # 23:30 BST
    settings = decide(hand_plan([(0.5, 0, 1.5, 0)], start=summer), at(0, start=summer), 5.0, CONFIG)
    assert settings.charge_window == (time(23, 30), time(23, 59))


def test_a_solved_plan_drives_the_executor():
    horizon = Horizon(START, slots=8)
    prices = [7.0] * 4 + [30.0] * 4
    result = plan(
        horizon,
        [
            Load([0.5] * 8),
            Solar([0.0] * 8),
            Grid(prices, [0.0] * 8),
            Battery(capacity_kwh=10, soc_kwh=1, max_charge_kw=3, max_discharge_kw=3),
        ],
    )
    # Any two of the four cheap slots will do, so find the ones it chose.
    actions = battery_actions(result)
    charging = [i for i, a in enumerate(actions) if a.mode is BatteryMode.CHARGE]
    assert charging and max(charging) < 4
    slot = charging[0]
    soc = actions[slot].target_soc_kwh - 1.0
    assert decide(result, at(slot), soc_kwh=soc, config=CONFIG).charge_current_a > 0
    late = decide(result, at(6), soc_kwh=5.0, config=CONFIG)
    assert late.charge_window == NO_WINDOW  # dear slots: self-use
