"""Hourly prices, from a list of the user or from recorded costs."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from .hourly import Column
from .periods import HOUR

# Rounding makes the price of a very small amount of energy useless.
_MIN_ENERGY = 0.02
# Ignore smaller differences, they come from rounded meter readings.
_NOISE = 0.01


@dataclass(frozen=True, slots=True)
class PriceRow:
    """Prices which are valid from a date."""

    valid_from: float
    buy: float
    sell: float


@dataclass(slots=True)
class PriceMeters:
    """What is known about one direction of the grid connection."""

    # Current price per kWh
    current: float | None = None
    # Hourly mean of the price entity, for dynamic tariffs
    recorded: Column = field(default_factory=Column)
    # Hourly energy and money, their ratio is the price of the past
    energy: Column = field(default_factory=Column)
    money: Column = field(default_factory=Column)


def price_list(rows: Sequence[PriceRow]) -> list[PriceRow]:
    """Return the rows in chronological order."""
    return sorted(rows, key=lambda row: row.valid_from)


def prices_from_list(
    rows: Sequence[PriceRow], first: float, count: int
) -> tuple[list[float], list[float]]:
    """Return both prices for every hour. The first row also counts for the past."""
    ordered = price_list(rows)
    buy: list[float] = []
    sell: list[float] = []
    index = 0
    for hour in range(count):
        start = first + hour * HOUR
        while index + 1 < len(ordered) and ordered[index + 1].valid_from <= start:
            index += 1
        buy.append(ordered[index].buy)
        sell.append(ordered[index].sell)
    return buy, sell


def prices_from_meters(meters: PriceMeters, first: float, count: int) -> list[float]:
    """Return the price for every hour.

    Best is the recorded price of the hour, then the ratio of money and energy. An
    hour without both uses the last known price, and hours before the first known
    price use that one.
    """
    recorded = meters.recorded.aligned(first, count)
    energy = meters.energy.aligned(first, count)
    money = meters.money.aligned(first, count)
    prices: list[float | None] = []
    known: float | None = None
    money_hours = 0
    for hour in range(count):
        if recorded[hour] == recorded[hour]:
            known = recorded[hour]
        elif money[hour] == money[hour]:
            money_hours += 1
            # The first hour is usually incomplete, its ratio would be too low.
            if money_hours > 1 and energy[hour] >= _MIN_ENERGY:
                ratio = money[hour] / energy[hour]
                if known is None or abs(ratio - known) > _NOISE * max(abs(known), 0.05):
                    known = round(ratio, 4)
        prices.append(known)
    earliest = next((price for price in prices if price is not None), meters.current)
    fallback = 0.0 if earliest is None else earliest
    return [fallback if price is None else price for price in prices]


def price_changes(
    prices: Sequence[float], days: Sequence[date]
) -> list[tuple[date, float]]:
    """Return the days on which the price changed, for the preview."""
    changes: list[tuple[date, float]] = []
    for price, day in zip(prices, days, strict=True):
        if not changes or price != changes[-1][1]:
            changes.append((day, price))
    return changes
