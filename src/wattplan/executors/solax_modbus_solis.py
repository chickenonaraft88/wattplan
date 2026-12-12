"""Drive a Solis hybrid inverter through wills106's SolaX Modbus integration.

Named for the integration (domain ``solax_modbus``) and its Solis plugin,
whose entity keys this uses. This is the half with no Home Assistant code:

1. ``SolisFeatures.detect`` works out what this inverter supports from the
   SolaX Modbus entity keys that exist (each entity's unique id ends in its key).
2. ``decide`` takes the plan, the time and the live state and returns the
   settings the inverter should have now.
3. ``writes`` turns those settings into writes, keyed by SolaX Modbus key.

4. ``entity_keys`` and ``pending`` help the HA side map keys to entities and
   skip writes that would change nothing.

The HA integration only reads and writes entities and calls these every
minute or so.

The executor keeps timed window 1 covering the current slot and clears every
other window. Firmware without a timed-charge target (anything but FB00) runs
a window at a set current until it ends, so the executor stops it itself once
the plan's target charge is reached, much as Predbat does. Where the inverter
has a target (FB00), that is set too, so it also stops by itself.

Fail-safe: nothing here latches. If Home Assistant stops, the window ends with
its slot and the inverter goes back to self-use. Solis windows repeat daily,
though, so the last window set will recur at the same time each day until
something clears it.

Not yet tested on hardware: hold is a timed charge window at 0 A, which should
stop the battery discharging while the home runs from the grid.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

from ..contract import BatteryAction, BatteryMode, Plan, battery_actions
from .base import Capabilities

SELF_USE_MODE = "Self-Use"
NO_WINDOW = (time(0, 0), time(0, 0))
MAX_WINDOWS = 6  # FB00 has six of each; older firmware three


@dataclass(frozen=True)
class SolisFeatures:
    """What this inverter's SolaX Modbus entities let the executor do."""

    charge_windows: int
    discharge_windows: int
    separate_update_buttons: bool  # FB00: one button for charge, one for discharge
    window_enable_switches: bool  # FB00: each window has an enable switch
    target_soc: bool  # FB00: a window can stop at a charge level by itself

    @classmethod
    def detect(cls, keys: Collection[str]) -> SolisFeatures:
        """Work out the features from the SolaX Modbus keys that exist."""
        keys = set(keys)
        if "timed_charge_current" not in keys or "timed_charge_start_hours" not in keys:
            raise ValueError("These SolaX Modbus entities have no timed charge controls")

        def count(prefix: str) -> int:
            names = [f"{prefix}_start_hours"] + [
                f"{prefix}_start_hours_{n}" for n in range(2, MAX_WINDOWS + 1)
            ]
            return sum(1 for name in names if name in keys)

        return cls(
            charge_windows=count("timed_charge"),
            discharge_windows=count("timed_discharge"),
            separate_update_buttons="update_charge_times" in keys,
            window_enable_switches="timed_charge_slot_1_enable" in keys,
            target_soc="timed_charge_soc" in keys,
        )

    def capabilities(self) -> Capabilities:
        return Capabilities(
            can_force_charge=True,
            can_force_export=self.discharge_windows > 0,
            can_hold=True,
            max_charge_windows=self.charge_windows,
            max_discharge_windows=self.discharge_windows,
        )


@dataclass(frozen=True)
class SolisState:
    """The live readings ``decide`` needs, from the inverter's sensors."""

    soc_kwh: float
    capacity_kwh: float
    battery_voltage: float  # sensor key battery_voltage
    charge_limit_a: float  # the battery's own limit: bms_battery_charge_limit
    discharge_limit_a: float  # bms_battery_discharge_limit


@dataclass(frozen=True)
class SolisConfig:
    """Optional settings. Everything else is detected or read live."""

    timezone: str = "Europe/London"  # the inverter's clock; HA passes its own
    battery: str = "battery"  # the battery asset's name in the plan
    margin_kwh: float = 0.1  # how close to a target counts as reaching it
    max_charge_a: float | None = None  # a lower cap than the battery's own
    max_discharge_a: float | None = None


@dataclass(frozen=True)
class SolisSettings:
    """What the executor wants window 1 and the storage mode to be.

    Windows are in the inverter's local time. A window of 00:00-00:00 is off.
    Target charge levels are percentages, used only where the inverter has them.
    """

    storage_mode: str
    charge_window: tuple[time, time]
    discharge_window: tuple[time, time]
    charge_current_a: float
    discharge_current_a: float
    charge_target_pct: int
    discharge_target_pct: int
    reason: str


@dataclass(frozen=True)
class Write:
    """One change to make, by SolaX Modbus key. Buttons are pressed in order."""

    platform: Literal["number", "select", "switch", "button"]
    key: str
    value: float | str | bool | None = None


def decide(plan: Plan, now: datetime, state: SolisState, config: SolisConfig) -> SolisSettings:
    """The settings the inverter should have at ``now``."""
    slot = plan.slot_at(now)
    if slot is None:
        return self_use("No plan covers now")
    action = battery_actions(plan, config.battery)[slot]
    window = _window(action, ZoneInfo(config.timezone))
    target, margin, soc = action.target_soc_kwh, config.margin_kwh, state.soc_kwh
    target_pct = _pct(target, state.capacity_kwh)

    if action.mode is BatteryMode.CHARGE:
        if soc < target - margin:
            amps = _amps(
                action.power_kw, state.battery_voltage, state.charge_limit_a, config.max_charge_a
            )
            return _settings(
                charge=window,
                charge_a=amps,
                charge_pct=target_pct,
                reason=f"Charge to {target:.1f} kWh",
            )
        return _hold(window, f"Reached the charge target of {target:.1f} kWh")

    if action.mode is BatteryMode.EXPORT:
        if soc > target + margin:
            amps = _amps(
                action.power_kw,
                state.battery_voltage,
                state.discharge_limit_a,
                config.max_discharge_a,
            )
            return _settings(
                discharge=window,
                discharge_a=amps,
                discharge_pct=target_pct,
                reason=f"Export down to {target:.1f} kWh",
            )
        return _hold(window, f"Reached the export target of {target:.1f} kWh")

    if action.mode is BatteryMode.HOLD:
        return _hold(window, "Hold: the grid is cheaper than the battery now")

    # Self-use. Where the plan covers only part of the home from the battery,
    # stop once the planned share is used, and keep the rest for later.
    start_soc = plan.asset(config.battery).series["start_soc_kwh"][slot]
    if action.floor_soc_kwh < start_soc and soc <= action.floor_soc_kwh:
        return _hold(window, f"Keep {action.floor_soc_kwh:.1f} kWh for later")
    return self_use("Self-use")


def writes(settings: SolisSettings, features: SolisFeatures) -> list[Write]:
    """The writes that put these settings on the inverter.

    Window times are held in Home Assistant until an update button sends
    them, so the numbers come before the buttons. Every window but the first
    is cleared, so old schedules can't interfere.
    """
    out: list[Write] = [Write("select", "energy_storage_control_switch", settings.storage_mode)]
    for kind, window, current, pct, count in (
        (
            "charge",
            settings.charge_window,
            settings.charge_current_a,
            settings.charge_target_pct,
            features.charge_windows,
        ),
        (
            "discharge",
            settings.discharge_window,
            settings.discharge_current_a,
            settings.discharge_target_pct,
            features.discharge_windows,
        ),
    ):
        out.append(Write("number", f"timed_{kind}_current", current))
        if features.target_soc:
            out.append(Write("number", f"timed_{kind}_soc", pct))
        for n in range(1, count + 1):
            start, end = window if n == 1 else NO_WINDOW
            suffix = "" if n == 1 else f"_{n}"
            out += [
                Write("number", f"timed_{kind}_start_hours{suffix}", start.hour),
                Write("number", f"timed_{kind}_start_minutes{suffix}", start.minute),
                Write("number", f"timed_{kind}_end_hours{suffix}", end.hour),
                Write("number", f"timed_{kind}_end_minutes{suffix}", end.minute),
            ]
            if features.window_enable_switches:
                on = n == 1 and window != NO_WINDOW
                out.append(Write("switch", f"timed_{kind}_slot_{n}_enable", on))
        if features.separate_update_buttons:
            out += [
                Write("button", f"update_{kind}_times" + ("" if n == 1 else f"_{n}"))
                for n in range(1, count + 1)
            ]
    if not features.separate_update_buttons:
        windows = max(features.charge_windows, features.discharge_windows)
        out += [
            Write("button", "update_charge_discharge_times" + ("" if n == 1 else f"_{n}"))
            for n in range(1, windows + 1)
        ]
    return out


def entity_keys(unique_ids: Iterable[str], hub_name: str) -> dict[str, str]:
    """Map each SolaX Modbus key to its entity's unique id, for one hub.

    SolaX Modbus gives every entity the unique id ``<hub name>_<key>`` (some
    older entities use a dot), so this survives entities being renamed.
    """
    out: dict[str, str] = {}
    for unique_id in unique_ids:
        for separator in ("_", "."):
            prefix = hub_name + separator
            if unique_id.startswith(prefix):
                out.setdefault(unique_id[len(prefix) :], unique_id)
    return out


def pending(
    wanted: Iterable[Write], current: Mapping[str, object], *, force: bool = False
) -> list[Write]:
    """The writes that would change something, given current values by key.

    A value that is unknown counts as different. Window times are only held
    in Home Assistant until an update button sends them, so a button is
    pressed only when a window it sends has changed. ``force`` keeps every
    write, for the first run after starting.
    """
    wanted = list(wanted)
    if force:
        return wanted
    changed = {w.key for w in wanted if w.platform != "button" and _differs(w, current.get(w.key))}
    out = []
    for w in wanted:
        if w.platform == "button":
            if changed & set(_sent_by(w.key)):
                out.append(w)
        elif w.key in changed:
            out.append(w)
    return out


def _differs(write: Write, value: object) -> bool:
    if value is None:
        return True
    if write.platform == "number":
        try:
            return abs(float(value) - float(write.value)) > 0.05  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return True
    return value != write.value


def _sent_by(button: str) -> list[str]:
    """The window time keys an update button sends to the inverter."""
    base, _, n = button.rpartition("_")
    if not n.isdigit():
        base, n = button, ""
    suffix = f"_{n}" if n else ""
    kinds = {
        "update_charge_times": ["charge"],
        "update_discharge_times": ["discharge"],
        "update_charge_discharge_times": ["charge", "discharge"],
    }.get(base, [])
    return [
        f"timed_{kind}_{edge}_{unit}{suffix}"
        for kind in kinds
        for edge in ("start", "end")
        for unit in ("hours", "minutes")
    ]


def _window(action: BatteryAction, zone: ZoneInfo) -> tuple[time, time]:
    """The slot in local time. Solis windows can't run to midnight, so end at 23:59."""
    start = action.start.astimezone(zone)
    end = action.end.astimezone(zone)
    if end.date() != start.date() or end.time() == time(0, 0):
        end_time = time(23, 59)
    else:
        end_time = end.time().replace(second=0, microsecond=0)
    return start.time().replace(second=0, microsecond=0), end_time


def _amps(power_kw: float, voltage: float, battery_limit: float, cap: float | None) -> float:
    limit = battery_limit if cap is None else min(battery_limit, cap)
    return round(min(power_kw * 1000 / voltage, limit), 1)


def _pct(kwh: float, capacity_kwh: float) -> int:
    """A charge level as the whole percentage Solis takes, kept within its 10-100% range."""
    return max(10, min(100, round(100 * kwh / capacity_kwh)))


def _settings(
    *,
    reason: str,
    charge: tuple[time, time] = NO_WINDOW,
    discharge: tuple[time, time] = NO_WINDOW,
    charge_a: float = 0.0,
    discharge_a: float = 0.0,
    charge_pct: int = 100,
    discharge_pct: int = 10,
) -> SolisSettings:
    return SolisSettings(
        SELF_USE_MODE, charge, discharge, charge_a, discharge_a, charge_pct, discharge_pct, reason
    )


def _hold(window: tuple[time, time], reason: str) -> SolisSettings:
    return _settings(charge=window, charge_a=0.0, reason=reason)


def self_use(reason: str) -> SolisSettings:
    """Self-use with every window cleared: what to leave behind when stopping."""
    return _settings(reason=reason)


__all__ = [
    "SolisConfig",
    "SolisFeatures",
    "SolisSettings",
    "SolisState",
    "Write",
    "decide",
    "entity_keys",
    "pending",
    "self_use",
    "writes",
]
