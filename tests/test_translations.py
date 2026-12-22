"""Test that both languages are complete."""

import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

import pytest

from custom_components.battery_savings.const import (
    Component,
    DataSource,
    Group,
    Kind,
    Level,
    Meters,
    Period,
    PowerSign,
    PriceSource,
    Scope,
    Topology,
)
from custom_components.battery_savings.publish import METRICS
from custom_components.battery_savings.sensor import battery_sensors, site_sensors
from homeassistant.core import HomeAssistant

from .common import (
    SOC,
    battery,
    booking,
    import_house,
    import_mean,
    installation,
    setup_entry,
)

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / "custom_components" / "battery_savings"


def load(name: str) -> dict[str, Any]:
    """Return a JSON file of the integration."""
    return json.loads((FOLDER / name).read_text(encoding="utf-8"))


def texts(content: Any, path: str = "") -> dict[str, str]:
    """Return all texts with their paths."""
    if not isinstance(content, dict):
        return {path: content}
    return {
        found: text
        for key, value in content.items()
        for found, text in texts(value, f"{path}.{key}").items()
    }


def test_same_keys_and_placeholders() -> None:
    """Test that no language misses a text or a placeholder."""
    english = texts(load("translations/en.json"))
    german = texts(load("translations/de.json"))
    assert english.keys() == german.keys()
    for key, text in english.items():
        for pattern in (r"\{\w+\}", r"\[\w+\]"):
            assert set(re.findall(pattern, text)) == set(
                re.findall(pattern, german[key])
            ), key


def test_files_are_up_to_date() -> None:
    """Test that the script was run after the last change."""
    script = ROOT / "scripts" / "update_translations.py"
    result = subprocess.run(
        [sys.executable, str(script), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout


async def test_every_sensor_has_a_name_and_an_icon(house: HomeAssistant) -> None:
    """Test all sensors which the options can create, and their attributes."""
    hass = house
    await import_house(hass)
    await import_mean(hass, SOC, 50, unit="%", unit_class="unitless", factor=1)
    entry = installation(
        battery(soc=SOC, capacity=1.6),
        booking("2026-03-01", "purchase", "battery", 100),
        booking("2026-03-01", "purchase", "panel", 100),
        periods=list(Period),
        groups=list(Group),
    )
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    (item,) = coordinator.settings.batteries
    names = load("translations/en.json")["entity"]["sensor"]
    icons = load("icons.json")["entity"]["sensor"]
    created = [
        *battery_sensors(item, list(Period), "EUR"),
        *site_sensors(coordinator),
    ]
    for description in created:
        described = names[description.key].get("state_attributes", {})
        found = description.attributes(coordinator.data)
        assert set(found) <= set(described), description.key
        assert description.key in icons
    # There are no names without a sensor either.
    assert {description.key for description in created} == set(names)


@pytest.mark.parametrize(
    ("selector", "options"),
    {
        "source": DataSource,
        "price_source": PriceSource,
        "period": Period,
        "group": Group,
        "topology": Topology,
        "meters": Meters,
        "power_sign": PowerSign,
        "level": Level,
        "kind": Kind,
        "component": Component,
        "scope": Scope,
        "measured": Level,
        "statistic": (*METRICS, "efficiency"),
    }.items(),
)
def test_every_option_has_a_text(selector: str, options: Any) -> None:
    """Test the options of all selectors."""
    selectors = load("translations/en.json")["selector"]
    assert set(selectors[selector]["options"]) == set(options)


def test_texts_in_the_code_exist() -> None:
    """Test the texts which the code asks for."""
    selectors = load("translations/en.json")["selector"]
    code = "".join(path.read_text(encoding="utf-8") for path in FOLDER.glob("*.py"))
    asked = re.findall(r'option\(\s*"(\w+)",\s*"(\w+)"', code)
    assert len(asked) > 5
    for selector, option in asked:
        assert option in selectors[selector]["options"]
    notes = set(re.findall(r'notes\.append\("(\w+)"\)', code)) | {"fine"}
    assert notes == set(selectors["note"]["options"])


def test_every_message_exists() -> None:
    """Test errors, reasons, exceptions, and issues of the code."""
    content = load("translations/en.json")
    code = "".join(path.read_text(encoding="utf-8") for path in FOLDER.glob("*.py"))
    reasons = set(re.findall(r'reason="(\w+)"', code))
    assert reasons == set(content["options"]["abort"])
    exceptions = set(re.findall(r'translation_key="(\w+)"', code))
    assert set(content["exceptions"]) <= exceptions
    issues = set(re.findall(r'ISSUE_\w+: Final = "(\w+)"', code))
    assert issues == set(content["issues"])
