"""Tariffs from BottlecapDave's Octopus Energy integration (domain ``octopus_energy``).

Its rate event entities, such as
``event.octopus_energy_electricity_<serial>_<mpan>_current_day_rates`` and the
``_next_day_rates`` and ``_previous_day_rates`` ones (with ``_export`` before
``_current`` for export), carry a ``rates`` attribute: a list of
``{"start", "end", "value_inc_vat"}`` with prices in pounds per kWh.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from ..model import Horizon, PlanningError
from ..timeseries import when

DAY_HOURS = 24


def prices(
    rates: Iterable[Mapping[str, Any]], horizon: Horizon, *, repeat_days: int = 2
) -> list[float]:
    """The price in pence per kWh for each slot.

    Each slot takes the rate covering its start. Where no rate is known yet,
    as for tomorrow before Octopus publishes it, the slot takes the rate from
    the same time a day earlier, then two days earlier, up to ``repeat_days``.
    Pass every rates attribute you have (previous, current and next day).
    """
    known = sorted(
        (when(rate["start"]), when(rate["end"]), 100 * float(rate["value_inc_vat"]))
        for rate in rates
    )
    out = []
    for slot in range(horizon.slots):
        start = horizon.slot_start(slot)
        for back in range(repeat_days + 1):
            price = _covering(known, start.timestamp() - back * DAY_HOURS * 3600)
            if price is not None:
                out.append(price)
                break
        else:
            raise PlanningError(f"No rate known for {start.isoformat()} or the days before it")
    return out


def known_until(rates: Iterable[Mapping[str, Any]]) -> datetime | None:
    """When the last known rate ends."""
    return max((when(rate["end"]) for rate in rates), default=None)


def _covering(known: list[tuple[datetime, datetime, float]], moment: float) -> float | None:
    for start, end, price in known:
        if start.timestamp() <= moment < end.timestamp():
            return price
    return None
