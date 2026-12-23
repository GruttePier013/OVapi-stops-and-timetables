"""Translated runtime texts (states and explanations) with English fallbacks; no Home Assistant imports."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .const import DOMAIN

DEFAULTS: dict[str, str] = {
    "no_buses": "No departures",
    "refresh_data": "Refresh data",
    "none": "None",
    "stop_closed": "Closed",
    "stop_closed_until": "Closed until {date}",
    "months": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec",
    "line_short": "Line {line}",
    "line_at": "Line {line} at {time}",
    "timetable_next": "{time} (Line {line}, timetable)",
    "timetable_later": "{day}/{month} {time} (Line {line}, timetable)",
    "explain_refresh_on_approach": (
        "On: as soon as a followed person enters the zone radius of this stop, the departures are refreshed "
        "right away (then at the refresh frequency in zone). If the stop is inside the Home Assistant home zone "
        "this is off by default. Followed persons are set under Configure."
    ),
    "explain_refresh_schedule": (
        "How often this stop refreshes by itself, besides the zone and the Refresh button: {count} times a day. "
        "'Never' = only the button, the zone or your own automation."
    ),
    "explain_refresh_schedule_heavy": (
        "This schedule refreshes {count} times a day. OVapi is a free service that asks to keep the load low: "
        "use the zone or a rush-hour schedule when you can."
    ),
    "explain_refresh_when_empty": (
        "On: when the last departure of this stop is gone, the stop refreshes once (between {start}:00 and "
        "{end}:00). Off: the refresh frequency is the limit, so 'Daily' is once a day and 'Never' is never. "
        "During a zone visit an empty stop always refreshes once."
    ),
    "explain_approach_only": (
        "On: refreshes in the zone (after the first one on entry) only happen when someone inside the approach "
        "zone (the radius, at least 300 m) got at least {meters} m closer since the previous refresh (more if their GPS fix is less accurate). "
        "Movement outside the zone never counts."
    ),
}


class Texts:
    """Look up ``component.<domain>.exceptions.<key>.message`` in the loaded translations."""

    def __init__(self, translations: Mapping[str, str] | None = None) -> None:
        self._translations = translations or {}

    def __call__(self, key: str, **values: Any) -> str:
        template = self._translations.get(f"component.{DOMAIN}.exceptions.{key}.message") or DEFAULTS.get(key, key)
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):  # a broken translation must not break the entity
            return DEFAULTS.get(key, key).format(**values) if key in DEFAULTS else key
