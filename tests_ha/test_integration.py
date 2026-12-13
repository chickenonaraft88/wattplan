"""Set up wattplan against fake SolaX Modbus, Octopus Energy and meter entities."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.wattplan.const import (
    CONF_CAPACITY_KWH,
    CONF_IMPORT_RATES,
    CONF_LOAD_ENERGY,
    CONF_SOLAX_ENTRY,
    DOMAIN,
)

HUB = "Solis"
RATES = "event.octopus_energy_electricity_s_m_current_day_rates"
METER = "sensor.solis_house_load_total"

# Older (non-FB00) firmware: three windows and one update button per window.
WINDOW_KEYS = [
    f"timed_{kind}_{edge}_{unit}{suffix}"
    for kind in ("charge", "discharge")
    for edge in ("start", "end")
    for unit in ("hours", "minutes")
    for suffix in ("", "_2", "_3")
]
NUMBERS = {
    **dict.fromkeys(WINDOW_KEYS, "0"),
    "timed_charge_current": "0",
    "timed_discharge_current": "0",
}
SENSORS = {
    "battery_soc": "50",
    "battery_voltage": "50",
    "bms_battery_charge_limit": "60",
    "bms_battery_discharge_limit": "60",
}
BUTTONS = [
    "update_charge_discharge_times",
    "update_charge_discharge_times_2",
    "update_charge_discharge_times_3",
]


def add_solax(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain="solax_modbus", title="Solis", data={"name": HUB})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    def add(platform: str, key: str, state: str | None) -> None:
        e = registry.async_get_or_create(
            platform,
            "solax_modbus",
            f"{HUB}_{key}",
            config_entry=entry,
            suggested_object_id=f"renamed_{key}",  # found by key, not by name
        )
        if state is not None:
            hass.states.async_set(e.entity_id, state)

    for key, state in NUMBERS.items():
        add("number", key, state)
    for key, state in SENSORS.items():
        add("sensor", key, state)
    add("select", "energy_storage_control_switch", "Self-Use")
    for key in BUTTONS:
        add("button", key, "unknown")
    return entry


def add_rates(hass: HomeAssistant) -> None:
    """Cheap now, dear for the next two days."""
    now = dt_util.utcnow()
    start = now.replace(minute=30 if now.minute >= 30 else 0, second=0, microsecond=0)
    rates = [
        {
            "start": start + timedelta(minutes=30 * n),
            "end": start + timedelta(minutes=30 * (n + 1)),
            "value_inc_vat": 0.05 if n == 0 else 0.30,
        }
        for n in range(96)
    ]
    hass.states.async_set(RATES, "unknown", {"rates": rates})


def meter_history(*_args, **_kwargs):
    """Seven days of a meter using 0.25 kWh per half hour, as 5-minute statistics."""
    now = dt_util.utcnow()
    rows = []
    for n in range(7 * 24 * 12 + 24):
        end = now - timedelta(minutes=5 * n)
        rows.append(
            {
                "start": (end - timedelta(minutes=5)).timestamp(),
                "end": end.timestamp(),
                "sum": 1000 - n * 0.25 / 6,
            }
        )
    return {METER: rows[::-1]}


class FakeRecorder:
    """Stands in for the recorder: the tests feed statistics directly."""

    def __init__(self, hass):
        self.hass = hass

    async def async_add_executor_job(self, func, *args):
        return await self.hass.async_add_executor_job(func, *args)


@pytest.fixture
async def setup(hass: HomeAssistant, freezer):
    # 01:40 GMT: the current slot is 01:30-02:00 local time.
    freezer.move_to("2026-12-13T01:40:00+00:00")
    await hass.config.async_set_time_zone("Europe/London")
    solax = add_solax(hass)
    add_rates(hass)
    calls = {
        (domain, service): async_mock_service(hass, domain, service)
        for domain, service in [
            # Not switch services: older firmware has no window switches, and
            # wattplan's own Control switch must still work.
            ("select", "select_option"),
            ("button", "press"),
        ]
    }
    calls[("number", "set_value")] = numbers = []

    async def set_value(call):
        """Like a SolaX Modbus number: remember the value written."""
        numbers.append(call)
        hass.states.async_set(call.data["entity_id"], str(call.data["value"]))

    hass.services.async_register("number", "set_value", set_value)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_SOLAX_ENTRY: solax.entry_id,
            CONF_CAPACITY_KWH: 10.0,
            CONF_IMPORT_RATES: [RATES],
            CONF_LOAD_ENERGY: METER,
        },
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.wattplan.coordinator.statistics_during_period", meter_history),
        patch("custom_components.wattplan.coordinator.get_instance", FakeRecorder),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry, calls


def by_key(hass, calls):
    """Writes made, by SolaX Modbus key."""
    registry = er.async_get(hass)
    out = {}
    for call in calls:
        unique_id = registry.async_get(call.data["entity_id"]).unique_id
        out[unique_id.removeprefix(f"{HUB}_")] = call.data.get("value", call.data.get("option"))
    return out


async def test_plans_and_publishes_without_touching_the_inverter(hass, setup):
    _, calls = setup
    action = hass.states.get("sensor.wattplan_battery_action")
    assert action.state == "charge"  # the cheap slot is now
    assert float(hass.states.get("sensor.wattplan_planned_cost").state) > 0
    assert len(hass.states.get("sensor.wattplan_planned_cost").attributes["slots"]) == 96
    assert hass.states.get("switch.wattplan_control").state == "off"
    assert not any(calls.values())


async def test_control_charges_now_and_clears_windows_when_switched_off(hass, setup):
    _, calls = setup
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wattplan_control"}, blocking=True
    )
    numbers = by_key(hass, calls[("number", "set_value")])
    assert (numbers["timed_charge_start_hours"], numbers["timed_charge_start_minutes"]) == (1, 30)
    assert (numbers["timed_charge_end_hours"], numbers["timed_charge_end_minutes"]) == (2, 0)
    assert numbers["timed_charge_current"] == pytest.approx(60.0)  # 3 kW at 50 V
    assert [c.data["entity_id"] for c in calls[("button", "press")]] == [
        f"button.renamed_{key}" for key in BUTTONS
    ]  # first run writes everything

    for call_list in calls.values():
        call_list.clear()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wattplan_control"}, blocking=True
    )
    numbers = by_key(hass, calls[("number", "set_value")])
    assert numbers == {
        "timed_charge_current": 0.0,
        "timed_charge_start_hours": 0,
        "timed_charge_start_minutes": 0,
        "timed_charge_end_hours": 0,  # end minutes were already 0
    }
    assert [c.data["entity_id"] for c in calls[("button", "press")]] == [
        "button.renamed_update_charge_discharge_times"  # only window 1 changed
    ]
    action = hass.states.get("sensor.wattplan_battery_action")
    assert action.attributes["controlling"] is False
    assert action.attributes["executor_reason"] == "Control switched off"


async def test_config_flow_refuses_a_hub_without_timed_charge(hass):
    other = MockConfigEntry(domain="solax_modbus", title="Other", data={"name": "Other"})
    other.add_to_hass(hass)
    solax = add_solax(hass)
    form = {CONF_CAPACITY_KWH: 10.0, CONF_IMPORT_RATES: [RATES], CONF_LOAD_ENERGY: METER}

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**form, CONF_SOLAX_ENTRY: other.entry_id}
    )
    assert result["errors"] == {CONF_SOLAX_ENTRY: "no_timed_charge"}

    with patch("custom_components.wattplan.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**form, CONF_SOLAX_ENTRY: solax.entry_id}
        )
    assert result["type"] == "create_entry"
    assert result["title"] == "Solis"


async def test_config_flow_needs_a_solax_modbus_hub(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "abort"
    assert result["reason"] == "no_solax_modbus"


async def test_control_lets_go_of_an_out_of_date_plan(hass, setup, freezer):
    entry, calls = setup
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wattplan_control"}, blocking=True
    )
    hass.states.async_set(RATES, "unknown", {"rates": []})  # planning now fails
    freezer.tick(timedelta(minutes=31))
    await entry.runtime_data.coordinator.async_refresh()
    await entry.runtime_data.tick()
    assert hass.states.get("sensor.wattplan_battery_action").state == "unavailable"
    assert entry.runtime_data.bridge.settings.reason.startswith("The plan is out of date")
    numbers = by_key(hass, calls[("number", "set_value")][-5:])
    assert numbers["timed_charge_current"] == 0.0
