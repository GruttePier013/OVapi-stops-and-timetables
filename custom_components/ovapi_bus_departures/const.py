"""Constants for OVapi bus departures."""
from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "ovapi_bus_departures"
NAME = "OVapi bus departures"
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
CONF_PERSONS = "persons"
CONF_MAP_LOGO = "map_logo"
CONF_DIRECTION_IN_NAME = "direction_in_name"
CONF_STALE_HOURS = "stale_hours"
CONF_MODES = "modes"
CONF_PLACE = "place"
PLACE_RADIUS = 2000  # m: search radius after looking up a place name (the map zooms out wide)
STREET_RADIUS = 500  # m: straat + plaats
ADDRESS_RADIUS = 250  # m: huisadres of postcode
CONF_LINE_SENSORS = "line_sensors"
DEFAULT_LINE_SENSORS = True
CONF_DESTINATIONS = "destinations"
MODES = ("bus", "tram", "metro", "boat")  # transport modes with realtime data at OVapi
DEFAULT_MODES = ["bus"]
DEFAULT_STALE_HOURS = 12
SERVICE_REFRESH = "refresh"
SERVICE_GET_DEPARTURES = "get_departures"
CONF_REFRESH_NDOV = "refresh_ndov"

DEFAULT_RADIUS = 250
GRACE_SECONDS = 30  # bus blijft 30 s na vertrek zichtbaar

RETRY_DELAYS = (1, 3)  # seconds to wait before attempts 2 and 3 on transient OVapi errors
MAX_PARALLEL_REQUESTS = 5  # concurrent single-code requests
BATCH_CHUNK = 40  # TPC-codes per gecombineerd OVapi-verzoek
FIRST_REFRESH_TIMEOUT = 10  # seconds startup waits at most for the first refresh
NDOV_OUTDATED_DAYS = 90  # daarna een reparatiemelding: haltebestand opnieuw downloaden
MAX_FALLBACK_REQUESTS = 12  # extra OVapi requests per refresh to find the code that breaks a combined request
BAD_CODE_QUARANTINE = 3600  # seconds a TPC code that OVapi rejects (HTTP 4xx) is left out of automatic requests
REQUEST_TIMEOUT = 30  # grote stations geven grote antwoorden
# Stop file from NDOV Loket (CHB): the index is refreshed on use after 14 days
CHB_INDEX_MAX_AGE = 14 * 24 * 3600
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024  # the real files are ~13 MB and ~1 MB; refuse anything absurd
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
    "fetched_departures": "fetched_departures",
    "last_update": "updated",
    "distance_m": "distance_to_home",
    "stop_code": "stop_code",
    "tpc_code": "tpc_code",
    "lines": "lines",
    "nearby_count": "persons_nearby",
    "distance_to_person": "distance_to_person",
    "error_count": "consecutive_errors",
    "location": "",
    "refresh": "refresh",
    "refresh_schedule": "refresh_frequency",
    "zone_refresh": "refresh_frequency_in_zone",
    "zone_stop_after": "stop_refreshing_in_zone_after",
    "proximity_radius": "zone_radius",
    "refresh_on_approach": "refresh_when_in_zone",
    "approach_only": "refresh_only_when_approaching",
    "paused": "paused",
    "live_departure": "live_departure",
    "departure_events": "departure_events",
}
ENTITY_ID_PREFIX = "ovapi"
USER_AGENT = "HomeAssistant-ovapi_bus_departures/1.1.3 (custom integration; OVapi KV78Turbo client)"
STATIC_URL = "/ovapi_bus_departures_static"  # public path for the map logo (entity_picture)
PDOK_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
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
CONF_LIVE_ONLY = "live_only"  # only departures with a live vehicle count as next departure (default off)
CONF_MINUTE_UPDATES = "minute_updates"  # rewrite minutes-until every minute (default on)

# Defaults for new stops (Configure -> Settings) and error protection
CONF_DEFAULT_SCHEDULE = "default_schedule"
CONF_DEFAULT_RADIUS = "default_radius"
CONF_DEFAULT_REFRESH_ON_ZONE = "default_refresh_on_approach"
CONF_DEFAULT_ZONE_INTERVAL = "default_zone_interval"
CONF_DEFAULT_ZONE_STOP_AFTER = "default_zone_stop_after"
CONF_DEFAULT_APPROACH_ONLY = "default_approach_only"
CONF_APPLY_EXISTING = "apply_existing"
CONF_SECTION_DEFAULTS = "defaults"
CONF_SECTION_PROTECTION = "protection"
CONF_MAX_ERRORS = "max_errors"  # consecutive errors before a stop pauses automatic refreshes
CONF_API_MAX_ERRORS = "api_max_errors"  # consecutive API errors before all automatic refreshes pause
CONF_API_SPACING = "api_spacing"  # seconds between automatic API calls
OBSOLETE_OPTIONS = ("allow_insecure_ovapi",)  # removed in 1.1.1; dropped from the options on the next save
CONF_ZONE_COOLDOWN = "zone_cooldown"  # minutes the zone must be empty before a new visit starts

DEFAULT_MAX_ERRORS = 5  # per stop
DEFAULT_API_MAX_ERRORS = 10  # across the whole API
DEFAULT_API_SPACING = 3.0  # seconds between automatic API calls
STOP_BACKOFF_BASE = 60  # seconds; doubles per consecutive error, capped below
STOP_BACKOFF_MAX = 900
API_BACKOFF_BASE = 60
API_BACKOFF_MAX = 1800
RATE_LIMIT_DEFAULT_WAIT = 300  # seconds to wait after HTTP 429 without (a readable) Retry-After
RATE_LIMIT_MAX_WAIT = 1800  # cap on Retry-After, so a malformed header cannot stop OVapi calls for days

# Approach detection
APPROACH_MIN_DELTA_M = 25  # the distance must shrink by this much to count as approaching
APPROACH_HOLD_MIN = 5  # minutes a person keeps counting as approaching after the last decrease
