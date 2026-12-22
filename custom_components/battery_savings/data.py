"""Collect all meters and turn them into results."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from homeassistant.const import (
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityStateAttribute,
    UnitOfEnergy,
)
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .const import Period, PowerSign, Scope, Topology
from .dashboard import GridPrice, Sources, async_read_dashboard
from .engine import BatteryMeters, Calculation, Figures, SiteFigures, SiteMeters
from .hourly import Column
from .payback import Investment, MonthlyValues, evaluate, scopes_of
from .periods import HOUR, Span, last_days, span_of, start_of_month
from .prices import PriceMeters, prices_from_list, prices_from_meters
from .reader import Role, Statistic, async_describe, async_read, total_of
from .settings import BatterySettings, InstallationSettings, read_price_list

_CENTS = {"ct", "cent", "cents", "c", "¢", "p", "øre", "öre"}
# Statistics are complete a few seconds after the hour. This also covers short delays.
_OVERLAP = 6 * HOUR
DAY = 24 * HOUR


@dataclass(slots=True)
class Results:
    """Everything the sensors show."""

    batteries: dict[str, dict[Period, Figures]] = field(default_factory=dict)
    recent: dict[str, Figures] = field(default_factory=dict)
    monthly: dict[str, dict[date, Figures]] = field(default_factory=dict)
    cycles: dict[str, float | None] = field(default_factory=dict)
    standby: dict[str, float | None] = field(default_factory=dict)
    site: dict[Period, SiteFigures] = field(default_factory=dict)
    investments: dict[Scope, Investment] = field(default_factory=dict)
    cost_per_kwh: float | None = None
    buy: float | None = None
    sell: float | None = None


class MissingStatisticsError(Exception):
    """A required statistic does not exist."""

    def __init__(self, statistic_ids: list[str]) -> None:
        """Initialize."""
        super().__init__(", ".join(statistic_ids))
        self.statistic_ids = statistic_ids


class PriceUnavailableError(Exception):
    """The entity of a price is not available, and no earlier price is known."""

    def __init__(self, entity_id: str) -> None:
        """Initialize."""
        super().__init__(entity_id)
        self.entity_id = entity_id


class Installation:
    """All meters of an installation."""

    def __init__(self, hass: HomeAssistant, settings: InstallationSettings) -> None:
        """Initialize."""
        self._hass = hass
        self.settings = settings
        self.sources = Sources()
        self.statistics: dict[str, Statistic] = {}
        self.calculation: Calculation | None = None
        self.buy: list[float] = []
        self.sell: list[float] = []
        self._columns: dict[str, Column] = {}
        # Last known price per kWh of each price entity
        self._entity_prices: dict[str, float] = {}

    async def async_find_sources(self) -> Sources:
        """Return the meters and prices, from the energy dashboard or the options."""
        sources = (await async_read_dashboard(self._hass)).sources
        if not self.settings.from_dashboard:
            sources.solar = self.settings.solar
            sources.grid_import = self.settings.grid_import
            sources.grid_export = self.settings.grid_export
        if self.settings.price_list:
            sources.buy = []
            sources.sell = []
        return sources

    async def async_load(self) -> None:
        """Read the complete history."""
        self.sources = await self.async_find_sources()
        await self._async_describe()
        self._columns = {}
        await self._async_read(None)

    async def async_append(self) -> None:
        """Read only the last hours."""
        await self._async_read(dt_util.utcnow().timestamp() - _OVERLAP)

    async def _async_describe(self) -> None:
        """Find out which statistics are needed and what they measure."""
        settings = self.settings
        sources = self.sources
        required = {
            statistic_id
            for battery in settings.batteries
            for statistic_id in battery.statistics
        }
        wanted = {
            *required,
            *sources.solar,
            *sources.grid_import,
            *sources.grid_export,
        }
        for price in (*sources.buy, *sources.sell):
            wanted.update(
                item for item in (price.energy, price.money, price.entity) if item
            )
        self.statistics = await async_describe(self._hass, wanted)
        if missing := sorted(required - self.statistics.keys()):
            raise MissingStatisticsError(missing)

    async def _async_read(self, start: float | None) -> None:
        """Read the current prices, and all columns since a moment."""
        for price in (*self.sources.buy, *self.sources.sell):
            if price.entity:
                current = self._current_price(price.entity)
                if current is not None:
                    self._entity_prices[price.entity] = current
        counters = [
            key
            for key, item in self.statistics.items()
            if item.role in (Role.ENERGY, Role.MONEY)
        ]
        measurements = [
            key
            for key, item in self.statistics.items()
            if item.role in (Role.POWER, Role.PERCENT, Role.PRICE)
        ]
        columns = {
            **await async_read(self._hass, counters, "change", start),
            **await async_read(self._hass, measurements, "mean", start),
        }
        for key, column in columns.items():
            if known := self._columns.get(key):
                known.extend(column.rows())
            else:
                self._columns[key] = column

    def _column(self, statistic_id: str | None) -> Column | None:
        """Return the hourly energy, power is already in kW and so also kWh."""
        return self._columns.get(statistic_id) if statistic_id else None

    def energy(self, statistic_id: str, span: Span) -> float | None:
        """Return the energy a single meter has measured."""
        column = self._column(statistic_id)
        return column.total(span) if column else None

    def _sum(self, statistic_ids: Iterable[str]) -> Column | None:
        """Return the sum of several meters, None if there is none."""
        columns = [
            column for key in statistic_ids if (column := self._column(key)) is not None
        ]
        return total_of(columns) if columns else None

    def battery_meters(self, battery: BatterySettings) -> BatteryMeters:
        """Return the hourly values of a battery."""
        meters = BatteryMeters(
            solar_input=self._column(battery.solar_input) or Column(),
            soc=self._column(battery.soc) or Column(),
        )
        if (power := self._column(battery.power)) is not None:
            sign = 1 if battery.power_sign is PowerSign.CHARGING else -1
            meters.charge = Column(
                (start, max(0.0, value * sign)) for start, value in power.rows()
            )
            meters.discharge = Column(
                (start, max(0.0, -value * sign)) for start, value in power.rows()
            )
            return meters
        for name, main, earlier in (
            ("charge", battery.charge, battery.charge_before),
            ("discharge", battery.discharge, battery.discharge_before),
        ):
            column = (self._column(main) or Column()).preceded_by(self._column(earlier))
            setattr(meters, name, column)
        return meters

    def calculate(self, now: datetime) -> Results:
        """Calculate everything. This takes a moment, so it runs in the executor."""
        settings = self.settings
        site = SiteMeters(
            self._sum(self.sources.solar),
            self._sum(self.sources.grid_import),
            self._sum(self.sources.grid_export),
        )
        calculation = Calculation(
            {
                battery.key: (battery.spec, self.battery_meters(battery))
                for battery in settings.batteries
            },
            site,
            priced=bool(settings.price_list or self._priced(self.sources.buy)),
        )
        end = now.replace(minute=0, second=0, microsecond=0).timestamp()
        first = calculation.ledger.first
        count = max(0, round((end - first) / HOUR)) if not calculation.empty else 0
        self.buy, self.sell = self._prices(first, count)
        calculation.extend(end, self.buy, self.sell)
        self.calculation = calculation

        results = Results(
            site={period: calculation.site(span_of(period, now)) for period in Period},
            buy=self.buy[-1] if self.buy and calculation.priced else None,
            sell=self.sell[-1] if self.sell and calculation.priced else None,
        )
        for battery in settings.batteries:
            self._battery_results(results, battery, now)
        self._investments(results, site.solar, now)
        return results

    def _battery_results(
        self, results: Results, battery: BatterySettings, now: datetime
    ) -> None:
        """Add the results of a battery."""
        calculation = self.calculation
        assert calculation is not None
        key = battery.key
        results.batteries[key] = {
            period: calculation.battery(key, span_of(period, now)) for period in Period
        }
        results.recent[key] = calculation.battery(key, last_days(now, 30))
        results.monthly[key] = {}
        for offset in range(-24, 1):
            start = start_of_month(now, offset)
            end = start_of_month(now, offset + 1)
            figures = calculation.battery(key, Span(start.timestamp(), end.timestamp()))
            if figures.charged is not None:
                results.monthly[key][start.date()] = figures
        total = results.batteries[key][Period.TOTAL].discharged
        capacity = battery.spec.capacity
        results.cycles[key] = total / capacity if total and capacity else None
        results.standby[key] = self._standby(battery, now)

    def _standby(self, battery: BatterySettings, now: datetime) -> float | None:
        """Return the average power in W while the battery neither fills nor empties.

        This is what the device itself needs. It can only be seen at the plug.
        """
        soc = self._column(battery.soc)
        if soc is None or battery.topology is not Topology.AC or not len(soc):
            return None
        span = last_days(now, 30)
        count = round((span.end - span.start) / HOUR)
        meters = self.battery_meters(battery)
        charge = meters.charge.aligned(span.start, count)
        discharge = meters.discharge.aligned(span.start, count)
        level = soc.aligned(span.start, count)
        idle = [
            charge[hour]
            for hour in range(1, count)
            if level[hour] <= level[hour - 1]
            and 0 <= charge[hour] < 0.1
            and not discharge[hour] > 0.001
        ]
        # Less than a day of idle hours is only noise.
        return sum(idle) / len(idle) * 1000 if len(idle) >= 24 else None

    @staticmethod
    def _priced(prices: list[GridPrice]) -> bool:
        """Return True if there is any information about a price."""
        return any(
            price.money or price.entity or price.number is not None for price in prices
        )

    def _prices(self, first: float, count: int) -> tuple[list[float], list[float]]:
        """Return both prices for every hour."""
        if self.settings.price_list:
            zone = dt_util.get_default_time_zone()
            rows = read_price_list(self.settings.price_list, zone)
            return prices_from_list(rows, first, count)
        return (
            prices_from_meters(self._price_meters(self.sources.buy), first, count),
            prices_from_meters(self._price_meters(self.sources.sell), first, count),
        )

    def _price_meters(self, prices: list[GridPrice]) -> PriceMeters:
        """Return what is known about the price of one direction."""
        meters = PriceMeters()
        with_money = [
            item for item in prices if item.money and self._column(item.money)
        ]
        if with_money:
            meters.energy = self._sum(item.energy for item in with_money) or Column()
            meters.money = (
                self._sum(item.money for item in with_money if item.money) or Column()
            )
        if len(prices) == 1 and (recorded := self._column(prices[0].entity)):
            factor = self._price_factor(prices[0].entity)
            meters.recorded = Column(
                (start, value * factor) for start, value in recorded.rows()
            )
        for price in prices:
            current = (
                self._entity_prices.get(price.entity) if price.entity else price.number
            )
            if current is not None:
                meters.current = current
                return meters
        missing = next((price.entity for price in prices if price.entity), None)
        if missing and not len(meters.money) and not len(meters.recorded):
            raise PriceUnavailableError(missing)
        return meters

    def _current_price(self, entity_id: str) -> float | None:
        """Return the current price per kWh, None if it is not available."""
        state = self._hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            return float(state.state) * self._price_factor(entity_id)
        except ValueError:
            return None

    def _price_factor(self, entity_id: str | None) -> float:
        """Return the factor from the unit of a price to the currency per kWh."""
        state = self._hass.states.get(entity_id) if entity_id else None
        attributes: dict[str, Any] = dict(state.attributes) if state else {}
        unit = attributes.get(EntityStateAttribute.UNIT_OF_MEASUREMENT) or ""
        currency, _, per = (part.strip() for part in unit.partition("/"))
        factor = 0.01 if currency.lower() in _CENTS else 1.0
        if per in EnergyConverter.VALID_UNITS:
            factor *= EnergyConverter.convert(1, UnitOfEnergy.KILO_WATT_HOUR, per)
        return factor

    def _investments(
        self, results: Results, solar: Column | None, now: datetime
    ) -> None:
        """Evaluate the bookings."""
        bookings = self.settings.bookings
        calculation = self.calculation
        assert calculation is not None
        ledger = calculation.ledger
        metrics = {Scope.SOLAR: "solar_savings", Scope.BATTERY: "battery_savings"}
        production: dict[date, float] = {}
        savings: dict[Scope, dict[date, float]] = {scope: {} for scope in metrics}
        for offset in range(-12, 0):
            start = start_of_month(now, offset)
            span = Span(start.timestamp(), start_of_month(now, offset + 1).timestamp())
            for scope, metric in metrics.items():
                total = ledger.total(metric, span)
                if total is not None and ledger.covers(metric, span):
                    savings[scope][start.date()] = total
            # A meter which was installed on the first day still has a full month.
            if solar is not None and (solar.first or span.end) <= span.start + DAY:
                production[start.date()] = solar.total(span) or 0.0
        values = MonthlyValues(savings, production)

        cumulative = {
            scope: list(ledger.cumulative(metric)) for scope, metric in metrics.items()
        }
        cumulative[Scope.TOTAL] = _merged(
            cumulative[Scope.SOLAR], cumulative[Scope.BATTERY]
        )
        for scope in scopes_of(bookings):
            results.investments[scope] = evaluate(
                scope, bookings, values, cumulative[scope], now
            )
        discharged = sum(
            figures[Period.TOTAL].discharged or 0.0
            for figures in results.batteries.values()
        )
        if (battery := results.investments.get(Scope.BATTERY)) and discharged:
            results.cost_per_kwh = battery.invested / discharged


def _merged(
    first: list[tuple[float, float]], second: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """Add two running totals which can start at different times."""
    if not first or not second:
        return first or second
    # Both end with the same hour, so they can be aligned from the end.
    longer, shorter = (first, second) if len(first) >= len(second) else (second, first)
    offset = len(longer) - len(shorter)
    return [
        (start, total + (shorter[index - offset][1] if index >= offset else 0.0))
        for index, (start, total) in enumerate(longer)
    ]
