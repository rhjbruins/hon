"""Serves the dashboard card of heat pump water heaters (hOn type "HW")."""

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

CARD_URL = "/hon/water-heater-card.js"
CARD_PATH = Path(__file__).parent / "frontend" / "water-heater-card.js"


async def async_register_path(hass: HomeAssistant) -> None:
    """Serve the script. Once per run: a path can't be registered again."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(CARD_PATH), True)]
    )


async def async_add_card(hass: HomeAssistant) -> None:
    """Load the card in the dashboards."""
    if "frontend" not in hass.config.components:
        return
    # Browsers cache the script, so each version gets its own address
    integration = await async_get_integration(hass, DOMAIN)
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
