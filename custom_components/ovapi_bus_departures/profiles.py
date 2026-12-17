"""Profiles: one choice per stop that sets its refresh settings (instead of seven separate settings)."""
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
)
from .defaults import get_defaults

PROFILE_DEFAULT = "default"  # the general defaults (Configure -> Settings)
PROFILE_KEEP = "keep"  # editing a stop: keep its current settings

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
NEW_STOP_PROFILES = [PROFILE_DEFAULT, *PROFILES]
EDIT_STOP_PROFILES = [PROFILE_KEEP, PROFILE_DEFAULT, *PROFILES]


def stop_defaults(options: Mapping[str, Any] | None, stop: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Start values of a stop's settings: the general defaults, overridden by the stop's profile."""
    values = get_defaults(options)
    profile = (stop or {}).get("profile")
    if profile in PROFILES:
        values.update(PROFILES[profile])
    return values


def profile_values(options: Mapping[str, Any] | None, profile: str) -> dict[str, Any] | None:
    """The settings a profile chosen in the flow stands for; None for 'keep'."""
    if profile == PROFILE_KEEP:
        return None
    return stop_defaults(options, {"profile": profile})
