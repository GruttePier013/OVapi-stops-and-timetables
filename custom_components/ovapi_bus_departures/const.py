"""Constants for OV Timetables."""
from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "ovapi_bus_departures"
NAME = "OV Timetables"
OLD_NAMES = (  # titles given by earlier versions
    "OVapi bus departures",
    "OVapi bussen en halteinformatie",
    "OV-Timetables. Departures Bus, Tram, Metro (OV-api)",
    "OV-Tijden. Vertrektijden Bus, Tram, Metro (OV-api)",
)
PLATFORMS = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SWITCH,
]

CONF_ADDRESS = "address"
CONF_LOCATION = "location"
CONF_STOPS = "stops"
CONF_SELECTED_STOPS = "selected_stops"
CONF_TPC_CODES = "tpc_codes"
CONF_LINES = "lines"
CONF_MARKER = "marker"  # map location override (selector)
CONF_MARKER_RESET = "marker_reset"
CONF_FOLLOW = "follow"  # in a stop: False = this stop follows nobody
CONF_PERSONS = "persons"  # general: whom to follow (empty = everyone); in a stop: its own choice instead
CONF_IGNORE_ACTIVITIES = "ignore_activities"  # someone doing one of these does not count as near a stop
ACTIVITIES = ("in_vehicle", "on_bicycle", "walking", "running", "still")
DEFAULT_IGNORE_ACTIVITIES = ["in_vehicle", "on_bicycle"]
CONF_SETTINGS = "settings"  # in a stop: the start values chosen in the flow (same keys as the general defaults)
CONF_ORIGIN = "origin"  # in a stop: name, town, destination and transport mode when it was added (for the summary)
CONF_MAP_LOGO = "map_logo"
CONF_DIRECTION_IN_NAME = "direction_in_name"
CONF_STALE_HOURS = "stale_hours"
CONF_MODES = "modes"
CONF_PLACE = "place"
PLACE_RADIUS = 2000  # m: search radius after looking up a place name (the map zooms out wide)
CONF_LINE_SENSORS = "line_sensors"
DEFAULT_LINE_SENSORS = False  # since 1.2.0; entries made before keep them (migration to version 1.2)
CONF_DESTINATIONS = "destinations"
MODES = ("bus", "tram", "metro", "boat")  # transport modes with realtime data at OVapi
DEFAULT_MODES = ["bus"]  # the stop search itself; the config flow starts with all modes ticked
DEFAULT_STALE_HOURS = 1  # OVapi asks not to keep its data for more than 30 minutes (was 12 before 1.2.0)
SERVICE_REFRESH = "refresh"
SERVICE_GET_DEPARTURES = "get_departures"
CONF_REFRESH_NDOV = "refresh_ndov"

DEFAULT_RADIUS = 500  # m: how far around the address to look for stops
GRACE_SECONDS = 30  # a bus stays visible for 30 s after its departure time

RETRY_DELAYS = (1, 3)  # seconds to wait before attempts 2 and 3 on transient OVapi errors
MAX_PARALLEL_REQUESTS = 5  # concurrent single-code requests
BATCH_CHUNK = 40  # TPC-codes per gecombineerd OVapi-verzoek
FIRST_REFRESH_TIMEOUT = 10  # seconds startup waits at most for the first refresh
NDOV_OUTDATED_DAYS = 90  # after that a repair issue: download the stop file again
MAX_FALLBACK_REQUESTS = 12  # extra OVapi requests per refresh to find the code that breaks a combined request
BAD_CODE_QUARANTINE = 3600  # seconds a TPC code that OVapi rejects (HTTP 4xx) is left out of automatic requests
REQUEST_TIMEOUT = 30  # grote stations geven grote antwoorden
# Stop file from NDOV Loket (CHB): the index is refreshed on use after 14 days
CHB_INDEX_MAX_AGE = 14 * 24 * 3600
MAX_DOWNLOAD_BYTES = 60 * 1024 * 1024  # the real files are ~13 MB and ~1 MB; refuse anything absurd
DEFAULT_DELAY_EVENT_MIN = 5
DEAD_STOP_DAYS = 7  # a stop that returns nothing at all (daytime) this long gets a repair issue
MAX_TPC_CODES = 20  # TPC codes per stop (manual entry/editing)
PREVIEW_MAX_STOPS = 25  # maximum number of stops (directions) in the config flow list
CONF_COORDINATES = "coordinates"
CONF_EXTRA_LINES = "extra_lines"
# Language-independent entity_id suffixes (the entity_id is ``<platform>.ovapi_<stop>_<suffix>``)
ID_SUFFIX = {
    "next_departure": "next_departure",
    "departures": "departures",
    "schedule": "schedule",
    "fetched_departures": "fetched_departures",
    "departures_remaining_today": "departures_remaining_today",
    "last_update": "updated",
    "distance_m": "distance_to_home",
    "stop_code": "stop_code",
    "tpc_code": "tpc_code",
    "lines": "lines",
    "nearby_count": "persons_nearby",
    "distance_to_person": "distance_to_person",
    "walking_time": "walking_time",
    "error_count": "consecutive_errors",
    "location": "",
    "refresh": "refresh",
    "refresh_schedule": "refresh_frequency",
    "zone_refresh": "refresh_frequency_in_zone",
    "zone_stop_after": "stop_refreshing_in_zone_after",
    "proximity_radius": "zone_radius",
    "refresh_on_approach": "refresh_when_in_zone",
    "approach_only": "refresh_only_when_approaching",
    "refresh_when_empty": "refresh_when_departures_are_empty",
    "paused": "paused",
    "live_departure": "live_departure",
    "departure_events": "departure_events",
}
ENTITY_ID_PREFIX = "ovapi"
INTEGRATION_VERSION = "2.0.1"  # same as manifest.json (shown as the software version of the stop devices)
USER_AGENT = "HomeAssistant-ovapi_bus_departures/2.0.1 (custom integration; OVapi KV78Turbo client)"
STATIC_URL = "/ovapi_bus_departures_static"  # public path for the map logo (entity_picture)
PDOK_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
PDOK_REVERSE_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/reverse"  # coordinates -> address
PDOK_SUGGEST_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/suggest"  # also returns spelling corrections
# v0.ovapi.nl presents the operator's 1313.nl certificate: verified with a widened name check, see tls.py
OVAPI_BASE = "https://v0.ovapi.nl"

DEFAULT_PROXIMITY_RADIUS = 500  # meters
MIN_RADIUS, MAX_RADIUS = 50, 5000
DEFAULT_ZONE_COOLDOWN = 15  # minutes the zone must be empty before a new visit starts
MIN_APPROACH_REFRESH_GAP = 60  # seconds between two entry refreshes
AUTO_MIN_GAP = 60  # minimum seconds between two automatic refreshes of the same stop
MANUAL_MIN_GAP = 10  # minimum seconds between two manual refreshes (button/action) of the same stop
DAY_START_HOUR = 6  # refresh when the last bus is gone: only between these local hours
DAY_END_HOUR = 22
CONF_DELAY_EVENT_MIN = "delay_event_minutes"  # extra delay (minutes) that fires a "delayed" event
CONF_LIVE_ONLY = "live_only"  # live departures go first as next departure (default off)
CONF_MINUTE_UPDATES = "minute_updates"  # rewrite minutes-until every minute (off for new installations since 2.0.1)

# Defaults for new stops (Configure -> Settings) and error protection
CONF_DEFAULT_SCHEDULE = "default_schedule"
CONF_DEFAULT_RADIUS = "default_radius"
CONF_DEFAULT_REFRESH_ON_ZONE = "default_refresh_on_approach"
CONF_DEFAULT_ZONE_INTERVAL = "default_zone_interval"
CONF_DEFAULT_ZONE_STOP_AFTER = "default_zone_stop_after"
CONF_DEFAULT_APPROACH_ONLY = "default_approach_only"
CONF_DEFAULT_REFRESH_WHEN_EMPTY = "default_refresh_when_empty"  # new stops: off
CONF_PROFILE = "profile"  # stops added with 1.2.x: near_home, commute_morning, ... (see profiles.py)
CONF_AREA = "area"  # per stop: area of the device (for Assist and dashboards)
CONF_WORKDAY_ENTITY = "workday_entity"  # travel days, a binary sensor or a calendar: rush-hour schedules skip the other days
CONF_APPLY_EXISTING = "apply_existing"
CONF_SECTION_DEFAULTS = "defaults"
CONF_SECTION_PROTECTION = "protection"
CONF_MAX_ERRORS = "max_errors"  # consecutive errors before a stop pauses automatic refreshes
CONF_API_MAX_ERRORS = "api_max_errors"  # consecutive API errors before all automatic refreshes pause
CONF_API_SPACING = "api_spacing"  # seconds between automatic API calls
OBSOLETE_OPTIONS = ("allow_insecure_ovapi", "use_activity")  # no longer used; dropped from the options on the next save
CONF_ZONE_COOLDOWN = "zone_cooldown"  # minutes the zone must be empty before a new visit starts

DEFAULT_MAX_ERRORS = 2  # per stop
DEFAULT_API_MAX_ERRORS = 5  # across the whole API
DEFAULT_API_SPACING = 3.0  # seconds between automatic API calls
STOP_BACKOFF_BASE = 60  # seconds; doubles per consecutive error, capped below
STOP_BACKOFF_MAX = 900
PAUSE_RETRY_HOURS = (6, 12, 18)  # local time: when a paused stop tries again by itself
API_BACKOFF_BASE = 60
API_BACKOFF_MAX = 1800
RATE_LIMIT_DEFAULT_WAIT = 300  # seconds to wait after HTTP 429 without (a readable) Retry-After
RATE_LIMIT_MAX_WAIT = 1800  # cap on Retry-After, so a malformed header cannot stop OVapi calls for days

# Approach detection
APPROACH_MIN_DELTA_M = 25  # the distance must shrink by this much to count as approaching
APPROACH_HOLD_MIN = 5  # minutes a person keeps counting as approaching after the last decrease
APPROACH_MAX_ACCURACY_M = 100  # GPS fixes less accurate than this are not used to detect approaching
# Invisible approach zone around a stop: approaching is measured inside max(radius, this). A small radius
# (say 100 m) leaves no room to see someone get closer, so the approach zone is at least this big.
APPROACH_ZONE_MIN_M = 300
# A GPS fix that jumps further than JUMP_MIN_M from the previous one, faster than JUMP_MAX_SPEED_MS (~250 km/h,
# faster than any train in the Netherlands), is a glitch until a next, newer fix confirms it (within JUMP_CONFIRM_M)
JUMP_MIN_M = 1000
JUMP_MAX_SPEED_MS = 70
JUMP_CONFIRM_M = 250
ZONE_LEAVE_MARGIN_M = 50
# Departure-aware refresh: once per visit, at (next departure - walking time - lead), so delays and cancellations
# show up when you decide to go. Walking time = distance of the nearest person in the zone / WALK_SPEED_MS.
WALK_SPEED_MS = 1.4  # about 5 km/h
WALK_DEFAULT_MAX_M = 2500  # walking time per stop: a default only for stops within this distance of home
WALK_MAX_MIN = 60
DEPARTURE_REFRESH_LEAD_S = 120  # hysteresis: someone in the zone only leaves it beyond radius + this (or + GPS accuracy)

# Refresh triggers: short reason codes, kept per stop (attribute 'recent_triggers' of 'Updated', diagnostics, debug log)
TRIGGER_HISTORY = 20
# Scheduled refreshes of one installation start this many seconds (at most) after the clock time, the same
# for all its stops: installations differ, so OVapi does not get every installation at 06:00:00 sharp
SCHEDULE_SPREAD_S = 90
TRIG_STARTUP = "STRT"  # first refresh after (re)loading the integration
TRIG_SCHEDULE = "SCHD"  # refresh schedule (select 'Refresh schedule')
TRIG_ZONE_ENTER = "ZENT"  # first followed person entered the zone radius (start of a visit)
TRIG_ZONE_ARRIVAL = "ZNEW"  # another followed person arrived during a visit (or its cool-down): the window restarts
TRIG_ZONE_INTERVAL = "ZINT"  # interval refresh during a visit ('approach only' off)
TRIG_ZONE_APPROACH = "ZAPR"  # interval refresh during a visit because someone got closer ('approach only' on)
TRIG_DEPARTURE = "TDEP"  # once per visit: just before you would have to walk to the next departure
TRIG_EMPTY = "EMPT"  # the last departure left (daytime): with the stop's switch on, or during a zone visit
TRIG_RETRY = "RTRY"  # a paused stop tries again (PAUSE_RETRY_HOURS)
TRIG_BUTTON = "BTN"  # Refresh button of the stop
TRIG_BUTTON_ALL = "BALL"  # Refresh all stops button
TRIG_ASSIST = "ASST"  # Assist asked when the bus leaves (data older than a few minutes)
TRIG_ACTION = "ACT"  # action ovapi_bus_departures.refresh (automation, script)
TRIG_AUTO = "AUTO"  # automatic refresh without a more specific reason
TRIG_MANUAL = "MAN"  # manual refresh without a more specific reason
# Results: ok, part (some TPC codes failed), fail; skipped: paus (stop paused), boff (backing off after errors),
# blk (OVapi paused after errors), rate (OVapi rate limit), gap (too soon after the previous refresh), busy
