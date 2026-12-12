"""Re-plan every few minutes from live state, prices and forecasts."""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from wattplan import Horizon, Plan, PlanningError, plan
from wattplan.assets import Battery, Grid, Load, Solar
from wattplan.forecast import load
from wattplan.sources import octopus_energy, solcast_solar

from .const import (
    CONF_CAPACITY_KWH,
    CONF_EXPORT_RATES,
    CONF_IMPORT_RATES,
    CONF_LOAD_ENERGY,
    CONF_RESERVE_PCT,
    CONF_SOLAR_FORECAST,
    CONF_WEAR_COST_P,
    DEFAULT_RESERVE_PCT,
    DEFAULT_WEAR_COST_P,
    DOMAIN,
    LOAD_FORECAST_MAX_AGE,
    MAX_SLOTS,
    MIN_SLOTS,
    PLAN_INTERVAL,
)
from .solax_modbus_solis import SolisBridge

_LOGGER = logging.getLogger(__name__)
SLOT = timedelta(minutes=30)
HISTORY_DAYS = 7


class WattplanCoordinator(DataUpdateCoordinator[Plan]):
    """Holds the latest plan."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, bridge: SolisBridge) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=PLAN_INTERVAL
        )
        self.bridge = bridge
        self._load_history: list[tuple[datetime, float]] = []
        self._load_fetched: datetime | None = None

    async def _async_update_data(self) -> Plan:
        data = self.config_entry.data
        now = dt_util.utcnow()
        live = self.bridge.state()
        if live is None:
            raise UpdateFailed("Inverter readings are unavailable")

        import_rates = self._attribute_lists(data[CONF_IMPORT_RATES], "rates")
        if not import_rates:
            raise UpdateFailed("No import rates from Octopus Energy yet")
        export_rates = self._attribute_lists(data.get(CONF_EXPORT_RATES, []), "rates")
        solar_periods = self._attribute_lists(data.get(CONF_SOLAR_FORECAST, []), "detailedForecast")
        horizon = _horizon(now, octopus_energy.known_until(import_rates))
        history = await self._history(data[CONF_LOAD_ENERGY], now)

        capacity = data[CONF_CAPACITY_KWH]
        reserve_pct = self.bridge.reserve_pct()
        if reserve_pct is None:
            reserve_pct = data.get(CONF_RESERVE_PCT, DEFAULT_RESERVE_PCT)
        voltage = live.battery_voltage

        def solve() -> Plan:
            # Only part of the current slot is left.
            left = (horizon.slot_start(1) - now) / SLOT
            use = load(history, horizon, days=HISTORY_DAYS)
            solar = solcast_solar.generation(solar_periods, horizon)
            use[0] *= left
            solar[0] *= left
            assets = [
                Grid(
                    import_price_p=octopus_energy.prices(import_rates, horizon),
                    export_price_p=(
                        octopus_energy.prices(export_rates, horizon)
                        if export_rates
                        else [0.0] * horizon.slots
                    ),
                ),
                Load(use),
                Solar(solar),
                Battery(
                    capacity_kwh=capacity,
                    soc_kwh=live.soc_kwh,
                    max_charge_kw=live.charge_limit_a * voltage / 1000,
                    max_discharge_kw=live.discharge_limit_a * voltage / 1000,
                    reserve_kwh=capacity * reserve_pct / 100,
                    wear_cost_p=data.get(CONF_WEAR_COST_P, DEFAULT_WEAR_COST_P),
                ),
            ]
            return plan(horizon, assets, now=now)

        try:
            return await self.hass.async_add_executor_job(solve)
        except PlanningError as err:
            raise UpdateFailed(str(err)) from err

    def _attribute_lists(self, entity_ids: list[str], attribute: str) -> list[dict[str, Any]]:
        """One attribute's lists from several entities, joined."""
        out: list[dict[str, Any]] = []
        for entity_id in entity_ids:
            state = self.hass.states.get(entity_id)
            if state is not None:
                out.extend(state.attributes.get(attribute) or [])
        return out

    async def _history(self, entity_id: str, now: datetime) -> list[tuple[datetime, float]]:
        """The load meter's 5-minute statistics, refreshed at most hourly."""
        if self._load_fetched and now - self._load_fetched < LOAD_FORECAST_MAX_AGE:
            return self._load_history
        start = now - timedelta(days=HISTORY_DAYS, hours=1)
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start,
            now,
            {entity_id},
            "5minute",
            None,
            {"sum"},
        )
        rows = stats.get(entity_id, [])
        self._load_history = [
            (datetime.fromtimestamp(row["end"], UTC), row["sum"])
            for row in rows
            if row.get("sum") is not None
        ]
        self._load_fetched = now
        return self._load_history


def _horizon(now: datetime, known_until: datetime | None) -> Horizon:
    """From the current slot to the last known price, within MIN and MAX slots."""
    start = now.replace(minute=30 if now.minute >= 30 else 0, second=0, microsecond=0)
    known = math.ceil((known_until - start) / SLOT) if known_until else 0
    return Horizon(start, slots=max(MIN_SLOTS, min(MAX_SLOTS, known)))
