"""Test the what-if calculation."""

from typing import Any

import pytest

from custom_components.battery_savings.const import DOMAIN
from custom_components.battery_savings.simulate import Battery, Prices, simulate
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .common import battery, booking, import_house, installation, setup_entry


async def run(hass: HomeAssistant, entry_id: str, **data: Any) -> dict[str, Any]:
    """Call the action."""
    return await hass.services.async_call(
        DOMAIN,
        "simulate",
        {"config_entry_id": entry_id, **data},
        blocking=True,
        return_response=True,
    )


def test_ideal_battery() -> None:
    """Test a small and a large battery with two days of surplus."""
    net = [-3.0, 2.0, -1.0, 4.0]
    prices = Prices([0.30] * 4, [0.10] * 4)
    # The small one is full after 1 kWh, both days.
    small = Battery(capacity=1.0, efficiency=1.0, power=5.0)
    assert simulate(net, prices, small) == pytest.approx(2 * (0.30 - 0.10))
    # The large one takes everything, and delivers it on the second day.
    large = Battery(capacity=10.0, efficiency=1.0, power=5.0)
    assert simulate(net, prices, large) == pytest.approx(4 * 0.30 - 4 * 0.10)
    # Half of the energy is lost.
    lossy = Battery(capacity=10.0, efficiency=0.5, power=5.0)
    assert simulate(net, prices, lossy) == pytest.approx(2 * 0.30 - 4 * 0.10)
    # Only 0.5 kWh per hour fit through the cable.
    weak = Battery(capacity=10.0, efficiency=1.0, power=0.5)
    assert simulate(net, prices, weak) == pytest.approx(0.30 - 0.10)
    assert simulate(net, prices, Battery(0.0, 1.0, 5.0)) == 0


async def test_other_prices(house: HomeAssistant) -> None:
    """Test that other prices are calculated exactly."""
    hass = house
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)
    result = await run(hass, entry.entry_id, buy_price=0.50, sell_price=0.0)
    saved = 80 * 0.30 - 81 * 1.5 * 0.08
    assert result == {
        "from": "2026-03-01",
        "days": 81,
        "currency": "EUR",
        "efficiency": pytest.approx(65.8),
        "savings": pytest.approx(saved, abs=0.01),
        "expected_savings": pytest.approx(80 * 0.50),
        "difference": pytest.approx(40 - saved, abs=0.01),
    }
    # Without a change, there is no difference.
    result = await run(hass, entry.entry_id)
    assert result["difference"] == 0


async def test_other_capacity(house: HomeAssistant) -> None:
    """Test a larger battery, and a sale."""
    hass = house
    await import_house(hass)
    entry = installation(
        battery(capacity=1.5), booking("2026-03-01", "purchase", "battery", 100)
    )
    await setup_entry(hass, entry)
    larger = await run(hass, entry.entry_id, capacity=3.0)
    assert larger["difference"] > 0
    # There are only 3.2 kWh of surplus per day, so even more brings nothing.
    largest = await run(hass, entry.entry_id, capacity=30.0)
    assert largest["difference"] < 3.2 / 1.5 * larger["savings"]
    nothing = await run(hass, entry.entry_id, capacity=0.0, sale_value=60)
    assert nothing["difference"] < 0
    saved = 80 * 0.30 - 81 * 1.5 * 0.08
    assert nothing["balance_after_sale"] == pytest.approx(saved - 100 + 60, abs=0.01)


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ({"capacity": 5}, "simulation_needs_capacity"),
        ({"sale_value": 5}, "sale_needs_purchase"),
    ],
)
async def test_missing_configuration(
    house: HomeAssistant, data: dict[str, Any], key: str
) -> None:
    """Test that the action explains what it needs."""
    hass = house
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)
    with pytest.raises(ServiceValidationError) as error:
        await run(hass, entry.entry_id, **data)
    assert error.value.translation_key == key
    with pytest.raises(ServiceValidationError) as error:
        await run(hass, "unknown")
    assert error.value.translation_key == "entry_not_loaded"


async def test_missing_meters(instance: HomeAssistant) -> None:
    """Test an installation without grid meters."""
    hass = instance
    await import_house(hass)
    entry = installation(battery(), source="manual")
    await setup_entry(hass, entry)
    with pytest.raises(ServiceValidationError) as error:
        await run(hass, entry.entry_id, buy_price=1)
    assert error.value.translation_key == "simulation_needs_meters"
