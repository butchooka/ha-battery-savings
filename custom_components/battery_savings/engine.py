"""What a battery really brings, calculated hour by hour.

The idea: without the battery, stored solar power would have been fed into the grid,
and the power from the battery would have been bought. So for every hour

    savings = to the house x price + to the grid x compensation
              - from solar x compensation - from the grid x price

Losses need no extra term. They are the difference between what went in and what
came out, and only what came out earns money.

The meters of the installation tell where the energy came from and where it went.
Everything here is measured in kWh on the side of the house, called AC below.
"""

from array import array
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import isnan

from .const import Topology
from .hourly import Column, Ledger
from .periods import HOUR, Span


@dataclass(frozen=True, slots=True)
class BatterySpec:
    """Properties of a battery."""

    key: str
    topology: Topology = Topology.AC
    # Efficiency of the inverter between a DC battery and the house, 0 to 1
    inverter: float = 1.0
    capacity: float | None = None
    # The solar meter already contains what the battery delivers.
    solar_after: bool = False


@dataclass(slots=True)
class BatteryMeters:
    """Hourly values of a battery."""

    charge: Column = field(default_factory=Column)
    discharge: Column = field(default_factory=Column)
    solar_input: Column = field(default_factory=Column)
    soc: Column = field(default_factory=Column)

    def first(self, topology: Topology) -> float | None:
        """Return the first hour with all required values."""
        incoming = [self.charge.first]
        if topology is Topology.HYBRID:
            # Charging from the grid is optional for a hybrid device.
            incoming = [self.solar_input.first]
        firsts = [*incoming, self.discharge.first]
        if any(first is None for first in firsts):
            return None
        return max(first for first in firsts if first is not None)


@dataclass(slots=True)
class SiteMeters:
    """Hourly values of the installation, each one the sum of all its meters."""

    solar: Column | None = None
    grid_import: Column | None = None
    grid_export: Column | None = None


@dataclass(frozen=True, slots=True)
class _Flow:
    """What the house sees of a battery in one hour."""

    spec: BatterySpec
    charged: float
    discharged: float
    # The part of the charged energy which does not come from own panels
    taken: float


@dataclass(frozen=True, slots=True)
class Figures:
    """Result of a battery for one period."""

    charged: float | None = None
    discharged: float | None = None
    stored: float | None = None
    loss: float | None = None
    efficiency: float | None = None
    savings: float | None = None
    from_grid: float | None = None
    to_grid: float | None = None
    since: float | None = None
    complete: bool = False


@dataclass(frozen=True, slots=True)
class SiteFigures:
    """Result of the installation for one period."""

    total_savings: float | None = None
    solar_savings: float | None = None
    battery_savings: float | None = None
    self_sufficiency: float | None = None
    self_sufficiency_without: float | None = None
    self_consumption: float | None = None
    self_consumption_without: float | None = None
    since: float | None = None
    complete: bool = False


_BATTERY_METRICS = (
    "charged",
    "discharged",
    "stored",
    "savings",
    "from_grid",
    "to_grid",
)
_SITE_METRICS = (
    "production",
    "consumption",
    "import",
    "export",
    "import_without",
    "export_without",
    "total_savings",
    "solar_savings",
    "battery_savings",
)
_MONEY = {"savings", "battery_savings", "solar_savings", "total_savings"}
# Below this, a percentage of the charged energy says nothing.
_MIN_CHARGE = 0.1


def _number(value: float) -> float:
    """Return zero for a missing hour, and for the rare negative correction."""
    return value if value > 0 else 0.0


def _grid_shares(
    flows: Sequence[_Flow], bought: float, sold: float, sun: float | None
) -> tuple[float, float]:
    """Return what came from the grid, and what was delivered to it.

    A cloud or a kettle causes import in the same hour in which the battery stores
    surplus. Hourly values cannot show this. But batteries follow the meter at the grid,
    so if the panels delivered at least as much as was charged, it was surplus.
    """
    charged = sum(flow.charged for flow in flows)
    discharged = sum(flow.discharged for flow in flows)
    taken = sum(flow.taken for flow in flows)
    # Import (+) or export (-) as it would have been without the batteries
    without = bought - sold + discharged - charged
    from_grid = min(bought, taken, max(0.0, charged - max(0.0, -without)))
    to_grid = min(sold, max(0.0, discharged - max(0.0, without)))
    if sun is None:
        return from_grid, to_grid
    # A hybrid device stores its own surplus directly, and not with its AC input.
    if taken <= sun and not any(
        flow.taken for flow in flows if flow.spec.topology is Topology.HYBRID
    ):
        from_grid = 0.0
    # What the panels cannot have delivered came from somewhere else.
    return (
        max(from_grid, min(bought, taken - sun)),
        max(to_grid, min(discharged, sold - sun)),
    )


class Calculation:
    """Calculate all hours, and later only the new ones."""

    def __init__(
        self,
        batteries: Mapping[str, tuple[BatterySpec, BatteryMeters]],
        site: SiteMeters,
        *,
        priced: bool = True,
    ) -> None:
        """Initialize."""
        self.batteries = batteries
        self._site = site
        # Without any price, all amounts of money stay unknown.
        self.priced = priced
        self._starts = {
            key: meters.first(spec.topology)
            for key, (spec, meters) in batteries.items()
        }
        firsts = [start for start in self._starts.values() if start is not None]
        balance = self._balance_start()
        if balance is not None:
            firsts.append(balance)
        self.ledger = Ledger(
            min(firsts, default=0.0),
            [
                *(
                    f"{key}.{metric}"
                    for key in batteries
                    for metric in _BATTERY_METRICS
                ),
                *_SITE_METRICS,
            ],
        )
        self.empty = not firsts
        self._levels: dict[str, float] = {}

    def _balance_start(self) -> float | None:
        """Return the first hour for which the whole installation is known."""
        site = self._site
        firsts = [
            column.first if column is not None else None
            for column in (site.solar, site.grid_import, site.grid_export)
        ]
        if any(first is None for first in firsts):
            return None
        return max(first for first in firsts if first is not None)

    def extend(self, end: float, buy: Sequence[float], sell: Sequence[float]) -> None:
        """Calculate until the end. Prices have one value per hour of the ledger."""
        if self.empty:
            return
        ledger = self.ledger
        begin = ledger.count
        first = ledger.end
        count = round((end - first) / HOUR)
        if count <= 0:
            return

        def aligned(column: Column | None) -> array[float] | None:
            return None if column is None else column.aligned(first, count)

        solar = aligned(self._site.solar)
        grid_import = aligned(self._site.grid_import)
        grid_export = aligned(self._site.grid_export)
        solar_first = self._first_of(self._site.solar)
        import_first = self._first_of(self._site.grid_import)
        export_first = self._first_of(self._site.grid_export)
        balance = self._balance_start()
        balance_first = float("inf") if balance is None else balance
        batteries = [
            (
                spec,
                self._starts[key],
                meters.charge.aligned(first, count),
                meters.discharge.aligned(first, count),
                meters.solar_input.aligned(first, count),
                meters.soc.aligned(first, count),
            )
            for key, (spec, meters) in self.batteries.items()
        ]

        for hour in range(count):
            start = first + hour * HOUR
            values: dict[str, float] = {}
            flows: list[_Flow] = []
            for spec, since, charge, discharge, solar_input, soc in batteries:
                if since is None or start < since:
                    continue
                incoming = _number(charge[hour])
                values.update(
                    self._battery_hour(
                        spec,
                        incoming,
                        _number(discharge[hour]),
                        _number(solar_input[hour]),
                        soc[hour],
                    )
                )
                # The house only sees what is left behind the inverter.
                is_dc = spec.topology is Topology.DC
                factor = spec.inverter if is_dc else 1.0
                flows.append(
                    _Flow(
                        spec,
                        charged=values[f"{spec.key}.charged"] * factor,
                        discharged=values[f"{spec.key}.discharged"] * factor,
                        taken=0.0 if is_dc else incoming,
                    )
                )
            charged = sum(flow.charged for flow in flows)
            discharged = sum(flow.discharged for flow in flows)
            taken = sum(flow.taken for flow in flows)

            bought = sold = 0.0
            if grid_import is not None and start >= import_first:
                bought = _number(grid_import[hour])
            if grid_export is not None and start >= export_first:
                sold = _number(grid_export[hour])

            metered = _number(solar[hour]) if solar is not None else 0.0
            # A solar meter behind a battery already contains its output.
            behind = [flow for flow in flows if flow.spec.solar_after]
            sun = None
            if start >= solar_first:
                sun = max(0.0, metered - sum(flow.discharged for flow in behind))
            from_grid, to_grid = _grid_shares(flows, bought, sold, sun)
            price = buy[begin + hour]
            compensation = sell[begin + hour]
            savings = 0.0
            for flow in flows:
                expensive = from_grid * flow.taken / taken if taken else 0.0
                exported = to_grid * flow.discharged / discharged if discharged else 0.0
                result = (
                    (flow.discharged - exported) * price
                    + exported * compensation
                    - (flow.charged - expensive) * compensation
                    - expensive * price
                )
                values[f"{flow.spec.key}.savings"] = result
                values[f"{flow.spec.key}.from_grid"] = expensive
                values[f"{flow.spec.key}.to_grid"] = exported
                savings += result
            if flows:
                values["battery_savings"] = savings

            if start >= balance_first:
                before = sum(flow.charged - flow.discharged for flow in behind)
                beside = discharged - charged + before
                consumption = metered + bought - sold + beside
                total = consumption * price - bought * price + sold * compensation
                values["production"] = metered + before
                values["consumption"] = consumption
                values["import"] = bought
                values["export"] = sold
                values["import_without"] = bought + (discharged - to_grid) - from_grid
                values["export_without"] = sold + (charged - from_grid) - to_grid
                values["total_savings"] = total
                values["solar_savings"] = total - savings
            if not self.priced:
                values = {
                    key: value
                    for key, value in values.items()
                    if key.rpartition(".")[2] not in _MONEY
                }
            ledger.add(values)

    @staticmethod
    def _first_of(column: Column | None) -> float:
        """Return the first hour of a meter."""
        if column is None or column.first is None:
            return float("inf")
        return column.first

    def _battery_hour(
        self,
        spec: BatterySpec,
        charge: float,
        discharge: float,
        solar_input: float,
        soc: float,
    ) -> dict[str, float]:
        """Return the energy of one hour, as it was measured."""
        if spec.topology is Topology.HYBRID:
            # Solar power which leaves the device in the same hour was not stored.
            solar = solar_input * spec.inverter
            direct = min(solar, discharge)
            charge += solar - direct
            discharge -= direct
        values = {
            f"{spec.key}.charged": charge,
            f"{spec.key}.discharged": discharge,
        }
        if spec.capacity and not isnan(soc):
            level = soc / 100 * spec.capacity
            values[f"{spec.key}.stored"] = level - self._levels.get(spec.key, level)
            self._levels[spec.key] = level
        return values

    def battery(self, key: str, span: Span) -> Figures:
        """Return the result of a battery."""
        ledger = self.ledger
        charged = ledger.total(f"{key}.charged", span)
        discharged = ledger.total(f"{key}.discharged", span)
        if charged is None or discharged is None:
            return Figures()
        stored = ledger.total(f"{key}.stored", span)
        efficiency = None
        if charged >= _MIN_CHARGE:
            # An idle battery loses more of its content than what comes out.
            efficiency = max(0.0, (discharged + (stored or 0.0)) / charged * 100)
        return Figures(
            charged=charged,
            discharged=discharged,
            stored=stored,
            loss=charged - discharged - (stored or 0.0),
            efficiency=efficiency,
            savings=ledger.total(f"{key}.savings", span),
            from_grid=ledger.total(f"{key}.from_grid", span),
            to_grid=ledger.total(f"{key}.to_grid", span),
            since=ledger.since.get(f"{key}.charged"),
            complete=ledger.covers(f"{key}.charged", span),
        )

    def site(self, span: Span) -> SiteFigures:
        """Return the result of the whole installation."""
        ledger = self.ledger
        battery_savings = ledger.total("battery_savings", span)
        consumption = ledger.total("consumption", span)
        production = ledger.total("production", span)
        if consumption is None or production is None:
            return SiteFigures(
                battery_savings=battery_savings,
                since=ledger.since.get("battery_savings"),
                complete=ledger.covers("battery_savings", span),
            )

        def share(part: str, whole: float) -> float | None:
            value = ledger.total(part, span)
            if value is None or whole < _MIN_CHARGE:
                return None
            return min(100.0, max(0.0, (1 - value / whole) * 100))

        return SiteFigures(
            total_savings=ledger.total("total_savings", span),
            solar_savings=ledger.total("solar_savings", span),
            battery_savings=battery_savings,
            self_sufficiency=share("import", consumption),
            self_sufficiency_without=share("import_without", consumption),
            self_consumption=share("export", production),
            self_consumption_without=share("export_without", production),
            since=ledger.since.get("consumption"),
            complete=ledger.covers("consumption", span),
        )
