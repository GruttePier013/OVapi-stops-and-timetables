"""Sensors per stop (same attributes as the YAML sensors, so existing cards keep working)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
)
from homeassistant.const import MATCH_ALL, EntityCategory, UnitOfLength
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AREA,
    CONF_LINE_SENSORS,
    CONF_MAP_LOGO,
    CONF_MINUTE_UPDATES,
    DEFAULT_LINE_SENSORS,
    DOMAIN,
    INTEGRATION_VERSION,
    OVAPI_BASE,
    STATIC_URL,
)
from .coordinator import DutchBusConfigEntry, StopCoordinator
from .names import async_suggest_entity_id, object_id
from .parser import (
    distance_m,
    first_transport_type,
    minute_floor,
    next_departure_text,
    sorted_lines,
    summarize,
    transport_icon,
)

MARKERS = "9b3274f4"  # changes with the pictures of the markers, so a browser never keeps old ones (checked by the tests)


async def async_setup_entry(
    hass: HomeAssistant, entry: DutchBusConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    groups = entry.runtime_data.groups
    registry = er.async_get(hass)
    for c in entry.runtime_data.coordinators.values():  # 'Leave home' existed up to 1.2.x
        if old := registry.async_get_entity_id("sensor", DOMAIN, f"{c.key}_leave_home"):
            registry.async_remove(old)
    for c in entry.runtime_data.coordinators.values():
        entities: list[DutchBusEntity] = [
            NextDeparture(c),
            Departures(c),
            Schedule(c),
            Lines(c),
            NearbyPersons(c),
            DistanceToPerson(c),
            RemainingToday(c),
            FetchedCount(c),
            LastUpdate(c),
            TpcCodes(c),
            ErrorCount(c),
        ]
        entry.async_on_unload(c.api.usual.async_follow(c.quay_codes, c.async_update_listeners))
        if c.location is not None:
            entities.append(StopOnMap(c))
        if entry.options.get(CONF_LINE_SENSORS, DEFAULT_LINE_SENSORS):
            _setup_line_sensors(c, async_add_entities)
        if c.location is not None:
            entities.append(StopDistance(c))
        if c.stop.get("stop_code"):
            entities.append(GtfsStopCode(c))
        async_add_entities(entities, config_subentry_id=groups.get(c.key))


def _setup_line_sensors(c: StopCoordinator, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """One sensor per line serving the stop, also when it does not run now; new lines get a sensor automatically."""
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [line for line in {*c.known_lines(), *c.lines, *c.timetable_lines()} if line not in known]
        if new:
            known.update(new)
            group = c.entry.runtime_data.groups.get(c.key)
            async_add_entities([LineDeparture(c, line) for line in sorted(new)], config_subentry_id=group)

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
        self.entity_id = f"{platform}.{object_id(coordinator.stop['name'], key)}"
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
            manufacturer="GruttePier013",
            model="Public Transport timetables (OV-api)",
            entry_type=DeviceEntryType.SERVICE,  # so Home Assistant says "Version", not "Firmware"
            sw_version=INTEGRATION_VERSION,
            configuration_url=url,
            **({"suggested_area": area.name} if area else {}),
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.registry_entry:  # after a new entity id, Home Assistant adds it again with the name from the start
            async_suggest_entity_id(self.hass, self.registry_entry, self.coordinator.key, self.coordinator.stop["name"])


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
        # lists for code and automations; usual_lines: from the timetable, also when nothing departs now
        return {"lines": lines, "count": len(lines), "usual_lines": self.coordinator.usual_lines()}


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


KM_ABOVE_M, WHOLE_KM_FROM_M = 2000, 10_000


class DistanceMixin(SensorEntity):
    """Meters up to 2 km, kilometers above that, without decimals that say nothing: 350 m, 2.3 km, 33 km.

    Home Assistant keeps the number of decimals in the entity registry, so that is changed when it is another one.
    """

    _attr_device_class = SensorDeviceClass.DISTANCE

    @property
    def meters(self) -> int | None:
        raise NotImplementedError

    def _in_km(self) -> bool:
        return (self.meters or 0) > KM_ABOVE_M

    @property
    def native_unit_of_measurement(self) -> str:
        return UnitOfLength.KILOMETERS if self._in_km() else UnitOfLength.METERS

    @property
    def suggested_display_precision(self) -> int:
        return 1 if self._in_km() and (self.meters or 0) < WHOLE_KM_FROM_M else 0

    @property
    def native_value(self) -> float | int | None:
        if (meters := self.meters) is None or not self._in_km():
            return meters
        return round(meters / 1000, 1) if meters < WHOLE_KM_FROM_M else round(meters / 1000)

    @callback
    def _update_decimals(self) -> None:
        if self.registry_entry is None or self.unit_of_measurement != self.native_unit_of_measurement:
            return  # another unit chosen by the user or the unit system: Home Assistant works out the decimals
        options = dict(self.registry_entry.options.get("sensor", {}))
        if options.get("suggested_display_precision") != self.suggested_display_precision:
            options["suggested_display_precision"] = self.suggested_display_precision
            er.async_get(self.hass).async_update_entity_options(self.entity_id, "sensor", options)


class DistanceToPerson(DistanceMixin, ProximityMixin, DutchBusEntity):
    """Distance from the stop to the nearest followed person (rounded), also when nobody is inside the zone."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "distance_to_person")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_proximity_listener(self._update_decimals))

    @property
    def available(self) -> bool:
        return True

    @property
    def meters(self) -> int | None:
        return self.coordinator.nearest_m

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        entity_id = c.nearest_entity
        state = self.hass.states.get(entity_id) if entity_id else None
        return {
            "person": (state.name if state else entity_id),
            "distance_m": c.nearest_m,  # always in meters, for automations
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
        reason = self.coordinator.quiet()
        if reason in ("closed", "unknown") or self.coordinator.is_stale():
            return self.coordinator.quiet_text()
        if reason and not self.coordinator.data:
            return None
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
            "messages": c.messages(),
            "sources": c.tpc_codes,
            "line_filter": c.lines,
            "usual_lines": c.usual_lines(),  # from the timetable, also when nothing departs now
            "usual_lines_by_type": c.usual_lines_by_type(),
            "partial": bool(c.data and c.data["partial"]),
            "missing_codes": c.data.get("missing", []) if c.data else [],
            "failed_attempts": c.consecutive_failures,
            "last_error": c.last_error,
        }


class Schedule(DutchBusEntity, SensorEntity):
    """The timetable of a whole day: '05:53–00:41', attribute ``departures`` like that of ``Departures``.

    Planned times only, also of what has left. Written once a day and when there is a new timetable, not every minute.
    """

    _written: tuple[Any, ...] | None = None

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "schedule")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_tick_listener(self._write_when_changed))
        self._written = self._key()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._write_when_changed()

    def _key(self) -> tuple[Any, ...]:
        return *self.coordinator.schedule_key(), self.native_value

    @callback
    def _write_when_changed(self) -> None:
        if (key := self._key()) != self._written:
            self._written = key
            self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return True  # the timetable does not come from OVapi

    @property
    def native_value(self) -> str | None:
        items = (self.coordinator.day_schedule() or {"departures": []})["departures"]
        if items:
            return f"{items[0]['time']}–{items[-1]['time']}"
        if closed := self.coordinator.closed_text():
            return closed
        # the lines of the filter do not run, others do; otherwise nobody told why there is nothing
        runs = self.coordinator.day_schedule() is not None and not self.coordinator.nothing_runs()
        return self.coordinator.t("no_buses") if runs else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        schedule = self.coordinator.day_schedule() or {"date": None, "departures": []}
        items = schedule["departures"]
        return {
            "date": schedule["date"],
            "count": len(items),
            "first": items[0]["time"] if items else None,
            "last": items[-1]["time"] if items else None,
            "lines": sorted_lines({d["line"] for d in items}),
            "departures": items,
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
        view = self.coordinator.line_view(self._line)
        return self.coordinator.only_live(view) if state else view

    def _signature(self) -> tuple[Any, ...]:
        view = self.coordinator.line_view(self._line)
        return (*super()._signature(), len(view), view[0]["exp"] if view else None)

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
            "date": d["date"],
            "planned": d["planned"],
            "minutes_until": d["minutes_until"],
            "delay_min": d["delay_min"],
            "status": d["status"],
            "live": d["live"],
            "upcoming": [
                {
                    "time": x["time"],
                    "date": x["date"],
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
    def native_value(self) -> str | None:
        if self.coordinator.quiet():
            return self.coordinator.quiet_text()
        return next_departure_text(self.coordinator.state_view(), self.coordinator.t)

    @property
    def icon(self) -> str:
        return "mdi:map-marker-off" if self.coordinator.quiet() in ("refresh", "unknown") else "mdi:bus-stop"

    @property
    def entity_picture(self) -> str | None:
        """The marker on the map, a colour per status. What needs attention is shown whatever the option says."""
        status = self.coordinator.stop_status()
        if status in ("closed", "no_info") or self.coordinator.entry.options.get(CONF_MAP_LOGO, True):
            return f"{STATIC_URL}/stop_{status}.png?v={MARKERS}"
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        loc = self.coordinator.marker_location
        position = {"latitude": loc[0], "longitude": loc[1]} if loc else {}
        return {"status": self.coordinator.stop_status(), **position}


class FetchedCount(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    """Number of departures of OVapi that still come; 0 without data. The timetable is in RemainingToday."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False  # changes with every departure; enable it on the device

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "fetched_departures")

    @property
    def native_value(self) -> int:
        return len(self.coordinator.ovapi_view())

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


class RemainingToday(MinuteTickerMixin, DutchBusEntity, SensorEntity):
    """Number of departures that still come today, live or planned; counts down to 0."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False  # changes with every departure; enable it on the device

    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "departures_remaining_today")

    @property
    def available(self) -> bool:
        return True  # the timetable is there without OVapi

    @property
    def native_value(self) -> int | None:
        found = self.coordinator.remaining_today()
        return found["ovapi"] + found["timetable"] if found else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.coordinator.remaining_today() or {}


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


class StopDistance(DistanceMixin, _Metadata):
    def __init__(self, coordinator: StopCoordinator) -> None:
        super().__init__(coordinator, "distance_m")

    @property
    def meters(self) -> int | None:
        loc = self.coordinator.location
        if loc is None:
            return None
        return round(distance_m(loc[0], loc[1], self.hass.config.latitude, self.hass.config.longitude))

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_decimals()  # the position can become known with the first answer of OVapi
        super()._handle_coordinator_update()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"distance_m": self.meters}
