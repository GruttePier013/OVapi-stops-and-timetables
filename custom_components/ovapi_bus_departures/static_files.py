"""The public path of the pictures and the dashboard card (the ``static`` folder)."""
from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN, INTEGRATION_VERSION, STATIC_URL

CARD = "ovapi-departure-board.js"
REGISTERED: HassKey[bool] = HassKey(f"{DOMAIN}_static")
SCRIPT: HassKey[bool] = HassKey(f"{DOMAIN}_script")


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


def card_url() -> str:
    """The address of our script; it changes with the content, so a browser or phone never keeps an old one."""
    content = (Path(__file__).parent / "static" / CARD).read_bytes()
    return f"{STATIC_URL}/{CARD}?v={INTEGRATION_VERSION}-{hashlib.sha256(content).hexdigest()[:8]}"


async def async_load_script(hass: HomeAssistant) -> bool:
    """Have every page load our script; True when it is new, so that pages that are open now do not have it yet.

    Home Assistant hands it out with the page itself: an open page only gets it after a refresh.
    """
    if not await async_register_static(hass) or "frontend" not in hass.config.components or SCRIPT in hass.data:
        return False
    from homeassistant.components.frontend import add_extra_js_url  # noqa: PLC0415

    hass.data[SCRIPT] = True
    add_extra_js_url(hass, await hass.async_add_executor_job(card_url))
    return True
