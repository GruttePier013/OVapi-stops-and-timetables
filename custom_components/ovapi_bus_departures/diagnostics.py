"""Diagnostics download: configuration, health state and the OVapi answers, without what tells which stops these are."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .api import TLS_VERIFICATION
from .const import DOMAIN
from .coordinator import DutchBusConfigEntry, StopCoordinator
from .privacy import error_text, line_labels, shown_answer, shown_departure, shown_stop
from .stops import CONF_STOPS, get_stops

# Stops have a number here and no name, code, destination or place, and refreshes have no time: a refresh because
# someone came near tells when that person was at the stop. What is redacted below is a second line of defence.
TO_REDACT = {
    "lat", "lon", "latitude", "longitude", "Latitude", "Longitude", "person_entities", "persons",
    "address", "coordinates", "location", "marker", "nearest_entity", "name", "town", "origin", "stop_code",
    "destination", "destinations", "distance_m", "nearest_m", "walking_time_min",
}
RAW_PASSES_PER_STOP = 5  # enough to see the OVapi format, without a 200 kB download


async def _raw_response(c: StopCoordinator, label: Callable[[Any], str]) -> dict[str, Any]:
    """Fetch the raw OVapi answer now (not kept in memory between refreshes)."""
    try:
        results = await c.api.async_fetch_group(c.tpc_codes)
    except Exception as err:  # noqa: BLE001
        return {"error": error_text(err)}
    return {
        f"code {n}": shown_answer(res.get(code) if isinstance(res, dict) else res, RAW_PASSES_PER_STOP, label)
        for n, (code, res) in enumerate(results.items(), 1)
    }


async def _stop_diagnostics(c: StopCoordinator) -> dict[str, Any]:
    view, label = c.view(), line_labels()
    return {
        "config": shown_stop(c.stop, label),
        "health": {
            "last_update_success": c.last_update_success,
            "consecutive_errors": c.consecutive_failures,
            "max_errors": c.max_errors,
            "paused": c.paused,
            "last_error": c.last_error,
            "data_age_min": c.age_minutes(),
            "stale": c.is_stale(),
            "sources_ok": c.data["sources_ok"] if c.data else None,
            "raw_passes": c.data["raw_passes"] if c.data else None,
        },
        "settings": {
            "schedule": c.schedule,
            "refresh_on_approach": c.refresh_on_approach,
            "approach_only": c.approach_only,
            "refresh_when_empty": c.refresh_when_empty,
            "zone_interval_min": c.zone_interval_min,
            "zone_stop_after_min": c.zone_stop_after_min,
            "zone_cooldown_min": c.zone_cooldown_min,
            "proximity_radius": c.proximity_radius,
            "approach_zone_m": c.approach_zone_m,
        },
        "proximity": {
            "nearby": len(c.nearby),
            "nearest_m": c.nearest_m,
            "approaching": c.approaching,
            "approach_pending": len(c.approach_pending),
            "nearby_by_zone_only": len(c.nearby.keys() & c.zone_positioned),
        },
        "refresh": {
            "last_trigger": c.last_fetch_trigger,
            "departure_refresh_planned": c.departure_refresh_at is not None,
            # newest first; the codes are explained in const.py and the documentation
            "triggers": [{k: v for k, v in t.items() if k != "at"} for t in c.triggers],
        },
        "departures_in_view": len(view),
        "status": c.stop_status(),
        "first_departures": [shown_departure(d, label) for d in view[:3]],
        "raw_response": await _raw_response(c, label),
    }


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: DutchBusConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data
    return async_redact_data(
        {
            "options": {**entry.options, CONF_STOPS: len(get_stops(entry))},
            "api": {
                "consecutive_errors": data.api.consecutive_errors,
                "outage": data.api.outage,
                "paused_for_s": round(data.api.blocked_for),
                "rate_limited_for_s": round(data.api.rate_limited_for),
                "ignored_gps_jumps": data.tracker.ignored_jumps if data.tracker else 0,
                "spacing_s": data.api.spacing,
                "tls": {
                    "state": data.api.tls_state,  # ok / failed
                    "verification": TLS_VERIFICATION,
                    "certificate_names": data.api.cert_names,  # DNS names of the last accepted certificate
                    "since": data.api.tls_since,
                    "error": data.api.tls_error,
                },
                "rejected_codes": len(data.api.rejected_codes),  # left out for now
                "counters": dict(data.api.stats),  # since the last restart of Home Assistant
            },
            "ndov_file": await data.api.async_chb_info(),
            "timetables": data.api.usual.info(),
            "messages": data.api.alerts.info(),
            "stops": dict(
                zip(
                    (c.log_name for c in data.coordinators.values()),
                    await asyncio.gather(*(_stop_diagnostics(c) for c in data.coordinators.values())),
                    strict=True,
                )
            ),
        },
        TO_REDACT,
    )


async def async_get_device_diagnostics(
    hass: HomeAssistant, entry: DutchBusConfigEntry, device: DeviceEntry
) -> dict[str, Any]:
    coordinators = entry.runtime_data.coordinators
    for domain, key in device.identifiers:
        if domain == DOMAIN and key in coordinators:
            return async_redact_data(await _stop_diagnostics(coordinators[key]), TO_REDACT)
    return {}
