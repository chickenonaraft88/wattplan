from datetime import UTC, datetime, time, timedelta

import pytest

from wattplan import Horizon, plan
from wattplan.assets import Battery, Grid, Load, Solar
from wattplan.contract import AssetPlan, BatteryMode, Plan, battery_actions
from wattplan.executors.solax_modbus_solis import (
    NO_WINDOW,
    SolisConfig,
    SolisFeatures,
    SolisState,
    Write,
    decide,
    entity_keys,
    pending,
    writes,
)

# 13 Dec is GMT, so local time matches UTC; summer tests set their own start.
START = datetime(2026, 12, 13, 1, 0, tzinfo=UTC)
CONFIG = SolisConfig()


def state(soc_kwh, limit_a=60.0):
    return SolisState(
        soc_kwh=soc_kwh,
        capacity_kwh=10.0,
        battery_voltage=50.0,
        charge_limit_a=limit_a,
        discharge_limit_a=limit_a,
    )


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
    settings = decide(hand_plan([(0.5, 0, 1.5, 0)]), at(0), state(5.0), CONFIG)
    assert settings.charge_window == (time(1, 0), time(1, 30))
    assert settings.charge_current_a == pytest.approx(60.0)  # 3 kW at 50 V
    assert settings.discharge_window == NO_WINDOW


def test_charge_stops_at_the_target():
    settings = decide(hand_plan([(0.5, 0, 1.5, 0)]), at(0, 25), state(6.5), CONFIG)
    assert settings.charge_current_a == 0.0
    assert settings.charge_window == (time(1, 0), time(1, 30))  # held, not discharging
    assert "target" in settings.reason


def test_current_is_capped_by_the_battery_and_by_config():
    charging = hand_plan([(0.5, 0, 1.5, 0)])
    assert decide(charging, at(0), state(5.0, limit_a=40), CONFIG).charge_current_a == 40.0
    capped = SolisConfig(max_charge_a=25)
    assert decide(charging, at(0), state(5.0), capped).charge_current_a == 25.0


def test_export_sets_a_discharge_window_and_stops_at_the_target():
    exporting = hand_plan([(0.5, 0, 0, 2.0)])
    settings = decide(exporting, at(0), state(5.0), CONFIG)
    assert settings.discharge_window == (time(1, 0), time(1, 30))
    assert settings.discharge_current_a == pytest.approx(60.0)  # 4 kW capped at 60 A
    done = decide(exporting, at(0, 25), state(3.0), CONFIG)
    assert done.discharge_window == NO_WINDOW
    assert done.charge_current_a == 0.0 and done.charge_window != NO_WINDOW


def test_hold_is_a_zero_amp_charge_window():
    settings = decide(hand_plan([(0.5, 0, 0, 0)]), at(0), state(5.0), CONFIG)
    assert settings.charge_window == (time(1, 0), time(1, 30))
    assert settings.charge_current_a == 0.0


def test_self_use_holds_once_the_planned_share_is_used():
    partial = hand_plan([(1.0, 0, 0, 0.4)])  # battery covers 0.4 of 1.0 kWh
    assert decide(partial, at(0), state(5.0), CONFIG).charge_window == NO_WINDOW
    held = decide(partial, at(0, 20), state(4.6), CONFIG)
    assert held.charge_window != NO_WINDOW and held.charge_current_a == 0.0


def test_self_use_storing_solar_is_never_held():
    sunny = hand_plan([(0.2, 1.0, 0.8, 0)])
    settings = decide(sunny, at(0), state(5.0), CONFIG)
    assert settings.charge_window == NO_WINDOW and settings.discharge_window == NO_WINDOW


def test_outside_the_plan_falls_back_to_self_use():
    settings = decide(hand_plan([(0.5, 0, 1.5, 0)]), at(3), state(5.0), CONFIG)
    assert settings.charge_window == NO_WINDOW and settings.discharge_window == NO_WINDOW
    assert settings.reason == "No plan covers now"


def test_windows_are_in_local_time_and_never_reach_midnight():
    summer = datetime(2026, 7, 1, 22, 30, tzinfo=UTC)  # 23:30 BST
    settings = decide(
        hand_plan([(0.5, 0, 1.5, 0)], start=summer), at(0, start=summer), state(5.0), CONFIG
    )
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
    assert decide(result, at(slot), state(soc), CONFIG).charge_current_a > 0
    late = decide(result, at(6), state(5.0), CONFIG)
    assert late.charge_window == NO_WINDOW  # dear slots: self-use


OLD_KEYS = {
    "timed_charge_current",
    "timed_discharge_current",
    "energy_storage_control_switch",
    *(f"timed_{k}_start_hours{s}" for k in ("charge", "discharge") for s in ("", "_2", "_3")),
    "update_charge_discharge_times",
    "update_charge_discharge_times_2",
    "update_charge_discharge_times_3",
}
FB00_KEYS = {
    "timed_charge_current",
    "timed_discharge_current",
    "energy_storage_control_switch",
    "timed_charge_soc",
    "timed_discharge_soc",
    "update_charge_times",
    "update_discharge_times",
    *(
        f"timed_{k}_start_hours{s}"
        for k in ("charge", "discharge")
        for s in ("", "_2", "_3", "_4", "_5", "_6")
    ),
    *(f"timed_{k}_slot_{n}_enable" for k in ("charge", "discharge") for n in range(1, 7)),
}


def test_detects_older_firmware():
    features = SolisFeatures.detect(OLD_KEYS)
    assert (features.charge_windows, features.discharge_windows) == (3, 3)
    assert not features.separate_update_buttons
    assert not features.target_soc and not features.window_enable_switches


def test_detects_fb00_firmware():
    features = SolisFeatures.detect(FB00_KEYS)
    assert (features.charge_windows, features.discharge_windows) == (6, 6)
    assert features.separate_update_buttons and features.target_soc
    assert features.window_enable_switches
    assert features.capabilities().max_charge_windows == 6


def test_detection_refuses_entities_without_timed_controls():
    with pytest.raises(ValueError, match="no timed charge"):
        SolisFeatures.detect({"battery_soc"})


def charge_settings():
    return decide(hand_plan([(0.5, 0, 1.5, 0)]), at(0), state(5.0), CONFIG)


def test_older_firmware_writes_window_one_clears_the_rest_then_presses_update():
    out = writes(charge_settings(), SolisFeatures.detect(OLD_KEYS))
    numbers = {w.key: w.value for w in out if w.platform == "number"}
    assert numbers["timed_charge_start_hours"] == 1
    assert numbers["timed_charge_end_minutes"] == 30
    assert numbers["timed_charge_current"] == pytest.approx(60.0)
    assert numbers["timed_charge_start_hours_2"] == 0 and numbers["timed_charge_end_hours_3"] == 0
    assert numbers["timed_discharge_end_hours"] == 0
    assert "timed_charge_soc" not in numbers
    assert Write("select", "energy_storage_control_switch", "Self-Use") in out
    buttons = [w.key for w in out if w.platform == "button"]
    assert buttons == [
        "update_charge_discharge_times",
        "update_charge_discharge_times_2",
        "update_charge_discharge_times_3",
    ]
    last_number = max(i for i, w in enumerate(out) if w.platform == "number")
    assert last_number < min(i for i, w in enumerate(out) if w.platform == "button")


def test_fb00_also_sets_targets_and_enable_switches():
    out = writes(charge_settings(), SolisFeatures.detect(FB00_KEYS))
    values = {w.key: w.value for w in out}
    assert values["timed_charge_soc"] == 65  # 6.5 of 10 kWh
    assert values["timed_charge_slot_1_enable"] is True
    assert values["timed_charge_slot_2_enable"] is False
    assert values["timed_discharge_slot_1_enable"] is False  # no discharge window now
    buttons = [w.key for w in out if w.platform == "button"]
    assert "update_charge_times" in buttons and "update_discharge_times_6" in buttons
    assert "update_charge_discharge_times" not in buttons


def test_entity_keys_strip_the_hub_name_whatever_the_entity_is_called():
    keys = entity_keys(
        ["Solis_timed_charge_current", "Solis.battery_soc", "Other_battery_soc"], "Solis"
    )
    assert keys == {
        "timed_charge_current": "Solis_timed_charge_current",
        "battery_soc": "Solis.battery_soc",
    }


def test_pending_skips_values_already_set_and_presses_only_changed_windows():
    wanted = writes(charge_settings(), SolisFeatures.detect(OLD_KEYS))
    current = {w.key: w.value for w in wanted if w.platform != "button"}
    assert pending(wanted, current) == []

    current["timed_charge_current"] = "0.0"  # states arrive as strings
    current["timed_discharge_end_minutes_2"] = 15
    out = pending(wanted, current)
    assert [w.key for w in out] == [
        "timed_charge_current",
        "timed_discharge_end_minutes_2",
        "update_charge_discharge_times_2",  # the current goes straight to the inverter
    ]
    assert pending(wanted, current, force=True) == wanted


def test_pending_treats_unknown_values_as_changed():
    wanted = writes(charge_settings(), SolisFeatures.detect(FB00_KEYS))
    current = {w.key: w.value for w in wanted if w.platform != "button"}
    current["timed_charge_start_hours"] = None
    assert [w.key for w in pending(wanted, current)] == [
        "timed_charge_start_hours",
        "update_charge_times",
    ]
