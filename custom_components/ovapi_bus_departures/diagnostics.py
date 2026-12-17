"""Diagnostics download: configuration, health state and the raw OVapi responses (locations are redacted)."""
from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .api import TLS_VERIFICATION
from .const import DOMAIN
from .coordinator import DutchBusConfigEntry, StopCoordinator

# Distances count as locations: a named stop plus its distance to home (or to a person) gives away where
# someone lives. Diagnostics are built on every download and never stored, so this applies to every download.
TO_REDACT = {
    "lat", "lon", "latitude", "longitude", "Latitude", "Longitude", "person_entities", "persons",
    "address", "coordinates", "location", "marker", "nearest_entity",
    "distance_m", "nearest_m", "walking_time_min",
}
RAW_PASSES_PER_STOP = 5  # enough to see the OVapi format, without a 200 kB download


def _trim_passes(answer: Any) -> Any:
    """Keep the first RAW_PASSES_PER_STOP passes (by expected departure) of one timing point answer."""
    if not isinstance(answer, dict) or not isinstance(answer.get("Passes"), dict):
        return answer
    passes = answer["Passes"]
    first = sorted(passes, key=lambda k: str((passes[k] or {}).get("ExpectedDepartureTime", "")))[:RAW_PASSES_PER_STOP]
    return {**answer, "Passes": {k: passes[k] for k in first}, "passes_total": len(passes)}


async def _raw_response(c: StopCoordinator) -> dict[str, Any]:
    """Fetch the raw OVapi answer now (not kept in memory between refreshes)."""
    try:
        results = await c.api.async_fetch_group(c.tpc_codes)
    except Exception as err:  # noqa: BLE001
        return {"error": str(err)}
    return {
        code: (
            _trim_passes(res[code])
            if isinstance(res, dict) and code in res
            else str(res)
            if isinstance(res, BaseException)
            else None
        )
        for code, res in results.items()
    }


async def _stop_diagnostics(c: StopCoordinator) -> dict[str, Any]:
    view = c.view()
    return {
        "config": c.stop,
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
            "departure_refresh_at": c.departure_refresh_at.isoformat() if c.departure_refresh_at else None,
            "triggers": list(c.triggers),  # newest first; codes are explained in const.py and the README
        },
        "departures_in_view": len(view),
        "first_departures": view[:3],
        "raw_response": await _raw_response(c),
    }


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: DutchBusConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data
    return async_redact_data(
        {
            "options": dict(entry.options),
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
                "rejected_codes": data.api.rejected_codes,  # code -> seconds it is still left out
                "counters": dict(data.api.stats),  # since the last restart of Home Assistant
            },
            "ndov_file": await data.api.async_chb_info(),
            "stops": dict(
                zip(
                    data.coordinators,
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
