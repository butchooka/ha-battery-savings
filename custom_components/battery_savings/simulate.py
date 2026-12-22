"""What another battery or another price would have changed."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from .engine import Calculation
from .periods import Span, last_days


@dataclass(frozen=True, slots=True)
class Battery:
    """An ideal battery which only stores solar surplus."""

    # Usable capacity in kWh
    capacity: float
    # Energy out divided by energy in, 0 to 1
    efficiency: float
    # Highest energy per hour in kWh
    power: float


@dataclass(frozen=True, slots=True)
class Prices:
    """Prices per hour."""

    buy: Sequence[float]
    sell: Sequence[float]


@dataclass(frozen=True, slots=True)
class Comparison:
    """Savings of the last year, as they were and as they could have been."""

    span: Span
    efficiency: float
    actual: float
    expected: float


def simulate(net: Sequence[float], prices: Prices, battery: Battery) -> float:
    """Return the savings of an ideal battery.

    The net values are the import (+) or export (-) per hour without a battery.
    """
    one_way = battery.efficiency**0.5
    if battery.capacity <= 0 or one_way <= 0:
        return 0.0
    stored = savings = 0.0
    for energy, buy, sell in zip(net, prices.buy, prices.sell, strict=True):
        if energy < 0:
            room = (battery.capacity - stored) / one_way
            charge = min(-energy, battery.power, room)
            stored += charge * one_way
            savings -= charge * sell
        elif energy > 0:
            discharge = min(energy, battery.power, stored * one_way)
            stored -= discharge / one_way
            savings += discharge * buy
    return savings


def compare(
    calculation: Calculation,
    prices: Prices,
    now: datetime,
    *,
    installed: float,
    wanted: float,
    buy: float | None = None,
    sell: float | None = None,
) -> Comparison | None:
    """Return the effect of another capacity in kWh, or of other prices.

    Other prices are exact, because the energy stays the same. For another capacity,
    the difference between two ideal batteries is added to the measured result.
    Returns None if the consumption of the house or the prices are not known.
    """
    ledger = calculation.ledger
    known = [ledger.since.get(name) for name in ("consumption", "battery_savings")]
    if any(since is None for since in known):
        return None
    start = max(last_days(now, 365).start, *(since for since in known if since))
    span = Span(start, ledger.end)
    hours = slice(ledger.position(span.start), ledger.position(span.end))
    count = hours.stop - hours.start
    imported, exported, import_without, export_without = (
        list(ledger.hourly(name, span))
        for name in ("import", "export", "import_without", "export_without")
    )
    actual = Prices(prices.buy[hours], prices.sell[hours])
    other = Prices(
        actual.buy if buy is None else [buy] * count,
        actual.sell if sell is None else [sell] * count,
    )

    # What the batteries changed at the grid connection
    less_import = [
        without - real for without, real in zip(import_without, imported, strict=True)
    ]
    less_export = [
        without - real for without, real in zip(export_without, exported, strict=True)
    ]

    def measured(used: Prices) -> float:
        return sum(
            bought * price - sold * compensation
            for bought, sold, price, compensation in zip(
                less_import, less_export, used.buy, used.sell, strict=True
            )
        )

    keys = calculation.batteries
    charged = sum(ledger.total(f"{key}.charged", span) or 0.0 for key in keys)
    discharged = sum(ledger.total(f"{key}.discharged", span) or 0.0 for key in keys)
    efficiency = min(1.0, discharged / charged) if charged else 0.0
    power = max(
        (
            abs(bought - sold)
            for bought, sold in zip(less_import, less_export, strict=True)
        ),
        default=0.0,
    )
    net = [
        bought - sold
        for bought, sold in zip(import_without, export_without, strict=True)
    ]
    expected = measured(other)
    if wanted != installed:
        expected += simulate(net, other, Battery(wanted, efficiency, power))
        expected -= simulate(net, other, Battery(installed, efficiency, power))
    return Comparison(span, efficiency, measured(actual), expected)
