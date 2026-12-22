"""Keep the configuration valid when an entity gets another ID."""

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_CHARGE,
    CONF_CHARGE_BEFORE,
    CONF_DISCHARGE,
    CONF_DISCHARGE_BEFORE,
    CONF_GRID_EXPORT,
    CONF_GRID_IMPORT,
    CONF_POWER,
    CONF_SOC,
    CONF_SOLAR,
    CONF_SOLAR_INPUT,
    SUBENTRY_BATTERY,
)

_BATTERY_FIELDS = (
    CONF_CHARGE,
    CONF_CHARGE_BEFORE,
    CONF_DISCHARGE,
    CONF_DISCHARGE_BEFORE,
    CONF_POWER,
    CONF_SOLAR_INPUT,
    CONF_SOC,
)
_SITE_FIELDS = (CONF_SOLAR, CONF_GRID_IMPORT, CONF_GRID_EXPORT)


def used_entities(entry: ConfigEntry) -> set[str]:
    """Return all statistics which are part of the configuration."""
    batteries = entry.get_subentries_of_type(SUBENTRY_BATTERY)
    return {
        *(
            subentry.data[field]
            for subentry in batteries
            for field in _BATTERY_FIELDS
            if subentry.data.get(field)
        ),
        *(item for field in _SITE_FIELDS for item in entry.options.get(field, [])),
    }


@callback
def async_rename_source(
    hass: HomeAssistant, entry: ConfigEntry, old: str, new: str
) -> None:
    """Replace an entity ID everywhere. Every change reloads the config entry."""

    def renamed(data: Mapping[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
        result = dict(data)
        for field in fields:
            value = result.get(field)
            if isinstance(value, list):
                result[field] = [new if item == old else item for item in value]
            elif value == old:
                result[field] = new
        return result

    for subentry in entry.get_subentries_of_type(SUBENTRY_BATTERY):
        hass.config_entries.async_update_subentry(
            entry, subentry, data=renamed(subentry.data, _BATTERY_FIELDS)
        )
    hass.config_entries.async_update_entry(
        entry, options=renamed(entry.options, _SITE_FIELDS)
    )
