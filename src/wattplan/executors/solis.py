"""Decide what a Solis hybrid inverter should be set to, from a plan.

This is the pure half of the Solis executor: given the plan, the time and the
battery's live charge, it returns the settings the inverter should have now.
Writing them (through wills106's SolaX Modbus integration in Home Assistant)
is the integration's job. Call ``decide`` every minute or so and write only
what changed.

It targets Solis firmware without a timed-charge target (anything but FB00).
That firmware runs a timed window at a set current until the window ends, so
the executor keeps one window covering the current slot and stops it itself
once the plan's target charge is reached.

Not yet tested on hardware:
- HOLD is a timed charge window at 0 A, which should stop the battery
  discharging while the home runs from the grid.
- The storage mode written is "Self-Use", which allows timed windows and grid
  charging.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo

from ..contract import BatteryAction, BatteryMode, Plan, battery_actions
from .base import Capabilities

SELF_USE_MODE = "Self-Use"
NO_WINDOW = (time(0, 0), time(0, 0))


@dataclass(frozen=True)
class SolisConfig:
    """The inverter and battery facts the executor needs."""

    battery_voltage: float  # nominal; turns kW into the amps Solis is set in
    max_charge_current_a: float
    max_discharge_current_a: float
    timezone: str = "Europe/London"  # the inverter's clock
    battery: str = "battery"  # the battery asset's name in the plan
    margin_kwh: float = 0.1  # how close to a target counts as reaching it


@dataclass(frozen=True)
class SolisSettings:
    """Everything the executor sets on the inverter.

    Windows are in the inverter's local time. A window of 00:00–00:00 is off.
    """

    storage_mode: str
    charge_window: tuple[time, time]
    discharge_window: tuple[time, time]
    charge_current_a: float
    discharge_current_a: float
    reason: str


CAPABILITIES = Capabilities(
    can_force_charge=True,
    can_force_export=True,
    can_hold=True,
    max_charge_windows=3,
    max_discharge_windows=3,
)


def decide(plan: Plan, now: datetime, soc_kwh: float, config: SolisConfig) -> SolisSettings:
    """The settings the inverter should have at ``now``."""
    slot = plan.slot_at(now)
    if slot is None:
        return _self_use("No plan covers now")
    action = battery_actions(plan, config.battery)[slot]
    zone = ZoneInfo(config.timezone)
    window = _window(action, zone)
    target, margin = action.target_soc_kwh, config.margin_kwh

    if action.mode is BatteryMode.CHARGE:
        if soc_kwh < target - margin:
            amps = _amps(action.power_kw, config, config.max_charge_current_a)
            return _settings(charge=window, charge_a=amps, reason=f"Charge to {target:.1f} kWh")
        return _hold(window, f"Reached the charge target of {target:.1f} kWh")

    if action.mode is BatteryMode.EXPORT:
        if soc_kwh > target + margin:
            amps = _amps(action.power_kw, config, config.max_discharge_current_a)
            return _settings(
                discharge=window, discharge_a=amps, reason=f"Export down to {target:.1f} kWh"
            )
        return _hold(window, f"Reached the export target of {target:.1f} kWh")

    if action.mode is BatteryMode.HOLD:
        return _hold(window, "Hold: the grid is cheaper than the battery now")

    # Self-use. Where the plan covers only part of the home from the battery,
    # stop once the planned share is used, and keep the rest for later.
    discharging = action.floor_soc_kwh < plan.asset(config.battery).series["start_soc_kwh"][slot]
    if discharging and soc_kwh <= action.floor_soc_kwh:
        return _hold(window, f"Keep {action.floor_soc_kwh:.1f} kWh for later")
    return _self_use("Self-use")


def _window(action: BatteryAction, zone: ZoneInfo) -> tuple[time, time]:
    """The slot in local time. Solis windows can't run to midnight, so end at 23:59."""
    start = action.start.astimezone(zone)
    end = action.end.astimezone(zone)
    if end.date() != start.date() or end.time() == time(0, 0):
        end_time = time(23, 59)
    else:
        end_time = end.time().replace(second=0, microsecond=0)
    return start.time().replace(second=0, microsecond=0), end_time


def _amps(power_kw: float, config: SolisConfig, limit: float) -> float:
    return round(min(power_kw * 1000 / config.battery_voltage, limit), 1)


def _settings(
    *,
    reason: str,
    charge: tuple[time, time] = NO_WINDOW,
    discharge: tuple[time, time] = NO_WINDOW,
    charge_a: float = 0.0,
    discharge_a: float = 0.0,
) -> SolisSettings:
    return SolisSettings(SELF_USE_MODE, charge, discharge, charge_a, discharge_a, reason)


def _hold(window: tuple[time, time], reason: str) -> SolisSettings:
    return _settings(charge=window, charge_a=0.0, reason=reason)


def _self_use(reason: str) -> SolisSettings:
    return _settings(reason=reason)


__all__ = ["CAPABILITIES", "SolisConfig", "SolisSettings", "decide"]
