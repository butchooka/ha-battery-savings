"""Find the values at the connection among the sensors of the same device.

Many batteries report what goes into the cells as well as what goes through the plug.
The energy dashboard often contains the first, but only the second counts for savings.
"""

from collections.abc import Iterable
import re

from homeassistant.components.sensor import ATTR_STATE_CLASS, SensorDeviceClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_CHARGE,
    CONF_CHARGE_BEFORE,
    CONF_DISCHARGE,
    CONF_DISCHARGE_BEFORE,
)
from .texts import Texts

_AC = re.compile(r"(?<![a-z])ac(?![a-z])")
_OUT = re.compile(r"(?<![a-z])out(?![a-z])|output|ausgang|export|discharg|entlad")
_IN = re.compile(r"(?<![a-z])in(?![a-z])|input|eingang|import|charg|lad")
_DAILY = re.compile(r"daily|today|heute|tages|täglich")
# A counter is more exact. The power reaches back further if the counter is new.
_CLASSES = (SensorDeviceClass.ENERGY, SensorDeviceClass.POWER)
_FIELDS = (
    (CONF_CHARGE, CONF_CHARGE_BEFORE),
    (CONF_DISCHARGE, CONF_DISCHARGE_BEFORE),
)


def _words(entry: er.RegistryEntry) -> str:
    """Return everything an entity is called, the ID is often in another language."""
    names = (entry.entity_id, entry.original_name, entry.name, entry.translation_key)
    return " ".join(name for name in names if name).lower()


def _direction(entry: er.RegistryEntry) -> str | None:
    """Return the field of the form for which an AC value is suitable."""
    words = _words(entry)
    if not _AC.search(words):
        return None
    out = _OUT.search(words)
    if _IN.search(_OUT.sub(" ", words)):
        # A value for both directions does not help.
        return None if out else CONF_CHARGE
    return CONF_DISCHARGE if out else None


def _rank(entry: er.RegistryEntry) -> tuple[bool, int, str]:
    """Prefer a total to a daily meter, and the plain name to that of a part."""
    daily = _DAILY.search(_words(entry)) is not None
    return daily, len(entry.entity_id), entry.entity_id


@callback
def find_connection(
    hass: HomeAssistant, statistic_ids: Iterable[str | None]
) -> dict[str, str]:
    """Return better meters than the used ones, by the fields of the form.

    There are none if one of the used meters already is an AC value.
    """
    registry = er.async_get(hass)
    used = [
        entry for item in statistic_ids if item and (entry := registry.async_get(item))
    ]
    if any(_AC.search(_words(entry)) for entry in used):
        return {}
    found: dict[tuple[str, SensorDeviceClass], er.RegistryEntry] = {}
    for device_id in {entry.device_id for entry in used if entry.device_id}:
        for entry in er.async_entries_for_device(registry, device_id):
            device_class = entry.device_class or entry.original_device_class
            direction = _direction(entry)
            if (
                direction is None
                or device_class not in _CLASSES
                # Only these have long-term statistics.
                or not (entry.capabilities or {}).get(ATTR_STATE_CLASS)
            ):
                continue
            key = (direction, SensorDeviceClass(device_class))
            if key not in found or _rank(entry) < _rank(found[key]):
                found[key] = entry
    result: dict[str, str] = {}
    for fields in _FIELDS:
        meters = [
            found[fields[0], device_class].entity_id
            for device_class in _CLASSES
            if (fields[0], device_class) in found
        ]
        if not meters:
            return {}
        result.update(zip(fields, meters, strict=False))
    return result


def only_known(meters: dict[str, str], known: Iterable[str]) -> dict[str, str]:
    """Leave out meters without statistics, empty if one direction would be missing."""
    available = set(known)
    result: dict[str, str] = {}
    for fields in _FIELDS:
        usable = [meters[key] for key in fields if meters.get(key) in available]
        if not usable:
            return {}
        result.update(zip(fields, usable, strict=False))
    return result


def describe(hass: HomeAssistant, meters: dict[str, str], texts: Texts) -> list[str]:
    """Return one line per meter with its field and its name."""
    return [
        f"{texts.option('meter', field)}: **{state.name if state else entity_id}**"
        for field, entity_id in meters.items()
        for state in (hass.states.get(entity_id),)
    ]
