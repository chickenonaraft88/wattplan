"""Tests that run the integration inside Home Assistant's test harness.

They need pytest-homeassistant-custom-component, which pins its own Home
Assistant, so they run apart from the main suite: see the CI workflow.
"""

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations, hass):
    # wattplan depends on the recorder. HA's recorder fixture can't be built
    # with this harness (mock autospec evaluates a TYPE_CHECKING-only
    # annotation), so count it as loaded; the tests fake the statistics.
    hass.config.components.add("recorder")
    yield
