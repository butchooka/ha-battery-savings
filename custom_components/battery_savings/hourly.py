"""Hourly values on a common time line."""

from array import array
from bisect import bisect_left
from collections.abc import Iterable, Mapping
from math import isnan, nan

from .periods import HOUR, Span


class Column:
    """Values of one meter. Hours without a value are not a number."""

    def __init__(self, rows: Iterable[tuple[float, float]] = ()) -> None:
        """Initialize."""
        self._starts = array("d")
        self._values = array("d")
        self.extend(rows)

    def __len__(self) -> int:
        """Return the number of hours with a value."""
        return len(self._starts)

    @property
    def first(self) -> float | None:
        """Return the start of the first hour with a value."""
        return self._starts[0] if self._starts else None

    @property
    def end(self) -> float | None:
        """Return the end of the last hour with a value."""
        return self._starts[-1] + HOUR if self._starts else None

    def extend(self, rows: Iterable[tuple[float, float]]) -> None:
        """Append hours, known hours are skipped."""
        last = self._starts[-1] if self._starts else float("-inf")
        for start, value in rows:
            if start > last:
                last = start
                self._starts.append(start)
                self._values.append(value)

    def rows(self, before: float = float("inf")) -> Iterable[tuple[float, float]]:
        """Yield all hours which start before a moment."""
        stop = bisect_left(self._starts, before)
        return zip(self._starts[:stop], self._values[:stop], strict=True)

    def preceded_by(self, earlier: Column | None) -> Column:
        """Return the values, with those of another meter before the first hour."""
        if earlier is None:
            return self
        if self.first is None:
            return earlier
        combined = Column(earlier.rows(self.first))
        combined.extend(self.rows())
        return combined

    def total(self, span: Span) -> float | None:
        """Return the sum of the hours within a span, None if there are none."""
        begin = bisect_left(self._starts, span.start)
        end = bisect_left(self._starts, span.end)
        return sum(self._values[begin:end]) if end > begin else None

    def aligned(self, first: float, count: int) -> array[float]:
        """Return one value per hour, starting with the given hour."""
        result = array("d", [nan]) * count
        for index in range(bisect_left(self._starts, first), len(self._starts)):
            position = round((self._starts[index] - first) / HOUR)
            if position >= count:
                break
            result[position] = self._values[index]
        return result


class Ledger:
    """Running totals per hour, so the total of any period is a subtraction."""

    def __init__(self, first: float, names: Iterable[str]) -> None:
        """Initialize."""
        self.first = first
        self._sums = {name: array("d", [0.0]) for name in names}
        self.since: dict[str, float] = {}

    @property
    def count(self) -> int:
        """Return the number of calculated hours."""
        return len(next(iter(self._sums.values()))) - 1 if self._sums else 0

    @property
    def end(self) -> float:
        """Return the end of the last calculated hour."""
        return self.first + self.count * HOUR

    def add(self, values: Mapping[str, float]) -> None:
        """Append one hour, metrics without a value are unknown in this hour."""
        start = self.end
        for name, sums in self._sums.items():
            value = values.get(name)
            if value is None or isnan(value):
                sums.append(sums[-1])
                continue
            self.since.setdefault(name, start)
            sums.append(sums[-1] + value)

    def position(self, moment: float) -> int:
        """Return the number of hours which start before the moment."""
        return min(max(0, -int((self.first - moment) // HOUR)), self.count)

    def total(self, name: str, span: Span) -> float | None:
        """Return the sum of a metric, None before its first value."""
        since = self.since.get(name)
        if since is None or span.end <= since:
            return None
        sums = self._sums[name]
        return sums[self.position(span.end)] - sums[self.position(span.start)]

    def hourly(self, name: str, span: Span) -> Iterable[float]:
        """Yield the value of every hour within the span."""
        sums = self._sums[name]
        for index in range(self.position(span.start), self.position(span.end)):
            yield sums[index + 1] - sums[index]

    def covers(self, name: str, span: Span) -> bool:
        """Return True if the metric was known during the whole span.

        The span of everything starts with the first value, so it is always complete.
        """
        since = self.since.get(name)
        return since is not None and (span.start <= 0 or since <= span.start)

    def cumulative(self, name: str) -> Iterable[tuple[float, float]]:
        """Yield start and running total of each hour since the first value."""
        since = self.since.get(name)
        if since is None:
            return
        sums = self._sums[name]
        for index in range(self.position(since), self.count):
            yield self.first + index * HOUR, sums[index + 1]
