"""Remember what has to be cleaned up when a battery is removed."""

from dataclasses import dataclass, field

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_VERSION = 1

# Meters for charging and discharging
type Pair = tuple[str, str]


@dataclass(slots=True)
class Memory:
    """Data of one config entry."""

    # Object ID of each battery whose statistics were written
    published: dict[str, str] = field(default_factory=dict)
    # Original meters of the energy dashboard for each battery which replaced them
    replaced: dict[str, Pair] = field(default_factory=dict)


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, dict]]:
    """Return the file of a config entry."""
    return Store(hass, _VERSION, f"{DOMAIN}.{entry_id}")


async def async_load(hass: HomeAssistant, entry_id: str) -> Memory:
    """Return the stored data."""
    data = await _store(hass, entry_id).async_load() or {}
    return Memory(
        published=dict(data.get("published", {})),
        replaced={
            key: (pair[0], pair[1]) for key, pair in data.get("replaced", {}).items()
        },
    )


async def async_save(hass: HomeAssistant, entry_id: str, memory: Memory) -> None:
    """Store the data."""
    await _store(hass, entry_id).async_save(
        {
            "published": memory.published,
            "replaced": {key: list(pair) for key, pair in memory.replaced.items()},
        }
    )


async def async_delete(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the file."""
    await _store(hass, entry_id).async_remove()
