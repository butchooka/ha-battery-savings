"""A small house with solar panels and a battery, written into the recorder.

Every day is the same, so all results can be checked by hand:

    h10 to h13  1.0 kWh of solar power per hour              4.0 kWh
    always      0.2 kWh of consumption per hour              4.8 kWh
    h10 to h12  0.5 kWh into the battery per hour            1.5 kWh
    h19 to h23  0.2 kWh out of the battery per hour          1.0 kWh
    export      0.3 kWh per hour while charging, h13 0.8     1.7 kWh
    import      0.2 kWh in the 15 hours without both         3.0 kWh

With 0.30 per kWh from the grid and 0.08 per kWh to the grid, a day saves

    battery       1.0 x 0.30 - 1.5 x 0.08 = 0.18
    installation  (4.8 - 3.0) x 0.30 + 1.7 x 0.08 = 0.676
"""

from datetime import datetime
from types import MappingProxyType
from typing import Any

from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.battery_savings.const import (
    DOMAIN,
    SUBENTRY_BATTERY,
    SUBENTRY_BOOKING,
)
from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_import_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EVENT_RECORDER_HOURLY_STATISTICS_GENERATED
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance
from homeassistant.setup import async_setup_component

from .builders import Profile, daily, local, rows

NOW = local(2026, 5, 20, 14)
FIRST = local(2026, 3)

SOLAR = "sensor.example_solar"
GRID_IMPORT = "sensor.example_grid_import"
GRID_EXPORT = "sensor.example_grid_export"
CHARGE = "sensor.example_battery_charge"
DISCHARGE = "sensor.example_battery_discharge"
SOC = "sensor.example_battery_soc"

SOLAR_DAY = daily(h10=1.0, h11=1.0, h12=1.0, h13=1.0)
CHARGE_DAY = daily(h10=0.5, h11=0.5, h12=0.5)
DISCHARGE_DAY = daily(h19=0.2, h20=0.2, h21=0.2, h22=0.2, h23=0.2)
EXPORT_DAY = daily(h10=0.3, h11=0.3, h12=0.3, h13=0.8)


def import_day(moment: datetime) -> float:
    """Return the import of the hour."""
    return 0.0 if 10 <= moment.hour <= 13 or moment.hour >= 19 else 0.2


async def import_energy(
    hass: HomeAssistant,
    statistic_id: str,
    profile: Profile,
    start: datetime = FIRST,
    end: datetime = NOW,
    *,
    unit: str = "kWh",
    factor: float = 1.0,
    daily_reset: bool = False,
    first_sum: float = 0.0,
) -> None:
    """Import a total, or a meter which starts at zero every day."""
    total = state = first_sum
    data: list[StatisticData] = []
    day = None
    for timestamp, value in rows(start, end, profile):
        moment = datetime.fromtimestamp(timestamp, start.tzinfo)
        if daily_reset and moment.date() != day:
            day = moment.date()
            state = 0.0
        total += value * factor
        state += value * factor
        data.append({"start": moment, "state": state, "sum": total})
    await _import(hass, statistic_id, unit, "energy", data, has_sum=True)


async def import_mean(
    hass: HomeAssistant,
    statistic_id: str,
    profile: Profile,
    start: datetime = FIRST,
    end: datetime = NOW,
    *,
    unit: str = "W",
    unit_class: str | None = "power",
    factor: float = 1000.0,
) -> None:
    """Import a measurement, for example the power of an hour in W."""
    data: list[StatisticData] = [
        {
            "start": datetime.fromtimestamp(timestamp, start.tzinfo),
            "mean": value * factor,
            "min": value * factor,
            "max": value * factor,
        }
        for timestamp, value in rows(start, end, profile)
    ]
    await _import(hass, statistic_id, unit, unit_class, data, has_sum=False)


async def _import(
    hass: HomeAssistant,
    statistic_id: str,
    unit: str,
    unit_class: str | None,
    data: list[StatisticData],
    *,
    has_sum: bool,
) -> None:
    metadata: StatisticMetaData = {
        "mean_type": StatisticMeanType.NONE
        if has_sum
        else StatisticMeanType.ARITHMETIC,
        "has_sum": has_sum,
        "name": None,
        "source": "recorder",
        "statistic_id": statistic_id,
        "unit_class": unit_class,
        "unit_of_measurement": unit,
    }
    async_import_statistics(hass, metadata, data)
    await async_wait_recording_done(hass)


async def import_house(hass: HomeAssistant, *, battery: bool = True) -> None:
    """Import all meters of the house."""
    await import_energy(hass, SOLAR, SOLAR_DAY)
    await import_energy(hass, GRID_IMPORT, import_day)
    await import_energy(hass, GRID_EXPORT, EXPORT_DAY)
    if battery:
        await import_energy(hass, CHARGE, CHARGE_DAY)
        await import_energy(hass, DISCHARGE, DISCHARGE_DAY)


def energy_sources(**grid: Any) -> list[dict[str, Any]]:
    """Return the configuration of the energy dashboard."""
    return [
        {
            "type": "grid",
            "stat_energy_from": GRID_IMPORT,
            "stat_energy_to": GRID_EXPORT,
            "stat_cost": None,
            "entity_energy_price": None,
            "number_energy_price": 0.30,
            "stat_compensation": None,
            "entity_energy_price_export": None,
            "number_energy_price_export": 0.08,
            "cost_adjustment_day": 0,
            **grid,
        },
        {
            "type": "solar",
            "stat_energy_from": SOLAR,
            "config_entry_solar_forecast": None,
        },
        {
            "type": "battery",
            "stat_energy_from": DISCHARGE,
            "stat_energy_to": CHARGE,
            "name": "Garage",
        },
    ]


async def set_dashboard(hass: HomeAssistant, sources: list[dict[str, Any]]) -> None:
    """Configure the energy dashboard."""
    assert await async_setup_component(hass, "energy", {})
    manager = await async_get_manager(hass)
    await manager.async_update({"energy_sources": sources})
    await hass.async_block_till_done()


def subentry(kind: str, title: str, data: dict[str, Any]) -> ConfigSubentry:
    """Return a battery or a booking."""
    return ConfigSubentry(
        data=MappingProxyType(data), subentry_type=kind, title=title, unique_id=None
    )


def battery(**data: Any) -> ConfigSubentry:
    """Return the battery of the house."""
    return subentry(
        SUBENTRY_BATTERY,
        "Garage",
        {
            "object_id": "garage",
            "topology": "ac",
            "meters": "separate",
            "charge": CHARGE,
            "discharge": DISCHARGE,
            "level": "connection",
            **data,
        },
    )


def booking(day: str, kind: str, component: str, amount: float, **data: Any) -> Any:
    """Return a booking."""
    return subentry(
        SUBENTRY_BOOKING,
        f"{kind} {component}",
        {"date": day, "kind": kind, "component": component, "amount": amount, **data},
    )


def installation(*subentries: ConfigSubentry, **options: Any) -> MockConfigEntry:
    """Return the config entry of the house."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="House",
        data={"object_id": "house"},
        options={
            "source": "energy_dashboard",
            "price_source": "energy_dashboard",
            **options,
        },
        subentries_data=[
            {
                "data": item.data,
                "subentry_id": item.subentry_id,
                "subentry_type": item.subentry_type,
                "title": item.title,
                "unique_id": None,
            }
            for item in subentries
        ],
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add and set up an entry."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass)


async def settle(hass: HomeAssistant) -> None:
    """Wait until everything is calculated and stored."""
    await hass.async_block_till_done()
    # The statistics are written in the background, after a commit of the recorder.
    await async_wait_recording_done(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await async_wait_recording_done(hass)


async def new_hour(hass: HomeAssistant) -> None:
    """Pretend that the recorder has written the statistics of an hour."""
    hass.bus.async_fire(EVENT_RECORDER_HOURLY_STATISTICS_GENERATED)
    await settle(hass)


async def read(
    hass: HomeAssistant,
    statistic_id: str,
    period: str = "month",
    start: datetime = FIRST,
    end: datetime = NOW,
) -> list[float | None]:
    """Return the changes of a statistic, calculated by the recorder."""
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        start,
        end,
        {statistic_id},
        period,
        None,
        {"change"},
    )
    return [row["change"] for row in result.get(statistic_id, [])]


def number(hass: HomeAssistant, entity_id: str) -> float:
    """Return the value of a sensor."""
    state = hass.states.get(entity_id)
    assert state is not None, f"{entity_id} does not exist"
    return float(state.state)
