"""Test finding the price of every hour."""

from datetime import datetime

import pytest

from custom_components.battery_savings.prices import (
    PriceMeters,
    PriceRow,
    price_changes,
    prices_from_list,
    prices_from_meters,
)

from .builders import column, hours, local

START = local(2026, 5, 1)
END = local(2026, 5, 11)
COUNT = 10 * 24


def row(moment: datetime, buy: float, sell: float) -> PriceRow:
    """Return a row of the price list."""
    return PriceRow(moment.timestamp(), buy, sell)


def test_price_list() -> None:
    """Test a price which changes, entered in the wrong order."""
    buy, sell = prices_from_list(
        [row(local(2026, 5, 6), 0.35, 0.07), row(local(2026, 5, 3), 0.30, 0.08)],
        START.timestamp(),
        COUNT,
    )
    # The first price also counts for the time before.
    assert buy == [0.30] * 5 * 24 + [0.35] * 5 * 24
    assert sell == [0.08] * 5 * 24 + [0.07] * 5 * 24


def test_price_from_recorded_costs() -> None:
    """Test money / energy, with a price change and rounded meters."""

    def energy(moment: datetime) -> float:
        # Almost nothing is bought at noon.
        return 0.003 if moment.hour == 12 else 0.4

    def money(moment: datetime) -> float:
        price = 0.28 if moment.day < 7 else 0.31
        return round(energy(moment) * price, 3)

    meters = PriceMeters(
        current=0.31,
        energy=column(START, END, energy),
        money=column(local(2026, 5, 3), END, money),
    )
    prices = prices_from_meters(meters, START.timestamp(), COUNT)
    assert prices == [0.28] * 6 * 24 + [0.31] * 4 * 24


def test_first_hour_of_the_costs_is_ignored() -> None:
    """Test a cost sensor which was created in the middle of an hour."""
    meters = PriceMeters(
        energy=column(START, END, 1.0),
        money=column(START, END, lambda t: 0.05 if t == START else 0.28),
    )
    assert set(prices_from_meters(meters, START.timestamp(), COUNT)) == {0.28}


def test_dynamic_price() -> None:
    """Test a price entity with statistics, which wins over the ratio."""
    meters = PriceMeters(
        current=0.5,
        recorded=column(local(2026, 5, 2), END, lambda t: 0.2 + t.hour / 100),
        energy=column(START, END, 1.0),
        money=column(START, END, 0.9),
    )
    prices = prices_from_meters(meters, START.timestamp(), COUNT)
    assert prices[23] == pytest.approx(0.9)
    assert prices[24:48] == pytest.approx([0.2 + hour / 100 for hour in range(24)])


def test_only_the_current_price() -> None:
    """Test a price without any history, and no price at all."""
    assert prices_from_meters(PriceMeters(current=0.3), 0, 3) == [0.3] * 3
    assert prices_from_meters(PriceMeters(), 0, 3) == [0.0] * 3


def test_price_changes() -> None:
    """Test the summary for the preview."""
    days = [moment.date() for moment in hours(START, END)]
    prices = [0.28] * 6 * 24 + [0.31] * 4 * 24
    assert price_changes(prices, days) == [
        (START.date(), 0.28),
        (local(2026, 5, 7).date(), 0.31),
    ]
