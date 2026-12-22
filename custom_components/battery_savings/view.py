"""Build a view from native cards, and add it to a dashboard of the user."""

from collections.abc import Mapping
from typing import Any

from homeassistant.components.lovelace import LOVELACE_DATA, MODE_STORAGE, LovelaceData
from homeassistant.components.lovelace.const import ConfigNotFound
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import Period, Scope
from .coordinator import BatterySavingsConfigEntry
from .payback import scopes_of
from .publish import statistic_id
from .settings import BatterySettings
from .texts import Texts

type Card = dict[str, Any]

_INVESTMENT = ("payback", "invested", "saved", "remaining", "balance")

_SCOPE_ICONS = {
    Scope.TOTAL: "mdi:cash-multiple",
    Scope.SOLAR: "mdi:solar-panel",
    Scope.BATTERY: "mdi:home-battery",
}


class _Cards:
    """Create cards for the entities which exist."""

    def __init__(self, hass: HomeAssistant, entry: BatterySavingsConfigEntry) -> None:
        """Initialize."""
        registry = er.async_get(hass)
        self._entities = {
            entity.unique_id: entity.entity_id
            for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
            if entity.disabled_by is None
        }

    def tiles(self, owner: str, names: Mapping[str, str]) -> list[Card]:
        """Return a tile per sensor. Short names fit next to each other."""
        return [
            {"type": "tile", "entity": entity_id, "name": name}
            for key, name in names.items()
            if (entity_id := self._entities.get(f"{owner}_{key}"))
        ]

    def group(self, heading: str, owner: str, names: Mapping[str, str]) -> list[Card]:
        """Return tiles below a small heading, or nothing at all."""
        if not (tiles := self.tiles(owner, names)):
            return []
        return [
            {"type": "heading", "heading": heading, "heading_style": "subtitle"},
            *tiles,
        ]

    def gauge(self, owner: str, key: str, name: str) -> list[Card]:
        """Return a gauge for a percentage."""
        if not (entity_id := self._entities.get(f"{owner}_{key}")):
            return []
        return [{"type": "gauge", "entity": entity_id, "name": name}]


def _section(heading: str, icon: str, cards: list[Card]) -> Card:
    """Return a section with a heading."""
    return {
        "type": "grid",
        "cards": [{"type": "heading", "heading": heading, "icon": icon}, *cards],
    }


def _graph(title: str, series: list[tuple[str, str]]) -> Card:
    """Return a bar chart with one bar per month."""
    return {
        "type": "statistics-graph",
        "title": title,
        "chart_type": "bar",
        "period": "month",
        "days_to_show": 365,
        "stat_types": ["change"],
        "entities": [{"entity": item, "name": name} for item, name in series],
    }


async def async_build_view(
    hass: HomeAssistant, entry: BatterySavingsConfigEntry
) -> dict[str, Any]:
    """Return the configuration of a view."""
    settings = entry.runtime_data.settings
    texts = await Texts.async_create(hass)
    cards = _Cards(hass, entry)
    main = Period.TOTAL if Period.TOTAL in settings.periods else settings.periods[0]

    sections: list[Card] = []
    for battery in settings.batteries:
        sections.extend(
            _battery_sections(battery, settings.periods, main, cards, texts)
        )
    if site := _site_cards(entry.entry_id, main, cards, texts):
        sections.append(_section(entry.title, "mdi:solar-power-variant", site))
    sections.extend(
        _section(
            texts.option("scope", scope),
            _SCOPE_ICONS[scope],
            [
                *cards.gauge(
                    entry.entry_id,
                    f"{scope}_progress",
                    texts.option("view", "progress"),
                ),
                *cards.tiles(
                    entry.entry_id,
                    {
                        f"{scope}_{metric}": texts.option("investment", metric)
                        for metric in _INVESTMENT
                    },
                ),
            ],
        )
        for scope in scopes_of(settings.bookings)
    )
    return {
        "title": entry.title,
        "path": settings.object_id.replace("_", "-"),
        "icon": "mdi:home-battery",
        "type": "sections",
        "max_columns": 4,
        "sections": sections,
    }


def _battery_sections(
    battery: BatterySettings,
    periods: list[Period],
    main: Period,
    cards: _Cards,
    texts: Texts,
) -> list[Card]:
    """Return the sections of a battery: its sensors and its history."""
    metrics = {
        f"{metric}_{main}": texts.option("statistic", metric)
        for metric in ("charged", "discharged", "loss", "efficiency")
    }

    def series(*names: str) -> list[tuple[str, str]]:
        return [
            (statistic_id(battery.object_id, name), texts.option("statistic", name))
            for name in names
        ]

    return [
        _section(
            battery.name,
            "mdi:home-battery",
            [
                *cards.group(
                    texts.option("statistic", "savings"),
                    battery.key,
                    {
                        f"savings_{period}": texts.option("period", period)
                        for period in periods
                    },
                ),
                *cards.group(
                    texts.option("period", main),
                    battery.key,
                    {**metrics, "cycles": texts.option("view", "cycles")},
                ),
            ],
        ),
        _section(
            texts.option("view", "history"),
            "mdi:chart-bar",
            [
                _graph(
                    texts.option("view", "energy_per_month"),
                    series("charged", "discharged", "loss"),
                ),
                _graph(texts.option("view", "savings_per_month"), series("savings")),
            ],
        ),
    ]


def _site_cards(entry_id: str, main: Period, cards: _Cards, texts: Texts) -> list[Card]:
    """Return the sensors of the installation, with and without the battery."""
    with_battery = texts.option("view", "with_battery")
    without_battery = texts.option("view", "without_battery")
    result = cards.group(
        texts.option("statistic", "savings"),
        entry_id,
        {
            f"total_savings_{main}": with_battery,
            f"solar_savings_{main}": without_battery,
        },
    )
    for metric in ("self_sufficiency", "self_consumption"):
        result += cards.group(
            texts.option("view", metric),
            entry_id,
            {
                f"{metric}_{main}": with_battery,
                f"{metric}_without_{main}": without_battery,
            },
        )
    return result


async def _async_dashboard_config(data: LovelaceData, path: str) -> dict[str, Any]:
    """Return the configuration of a dashboard, a new one is still empty."""
    try:
        return await data.dashboards[path].async_load(False)
    except ConfigNotFound:
        return {"views": []}


async def async_list_dashboards(hass: HomeAssistant) -> dict[str, str]:
    """Return the path and title of each dashboard which can get another view."""
    data = hass.data[LOVELACE_DATA]
    result = {}
    for path, dashboard in data.dashboards.items():
        # Dashboards from YAML files are read-only, generated ones have no views.
        if path is None or dashboard.config is None or dashboard.mode != MODE_STORAGE:
            continue
        if "strategy" not in await _async_dashboard_config(data, path):
            result[path] = dashboard.config["title"]
    return result


async def async_add_view(hass: HomeAssistant, dashboard: str, view: Card) -> str:
    """Append a view to a dashboard and return its address. Nothing is replaced."""
    data = hass.data[LOVELACE_DATA]
    config = await _async_dashboard_config(data, dashboard)
    views = config.get("views", [])
    taken = {item.get("path") for item in views}
    path, number = view["path"], 2
    while path in taken:
        path, number = f"{view['path']}-{number}", number + 1
    await data.dashboards[dashboard].async_save(
        {**config, "views": [*views, {**view, "path": path}]}
    )
    return f"/{dashboard}/{path}"
