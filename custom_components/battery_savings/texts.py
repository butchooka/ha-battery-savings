"""Texts and numbers for forms, in the language of Home Assistant."""

from collections.abc import Mapping
from datetime import date
from typing import Self

from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN


class Texts:
    """Translated texts of the selectors, and formatted values."""

    nothing = "–"

    def __init__(self, language: str, selectors: Mapping[str, str]) -> None:
        """Initialize."""
        self._english = language.startswith("en")
        self._selectors = selectors

    @classmethod
    async def async_create(cls, hass: HomeAssistant) -> Self:
        """Load the texts."""
        language = hass.config.language
        return cls(
            language, await async_get_translations(hass, language, "selector", {DOMAIN})
        )

    def option(self, selector: str, key: str, **placeholders: str) -> str:
        """Return the text of an option."""
        path = f"component.{DOMAIN}.selector.{selector}.options.{key}"
        text = self._selectors.get(path, key)
        for name, value in placeholders.items():
            text = text.replace(f"[{name}]", value)
        return text

    def number(self, value: float | None, unit: str = "", digits: int = 2) -> str:
        """Return a value with its unit."""
        if value is None:
            return self.nothing
        number = f"{value:.{digits}f}"
        if not self._english:
            number = number.replace(".", ",")
        return f"{number} {unit}".strip()

    def day(self, day: date) -> str:
        """Return a date."""
        return day.isoformat() if self._english else day.strftime("%d.%m.%Y")
