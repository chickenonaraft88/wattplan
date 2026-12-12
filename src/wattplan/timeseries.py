"""Small helpers for turning timed data into per-slot series."""

from __future__ import annotations

from datetime import datetime, timedelta

from .model import PlanningError


def when(value: datetime | str) -> datetime:
    """A timezone-aware datetime from a datetime or an ISO 8601 string."""
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise PlanningError(f"Time without a timezone: {value}")
    return moment


def overlap(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> timedelta:
    """How long two periods overlap."""
    return max(timedelta(0), min(a1, b1) - max(a0, b0))
