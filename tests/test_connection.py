"""Test a device which measures at its cells and at the connection."""

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.battery_savings.config_flow import suggest_battery
from custom_components.battery_savings.connection import find_connection
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)

from .builders import local
from .common import (
    CHARGE,
    CHARGE_DAY,
    DISCHARGE,
    DISCHARGE_DAY,
    battery,
    import_energy,
    import_house,
    import_mean,
    installation,
    settle,
    setup_entry,
)

IN = "sensor.device_total_ac_input_energy"
OUT = "sensor.device_ac_ausgangsenergie"
IN_POWER = "sensor.device_ac_input_power"
OUT_POWER = "sensor.device_ac_output_power"
AC_VALUES = {
    # The ID, the name, and the key of a translation can be in different languages.
    IN: ("AC input energy", "energy"),
    OUT: ("AC-Ausgangsenergie", "energy"),
    IN_POWER: ("AC-Eingangsleistung", "power"),
    OUT_POWER: ("AC-Ausgangsleistung", "power"),
}
BETTER = {
    "charge": IN,
    "charge_before": IN_POWER,
    "discharge": OUT,
    "discharge_before": OUT_POWER,
}


@pytest.fixture
def device(house: HomeAssistant) -> str:
    """Return a device which reports the energy of its cells."""
    entry = MockConfigEntry(domain="example")
    entry.add_to_hass(house)
    result = dr.async_get(house).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("example", "1")}
    )
    for entity_id in (CHARGE, DISCHARGE):
        add(house, result.id, entity_id, "Total energy", "energy")
    return result.id


def add(
    hass: HomeAssistant,
    device_id: str | None,
    entity_id: str,
    name: str,
    device_class: str,
    *,
    state_class: str | None = "total_increasing",
) -> None:
    """Add a sensor."""
    er.async_get(hass).async_get_or_create(
        "sensor",
        "example",
        entity_id,
        suggested_object_id=entity_id.partition(".")[2],
        device_id=device_id,
        original_name=name,
        original_device_class=device_class,
        capabilities={"state_class": state_class} if state_class else None,
    )


def add_all(hass: HomeAssistant, device_id: str) -> None:
    """Add all values at the connection."""
    for entity_id, (name, device_class) in AC_VALUES.items():
        add(hass, device_id, entity_id, name, device_class)


def test_values_of_the_same_device(house: HomeAssistant, device: str) -> None:
    """Test which sensors are better than those of the cells."""
    hass = house
    used = (CHARGE, DISCHARGE, None)
    assert find_connection(hass, used) == {}

    add(hass, device, "sensor.device_ac_input_daily", "AC input today", "energy")
    add(hass, device, "sensor.device_ac_voltage", "AC input voltage", "voltage")
    add(hass, device, "sensor.device_ac_in_out", "AC input and output", "power")
    add(hass, device, "sensor.accumulator_input", "Input energy", "energy")
    add(
        hass, device, "sensor.device_ac_output", "AC output", "energy", state_class=None
    )
    # Only one direction is not enough.
    assert find_connection(hass, used) == {}

    add_all(hass, device)
    assert find_connection(hass, used) == BETTER
    assert find_connection(hass, (CHARGE, OUT)) == {}
    assert find_connection(hass, ("example:external", "sensor.unknown")) == {}


async def test_suggestion(house: HomeAssistant, device: str) -> None:
    """Test that the form starts with the better values, if they have statistics."""
    hass = house
    add_all(hass, device)
    suggested = await suggest_battery(hass, set())
    assert suggested == {"title": "Garage", "charge": CHARGE, "discharge": DISCHARGE}

    await import_mean(hass, IN_POWER, CHARGE_DAY)
    await import_mean(hass, OUT_POWER, DISCHARGE_DAY)
    assert await suggest_battery(hass, set()) == {
        "title": "Garage",
        "charge": IN_POWER,
        "discharge": OUT_POWER,
    }

    await import_energy(hass, IN, CHARGE_DAY, local(2026, 5))
    await import_energy(hass, OUT, DISCHARGE_DAY, local(2026, 5))
    assert await suggest_battery(hass, set()) == {"title": "Garage", **BETTER}
    # The battery is already set up, with one or the other.
    for used in (CHARGE, IN):
        assert await suggest_battery(hass, {used}) == {"title": "Battery"}


@pytest.mark.parametrize("level", ["connection", "battery"])
async def test_note_in_the_preview(
    house: HomeAssistant, device: str, level: str
) -> None:
    """Test that the example calculation points to the better values."""
    hass = house
    await import_house(hass)
    result = await hass.config_entries.flow.async_init(
        "battery_savings", context={"source": SOURCE_USER}
    )
    site = {"source": "energy_dashboard", "price_source": "energy_dashboard"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"title": "House", **site}
    )
    add_all(hass, device)
    hass.states.async_set(IN, "1", {"friendly_name": "AC input"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "title": "Garage",
            "topology": "ac",
            "meters": "separate",
            "charge": CHARGE,
            "discharge": DISCHARGE,
            "level": level,
        },
    )
    await settle(hass)
    _, *notes = f"\n{result['description_placeholders']['notes']}".split("\n- ")
    assert notes[-1] == (
        "**The same device also measures at the connection.** These values are better "
        "for the savings:\n"
        "    - Charging: **AC input**\n"
        f"    - Charging, earlier: **{IN_POWER}**\n"
        f"    - Discharging: **{OUT}**\n"
        f"    - Discharging, earlier: **{OUT_POWER}**"
    )
    assert len(notes) == (2 if level == "battery" else 1)


@pytest.mark.parametrize(
    ("data", "factor", "expected"),
    [
        ({}, 1.35, True),
        # The losses of an inverter are already visible.
        ({}, 1.0, False),
        # The user knows that these are the cells.
        ({"level": "battery"}, 1.35, False),
    ],
)
async def test_message(
    house: HomeAssistant,
    device: str,
    data: dict[str, str],
    factor: float,
    expected: bool,
) -> None:
    """Test the message for a battery which was set up with the wrong meters."""
    hass = house
    await import_house(hass, battery=False)
    await import_energy(hass, CHARGE, CHARGE_DAY)
    await import_energy(hass, DISCHARGE, lambda t: DISCHARGE_DAY(t) * factor)
    add_all(hass, device)
    await setup_entry(hass, installation(battery(**data)))
    messages = [
        issue.translation_placeholders
        for issue in ir.async_get(hass).issues.values()
        if issue.translation_key == "check_level"
    ]
    assert messages == (
        [
            {
                "name": "Garage",
                "meters": (
                    f"- Charging: **{IN}**\n"
                    f"- Charging, earlier: **{IN_POWER}**\n"
                    f"- Discharging: **{OUT}**\n"
                    f"- Discharging, earlier: **{OUT_POWER}**"
                ),
            }
        ]
        if expected
        else []
    )
