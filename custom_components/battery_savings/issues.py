"""Tell the user about values which look wrong, or a battery which costs money."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import (
    DOMAIN,
    ISSUE_EFFICIENCY_DROP,
    ISSUE_IMPLAUSIBLE,
    ISSUE_NOT_WORTHWHILE,
    ISSUE_SOURCE_MISSING,
    Period,
)
from .data import Results
from .settings import BatterySettings, InstallationSettings

# The last 30 days need this many full cycles. With fewer, the consumption of the
# device itself dominates, and a low efficiency is normal.
_MIN_CYCLES = 10
_MIN_ENERGY = 10.0
# Percentage points below the average
_DROP = 15.0
# A loss counts if it is worth this many kWh from the grid.
_MIN_COST = 2.0


@callback
def async_check(
    hass: HomeAssistant,
    entry: ConfigEntry,
    settings: InstallationSettings,
    results: Results,
) -> None:
    """Create the issues which apply, and delete all others."""
    pattern = "|".join(
        (
            ISSUE_SOURCE_MISSING,
            ISSUE_IMPLAUSIBLE,
            ISSUE_EFFICIENCY_DROP,
            ISSUE_NOT_WORTHWHILE,
        )
    )
    with ir.async_refresh_issues(
        hass, DOMAIN, issue_id_pattern=f"({pattern})_", config_entry_id=entry.entry_id
    ):
        for battery in settings.batteries:
            for issue, placeholders in find_problems(
                battery, results, hass.config.currency
            ):
                ir.async_create_issue(
                    hass,
                    DOMAIN,
                    f"{issue}_{battery.key}",
                    config_entry_id=entry.entry_id,
                    config_subentry_id=battery.key,
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key=issue,
                    translation_placeholders={"name": battery.name, **placeholders},
                )


def find_problems(
    battery: BatterySettings, results: Results, currency: str
) -> list[tuple[str, dict[str, str]]]:
    """Return the problems of a battery with their numbers."""
    total = results.batteries[battery.key][Period.TOTAL]
    recent = results.recent[battery.key]
    if total.charged is None or total.discharged is None:
        return []
    if total.charged >= _MIN_ENERGY and total.efficiency and total.efficiency > 102:
        return [
            (
                ISSUE_IMPLAUSIBLE,
                {
                    "charged": f"{total.charged:.1f}",
                    "discharged": f"{total.discharged:.1f}",
                },
            )
        ]
    if recent.efficiency is None or not recent.complete:
        return []

    problems = []
    # The first few cents are not worth a message.
    if (cost := -(recent.savings or 0.0)) > _MIN_COST * (results.buy or 0.0):
        problems.append(
            (
                ISSUE_NOT_WORTHWHILE,
                {
                    "efficiency": f"{recent.efficiency:.0f}",
                    "cost": f"{cost:.2f} {currency}",
                },
            )
        )
    capacity = battery.spec.capacity
    enough = capacity * _MIN_CYCLES if capacity else _MIN_ENERGY
    if (
        (recent.discharged or 0.0) >= enough
        and total.efficiency
        and total.efficiency - recent.efficiency >= _DROP
    ):
        problems.append(
            (
                ISSUE_EFFICIENCY_DROP,
                {
                    "efficiency": f"{recent.efficiency:.0f}",
                    "average": f"{total.efficiency:.0f}",
                },
            )
        )
    return problems
