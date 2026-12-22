"""Write the results of a battery as external statistics.

They reach back to the first common hour of all meters. The energy dashboard and the
statistics cards can use them like the statistics of a sensor. The statistics of the
original sensors are never changed.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import batched

from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine import Calculation
from .settings import BatterySettings

METRICS = ("charged", "discharged", "loss", "savings")
# So that the recorder can do something else in between
_BATCH = 2000


@dataclass(frozen=True, slots=True)
class _Row:
    """Running total at the end of an hour."""

    start: float
    total: float


def statistic_id(object_id: str, metric: str) -> str:
    """Return the ID of an external statistic."""
    return f"{DOMAIN}:{object_id}_{metric}"


def statistic_ids(object_id: str) -> list[str]:
    """Return the IDs of all external statistics of a battery."""
    return [statistic_id(object_id, metric) for metric in METRICS]


def _rows(calculation: Calculation, key: str, metric: str) -> Iterator[_Row]:
    """Yield the running total of a metric."""
    ledger = calculation.ledger
    if metric != "loss":
        for start, total in ledger.cumulative(f"{key}.{metric}"):
            yield _Row(start, total)
        return
    stored = dict(ledger.cumulative(f"{key}.stored"))
    level = 0.0
    for (start, charged), (_, discharged) in zip(
        ledger.cumulative(f"{key}.charged"),
        ledger.cumulative(f"{key}.discharged"),
        strict=True,
    ):
        level = stored.get(start, level)
        yield _Row(start, charged - discharged - level)


async def async_publish(
    hass: HomeAssistant,
    calculation: Calculation,
    battery: BatterySettings,
    names: dict[str, str],
) -> None:
    """Add the new hours, or write everything again if older hours have changed."""
    for metric in METRICS:
        rows = [
            _Row(row.start, round(row.total, 5))
            for row in _rows(calculation, battery.key, metric)
        ]
        if not rows:
            continue
        identifier = statistic_id(battery.object_id, metric)
        known = await _async_last(hass, identifier)
        if known is not None:
            matching = next((row for row in rows if row.start == known.start), None)
            if matching is not None and abs(matching.total - known.total) < 1e-4:
                rows = [row for row in rows if row.start > known.start]
            else:
                async_remove(hass, [identifier])
        metadata: StatisticMetaData = {
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": f"{battery.name}: {names[metric]}",
            "source": DOMAIN,
            "statistic_id": identifier,
            "unit_class": None if metric == "savings" else "energy",
            "unit_of_measurement": (
                hass.config.currency
                if metric == "savings"
                else UnitOfEnergy.KILO_WATT_HOUR
            ),
        }
        for batch in batched(rows, _BATCH, strict=False):
            async_add_external_statistics(hass, metadata, _data(batch))


def _data(rows: Iterable[_Row]) -> list[StatisticData]:
    """Return the rows in the format of the recorder."""
    return [
        {
            "start": dt_util.utc_from_timestamp(row.start),
            "state": row.total,
            "sum": row.total,
        }
        for row in rows
    ]


async def _async_last(hass: HomeAssistant, identifier: str) -> _Row | None:
    """Return the last hour which is already stored."""
    result = await get_instance(hass).async_add_executor_job(
        get_last_statistics, hass, 1, identifier, False, {"sum"}
    )
    for row in result.get(identifier, []):
        if (total := row["sum"]) is not None:
            return _Row(row["start"], total)
    return None


@callback
def async_remove(hass: HomeAssistant, identifiers: list[str]) -> None:
    """Delete external statistics of this integration."""
    own = [item for item in identifiers if item.startswith(f"{DOMAIN}:")]
    if own:
        get_instance(hass).async_clear_statistics(own)
