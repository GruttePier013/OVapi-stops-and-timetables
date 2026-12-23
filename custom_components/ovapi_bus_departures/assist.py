"""Assist: 'when does the bus leave?' for voice assistants and chat agents.

- An intent (``OvapiNextDeparture``) that every conversation agent can use: LLM agents get it as a tool, and
  it can be used in your own custom sentences.
- Sentences for Home Assistant's built-in agent (Dutch and English), registered when the conversation
  integration is loaded. That registration uses the same mechanism as the sentence trigger of automations;
  when it is not available the sentences are left out, the intent keeps working.

Which stops answer: the stop named in the question, the stops in the named area or in the area of the voice
satellite, otherwise the stops you walk to from home (shortest walk first), otherwise all stops (at most 3).
Data older than a few minutes is refreshed first: asking is a moment of use.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import date
from typing import Any

import voluptuous as vol
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import intent
from homeassistant.util import dt as dt_util

from .const import DOMAIN, TRIG_ASSIST
from .coordinator import StopCoordinator
from .parser import STATUS_TIMETABLE

_LOGGER = logging.getLogger(__name__)

INTENT_NEXT_DEPARTURE = "OvapiNextDeparture"
MAX_STOPS = 3
REFRESH_AFTER_MIN = 2  # refresh first when the data is older than this
REFRESH_TIMEOUT = 8  # seconds an answer waits at most for OVapi

SENTENCES = {
    "nl": [
        "wanneer (gaat|vertrekt|komt) [de|mijn] [volgende|eerstvolgende] (bus|tram|metro)",
        "hoe laat (gaat|vertrekt|komt) [de|mijn] [volgende|eerstvolgende] (bus|tram|metro)",
        "[de] (volgende|eerstvolgende) (bus|tram|metro)",
        "(bustijden|vertrektijden)",
    ],
    "en": [
        "when (does|is) [the|my] [next] (bus|tram|metro) [leave|leaving|go|going|come|coming]",
        "what time (does|is) [the|my] [next] (bus|tram|metro) [leave|leaving|go|going|come|coming]",
        "[the] next (bus|tram|metro)",
        "(bus times|departure times)",
    ],
}

TEXTS = {
    "nl": {
        "departure": "{stop}: lijn {line} naar {destination} om {time}, over {minutes} min",
        "delay": ", {delay} min later dan gepland",
        "leave": ", vertrek van huis om {leave}",
        "timetable": "{stop}: er is geen live vertrektijd. Volgens de dienstregeling gaat lijn {line} naar {destination} {day} om {time}",
        "days": ("vandaag", "morgen", "op {day}-{month}"),
        "none": "{stop}: geen vertrektijden bekend",
        "no_stops": "Er zijn geen haltes ingesteld.",
        "not_found": "Ik kan geen halte vinden voor {query}.",
    },
    "en": {
        "departure": "{stop}: line {line} to {destination} at {time}, in {minutes} min",
        "delay": ", {delay} min late",
        "leave": ", leave home at {leave}",
        "timetable": "{stop}: there is no live departure. According to the timetable line {line} to {destination} leaves {day} at {time}",
        "days": ("today", "tomorrow", "on {day}/{month}"),
        "none": "{stop}: no departures known",
        "no_stops": "No stops are set up.",
        "not_found": "I can't find a stop for {query}.",
    },
}


def _lang(language: str | None) -> str:
    return "nl" if (language or "").lower().startswith("nl") else "en"


def _coordinators(hass: HomeAssistant) -> list[StopCoordinator]:
    return [
        c for entry in hass.config_entries.async_loaded_entries(DOMAIN) for c in entry.runtime_data.coordinators.values()
    ]


def _device_area(hass: HomeAssistant, c: StopCoordinator) -> str | None:
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, c.entry.entry_id):
        if (DOMAIN, c.key) in device.identifiers:
            return device.area_id
    return None


def _area_ids(hass: HomeAssistant, name: str) -> set[str]:
    wanted = name.casefold().strip()
    return {
        area.id
        for area in ar.async_get(hass).async_list_areas()
        if area.name.casefold() == wanted or any(alias.casefold() == wanted for alias in area.aliases)
    }


def select_stops(
    hass: HomeAssistant, *, name: str | None = None, area: str | None = None, device_id: str | None = None
) -> list[StopCoordinator]:
    """The stops a question is about (see the module docstring), at most MAX_STOPS."""
    stops = sorted(_coordinators(hass), key=lambda c: c.stop["name"].casefold())
    if name:
        query = name.casefold().strip()
        return [c for c in stops if query in c.stop["name"].casefold()][:MAX_STOPS]
    if area:
        ids = _area_ids(hass, area)
        return [c for c in stops if _device_area(hass, c) in ids][:MAX_STOPS]
    if device_id and (device := dr.async_get(hass).async_get(device_id)) and device.area_id:
        here = [c for c in stops if _device_area(hass, c) == device.area_id]
        if here:
            return here[:MAX_STOPS]
    walked = sorted((c for c in stops if c.walking_time_min), key=lambda c: c.walking_time_min)
    return (walked or stops)[:MAX_STOPS]


async def _async_refresh_if_old(stops: list[StopCoordinator]) -> None:
    old = [c for c in stops if c.data is None or (c.age_minutes() or 0) >= REFRESH_AFTER_MIN or c.is_stale()]
    if not old:
        return
    try:
        async with asyncio.timeout(REFRESH_TIMEOUT):
            await asyncio.gather(*(c.async_manual_refresh(TRIG_ASSIST) for c in old), return_exceptions=True)
    except TimeoutError:
        _LOGGER.debug("Assist answers with the data it has: OVapi was slow")


def _stop_text(c: StopCoordinator, t: dict[str, Any]) -> str:
    view = [] if c.is_stale() else c.state_view()
    if not view:
        return t["none"].format(stop=c.stop["name"])
    d = view[0]
    if d["status"] == STATUS_TIMETABLE:
        when = date.fromisoformat(d["date"])
        ahead = (when - dt_util.now().date()).days
        day = t["days"][min(ahead, 2)].format(day=when.day, month=when.month)
        return t["timetable"].format(
            stop=c.stop["name"], line=d["line"], destination=d["destination"], time=d["time"], day=day
        )
    text = t["departure"].format(
        stop=c.stop["name"], line=d["line"], destination=d["destination"], time=d["time"],
        minutes=max(0, d["minutes_until"]),
    )
    if d["delay_min"] > 0:
        text += t["delay"].format(delay=d["delay_min"])
    if c.walking_time_min:
        now = dt_util.utcnow().timestamp()
        catchable = next((x for x in view if x["exp"] - c.walking_time_min * 60 >= now), None)
        if catchable:
            leave = dt_util.as_local(dt_util.utc_from_timestamp(catchable["exp"] - c.walking_time_min * 60))
            text += t["leave"].format(leave=leave.strftime("%H:%M"))
    return text


async def async_answer(
    hass: HomeAssistant,
    *,
    name: str | None = None,
    area: str | None = None,
    device_id: str | None = None,
    language: str | None = None,
) -> str:
    t = TEXTS[_lang(language)]
    if not _coordinators(hass):
        return t["no_stops"]
    stops = select_stops(hass, name=name, area=area, device_id=device_id)
    if not stops:
        return t["not_found"].format(query=name or area or "")
    await _async_refresh_if_old(stops)
    return ". ".join(_stop_text(c, t) for c in stops) + "."


class NextDepartureIntent(intent.IntentHandler):
    """'When does the bus leave?' — the next departures of the public transport stops (OVapi)."""

    intent_type = INTENT_NEXT_DEPARTURE
    description = (
        "Tells when the next bus, tram or metro leaves from the user's public transport stops (OVapi), with "
        "delays and when to leave home. Optionally for one stop (part of its name) or for the stops in an area."
    )
    slot_schema = {vol.Optional("name"): cv.string, vol.Optional("area"): cv.string}  # noqa: RUF012

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        slots = self.async_validate_slots(intent_obj.slots)
        speech = await async_answer(
            self.hass,
            name=slots.get("name", {}).get("value"),
            area=slots.get("area", {}).get("value"),
            device_id=intent_obj.device_id,
            language=intent_obj.language,
        )
        response = intent_obj.create_response()
        response.async_set_speech(speech)
        return response


def sentence_callback(hass: HomeAssistant) -> Callable[[Any, Any], Any]:
    """Answer of the built-in agent's sentences (same answer as the intent)."""

    async def answer(user_input: Any, _result: Any) -> str:
        return await async_answer(
            hass, device_id=getattr(user_input, "device_id", None), language=getattr(user_input, "language", None)
        )

    return answer


def async_setup_assist(hass: HomeAssistant) -> CALLBACK_TYPE:
    """Register the intent (always) and the built-in agent's sentences (when possible); returns the undo."""
    intent.async_register(hass, NextDepartureIntent(hass))
    undo: list[CALLBACK_TYPE] = []
    if "conversation" in hass.config.components:
        try:
            from homeassistant.components.conversation.agent_manager import (  # noqa: PLC0415
                get_agent_manager,
            )

            what: tuple[Any, ...] = (SENTENCES[_lang(hass.config.language)], sentence_callback(hass))
            try:  # older versions of Home Assistant want both in one object
                from homeassistant.components.conversation.trigger import TriggerDetails  # noqa: PLC0415
            except ImportError:
                pass
            else:
                what = (TriggerDetails(*what),)
            undo.append(get_agent_manager(hass).register_trigger(*what))
        except Exception:  # noqa: BLE001 - internal API of the conversation integration; the intent still works
            _LOGGER.debug("Could not add the Assist sentences; the intent is still available", exc_info=True)

    def remove() -> None:
        for cb in undo:
            cb()
        intent.async_remove(hass, INTENT_NEXT_DEPARTURE)

    return remove
