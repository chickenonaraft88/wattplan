# wattplan

Plans home energy, and leaves control to others.

wattplan takes prices, forecasts and the current state of your battery and
works out the cheapest plan for every half-hour. Battery and solar come
first; EV, heat pump and hot water will follow. It never touches your
inverter: separate **executors** carry the plan out, through a documented
plan format.

> **Status:** early. The planning core works for battery, solar and grid. The
> Home Assistant integration plans from Octopus Energy rates, Solcast and
> your home's energy history, and can drive a Solis inverter through SolaX
> Modbus. It has not run on real hardware yet. Install it through HACS by adding
> this repository as a custom repository (integration).

## Using the core

```python
from datetime import UTC, datetime

from wattplan import Horizon, plan
from wattplan.assets import Battery, Grid, Load, Solar

horizon = Horizon(datetime(2026, 12, 13, tzinfo=UTC), slots=48)  # 24 hours
result = plan(
    horizon,
    [
        Load(load_forecast_kwh),
        Solar(solar_forecast_kwh),
        Grid(import_prices_p, export_prices_p),
        Battery(capacity_kwh=10, soc_kwh=4, max_charge_kw=5, max_discharge_kw=5, wear_cost_p=3),
    ],
)
result.asset("battery").series["soc_kwh"]  # target charge at the end of each slot
```

See [docs/design.md](docs/design.md) for how it works and why.

## Development

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format .
```
