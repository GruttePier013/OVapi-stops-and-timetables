"""What someone is doing (driving, cycling, walking) according to the Home Assistant companion app.

Android calls the sensor *Detected activity* (``in_vehicle``, ``on_bicycle``, ...), iOS calls it *Activity*
(``Automotive``, ``Cycling``, ...). The sensor is found through the phone behind a person, never by its name,
so a renamed entity keeps working. Without such a sensor someone simply counts as before.
"""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

MOBILE_APP = "mobile_app"
SENSOR_SUFFIXES = ("_detected_activity", "_activity")  # unique ids: <webhook id>_<sensor>
STATES = {
    # Android
    "in_vehicle": "in_vehicle",
    "on_bicycle": "on_bicycle",
    "on_foot": "walking",
    "walking": "walking",
    "running": "running",
    "still": "still",
    # iOS
    "automotive": "in_vehicle",
    "cycling": "on_bicycle",
    "stationary": "still",
}


def _trackers(hass: HomeAssistant, entity_id: str) -> list[str]:
    """The device trackers behind a person: the one in use now first, then the others."""
    if not entity_id.startswith("person."):
        return [entity_id]
    state = hass.states.get(entity_id)
    if state is None:
        return []
    found = [state.attributes.get("source"), *(state.attributes.get("device_trackers") or [])]
    return list(dict.fromkeys(t for t in found if isinstance(t, str)))


def activity_sensor(hass: HomeAssistant, entity_id: str) -> str | None:
    """The companion app's activity sensor of a person or device tracker, if the phone has one."""
    registry = er.async_get(hass)
    for tracker in _trackers(hass, entity_id):
        entry = registry.async_get(tracker)
        if entry is None or entry.device_id is None or entry.platform != MOBILE_APP:
            continue
        for sensor in er.async_entries_for_device(registry, entry.device_id):
            if (
                sensor.domain == "sensor"
                and sensor.platform == MOBILE_APP
                and str(sensor.unique_id).endswith(SENSOR_SUFFIXES)
            ):
                return sensor.entity_id
    return None


def current_activity(hass: HomeAssistant, sensor: str | None) -> str | None:
    """One of ``const.ACTIVITIES``, or None when it is not known."""
    state = hass.states.get(sensor) if sensor else None
    return STATES.get(state.state.strip().casefold()) if state else None
