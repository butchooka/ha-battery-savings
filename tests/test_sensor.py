"""Test the sensors with real statistics of the recorder."""

import pytest

from homeassistant.components.sensor import ATTR_STATE_CLASS
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .common import (
    CHARGE,
    CHARGE_DAY,
    DISCHARGE,
    DISCHARGE_DAY,
    battery,
    import_energy,
    import_house,
    import_mean,
    installation,
    number,
    setup_entry,
)


async def test_example_month(house: HomeAssistant) -> None:
    """Test April by hand, it has 30 identical days."""
    hass = house
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    assert number(hass, "sensor.garage_charged_last_month") == pytest.approx(45)
    assert number(hass, "sensor.garage_discharged_last_month") == pytest.approx(30)
    assert number(hass, "sensor.garage_loss_last_month") == pytest.approx(15)
    assert number(hass, "sensor.garage_efficiency_last_month") == pytest.approx(
        66.66667
    )
    # 30 kWh x 0.30 - 45 kWh x 0.08
    assert number(hass, "sensor.garage_savings_last_month") == pytest.approx(5.40)

    assert number(hass, "sensor.house_total_savings_last_month") == pytest.approx(20.28)
    assert number(hass, "sensor.house_solar_savings_last_month") == pytest.approx(14.88)
    assert number(hass, "sensor.house_self_sufficiency_last_month") == pytest.approx(
        37.5
    )
    assert number(
        hass, "sensor.house_self_sufficiency_without_last_month"
    ) == pytest.approx(16.66667)
    assert number(hass, "sensor.house_self_consumption_last_month") == pytest.approx(
        57.5
    )
    assert number(
        hass, "sensor.house_self_consumption_without_last_month"
    ) == pytest.approx(20)
    assert number(hass, "sensor.house_buy_price") == 0.30
    assert number(hass, "sensor.house_sell_price") == 0.08
    assert number(hass, "sensor.house_minimum_efficiency") == pytest.approx(26.66667)


KINDS = ("total", "daily", "power", "signed")


@pytest.mark.parametrize("kind", KINDS)
async def test_every_kind_of_meter_gives_the_same_result(
    house: HomeAssistant, kind: str
) -> None:
    """Test a total, a meter with a daily reset, a power, and one with a sign."""
    hass = house
    await import_house(hass, battery=False)
    data = {}
    if kind == "power":
        await import_mean(hass, CHARGE, CHARGE_DAY)
        await import_mean(hass, DISCHARGE, DISCHARGE_DAY)
    elif kind == "signed":
        # Discharging is positive for this device.
        await import_mean(
            hass,
            "sensor.example_battery_power",
            lambda moment: DISCHARGE_DAY(moment) - CHARGE_DAY(moment),
        )
        data = {
            "meters": "signed",
            "power": "sensor.example_battery_power",
            "power_sign": "discharging",
        }
    else:
        reset = kind == "daily"
        await import_energy(
            hass, CHARGE, CHARGE_DAY, unit="Wh", factor=1000, daily_reset=reset
        )
        await import_energy(hass, DISCHARGE, DISCHARGE_DAY, daily_reset=reset)

    await setup_entry(hass, installation(battery(**data)))
    # March has 31 days, April 30, and there are 19.5 days in May: at 14:00, charging
    # is done, but discharging has not started yet.
    assert number(hass, "sensor.garage_charged_total") == pytest.approx(81 * 1.5)
    assert number(hass, "sensor.garage_discharged_total") == pytest.approx(80 * 1.0)
    assert number(hass, "sensor.garage_savings_total") == pytest.approx(
        80 * 0.30 - 81 * 1.5 * 0.08
    )
    assert number(hass, "sensor.garage_efficiency_last_month") == pytest.approx(
        66.66667
    )


async def test_sensors_have_no_state_class(house: HomeAssistant) -> None:
    """Test that the recorder does not create statistics for the sensors."""
    hass = house
    await import_house(hass)
    await setup_entry(hass, installation(battery(capacity=2.0)))
    states = [
        state
        for state in hass.states.async_all("sensor")
        if state.entity_id.startswith(("sensor.garage_", "sensor.house_"))
    ]
    assert len(states) == 4 * 5 + 1 + 4 * 6 + 3
    assert not any(ATTR_STATE_CLASS in state.attributes for state in states)
