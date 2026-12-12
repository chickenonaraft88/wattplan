"""Solar forecasts from the Solcast PV Forecast integration (domain ``solcast_solar``).

Its forecast sensors, such as ``sensor.solcast_pv_forecast_forecast_today``
and ``_forecast_tomorrow``, carry a ``detailedForecast`` attribute: a list of
``{"period_start", "pv_estimate", "pv_estimate10", "pv_estimate90"}``, each
the average kW over the half hour from ``period_start``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import timedelta
from typing import Any

from ..model import Horizon
from ..timeseries import overlap, when


def generation(
    periods: Iterable[Mapping[str, Any]],
    horizon: Horizon,
    *,
    estimate: str = "pv_estimate",
    period_minutes: int = 30,
) -> list[float]:
    """Generation in kWh for each slot.

    ``estimate`` picks the median (``pv_estimate``) or a cautious
    (``pv_estimate10``) or hopeful (``pv_estimate90``) forecast. Slots the
    forecast doesn't reach get nothing, which plans cautiously.
    """
    length = timedelta(minutes=period_minutes)
    kwh = [0.0] * horizon.slots
    for period in periods:
        start = when(period["period_start"])
        kw = float(period.get(estimate) or 0.0)
        for slot in range(horizon.slots):
            shared = overlap(
                start, start + length, horizon.slot_start(slot), horizon.slot_start(slot + 1)
            )
            kwh[slot] += kw * shared.total_seconds() / 3600
    return kwh
