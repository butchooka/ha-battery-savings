"""Example calculation for a battery which is about to be set up."""

from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import datetime

from homeassistant.const import PERCENTAGE, EntityStateAttribute, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .connection import describe, find_connection
from .const import Level, Period, Topology
from .data import Installation, PriceUnavailableError
from .engine import Calculation, Figures
from .periods import Span, last_days, span_of
from .reader import Role
from .settings import BatterySettings, InstallationSettings
from .texts import Texts

# At the connection, even good devices rarely reach more than this in percent.
_TOO_GOOD = 85


async def async_battery_preview(
    hass: HomeAssistant, site: InstallationSettings, battery: BatterySettings
) -> Mapping[str, str]:
    """Calculate a month with the real meters and describe the result."""
    installation = Installation(hass, replace(site, batteries=[battery], bookings=[]))
    await installation.async_load()
    now = dt_util.now()
    try:
        await hass.async_add_executor_job(installation.calculate, now)
    except PriceUnavailableError:
        # The energy is still worth a look. Without prices, no money is shown.
        installation.sources.buy = []
        installation.sources.sell = []
        await hass.async_add_executor_job(installation.calculate, now)
    calculation = installation.calculation
    assert calculation is not None

    texts = await Texts.async_create(hass)
    period, span = _example_span(calculation, battery.key, now)
    total = calculation.battery(battery.key, span_of(Period.TOTAL, now))
    columns = {"total": total}
    if period != "total":
        columns = {period: calculation.battery(battery.key, span), **columns}
    better: dict[str, str] = {}
    if battery.topology is not Topology.DC:
        better = find_connection(
            hass, (battery.charge, battery.discharge, battery.power)
        )
    price_unit = f"{hass.config.currency}/{UnitOfEnergy.KILO_WATT_HOUR}"
    buy, sell = installation.buy, installation.sell
    return {
        "name": battery.name,
        "period": texts.option("example", period),
        "meters": "\n".join(_meter_rows(hass, installation, battery, span, texts)),
        "results": "\n".join(_result_rows(columns, hass.config.currency, texts)),
        "buy": texts.number(
            buy[-1] if buy and calculation.priced else None, price_unit, 4
        ),
        "sell": texts.number(
            sell[-1] if sell and calculation.priced else None, price_unit, 4
        ),
        "since": Texts.nothing
        if total.since is None
        else texts.day(
            dt_util.as_local(dt_util.utc_from_timestamp(total.since)).date()
        ),
        "notes": "\n".join(
            f"- {texts.option('note', note, meters=meters)}"
            for meters in (
                "".join(f"\n    - {row}" for row in describe(hass, better, texts)),
            )
            for note in _notes(installation, battery, total, has_better=bool(better))
        ),
    }


def _result_rows(
    columns: Mapping[str, Figures], currency: str, texts: Texts
) -> Iterator[str]:
    """Yield a table with one column per period."""
    headers = [texts.option("example", period) for period in columns]
    yield f"| | {' | '.join(headers)} |"
    yield f"|---|{'---:|' * len(headers)}"
    kwh = UnitOfEnergy.KILO_WATT_HOUR
    for metric, unit, digits in (
        ("charged", kwh, 2),
        ("discharged", kwh, 2),
        ("loss", kwh, 2),
        ("efficiency", PERCENTAGE, 1),
        ("savings", currency, 2),
    ):
        values = [
            texts.number(getattr(figures, metric), unit, digits)
            for figures in columns.values()
        ]
        yield f"| {texts.option('statistic', metric)} | {' | '.join(values)} |"


def _example_span(
    calculation: Calculation, key: str, now: datetime
) -> tuple[str, Span]:
    """Return the last complete month, or what is available instead."""
    for name, span in (
        ("last_month", span_of(Period.LAST_MONTH, now)),
        ("last_30_days", last_days(now, 30)),
    ):
        figures = calculation.battery(key, span)
        if figures.charged and figures.complete:
            return name, span
    return "total", span_of(Period.TOTAL, now)


def _meter_rows(
    hass: HomeAssistant,
    installation: Installation,
    battery: BatterySettings,
    span: Span,
    texts: Texts,
) -> Iterator[str]:
    """Yield one row of a table for each meter, so mix-ups are easy to see."""
    for purpose, statistic_id in (
        ("charge", battery.charge),
        ("charge_before", battery.charge_before),
        ("discharge", battery.discharge),
        ("discharge_before", battery.discharge_before),
        ("power", battery.power),
        ("solar_input", battery.solar_input),
        ("soc", battery.soc),
    ):
        if not statistic_id:
            continue
        item = installation.statistics[statistic_id]
        total = None
        if item.role in (Role.ENERGY, Role.POWER) and purpose != "power":
            total = installation.energy(statistic_id, span)
        kind = {Role.ENERGY: "energy", Role.POWER: "power"}.get(
            item.role or Role.PERCENT, "level"
        )
        cells = (
            f"{texts.option('meter', purpose)} ({texts.option('meter_kind', kind)})",
            item.name,
            _current(hass, statistic_id, texts),
            texts.number(total, UnitOfEnergy.KILO_WATT_HOUR),
        )
        yield f"| {' | '.join(cell.replace('|', '/') for cell in cells)} |"


def _current(hass: HomeAssistant, entity_id: str, texts: Texts) -> str:
    """Return the current value of an entity."""
    state = hass.states.get(entity_id)
    if state is None:
        return Texts.nothing
    try:
        value = float(state.state)
    except ValueError:
        return Texts.nothing
    unit = state.attributes.get(EntityStateAttribute.UNIT_OF_MEASUREMENT, "")
    return texts.number(value, unit)


def _notes(
    installation: Installation,
    battery: BatterySettings,
    figures: Figures,
    *,
    has_better: bool,
) -> list[str]:
    """Return everything the user should check before saving."""
    notes = []
    efficiency = figures.efficiency
    if figures.charged is None or figures.discharged is None:
        notes.append("no_data")
    elif efficiency is not None and efficiency > 102:
        notes.append("swapped")
    elif battery.level is Level.CONNECTION and efficiency and efficiency > _TOO_GOOD:
        notes.append("too_good")
    if battery.topology is Topology.AC and battery.level is Level.BATTERY:
        notes.append("battery_level")
    if has_better:
        notes.append("other_meters")
    if not installation.sources.complete:
        notes.append("no_grid")
    if not installation.sources.buy and not installation.settings.price_list:
        notes.append("no_price")
    return notes or ["fine"]
