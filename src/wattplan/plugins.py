"""Find asset and executor plugins, built in or from other packages.

A package adds a plugin by declaring an entry point, for example in its
pyproject.toml::

    [project.entry-points."wattplan.assets"]
    hot_water = "wattplan_hot_water:HotWater"
"""

from __future__ import annotations

from importlib.metadata import entry_points

ASSET_GROUP = "wattplan.assets"
EXECUTOR_GROUP = "wattplan.executors"


def available(group: str) -> dict[str, type]:
    """Every plugin registered in a group, by name."""
    return {point.name: point.load() for point in entry_points(group=group)}
