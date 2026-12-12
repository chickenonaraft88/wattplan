"""What every executor shares.

An executor carries a plan out on real hardware. It sees only the published
``Plan`` (see ``wattplan.contract``), exactly as an executor in another
package or another program would, so the built-in ones prove the contract is
enough.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Capabilities:
    """What an executor can make its hardware do, so plans stay achievable.

    Executors work these out from the hardware where they can (see
    ``SolisFeatures.capabilities``). The planner doesn't use them yet.
    """

    can_force_charge: bool = True
    can_force_export: bool = True
    can_hold: bool = True
    max_charge_windows: int | None = None
    max_discharge_windows: int | None = None
