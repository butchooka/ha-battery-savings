"""Test the external statistics, and their use in the energy dashboard."""

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.battery_savings.const import DOMAIN
from custom_components.battery_savings.swap import (
    async_restore_dashboard,
    async_use_in_dashboard,
    own_pair,
)
from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.recorder.statistics import async_list_statistic_ids
from homeassistant.core import HomeAssistant

from .common import (
    CHARGE,
    CHARGE_DAY,
    DISCHARGE,
    DISCHARGE_DAY,
    FIRST,
    GRID_EXPORT,
    GRID_IMPORT,
    NOW,
    SOLAR,
    battery,
    energy_sources,
    import_energy,
    import_house,
    installation,
    new_hour,
    number,
    read,
    settle,
    setup_entry,
)

CHARGED = "battery_savings:garage_charged"
DISCHARGED = "battery_savings:garage_discharged"


async def own_statistics(hass: HomeAssistant) -> dict[str, Any]:
    """Return the statistics which the integration has written."""
    await async_wait_recording_done(hass)
    return {
        item["statistic_id"]: item
        for item in await async_list_statistic_ids(hass)
        if item["source"] == DOMAIN
    }


async def test_history_is_written(house: HomeAssistant) -> None:
    """Test that the statistics start with the first common hour of the meters."""
    hass = house
    await import_house(hass)
    await setup_entry(hass, installation(battery()))

    found = await own_statistics(hass)
    assert {
        key: (item["name"], item["statistics_unit_of_measurement"], item["unit_class"])
        for key, item in found.items()
    } == {
        CHARGED: ("Garage: Charged", "kWh", "energy"),
        DISCHARGED: ("Garage: Discharged", "kWh", "energy"),
        "battery_savings:garage_loss": ("Garage: Loss", "kWh", "energy"),
        "battery_savings:garage_savings": ("Garage: Savings", "EUR", None),
    }
    # The recorder adds up months in local time: March, April, and a part of May.
    assert await read(hass, CHARGED) == pytest.approx([46.5, 45, 30])
    assert await read(hass, DISCHARGED) == pytest.approx([31, 30, 19])
    assert await read(hass, "battery_savings:garage_loss") == pytest.approx(
        [15.5, 15, 11]
    )
    assert await read(hass, "battery_savings:garage_savings") == pytest.approx(
        [31 * 0.18, 30 * 0.18, 19 * 0.18 - 0.12]
    )


async def test_original_statistics_stay_the_same(house: HomeAssistant) -> None:
    """Test that nothing but the own statistics is written."""
    hass = house
    await import_house(hass)
    meters = (SOLAR, GRID_IMPORT, GRID_EXPORT, CHARGE, DISCHARGE)
    before = [await read(hass, item, "hour") for item in meters]
    await setup_entry(hass, installation(battery()))
    assert [await read(hass, item, "hour") for item in meters] == before


async def test_new_hour_is_added(
    house: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test the hourly update."""
    hass = house
    await import_house(hass)
    await setup_entry(hass, installation(battery()))
    assert number(hass, "sensor.garage_discharged_month_to_date") == pytest.approx(19)
    before = await read(hass, DISCHARGED, "hour")

    # The first evening hour of the day
    later = NOW + timedelta(hours=6)
    await import_energy(hass, DISCHARGE, 0.2, NOW + timedelta(hours=5), later)
    for statistic_id in (CHARGE, SOLAR, GRID_IMPORT, GRID_EXPORT):
        await import_energy(hass, statistic_id, 0.0, NOW + timedelta(hours=5), later)
    # The import above starts at zero again, so the change of this hour is wrong for
    # the recorder. This test only needs the number of hours.
    freezer.move_to(later.replace(second=10))
    await new_hour(hass)
    after = await read(hass, DISCHARGED, "hour", end=later)
    assert after[: len(before)] == before
    assert len(after) == len(before) + 6


async def test_corrected_history_is_written_again(
    house: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test that a later correction of a meter arrives after the nightly reload."""
    hass = house
    await import_house(hass)
    await setup_entry(hass, installation(battery()))
    assert await read(hass, CHARGED) == pytest.approx([46.5, 45, 30])

    await import_energy(hass, CHARGE, lambda moment: CHARGE_DAY(moment) * 2)
    await new_hour(hass)
    # Older hours are only read once per night.
    assert await read(hass, CHARGED) == pytest.approx([46.5, 45, 30])

    freezer.tick(timedelta(days=1))
    await new_hour(hass)
    assert await read(hass, CHARGED) == pytest.approx([93, 90, 60])
    assert number(hass, "sensor.garage_charged_last_month") == pytest.approx(90)


async def test_removed_battery(house: HomeAssistant) -> None:
    """Test that the statistics of a removed battery are deleted."""
    hass = house
    await import_house(hass)
    item = battery()
    entry = installation(item)
    await setup_entry(hass, entry)
    assert len(await own_statistics(hass)) == 4

    hass.config_entries.async_remove_subentry(entry, item.subentry_id)
    await settle(hass)
    assert await own_statistics(hass) == {}
    assert hass.states.get("sensor.garage_charged_total") is None
    # The meters are not touched.
    assert await read(hass, CHARGE) == pytest.approx([46.5, 45, 30])


async def test_removed_integration(house: HomeAssistant) -> None:
    """Test that nothing stays behind."""
    hass = house
    await import_house(hass)
    item = battery()
    entry = installation(item)
    await setup_entry(hass, entry)
    assert await async_use_in_dashboard(
        hass, entry.entry_id, item.subentry_id, "garage", (CHARGE, DISCHARGE)
    )
    await settle(hass)

    await hass.config_entries.async_remove(entry.entry_id)
    await settle(hass)
    assert await own_statistics(hass) == {}
    manager = await async_get_manager(hass)
    assert manager.data is not None
    assert manager.data["energy_sources"] == energy_sources()


async def house_consumption(hass: HomeAssistant) -> list[float]:
    """Calculate the consumption per month like the energy dashboard does it."""
    manager = await async_get_manager(hass)
    assert manager.data is not None
    totals = [0.0, 0.0, 0.0]
    for source in manager.data["energy_sources"]:
        for key, sign in (("stat_energy_from", 1), ("stat_energy_to", -1)):
            if statistic_id := source.get(key):
                for index, value in enumerate(await read(hass, statistic_id)):
                    totals[index] += sign * (value or 0.0)
    return totals


async def test_dashboard_with_values_of_the_connection(house: HomeAssistant) -> None:
    """Test the exchange of values of the battery for values of the connection."""
    hass = house
    await import_house(hass)
    # At the cells, less goes in and more comes out than at the plug.
    cells = ("sensor.example_cells_charge", "sensor.example_cells_discharge")
    await import_energy(hass, cells[0], lambda moment: CHARGE_DAY(moment) * 0.9)
    await import_energy(hass, cells[1], lambda moment: DISCHARGE_DAY(moment) * 1.2)
    manager = await async_get_manager(hass)
    sources = energy_sources()
    sources[2] |= {"stat_energy_to": cells[0], "stat_energy_from": cells[1]}
    await manager.async_update({"energy_sources": sources})
    item = battery()
    entry = installation(item)
    await setup_entry(hass, entry)
    solar = await read(hass, SOLAR)
    before = await house_consumption(hass)

    assert await async_use_in_dashboard(
        hass, entry.entry_id, item.subentry_id, "garage", cells
    )
    await settle(hass)
    assert manager.data is not None
    changed = manager.data["energy_sources"]
    assert changed[:2] == sources[:2]
    assert changed[2] == {
        "type": "battery",
        "stat_energy_to": CHARGED,
        "stat_energy_from": DISCHARGED,
        "name": "Garage",
    }
    # The solar production stays the same, and the consumption only changes by the
    # difference between the two measuring points.
    assert await read(hass, SOLAR) == solar
    days = (31, 30, 20)
    evenings = (31, 30, 19)
    assert [
        new - old
        for new, old in zip(await house_consumption(hass), before, strict=True)
    ] == pytest.approx(
        [
            evening * (1.0 - 1.2) - day * (1.5 - 1.35)
            for day, evening in zip(days, evenings, strict=True)
        ]
    )

    assert await async_restore_dashboard(
        hass, entry.entry_id, item.subentry_id, "garage"
    )
    await settle(hass)
    assert manager.data["energy_sources"] == sources


async def test_exchange_without_a_matching_battery(house: HomeAssistant) -> None:
    """Test that nothing happens if the energy dashboard was changed meanwhile."""
    hass = house
    await import_house(hass)
    item = battery()
    entry = installation(item)
    await setup_entry(hass, entry)
    assert not await async_use_in_dashboard(
        hass, entry.entry_id, item.subentry_id, "garage", (CHARGE, SOLAR)
    )
    assert not await async_restore_dashboard(
        hass, entry.entry_id, item.subentry_id, "garage"
    )
    manager = await async_get_manager(hass)
    assert manager.data is not None
    assert manager.data["energy_sources"] == energy_sources()


async def test_name_in_the_language_of_the_user(house: HomeAssistant) -> None:
    """Test the German names."""
    hass = house
    await hass.config.async_update(language="de")
    await import_house(hass)
    await setup_entry(hass, installation(battery()))
    found = await own_statistics(hass)
    assert found["battery_savings:garage_savings"]["name"] == "Garage: Ersparnis"
    assert own_pair("garage") == (CHARGED, DISCHARGED)


async def test_summer_and_winter_time(house: HomeAssistant) -> None:
    """Test that the day with 23 hours is complete and has no gap."""
    hass = house
    await import_energy(hass, CHARGE, 1.0)
    await import_energy(hass, DISCHARGE, 1.0)
    await setup_entry(hass, installation(battery()))
    days = await read(hass, CHARGED, "day", end=FIRST + timedelta(days=31))
    assert days[27:31] == pytest.approx([24, 23, 24, 24])
