"""Use the values of a battery in the energy dashboard, and undo that again."""

from collections.abc import Iterable

from homeassistant.core import HomeAssistant

from .dashboard import async_replace_battery
from .publish import async_remove, statistic_id, statistic_ids
from .storage import Memory, Pair, async_delete, async_load, async_save


def own_pair(object_id: str) -> Pair:
    """Return the statistics of a battery for charging and discharging."""
    return statistic_id(object_id, "charged"), statistic_id(object_id, "discharged")


async def async_use_in_dashboard(
    hass: HomeAssistant, entry_id: str, key: str, object_id: str, original: Pair
) -> bool:
    """Replace the meters of a battery in the energy dashboard."""
    if not await async_replace_battery(hass, original, own_pair(object_id)):
        return False
    memory = await async_load(hass, entry_id)
    memory.replaced[key] = original
    await async_save(hass, entry_id, memory)
    return True


async def async_restore_dashboard(
    hass: HomeAssistant, entry_id: str, key: str, object_id: str
) -> bool:
    """Put the original meters back into the energy dashboard."""
    memory = await async_load(hass, entry_id)
    if (original := memory.replaced.pop(key, None)) is None:
        return False
    restored = await async_replace_battery(hass, own_pair(object_id), original)
    await async_save(hass, entry_id, memory)
    return restored


async def async_original_meters(hass: HomeAssistant, entry_id: str) -> set[str]:
    """Return the meters which will be put back some day."""
    memory = await async_load(hass, entry_id)
    return {statistic_id for pair in memory.replaced.values() for statistic_id in pair}


async def async_rename_original(
    hass: HomeAssistant, entry_id: str, old: str, new: str
) -> None:
    """Remember the new ID of a meter which will be put back some day."""
    memory = await async_load(hass, entry_id)
    replaced = {
        key: (new if charge == old else charge, new if discharge == old else discharge)
        for key, (charge, discharge) in memory.replaced.items()
    }
    if replaced != memory.replaced:
        memory.replaced = replaced
        await async_save(hass, entry_id, memory)


async def async_forget_batteries(
    hass: HomeAssistant, entry_id: str, memory: Memory, keys: Iterable[str]
) -> None:
    """Clean up after batteries which were removed."""
    for key in list(keys):
        object_id = memory.published.pop(key)
        if (original := memory.replaced.pop(key, None)) is not None:
            await async_replace_battery(hass, own_pair(object_id), original)
        async_remove(hass, statistic_ids(object_id))


async def async_sync_batteries(
    hass: HomeAssistant, entry_id: str, current: dict[str, str]
) -> None:
    """Compare the batteries with those of the last time."""
    memory = await async_load(hass, entry_id)
    if memory.published == current:
        return
    await async_forget_batteries(
        hass, entry_id, memory, memory.published.keys() - current.keys()
    )
    memory.published = dict(current)
    await async_save(hass, entry_id, memory)


async def async_remove_all(hass: HomeAssistant, entry_id: str) -> None:
    """Clean up after the integration was removed."""
    memory = await async_load(hass, entry_id)
    await async_forget_batteries(hass, entry_id, memory, list(memory.published))
    await async_delete(hass, entry_id)
