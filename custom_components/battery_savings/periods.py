"""Start and end of the periods, in the time zone of the user."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from .const import Period

HOUR = 3600


@dataclass(frozen=True, slots=True)
class Span:
    """Half-open range of time in seconds since the epoch."""

    start: float
    end: float


def start_of_day(moment: datetime) -> datetime:
    """Return midnight of the day."""
    return moment.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)


def start_of_month(moment: datetime, months: int = 0) -> datetime:
    """Return the start of the month, or of a month before or after it."""
    year, month = divmod(moment.year * 12 + moment.month - 1 + months, 12)
    return start_of_day(moment).replace(year=year, month=month + 1, day=1)


def start_of_year(moment: datetime, years: int = 0) -> datetime:
    """Return the start of the year, or of a year before or after it."""
    return start_of_day(moment).replace(year=moment.year + years, month=1, day=1)


def span_of(period: Period, now: datetime) -> Span:
    """Return the range of a period."""
    end = now.timestamp()
    if period is Period.TOTAL:
        return Span(0, end)
    if period is Period.TODAY:
        return Span(start_of_day(now).timestamp(), end)
    if period is Period.MONTH_TO_DATE:
        return Span(start_of_month(now).timestamp(), end)
    if period is Period.LAST_MONTH:
        return Span(
            start_of_month(now, -1).timestamp(), start_of_month(now).timestamp()
        )
    if period is Period.YEAR_TO_DATE:
        return Span(start_of_year(now).timestamp(), end)
    return Span(start_of_year(now, -1).timestamp(), start_of_year(now).timestamp())


def last_days(now: datetime, days: int) -> Span:
    """Return the complete days before today."""
    today = start_of_day(now)
    return Span((today - timedelta(days=days)).timestamp(), today.timestamp())
