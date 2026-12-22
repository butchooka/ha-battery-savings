"""Build artificial meters."""

from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.battery_savings.hourly import Column

BERLIN = ZoneInfo("Europe/Berlin")

type Profile = float | Callable[[datetime], float | None]


def local(year: int, month: int = 1, day: int = 1, hour: int = 0) -> datetime:
    """Return a moment in the test time zone."""
    return datetime(year, month, day, hour, tzinfo=BERLIN)


def hours(start: datetime, end: datetime) -> list[datetime]:
    """Return the start of every real hour, in local time."""
    current = start.astimezone(UTC)
    result = []
    while current < end.astimezone(UTC):
        result.append(current.astimezone(start.tzinfo))
        current += timedelta(hours=1)
    return result


def rows(
    start: datetime, end: datetime, profile: Profile
) -> Iterable[tuple[float, float]]:
    """Yield the hourly values, None leaves out an hour."""
    for moment in hours(start, end):
        value = profile(moment) if callable(profile) else profile
        if value is not None:
            yield moment.timestamp(), value


def column(start: datetime, end: datetime, profile: Profile) -> Column:
    """Return the hourly values of a meter."""
    return Column(rows(start, end, profile))


def daily(**by_hour: float) -> Callable[[datetime], float]:
    """Return a profile which is the same every day: h12=0.5 is noon."""
    return lambda moment: by_hour.get(f"h{moment.hour}", 0.0)
