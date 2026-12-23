"""Per-halte coordinator."""
from __future__ import annotations

import hashlib
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import DutchBusApi, OvapiBlocked
from .const import (
    APPROACH_ZONE_MIN_M,
    AUTO_MIN_GAP,
    CONF_DELAY_EVENT_MIN,
    CONF_LIVE_ONLY,
    CONF_MAX_ERRORS,
    CONF_STALE_HOURS,
    CONF_WORKDAY_ENTITY,
    CONF_ZONE_COOLDOWN,
    DAY_END_HOUR,
    DAY_START_HOUR,
    DEAD_STOP_DAYS,
    DEFAULT_DELAY_EVENT_MIN,
    DEFAULT_PROXIMITY_RADIUS,
    DEFAULT_STALE_HOURS,
    DEFAULT_ZONE_COOLDOWN,
    DEPARTURE_REFRESH_LEAD_S,
    DOMAIN,
    GRACE_SECONDS,
    MANUAL_MIN_GAP,
    MIN_APPROACH_REFRESH_GAP,
    MODES,
    PAUSE_RETRY_HOURS,
    SCHEDULE_SPREAD_S,
    STOP_BACKOFF_BASE,
    STOP_BACKOFF_MAX,
    TRIG_AUTO,
    TRIG_DEPARTURE,
    TRIG_EMPTY,
    TRIG_MANUAL,
    TRIG_RETRY,
    TRIG_SCHEDULE,
    TRIG_ZONE_APPROACH,
    TRIG_ZONE_ARRIVAL,
    TRIG_ZONE_ENTER,
    TRIG_ZONE_INTERVAL,
    TRIGGER_HISTORY,
    WALK_SPEED_MS,
)
from .defaults import get_protection
from .health import StopHealth, TriggerLog, public_id
from .parser import (
    STATUS_CANCEL,
    build_view,
    cancelled_view,
    count_passes,
    dedupe_departures,
    describe_tpc,
    journey_states,
    parse_messages,
    parse_passes,
    sorted_lines,
    timetable_departures,
)
from .privacy import error_details, error_text
from .schedules import (
    DEFAULT_SCHEDULE,
    DEFAULT_ZONE_INTERVAL,
    DEFAULT_ZONE_STOP_AFTER,
    SCHEDULES,
    WORKDAY_EXTRA_SCHEDULES,
    WORKDAY_SCHEDULES,
    ZONE_INTERVALS,
    ZONE_STOP_AFTER,
)
from .stops import get_stops, stop_key
from .texts import Texts
from .timetable import SAME_MINUTES, service_day
from .travel_days import async_is_travel_day

_LOGGER = logging.getLogger(__name__)

SCHEDULE_FIELDS = (
    "exp", "time", "planned", "date", "line", "destination", "status", "live", "delay_min", "tpc", "transport_type", "summary"
)
MAX_MESSAGES = 5  # shown with the departures


@dataclass
class DutchBusData:
    api: DutchBusApi
    coordinators: dict[str, StopCoordinator]
    tracker: Any = None  # ProximityTracker
    options: dict[str, Any] = field(default_factory=dict)  # options the entry was set up with (live changes)
    groups: dict[str, str] = field(default_factory=dict)  # the province (subentry id) per stop key


type DutchBusConfigEntry = ConfigEntry[DutchBusData]


KEEP_MARKER_S = 24 * 3600  # an empty answer does not change the marker of a stop that had departures this recently
YEAR_AFTER_DAYS = 330  # show the year of a date this far away

def issue_id(key: str) -> str:
    return f"stop_paused_{public_id(key)}"


def dead_issue_id(key: str) -> str:
    return f"stop_no_departures_{public_id(key)}"


class StopCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches the passes of one or more TPC codes (like a combined station sensor)."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: DutchBusConfigEntry,
        api: DutchBusApi,
        stop: dict[str, Any],
        texts: Texts | None = None,
        health: StopHealth | None = None,
        trigger_log: TriggerLog | None = None,
    ) -> None:
        self.t = texts or Texts()
        self.health = health
        self.entry = entry
        self.api = api
        self.stop = stop
        self.key = stop_key(stop)
        self.tpc_codes: list[str] = stop["tpc_codes"]
        self.lines: list[str] = stop["lines"]
        self.schedule = DEFAULT_SCHEDULE
        self._unsub_schedule: list[CALLBACK_TYPE] = []
        self._unsub_spread: CALLBACK_TYPE | None = None  # a scheduled refresh waiting for its spread offset
        self._live_location: tuple[float, float] | None = None
        # proximity (set by the tracker and the entities)
        self.proximity_radius: int = DEFAULT_PROXIMITY_RADIUS
        self.refresh_on_approach: bool = True  # master switch 'Refresh when in zone'
        self.approach_only: bool = True
        self.zone_interval_min: float | None = ZONE_INTERVALS[DEFAULT_ZONE_INTERVAL]  # None = on entry only
        self.zone_stop_after_min: int | None = ZONE_STOP_AFTER[DEFAULT_ZONE_STOP_AFTER]  # None = unlimited
        self.zone_cooldown_min: int = int(entry.options.get(CONF_ZONE_COOLDOWN, DEFAULT_ZONE_COOLDOWN))
        self.destinations: list[str] = [str(d).casefold() for d in stop.get("destinations", [])]
        self.nearby: dict[str, int] = {}  # person entity -> distance in m (inside the radius)
        self.nearest_m: int | None = None
        self.nearest_entity: str | None = None
        # followed persons whose position is only a zone (presence by router/Bluetooth or zone-only tracking):
        # they can enter the zone, but approaching cannot be measured for them
        self.zone_positioned: set[str] = set()
        # person -> until when they count as approaching; only persons inside the approach zone (tracker)
        self.approach_until: dict[str, datetime] = {}
        # persons inside the approach zone who got closer since the last interval refresh
        self.approach_pending: set[str] = set()
        self.refresh_when_empty = False  # switch per stop; off by default for new stops
        self.walking_time_min = 0  # walking time from home (number entity); 0 = not walked to from home
        # refresh triggers (newest first) and the trigger of the last refresh that brought data
        self.trigger_log = trigger_log
        self.triggers: deque[dict[str, str]] = deque(
            trigger_log.get(self.key) if trigger_log else [], maxlen=TRIGGER_HISTORY
        )  # restored after a restart
        self.last_fetch_trigger: str | None = next(
            (t["trigger"] for t in self.triggers if t.get("result") in ("ok", "part")), None
        )
        self._trigger_listeners: set[CALLBACK_TYPE] = set()
        self._refreshing = False
        # visit bookkeeping
        self._visit_start: datetime | None = None
        self._left_at: dict[str, datetime] = {}  # person -> when they left the zone during this visit
        self._window_expired = False
        self._unsub_zone: CALLBACK_TYPE | None = None
        self._unsub_window: CALLBACK_TYPE | None = None
        self._unsub_cooldown: CALLBACK_TYPE | None = None
        self._unsub_departure: CALLBACK_TYPE | None = None
        self._departure_done = False  # the departure-aware refresh of this visit already happened
        self.departure_refresh_at: datetime | None = None
        # error protection
        self.max_errors: int = get_protection(entry.options)[CONF_MAX_ERRORS]
        self.consecutive_failures = 0
        self.last_error: str | None = None
        self.paused = False
        self._unsub_retry: CALLBACK_TYPE | None = None  # the times at which a paused stop tries again
        self._unsub_retry_later: CALLBACK_TYPE | None = None
        self._backoff_until = 0.0  # monotonic; automatic refreshes wait until then
        self._auto = False
        self._tick_listeners: set[CALLBACK_TYPE] = set()
        self._proximity_listeners: set[CALLBACK_TYPE] = set()
        self._event_listeners: set[Callable[[str, dict[str, Any]], None]] = set()
        self._journeys: dict[tuple[str, str], dict[str, Any]] | None = None  # None: nothing seen yet (no events)
        self._unsub_tick: CALLBACK_TYPE | None = None
        self.last_fetch_monotonic: float = -1e9
        self._view_cache: tuple[int, dict[str, Any], list[dict[str, Any]]] | None = None
        self._timetable_cache: dict[str | None, list[dict[str, Any]]] = {}  # per line; None = the whole stop
        self._timetable_for: tuple[int, int] | None = None  # what the cache was made for: minute, version
        self._timetable_data: dict[str, Any] | None = None  # and the OVapi data
        self._day_schedule: dict[str, Any] | None = None  # the timetable of the whole day
        self._day_schedule_for: tuple[Any, ...] | None = None
        self._had_departures = False
        self._seen_at: float | None = None  # monotonic: when there was last something to show
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {self.log_name}",
            update_interval=None,  # refreshing is driven by the schedule (select entity), zone and button
        )
        ir.async_delete_issue(hass, DOMAIN, issue_id(self.key))  # fresh state after a reload
        for old in ("stop_paused", "stop_no_departures"):  # up to 1.2.1 the code of the stop was in these ids
            ir.async_delete_issue(hass, DOMAIN, f"{old}_{self.key}")

    @callback
    def apply_options(self, options: dict[str, Any]) -> None:
        """Settings from Configure that apply without a reload (the rest is read when it is used)."""
        self.zone_cooldown_min = int(options.get(CONF_ZONE_COOLDOWN, DEFAULT_ZONE_COOLDOWN))
        self.max_errors = get_protection(options)[CONF_MAX_ERRORS]
        self._view_cache = None
        self.async_update_listeners()  # live only, stale hours, map logo: show the new state now

    # ---- refresh entry points
    async def async_auto_refresh(self, trigger: str = TRIG_AUTO) -> str:
        """Automatic refresh (schedule, zone): honours pause, backoff, the API circuit breaker and rate limit."""
        now = time.monotonic()
        skip = (
            "paus"
            if self.paused
            else "rate"
            if self.api.rate_limited
            else "blk"
            if self.api.blocked
            else "boff"
            if now < self._backoff_until
            else "gap"
            if now - self.last_fetch_monotonic < AUTO_MIN_GAP
            else None
        )
        if skip:
            self._record_trigger(trigger, skip)
            return skip
        self._auto = True
        return await self._async_run_refresh(trigger)

    async def async_manual_refresh(self, trigger: str = TRIG_MANUAL) -> str:
        """Manual refresh (button, action): bypasses pause, backoff and pacing; success resumes a paused stop.

        It does not bypass an OVapi rate limit (HTTP 429): until its ``Retry-After`` has passed nothing is sent.

        A short minimum gap protects OVapi (and the stop) against automations that call this in a loop,
        for example one triggered by the state change that a refresh itself causes.
        """
        if self.api.rate_limited:  # nothing is sent until OVapi's Retry-After has passed
            self._record_trigger(trigger, "rate")
            return "rate"
        if time.monotonic() - self.last_fetch_monotonic < MANUAL_MIN_GAP:
            self._record_trigger(trigger, "gap")
            return "gap"
        self._auto = False
        return await self._async_run_refresh(trigger)

    async def _async_run_refresh(self, trigger: str) -> str:
        """One refresh at a time per stop; the outcome is recorded with its trigger and returned."""
        if self._refreshing:
            self._record_trigger(trigger, "busy")
            return "busy"
        self._refreshing = True
        try:
            await self.async_refresh()
        finally:
            self._refreshing = False
        if not self.last_update_success:
            result = "fail"
        else:
            result = "part" if self.data and self.data.get("partial") else "ok"
            self.last_fetch_trigger = trigger
        self._schedule_departure_refresh()  # new departure times: plan again (before the sensors are written)
        self._record_trigger(trigger, result)
        return result

    def _start_auto_refresh(self, trigger: str) -> None:
        """Run an automatic refresh in the background; it is cancelled when the entry unloads."""
        self.entry.async_create_background_task(
            self.hass, self.async_auto_refresh(trigger), f"{DOMAIN} automatic refresh {self.log_name}"
        )

    # ---- trigger bookkeeping: why did (or didn't) this stop refresh?
    @callback
    def _record_trigger(self, trigger: str, result: str) -> None:
        self.triggers.appendleft(
            {"at": dt_util.now().replace(microsecond=0).isoformat(), "trigger": trigger, "result": result}
        )
        _LOGGER.debug("%s: refresh trigger %s -> %s", self.log_name, trigger, result)
        if self.trigger_log is not None:
            self.trigger_log.set(self.key, list(self.triggers))
        for cb in list(self._trigger_listeners):
            cb()

    def recent_triggers(self, count: int = 10) -> list[str]:
        """Compact form for an attribute, newest first: ``["14:05:12 ZENT ok", "14:00:00 SCHD gap"]``."""
        return [f"{t['at'][11:19]} {t['trigger']} {t['result']}" for t in list(self.triggers)[:count]]

    @callback
    def async_add_trigger_listener(self, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Called after every recorded trigger (also skipped ones); the 'Updated' sensor listens."""
        self._trigger_listeners.add(cb)
        return lambda: self._trigger_listeners.discard(cb)

    # ---- refreshing in the zone: one 'visit' with a window
    #  - first person inside: refresh once (real entries only, at least MIN_APPROACH_REFRESH_GAP after the previous one)
    #    and then every X minutes
    #  - after 'stop after' minutes refreshing stops, even if you are still there
    #  - a new visit only starts once the zone was empty for the cooldown time
    #  - another person who arrives during a visit (or its cooldown) refreshes too and restarts the window,
    #    unless that same person left the zone less than the cooldown time ago (GPS flapping at the edge)
    #  - with 'approach only' the interval refreshes only happen while someone is getting closer
    def _cancel(self, *names: str) -> None:
        for name in names:
            unsub = getattr(self, name)
            if unsub:
                setattr(self, name, None)
                unsub()

    @property
    def approach_zone_m(self) -> int:
        """Invisible zone in which approaching is measured: the radius, but at least APPROACH_ZONE_MIN_M."""
        return max(self.proximity_radius, APPROACH_ZONE_MIN_M)

    @property
    def approaching(self) -> bool:
        """True while a person inside the approach zone recently got closer to the stop."""
        now = dt_util.utcnow()
        return any(until > now for until in self.approach_until.values())

    @callback
    def _start_window(self) -> None:
        self._cancel("_unsub_window")
        self._window_expired = False
        if self.zone_stop_after_min is None or self._visit_start is None:
            return
        remaining = self.zone_stop_after_min * 60 - (dt_util.utcnow() - self._visit_start).total_seconds()
        if remaining <= 0:
            self._window_expired = True
            return
        self._unsub_window = async_call_later(self.hass, remaining, self._window_end)

    @callback
    def _window_end(self, _now: datetime) -> None:
        self._unsub_window = None
        self._window_expired = True
        self._cancel("_unsub_zone", "_unsub_departure")
        self.departure_refresh_at = None

    @callback
    def _start_interval(self) -> None:
        self._cancel("_unsub_zone")
        if self._visit_start is None or self._window_expired or not self.zone_interval_min:
            return
        self._unsub_zone = async_track_time_interval(
            self.hass, self._async_zone_tick, timedelta(minutes=self.zone_interval_min)
        )

    async def _async_zone_tick(self, _now: datetime) -> None:
        if not (self.refresh_on_approach and self.nearby and not self._window_expired):
            return
        if not self.approach_only:
            await self.async_auto_refresh(TRIG_ZONE_INTERVAL)
            return
        # someone got closer since the previous tick and is still inside the approach zone
        # (the tracker removes persons from approach_pending as soon as they leave it)
        if not self.approach_pending:
            return
        self.approach_pending.clear()
        await self.async_auto_refresh(TRIG_ZONE_APPROACH)

    @callback
    def _visit_enter(self, trigger: bool, arrived: list[str]) -> None:
        """Persons in ``arrived`` entered the zone radius (the zone may already have others in it)."""
        self._cancel("_unsub_cooldown")
        now = dt_util.utcnow()
        cooldown = timedelta(minutes=self.zone_cooldown_min)
        new = [e for e in arrived if (left := self._left_at.pop(e, None)) is None or now - left >= cooldown]
        if self._visit_start is None:
            reason = TRIG_ZONE_ENTER
        elif new:
            reason = TRIG_ZONE_ARRIVAL  # someone else arrives during the visit: refresh for them as well
        else:
            return  # the same person(s) back within the cooldown time: same visit, nothing new
        self._visit_start = now
        self.approach_pending.clear()  # the entry refresh covers the approach so far
        self._departure_done = False  # every arrival gets its own departure-aware refresh
        self._start_window()
        self._start_interval()
        self._schedule_departure_refresh()  # planned again once the entry refresh brings new times
        if trigger:
            if time.monotonic() - self.last_fetch_monotonic >= MIN_APPROACH_REFRESH_GAP:
                self._start_auto_refresh(reason)
            else:
                self._record_trigger(reason, "gap")

    # ---- departure-aware refresh: once per visit, just before you would have to walk to the next departure
    @callback
    def _schedule_departure_refresh(self) -> None:
        """Plan one refresh at (next reachable departure - walking time - lead) while someone is in the zone.

        Not with 'On entry (once)' as zone frequency, not after the visit window, and only once per visit (a new
        person arriving gets a new one). The time follows the nearest person in the zone and the latest data.
        """
        self._cancel("_unsub_departure")
        self.departure_refresh_at = None
        if (
            self._visit_start is None
            or self._window_expired
            or self._departure_done
            or not self.refresh_on_approach
            or self.zone_interval_min is None
            or not self.nearby
            or not self.data
        ):
            return
        walk = timedelta(seconds=min(self.nearby.values()) / WALK_SPEED_MS + DEPARTURE_REFRESH_LEAD_S)
        now = dt_util.utcnow()
        earliest = now + timedelta(seconds=AUTO_MIN_GAP)
        at = next(
            (t for d in self.only_live(self.ovapi_view()) if (t := dt_util.utc_from_timestamp(d["exp"]) - walk) >= earliest),
            None,
        )
        if at is None:
            return
        if self.zone_stop_after_min is not None and at > self._visit_start + timedelta(
            minutes=self.zone_stop_after_min
        ):
            return  # after the visit window: no refresh
        self.departure_refresh_at = at
        self._unsub_departure = async_track_point_in_utc_time(self.hass, self._async_departure_refresh, at)

    async def _async_departure_refresh(self, _now: datetime) -> None:
        self._unsub_departure = None
        self.departure_refresh_at = None
        if self._visit_start is None or not self.nearby or self._window_expired:
            return
        self._departure_done = True
        await self.async_auto_refresh(TRIG_DEPARTURE)

    @callback
    def _visit_leave(self) -> None:
        self._cancel("_unsub_cooldown", "_unsub_departure")
        self.departure_refresh_at = None
        if self.zone_cooldown_min <= 0:
            self._visit_end()
            return
        self._unsub_cooldown = async_call_later(self.hass, self.zone_cooldown_min * 60, self._visit_end)

    @callback
    def _visit_end(self, _now: datetime | None = None) -> None:
        self._cancel("_unsub_zone", "_unsub_window", "_unsub_cooldown", "_unsub_departure")
        self.departure_refresh_at = None
        self._departure_done = False
        self._visit_start = None
        self._left_at.clear()
        self.approach_pending.clear()
        self._window_expired = False

    @callback
    def apply_zone_settings(self) -> None:
        """After a change of the switch or selects: set up the timers again."""
        if not self.refresh_on_approach:
            self._visit_end()
            return
        if self._visit_start is None:
            if self.nearby:
                self._visit_enter(trigger=False, arrived=list(self.nearby))
            return
        self._start_window()
        self._start_interval()
        self._schedule_departure_refresh()

    @callback
    def async_add_tick_listener(self, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """One minute timer per stop (instead of one per entity): ``cb`` is called every whole minute."""
        self._tick_listeners.add(cb)
        if self._unsub_tick is None:
            self._unsub_tick = async_track_time_change(self.hass, self._handle_tick, second=0)

        @callback
        def remove() -> None:
            self._tick_listeners.discard(cb)
            if not self._tick_listeners and self._unsub_tick is not None:
                self._unsub_tick()
                self._unsub_tick = None

        return remove

    @callback
    def async_add_proximity_listener(self, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Called when the persons near the stop change; only the proximity entities listen to this."""
        self._proximity_listeners.add(cb)
        return lambda: self._proximity_listeners.discard(cb)

    @callback
    def _handle_tick(self, now: datetime) -> None:
        self._prune_departed(now)
        self._refresh_when_empty(now)
        for cb in list(self._tick_listeners):
            try:
                cb()
            except Exception as err:  # noqa: BLE001 - one failing entity must not stop the others
                _LOGGER.error("Updating an entity of %s failed: %s", self.log_name, error_details(err))

    def _prune_departed(self, now: datetime) -> None:
        """Drop departures that left (beyond the grace period) so they are not filtered again every minute."""
        if not self.data:
            return
        cutoff = now.timestamp() - GRACE_SECONDS
        kept = [d for d in self.data["departures"] if d["expected"].timestamp() > cutoff]
        if len(kept) != len(self.data["departures"]):
            self.data = {**self.data, "departures": kept}
            self._view_cache = None

    def _refresh_when_empty(self, now: datetime) -> None:
        """When the last bus is gone, refresh once (daytime only).

        Only when the stop's switch 'Refresh when departures are empty' is on (off by default for new stops),
        or during a zone visit (someone near the stop, within the visit window). Otherwise the refresh schedule
        the user chose is the limit: 'daily' means once a day and 'never' means never, even when the board
        runs empty.
        """
        if not self.data:
            return
        if self.ovapi_view():
            self._had_departures = True
        elif self._had_departures:
            self._had_departures = False  # once per transition, so an empty answer cannot cause a loop
            visiting = self._visit_start is not None and not self._window_expired
            in_use = self.refresh_when_empty or visiting
            if in_use and DAY_START_HOUR <= dt_util.as_local(now).hour < DAY_END_HOUR:
                self._start_auto_refresh(TRIG_EMPTY)

    # ---- refresh schedule (set by the select entity)
    def set_schedule(self, key: str) -> None:
        """Replace the times at which an automatic refresh happens."""
        self._cancel_schedule()
        self.schedule = key if key in SCHEDULES else DEFAULT_SCHEDULE
        for hours, minutes in SCHEDULES[self.schedule] or []:
            self._unsub_schedule.append(
                async_track_time_change(self.hass, self._async_schedule_due, hour=hours, minute=minutes, second=0)
            )

    @property
    def schedule_spread_s(self) -> int:
        """Fixed offset of this installation's scheduled refreshes (0..SCHEDULE_SPREAD_S seconds)."""
        digest = hashlib.sha256(self.entry.entry_id.encode()).digest()
        return int.from_bytes(digest[:4], "big") % (SCHEDULE_SPREAD_S + 1)

    async def _async_schedule_due(self, now: datetime) -> None:
        spread = self.schedule_spread_s
        if not spread:
            await self._async_scheduled_refresh(now)
            return
        self._cancel("_unsub_spread")
        self._unsub_spread = async_call_later(self.hass, spread, self._async_spread_done)

    async def _async_spread_done(self, now: datetime) -> None:
        self._unsub_spread = None
        await self._async_scheduled_refresh(now)

    def _cancel_schedule(self) -> None:
        for unsub in self._unsub_schedule:
            unsub()
        self._unsub_schedule = []
        self._cancel("_unsub_spread")

    async def _async_scheduled_refresh(self, now: datetime) -> None:
        rush_only = self.schedule in WORKDAY_SCHEDULES or (
            self.schedule in WORKDAY_EXTRA_SCHEDULES and now.minute != 0
        )
        if rush_only and not await async_is_travel_day(self.hass, self.entry.options.get(CONF_WORKDAY_ENTITY)):
            self._record_trigger(TRIG_SCHEDULE, "wday")  # a rush-hour schedule on a day without travelling
            return
        await self.async_auto_refresh(TRIG_SCHEDULE)

    async def async_shutdown(self) -> None:
        self._cancel_schedule()
        self._cancel("_unsub_retry", "_unsub_retry_later")
        self._visit_end()
        if self._unsub_tick is not None:
            self._unsub_tick()
            self._unsub_tick = None
        self._tick_listeners.clear()
        self._proximity_listeners.clear()
        self._trigger_listeners.clear()
        self._event_listeners.clear()
        await super().async_shutdown()

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self._fetch()
        except OvapiBlocked as err:  # API paused between the check and the call: not the stop's fault
            self.last_error = str(err)
            raise UpdateFailed(str(err)) from err
        except UpdateFailed as err:
            self._register_error(str(err))
            raise
        except Exception as err:  # noqa: BLE001 - e.g. an unexpected OVapi answer: count it like any other error
            _LOGGER.debug("Unexpected error while fetching %s: %s", self.log_name, error_details(err))
            self._register_error(f"{type(err).__name__}: {error_text(err)}")
            raise UpdateFailed(f"Unexpected error: {error_text(err)}") from err
        self._register_success()
        self.api.usual.async_compare(self.quay_codes, data["departures"])
        self.api.usual.async_check()
        self._detect_events(data)
        self._track_health(data)
        return data

    # ---- events (cancelled / delayed / live) for automations
    @callback
    def async_add_event_listener(self, cb: Callable[[str, dict[str, Any]], None]) -> CALLBACK_TYPE:
        """The event entity listens here; events are only emitted when a refresh shows a change."""
        self._event_listeners.add(cb)
        return lambda: self._event_listeners.discard(cb)

    def _detect_events(self, data: dict[str, Any]) -> None:
        """Compare the journeys with the previous refresh. The first refresh and new journeys only set the baseline."""
        threshold = int(self.entry.options.get(CONF_DELAY_EVENT_MIN, DEFAULT_DELAY_EVENT_MIN))
        current = journey_states(data["departures"], dt_util.now(), self.lines, self.destinations, GRACE_SECONDS)
        previous = self._journeys
        tracked: dict[tuple[str, str], dict[str, Any]] = {}
        events: list[tuple[str, dict[str, Any]]] = []
        for ident, cur in current.items():
            prev = previous.get(ident) if previous is not None else None
            baseline = prev["baseline"] if prev else cur["delay_min"]
            if prev is not None and not cur["cancelled"]:
                if cur["live"] and not prev["live"]:
                    events.append(("live", cur))
                if cur["delay_min"] - baseline >= threshold:
                    events.append(("delayed", cur))
                    baseline = cur["delay_min"]
                elif baseline - cur["delay_min"] >= threshold:
                    baseline = cur["delay_min"]  # caught up: a new delay fires again
            elif prev is not None and not prev["cancelled"]:
                events.append(("cancelled", cur))
            tracked[ident] = {"cancelled": cur["cancelled"], "live": cur["live"], "baseline": baseline}
        self._journeys = tracked  # journeys that are gone are dropped here, so this never grows
        for event_type, cur in events:
            attrs = {
                k: cur[k]
                for k in (
                    "line", "destination", "planned", "time", "delay_min", "minutes_until", "status",
                    "journey_id", "transport_type", "reason", "advice", "tpc",
                )
            }
            attrs["stop"] = self.stop["name"]
            for cb in list(self._event_listeners):
                try:
                    cb(event_type, attrs)
                except Exception as err:  # noqa: BLE001 - a failing listener must not break the refresh
                    _LOGGER.error("Handling a departure event of %s failed: %s", self.log_name, error_details(err))

    # ---- a stop that returns nothing at all, for days
    def _track_health(self, data: dict[str, Any]) -> None:
        """Repair issue when OVapi has returned no departure at all (daytime refreshes) for DEAD_STOP_DAYS days."""
        if self.health is None or data["partial"]:
            return
        if data["fetched_count"] > 0:
            self.health.set_empty_since(self.key, None)
            ir.async_delete_issue(self.hass, DOMAIN, dead_issue_id(self.key))
            return
        now = dt_util.utcnow()
        if DAY_START_HOUR <= dt_util.as_local(now).hour < DAY_END_HOUR:  # empty at night is normal
            self.health.set_empty_since(self.key, now)
        since = self.health.empty_since(self.key)
        if since is not None and now - since >= timedelta(days=DEAD_STOP_DAYS):
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                dead_issue_id(self.key),
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="stop_no_departures",
                translation_placeholders={"name": self.stop["name"], "days": str(DEAD_STOP_DAYS)},
            )

    @property
    def log_name(self) -> str:
        """How the log and the diagnostics call this stop: 'stop 2', its place in the list, not its name or code."""
        keys = [stop_key(s) for s in get_stops(self.entry)]
        return f"stop {keys.index(self.key) + 1}" if self.key in keys else "stop"

    # ---- error protection
    def _register_error(self, message: str) -> None:
        self.consecutive_failures += 1
        self.last_error = message
        backoff = min(STOP_BACKOFF_BASE * 2 ** (self.consecutive_failures - 1), STOP_BACKOFF_MAX)
        self._backoff_until = time.monotonic() + backoff
        if self.consecutive_failures >= self.max_errors and not self.paused:
            self.paused = True
            self._unsub_retry = async_track_time_change(
                self.hass, self._async_retry_due, hour=PAUSE_RETRY_HOURS, minute=0, second=0
            )
            _LOGGER.warning(
                "Paused %s after %d consecutive errors; it tries again at 6, 12 or 18 h, or press Refresh",
                self.log_name,
                self.consecutive_failures,
            )
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id(self.key),
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="stop_paused",
                translation_placeholders={"name": self.stop["name"], "errors": str(self.consecutive_failures)},
            )
        # the base class only notifies listeners on a state change; the error counters changed too
        self.async_update_listeners()

    def _register_success(self) -> None:
        self.consecutive_failures = 0
        self.last_error = None
        self._backoff_until = 0.0
        if self.paused:
            self.paused = False
            self._cancel("_unsub_retry", "_unsub_retry_later")
            ir.async_delete_issue(self.hass, DOMAIN, issue_id(self.key))
            _LOGGER.info("Working again: %s", self.log_name)

    @property
    def retry_at(self) -> datetime | None:
        """When a paused stop tries again; the refresh itself is a few seconds later (see ``schedule_spread_s``)."""
        if not self.paused:
            return None
        now = dt_util.now()
        today = [now.replace(hour=hour, minute=0, second=0, microsecond=0) for hour in PAUSE_RETRY_HOURS]
        return next((at for at in today if at > now), today[0] + timedelta(days=1))

    async def _async_retry_due(self, _now: datetime) -> None:
        self._cancel("_unsub_retry_later")
        self._unsub_retry_later = async_call_later(self.hass, self.schedule_spread_s, self._async_retry_paused)

    async def _async_retry_paused(self, _now: datetime | None = None) -> None:
        """One attempt; success resumes the stop, otherwise it waits for the next of the fixed times."""
        self._unsub_retry_later = None
        if not self.paused:
            return
        if (wait := self.api.blocked_for) > 0:  # nothing can be sent now: directly after that, not hours later
            self._unsub_retry_later = async_call_later(self.hass, wait + 1, self._async_retry_paused)
            return
        self._auto = True
        await self._async_run_refresh(TRIG_RETRY)

    async def _fetch(self) -> dict[str, Any]:
        self.last_fetch_monotonic = time.monotonic()
        results = await self.api.async_fetch_group(self.tpc_codes, auto=self._auto)
        departures: list[dict[str, Any]] = []
        raw_passes = 0
        messages: list[str] = []
        coords: list[tuple[float, float]] = []
        errors: list[str] = []
        missing: list[str] = []
        for code, res in results.items():
            if isinstance(res, BaseException):
                errors.append(error_text(res))
                continue
            raw_passes += count_passes(res, code)
            if isinstance(res, dict) and code not in res:
                missing.append(code)  # OVapi does not know this code (or has no data for it)
            for msg in parse_messages(res, code):
                if msg not in messages:
                    messages.append(msg)
            info = describe_tpc(code, res)
            if info and info["lat"] is not None:
                coords.append((info["lat"], info["lon"]))
            departures += parse_passes(res, code, dt_util.DEFAULT_TIME_ZONE)
        departures = dedupe_departures(departures)  # one journey via two TPC codes of this stop: show it once
        # OVapi paused or rate limited for every code: not the stop's fault, so no error count and no pause
        blocked = [r for r in results.values() if isinstance(r, OvapiBlocked)]
        if blocked and len(blocked) == len(self.tpc_codes):
            raise blocked[0]
        # Like the YAML availability: available as soon as at least one source answers
        if len(errors) == len(self.tpc_codes):
            raise UpdateFailed(f"Fetching OVapi departures failed ({'; '.join(errors)})")
        if errors:
            _LOGGER.warning("%s: partially failed: %s", self.log_name, "; ".join(errors))
        if coords:
            self._live_location = (
                sum(c[0] for c in coords) / len(coords),
                sum(c[1] for c in coords) / len(coords),
            )
        return {
            "departures": departures,
            "raw_passes": raw_passes,
            "fetched_count": len(departures),
            "missing": missing,
            "messages": messages[:5],
            "sources_ok": len(self.tpc_codes) - len(errors),
            "fetched": dt_util.utcnow(),
            "partial": bool(errors),
        }

    # ---- derived data (time dependent, recalculated every minute by the entities)
    def view(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """All upcoming departures of OVapi; without any, or with old ones only, those of the timetable instead."""
        if self._is_old(now):
            return self.timetable_view(now) or self.ovapi_view(now)
        return self.ovapi_view(now) or self.timetable_view(now)

    def line_view(self, line: str, now: datetime | None = None) -> list[dict[str, Any]]:
        """Like ``view`` for one line: the timetable follows as soon as this line is done, whatever the others do."""
        own = [] if self._is_old(now) else [d for d in self.ovapi_view(now) if d["line"] == line]
        return own or self.timetable_view(now, line)

    def timetable_view(self, now: datetime | None = None, line: str | None = None) -> list[dict[str, Any]]:
        """The next departures according to the timetable (status TIMETABLE), for when OVapi has nothing to show.

        They stay until they leave, also when that is soon: a planned time is all there is to know then. What OVapi
        cancelled is left out, and with a recent answer everything before the last departure in it: OVapi would have
        known that.
        """
        current = dt_util.as_local(now) if now else dt_util.now()
        made_for = (int(current.timestamp() // 60), self.api.usual.version)
        same = made_for == self._timetable_for and self._timetable_data is self.data
        if now is None and same and line in self._timetable_cache:
            return self._timetable_cache[line]
        known = [d for d in (self.data or {}).get("departures", ()) if line in (None, d["line"])]
        after = current if self._is_old(now) else max([current, *(d["planned"] for d in known)])
        cancelled = {(d["planned"], d["line"]) for d in known if d["status"] == STATUS_CANCEL}
        found = self.api.usual.upcoming(self.quay_codes, dt_util.as_local(after), self._wanted(line))
        found = [d for d in found if (d["at"], d["line"]) not in cancelled]
        result = build_view(timetable_departures(found, self.tpc_codes[0]), current)
        if now is None:
            if not same:
                self._timetable_for, self._timetable_data, self._timetable_cache = made_for, self.data, {}
            self._timetable_cache[line] = result
        return result

    def alerts(self) -> list[dict[str, Any]]:
        """The messages of the operator for this stop that apply now, the newest last."""
        return self.api.alerts.current(self.quay_codes, self.hass.config.language)

    def messages(self) -> list[str]:
        """Every message as text: those that came with the departures and those of the operator."""
        own = self.data["messages"] if self.data else []
        return list(dict.fromkeys([*own, *(a["message"] for a in self.alerts())]))[:MAX_MESSAGES]

    def schedule_key(self) -> tuple[Any, ...]:
        """Changes when the whole-day timetable can be another one: a new day or a new timetable, not every minute."""
        return service_day(dt_util.now()), self.api.usual.version

    def day_schedule(self) -> dict[str, Any] | None:
        """The timetable of a whole day, in the form of ``view``; None while there is no timetable."""
        if self._day_schedule_for != (key := self.schedule_key()):
            self._day_schedule_for, self._day_schedule = key, None
            now = dt_util.now()
            if (found := self.api.usual.whole_day(self.quay_codes, now, self._wanted())) is not None:
                day, items = found
                start = items[0]["at"] if items else now
                view = build_view(timetable_departures(items, self.tpc_codes[0]), start)
                # what changes every minute, or is never known here, is left out
                departures = [{k: d[k] for k in SCHEDULE_FIELDS} for d in view]
                self._day_schedule = {"date": day.isoformat() if day else None, "departures": departures}
        return self._day_schedule

    def remaining_today(self, now: datetime | None = None) -> dict[str, int] | None:
        """How many departures still come today: those of OVapi, plus the rest of the timetable.

        ``{"ovapi", "timetable", "total_today"}``; None when neither is known. A day runs until 04:00. A journey in both
        counts once, a cancelled one not at all. Old data of OVapi only tells what was cancelled.
        """
        current = dt_util.as_local(now) if now else dt_util.now()
        today = service_day(current)
        found = self.api.usual.whole_day(self.quay_codes, current, self._wanted())
        known = found is not None or self.api.usual.times_known(self.quay_codes)
        old = not self.data or self._is_old(now)
        if not known and old:
            return None
        planned = [(d["at"].timestamp(), d["line"]) for d in found[1]] if found and found[0] == today else []
        coming = [] if old else [
            d for d in self.ovapi_view(now) if service_day(dt_util.as_local(dt_util.utc_from_timestamp(d["exp"]))) == today
        ]
        left = [p for p in planned if p[0] > current.timestamp()]
        same = [(d["exp"] - d["delay_min"] * 60, d["line"]) for d in coming]
        same += [
            (d["planned"].timestamp(), d["line"])
            for d in (self.data or {}).get("departures", ())
            if d["status"] == STATUS_CANCEL
        ]
        for at, line in same:
            near = [p for p in left if p[1] == line and abs(p[0] - at) < (SAME_MINUTES + 1) * 60]
            if near:
                left.remove(min(near, key=lambda p: abs(p[0] - at)))
        return {"ovapi": len(coming), "timetable": len(left), "total_today": len(planned)}

    def _wanted(self, only: str | None = None) -> Callable[[str, str], bool]:
        """The line and destination filter of the stop, for the timetable; ``only`` is one line."""
        lines = {line.casefold() for line in self.lines}
        ends = [x.casefold() for x in self.destinations if x.strip()]

        def wanted(line: str, destination: str) -> bool:
            to = destination.casefold()
            return (
                only in (None, line)
                and (not lines or line.casefold() in lines)
                and (not ends or any(x in to for x in ends))
            )

        return wanted

    def timetable_lines(self) -> list[str]:
        """The lines that normally stop here and that the timetable has times for (after the filters)."""
        served = self.api.usual.lines_with_times(self.quay_codes, self._wanted())
        return [line for line in self.usual_lines() if line in served]

    def ovapi_view(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """All upcoming departures of OVapi (no maximum). Cached per minute and data set when ``now`` is not given."""
        if not self.data:
            return []
        if now is not None:
            return build_view(self.data["departures"], now, self.lines, None, GRACE_SECONDS, self.destinations)
        current = dt_util.now()
        minute = int(current.timestamp() // 60)
        cache = self._view_cache
        if cache is not None and cache[0] == minute and cache[1] is self.data:
            return cache[2]
        result = build_view(self.data["departures"], current, self.lines, None, GRACE_SECONDS, self.destinations)
        self._view_cache = (minute, self.data, result)
        return result

    def cancelled(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Upcoming cancelled departures of this stop, with the operator's reason (not in ``view``)."""
        if not self.data:
            return []
        return cancelled_view(
            self.data["departures"], now or dt_util.now(), self.lines, GRACE_SECONDS, self.destinations
        )

    def state_view(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Departures that determine the states: all of them, or the live ones first (option)."""
        return self.only_live(self.view(now))

    def only_live(self, view: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """With the option only departures with a live vehicle count, as long as there is one.

        Without one the timetable is all there is to know, so then the planned times count.
        """
        if self.entry.options.get(CONF_LIVE_ONLY, False):
            return [d for d in view if d["live"]] or view
        return view

    def is_stale(self, now: datetime | None = None) -> bool:
        """Is what we show out of date? (e.g. with refresh frequency 'never'.)

        Not while there is a timetable: its times are shown then, and nothing of the old data.
        """
        return self._is_old(now) and not self.timetable_view(now) and not self.nothing_runs(now)

    def nothing_runs(self, now: datetime | None = None) -> bool:
        """Nothing stops here in the coming week: no departures, and none in a timetable that was read for this stop.

        The filters of the stop do not count: a line that does not run is no closed stop.
        """
        usual = self.api.usual
        if not usual.times_known(self.quay_codes) or any(d["status"] != STATUS_CANCEL for d in self._coming(now)):
            return False
        current = dt_util.as_local(now) if now else dt_util.now()
        return not usual.upcoming(self.quay_codes, current, lambda *_: True)

    def _coming(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """What OVapi still expects, whatever the filters say; nothing when its answer is old."""
        if not self.data or self._is_old(now):
            return []
        current = now or dt_util.utcnow()
        return [d for d in self.data["departures"] if d["planned"] >= current]

    def _is_old(self, now: datetime | None = None) -> bool:
        if not self.data:
            return False
        hours = float(self.entry.options.get(CONF_STALE_HOURS, DEFAULT_STALE_HOURS))
        return ((now or dt_util.utcnow()) - self.data["fetched"]).total_seconds() > hours * 3600

    def closed(self, now: datetime | None = None) -> tuple[bool, datetime | None]:
        """(is this stop closed, until when): a message of the operator says so and indeed nothing stops here.

        An answer of OVapi that is missing or old proves nothing: without a timetable it has to be a recent one.
        """
        empty = bool(self.data) and not self._is_old(now) and not self._coming(now) and not self.timetable_view(now)
        if not empty and not self.nothing_runs(now):
            return False, None
        says_so, until = self.api.alerts.closes(self.quay_codes, now.timestamp() if now else None)
        return says_so, dt_util.utc_from_timestamp(until) if until else None

    def quiet(self, now: datetime | None = None) -> str:
        """Why there is nothing to show: 'closed', 'unknown' or 'refresh' (a refresh can help); '' when there is."""
        if self.view(now) and not self.is_stale(now):
            return ""
        if self.closed(now)[0]:
            return "closed"
        answered = bool(self.data) and not self._is_old(now) and not self.data["fetched_count"]
        return "unknown" if answered or self.nothing_runs(now) or self.api.trouble else "refresh"

    def needs_refresh(self, now: datetime | None = None) -> bool:
        """No or outdated data, or no bus left at the stop: the stop shows the 'refresh data' state."""
        return self.quiet(now) == "refresh"

    def quiet_text(self) -> str | None:
        """The state of the sensors when there is nothing to show; None is unknown."""
        reason = self.quiet()
        if reason == "refresh":
            return self.t("refresh_data")
        return self.closed_text() if reason == "closed" else None

    def closed_text(self) -> str | None:
        """'Closed until 1 Apr', or only 'Closed' when the operator does not say until when; None when it is open."""
        closed, until = self.closed()
        if not closed:
            return None
        if until is None:
            return self.t("stop_closed")
        last = service_day(dt_util.as_local(until - timedelta(minutes=1)))  # 'until 02:00' is the day before
        year = f" {last.year}" if (last - dt_util.now().date()).days > YEAR_AFTER_DAYS else ""
        return self.t("stop_closed_until", date=f"{last.day} {self.t('months').split()[last.month - 1]}{year}")

    def stop_status(self) -> str:
        """For the marker on the map: 'closed', 'no_info', 'live' (the next departure drives) or 'timetable'.

        A problem at OVapi concerns every stop, so then no marker changes colour: it stays as it was (nothing is known
        to drive). The same goes for an empty answer: only a stop without any departure for a day has no information.
        """
        now = time.monotonic()
        if not (reason := self.quiet()):
            self._seen_at = now
            return "live" if self.state_view()[0]["live"] else "timetable"
        if reason == "closed":
            return "closed"
        recent = self._seen_at is not None and now - self._seen_at < KEEP_MARKER_S
        empty = reason == "unknown" or bool(self.data and not self.data["fetched_count"])
        return "timetable" if self.api.trouble or (empty and recent) else "no_info"

    def view_full(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Alias of ``view`` (kept for the per-line sensors)."""
        return self.view(now)

    @property
    def quay_codes(self) -> list[str]:
        """What the timetables know this stop by: the quay from the stop file, otherwise the TPC codes."""
        return [str(code)] if (code := self.stop.get("stop_code")) else self.tpc_codes

    def usual_lines(self) -> list[str]:
        """The lines that normally stop here according to the timetable (after the line filter): ['34', '73']."""
        return sorted_lines(line for lines in self.usual_lines_by_type().values() for line in lines)

    def usual_lines_by_type(self) -> dict[str, list[str]]:
        """The same per type of transport: {'bus': ['34', '73'], 'metro': ['54']}."""
        found: dict[str, list[str]] = {}
        for x in self.api.usual.known(self.quay_codes):
            if not self.lines or x["line"] in self.lines:
                found.setdefault(x["mode"], []).append(x["line"])
        return {mode: sorted_lines(found[mode]) for mode in MODES if mode in found}

    def known_lines(self, now: datetime | None = None) -> list[str]:
        """All lines in the current OVapi data (after the line filter), sorted: ['34', '73', '350']."""
        if not self.data:
            return []
        view = self.ovapi_view(now)
        return sorted_lines(d["line"] for d in view)

    @property
    def location(self) -> tuple[float, float] | None:
        """Stop position: from the configuration, otherwise from the live OVapi response."""
        lat, lon = self.stop.get("lat"), self.stop.get("lon")
        if lat is not None and lon is not None:
            return float(lat), float(lon)
        return self._live_location

    @property
    def marker_location(self) -> tuple[float, float] | None:
        """Position of the map marker: the user's override if set, otherwise the stop position."""
        marker = self.stop.get("marker")
        if isinstance(marker, dict) and marker.get("lat") is not None and marker.get("lon") is not None:
            return float(marker["lat"]), float(marker["lon"])
        return self.location

    @callback
    def set_proximity(
        self,
        nearby: dict[str, int],
        nearest: int | None,
        trigger: bool = False,
        nearest_entity: str | None = None,
    ) -> None:
        if nearby == self.nearby and nearest == self.nearest_m and nearest_entity == self.nearest_entity:
            return
        previous = self.nearby
        self.nearby = nearby
        self.nearest_m = nearest
        self.nearest_entity = nearest_entity
        if self.refresh_on_approach:
            now = dt_util.utcnow()
            for entity in previous.keys() - nearby.keys():
                self._left_at[entity] = now
            arrived = [e for e in nearby if e not in previous]
            if arrived:
                self._visit_enter(trigger, arrived)
            elif not nearby and previous:
                self._visit_leave()
            elif self._visit_start is not None and nearby != previous:
                self._schedule_departure_refresh()  # the nearest person moved: another walking time
        for cb in list(self._proximity_listeners):
            cb()

    def age_minutes(self) -> int | None:
        if not self.data:
            return None
        return round((dt_util.utcnow() - self.data["fetched"]).total_seconds() / 60)
