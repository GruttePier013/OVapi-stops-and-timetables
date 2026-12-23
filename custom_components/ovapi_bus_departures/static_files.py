"""The public path of the pictures and the dashboard card (the ``static`` folder)."""
from __future__ import annotations

from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN, STATIC_URL

REGISTERED: HassKey[bool] = HassKey(f"{DOMAIN}_static")


async def async_register_static(hass: HomeAssistant) -> bool:
    """Serve the static folder; False when there is no web server.

    Also called by the config flow: before the first installation the integration itself has not been set up yet,
    and the flow already shows pictures. Registering a path twice is an error, so this happens once.
    """
    if getattr(hass, "http", None) is None:
        return False
    if REGISTERED not in hass.data:
        hass.data[REGISTERED] = True
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "static"), True)]
        )
    return True
