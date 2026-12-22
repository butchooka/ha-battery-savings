"""The Battery Savings integration."""

from functools import partial

from homeassistant.components.energy.data import async_get_manager
from homeassistant.const import EVENT_RECORDER_HOURLY_STATISTICS_GENERATED, Platform
from homeassistant.core import Event, HomeAssistant, callback, valid_entity_id
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.entity_registry import EventEntityRegistryUpdatedData
from homeassistant.helpers.event import async_track_entity_registry_updated_event
from homeassistant.helpers.recorder import async_migration_in_progress
from homeassistant.helpers.typing import ConfigType

from .actions import async_setup_actions
from .const import DOMAIN
from .coordinator import BatterySavingsConfigEntry, BatterySavingsCoordinator
from .renames import async_rename_source, used_entities
from .swap import (
    async_original_meters,
    async_remove_all,
    async_rename_original,
    async_sync_batteries,
)

PLATFORMS = [Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and follow changes of the energy dashboard."""
    async_setup_actions(hass)
    # There is no way to stop listening, so this must not depend on a config entry.
    manager = await async_get_manager(hass)
    manager.async_listen_updates(partial(_async_dashboard_updated, hass))
    return True


async def _async_dashboard_updated(hass: HomeAssistant) -> None:
    """Tell every installation that the energy dashboard was changed."""
    entries: list[BatterySavingsConfigEntry] = hass.config_entries.async_loaded_entries(
        DOMAIN
    )
    for entry in entries:
        await entry.runtime_data.async_dashboard_updated()


async def async_setup_entry(
    hass: HomeAssistant, entry: BatterySavingsConfigEntry
) -> None:
    """Set up an installation."""
    # Batteries and bookings are added in flows of their own, and all of them need a
    # new calculation. Listen first, so nothing is missed while the data is loading.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    if async_migration_in_progress(hass):
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="recorder_not_ready"
        )
    coordinator = BatterySavingsCoordinator(hass, entry)
    await async_sync_batteries(
        hass,
        entry.entry_id,
        {battery.key: battery.object_id for battery in coordinator.settings.batteries},
    )
    await coordinator.async_start()
    entry.runtime_data = coordinator

    entry.async_on_unload(
        hass.bus.async_listen(
            EVENT_RECORDER_HOURLY_STATISTICS_GENERATED,
            coordinator.async_statistics_generated,
        )
    )
    _follow_renames(hass, entry, await async_original_meters(hass, entry.entry_id))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(
    hass: HomeAssistant, entry: BatterySavingsConfigEntry
) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant, entry: BatterySavingsConfigEntry
) -> None:
    """Remove the statistics and restore the energy dashboard."""
    await async_remove_all(hass, entry.entry_id)


async def _async_reload(hass: HomeAssistant, entry: BatterySavingsConfigEntry) -> None:
    """Use the new configuration."""
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _follow_renames(
    hass: HomeAssistant, entry: BatterySavingsConfigEntry, originals: set[str]
) -> None:
    """Keep the meters when the user changes their entity IDs."""

    @callback
    def renamed(event: Event[EventEntityRegistryUpdatedData]) -> None:
        """Store the new entity ID, the recorder renames the statistics."""
        data = event.data
        if data["action"] != "update" or "old_entity_id" not in data:
            return
        old, new = data["old_entity_id"], data["entity_id"]
        if old in originals:
            hass.async_create_task(
                async_rename_original(hass, entry.entry_id, old, new)
            )
        async_rename_source(hass, entry, old, new)

    entities = [
        item for item in used_entities(entry) | originals if valid_entity_id(item)
    ]
    entry.async_on_unload(
        async_track_entity_registry_updated_event(hass, entities, renamed)
    )
