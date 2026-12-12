"""The interface every executor implements.

An executor carries a plan out on real hardware. It sees only the published
``Plan`` (see ``wattplan.contract``), exactly as an executor in another
package or another program would, so the built-in ones prove the contract is
enough.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ..contract import Plan


@dataclass(frozen=True)
class Capabilities:
    """What an executor can make its hardware do, so plans stay achievable.

    Not used by the planner yet: the first executor (Solis) will decide which
    fields it needs, such as a limit on timed charge windows.
    """

    can_force_charge: bool = True
    can_force_export: bool = True
    can_hold: bool = True
    max_charge_windows: int | None = None
    max_discharge_windows: int | None = None


@runtime_checkable
class Executor(Protocol):
    name: str

    def capabilities(self) -> Capabilities: ...

    async def apply(self, plan: Plan) -> None: ...
