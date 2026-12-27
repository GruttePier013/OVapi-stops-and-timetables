"""Proximity: automatic "zone enter" per stop based on Home Assistant person entities.

No Home Assistant zones are created or changed. The integration compares the GPS position of
persons with the stop, starts a refresh visit when someone enters the radius and keeps track
of who is getting closer (used for "approach only" refreshing and the distance sensor).
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import (
    ATTR_FRIENDLY_NAME,
    EVENT_STATE_CHANGED,
    STATE_HOME,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.util import dt as dt_util

from .activity import activity_sensor, current_activity
from .const import (
    APPROACH_HOLD_MIN,
    APPROACH_MAX_ACCURACY_M,
    APPROACH_MIN_DELTA_M,
    CONF_FOLLOW,
    CONF_IGNORE_ACTIVITIES,
    CONF_PERSONS,
    DEFAULT_IGNORE_ACTIVITIES,
    JUMP_CONFIRM_M,
    JUMP_MAX_SPEED_MS,
    JUMP_MIN_M,
    ZONE_LEAVE_MARGIN_M,
)
from .coordinator import StopCoordinator
from .parser import distance_m

_LOGGER = logging.getLogger(__name__)


def _coordinates(state: State) -> tuple[float, float] | None:
    try:
        return float(state.attributes["latitude"]), float(state.attributes["longitude"])
    except (KeyError, TypeError, ValueError):
        return None


def _gps_accuracy(state: State) -> float | None:
    try:
        accuracy = float(state.attributes["gps_accuracy"])
    except (KeyError, TypeError, ValueError):
        return None
    return accuracy if accuracy >= 0 and math.isfinite(accuracy) else None


def _moved_less_than(old: Any, new: Any, meters: float) -> bool:
    try:
        return distance_m(
            float(old.attributes["latitude"]),
            float(old.attributes["longitude"]),
            float(new.attributes["latitude"]),
            float(new.attributes["longitude"]),
        ) < meters
    except (KeyError, TypeError, ValueError):
        return False


def coarse_distance(meters: int) -> int:
    """Round for the distance sensor so a moving person does not cause a state write per GPS fix."""
    if meters < 1000:
        return round(meters / 10) * 10
    if meters < 10_000:
        return round(meters / 100) * 100
    return round(meters / 1000) * 1000


def in_home_zone(hass: HomeAssistant, lat: float, lon: float) -> bool:
    """Is this position inside the Home Assistant home zone?"""
    home = hass.states.get("zone.home")
    attrs = home.attributes if home else {}
    try:
        return distance_m(
            lat,
            lon,
            float(attrs.get("latitude", hass.config.latitude)),
            float(attrs.get("longitude", hass.config.longitude)),
        ) <= float(attrs.get("radius", hass.config.radius))
    except (TypeError, ValueError):
        return False


class ProximityTracker:
    def __init__(
        self,
        hass: HomeAssistant,
        coordinators: dict[str, StopCoordinator],
        persons: list[str],
    ) -> None:
        self.hass = hass
        self.coordinators = coordinators
        self._activity_sensors: dict[str, str] = {}  # followed person/tracker -> activity sensor of the phone
        self.persons = set(persons)
        # reference (distance, GPS accuracy) per (stop, person) used to detect approaching;
        # only kept while the person is inside the approach zone of that stop with a usable GPS fix
        self._reference: dict[tuple[str, str], tuple[int, float]] = {}
        # last accepted GPS fix per person, and a suspicious jump waiting for confirmation: (lat, lon, accuracy, when)
        self._accepted: dict[str, tuple[float, float, float, datetime]] = {}
        self._suspect: dict[str, tuple[float, float, datetime]] = {}
        self.ignored_jumps = 0

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        for c in self.coordinators.values():
            self.evaluate(c, trigger=False)
        return self.hass.bus.async_listen(
            EVENT_STATE_CHANGED,
            self._handle_state_change,
            event_filter=self._is_followed_event,
        )

    @property
    def persons(self) -> set[str]:
        """The general choice: empty = all persons; explicit entries may also be device trackers."""
        return self._persons

    @persons.setter
    def persons(self, persons: set[str]) -> None:
        self._persons = persons
        # looked at for every state change in Home Assistant, so worked out once
        choices = [self.followed_by(c) for c in self.coordinators.values() if self.follows(c)]
        self._everyone = not all(choices)
        self._watched = set().union(*choices)

    def _ignored_activities(self) -> list[str]:
        """Someone doing one of these does not count as near a stop; empty = the activity plays no part.

        Read from the options when needed, so a change under Configure works right away. Used whenever the phone of
        a person reports it: the companion app has this sensor switched off until someone turns it on.
        """
        for coordinator in self.coordinators.values():
            options = coordinator.entry.options
            return list(options.get(CONF_IGNORE_ACTIVITIES, DEFAULT_IGNORE_ACTIVITIES))  # one entry for all stops
        return []

    @staticmethod
    def follows(coordinator: StopCoordinator) -> bool:
        """Does this stop follow persons at all? (opt-out per stop)"""
        return coordinator.stop.get(CONF_FOLLOW, True) is not False

    def followed_by(self, coordinator: StopCoordinator) -> set[str]:
        """Whom this stop follows: its own choice if it has one, otherwise the general one; empty = everyone."""
        own = coordinator.stop.get(CONF_PERSONS)
        return self.persons if own is None else set(own)

    @callback
    def _is_followed_event(self, data: EventStateChangedData) -> bool:
        entity_id = str(data["entity_id"])
        return (
            entity_id in self._watched
            or (self._everyone and entity_id.startswith("person."))
            or (entity_id.startswith("sensor.") and entity_id in self._activity_sensors.values())
        )

    def _ignores(self, entity: str) -> bool:
        """Is this person driving or cycling (or another chosen activity), so not someone waiting for a bus?"""
        if not (ignored := self._ignored_activities()):
            return False
        if (sensor := activity_sensor(self.hass, entity)) is None:
            self._activity_sensors.pop(entity, None)
            return False
        self._activity_sensors[entity] = sensor
        return current_activity(self.hass, sensor) in ignored

    @callback
    def _handle_state_change(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if (
            old is not None
            and new is not None
            and old.state == new.state
            and (event.data["entity_id"] in self._activity_sensors.values() or _moved_less_than(old, new, 5))
        ):
            return  # e.g. only battery, accuracy or the confidence of the activity changed
        for c in self.coordinators.values():
            self.evaluate(c, trigger=True)

    def _zone_position(self, state: State) -> tuple[float, float] | None:
        """Position of a person without GPS fix: the zone they are in (``home`` or the zone's name)."""
        if state.state == STATE_HOME:
            home = self.hass.states.get("zone.home")
            return (_coordinates(home) if home else None) or (self.hass.config.latitude, self.hass.config.longitude)
        wanted = state.state.casefold()
        for zone in self.hass.states.async_all("zone"):
            if str(zone.attributes.get(ATTR_FRIENDLY_NAME, "")).casefold() == wanted:
                return _coordinates(zone)
        return None

    def _positions(self, persons: set[str]) -> dict[str, tuple[float, float, float | None]]:
        """Where the followed persons/devices are: ``(latitude, longitude, gps_accuracy)``.

        - ``unavailable`` / ``unknown``: not present (an old position must not count as being nearby).
        - GPS coordinates are used when there are any, with their ``gps_accuracy`` (``None`` if missing).
        - ``home`` or the name of a zone without coordinates (for example presence by router or Bluetooth):
          the position of that zone, with accuracy ``None``. Such a position says where someone is,
          not how they move, so it never counts as approaching.
        """
        if persons:
            states = [st for entity_id in persons if (st := self.hass.states.get(entity_id)) is not None]
        else:
            states = self.hass.states.async_all("person")
        out: dict[str, tuple[float, float, float | None]] = {}
        for st in states:
            if st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                continue
            if (gps := _coordinates(st)) is not None:
                out[st.entity_id] = self._plausible(st.entity_id, gps, _gps_accuracy(st) or 0.0, st.last_updated)
            elif (zone := self._zone_position(st)) is not None:
                out[st.entity_id] = (zone[0], zone[1], None)
        return out

    def _plausible(
        self, entity: str, gps: tuple[float, float], accuracy: float, when: datetime
    ) -> tuple[float, float, float | None]:
        """The GPS fix to use: a sudden jump of more than JUMP_MIN_M at an impossible speed is a glitch.

        The previous fix keeps being used until a newer fix lands near the suspicious one (then the person
        really is there, for example after the phone was off) or the jump turns out to be plausible after all.
        """
        previous = self._accepted.get(entity)
        if previous is not None and (gps[0], gps[1]) != previous[:2]:
            jump = distance_m(previous[0], previous[1], gps[0], gps[1])
            seconds = max((when - previous[3]).total_seconds(), 1.0)
            if jump > JUMP_MIN_M and jump / seconds > JUMP_MAX_SPEED_MS:
                suspect = self._suspect.get(entity)
                confirmed = (
                    suspect is not None
                    and when > suspect[2]
                    and distance_m(suspect[0], suspect[1], gps[0], gps[1]) <= JUMP_CONFIRM_M
                )
                if not confirmed:
                    if suspect is None or (suspect[0], suspect[1]) != gps:
                        self.ignored_jumps += 1
                        _LOGGER.debug("Ignoring a GPS jump of %d m (needs a second fix)", jump)
                    if suspect is None or when > suspect[2]:
                        self._suspect[entity] = (gps[0], gps[1], when)
                    return previous[0], previous[1], previous[2]
        self._suspect.pop(entity, None)
        self._accepted[entity] = (gps[0], gps[1], accuracy, when)
        return gps[0], gps[1], accuracy

    @callback
    def _update_approach(self, coordinator: StopCoordinator, fixes: dict[str, tuple[int, float | None]]) -> None:
        """Mark persons inside the approach zone whose distance shrank noticeably as approaching (for a limited time).

        The approach zone is an invisible circle around the stop: the zone radius, but at least
        ``APPROACH_ZONE_MIN_M`` so a small radius still leaves room to see someone get closer. Nobody
        outside it counts: someone kilometers away who drives towards the stop never makes it refresh.
        The distance must shrink by more than the GPS uncertainty of both fixes, so a phone that is
        lying still and jitters a few tens of meters is not seen as approaching.
        """
        now = dt_util.utcnow()
        zone = coordinator.approach_zone_m
        usable = {
            entity: (distance, accuracy)
            for entity, (distance, accuracy) in fixes.items()
            if accuracy is not None and distance <= zone
        }
        for key in [k for k in self._reference if k[0] == coordinator.key and k[1] not in usable]:
            del self._reference[key]  # gone, no GPS any more, or outside the approach zone
        for entity in [e for e in coordinator.approach_until if e not in usable]:
            del coordinator.approach_until[entity]
        coordinator.approach_pending.intersection_update(usable)
        for entity, (distance, accuracy) in usable.items():
            if accuracy is None or accuracy > APPROACH_MAX_ACCURACY_M:
                continue  # a fix too rough to tell movement from noise: keep the previous reference
            key = (coordinator.key, entity)
            reference = self._reference.get(key)
            if reference is None:
                self._reference[key] = (distance, accuracy)  # first fix inside the approach zone: the baseline
                continue
            ref_distance, ref_accuracy = reference
            threshold = max(APPROACH_MIN_DELTA_M, math.hypot(ref_accuracy, accuracy))
            if distance <= ref_distance - threshold:
                coordinator.approach_until[entity] = now + timedelta(minutes=APPROACH_HOLD_MIN)
                coordinator.approach_pending.add(entity)
                self._reference[key] = (distance, accuracy)
            elif distance >= ref_distance + threshold:
                self._reference[key] = (distance, accuracy)

    @staticmethod
    def _inside(coordinator: StopCoordinator, entity: str, distance: int, accuracy: float | None) -> bool:
        """Inside the zone radius, with hysteresis and without letting rough fixes start a visit.

        - Someone already inside only leaves beyond ``radius + max(ZONE_LEAVE_MARGIN_M, accuracy)``
          (the accuracy capped at the radius), so a phone at the edge does not flap in and out.
        - Someone outside enters at ``radius``, but not on a fix whose uncertainty is larger than both the
          radius and ``APPROACH_MAX_ACCURACY_M`` (a cell-tower fix that happens to land near the stop).
          A zone position (``accuracy`` None: presence by router/Bluetooth) enters as before.
        """
        radius = coordinator.proximity_radius
        if entity in coordinator.nearby:
            margin = max(ZONE_LEAVE_MARGIN_M, min(accuracy or 0.0, radius))
            return distance <= radius + margin
        if accuracy is not None and accuracy > max(radius, APPROACH_MAX_ACCURACY_M):
            return False
        return distance <= radius

    @callback
    def evaluate(self, coordinator: StopCoordinator, trigger: bool) -> None:
        loc = coordinator.location
        if loc is None or not self.follows(coordinator):
            coordinator.set_proximity({}, None)
            return
        fixes = {
            entity: (round(distance_m(loc[0], loc[1], lat, lon)), accuracy)
            for entity, (lat, lon, accuracy) in self._positions(self.followed_by(coordinator)).items()
        }
        # Someone driving or cycling past does not count as near the stop: getting off or parking makes them arrive.
        # The distance sensor still shows the nearest person, whatever they are doing.
        present = {e: fix for e, fix in fixes.items() if not self._ignores(e)}
        coordinator.zone_positioned = {e for e, (_d, acc) in fixes.items() if acc is None}
        self._update_approach(coordinator, present)
        nearby = {e: d for e, (d, acc) in present.items() if self._inside(coordinator, e, d, acc)}
        nearest_entity = min(fixes, key=lambda e: fixes[e][0]) if fixes else None
        nearest = coarse_distance(fixes[nearest_entity][0]) if nearest_entity else None
        coordinator.set_proximity(nearby, nearest, trigger=trigger, nearest_entity=nearest_entity)
