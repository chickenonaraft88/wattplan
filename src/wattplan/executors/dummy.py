"""An executor that controls nothing: for debugging.

It says what a real executor would do now, from the plan alone. It reads
nothing and writes nothing.
"""

from __future__ import annotations

from datetime import datetime

from ..contract import BatteryMode, Plan, battery_actions


def describe(plan: Plan, now: datetime, battery: str = "battery") -> str:
    """What the plan has the battery doing now, in words."""
    slot = plan.slot_at(now)
    if slot is None:
        return "No plan covers now: would leave the battery in self-use"
    action = battery_actions(plan, battery)[slot]
    window = f"{action.start:%H:%M}-{action.end:%H:%M} UTC"
    match action.mode:
        case BatteryMode.CHARGE:
            return (
                f"Would charge to {action.target_soc_kwh:.2f} kWh "
                f"at {action.power_kw:.2f} kW, {window}"
            )
        case BatteryMode.EXPORT:
            return (
                f"Would export down to {action.target_soc_kwh:.2f} kWh "
                f"at {action.power_kw:.2f} kW, {window}"
            )
        case BatteryMode.HOLD:
            return f"Would hold at {action.floor_soc_kwh:.2f} kWh, {window}"
        case _:
            return f"Would self-use, not below {action.floor_soc_kwh:.2f} kWh, {window}"


__all__ = ["describe"]
