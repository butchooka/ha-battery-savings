"""Flows for the installation, its batteries, and the bookings."""

from collections.abc import Mapping
from typing import Any, override

import probatio

from homeassistant import data_entry_flow
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    DateSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import slugify

from .connection import find_connection, only_known
from .const import (
    CONF_AMOUNT,
    CONF_CAPACITY,
    CONF_CHARGE,
    CONF_COMPONENT,
    CONF_DATE,
    CONF_DISCHARGE,
    CONF_KIND,
    CONF_NOTE,
    CONF_OBJECT_ID,
    CONF_REPLACES,
    CONF_SIZE,
    CONF_SOC,
    DOMAIN,
    SUBENTRY_BATTERY,
    SUBENTRY_BOOKING,
    Component,
    Kind,
)
from .dashboard import Sources, async_read_dashboard
from .forms import (
    CONF_TITLE,
    async_check_battery,
    async_check_site,
    battery_schema,
    number,
    select,
    sensor_fields,
    site_fields,
    when,
)
from .preview import async_battery_preview
from .reader import async_describe
from .settings import BatterySettings, InstallationSettings, read_booking
from .storage import Pair, async_load
from .swap import async_restore_dashboard, async_use_in_dashboard, own_pair
from .texts import Texts
from .view import async_add_view, async_build_view, async_list_dashboards

CONF_CHOICE = "choice"
CONF_DASHBOARD = "dashboard"


async def _source_placeholders(hass: HomeAssistant, sources: Sources) -> dict[str, str]:
    """Describe what the energy dashboard contains."""
    groups = {
        "solar": sources.solar,
        "grid_import": sources.grid_import,
        "grid_export": sources.grid_export,
    }
    found = await async_describe(
        hass, [item for ids in groups.values() for item in ids]
    )
    return {
        name: ", ".join(found[item].name if item in found else item for item in ids)
        or Texts.nothing
        for name, ids in groups.items()
    }


def _battery_data(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Return the data of a battery without its title."""
    return {key: value for key, value in user_input.items() if key != CONF_TITLE}


def _preview_settings(user_input: Mapping[str, Any]) -> BatterySettings:
    """Return the settings of a battery which does not exist yet."""
    return BatterySettings.from_data(
        "preview", user_input[CONF_TITLE], _battery_data(user_input)
    )


class BatterySavingsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up an installation together with its first battery."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Initialize."""
        self._title = ""
        self._options: dict[str, Any] = {}
        self._battery: dict[str, Any] = {}

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the flows for batteries and bookings."""
        return {
            SUBENTRY_BATTERY: BatterySubentryFlow,
            SUBENTRY_BOOKING: BookingSubentryFlow,
        }

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> BatterySavingsOptionsFlow:
        """Return the options flow."""
        return BatterySavingsOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the meters and prices of the installation."""
        sources = (await async_read_dashboard(self.hass)).sources
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await async_check_site(self.hass, user_input)
            if not errors:
                self._options = dict(user_input)
                self._title = self._options.pop(CONF_TITLE)
                return await self.async_step_battery()
        texts = await Texts.async_create(self.hass)
        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_TITLE, default=texts.option("default_name", "installation")
                ): TextSelector(),
                **site_fields(
                    self.hass.config.currency, dashboard=bool(sources.grid_import)
                ),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
            description_placeholders=await _source_placeholders(self.hass, sources),
            last_step=False,
        )

    async def async_step_battery(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Describe the battery."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._battery = user_input
            errors = await async_check_battery(self.hass, user_input)
            if not errors:
                return await self.async_step_battery_preview()
        suggested = self._battery or await suggest_battery(self.hass, used=set())
        return self.async_show_form(
            step_id="battery",
            data_schema=self.add_suggested_values_to_schema(
                battery_schema(), suggested
            ),
            errors=errors,
            last_step=False,
        )

    async def async_step_battery_preview(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show an example calculation, and offer to change the meters again."""
        site = InstallationSettings.from_options(self._options, "preview")
        return self.async_show_menu(
            step_id="battery_preview",
            menu_options=["finish", "battery"],
            description_placeholders=await async_battery_preview(
                self.hass, site, _preview_settings(self._battery)
            ),
        )

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create the installation and its battery."""
        title = self._battery[CONF_TITLE]
        return self.async_create_entry(
            title=self._title,
            data={CONF_OBJECT_ID: slugify(self._title)},
            options=self._options,
            subentries=[
                ConfigSubentryData(
                    subentry_type=SUBENTRY_BATTERY,
                    title=title,
                    data={
                        **_battery_data(self._battery),
                        CONF_OBJECT_ID: slugify(title),
                    },
                    unique_id=None,
                )
            ],
        )


async def suggest_battery(hass: HomeAssistant, used: set[str]) -> dict[str, Any]:
    """Return the first battery of the energy dashboard which is not set up yet.

    If its device also measures at the connection, these values are the better choice.
    """
    dashboard = await async_read_dashboard(hass)
    texts = await Texts.async_create(hass)
    suggestion: dict[str, Any] = {CONF_TITLE: texts.option("default_name", "battery")}
    for battery in dashboard.batteries:
        better = find_connection(hass, (battery.charge, battery.discharge))
        better = only_known(better, await async_describe(hass, better.values()))
        if battery.charge.startswith(f"{DOMAIN}:") or used & {
            battery.charge,
            *better.values(),
        }:
            continue
        suggestion[CONF_CHARGE] = battery.charge
        suggestion[CONF_DISCHARGE] = battery.discharge
        suggestion.update(better)
        if battery.name:
            suggestion[CONF_TITLE] = battery.name
        if battery.soc:
            suggestion[CONF_SOC] = battery.soc
        if battery.capacity:
            suggestion[CONF_CAPACITY] = battery.capacity
        break
    return suggestion


class BatterySubentryFlow(ConfigSubentryFlow):
    """Add or change a battery."""

    def __init__(self) -> None:
        """Initialize."""
        self._battery: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a battery."""
        used = {
            value
            for subentry in self._get_entry().get_subentries_of_type(SUBENTRY_BATTERY)
            for value in subentry.data.values()
            if isinstance(value, str)
        }
        self._battery = await suggest_battery(self.hass, used)
        return await self.async_step_battery()

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a battery."""
        subentry = self._get_reconfigure_subentry()
        self._battery = {CONF_TITLE: subentry.title, **subentry.data}
        return await self.async_step_battery()

    async def async_step_battery(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Describe the battery."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._battery = user_input
            errors = await async_check_battery(self.hass, user_input)
            if not errors:
                return await self.async_step_battery_preview()
        return self.async_show_form(
            step_id="battery",
            data_schema=self.add_suggested_values_to_schema(
                battery_schema(), self._battery
            ),
            errors=errors,
            last_step=False,
        )

    async def async_step_battery_preview(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Show an example calculation, and offer to change the meters again."""
        site = InstallationSettings.from_entry(self._get_entry())
        return self.async_show_menu(
            step_id="battery_preview",
            menu_options=["finish", "battery"],
            description_placeholders=await async_battery_preview(
                self.hass, site, _preview_settings(self._battery)
            ),
        )

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Store the battery."""
        entry = self._get_entry()
        title = self._battery[CONF_TITLE]
        data = _battery_data(self._battery)
        if self.source == SOURCE_RECONFIGURE:
            subentry = self._get_reconfigure_subentry()
            # The ID stays, so entities and statistics keep their names.
            data[CONF_OBJECT_ID] = subentry.data[CONF_OBJECT_ID]
            return self.async_update_and_abort(entry, subentry, title=title, data=data)
        data[CONF_OBJECT_ID] = _free_object_id(entry, slugify(title))
        return self.async_create_entry(title=title, data=data)


def _free_object_id(entry: ConfigEntry, wanted: str) -> str:
    """Return an ID which no other battery uses."""
    taken = {
        subentry.data.get(CONF_OBJECT_ID)
        for subentry in entry.get_subentries_of_type(SUBENTRY_BATTERY)
    }
    candidate, index = wanted, 2
    while candidate in taken:
        candidate, index = f"{wanted}_{index}", index + 1
    return candidate


class BookingSubentryFlow(ConfigSubentryFlow):
    """Add or change a purchase, a sale, or another booking."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a booking."""
        if user_input is not None:
            errors = self._check(user_input)
            if not errors:
                return self.async_create_entry(
                    title=await self._async_title(user_input), data=user_input
                )
            return await self._async_form("user", user_input, errors)
        return await self._async_form("user", None, {})

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a booking."""
        subentry = self._get_reconfigure_subentry()
        if user_input is not None:
            errors = self._check(user_input)
            if not errors:
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    title=await self._async_title(user_input),
                    data=user_input,
                )
            return await self._async_form("reconfigure", user_input, errors)
        return await self._async_form("reconfigure", dict(subentry.data), {})

    @staticmethod
    def _check(user_input: dict[str, Any]) -> dict[str, str]:
        """Return errors of the form."""
        if user_input[CONF_AMOUNT] < 0:
            return {CONF_AMOUNT: "negative_amount"}
        return {}

    async def _async_title(self, data: Mapping[str, Any]) -> str:
        """Return a title. The list is sorted by it, so it starts with the date."""
        texts = await Texts.async_create(self.hass)
        kind = texts.option("kind", data[CONF_KIND])
        subject = data.get(CONF_NOTE) or texts.option("component", data[CONF_COMPONENT])
        amount = texts.number(data[CONF_AMOUNT], self.hass.config.currency)
        return f"{data[CONF_DATE]} {kind}: {subject}, {amount}"

    async def _async_form(
        self, step_id: str, values: Mapping[str, Any] | None, errors: dict[str, str]
    ) -> SubentryFlowResult:
        """Show the form."""
        current = (
            self._get_reconfigure_subentry().subentry_id
            if self.source == SOURCE_RECONFIGURE
            else None
        )
        purchases = [
            SelectOptionDict(value=subentry.subentry_id, label=subentry.title)
            for subentry in self._get_entry().get_subentries_of_type(SUBENTRY_BOOKING)
            if subentry.subentry_id != current
            and read_booking(subentry).kind is Kind.PURCHASE
        ]
        fields: dict[probatio.Marker, Any] = {
            probatio.Required(CONF_DATE): DateSelector(),
            probatio.Required(CONF_KIND, default=Kind.PURCHASE.value): select(
                list(Kind), "kind", mode=SelectSelectorMode.DROPDOWN
            ),
            probatio.Required(CONF_COMPONENT, default=Component.PANEL.value): select(
                list(Component), "component", mode=SelectSelectorMode.DROPDOWN
            ),
            probatio.Required(CONF_AMOUNT): number(0, unit=self.hass.config.currency),
            data_entry_flow.Optional(
                CONF_SIZE,
                visible=[
                    when(CONF_KIND, Kind.PURCHASE),
                    when(CONF_COMPONENT, Component.PANEL, Component.BATTERY),
                ],
            ): number(0),
            probatio.Optional(CONF_NOTE): TextSelector(),
        }
        if purchases:
            replaces = data_entry_flow.Optional(
                CONF_REPLACES,
                visible=when(CONF_KIND, Kind.PURCHASE, Kind.SALE, Kind.DISPOSAL),
            )
            fields[replaces] = SelectSelector(
                SelectSelectorConfig(
                    options=purchases, mode=SelectSelectorMode.DROPDOWN
                )
            )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(fields), values
            ),
            errors=errors,
        )


class BatterySavingsOptionsFlow(OptionsFlow):
    """Change the settings, or use the results in dashboards."""

    def __init__(self) -> None:
        """Initialize."""
        self._battery: BatterySettings | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what to do."""
        return self.async_show_menu(
            step_id="init", menu_options=["settings", "view", "energy_dashboard"]
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change meters, prices, and sensors."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await async_check_site(self.hass, user_input)
            if not errors:
                return self.async_create_entry(data=user_input)
        sources = (await async_read_dashboard(self.hass)).sources
        schema = probatio.Schema(
            {
                **site_fields(
                    self.hass.config.currency, dashboard=bool(sources.grid_import)
                ),
                **sensor_fields(),
            }
        )
        return self.async_show_form(
            step_id="settings",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self.config_entry.options
            ),
            errors=errors,
            description_placeholders=await _source_placeholders(self.hass, sources),
        )

    async def async_step_view(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a view with native cards to a dashboard."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        if user_input is not None:
            view = await async_build_view(self.hass, self.config_entry)
            path = await async_add_view(self.hass, user_input[CONF_DASHBOARD], view)
            return self.async_abort(
                reason="view_added", description_placeholders={"path": path}
            )
        dashboards = await async_list_dashboards(self.hass)
        if not dashboards:
            return self.async_abort(reason="no_dashboard")
        return self.async_show_form(
            step_id="view",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_DASHBOARD): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=path, label=title)
                                for path, title in dashboards.items()
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_energy_dashboard(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the battery whose values the energy dashboard should use."""
        batteries = InstallationSettings.from_entry(self.config_entry).batteries
        if not batteries or not (await async_read_dashboard(self.hass)).batteries:
            return self.async_abort(reason="no_dashboard_battery")
        if user_input is not None:
            self._battery = next(
                battery
                for battery in batteries
                if battery.key == user_input[SUBENTRY_BATTERY]
            )
        elif len(batteries) == 1:
            self._battery = batteries[0]
        if self._battery is not None:
            return await self.async_step_energy_dashboard_meters()
        return self.async_show_form(
            step_id="energy_dashboard",
            data_schema=probatio.Schema(
                {
                    probatio.Required(SUBENTRY_BATTERY): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=battery.key, label=battery.name)
                                for battery in batteries
                            ],
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            last_step=False,
        )

    async def async_step_energy_dashboard_meters(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Replace the meters of the energy dashboard, or put the old ones back."""
        battery = self._battery
        assert battery is not None
        entry_id = self.config_entry.entry_id
        own = own_pair(battery.object_id)
        pairs = [
            (item.charge, item.discharge)
            for item in (await async_read_dashboard(self.hass)).batteries
        ]
        original = (await async_load(self.hass, entry_id)).replaced.get(battery.key)
        choices = {"keep": own}
        if own in pairs:
            if original is None:
                return self.async_abort(reason="already_used")
            choices["restore"] = original
        else:
            choices.update(
                (f"replace_{index}", pair)
                for index, pair in enumerate(pairs)
                if not pair[0].startswith(f"{DOMAIN}:")
            )

        if user_input is not None:
            choice = user_input[CONF_CHOICE]
            if choice == "keep":
                return self.async_abort(reason="nothing_changed")
            if choice == "restore":
                await async_restore_dashboard(
                    self.hass, entry_id, battery.key, battery.object_id
                )
            else:
                await async_use_in_dashboard(
                    self.hass, entry_id, battery.key, battery.object_id, choices[choice]
                )
            return self.async_abort(reason="dashboard_updated")

        texts = await Texts.async_create(self.hass)
        found = await async_describe(
            self.hass, [item for pair in choices.values() for item in pair]
        )

        def label(choice: str, pair: Pair) -> str:
            charge, discharge = (
                found[item].name if item in found else item for item in pair
            )
            return texts.option(
                "dashboard_choice",
                choice.partition("_")[0],
                charge=charge,
                discharge=discharge,
            )

        return self.async_show_form(
            step_id="energy_dashboard_meters",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_CHOICE, default="keep"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value=choice, label=label(choice, pair)
                                )
                                for choice, pair in choices.items()
                            ],
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            description_placeholders={"name": battery.name},
        )
