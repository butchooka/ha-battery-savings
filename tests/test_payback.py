"""Test investments and the date on which they are paid back."""

from datetime import date
from typing import Any

import pytest

from custom_components.battery_savings.const import Component, Kind, Scope
from custom_components.battery_savings.payback import (
    Booking,
    MonthlyValues,
    evaluate,
    scopes_of,
    size_at,
)

from .builders import local

NOW = local(2026, 12, 1)


def booking(key: str, day: date, amount: float, **fields: Any) -> Booking:
    """Return a purchase of panels, unless something else is given."""
    return Booking(
        key,
        day,
        **{
            "kind": Kind.PURCHASE,
            "component": Component.PANEL,
            "amount": amount,
            **fields,
        },
    )


def months(values: list[float], year: int = 2026) -> dict[date, float]:
    """Return monthly values from January."""
    return {date(year, index + 1, 1): value for index, value in enumerate(values)}


def last_year(values: list[float]) -> dict[date, float]:
    """Return the twelve months before NOW: December 2025 to November 2026."""
    return {date(2025, 12, 1): values[11], **months(values[:11])}


SEASON = [2.0, 4, 8, 12, 15, 16, 16, 14, 10, 6, 3, 2]


def test_net_investment() -> None:
    """Test that sales and subsidies reduce the investment."""
    bookings = [
        booking("1", date(2024, 6, 1), 600),
        booking("2", date(2024, 7, 1), 100, kind=Kind.SUBSIDY),
        booking("3", date(2026, 4, 1), 500, component=Component.BATTERY),
        booking("4", date(2026, 6, 28), 400, refers_to="1"),
        booking("5", date(2026, 7, 5), 150, kind=Kind.SALE, refers_to="1"),
        booking("6", date(2026, 8, 1), 20, kind=Kind.REPAIR),
        booking("7", date(2024, 6, 1), 230, kind=Kind.EARLIER_SAVINGS),
        booking("8", date(2027, 1, 1), 999),
    ]
    values = MonthlyValues({Scope.SOLAR: {}, Scope.BATTERY: {}}, {})
    total = evaluate(Scope.TOTAL, bookings, values, [(0, 40.0)], NOW)
    assert total.invested == 600 - 100 + 500 + 400 - 150 + 20
    assert total.saved == 270
    assert total.remaining == 1000
    assert total.balance == -1000
    assert total.progress == pytest.approx(270 / 1270 * 100)
    assert evaluate(Scope.BATTERY, bookings, values, [(0, 40.0)], NOW).invested == 500
    assert scopes_of(bookings) == [Scope.TOTAL, Scope.SOLAR, Scope.BATTERY]
    assert scopes_of(bookings[:2]) == [Scope.SOLAR]
    assert scopes_of(bookings[1:2]) == []


def test_seasonal_forecast() -> None:
    """Test that the date depends on the season, not only on the yearly sum."""
    values = MonthlyValues({Scope.SOLAR: last_year(SEASON)}, {})
    purchase = [booking("1", date(2025, 11, 1), 208)]
    done = [(NOW.timestamp() - 3600, 108.0)]
    # 100 remain: December 2, January 2, February 4, March 8, April 12, May 15,
    # June 16, July 16, August 14 are 89. September brings 10, October 6.
    result = evaluate(Scope.SOLAR, purchase, values, done, NOW)
    assert result.payback == date(2027, 10, 6)
    assert result.measured_months == 12
    # A straight line would need 100 / 108 of a year and end in November.


def test_new_panels_scale_the_months_before() -> None:
    """Test that a purchase is also a change of the installation."""
    bookings = [
        booking("1", date(2024, 6, 1), 600, size=0.4),
        booking("2", date(2026, 7, 1), 400, size=0.8, refers_to="1"),
    ]
    assert size_at(bookings, Scope.SOLAR, date(2026, 6, 30)) == 0.4
    assert size_at(bookings, Scope.SOLAR, date(2026, 7, 1)) == 0.8
    old_and_new = [
        value * (1 if index < 6 else 2) for index, value in enumerate(SEASON)
    ]
    old_and_new[11] = SEASON[11]  # December 2025, before the change
    values = MonthlyValues({Scope.SOLAR: last_year(old_and_new)}, {})
    done = [(NOW.timestamp() - 3600, 1000 - 216.0)]
    # All of the next year runs with the new panels: 2 x 108.
    result = evaluate(Scope.SOLAR, bookings, values, done, NOW)
    assert result.payback == date(2027, 12, 1)
    without_sizes = [
        booking("1", date(2024, 6, 1), 600),
        booking("2", date(2026, 7, 1), 400, refers_to="1"),
    ]
    later = evaluate(Scope.SOLAR, without_sizes, values, done, NOW)
    assert later.payback is not None
    assert later.payback > result.payback


def test_additional_panels() -> None:
    """Test two purchases which both stay, until one is sold."""
    bookings = [
        booking("1", date(2024, 6, 1), 600, size=0.4),
        booking("2", date(2025, 6, 1), 400, size=0.6),
        booking("3", date(2026, 6, 1), 100, kind=Kind.SALE, refers_to="1"),
    ]
    assert size_at(bookings, Scope.SOLAR, date(2024, 1, 1)) is None
    assert size_at(bookings, Scope.SOLAR, date(2025, 6, 1)) == 1.0
    assert size_at(bookings, Scope.SOLAR, date(2026, 6, 1)) == 0.6
    assert size_at(bookings, Scope.BATTERY, date(2026, 6, 1)) is None


def test_missing_months_are_estimated_from_solar_power() -> None:
    """Test a battery which is only a few months old."""
    production = last_year([value * 10 for value in SEASON])
    savings = {
        day: production[day] / 5 for day in production if day.month in (9, 10, 11)
    }
    values = MonthlyValues({Scope.BATTERY: savings}, production)
    bookings = [booking("1", date(2026, 9, 1), 216, component=Component.BATTERY)]
    result = evaluate(Scope.BATTERY, bookings, values, [], NOW)
    # One kWh of solar power brings 0.2, that is 216 in one year.
    assert result.payback == date(2027, 12, 1)
    assert result.measured_months == 3


def test_not_enough_data() -> None:
    """Test that there is no date without a basis."""
    values = MonthlyValues({Scope.BATTERY: months([5.0] * 11)}, {})
    bookings = [booking("1", date(2026, 1, 1), 500, component=Component.BATTERY)]
    result = evaluate(Scope.BATTERY, bookings, values, [(0, 55.0)], NOW)
    assert result.payback is None
    assert result.reason == "not_enough_data"


@pytest.mark.parametrize(
    ("monthly", "reason"), [(0.0, "no_savings"), (0.1, "too_long")]
)
def test_never_paid_back(monthly: float, reason: str) -> None:
    """Test an investment without a realistic date."""
    values = MonthlyValues({Scope.BATTERY: last_year([monthly] * 12)}, {})
    bookings = [booking("1", date(2025, 1, 1), 500, component=Component.BATTERY)]
    result = evaluate(Scope.BATTERY, bookings, values, [], NOW)
    assert result.payback is None
    assert result.reason == reason


def test_already_paid_back() -> None:
    """Test the date in the past, although winter cost a little money again."""
    values = MonthlyValues({Scope.SOLAR: last_year(SEASON)}, {})
    start = local(2026, 6, 1).timestamp()
    cumulative = [
        (start + 86400 * day, total)
        for day, total in enumerate([50.0, 99.0, 101.0, 98.0, 102.0, 110.0])
    ]
    bookings = [booking("1", date(2025, 1, 1), 100)]
    result = evaluate(Scope.SOLAR, bookings, values, cumulative, NOW)
    assert result.payback == date(2026, 6, 5)
    assert result.balance == 10
    assert result.remaining == 0
    assert result.reason == "paid_back"


def test_nothing_spent() -> None:
    """Test a battery which was a present."""
    bookings = [booking("1", date(2026, 1, 1), 0, component=Component.BATTERY)]
    values = MonthlyValues({Scope.BATTERY: {}}, {})
    result = evaluate(Scope.BATTERY, bookings, values, [], NOW)
    assert result.invested == 0
    assert result.progress is None
    assert result.payback is None
