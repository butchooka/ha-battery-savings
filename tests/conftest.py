"""Fixtures for the Battery Savings tests."""

from collections.abc import AsyncGenerator

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.components.recorder import Recorder
from homeassistant.core import HomeAssistant

from .common import NOW, energy_sources, set_dashboard


@pytest.fixture
async def instance(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> AsyncGenerator[HomeAssistant]:
    """Return a Home Assistant with a recorder, in Germany, at a fixed time."""
    await hass.config.async_update(
        time_zone="Europe/Berlin", currency="EUR", language="en"
    )
    freezer.move_to(NOW.replace(second=10))
    yield hass


@pytest.fixture
async def house(instance: HomeAssistant) -> HomeAssistant:
    """Return a Home Assistant whose energy dashboard knows the house."""
    await set_dashboard(instance, energy_sources())
    return instance
