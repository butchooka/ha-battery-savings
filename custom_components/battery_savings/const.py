"""Constants for the Battery Savings integration."""

from enum import StrEnum
from typing import Final

DOMAIN: Final = "battery_savings"

SUBENTRY_BATTERY: Final = "battery"
SUBENTRY_BOOKING: Final = "booking"

# Config entry
CONF_OBJECT_ID: Final = "object_id"
CONF_SOURCE: Final = "source"
CONF_SOLAR: Final = "solar"
CONF_GRID_IMPORT: Final = "grid_import"
CONF_GRID_EXPORT: Final = "grid_export"
CONF_PRICE_SOURCE: Final = "price_source"
CONF_PRICES: Final = "prices"
CONF_PRICE_FROM: Final = "from"
CONF_PRICE_IMPORT: Final = "import"
CONF_PRICE_EXPORT: Final = "export"
CONF_PERIODS: Final = "periods"
CONF_GROUPS: Final = "groups"

# Battery subentry
CONF_TOPOLOGY: Final = "topology"
CONF_METERS: Final = "meters"
CONF_CHARGE: Final = "charge"
CONF_CHARGE_BEFORE: Final = "charge_before"
CONF_DISCHARGE: Final = "discharge"
CONF_DISCHARGE_BEFORE: Final = "discharge_before"
CONF_POWER: Final = "power"
CONF_POWER_SIGN: Final = "power_sign"
CONF_SOLAR_INPUT: Final = "solar_input"
CONF_LEVEL: Final = "level"
CONF_SOLAR_AFTER: Final = "solar_after_battery"
CONF_INVERTER: Final = "inverter_efficiency"
CONF_SOC: Final = "soc"
CONF_CAPACITY: Final = "capacity"

# Booking subentry
CONF_DATE: Final = "date"
CONF_KIND: Final = "kind"
CONF_COMPONENT: Final = "component"
CONF_AMOUNT: Final = "amount"
CONF_NOTE: Final = "note"
CONF_REPLACES: Final = "replaces"
CONF_SIZE: Final = "size"


class DataSource(StrEnum):
    """Where the meters of the installation come from."""

    ENERGY_DASHBOARD = "energy_dashboard"
    MANUAL = "manual"


class PriceSource(StrEnum):
    """Where the prices come from."""

    ENERGY_DASHBOARD = "energy_dashboard"
    LIST = "list"


class Topology(StrEnum):
    """How the battery is connected."""

    # Charges from and discharges to the house grid.
    AC = "ac"
    # Sits between the solar panels and their inverter.
    DC = "dc"
    # Has its own solar input and its own inverter.
    HYBRID = "hybrid"


class Meters(StrEnum):
    """How charging and discharging are measured."""

    SEPARATE = "separate"
    # One power sensor which changes its sign.
    SIGNED = "signed"


class PowerSign(StrEnum):
    """Meaning of a positive value of a signed power sensor."""

    CHARGING = "charging"
    DISCHARGING = "discharging"


class Level(StrEnum):
    """Where the values of the battery are measured."""

    # At the plug, includes the losses of the inverter.
    CONNECTION = "connection"
    # At the cells.
    BATTERY = "battery"


class Period(StrEnum):
    """Periods a sensor can cover."""

    TOTAL = "total"
    TODAY = "today"
    MONTH_TO_DATE = "month_to_date"
    LAST_MONTH = "last_month"
    YEAR_TO_DATE = "year_to_date"
    LAST_YEAR = "last_year"


class Group(StrEnum):
    """Optional groups of sensors for the whole installation."""

    SOLAR = "solar"
    RATIOS = "ratios"


class Kind(StrEnum):
    """Kind of a booking."""

    PURCHASE = "purchase"
    SALE = "sale"
    SUBSIDY = "subsidy"
    MAINTENANCE = "maintenance"
    REPAIR = "repair"
    DISPOSAL = "disposal"
    # Money saved before the first statistics.
    EARLIER_SAVINGS = "earlier_savings"


class Component(StrEnum):
    """What a booking is about."""

    PANEL = "panel"
    INVERTER = "inverter"
    SOLAR_ACCESSORY = "solar_accessory"
    BATTERY = "battery"
    BATTERY_ACCESSORY = "battery_accessory"


class Scope(StrEnum):
    """Part of the installation an investment is evaluated for."""

    TOTAL = "total"
    SOLAR = "solar"
    BATTERY = "battery"


DEFAULT_PERIODS: Final = [
    Period.TOTAL,
    Period.MONTH_TO_DATE,
    Period.LAST_MONTH,
    Period.YEAR_TO_DATE,
]
DEFAULT_GROUPS: Final = list(Group)
DEFAULT_INVERTER_EFFICIENCY: Final = 96

ISSUE_SOURCE_MISSING: Final = "source_missing"
ISSUE_IMPLAUSIBLE: Final = "implausible_values"
ISSUE_CHECK_LEVEL: Final = "check_level"
ISSUE_EFFICIENCY_DROP: Final = "efficiency_drop"
ISSUE_NOT_WORTHWHILE: Final = "not_worthwhile"
