"""Fill the repetitive parts of the translation files.

There is one name per sensor, and most sensors exist for several periods. The forms
for a battery are the same in three places. This script writes all of that, everything
else is maintained by hand in translations/*.json.

    python scripts/update_translations.py          update the files
    python scripts/update_translations.py --check  fail if they are not up to date
"""

import json
from pathlib import Path
import sys
from typing import Any

FOLDER = Path(__file__).parents[1] / "custom_components" / "battery_savings"
LANGUAGES = ("en", "de")

type Texts = tuple[str, str]

PERIODS: dict[str, Texts] = {
    "total": ("total", "gesamt"),
    "today": ("today", "heute"),
    "month_to_date": ("this month", "diesen Monat"),
    "last_month": ("last month", "letzten Monat"),
    "year_to_date": ("this year", "dieses Jahr"),
    "last_year": ("last year", "letztes Jahr"),
}

ATTRIBUTES: dict[str, Texts] = {
    "data_since": ("Data since", "Daten seit"),
    "data_complete": ("Period complete", "Zeitraum vollständig"),
    "stored_change": ("Change of the stored energy", "Änderung des Speicherinhalts"),
    "includes_inverter_losses": ("Includes inverter losses", "Mit Wandlerverlusten"),
    "months": ("Months", "Monate"),
    "charged_from_grid": ("Charged from the grid", "Aus dem Netz geladen"),
    "discharged_to_grid": ("Discharged to the grid", "Ins Netz entladen"),
    "measured_months": ("Measured months", "Gemessene Monate"),
    "reason": ("Reason", "Grund"),
}
REASONS: dict[str, Texts] = {
    "paid_back": ("Already paid back", "Bereits amortisiert"),
    "not_enough_data": ("Not enough data yet", "Noch nicht genug Daten"),
    "no_savings": ("No savings", "Keine Ersparnis"),
    "too_long": ("More than 40 years", "Mehr als 40 Jahre"),
}

COVERAGE = ("data_since", "data_complete")
# Metrics with one sensor per period: names, icon, and attributes
PER_PERIOD: dict[str, tuple[Texts, str, tuple[str, ...]]] = {
    "charged": (("Charged", "Geladen"), "mdi:battery-arrow-up", COVERAGE),
    "discharged": (("Discharged", "Abgegeben"), "mdi:battery-arrow-down", COVERAGE),
    "loss": (
        ("Loss", "Verlust"),
        "mdi:heat-wave",
        (*COVERAGE, "stored_change", "includes_inverter_losses"),
    ),
    "efficiency": (
        ("Efficiency", "Wirkungsgrad"),
        "mdi:battery-sync",
        (*COVERAGE, "months"),
    ),
    "savings": (
        ("Savings", "Ersparnis"),
        "mdi:piggy-bank",
        (*COVERAGE, "charged_from_grid", "discharged_to_grid"),
    ),
    "total_savings": (("Savings", "Ersparnis"), "mdi:piggy-bank", COVERAGE),
    "solar_savings": (
        ("Solar savings", "Solarersparnis"),
        "mdi:solar-power-variant",
        COVERAGE,
    ),
    "self_sufficiency": (
        ("Self-sufficiency", "Autarkie"),
        "mdi:home-lightning-bolt",
        COVERAGE,
    ),
    "self_sufficiency_without": (
        ("Self-sufficiency without battery", "Autarkie ohne Akku"),
        "mdi:home-lightning-bolt-outline",
        COVERAGE,
    ),
    "self_consumption": (
        ("Self-consumption", "Eigenverbrauch"),
        "mdi:solar-power",
        COVERAGE,
    ),
    "self_consumption_without": (
        ("Self-consumption without battery", "Eigenverbrauch ohne Akku"),
        "mdi:solar-panel",
        COVERAGE,
    ),
}
SCOPES: dict[str, Texts] = {
    "total": ("", ""),
    "solar": (", solar", ", Solar"),
    "battery": (", battery", ", Akku"),
}
# Metrics with one sensor per part of the installation
PER_SCOPE: dict[str, tuple[Texts, str, tuple[str, ...]]] = {
    "invested": (("Net investment", "Nettoinvestition"), "mdi:cash-minus", ()),
    "saved": (("Saved so far", "Bisher gespart"), "mdi:cash-plus", ()),
    "remaining": (("Remaining amount", "Restbetrag"), "mdi:cash-clock", ()),
    "balance": (("Balance", "Bilanz"), "mdi:scale-balance", ()),
    "progress": (("Payback progress", "Amortisation"), "mdi:percent-circle", ()),
    "payback": (
        ("Payback date", "Amortisationsdatum"),
        "mdi:calendar-check",
        ("measured_months", "reason"),
    ),
}
SINGLE: dict[str, tuple[Texts, str, tuple[str, ...]]] = {
    "cycles": (("Full cycles", "Vollzyklen"), "mdi:battery-sync-outline", ()),
    "standby_power": (
        ("Standby power", "Leistung im Stillstand"),
        "mdi:power-sleep",
        (),
    ),
    "buy_price": (("Electricity price", "Strompreis"), "mdi:cash", ()),
    "sell_price": (("Compensation", "Einspeisevergütung"), "mdi:cash-refund", ()),
    "minimum_efficiency": (
        ("Minimum efficiency to save money", "Mindestwirkungsgrad für eine Ersparnis"),
        "mdi:arrow-collapse-down",
        (),
    ),
    "cost_per_stored_kwh": (
        ("Cost per stored kWh", "Kosten je gespeicherter kWh"),
        "mdi:battery-charging-100",
        (),
    ),
}


# Units which are words
UNITS: dict[str, Texts] = {"cycles": ("cycles", "Zyklen")}


def sensors() -> dict[str, tuple[Texts, str, tuple[str, ...]]]:
    """Return names, icon, and attributes of every possible sensor."""
    result = dict(SINGLE)
    for metric, (names, icon, attributes) in PER_PERIOD.items():
        for period, period_names in PERIODS.items():
            result[f"{metric}_{period}"] = (
                (f"{names[0]} {period_names[0]}", f"{names[1]} {period_names[1]}"),
                icon,
                tuple(
                    item
                    for item in attributes
                    # The table with all months is only part of the total.
                    if item != "months" or period == "total"
                ),
            )
    for scope, suffixes in SCOPES.items():
        for metric, (names, icon, attributes) in PER_SCOPE.items():
            result[f"{scope}_{metric}"] = (
                (names[0] + suffixes[0], names[1] + suffixes[1]),
                icon,
                attributes,
            )
    return dict(sorted(result.items()))


def entity_texts(language: int) -> dict[str, Any]:
    """Return the names of all sensors and their attributes."""
    result = {}
    for key, (names, _, attributes) in sensors().items():
        texts: dict[str, Any] = {"name": names[language]}
        if key in UNITS:
            texts["unit_of_measurement"] = UNITS[key][language]
        if attributes:
            texts["state_attributes"] = {
                item: {"name": ATTRIBUTES[item][language]} for item in attributes
            }
        if "reason" in attributes:
            texts["state_attributes"]["reason"]["state"] = {
                reason: text[language] for reason, text in REASONS.items()
            }
        result[key] = texts
    return result


def updated(path: Path, language: int) -> str:
    """Return the new content of a translation file."""
    content: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    config = content["config"]
    battery = content["config_subentries"]["battery"]
    booking = content["config_subentries"]["booking"]
    settings = content["options"]["step"]["settings"]

    # The battery is part of the first setup, and it can be added or changed later.
    battery["step"] = {
        step: config["step"][step] for step in ("battery", "battery_preview")
    }
    battery["error"] = {
        key: text for key, text in config["error"].items() if key != "no_prices"
    }
    booking["step"]["reconfigure"] = {
        **booking["step"]["user"],
        "title": booking["step"]["reconfigure"]["title"],
    }

    # The options contain the first form, and the choice of the sensors.
    for part in ("data", "data_description"):
        settings[part] = {
            **{
                key: text
                for key, text in config["step"]["user"][part].items()
                if key != "title"
            },
            **{
                key: settings[part][key]
                for key in ("periods", "groups")
                if key in settings[part]
            },
        }
    content["options"]["error"] = {
        key: config["error"][key] for key in ("no_statistic", "not_energy", "no_prices")
    }
    content["entity"] = {"sensor": entity_texts(language)}
    return dump(content)


def dump(content: dict[str, Any]) -> str:
    """Return formatted JSON."""
    return json.dumps(content, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    """Update or check all files."""
    files = {
        path: updated(path, index)
        for index, language in enumerate(LANGUAGES)
        if (path := FOLDER / "translations" / f"{language}.json")
    }
    files[FOLDER / "icons.json"] = dump(
        {
            "entity": {
                "sensor": {
                    key: {"default": icon} for key, (_, icon, _) in sensors().items()
                }
            },
            "services": {"simulate": {"service": "mdi:head-question"}},
        }
    )
    outdated = [
        path
        for path, content in files.items()
        if not path.exists() or path.read_text(encoding="utf-8") != content
    ]
    if "--check" in sys.argv:
        for path in outdated:
            print(f"{path.name} is not up to date")
        return bool(outdated)
    for path in outdated:
        path.write_text(files[path], encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
