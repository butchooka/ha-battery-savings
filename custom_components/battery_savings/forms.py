"""Forms and checks which several flows have in common."""

from collections.abc import Mapping
from typing import Any

import probatio

from homeassistant import data_entry_flow
from homeassistant.core import HomeAssistant
from homeassistant.helpers.field_visibility import ConditionOperator, FieldCondition
from homeassistant.helpers.selector import (
    BooleanSelector,
    DateSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    ObjectSelector,
    ObjectSelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    StatisticSelector,
    StatisticSelectorConfig,
    TextSelector,
)

from .const import (
    CONF_CAPACITY,
    CONF_CHARGE,
    CONF_CHARGE_BEFORE,
    CONF_DISCHARGE,
    CONF_DISCHARGE_BEFORE,
    CONF_GRID_EXPORT,
    CONF_GRID_IMPORT,
    CONF_GROUPS,
    CONF_INVERTER,
    CONF_LEVEL,
    CONF_METERS,
    CONF_PERIODS,
    CONF_POWER,
    CONF_POWER_SIGN,
    CONF_PRICE_EXPORT,
    CONF_PRICE_FROM,
    CONF_PRICE_IMPORT,
    CONF_PRICE_SOURCE,
    CONF_PRICES,
    CONF_SOC,
    CONF_SOLAR,
    CONF_SOLAR_AFTER,
    CONF_SOLAR_INPUT,
    CONF_SOURCE,
    CONF_TOPOLOGY,
    DEFAULT_GROUPS,
    DEFAULT_INVERTER_EFFICIENCY,
    DEFAULT_PERIODS,
    DataSource,
    Group,
    Level,
    Meters,
    Period,
    PowerSign,
    PriceSource,
    Topology,
)
from .reader import Role, async_describe

CONF_TITLE = "title"


def select(
    options: list[str],
    translation_key: str,
    *,
    multiple: bool = False,
    mode: SelectSelectorMode = SelectSelectorMode.LIST,
) -> SelectSelector:
    """Return radio buttons, check boxes, or a drop-down list."""
    return SelectSelector(
        SelectSelectorConfig(
            options=options,
            multiple=multiple,
            mode=mode,
            translation_key=translation_key,
        )
    )


def number(
    minimum: float | None = None, maximum: float | None = None, unit: str | None = None
) -> NumberSelector:
    """Return an input for a number."""
    config = NumberSelectorConfig(step="any", mode=NumberSelectorMode.BOX)
    if minimum is not None:
        config["min"] = minimum
    if maximum is not None:
        config["max"] = maximum
    if unit is not None:
        config["unit_of_measurement"] = unit
    return NumberSelector(config)


def when(field: str, *values: str) -> FieldCondition:
    """Show a field only while another one has one of these values."""
    return FieldCondition(
        field=field, operator=ConditionOperator.IN, value=list(values)
    )


def unless(field: str, value: str) -> FieldCondition:
    """Hide a field while another one has this value."""
    return FieldCondition(field=field, operator=ConditionOperator.NOT_EQ, value=value)


def site_fields(currency: str, *, dashboard: bool) -> dict[probatio.Marker, Any]:
    """Return the fields for the meters and prices of the installation."""
    manual = when(CONF_SOURCE, DataSource.MANUAL)
    meters = StatisticSelector(StatisticSelectorConfig(multiple=True))
    price_unit = f"{currency}/kWh"
    default = DataSource.ENERGY_DASHBOARD if dashboard else DataSource.MANUAL
    default_price = PriceSource.ENERGY_DASHBOARD if dashboard else PriceSource.LIST
    return {
        probatio.Required(CONF_SOURCE, default=default.value): select(
            list(DataSource), "source"
        ),
        data_entry_flow.Optional(CONF_SOLAR, visible=manual): meters,
        data_entry_flow.Optional(CONF_GRID_IMPORT, visible=manual): meters,
        data_entry_flow.Optional(CONF_GRID_EXPORT, visible=manual): meters,
        probatio.Required(CONF_PRICE_SOURCE, default=default_price.value): select(
            list(PriceSource), "price_source"
        ),
        data_entry_flow.Optional(
            CONF_PRICES, visible=when(CONF_PRICE_SOURCE, PriceSource.LIST)
        ): ObjectSelector(
            ObjectSelectorConfig(
                fields={
                    CONF_PRICE_FROM: {"required": True, "selector": DateSelector()},
                    CONF_PRICE_IMPORT: {
                        "required": True,
                        "selector": number(unit=price_unit),
                    },
                    CONF_PRICE_EXPORT: {"selector": number(unit=price_unit)},
                },
                multiple=True,
                label_field=CONF_PRICE_FROM,
                description_field=CONF_PRICE_IMPORT,
                translation_key="prices",
            )
        ),
    }


def sensor_fields() -> dict[probatio.Marker, Any]:
    """Return the fields which decide about the created sensors."""
    return {
        probatio.Required(CONF_PERIODS, default=list(DEFAULT_PERIODS)): select(
            list(Period), "period", multiple=True
        ),
        probatio.Optional(CONF_GROUPS, default=list(DEFAULT_GROUPS)): select(
            list(Group), "group", multiple=True
        ),
    }


def battery_schema() -> probatio.Schema:
    """Return the form for a battery."""
    is_ac = when(CONF_TOPOLOGY, Topology.AC)
    is_hybrid = when(CONF_TOPOLOGY, Topology.HYBRID)
    has_inverter = unless(CONF_TOPOLOGY, Topology.AC)
    not_hybrid = unless(CONF_TOPOLOGY, Topology.HYBRID)
    # For a hybrid device, the question about the meters is hidden.
    signed = when(CONF_METERS, Meters.SIGNED)
    separate = unless(CONF_METERS, Meters.SIGNED)
    statistic = StatisticSelector()
    return probatio.Schema(
        {
            probatio.Required(CONF_TITLE): TextSelector(),
            probatio.Required(CONF_TOPOLOGY, default=Topology.AC.value): select(
                list(Topology), "topology"
            ),
            data_entry_flow.Required(
                CONF_METERS, default=Meters.SEPARATE.value, visible=not_hybrid
            ): select(list(Meters), "meters"),
            data_entry_flow.Optional(CONF_SOLAR_INPUT, visible=is_hybrid): statistic,
            data_entry_flow.Optional(CONF_CHARGE, visible=separate): statistic,
            data_entry_flow.Optional(CONF_DISCHARGE, visible=separate): statistic,
            data_entry_flow.Optional(CONF_POWER, visible=signed): statistic,
            data_entry_flow.Required(
                CONF_POWER_SIGN, default=PowerSign.CHARGING.value, visible=signed
            ): select(list(PowerSign), "power_sign"),
            data_entry_flow.Required(
                CONF_LEVEL, default=Level.CONNECTION.value, visible=is_ac
            ): select(list(Level), "level"),
            data_entry_flow.Required(
                CONF_INVERTER, default=DEFAULT_INVERTER_EFFICIENCY, visible=has_inverter
            ): number(50, 100, "%"),
            data_entry_flow.Required(
                CONF_SOLAR_AFTER, default=True, visible=has_inverter
            ): BooleanSelector(),
            data_entry_flow.Optional(CONF_CHARGE_BEFORE, visible=separate): statistic,
            data_entry_flow.Optional(
                CONF_DISCHARGE_BEFORE, visible=separate
            ): statistic,
            probatio.Optional(CONF_CAPACITY): number(0.01, unit="kWh"),
            probatio.Optional(CONF_SOC): statistic,
        }
    )


async def async_check_battery(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> dict[str, str]:
    """Return the errors of the battery form."""
    topology = data[CONF_TOPOLOGY]
    if topology == Topology.HYBRID:
        required = [CONF_SOLAR_INPUT, CONF_DISCHARGE]
    elif data.get(CONF_METERS) == Meters.SIGNED:
        required = [CONF_POWER]
    else:
        required = [CONF_CHARGE, CONF_DISCHARGE]
    errors = {field: "required" for field in required if not data.get(field)}
    flows = [
        field
        for field in (
            CONF_SOLAR_INPUT,
            CONF_CHARGE,
            CONF_CHARGE_BEFORE,
            CONF_DISCHARGE,
            CONF_DISCHARGE_BEFORE,
            CONF_POWER,
        )
        if data.get(field)
    ]
    found = await async_describe(
        hass, [data[field] for field in (*flows, CONF_SOC) if data.get(field)]
    )
    for field in flows:
        item = found.get(data[field])
        if item is None:
            errors[field] = "no_statistic"
        elif item.role not in (Role.ENERGY, Role.POWER) or (
            field == CONF_POWER and item.role is not Role.POWER
        ):
            errors[field] = "not_power" if field == CONF_POWER else "not_energy"
    if data.get(CONF_SOC):
        item = found.get(data[CONF_SOC])
        if item is None:
            errors[CONF_SOC] = "no_statistic"
        elif item.role is not Role.PERCENT:
            errors[CONF_SOC] = "not_percent"
        elif not data.get(CONF_CAPACITY):
            errors[CONF_CAPACITY] = "capacity_required"
    charge, discharge = data.get(CONF_CHARGE), data.get(CONF_DISCHARGE)
    if charge and charge == discharge:
        errors[CONF_DISCHARGE] = "same_statistic"
    return errors


async def async_check_site(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> dict[str, str]:
    """Return the errors of the installation form."""
    errors: dict[str, str] = {}
    if data[CONF_SOURCE] == DataSource.MANUAL:
        fields = (CONF_SOLAR, CONF_GRID_IMPORT, CONF_GRID_EXPORT)
        found = await async_describe(
            hass, [item for field in fields for item in data.get(field, [])]
        )
        for field in fields:
            for statistic_id in data.get(field, []):
                item = found.get(statistic_id)
                if item is None:
                    errors[field] = "no_statistic"
                elif item.role not in (Role.ENERGY, Role.POWER):
                    errors[field] = "not_energy"
    if data[CONF_PRICE_SOURCE] == PriceSource.LIST and not data.get(CONF_PRICES):
        errors[CONF_PRICES] = "no_prices"
    return errors
