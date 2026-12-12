"""wattplan for Home Assistant.

A thin layer over the wattplan package: it reads Home Assistant entities as
inputs and publishes the plan. All planning lives in the package, which has
no Home Assistant imports. Not functional yet.
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

DOMAIN = "wattplan"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    return True
