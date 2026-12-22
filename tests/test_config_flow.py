"""Test all flows, from the setup to the bookings and dashboards."""

from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.battery_savings.const import DOMAIN
from homeassistant.components.lovelace import LOVELACE_DATA
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from .common import (
    CHARGE,
    CHARGE_DAY,
    DISCHARGE,
    DISCHARGE_DAY,
    GRID_EXPORT,
    GRID_IMPORT,
    SOC,
    SOLAR,
    battery,
    booking,
    import_energy,
    import_house,
    import_mean,
    installation,
    number,
    set_dashboard,
    settle,
    setup_entry,
)

SITE = {
    "title": "House",
    "source": "energy_dashboard",
    "price_source": "energy_dashboard",
}
FINISH = {"next_step_id": "finish"}
BATTERY = {
    "title": "Garage",
    "topology": "ac",
    "meters": "separate",
    "charge": CHARGE,
    "discharge": DISCHARGE,
    "level": "connection",
}


async def start(hass: HomeAssistant) -> dict[str, Any]:
    """Start the setup."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return dict(result)


async def submit(
    hass: HomeAssistant, result: dict[str, Any], user_input: dict[str, Any]
) -> dict[str, Any]:
    """Submit a step of the setup."""
    result = dict(
        await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    )
    await settle(hass)
    return result


def suggested(result: dict[str, Any]) -> dict[str, Any]:
    """Return the values a form starts with."""
    return {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }


async def test_setup(house: HomeAssistant) -> None:
    """Test the complete setup with the suggestions of the energy dashboard."""
    hass = house
    await import_house(hass)
    hass.states.async_set(
        CHARGE, "1234.5", {"friendly_name": "Plug in", "unit_of_measurement": "kWh"}
    )
    result = await start(hass)
    assert result["description_placeholders"] == {
        "solar": SOLAR,
        "grid_import": GRID_IMPORT,
        "grid_export": GRID_EXPORT,
    }

    result = await submit(hass, result, SITE)
    assert result["step_id"] == "battery"
    assert suggested(result) == {
        "title": "Garage",
        "charge": CHARGE,
        "discharge": DISCHARGE,
    }

    result = await submit(hass, result, BATTERY)
    assert result["step_id"] == "battery_preview"
    assert result["description_placeholders"] == {
        "name": "Garage",
        "period": "Last month",
        "meters": (
            "| Charging (meter) | Plug in | 1234.50 kWh | 45.00 kWh |\n"
            f"| Discharging (meter) | {DISCHARGE} | – | 30.00 kWh |"
        ),
        "results": (
            "| | Last month | Total |\n"
            "|---|---:|---:|\n"
            "| Charged | 45.00 kWh | 121.50 kWh |\n"
            "| Discharged | 30.00 kWh | 80.00 kWh |\n"
            "| Loss | 15.00 kWh | 41.50 kWh |\n"
            "| Efficiency | 66.7 % | 65.8 % |\n"
            "| Savings | 5.40 EUR | 14.28 EUR |"
        ),
        "buy": "0.3000 EUR/kWh",
        "sell": "0.0800 EUR/kWh",
        "since": "2026-03-01",
        "notes": "- The values are plausible.",
    }

    # The meters can be changed again.
    result = await submit(hass, result, {"next_step_id": "battery"})
    assert suggested(result) == BATTERY
    result = await submit(hass, result, BATTERY)
    result = await submit(hass, result, FINISH)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.title == "House"
    assert entry.data == {"object_id": "house"}
    assert entry.options == {
        "source": "energy_dashboard",
        "price_source": "energy_dashboard",
    }
    (item,) = entry.subentries.values()
    assert item.title == "Garage"
    assert item.data == {
        "object_id": "garage",
        **{key: value for key, value in BATTERY.items() if key != "title"},
    }
    assert entry.state is ConfigEntryState.LOADED
    assert number(hass, "sensor.garage_savings_last_month") == pytest.approx(5.40)


async def test_setup_without_energy_dashboard(instance: HomeAssistant) -> None:
    """Test own meters and an own price list, in German."""
    hass = instance
    await hass.config.async_update(language="de")
    await import_house(hass)
    result = await start(hass)
    defaults = {
        str(key): key.default()
        for key in result["data_schema"].schema
        if callable(key.default)
    }
    assert defaults["source"] == "manual"
    assert defaults["price_source"] == "list"
    assert defaults["title"] == "Solaranlage"

    site = {
        "title": "Süddach",
        "source": "manual",
        "solar": [SOLAR],
        "grid_import": [GRID_IMPORT],
        "grid_export": ["sensor.unknown"],
        "price_source": "list",
    }
    result = await submit(hass, result, site)
    assert result["errors"] == {"grid_export": "no_statistic", "prices": "no_prices"}

    site["grid_export"] = [GRID_EXPORT]
    site["prices"] = [
        {"from": "2026-04-16", "import": 0.40, "export": 0.10},
        {"from": "2026-01-01", "import": 0.30},
    ]
    result = await submit(hass, result, site)
    result = await submit(hass, result, BATTERY)
    placeholders = result["description_placeholders"]
    assert placeholders["period"] == "Letzter Monat"
    assert "| Verlust | 15,00 kWh | 41,50 kWh |" in placeholders["results"]
    # Half a month with 0.30 and no compensation, the other half with 0.40 and 0.10
    assert "| Ersparnis | 8,25 EUR |" in placeholders["results"]
    assert placeholders["since"] == "01.03.2026"
    result = await submit(hass, result, FINISH)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].data == {"object_id": "suddach"}
    assert number(hass, "sensor.garage_savings_last_month") == pytest.approx(8.25)


@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        ({"charge": None}, {"charge": "required"}),
        ({"charge": DISCHARGE}, {"discharge": "same_statistic"}),
        ({"charge": "sensor.unknown"}, {"charge": "no_statistic"}),
        ({"charge": SOC}, {"charge": "not_energy"}),
        ({"soc": CHARGE, "capacity": 1}, {"soc": "not_percent"}),
        ({"soc": SOC}, {"capacity": "capacity_required"}),
        ({"soc": "sensor.unknown", "capacity": 1}, {"soc": "no_statistic"}),
    ],
)
async def test_errors(
    house: HomeAssistant, changes: dict[str, Any], errors: dict[str, str]
) -> None:
    """Test that wrong meters are refused."""
    hass = house
    await import_house(hass)
    await import_mean(hass, SOC, 50, unit="%", unit_class="unitless", factor=1)
    result = await submit(hass, await start(hass), SITE)
    data = {
        key: value for key, value in {**BATTERY, **changes}.items() if value is not None
    }
    result = await submit(hass, result, data)
    assert result["step_id"] == "battery"
    assert result["errors"] == errors
    # What was entered is still there.
    assert suggested(result)["title"] == "Garage"

    result = await submit(hass, result, BATTERY)
    assert result["step_id"] == "battery_preview"


async def test_signed_power(house: HomeAssistant) -> None:
    """Test one power sensor for both directions."""
    hass = house
    await import_house(hass, battery=False)
    power = "sensor.example_power"
    await import_mean(
        hass, power, lambda moment: CHARGE_DAY(moment) - DISCHARGE_DAY(moment)
    )
    result = await submit(hass, await start(hass), SITE)
    data = {
        "title": "Garage",
        "topology": "ac",
        "meters": "signed",
        "power_sign": "charging",
        "level": "connection",
    }
    result = await submit(hass, result, data)
    assert result["errors"] == {"power": "required"}
    result = await submit(hass, result, {**data, "power": SOLAR})
    assert result["errors"] == {"power": "not_power"}
    result = await submit(hass, result, {**data, "power": power})
    placeholders = result["description_placeholders"]
    assert "| Charged | 45.00 kWh |" in placeholders["results"]
    assert "| Discharged | 30.00 kWh |" in placeholders["results"]
    assert (
        placeholders["meters"]
        == f"| Charging and discharging (power) | {power} | – | – |"
    )


@pytest.mark.parametrize(
    ("factors", "changes", "note"),
    [
        ((0.5, 2.0), {}, "**More comes out than goes in.**"),
        ((1.0, 1.45), {}, "**The efficiency is very high"),
        (
            (1.0, 1.0),
            {"level": "battery"},
            "**Values of the battery do not contain inverter losses.**",
        ),
    ],
)
async def test_warnings_in_the_preview(
    house: HomeAssistant,
    factors: tuple[float, float],
    changes: dict[str, Any],
    note: str,
) -> None:
    """Test hints about values which look wrong."""
    hass = house
    await import_house(hass, battery=False)
    await import_energy(hass, CHARGE, lambda moment: CHARGE_DAY(moment) * factors[0])
    await import_energy(
        hass, DISCHARGE, lambda moment: DISCHARGE_DAY(moment) * factors[1]
    )
    result = await submit(hass, await start(hass), SITE)
    result = await submit(hass, result, {**BATTERY, **changes})
    assert note in result["description_placeholders"]["notes"]


async def test_preview_without_grid_and_price(instance: HomeAssistant) -> None:
    """Test the hints about a missing grid meter and price."""
    hass = instance
    await set_dashboard(hass, [])
    await import_energy(hass, CHARGE, CHARGE_DAY)
    await import_energy(hass, DISCHARGE, DISCHARGE_DAY)
    site = {**SITE, "source": "energy_dashboard"}
    result = await submit(hass, await start(hass), site)
    result = await submit(hass, result, BATTERY)
    placeholders = result["description_placeholders"]
    assert "are missing" in placeholders["notes"]
    assert "no electricity price" in placeholders["notes"]
    assert "| Savings | – | – |" in placeholders["results"]
    assert "| Loss | 15.00 kWh |" in placeholders["results"]


async def subflow(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    kind: str,
    *inputs: dict[str, Any],
    subentry_id: str | None = None,
) -> dict[str, Any]:
    """Run a flow for a battery or a booking."""
    context: dict[str, Any] = {"source": "reconfigure" if subentry_id else SOURCE_USER}
    if subentry_id:
        context["subentry_id"] = subentry_id
    flows = hass.config_entries.subentries
    result = await flows.async_init((entry.entry_id, kind), context=context)
    for user_input in inputs:
        assert result["type"] in (FlowResultType.FORM, FlowResultType.MENU), result
        result = await flows.async_configure(result["flow_id"], user_input)
        await settle(hass)
    return dict(result)


async def test_second_battery(house: HomeAssistant) -> None:
    """Test another battery with the same name, and changing it later."""
    hass = house
    await import_house(hass)
    await import_mean(hass, "sensor.example_other_charge", CHARGE_DAY)
    await import_mean(hass, "sensor.example_other_discharge", DISCHARGE_DAY)
    entry = installation(battery())
    await setup_entry(hass, entry)

    result = await subflow(hass, entry, "battery")
    # The battery of the energy dashboard is already set up.
    assert suggested(result) == {"title": "Battery"}

    data = {
        **BATTERY,
        "charge": "sensor.example_other_charge",
        "discharge": "sensor.example_other_discharge",
    }
    result = await subflow(hass, entry, "battery", data, FINISH)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert number(hass, "sensor.garage_2_charged_last_month") == pytest.approx(45)

    (first, second) = entry.subentries.values()
    result = await subflow(
        hass,
        entry,
        "battery",
        {**data, "title": "Cellar", "capacity": 2.0},
        FINISH,
        subentry_id=second.subentry_id,
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    second = entry.subentries[second.subentry_id]
    assert second.title == "Cellar"
    assert second.data["object_id"] == "garage_2"
    # 80 kWh in total
    assert number(hass, "sensor.garage_2_cycles") == pytest.approx(40)
    assert first.data["object_id"] == "garage"


async def test_bookings(house: HomeAssistant) -> None:
    """Test a purchase, its replacement, and a change."""
    hass = house
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)
    assert hass.states.get("sensor.house_battery_invested") is None

    purchase = {
        "date": "2026-03-01",
        "kind": "purchase",
        "component": "battery",
        "amount": 100.0,
        "size": 1.6,
        "note": "First battery",
    }
    result = await subflow(hass, entry, "booking", purchase)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "2026-03-01 Purchase: First battery, 100.00 EUR"
    assert result["data"] == purchase
    assert number(hass, "sensor.house_battery_invested") == 100
    # 80 days with a discharge and 81 with a charge
    saved = 80 * 0.30 - 81 * 1.5 * 0.08
    assert number(hass, "sensor.house_battery_saved") == pytest.approx(saved)
    assert number(hass, "sensor.house_battery_remaining") == pytest.approx(100 - saved)
    assert number(hass, "sensor.house_battery_progress") == pytest.approx(saved)
    assert number(hass, "sensor.house_cost_per_stored_kwh") == pytest.approx(100 / 80)
    # The other parts have no purchase.
    assert hass.states.get("sensor.house_total_invested") is None

    first = next(
        item for item in entry.subentries.values() if item.subentry_type == "booking"
    )
    result = await subflow(
        hass,
        entry,
        "booking",
        {
            "date": "2026-05-01",
            "kind": "sale",
            "component": "battery",
            "amount": 20,
            "replaces": first.subentry_id,
        },
    )
    assert result["title"] == "2026-05-01 Sale: Battery, 20.00 EUR"
    assert number(hass, "sensor.house_battery_invested") == 80

    result = await subflow(
        hass,
        entry,
        "booking",
        {**purchase, "amount": 200},
        subentry_id=first.subentry_id,
    )
    assert result["reason"] == "reconfigure_successful"
    assert number(hass, "sensor.house_battery_invested") == 180

    with pytest.raises(InvalidData):
        await subflow(hass, entry, "booking", {**purchase, "amount": -1})


async def test_bookings_without_a_break(house: HomeAssistant) -> None:
    """Test that nothing is missed while the calculation is still running."""
    hass = house
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)
    flows = hass.config_entries.subentries
    for amount in (1, 20, 300):
        result = await flows.async_init(
            (entry.entry_id, "booking"), context={"source": SOURCE_USER}
        )
        await flows.async_configure(
            result["flow_id"],
            {
                "date": "2026-03-01",
                "kind": "purchase",
                "component": "battery",
                "amount": amount,
            },
        )
    await settle(hass)
    assert number(hass, "sensor.house_battery_invested") == 321


async def options(
    hass: HomeAssistant, entry: MockConfigEntry, step: str, *inputs: dict[str, Any]
) -> dict[str, Any]:
    """Choose a step of the options and submit forms."""
    flows = hass.config_entries.options
    result = await flows.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await flows.async_configure(result["flow_id"], {"next_step_id": step})
    for user_input in inputs:
        assert result["type"] is FlowResultType.FORM, result
        result = await flows.async_configure(result["flow_id"], user_input)
        await settle(hass)
    return dict(result)


async def test_settings(house: HomeAssistant) -> None:
    """Test other periods and other prices."""
    hass = house
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)
    assert hass.states.get("sensor.garage_loss_total") is not None

    result = await options(
        hass,
        entry,
        "settings",
        {
            "source": "energy_dashboard",
            "price_source": "list",
            "prices": [{"from": "2026-01-01", "import": 0.50, "export": 0.0}],
            "periods": ["last_month"],
            "groups": [],
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert number(hass, "sensor.garage_savings_last_month") == pytest.approx(15)
    assert hass.states.get("sensor.garage_loss_total") is None
    assert hass.states.get("sensor.house_self_sufficiency_last_month") is None


async def test_exchange_in_the_energy_dashboard(house: HomeAssistant) -> None:
    """Test the way there and back in the options."""
    hass = house
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)

    result = await options(hass, entry, "energy_dashboard")
    assert result["step_id"] == "energy_dashboard_meters"
    selector = result["data_schema"].schema["choice"]
    assert selector.config["options"] == [
        {"value": "keep", "label": "Change nothing"},
        {"value": "replace_0", "label": f"Replace: {CHARGE} and {DISCHARGE}"},
    ]
    result = await options(hass, entry, "energy_dashboard", {"choice": "replace_0"})
    assert result["reason"] == "dashboard_updated"

    result = await options(hass, entry, "energy_dashboard")
    selector = result["data_schema"].schema["choice"]
    assert selector.config["options"] == [
        {"value": "keep", "label": "Change nothing"},
        {"value": "restore", "label": f"Put back: {CHARGE} and {DISCHARGE}"},
    ]
    result = await options(hass, entry, "energy_dashboard", {"choice": "keep"})
    assert result["reason"] == "nothing_changed"
    result = await options(hass, entry, "energy_dashboard", {"choice": "restore"})
    assert result["reason"] == "dashboard_updated"
    result = await options(hass, entry, "energy_dashboard")
    selector = result["data_schema"].schema["choice"]
    assert [item["value"] for item in selector.config["options"]] == [
        "keep",
        "replace_0",
    ]


async def test_exchange_with_two_batteries(house: HomeAssistant) -> None:
    """Test that the battery can be chosen."""
    hass = house
    await import_house(hass)
    items = (battery(), battery(object_id="other"))
    entry = installation(*items)
    await setup_entry(hass, entry)
    result = await options(hass, entry, "energy_dashboard")
    assert result["step_id"] == "energy_dashboard"
    result = await options(
        hass,
        entry,
        "energy_dashboard",
        {"battery": items[1].subentry_id},
        {"choice": "replace_0"},
    )
    assert result["reason"] == "dashboard_updated"
    # The other battery finds nothing to replace any more.
    result = await options(
        hass, entry, "energy_dashboard", {"battery": items[0].subentry_id}
    )
    selector = result["data_schema"].schema["choice"]
    assert [item["value"] for item in selector.config["options"]] == ["keep"]


async def test_energy_dashboard_without_battery(instance: HomeAssistant) -> None:
    """Test that the reason is explained."""
    hass = instance
    await set_dashboard(hass, [])
    await import_house(hass)
    entry = installation(battery())
    await setup_entry(hass, entry)
    result = await options(hass, entry, "energy_dashboard")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_dashboard_battery"


async def test_view(
    house: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any
) -> None:
    """Test that the view is added to a dashboard, and nothing is replaced."""
    hass = house
    await import_house(hass)
    entry = installation(
        battery(capacity=1.6),
        booking("2026-03-01", "purchase", "battery", 100),
        booking("2026-03-01", "purchase", "panel", 200),
    )
    await setup_entry(hass, entry)
    result = await options(hass, entry, "view")
    assert result["reason"] == "no_dashboard"

    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "lovelace/dashboards/create",
            "url_path": "my-home",
            "title": "My home",
            "mode": "storage",
        }
    )
    assert (await client.receive_json())["success"]

    result = await options(hass, entry, "view", {"dashboard": "my-home"})
    assert result["reason"] == "view_added"
    assert result["description_placeholders"] == {"path": "/my-home/house"}
    dashboard = hass.data[LOVELACE_DATA].dashboards["my-home"]
    (view,) = (await dashboard.async_load(False))["views"]
    assert view["type"] == "sections"
    cards = [card for section in view["sections"] for card in section["cards"]]
    assert {card["type"] for card in cards} == {
        "heading",
        "tile",
        "gauge",
        "statistics-graph",
    }
    entities = [card["entity"] for card in cards if "entity" in card]
    assert len(entities) == len(set(entities))
    assert all(hass.states.get(entity) for entity in entities)

    result = await options(hass, entry, "view", {"dashboard": "my-home"})
    assert result["description_placeholders"] == {"path": "/my-home/house-2"}
    views = (await dashboard.async_load(False))["views"]
    assert views[0] == view
    assert [item["path"] for item in views] == ["house", "house-2"]
