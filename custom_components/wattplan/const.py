"""Constants for the wattplan integration."""

from datetime import timedelta

DOMAIN = "wattplan"

# Config entry keys
CONF_SOLAX_ENTRY = "solax_modbus_entry"
CONF_CAPACITY_KWH = "battery_capacity_kwh"
CONF_RESERVE_PCT = "battery_reserve_pct"
CONF_WEAR_COST_P = "battery_wear_cost_p"
CONF_IMPORT_RATES = "import_rates"
CONF_EXPORT_RATES = "export_rates"
CONF_LOAD_ENERGY = "load_energy"
CONF_SOLAR_FORECAST = "solar_forecast"

DEFAULT_RESERVE_PCT = 10
DEFAULT_WEAR_COST_P = 1.0

PLAN_INTERVAL = timedelta(minutes=5)
CONTROL_INTERVAL = timedelta(minutes=1)
PLAN_MAX_AGE = timedelta(minutes=30)  # older than this, stop following it
LOAD_FORECAST_MAX_AGE = timedelta(hours=1)
MIN_SLOTS = 48  # plan at least a day ahead, repeating known prices if needed
MAX_SLOTS = 96
