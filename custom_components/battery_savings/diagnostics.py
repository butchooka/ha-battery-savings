"""Diagnostics of the Battery Savings integration."""

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_AMOUNT, CONF_NOTE
from .coordinator import BatterySavingsConfigEntry

# The numbers of the investment are not needed to find an error.
_PRIVATE = {CONF_AMOUNT, CONF_NOTE}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: BatterySavingsConfigEntry
) -> dict[str, Any]:
    """Return the settings, the meters, and the last result."""
    coordinator = entry.runtime_data
    installation = coordinator.installation
    calculation = installation.calculation
    results = coordinator.data
    return {
        "data": dict(entry.data),
        "options": dict(entry.options),
        "subentries": [
            {
                "type": subentry.subentry_type,
                "data": async_redact_data(dict(subentry.data), _PRIVATE),
            }
            for subentry in entry.subentries.values()
        ],
        "last_update_success": coordinator.last_update_success,
        "sources": asdict(installation.sources),
        "statistics": [
            {
                "id": item.statistic_id,
                "unit": item.unit,
                "role": item.role and item.role.name,
            }
            for item in installation.statistics.values()
        ],
        "first_hours": calculation and calculation.ledger.since,
        "batteries": {
            key: {period: asdict(figures) for period, figures in periods.items()}
            for key, periods in (results.batteries if results else {}).items()
        },
        "site": {
            period: asdict(figures)
            for period, figures in (results.site if results else {}).items()
        },
    }
