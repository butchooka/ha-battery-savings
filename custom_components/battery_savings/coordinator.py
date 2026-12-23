"""Keep the meters up to date and calculate the results."""

import asyncio
from datetime import date, timedelta
import logging
from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    CoreState,
    Event,
    HomeAssistant,
    callback,
    valid_entity_id,
)
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import DOMAIN, ISSUE_SOURCE_MISSING, SUBENTRY_BATTERY
from .data import Installation, MissingStatisticsError, PriceUnavailableError, Results
from .engine import Calculation
from .issues import async_check
from .publish import METRICS, async_publish
from .settings import InstallationSettings
from .texts import Texts

_LOGGER = logging.getLogger(__name__)

# Read everything again once per night, so corrections of old statistics show up.
_RELOAD_HOUR = 3

type BatterySavingsConfigEntry = ConfigEntry[BatterySavingsCoordinator]


class BatterySavingsCoordinator(DataUpdateCoordinator[Results]):
    """Calculate the results of an installation."""

    config_entry: BatterySavingsConfigEntry

    def __init__(self, hass: HomeAssistant, entry: BatterySavingsConfigEntry) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            # Without a change, no state is written and nothing is recorded.
            always_update=False,
        )
        self.settings = InstallationSettings.from_entry(entry)
        self.installation = Installation(hass, self.settings)
        self._loaded: date | None = None
        self._publishing: asyncio.Task[None] | None = None

    async def async_start(self) -> None:
        """Calculate for the first time.

        During the start of Home Assistant, the cost sensors of the energy dashboard
        and the entity of a price can still be missing. Without them the result would
        be wrong for a moment, so wait until everything is ready.
        """
        self.installation.sources = await self.installation.async_find_sources()
        if self.hass.state is CoreState.running:
            await self.async_config_entry_first_refresh()
            return

        async def started(_hass: HomeAssistant) -> None:
            await self.async_refresh()

        self.config_entry.async_on_unload(async_at_started(self.hass, started))

    @callback
    def async_statistics_generated(self, _event: Event) -> None:
        """Update as soon as the recorder has written a new hour."""
        if self.hass.state is CoreState.running:
            self.config_entry.async_create_task(
                self.hass, self.async_request_refresh(), f"{DOMAIN} hourly update"
            )

    async def async_dashboard_updated(self) -> None:
        """Start again if the energy dashboard has other meters or prices now."""
        if await self.installation.async_find_sources() != self.installation.sources:
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    @override
    async def _async_update_data(self) -> Results:
        """Read the new hours and calculate."""
        now = dt_util.now()
        today = (now - timedelta(hours=_RELOAD_HOUR)).date()
        try:
            if self._loaded == today:
                await self.installation.async_append()
            else:
                await self.installation.async_load()
            results = await self.hass.async_add_executor_job(
                self.installation.calculate, now
            )
        except MissingStatisticsError as err:
            self._create_issues(
                [item for item in err.statistic_ids if not self._entity_exists(item)]
            )
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="source_missing",
                translation_placeholders={"statistic_ids": str(err)},
            ) from err
        except PriceUnavailableError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="price_unavailable",
                translation_placeholders={"entity_id": err.entity_id},
            ) from err
        self._loaded = today
        self._start_publishing()
        texts = await Texts.async_create(self.hass)
        async_check(self.hass, self.config_entry, self.settings, results, texts)
        return results

    @callback
    def _start_publishing(self) -> None:
        """Write the statistics in the background, they can cover many years."""
        if self._publishing is not None:
            self._publishing.cancel()
        if (calculation := self.installation.calculation) is not None:
            self._publishing = self.config_entry.async_create_background_task(
                self.hass, self._async_publish(calculation), f"{DOMAIN} statistics"
            )

    async def _async_publish(self, calculation: Calculation) -> None:
        """Write the results of all batteries as external statistics."""
        texts = await Texts.async_create(self.hass)
        names = {metric: texts.option("statistic", metric) for metric in METRICS}
        # What was queued before has to be stored first, or it would be added twice.
        await get_instance(self.hass).async_block_till_done()
        for battery in self.settings.batteries:
            await async_publish(self.hass, calculation, battery, names)

    def _entity_exists(self, statistic_id: str) -> bool:
        """Return True for an entity. A new one gets its statistics within an hour."""
        return valid_entity_id(statistic_id) and (
            er.async_get(self.hass).async_get(statistic_id) is not None
            or self.hass.states.get(statistic_id) is not None
        )

    def _create_issues(self, missing: list[str]) -> None:
        """Ask the user to change the batteries whose meters are gone."""
        for subentry in self.config_entry.get_subentries_of_type(SUBENTRY_BATTERY):
            used = sorted(
                statistic_id
                for statistic_id in subentry.data.values()
                if statistic_id in missing
            )
            if not used:
                continue
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"{ISSUE_SOURCE_MISSING}_{subentry.subentry_id}",
                config_entry_id=self.config_entry.entry_id,
                config_subentry_id=subentry.subentry_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=ISSUE_SOURCE_MISSING,
                translation_placeholders={
                    "name": subentry.title,
                    "statistic_ids": ", ".join(used),
                },
            )
