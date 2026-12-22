"""Typed access to the configuration."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, tzinfo
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry

from .const import (
    CONF_AMOUNT,
    CONF_CAPACITY,
    CONF_CHARGE,
    CONF_CHARGE_BEFORE,
    CONF_COMPONENT,
    CONF_DATE,
    CONF_DISCHARGE,
    CONF_DISCHARGE_BEFORE,
    CONF_GRID_EXPORT,
    CONF_GRID_IMPORT,
    CONF_GROUPS,
    CONF_INVERTER,
    CONF_KIND,
    CONF_LEVEL,
    CONF_METERS,
    CONF_OBJECT_ID,
    CONF_PERIODS,
    CONF_POWER,
    CONF_POWER_SIGN,
    CONF_PRICE_EXPORT,
    CONF_PRICE_FROM,
    CONF_PRICE_IMPORT,
    CONF_PRICE_SOURCE,
    CONF_PRICES,
    CONF_REPLACES,
    CONF_SIZE,
    CONF_SOC,
    CONF_SOLAR,
    CONF_SOLAR_AFTER,
    CONF_SOLAR_INPUT,
    CONF_SOURCE,
    CONF_TOPOLOGY,
    DEFAULT_GROUPS,
    DEFAULT_INVERTER_EFFICIENCY,
    DEFAULT_PERIODS,
    SUBENTRY_BATTERY,
    SUBENTRY_BOOKING,
    Component,
    DataSource,
    Group,
    Kind,
    Level,
    Meters,
    Period,
    PowerSign,
    PriceSource,
    Topology,
)
from .engine import BatterySpec
from .payback import Booking
from .prices import PriceRow


@dataclass(frozen=True, slots=True)
class BatterySettings:
    """Configuration of a battery."""

    key: str
    name: str
    object_id: str
    topology: Topology
    level: Level
    charge: str | None
    charge_before: str | None
    discharge: str | None
    discharge_before: str | None
    power: str | None
    power_sign: PowerSign
    solar_input: str | None
    soc: str | None
    spec: BatterySpec

    @classmethod
    def from_data(cls, key: str, name: str, data: Mapping[str, Any]) -> BatterySettings:
        """Read the data of a subentry or of a form."""
        topology = Topology(data.get(CONF_TOPOLOGY, Topology.AC))
        signed = (
            topology is not Topology.HYBRID
            and data.get(CONF_METERS, Meters.SEPARATE) == Meters.SIGNED
        )
        inverter = data.get(CONF_INVERTER, DEFAULT_INVERTER_EFFICIENCY) / 100
        # The cells of a DC battery are always in front of the inverter.
        level = (
            Level.BATTERY
            if topology is Topology.DC
            else Level(data.get(CONF_LEVEL, Level.CONNECTION))
            if topology is Topology.AC
            else Level.CONNECTION
        )
        return cls(
            key=key,
            name=name,
            object_id=data.get(CONF_OBJECT_ID, key),
            topology=topology,
            level=level,
            charge=None if signed else data.get(CONF_CHARGE),
            charge_before=None if signed else data.get(CONF_CHARGE_BEFORE),
            discharge=None if signed else data.get(CONF_DISCHARGE),
            discharge_before=None if signed else data.get(CONF_DISCHARGE_BEFORE),
            power=data.get(CONF_POWER) if signed else None,
            power_sign=PowerSign(data.get(CONF_POWER_SIGN, PowerSign.CHARGING)),
            solar_input=(
                data.get(CONF_SOLAR_INPUT) if topology is Topology.HYBRID else None
            ),
            soc=data.get(CONF_SOC),
            spec=BatterySpec(
                key=key,
                topology=topology,
                inverter=1.0 if topology is Topology.AC else inverter,
                capacity=data.get(CONF_CAPACITY),
                solar_after=(
                    topology is not Topology.AC
                    and data.get(CONF_SOLAR_AFTER, topology is Topology.DC)
                ),
            ),
        )

    @property
    def statistics(self) -> list[str]:
        """Return all statistics the battery needs."""
        return [
            statistic_id
            for statistic_id in (
                self.charge,
                self.charge_before,
                self.discharge,
                self.discharge_before,
                self.power,
                self.solar_input,
                self.soc,
            )
            if statistic_id
        ]


def battery_settings(subentry: ConfigSubentry) -> BatterySettings:
    """Return the configuration of a battery."""
    return BatterySettings.from_data(
        subentry.subentry_id, subentry.title, subentry.data
    )


def read_booking(subentry: ConfigSubentry) -> Booking:
    """Return a booking."""
    data = subentry.data
    return Booking(
        key=subentry.subentry_id,
        day=date.fromisoformat(data[CONF_DATE]),
        kind=Kind(data[CONF_KIND]),
        component=Component(data[CONF_COMPONENT]),
        amount=float(data[CONF_AMOUNT]),
        size=data.get(CONF_SIZE),
        refers_to=data.get(CONF_REPLACES),
    )


def read_price_list(rows: list[Mapping[str, Any]], zone: tzinfo) -> list[PriceRow]:
    """Return the price list, each price starts at midnight."""
    return [
        PriceRow(
            datetime.combine(
                date.fromisoformat(row[CONF_PRICE_FROM]), datetime.min.time(), zone
            ).timestamp(),
            float(row[CONF_PRICE_IMPORT]),
            float(row.get(CONF_PRICE_EXPORT) or 0),
        )
        for row in rows
    ]


@dataclass(frozen=True, slots=True)
class InstallationSettings:
    """Configuration of the whole installation."""

    object_id: str
    from_dashboard: bool
    solar: list[str]
    grid_import: list[str]
    grid_export: list[str]
    price_list: list[Mapping[str, Any]]
    periods: list[Period]
    groups: list[Group]
    batteries: list[BatterySettings] = field(default_factory=list)
    bookings: list[Booking] = field(default_factory=list)

    @classmethod
    def from_options(
        cls, options: Mapping[str, Any], object_id: str
    ) -> InstallationSettings:
        """Read the options, without batteries and bookings."""
        use_list = options.get(CONF_PRICE_SOURCE) == PriceSource.LIST
        periods = options.get(CONF_PERIODS, DEFAULT_PERIODS)
        groups = options.get(CONF_GROUPS, DEFAULT_GROUPS)
        return cls(
            object_id=object_id,
            from_dashboard=options.get(CONF_SOURCE, DataSource.ENERGY_DASHBOARD)
            == DataSource.ENERGY_DASHBOARD,
            solar=options.get(CONF_SOLAR, []),
            grid_import=options.get(CONF_GRID_IMPORT, []),
            grid_export=options.get(CONF_GRID_EXPORT, []),
            price_list=options.get(CONF_PRICES, []) if use_list else [],
            periods=[period for period in Period if period in periods],
            groups=[group for group in Group if group in groups],
        )

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> InstallationSettings:
        """Read a config entry."""
        return replace(
            cls.from_options(entry.options, entry.data[CONF_OBJECT_ID]),
            batteries=[
                battery_settings(subentry)
                for subentry in entry.get_subentries_of_type(SUBENTRY_BATTERY)
            ],
            bookings=[
                read_booking(subentry)
                for subentry in entry.get_subentries_of_type(SUBENTRY_BOOKING)
            ],
        )
