"""Sensors per stop (same attributes as the YAML sensors, so existing cards keep working)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import MATCH_ALL, EntityCategory, UnitOfLength
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .const import (
    CONF_AREA,
    CONF_LINE_SENSORS,
    CONF_MAP_LOGO,
    CONF_MINUTE_UPDATES,
    DEFAULT_LINE_SENSORS,
    DOMAIN,
    ENTITY_ID_PREFIX,
    ID_SUFFIX,
    INTEGRATION_VERSION,
    OVAPI_BASE,
    STATIC_URL,
)
from .coordinator import DutchBusConfigEntry, StopCoordinator
from .parser import (
    distance_m,
    first_transport_type,
    minute_floor,
    next_departure_text,
    summarize,
    transport_icon,
)


async def async_setup_entry(
    hass: HomeAssistant, entry: DutchBusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities: list[DutchBusEntity] = []
    for c in entry.runtime_data.coordinators.values():
        entities += [
            NextDeparture(c),
            Departures(c),
            Lines(c),
            NearbyPersons(c),
            LeaveHome(c),
            DistanceToPerson(c),
            FetchedCount(c),
            LastUpdate(c),
            TpcCodes(c),
            ErrorCount(c),
        ]
        if c.location is not None:
            entities.append(StopOnMap(c))
        if entry.options.get(CONF_LINE_SENSORS, DEFAULT_LINE_SENSORS):
            _setup_line_sensors(c, async_add_entities)
        if c.location is not None:
            entities.append(StopDistance(c))
        if c.stop.get("stop_code"):
            entities.append(GtfsStopCode(c))
    async_add_entities(entities)


def _setup_line_sensors(c: StopCoordinator, async_add_entities: AddEntitiesCallback) -> None:
    """One sensor per line serving the stop; new lines get a sensor automatically on a later refresh."""
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [line for line in {*c.known_lines(), *c.lines} if line not in known]
        if new:
            known.update(new)
            async_add_entities([LineDeparture(c, line) for line in sorted(new)])

    add_new()
    c.entry.async_on_unload(c.async_add_listener(add_new))


def _all(c: StopCoordinator) -> list[dict[str, Any]]:
    """Every parsed departure of the stop (cancelled and departed ones included): fallback for the icon."""
    return c.data["departures"] if c.data else []


class DutchBusEntity(CoordinatorEntity[StopCoordinator]):
    _attr_has_entity_name = True
    # Attributes are informational (departure lists, positions): keep them out of the recorder database.
    # The states themselves are still recorded and cards read the attributes from the state machine.
    _unrecorded_attributes = frozenset({MATCH_ALL})

    @property
    def available(self) -> bool:
        """After a failed refresh the last data stays visible (and becomes 'Data vernieuwen' after the timeout)."""
        return self.coordinator.data is not None or self.coordinator.last_update_success

    def __init__(self, coordinator: StopCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = key  # for the translated options of e.g. the select
        # unique_id format unchanged since 0.1.x
        self._attr_unique_id = f"{coordinator.key}_{key}"
        platform = type(self).__module__.rsplit(".", 1)[-1]  # module names equal the platform domains
        suffix = ID_SUFFIX.get(key, key)  # line sensors: line_<number>
        parts = [ENTITY_ID_PREFIX, coordinator.stop["name"], suffix]
        # slugify the whole id: a line number such as "N74" must not give an invalid (upper case) entity id
        self.entity_id = f"{platform}.{slugify('_'.join(p for p in parts if p))}"
        loc = coordinator.location
        # 'Visit' on the device page opens the stop on a map
        url = (
            f"https://www.openstreetmap.org/?mlat={loc[0]:.6f}&mlon={loc[1]:.6f}"
            f"#map=18/{loc[0]:.6f}/{loc[1]:.6f}"
            if loc
            else f"{OVAPI_BASE}/tpc/{','.join(coordinator.tpc_codes)}"
        )
        # the area chosen when the stop was added; only used when the device is created
        area_id = coordinator.stop.get(CONF_AREA)
        area = ar.async_get(coordinator.hass).async_get_area(area_id) if area_id else None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.key)},
            name=coordinator.stop["name"],
            manufacturer="OVapi and NDOV",
            model="OVapi bus departures",
            sw_version=INTEGRATION_VERSION,
            configuration_url=url,
            **({"suggested_area": area.name} if area else {}),
        )


class MinuteTickerMixin:
    """Rewrite the state every minute (minutes-until, disappearance of departed buses).

    The YAML sensors did this via ``now()`` in the template; here it happens without a new
    OVapi request, even when polling is off. The stop coordinator has one shared timer for this.
    """

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()  # type: ignore[misc]
        self.async_on_remove(  # type: ignore[attr-defined]
            self.coordinator.async_add_tick_listener(self._handle_tick)  # type: ignore[attr-defined]
        )
        self._tick_signature = self._signature()

    _tick_signature: tuple[Any, ...] | None = None

    def _signature(self) -> tuple[Any, ...]:
        c = self.coordinator  # type: ignore[attr-defined]
        view = c.view()
        return (c.data["fetched"] if c.data else None, len(view), view[0]["exp"] if view else None)

    @callback
    def _handle_tick(self) -> None:
        if not self.coordinator.entry.options.get(CONF_MINUTE_UPDATES, True):  # type: ignore[attr-defined]
            # only write when something visible changes: the first bus, the number of buses or the data itself
            signature = self._signature()
            if signature == self._tick_signature:
                return
            self._tick_signature = signature
        self.async_write_ha_state()  # type: ignore[attr-defined]


class ProximityMixin:
    """Write the state when the persons near the stop change (not on every coordinator update of the stop)."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()  # type: ignore[misc]
        self.async_on_remove(  # type: ignore[attr-defined]
            self.coordinator.async_add_proximity_listener(self.async_write_ha_state)  # type: ignore[attr-defined]
        )


class NextDeparture(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "next_departure")

    @property
    def icon(self) -> str:
        c = self.coordinator
        return transport_icon(first_transport_type(c.state_view(), c.view_full(), _all(c)), "mdi:bus-clock")

    @property
    def native_value(self) -> datetime | None:
        view = self.coordinator.state_view()
        return dt_util.utc_from_timestamp(minute_floor(view[0]["exp"])) if view else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        view = self.coordinator.state_view()
        if not view:
            return {}
        d = view[0]
        return {
            "summary": d["summary"],
            "live": d["live"],
            "line_name": d["line_name"],
            "direction": d["direction"],
            "line": d["line"],
            "destination": d["destination"],
            "planned": d["planned"],
            "minutes_until": d["minutes_until"],
            "delay_min": d["delay_min"],
            "status": d["status"],
            "tpc": d["tpc"],
        }


class LeaveHome(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    """When to leave home for the first departure you can still catch on foot (walking time per stop)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:walk"

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "leave_home")

    def _catchable(self) -> tuple[dict[str, Any], float] | None:
        walk = self.coordinator.walking_time_min
        if not walk or self.coordinator.is_stale():
            return None
        now = dt_util.utcnow().timestamp()
        for d in self.coordinator.state_view():
            leave = d["exp"] - walk * 60
            if leave >= now - 30:  # still catchable (a few seconds of grace, like the departure list)
                return d, leave
        return None

    @property
    def native_value(self) -> datetime | None:
        found = self._catchable()
        return dt_util.utc_from_timestamp(minute_floor(found[1])) if found else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        found = self._catchable()
        if not found:
            return {"walking_time_min": self.coordinator.walking_time_min}
        d, leave = found
        return {
            "walking_time_min": self.coordinator.walking_time_min,
            "summary": d["summary"],
            "departure": d["time"],
            "line": d["line"],
            "destination": d["destination"],
            "delay_min": d["delay_min"],
            "live": d["live"],
            "minutes_until_leave": max(0, round((leave - dt_util.utcnow().timestamp()) / 60)),
        }


class Lines(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    """Lines currently in the data: '34, 73, 350'. Handy to see that a line is not running."""

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "lines")

    @property
    def icon(self) -> str:
        return "mdi:sync-off" if self.coordinator.is_stale() else "mdi:bus-multiple"

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.data:
            return None
        if self.coordinator.is_stale():
            return self.coordinator.t("refresh_data")
        lines = self.coordinator.known_lines()
        return ", ".join(lines) if lines else self.coordinator.t("none")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        lines = self.coordinator.known_lines()
        return {"lines": lines, "count": len(lines)}  # list for code and automations


class NearbyPersons(ProximityMixin, DutchBusEntity, SensorEntity):
    """'None' or the names of the followed persons within the zone radius of the stop."""


    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "nearby_count")

    @property
    def available(self) -> bool:
        return True  # whether or not OVapi answers

    def _names(self) -> list[str]:
        names = []
        for entity_id in self.coordinator.nearby:
            state = self.hass.states.get(entity_id)
            names.append(str(state.name) if state else entity_id)
        return sorted(names, key=str.casefold)

    @property
    def native_value(self) -> str:
        names = self._names()
        return ", ".join(names) if names else self.coordinator.t("none")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        return {
            "count": len(c.nearby),
            "persons": self._names(),
            "person_entities": sorted(c.nearby),
            "nearest_m": c.nearest_m,
            "radius_m": c.proximity_radius,
        }


class DistanceToPerson(ProximityMixin, DutchBusEntity, SensorEntity):
    """Distance from the stop to the nearest followed person (rounded), also when nobody is inside the zone."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.METERS

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "distance_to_person")

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> int | None:
        return self.coordinator.nearest_m

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        entity_id = c.nearest_entity
        state = self.hass.states.get(entity_id) if entity_id else None
        return {
            "person": (state.name if state else entity_id),
            "in_zone": bool(c.nearby),
            "approaching": c.approaching,
            "radius_m": c.proximity_radius,
            "approach_zone_m": c.approach_zone_m,
            # 'zone': only presence in a zone is known (no GPS), so approaching cannot be measured
            "position": None if entity_id is None else "zone" if entity_id in c.zone_positioned else "gps",
        }


class Departures(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    """State '14:05 (Line 74)' / 'No departures', attribute ``departures`` (and ``cancelled``)."""

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "departures")

    @property
    def icon(self) -> str:
        c = self.coordinator
        if c.is_stale():
            return "mdi:sync-off"
        return transport_icon(first_transport_type(c.state_view(), c.view_full(), _all(c)), "mdi:bus-clock")

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.data:
            return None
        if self.coordinator.is_stale():
            return self.coordinator.t("refresh_data")
        return summarize(self.coordinator.state_view(), self.coordinator.t)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        fetched = c.data["fetched"] if c.data else None
        return {
            "updated": dt_util.as_local(fetched).replace(microsecond=0).isoformat()
            if fetched
            else None,
            "data_age_min": c.age_minutes(),
            "stale": c.is_stale(),
            "departures": c.view(),
            "cancelled": c.cancelled(),  # cancelled departures with the operator's reason (not in 'departures')
            "live_count": sum(1 for d in c.view() if d["live"]),
            "messages": c.data["messages"] if c.data else [],
            "sources": c.tpc_codes,
            "line_filter": c.lines,
            "partial": bool(c.data and c.data["partial"]),
            "missing_codes": c.data.get("missing", []) if c.data else [],
            "failed_attempts": c.consecutive_failures,
            "last_error": c.last_error,
        }


class LineDeparture(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    """Next departure of one line at this stop (optional, enable under Configure → Settings)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: StopCoordinator, line: str) -> None:
        super().__init__(coordinator, f"line_{line}")
        self._line = line
        self._attr_translation_key = "line"
        self._attr_translation_placeholders = {"line": line}

    def _items(self, *, state: bool = False) -> list[dict[str, Any]]:
        if self.coordinator.is_stale():
            return []
        view = self.coordinator.state_view() if state else self.coordinator.view_full()
        return [d for d in view if d["line"] == self._line]

    @property
    def icon(self) -> str:
        c = self.coordinator
        own = [d for d in _all(c) if d.get("line") == self._line]
        return transport_icon(first_transport_type(self._items(), own), "mdi:bus")

    @property
    def native_value(self) -> datetime | None:
        items = self._items(state=True)
        return dt_util.utc_from_timestamp(minute_floor(items[0]["exp"])) if items else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        items = self._items()
        if not items:
            return {"line": self._line, "status": self.coordinator.t("no_buses")}
        d = items[0]
        return {
            "line": self._line,
            "summary": d["summary"],
            "destination": d["destination"],
            "planned": d["planned"],
            "minutes_until": d["minutes_until"],
            "delay_min": d["delay_min"],
            "status": d["status"],
            "live": d["live"],
            "upcoming": [
                {
                    "time": x["time"],
                    "planned": x["planned"],
                    "minutes_until": x["minutes_until"],
                    "delay_min": x["delay_min"],
                    "destination": x["destination"],
                    "status": x["status"],
                    "live": x["live"],
                }
                for x in items[1:]
            ],
        }


class StopOnMap(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    """Stop on the map: the latitude/longitude attributes draw the pin; the state is the next bus."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "location")
        self._attr_name = None  # name = device name (the stop name the user chose)

    @property
    def available(self) -> bool:
        return self.coordinator.location is not None

    @property
    def native_value(self) -> str:
        if self.coordinator.needs_refresh():
            return self.coordinator.t("refresh_data")
        return next_departure_text(self.coordinator.state_view(), self.coordinator.t)

    @property
    def icon(self) -> str:
        return "mdi:map-marker-off" if self.coordinator.needs_refresh() else "mdi:bus-stop"

    @property
    def entity_picture(self) -> str | None:
        """Stop marker on the map (can be disabled in the options); with outdated data the struck-through icon is used."""
        if self.coordinator.needs_refresh():
            return f"{STATIC_URL}/stop_unknown.png"  # no, outdated or empty bus data: grey stop with question mark
        if self.coordinator.entry.options.get(CONF_MAP_LOGO, True):
            return f"{STATIC_URL}/stop_marker.png"
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        loc = self.coordinator.marker_location
        return {"latitude": loc[0], "longitude": loc[1]} if loc else {}


class FetchedCount(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    """Number of departure times still in the future; counts down every minute and at 0 the stop has no data left."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "fetched_departures")

    @property
    def native_value(self) -> int | None:
        return len(self.coordinator.view_full()) if self.coordinator.data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data
        if not d:
            return {}
        cancelled = sum(1 for x in d["departures"] if x["status"] == "CANCEL")
        return {
            "fetched": d.get("fetched_count", len(d["departures"])),  # number of departures in the last OVapi answer
            "passes_in_response": d["raw_passes"],
            "cancelled": cancelled,
            "sources_ok": d["sources_ok"],
            "sources_total": len(self.coordinator.tpc_codes),
        }


class LastUpdate(DutchBusEntity, SensorEntity):
    """When the data was last fetched, and why (reason codes of the recent refresh triggers)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    # 'trigger' changes together with the state, so the history shows why each refresh happened;
    # the list of recent triggers is only for the moment and stays out of the recorder
    _unrecorded_attributes = frozenset({"recent_triggers"})

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "last_update")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_trigger_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.data["fetched"] if self.coordinator.data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "trigger": self.coordinator.last_fetch_trigger,
            "recent_triggers": self.coordinator.recent_triggers(),
            "departure_refresh_at": (
                dt_util.as_local(at).replace(microsecond=0).isoformat()
                if (at := self.coordinator.departure_refresh_at)
                else None
            ),
        }


class ErrorCount(DutchBusEntity, SensorEntity):
    """Consecutive errors of this stop; the stop pauses automatic refreshes at the maximum."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:alert-circle-outline"

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "error_count")

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> int:
        return self.coordinator.consecutive_failures

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        return {
            "paused": c.paused,
            "max_errors": c.max_errors,
            "last_error": c.last_error,
            "api_consecutive_errors": c.api.consecutive_errors,
            "api_paused_for_s": round(c.api.blocked_for),
        }


class _Metadata(DutchBusEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False


class TpcCodes(_Metadata):
    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "tpc_code")

    @property
    def native_value(self) -> str:
        return ", ".join(self.coordinator.tpc_codes)


class GtfsStopCode(_Metadata):
    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "stop_code")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.stop.get("stop_code")


class StopDistance(_Metadata):
    _attr_native_unit_of_measurement = UnitOfLength.METERS
    _attr_device_class = SensorDeviceClass.DISTANCE

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "distance_m")

    @property
    def native_value(self) -> int | None:
        loc = self.coordinator.location
        if loc is None:
            return None
        return round(distance_m(loc[0], loc[1], self.hass.config.latitude, self.hass.config.longitude))
