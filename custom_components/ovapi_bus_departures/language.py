"""The language of the person who has a configuration screen open."""
from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import current_request

_LOGGER = logging.getLogger(__name__)
LANGUAGES = ("nl", "en")


def supported(language: str | None) -> str | None:
    """'nl' for 'nl-BE'; None when the integration has no texts in that language."""
    code = (language or "").strip().replace("_", "-").partition("-")[0].lower()
    return code if code in LANGUAGES else None


async def async_screen_language(hass: HomeAssistant) -> str:
    """The language the browser shows Home Assistant in.

    The browser translates the fixed texts of a screen in the language of the user profile. The integration fills in
    the rest (progress line, summary) and has to use that same language, which can differ from the system language.
    Order: the choice in the profile, otherwise the browser (as Home Assistant does), otherwise the system language.
    """
    if (request := current_request.get()) is not None:
        chosen = await _async_profile_language(hass, request.get("hass_user"))
        if chosen:
            return supported(chosen) or "en"  # another language: Home Assistant shows our English texts too
        for part in request.headers.get("Accept-Language", "").split(","):
            if code := supported(part.partition(";")[0]):
                return code
    return supported(hass.config.language) or "en"


async def _async_profile_language(hass: HomeAssistant, user: object | None) -> str | None:
    if (user_id := getattr(user, "id", None)) is None:
        return None
    try:
        from homeassistant.components.frontend.storage import async_user_store  # noqa: PLC0415 - optional

        stored = (await async_user_store(hass, user_id)).data.get("language")
    except Exception:  # noqa: BLE001 - only the choice of language depends on this
        _LOGGER.debug("Reading the language of the user failed", exc_info=True)
        return None
    return stored.get("language") if isinstance(stored, dict) else None
