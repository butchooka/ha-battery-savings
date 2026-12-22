"""Read and change the configuration of the energy dashboard."""

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, cast

from homeassistant.components.energy.const import DOMAIN as ENERGY_DOMAIN
from homeassistant.components.energy.data import (
    EnergyPreferencesUpdate,
    async_get_manager,
)
from homeassistant.const import EntityStateAttribute
from homeassistant.core import HomeAssistant


@dataclass(frozen=True, slots=True)
class GridPrice:
    """Where the price of one direction of a grid connection comes from."""

    energy: str
    money: str | None
    entity: str | None
    number: float | None


@dataclass(slots=True)
class DashboardBattery:
    """Battery of the energy dashboard."""

    charge: str
    discharge: str
    name: str | None = None
    soc: str | None = None
    capacity: float | None = None


@dataclass(slots=True)
class Sources:
    """Meters and prices of the installation, without the batteries."""

    solar: list[str] = field(default_factory=list)
    grid_import: list[str] = field(default_factory=list)
    grid_export: list[str] = field(default_factory=list)
    buy: list[GridPrice] = field(default_factory=list)
    sell: list[GridPrice] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        """Return True if the consumption of the house can be calculated."""
        return bool(self.solar and self.grid_import and self.grid_export)


@dataclass(slots=True)
class Dashboard:
    """What the energy dashboard knows about the installation."""

    sources: Sources = field(default_factory=Sources)
    batteries: list[DashboardBattery] = field(default_factory=list)


async def async_read_dashboard(hass: HomeAssistant) -> Dashboard:
    """Return the current configuration."""
    manager = await async_get_manager(hass)
    dashboard = Dashboard()
    sources = dashboard.sources
    if manager.data is None:
        return dashboard
    money: Mapping[str, str] = hass.data.get(ENERGY_DOMAIN, {}).get("cost_sensors", {})
    for source in manager.data["energy_sources"]:
        # The types differ per source, so this is easier with a plain mapping.
        item: Mapping[str, Any] = source  # type: ignore[assignment]
        if item["type"] == "solar":
            sources.solar.append(item["stat_energy_from"])
        elif item["type"] == "battery":
            _read_battery(hass, dashboard, item)
        elif item["type"] == "grid":
            if statistic_id := item.get("stat_energy_from"):
                sources.grid_import.append(statistic_id)
                sources.buy.append(
                    GridPrice(
                        statistic_id,
                        item.get("stat_cost") or money.get(statistic_id),
                        item.get("entity_energy_price"),
                        item.get("number_energy_price"),
                    )
                )
            if statistic_id := item.get("stat_energy_to"):
                sources.grid_export.append(statistic_id)
                sources.sell.append(
                    GridPrice(
                        statistic_id,
                        item.get("stat_compensation") or money.get(statistic_id),
                        item.get("entity_energy_price_export"),
                        item.get("number_energy_price_export"),
                    )
                )
    return dashboard


def _read_battery(
    hass: HomeAssistant, dashboard: Dashboard, item: Mapping[str, Any]
) -> None:
    """Add a battery. One which is measured per direction has no single meter."""
    charge, discharge = item.get("stat_energy_to"), item.get("stat_energy_from")
    if not charge or not discharge:
        return
    capacity = item.get("capacity")
    if entity_id := item.get("entity_capacity"):
        state = hass.states.get(entity_id)
        try:
            capacity = float(state.state) if state else None
        except ValueError:
            capacity = None
        unit = state and state.attributes.get(EntityStateAttribute.UNIT_OF_MEASUREMENT)
        if capacity is not None and unit == "Wh":
            capacity /= 1000
    dashboard.batteries.append(
        DashboardBattery(
            charge, discharge, item.get("name"), item.get("stat_soc"), capacity
        )
    )


async def async_replace_battery(
    hass: HomeAssistant, old: tuple[str, str], new: tuple[str, str]
) -> bool:
    """Exchange the two meters of a battery, everything else stays as it is.

    Both pairs are the meters for charging and discharging.
    """
    manager = await async_get_manager(hass)
    if manager.data is None:
        return False
    sources = deepcopy(manager.data["energy_sources"])
    for source in sources:
        if (
            source["type"] == "battery"
            and (source.get("stat_energy_to"), source.get("stat_energy_from")) == old
        ):
            source["stat_energy_to"], source["stat_energy_from"] = new
            await manager.async_update(
                cast(EnergyPreferencesUpdate, {"energy_sources": sources})
            )
            return True
    return False
