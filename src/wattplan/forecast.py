"""Forecasts wattplan makes itself, from history any energy meter provides."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from .model import Horizon, PlanningError

DAY = timedelta(days=1)


def load(
    readings: Iterable[tuple[datetime, float]],
    horizon: Horizon,
    *,
    days: int = 7,
) -> list[float]:
    """Use in kWh for each slot: the average of the same slot on previous days.

    ``readings`` are (time, value) from a cumulative energy meter, such as a
    house-load total. A drop in value is taken as the meter resetting, as
    daily meters do at midnight. Each slot uses as many of the previous
    ``days`` as the readings cover; a slot with none raises ``PlanningError``.
    """
    points = _running_total(readings)
    forecast = []
    for slot in range(horizon.slots):
        start, end = horizon.slot_start(slot), horizon.slot_start(slot + 1)
        samples = []
        for back in range(1, days + 1):
            if end - back * DAY > horizon.start:
                continue  # not over yet when planning starts
            used = _used(points, start - back * DAY, end - back * DAY)
            if used is not None:
                samples.append(used)
        if not samples:
            raise PlanningError(f"No load history for the time of {start.isoformat()}")
        forecast.append(sum(samples) / len(samples))
    return forecast


def _running_total(readings: Iterable[tuple[datetime, float]]) -> list[tuple[datetime, float]]:
    """Readings as a total that never falls, so resets don't look like negative use."""
    points: list[tuple[datetime, float]] = []
    total = 0.0
    previous: float | None = None
    for moment, value in sorted(readings, key=lambda r: r[0]):
        if previous is not None:
            total += value - previous if value >= previous else value
        previous = value
        points.append((moment, total))
    return points


def _used(points: Sequence[tuple[datetime, float]], start: datetime, end: datetime) -> float | None:
    """Energy used between two times, interpolated, or None if readings don't span them."""
    if len(points) < 2 or start < points[0][0] or end > points[-1][0]:
        return None
    return _at(points, end) - _at(points, start)


def _at(points: Sequence[tuple[datetime, float]], moment: datetime) -> float:
    for (t0, v0), (t1, v1) in zip(points, points[1:], strict=False):
        if t0 <= moment <= t1:
            return v1 if t1 == t0 else v0 + (v1 - v0) * ((moment - t0) / (t1 - t0))
    raise ValueError(moment)
