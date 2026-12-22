"""Action which answers what another battery or another price would change."""

from typing import Any

import probatio

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import DOMAIN, Scope
from .coordinator import BatterySavingsConfigEntry, BatterySavingsCoordinator
from .periods import HOUR
from .simulate import Prices, compare

ATTR_ENTRY = "config_entry_id"
ATTR_CAPACITY = "capacity"
ATTR_BUY = "buy_price"
ATTR_SELL = "sell_price"
ATTR_SALE = "sale_value"

_POSITIVE = probatio.All(probatio.Coerce(float), probatio.Range(min=0))
_SIMULATE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_ENTRY): cv.string,
        probatio.Optional(ATTR_CAPACITY): _POSITIVE,
        probatio.Optional(ATTR_BUY): probatio.Coerce(float),
        probatio.Optional(ATTR_SELL): probatio.Coerce(float),
        probatio.Optional(ATTR_SALE): _POSITIVE,
    }
)


@callback
def async_setup_actions(hass: HomeAssistant) -> None:
    """Register the action."""

    async def simulate_action(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass, call.data[ATTR_ENTRY])
        return await hass.async_add_executor_job(_simulate, coordinator, call.data)

    hass.services.async_register(
        DOMAIN,
        "simulate",
        simulate_action,
        _SIMULATE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )


def _coordinator(hass: HomeAssistant, entry_id: str) -> BatterySavingsCoordinator:
    """Return the coordinator of a config entry."""
    entry: BatterySavingsConfigEntry | None = hass.config_entries.async_get_entry(
        entry_id
    )
    if (
        entry is None
        or entry.domain != DOMAIN
        or entry.state is not ConfigEntryState.LOADED
    ):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="entry_not_loaded"
        )
    return entry.runtime_data


def _simulate(
    coordinator: BatterySavingsCoordinator, data: dict[str, Any]
) -> dict[str, Any]:
    """Compare the installed battery with another one, or with other prices."""
    installation = coordinator.installation
    capacities = [battery.spec.capacity for battery in coordinator.settings.batteries]
    installed = sum(capacity for capacity in capacities if capacity)
    wanted = data.get(ATTR_CAPACITY, installed)
    if wanted != installed and not all(capacities):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="simulation_needs_capacity"
        )
    comparison = installation.calculation and compare(
        installation.calculation,
        Prices(installation.buy, installation.sell),
        dt_util.now(),
        installed=installed,
        wanted=wanted,
        buy=data.get(ATTR_BUY),
        sell=data.get(ATTR_SELL),
    )
    if not comparison:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="simulation_needs_meters"
        )
    span = comparison.span
    start = dt_util.as_local(dt_util.utc_from_timestamp(span.start))
    response: dict[str, Any] = {
        "from": start.date().isoformat(),
        "days": round((span.end - span.start) / HOUR / 24),
        "currency": coordinator.hass.config.currency,
        "efficiency": round(comparison.efficiency * 100, 1),
        "savings": round(comparison.actual, 2),
        "expected_savings": round(comparison.expected, 2),
        "difference": round(comparison.expected - comparison.actual, 2),
    }
    if (sale := data.get(ATTR_SALE)) is not None:
        investment = coordinator.data.investments.get(Scope.BATTERY)
        if investment is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="sale_needs_purchase"
            )
        response["balance_after_sale"] = round(investment.balance + sale, 2)
    return response
