"""Sensors of the Battery Savings integration."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any, override

from homeassistant.components.sensor import (
    DOMAIN as SENSOR_DOMAIN,
    SensorDeviceClass,
    SensorEntity,
)
from homeassistant.const import (
    MATCH_ALL,
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, Group, Level, Period, Scope, Topology
from .coordinator import BatterySavingsConfigEntry, BatterySavingsCoordinator
from .data import Results
from .engine import Figures, SiteFigures
from .payback import scopes_of
from .settings import BatterySettings
from .texts import Texts

# The coordinator reads the statistics, the sensors only show the result.
PARALLEL_UPDATES = 0

type Value = float | date | None
type Attributes = dict[str, Any]


def _no_attributes(_results: Results) -> Attributes:
    """Return nothing, most values explain themselves."""
    return {}


@dataclass(frozen=True, slots=True)
class Description:
    """What a sensor shows."""

    key: str
    value: Callable[[Results], Value]
    attributes: Callable[[Results], Attributes] = _no_attributes
    device_class: SensorDeviceClass | None = None
    unit: str | None = None
    precision: int | None = None
    diagnostic: bool = False


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BatterySavingsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors of the installation and of every battery."""
    coordinator = entry.runtime_data
    settings = coordinator.settings
    texts = await Texts.async_create(hass)
    site_device = DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        entry_type=DeviceEntryType.SERVICE,
    )
    site = [
        BatterySavingsSensor(
            coordinator, item, site_device, entry.entry_id, settings.object_id
        )
        for item in site_sensors(coordinator)
    ]
    batteries = {
        battery.key: [
            BatterySavingsSensor(
                coordinator,
                item,
                DeviceInfo(
                    identifiers={(DOMAIN, battery.key)},
                    name=battery.name,
                    # Tells on the device page whether the losses are complete
                    model=texts.option("measured", battery.level),
                    entry_type=DeviceEntryType.SERVICE,
                ),
                battery.key,
                battery.object_id,
            )
            for item in battery_sensors(battery, settings.periods, hass.config.currency)
        ]
        for battery in settings.batteries
    }
    _remove_deselected(
        hass, entry, [*site, *(item for items in batteries.values() for item in items)]
    )
    async_add_entities(site)
    for key, sensors in batteries.items():
        async_add_entities(sensors, config_subentry_id=key)


@callback
def _remove_deselected(
    hass: HomeAssistant,
    entry: BatterySavingsConfigEntry,
    sensors: list[BatterySavingsSensor],
) -> None:
    """Remove the registry entries of sensors the options do not ask for."""
    wanted = {sensor.unique_id for sensor in sensors}
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id not in wanted:
            registry.async_remove(entity.entity_id)


def _rounded(value: float | None, digits: int = 3) -> float | None:
    """Return a value which is easy to read in the attributes."""
    return None if value is None else round(value, digits)


def _coverage(figures: Figures | SiteFigures) -> Attributes:
    """Tell since when there is data, and if that is not enough for the period."""
    attributes: Attributes = {}
    if figures.since is not None:
        since = dt_util.utc_from_timestamp(figures.since)
        attributes["data_since"] = dt_util.as_local(since).isoformat()
        attributes["data_complete"] = figures.complete
    return attributes


def _money(
    key: str,
    currency: str,
    value: Callable[[Results], Value],
    attributes: Callable[[Results], Attributes] = _no_attributes,
) -> Description:
    """Return a sensor for an amount of money."""
    return Description(
        key, value, attributes, SensorDeviceClass.MONETARY, currency, precision=2
    )


def _percentage(
    key: str,
    value: Callable[[Results], Value],
    attributes: Callable[[Results], Attributes] = _no_attributes,
    *,
    diagnostic: bool = False,
) -> Description:
    """Return a sensor for a percentage."""
    return Description(
        key,
        value,
        attributes,
        unit=PERCENTAGE,
        precision=1,
        diagnostic=diagnostic,
    )


def battery_sensors(
    battery: BatterySettings, periods: list[Period], currency: str
) -> Iterator[Description]:
    """Yield the sensors of a battery."""
    for period in periods:
        yield from _battery_period_sensors(battery, period, currency)
    if battery.spec.capacity:
        yield Description(
            "cycles", lambda results: results.cycles[battery.key], precision=1
        )
    if battery.soc and battery.topology is Topology.AC:
        yield Description(
            "standby_power",
            lambda results: results.standby[battery.key],
            device_class=SensorDeviceClass.POWER,
            unit=UnitOfPower.WATT,
            precision=1,
            diagnostic=True,
        )


def _battery_period_sensors(
    battery: BatterySettings, period: Period, currency: str
) -> Iterator[Description]:
    """Yield the sensors of a battery for one period."""

    def figures(results: Results) -> Figures:
        return results.batteries[battery.key][period]

    def metric(name: str) -> Callable[[Results], Value]:
        return lambda results: getattr(figures(results), name)

    def coverage(results: Results) -> Attributes:
        return _coverage(figures(results))

    def loss(results: Results) -> Attributes:
        return {
            **coverage(results),
            "stored_change": _rounded(figures(results).stored),
            "includes_inverter_losses": battery.level is Level.CONNECTION,
        }

    def efficiency(results: Results) -> Attributes:
        months = results.monthly[battery.key] if period is Period.TOTAL else {}
        return {
            **coverage(results),
            **({"months": _monthly_rows(months)} if months else {}),
        }

    def savings(results: Results) -> Attributes:
        return {
            **coverage(results),
            "charged_from_grid": _rounded(figures(results).from_grid),
            "discharged_to_grid": _rounded(figures(results).to_grid),
        }

    for name, attributes in (
        ("charged", coverage),
        ("discharged", coverage),
        ("loss", loss),
    ):
        yield Description(
            f"{name}_{period}",
            metric(name),
            attributes,
            SensorDeviceClass.ENERGY,
            UnitOfEnergy.KILO_WATT_HOUR,
            precision=2,
        )
    yield _percentage(f"efficiency_{period}", metric("efficiency"), efficiency)
    yield _money(f"savings_{period}", currency, metric("savings"), savings)


def _monthly_rows(monthly: dict[date, Figures]) -> list[Attributes]:
    """Return one row per month, for example for a Markdown card."""
    return [
        {
            "month": month.strftime("%Y-%m"),
            "charged": _rounded(item.charged),
            "discharged": _rounded(item.discharged),
            "loss": _rounded(item.loss),
            "efficiency": _rounded(item.efficiency, 1),
            "savings": _rounded(item.savings, 2),
        }
        for month, item in monthly.items()
    ]


def site_sensors(coordinator: BatterySavingsCoordinator) -> Iterator[Description]:
    """Yield the sensors of the installation."""
    settings = coordinator.settings
    currency = coordinator.hass.config.currency
    if coordinator.installation.sources.complete:
        for period in settings.periods:
            yield from _site_period_sensors(period, settings.groups, currency)
    yield from _price_sensors(f"{currency}/{UnitOfEnergy.KILO_WATT_HOUR}")
    scopes = scopes_of(settings.bookings)
    for scope in scopes:
        yield from _investment_sensors(scope, currency)
    if Scope.BATTERY in scopes and settings.batteries:
        yield Description(
            "cost_per_stored_kwh",
            lambda results: results.cost_per_kwh,
            unit=f"{currency}/{UnitOfEnergy.KILO_WATT_HOUR}",
            precision=2,
        )


def _site_period_sensors(
    period: Period, groups: list[Group], currency: str
) -> Iterator[Description]:
    """Yield the sensors of the installation for one period."""

    def metric(name: str) -> Callable[[Results], Value]:
        return lambda results: getattr(results.site[period], name)

    def coverage(results: Results) -> Attributes:
        return _coverage(results.site[period])

    if Group.SOLAR in groups:
        for name in ("total_savings", "solar_savings"):
            yield _money(f"{name}_{period}", currency, metric(name), coverage)
    if Group.RATIOS in groups:
        for name in (
            "self_sufficiency",
            "self_sufficiency_without",
            "self_consumption",
            "self_consumption_without",
        ):
            yield _percentage(f"{name}_{period}", metric(name), coverage)


def _price_sensors(unit: str) -> Iterator[Description]:
    """Yield the current prices, and what a battery has to achieve with them."""

    def minimum(results: Results) -> Value:
        """Return the efficiency above which storing solar power saves money."""
        if not results.buy or results.sell is None:
            return None
        return results.sell / results.buy * 100

    yield Description(
        "buy_price",
        lambda results: results.buy,
        unit=unit,
        precision=4,
        diagnostic=True,
    )
    yield Description(
        "sell_price",
        lambda results: results.sell,
        unit=unit,
        precision=4,
        diagnostic=True,
    )
    yield _percentage("minimum_efficiency", minimum, diagnostic=True)


def _investment_sensors(scope: Scope, currency: str) -> Iterator[Description]:
    """Yield the sensors of an investment."""

    def metric(name: str) -> Callable[[Results], Value]:
        return lambda results: getattr(results.investments[scope], name)

    def forecast(results: Results) -> Attributes:
        investment = results.investments[scope]
        attributes: Attributes = {"measured_months": investment.measured_months}
        if investment.reason:
            attributes["reason"] = investment.reason
        return attributes

    for name in ("invested", "saved", "remaining", "balance"):
        yield _money(f"{scope}_{name}", currency, metric(name))
    yield _percentage(f"{scope}_progress", metric("progress"))
    yield Description(
        f"{scope}_payback", metric("payback"), forecast, SensorDeviceClass.DATE
    )


class BatterySavingsSensor(CoordinatorEntity[BatterySavingsCoordinator], SensorEntity):
    """One result.

    There is no state class on purpose. The history is available as external
    statistics, which also cover the time before the setup.
    """

    _attr_has_entity_name = True
    # The attributes explain the value, they do not need a history.
    _unrecorded_attributes = frozenset({MATCH_ALL})

    def __init__(
        self,
        coordinator: BatterySavingsCoordinator,
        description: Description,
        device_info: DeviceInfo,
        owner: str,
        object_id: str,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._description = description
        self._attr_translation_key = description.key
        self._attr_unique_id = f"{owner}_{description.key}"
        self._attr_device_info = device_info
        self._attr_device_class = description.device_class
        self._attr_native_unit_of_measurement = description.unit
        self._attr_suggested_display_precision = description.precision
        if description.diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        # The same ID in every language, so examples and templates work everywhere.
        self.entity_id = f"{SENSOR_DOMAIN}.{object_id}_{description.key}"

    @property
    @override
    def available(self) -> bool:
        """Return False until the first calculation after the start."""
        return super().available and self.coordinator.data is not None

    @property
    @override
    def native_value(self) -> Value:
        """Return the calculated value."""
        value = self._description.value(self.coordinator.data)
        return round(value, 5) if isinstance(value, float) else value

    @property
    @override
    def extra_state_attributes(self) -> Attributes:
        """Explain the value."""
        return self._description.attributes(self.coordinator.data)
