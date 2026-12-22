"""Read hourly energy from the long-term statistics of the recorder."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum, auto
from typing import Any, Literal

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_list_statistic_ids,
    statistics_during_period,
)
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util

from .hourly import Column

# Statistics exist since 2021, imported ones can be older.
_FIRST_YEAR = 2000


class Role(Enum):
    """What a statistic measures."""

    # A total or a daily meter. The recorder already handles the daily reset.
    ENERGY = auto()
    # Power, the energy is the hourly mean times one hour.
    POWER = auto()
    PERCENT = auto()
    # Money or a price, without a unit conversion
    MONEY = auto()
    PRICE = auto()


@dataclass(frozen=True, slots=True)
class Statistic:
    """Properties of a statistic."""

    statistic_id: str
    name: str
    unit: str | None
    role: Role | None


def _role(metadata: dict[str, Any]) -> Role | None:
    """Return what a statistic can be used for."""
    if metadata["has_sum"]:
        return Role.ENERGY if metadata["unit_class"] == "energy" else Role.MONEY
    if metadata["mean_type"] != StatisticMeanType.ARITHMETIC:
        return None
    if metadata["unit_class"] == "power":
        return Role.POWER
    if metadata["statistics_unit_of_measurement"] == PERCENTAGE:
        return Role.PERCENT
    return Role.PRICE


async def async_describe(
    hass: HomeAssistant, statistic_ids: Iterable[str]
) -> dict[str, Statistic]:
    """Return the properties of all statistics which exist."""
    wanted = set(statistic_ids)
    if not wanted:
        return {}
    result = {}
    for metadata in await async_list_statistic_ids(hass, wanted):
        statistic_id = metadata["statistic_id"]
        if statistic_id not in wanted:
            continue
        state = hass.states.get(statistic_id) if valid_entity_id(statistic_id) else None
        result[statistic_id] = Statistic(
            statistic_id,
            (state.name if state else None) or metadata["name"] or statistic_id,
            metadata["display_unit_of_measurement"],
            _role(metadata),
        )
    return result


type _Type = Literal["change", "mean"]

_UNITS: dict[str, str] = {
    "energy": UnitOfEnergy.KILO_WATT_HOUR,
    "power": UnitOfPower.KILO_WATT,
}


async def async_read(
    hass: HomeAssistant,
    statistic_ids: Iterable[str],
    value: _Type,
    start: float | None = None,
) -> dict[str, Column]:
    """Return one column per statistic, in kWh or kW where that applies."""
    wanted = set(statistic_ids)
    columns = {statistic_id: Column() for statistic_id in wanted}
    if not wanted:
        return columns
    instance = get_instance(hass)
    for begin, end in _chunks(start, dt_util.utcnow()):
        rows = await instance.async_add_executor_job(
            statistics_during_period,
            hass,
            begin,
            end,
            wanted,
            "hour",
            _UNITS,
            {value},
        )
        for statistic_id, column in columns.items():
            column.extend(
                (row["start"], number)
                for row in rows.get(statistic_id, [])
                if (number := row[value]) is not None
            )
    return columns


def _chunks(start: float | None, end: datetime) -> Iterator[tuple[datetime, datetime]]:
    """Split a long range into years, so no query returns too many rows."""
    current = datetime.fromtimestamp(start or 0, UTC)
    while current < end:
        year = max(current.year + 1, _FIRST_YEAR)
        limit = min(datetime(year, 1, 1, tzinfo=UTC), end)
        yield current, limit
        current = limit


def total_of(columns: Iterable[Column]) -> Column:
    """Add up several meters. It starts with the first one, others may follow later."""
    meters = [column for column in columns if len(column)]
    if len(meters) == 1:
        return meters[0]
    sums: dict[float, float] = {}
    for meter in meters:
        for start, value in meter.rows():
            sums[start] = sums.get(start, 0.0) + value
    return Column(sorted(sums.items()))
