from datetime import UTC, datetime, timedelta

import pytest

from wattplan import Horizon, PlanningError
from wattplan.forecast import load
from wattplan.sources import octopus_energy, solcast_solar

START = datetime(2026, 12, 13, 0, 0, tzinfo=UTC)


def rate(start, hours, pounds):
    return {"start": start, "end": start + timedelta(hours=hours), "value_inc_vat": pounds}


def test_octopus_rates_become_pence_per_slot():
    rates = [rate(START, 1, 0.1), rate(START + timedelta(hours=1), 1, 0.3)]
    prices = octopus_energy.prices(rates, Horizon(START, slots=4))
    assert prices == pytest.approx([10, 10, 30, 30])


def test_octopus_rates_accept_iso_strings():
    rates = [
        {
            "start": "2026-12-13T00:00:00+00:00",
            "end": "2026-12-13T00:30:00+00:00",
            "value_inc_vat": 0.25,
        }
    ]
    assert octopus_energy.prices(rates, Horizon(START, slots=1)) == pytest.approx([25])


def test_octopus_fills_unpublished_slots_from_the_day_before():
    rates = [rate(START, 24, 0.2)]
    prices = octopus_energy.prices(rates, Horizon(START + timedelta(hours=23), slots=4))
    assert prices == pytest.approx([20] * 4)
    assert octopus_energy.known_until(rates) == START + timedelta(days=1)


def test_octopus_refuses_slots_with_no_rate_nearby():
    with pytest.raises(PlanningError, match="No rate"):
        octopus_energy.prices([rate(START, 1, 0.1)], Horizon(START + timedelta(days=5), slots=1))


def test_solcast_kw_becomes_kwh_per_slot():
    periods = [
        {"period_start": START, "pv_estimate": 2.0, "pv_estimate10": 1.0},
        {"period_start": START + timedelta(minutes=30), "pv_estimate": 4.0},
    ]
    horizon = Horizon(START, slots=2, slot_minutes=60)
    assert solcast_solar.generation(periods, horizon) == pytest.approx([3.0, 0.0])
    assert solcast_solar.generation(periods, horizon, estimate="pv_estimate10")[0] == 0.5


def meter(days, kwh_per_slot=0.25, reset_daily=False):
    """Half-hourly readings of a cumulative meter over the days before START.

    A daily meter is read just before it resets at midnight, then reads 0.
    """
    readings = []
    for n in range(days * 48 + 1):
        moment = START - timedelta(minutes=30 * (days * 48 - n))
        total = n * kwh_per_slot
        if reset_daily:
            day_total = total % (48 * kwh_per_slot)
            if day_total == 0 and n:
                readings.append((moment - timedelta(seconds=1), 48 * kwh_per_slot))
            total = day_total
        readings.append((moment, total))
    return readings


def test_load_forecast_averages_the_same_slot_on_previous_days():
    readings = meter(7)
    # Make each 00:00-00:30 on the previous day use an extra 1 kWh.
    bumped = [
        (t, v + (1 if t >= START - timedelta(hours=23, minutes=30) else 0)) for t, v in readings
    ]
    forecast = load(bumped, Horizon(START, slots=2))
    assert forecast[0] == pytest.approx(0.25 + 1 / 7)
    assert forecast[1] == pytest.approx(0.25)


def test_load_forecast_survives_daily_resets():
    forecast = load(meter(3, reset_daily=True), Horizon(START, slots=48))
    assert forecast == pytest.approx([0.25] * 48)


def test_load_forecast_needs_history():
    with pytest.raises(PlanningError, match="No load history"):
        load([], Horizon(START, slots=1))
