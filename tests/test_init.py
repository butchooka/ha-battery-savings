"""Test the start, changes from outside, and messages to the user."""

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest

from custom_components.battery_savings.const import DOMAIN
from custom_components.battery_savings.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.recorder.statistics import async_list_statistic_ids
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    EVENT_HOMEASSISTANT_STARTED,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.recorder import get_instance

from .common import (
    CHARGE,
    CHARGE_DAY,
    DISCHARGE,
    DISCHARGE_DAY,
    NOW,
    battery,
    booking,
    energy_sources,
    import_energy,
    import_house,
    import_mean,
    installation,
    new_hour,
    number,
    settle,
    setup_entry,
)

SAVINGS = "sensor.garage_savings_last_month"


async def change_dashboard(hass: HomeAssistant, **grid: Any) -> None:
    """Change the grid connection in the energy dashboard."""
    manager = await async_get_manager(hass)
    await manager.async_update({"energy_sources": energy_sources(**grid)})  # type: ignore[typeddict-item]
    await settle(hass)


def issues(hass: HomeAssistant) -> dict[str, dict[str, str] | None]:
    """Return the own issues without the ID of the battery."""
    return {
        str(issue.translation_key): issue.translation_placeholders
        for (domain, _), issue in ir.async_get(hass).issues.items()
        if domain == DOMAIN
    }


async def test_nothing_is_calculated_before_the_start(house: HomeAssistant) -> None:
    """Test the start of Home Assistant, when the price is not available yet."""
    hass = house
    await import_house(hass)
    price = {"number_energy_price": None, "entity_energy_price": "input_number.price"}
    await change_dashboard(hass, **price)
    hass.set_state(CoreState.not_running)
    entry = installation(battery())
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    state = hass.states.get(SAVINGS)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE
    # An early event of the recorder does not start the calculation either.
    await new_hour(hass)
    assert not [
        item
        for item in await async_list_statistic_ids(hass)
        if item["source"] == DOMAIN
    ]

    hass.states.async_set("input_number.price", "0.30")
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await settle(hass)
    assert number(hass, SAVINGS) == pytest.approx(5.40)


async def test_price_entity(
    house: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test a price entity which disappears for a while, and its unit."""
    hass = house
    await import_house(hass)
    price = {"number_energy_price": None, "entity_energy_price": "input_number.price"}
    await change_dashboard(hass, **price)
    entry = installation(battery())
    await setup_entry(hass, entry)
    # Without any price, wrong amounts would be worse than none.
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert "input_number.price" in str(entry.reason)

    hass.states.async_set("input_number.price", "30", {"unit_of_measurement": "ct/kWh"})
    await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert number(hass, SAVINGS) == pytest.approx(5.40)

    hass.states.async_set("input_number.price", STATE_UNAVAILABLE)
    freezer.tick(timedelta(hours=1))
    await new_hour(hass)
    assert number(hass, SAVINGS) == pytest.approx(5.40)


async def test_without_any_price(house: HomeAssistant) -> None:
    """Test that there are no amounts of money without a price."""
    hass = house
    await import_house(hass)
    await change_dashboard(hass, number_energy_price=None)
    await setup_entry(hass, installation(battery()))
    assert number(hass, "sensor.garage_loss_last_month") == pytest.approx(15)
    for entity_id in (
        SAVINGS,
        "sensor.house_total_savings_last_month",
        "sensor.house_buy_price",
        "sensor.house_minimum_efficiency",
    ):
        state = hass.states.get(entity_id)
        assert state is not None
        assert state.state == STATE_UNKNOWN


async def test_changed_energy_dashboard(house: HomeAssistant) -> None:
    """Test that a new price or meter is used at once."""
    hass = house
    await import_house(hass)
    await setup_entry(hass, installation(battery()))
    assert number(hass, SAVINGS) == pytest.approx(5.40)

    await change_dashboard(hass, number_energy_price=0.40)
    assert number(hass, SAVINGS) == pytest.approx(8.40)

    manager = await async_get_manager(hass)
    await manager.async_update({"energy_sources": energy_sources()[2:]})  # type: ignore[typeddict-item]
    await settle(hass)
    assert hass.states.get("sensor.house_self_sufficiency_total") is None


async def test_renamed_meter(house: HomeAssistant) -> None:
    """Test that a new entity ID of a meter is followed."""
    hass = house
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor", "example", "1", suggested_object_id="example_battery_charge"
    )
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)

    registry.async_update_entity(CHARGE, new_entity_id="sensor.new_charge")
    # The recorder renames the statistics a moment later.
    await get_instance(hass).async_block_till_done()
    await settle(hass)
    if entry.state is not ConfigEntryState.LOADED:
        await hass.config_entries.async_reload(entry.entry_id)
        await settle(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert next(iter(entry.subentries.values())).data["charge"] == "sensor.new_charge"
    assert number(hass, SAVINGS) == pytest.approx(5.40)
    assert issues(hass) == {}


async def test_missing_meter(house: HomeAssistant) -> None:
    """Test a meter whose statistics do not exist any more."""
    hass = house
    await import_energy(hass, DISCHARGE, DISCHARGE_DAY)
    entry = installation(battery())
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert issues(hass) == {
        "source_missing": {"name": "Garage", "statistic_ids": CHARGE}
    }

    await import_energy(hass, CHARGE, CHARGE_DAY)
    await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert issues(hass) == {}


async def test_earlier_meter(house: HomeAssistant) -> None:
    """Test a new energy meter, and a power sensor for the time before it."""
    hass = house
    await import_house(hass, battery=False)
    new = NOW.replace(month=5, day=1, hour=0)
    await import_energy(hass, CHARGE, CHARGE_DAY, new)
    await import_mean(hass, "sensor.example_charge_power", CHARGE_DAY)
    await import_energy(hass, DISCHARGE, DISCHARGE_DAY)
    await setup_entry(
        hass, installation(battery(charge_before="sensor.example_charge_power"))
    )
    assert number(hass, "sensor.garage_charged_total") == pytest.approx(81 * 1.5)
    assert number(hass, SAVINGS) == pytest.approx(5.40)


@pytest.mark.parametrize(
    ("charge", "discharge", "expected"),
    [
        (1.0, 1.0, set()),
        # Swapped
        (0.5, 2.0, {"implausible_values"}),
        # Standby power from the grid, and nearly no surplus
        (2.0, 0.1, {"not_worthwhile"}),
    ],
)
async def test_messages(
    house: HomeAssistant, charge: float, discharge: float, expected: set[str]
) -> None:
    """Test the repair issues."""
    hass = house
    await import_house(hass, battery=False)
    await import_energy(hass, CHARGE, lambda moment: CHARGE_DAY(moment) * charge)
    await import_energy(
        hass, DISCHARGE, lambda moment: DISCHARGE_DAY(moment) * discharge
    )
    await setup_entry(hass, installation(battery()))
    assert set(issues(hass)) == expected


async def test_message_about_a_lower_efficiency(house: HomeAssistant) -> None:
    """Test a battery which got worse."""
    hass = house
    await import_house(hass, battery=False)
    await import_energy(hass, CHARGE, CHARGE_DAY)
    await import_energy(
        hass,
        DISCHARGE,
        lambda moment: DISCHARGE_DAY(moment) * (0.4 if moment.month == 5 else 1.3),
    )
    await setup_entry(hass, installation(battery(capacity=1.6)))
    assert set(issues(hass)) == {"efficiency_drop"}


async def test_diagnostics(house: HomeAssistant) -> None:
    """Test that the diagnostics explain the result, without private numbers."""
    hass = house
    await import_house(hass)
    entry = installation(
        battery(), booking("2026-03-01", "purchase", "battery", 987.65, note="Secret")
    )
    await setup_entry(hass, entry)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["subentries"][1]["data"]["kind"] == "purchase"
    assert "987.65" not in str(diagnostics)
    assert "Secret" not in str(diagnostics)
    figures = next(iter(diagnostics["batteries"].values()))["last_month"]
    assert figures["charged"] == pytest.approx(45)
    assert {item["role"] for item in diagnostics["statistics"]} >= {"ENERGY"}
