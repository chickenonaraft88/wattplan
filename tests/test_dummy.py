from datetime import timedelta

from test_solax_modbus_solis import START, at, hand_plan

from wattplan.executors.dummy import describe
from wattplan.plugins import EXECUTOR_GROUP, available


def test_describes_each_mode():
    plan = hand_plan([(0.5, 0, 1.5, 0), (1, 0, 0, 1.5), (1, 0, 0, 0), (1, 0, 0, 1)])
    assert describe(plan, at(0)).startswith("Would charge to 6.50 kWh at 3.00 kW, 01:00-01:30")
    assert describe(plan, at(1)).startswith("Would export down to 5.00 kWh")
    assert describe(plan, at(2)).startswith("Would hold at 5.00 kWh")
    assert describe(plan, at(3)).startswith("Would self-use, not below 4.00 kWh")
    assert describe(plan, START - timedelta(hours=1)).startswith("No plan covers now")


def test_is_registered():
    assert "dummy" in available(EXECUTOR_GROUP)
