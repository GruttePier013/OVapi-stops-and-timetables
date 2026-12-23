"""What a stop is used for, and the start values of its refresh settings."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .const import (
    CONF_DEFAULT_APPROACH_ONLY,
    CONF_DEFAULT_REFRESH_ON_ZONE,
    CONF_DEFAULT_REFRESH_WHEN_EMPTY,
    CONF_DEFAULT_SCHEDULE,
    CONF_DEFAULT_ZONE_INTERVAL,
    CONF_DEFAULT_ZONE_STOP_AFTER,
    CONF_PROFILE,
    CONF_SETTINGS,
)
from .defaults import get_defaults

# What the flow asks: one use sets the settings of the stop that belong together; ``custom`` shows them all.
ROUTINE, OCCASIONAL, BOARD, CUSTOM = "routine", "occasional", "board", "custom"
USES: dict[str, dict[str, Any]] = {
    # around the house, to work or school: in rush hours, and when someone walks to the stop
    ROUTINE: {
        CONF_DEFAULT_SCHEDULE: "every_30_min_rush",
        CONF_DEFAULT_REFRESH_WHEN_EMPTY: False,
        CONF_DEFAULT_REFRESH_ON_ZONE: True,
        CONF_DEFAULT_APPROACH_ONLY: True,
        CONF_DEFAULT_ZONE_INTERVAL: "every_2_min",
        CONF_DEFAULT_ZONE_STOP_AFTER: "30_min",
    },
    # only the Refresh button, the action or an automation
    OCCASIONAL: {
        CONF_DEFAULT_SCHEDULE: "never",
        CONF_DEFAULT_REFRESH_WHEN_EMPTY: False,
        CONF_DEFAULT_REFRESH_ON_ZONE: False,
    },
    # a wall panel: every hour, and when the board runs empty; it does not matter who is near
    BOARD: {
        CONF_DEFAULT_SCHEDULE: "hourly",
        CONF_DEFAULT_REFRESH_WHEN_EMPTY: True,
        CONF_DEFAULT_REFRESH_ON_ZONE: False,
    },
}


def use_of(values: Mapping[str, Any], *, without_zone: bool = False) -> str:
    """The use that these settings belong to; ``without_zone``: a routine stop that has a reason not to look at the zone."""
    for use, wanted in USES.items():
        if all(values.get(key) == value for key, value in wanted.items()):
            return use
    if without_zone and values == {**values, **settings_of(ROUTINE, zone=False)}:
        return ROUTINE
    return CUSTOM


def settings_of(use: str, *, zone: bool = True) -> dict[str, Any]:
    """The settings of a use; without the zone only those that still matter."""
    values = dict(USES[use])
    if values[CONF_DEFAULT_REFRESH_ON_ZONE] and not zone:
        values[CONF_DEFAULT_REFRESH_ON_ZONE] = False
        for key in (CONF_DEFAULT_APPROACH_ONLY, CONF_DEFAULT_ZONE_INTERVAL, CONF_DEFAULT_ZONE_STOP_AFTER):
            values.pop(key)
    return values


# Chosen when a stop was added with 1.2.x; since 1.3.0 the flow stores ``settings``.
# Each profile sets these settings of the stop; the zone radius stays the general default.
PROFILES: dict[str, dict[str, Any]] = {
    # the stop near home: refresh when you walk to it, nothing else
    "near_home": {
        CONF_DEFAULT_SCHEDULE: "never",
        CONF_DEFAULT_REFRESH_WHEN_EMPTY: False,
        CONF_DEFAULT_REFRESH_ON_ZONE: True,
        CONF_DEFAULT_APPROACH_ONLY: True,
        CONF_DEFAULT_ZONE_INTERVAL: "every_2_min",
        CONF_DEFAULT_ZONE_STOP_AFTER: "30_min",
    },
    # commute, outward: every 30 minutes between 06:00 and 09:00 (workdays when a workday sensor is set) + zone
    "commute_morning": {
        CONF_DEFAULT_SCHEDULE: "every_30_min_06_09",
        CONF_DEFAULT_REFRESH_WHEN_EMPTY: False,
        CONF_DEFAULT_REFRESH_ON_ZONE: True,
        CONF_DEFAULT_APPROACH_ONLY: True,
        CONF_DEFAULT_ZONE_INTERVAL: "every_2_min",
        CONF_DEFAULT_ZONE_STOP_AFTER: "30_min",
    },
    # commute, return: every 30 minutes between 16:00 and 19:00 + zone
    "commute_evening": {
        CONF_DEFAULT_SCHEDULE: "every_30_min_16_19",
        CONF_DEFAULT_REFRESH_WHEN_EMPTY: False,
        CONF_DEFAULT_REFRESH_ON_ZONE: True,
        CONF_DEFAULT_APPROACH_ONLY: True,
        CONF_DEFAULT_ZONE_INTERVAL: "every_2_min",
        CONF_DEFAULT_ZONE_STOP_AFTER: "30_min",
    },
    # a departure board (wall panel): filled during the day, hourly plus a refresh when the board runs empty
    "board": {
        CONF_DEFAULT_SCHEDULE: "hourly",
        CONF_DEFAULT_REFRESH_WHEN_EMPTY: True,
        CONF_DEFAULT_REFRESH_ON_ZONE: True,
        CONF_DEFAULT_APPROACH_ONLY: True,
        CONF_DEFAULT_ZONE_INTERVAL: "every_2_min",
        CONF_DEFAULT_ZONE_STOP_AFTER: "30_min",
    },
    # now and then: only the Refresh button, the action or your own automation
    "occasional": {
        CONF_DEFAULT_SCHEDULE: "never",
        CONF_DEFAULT_REFRESH_WHEN_EMPTY: False,
        CONF_DEFAULT_REFRESH_ON_ZONE: False,
        CONF_DEFAULT_APPROACH_ONLY: True,
        CONF_DEFAULT_ZONE_INTERVAL: "every_2_min",
        CONF_DEFAULT_ZONE_STOP_AFTER: "30_min",
    },
}


def stop_defaults(options: Mapping[str, Any] | None, stop: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Start values of a stop's settings: the general defaults, then its 1.2.x profile, then its own choices."""
    values = get_defaults(options)
    stop = stop or {}
    if (profile := stop.get(CONF_PROFILE)) in PROFILES:
        values.update(PROFILES[profile])
    own = stop.get(CONF_SETTINGS)
    if isinstance(own, Mapping):
        values = get_defaults({**values, **{k: v for k, v in own.items() if k in values}})
    return values
