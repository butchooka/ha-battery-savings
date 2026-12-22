"""When an installation has paid for itself."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .const import Component, Kind, Scope
from .periods import start_of_month

_BATTERY_COMPONENTS = {Component.BATTERY, Component.BATTERY_ACCESSORY}
# Component whose size decides how much a scope can save
_SIZE_COMPONENT = {Scope.SOLAR: Component.PANEL, Scope.BATTERY: Component.BATTERY}
_MAX_MONTHS = 12 * 40


@dataclass(frozen=True, slots=True)
class Booking:
    """Money spent on or received for the installation."""

    key: str
    day: date
    kind: Kind
    component: Component
    amount: float
    # kWp of panels or usable kWh of a battery
    size: float | None = None
    # Earlier purchase which is replaced, sold, or disposed of
    refers_to: str | None = None

    @property
    def scope(self) -> Scope:
        """Return the part of the installation."""
        battery = self.component in _BATTERY_COMPONENTS
        return Scope.BATTERY if battery else Scope.SOLAR

    @property
    def cost(self) -> float:
        """Return the effect on the net investment."""
        if self.kind is Kind.EARLIER_SAVINGS:
            return 0.0
        return -self.amount if self.kind in (Kind.SALE, Kind.SUBSIDY) else self.amount


@dataclass(frozen=True, slots=True)
class Investment:
    """Result for one part of the installation."""

    # Purchases and running costs minus sales and subsidies
    invested: float
    saved: float
    payback: date | None = None
    # Number of months of the forecast which are measured, not estimated
    measured_months: int = 0
    reason: str | None = None

    @property
    def balance(self) -> float:
        """Return the profit, negative until the investment is paid back."""
        return self.saved - self.invested

    @property
    def remaining(self) -> float:
        """Return what still has to be saved."""
        return max(0.0, -self.balance)

    @property
    def progress(self) -> float | None:
        """Return the part which is paid back in percent."""
        return self.saved / self.invested * 100 if self.invested > 0 else None


@dataclass(frozen=True, slots=True)
class MonthlyValues:
    """Savings and solar production of complete months, keyed by the first day."""

    savings: Mapping[Scope, Mapping[date, float]]
    production: Mapping[date, float]


def in_scope(booking: Booking, scope: Scope) -> bool:
    """Return True if a booking belongs to a scope."""
    return scope is Scope.TOTAL or booking.scope is scope


def scopes_of(bookings: Sequence[Booking]) -> list[Scope]:
    """Return the parts with a purchase. The total needs both parts."""
    parts = {booking.scope for booking in bookings if booking.kind is Kind.PURCHASE}
    if len(parts) == 2:
        return [Scope.TOTAL, Scope.SOLAR, Scope.BATTERY]
    return list(parts)


def size_at(bookings: Sequence[Booking], scope: Scope, day: date) -> float | None:
    """Return the installed size on a day, None if it is not known."""
    component = _SIZE_COMPONENT[scope]
    ends = {
        booking.refers_to: booking.day
        for booking in sorted(bookings, key=lambda item: item.day, reverse=True)
        if booking.refers_to
        and booking.kind in (Kind.PURCHASE, Kind.SALE, Kind.DISPOSAL)
    }
    sizes = [
        booking.size
        for booking in bookings
        if booking.kind is Kind.PURCHASE
        and booking.component is component
        and booking.day <= day
        and not (booking.key in ends and ends[booking.key] <= day)
    ]
    if not sizes or any(size is None for size in sizes):
        return None
    return sum(size for size in sizes if size is not None)


def expected_month(
    scope: Scope,
    month: int,
    values: MonthlyValues,
    bookings: Sequence[Booking],
    now: datetime,
) -> tuple[float | None, bool]:
    """Return the expected savings of a calendar month, and if it was measured.

    The base is the same month of the last twelve months. If the installation was
    changed since then, it is scaled with the size. A month before the first data is
    estimated from the solar production, if that is known.
    """
    current = start_of_month(now).date()
    year = current.year - (month >= current.month)
    base = date(year, month, 1)
    measured = values.savings[scope].get(base)
    if measured is not None:
        return measured * _growth(scope, base, bookings, now), True

    known = {
        day: value
        for day, value in values.savings[scope].items()
        if values.production.get(day, 0) > 0
    }
    production = values.production.get(base)
    produced = sum(values.production[day] for day in known)
    if production is None or produced <= 0:
        return None, False
    ratio = sum(known.values()) / produced
    # The ratio belongs to today's battery, but the panels may have been smaller.
    return ratio * production * _growth(Scope.SOLAR, base, bookings, now), False


def _growth(
    scope: Scope, base: date, bookings: Sequence[Booking], now: datetime
) -> float:
    """Return how much the installation grew since a month."""
    middle = base + timedelta(days=15)
    before = size_at(bookings, scope, middle)
    today = size_at(bookings, scope, now.date())
    return today / before if before and today else 1.0


def forecast_payback(
    scope: Scope,
    remaining: float,
    values: MonthlyValues,
    bookings: Sequence[Booking],
    now: datetime,
) -> tuple[date | None, int, str | None]:
    """Return the date, the number of measured months, and a reason for no date."""
    parts = [Scope.SOLAR, Scope.BATTERY] if scope is Scope.TOTAL else [scope]
    expected: dict[int, float] = {}
    measured_months = 0
    for month in range(1, 13):
        results = [expected_month(part, month, values, bookings, now) for part in parts]
        if any(value is None for value, _ in results):
            return None, 0, "not_enough_data"
        expected[month] = sum(value for value, _ in results if value is not None)
        measured_months += all(measured for _, measured in results)
    if sum(expected.values()) <= 0:
        return None, measured_months, "no_savings"

    start = now
    for offset in range(1, _MAX_MONTHS + 1):
        end = start_of_month(now, offset)
        begin = start_of_month(now, offset - 1)
        length = (end - begin).total_seconds()
        value = expected[begin.month] * (end - start).total_seconds() / length
        if value >= remaining:
            days = (end - start).total_seconds() / 86400 * remaining / value
            return (start + timedelta(days=days)).date(), measured_months, None
        remaining -= value
        start = end
    return None, measured_months, "too_long"


def evaluate(
    scope: Scope,
    bookings: Sequence[Booking],
    values: MonthlyValues,
    cumulative: Sequence[tuple[float, float]],
    now: datetime,
) -> Investment:
    """Return the state of an investment.

    The cumulative savings are pairs of a moment and the total until then.
    """
    chosen = [
        booking
        for booking in bookings
        if in_scope(booking, scope) and booking.day <= now.date()
    ]
    invested = sum(booking.cost for booking in chosen)
    earlier = sum(
        booking.amount for booking in chosen if booking.kind is Kind.EARLIER_SAVINGS
    )
    saved = earlier + (cumulative[-1][1] if cumulative else 0.0)
    if saved >= invested:
        day = _reached(invested - earlier, cumulative, now)
        return Investment(invested, saved, day, 12, "paid_back")
    day, months, reason = forecast_payback(
        scope, invested - saved, values, bookings, now
    )
    return Investment(invested, saved, day, months, reason)


def _reached(
    target: float, cumulative: Sequence[tuple[float, float]], now: datetime
) -> date | None:
    """Return the day since which the savings have been above the investment."""
    if not cumulative or cumulative[-1][1] < target:
        return None
    # Savings can shrink for a while, for example in winter. So search backwards.
    for index in range(len(cumulative) - 1, -1, -1):
        if cumulative[index][1] < target:
            moment = cumulative[index + 1][0]
            break
    else:
        moment = cumulative[0][0]
    return datetime.fromtimestamp(moment, now.tzinfo).date()
