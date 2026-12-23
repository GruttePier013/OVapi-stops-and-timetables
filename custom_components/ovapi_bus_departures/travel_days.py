"""Is today a day to travel? Without that, the rush-hour schedules have nothing to do.

A sensor says so itself: off is not. A calendar is only 'on' during an appointment, while the rush hours are before and
after it, so there any appointment today counts. Only whether there is one is used, not what it is about.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .privacy import error_details

_LOGGER = logging.getLogger(__name__)
KEEP = timedelta(minutes=10)  # all stops ask at the same moment, and some calendars are on the internet
TIMEOUT_S = 15
ASKED: HassKey[dict[str, Any]] = HassKey(f"{DOMAIN}_travel_day")


async def async_is_travel_day(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Every day counts without a sensor, and also when it is unknown or the calendar cannot be read."""
    state = hass.states.get(entity_id) if entity_id else None
    if state is None:
        return True
    if state.domain != "calendar":
        return state.state != "off"
    asked = hass.data.setdefault(ASKED, {"lock": asyncio.Lock()})
    async with asked["lock"]:
        now = dt_util.now()
        if asked.get("for") != (entity_id, now.date()) or now - asked["at"] >= KEEP:
            asked.update({"for": (entity_id, now.date()), "at": now, "answer": await _async_has_appointment(hass, state.entity_id)})
        return asked["answer"]


async def _async_has_appointment(hass: HomeAssistant, entity_id: str) -> bool:
    today = dt_util.start_of_local_day()
    period = {"start_date_time": today, "end_date_time": dt_util.start_of_local_day(today.date() + timedelta(days=1))}
    try:
        async with asyncio.timeout(TIMEOUT_S):
            answer = await hass.services.async_call(
                "calendar", "get_events", {"entity_id": entity_id, **period}, blocking=True, return_response=True
            )
        return bool(answer[entity_id]["events"])
    except Exception as err:  # noqa: BLE001 - a calendar that fails must not stop the refreshing
        _LOGGER.debug("Reading the calendar with travel days failed: %s", error_details(err))
        return True
