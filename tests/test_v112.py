"""1.1.2: HTTP 429 blocks manual requests too, Retry-After as an HTTP date, and extra fields per departure."""
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.ovapi_bus_departures.api import DutchBusApi, OvapiRateLimited, parse_retry_after
from custom_components.ovapi_bus_departures.const import RATE_LIMIT_DEFAULT_WAIT, RATE_LIMIT_MAX_WAIT
from custom_components.ovapi_bus_departures.parser import build_view, parse_passes, wheelchair_accessible

URL = "https://v0.ovapi.nl/tpc/{}"
TZ = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 10, 21, 14, 0, 0, tzinfo=TZ)


def _http_date(seconds: float) -> str:
    return format_datetime(datetime.now(UTC) + timedelta(seconds=seconds), usegmt=True)


def test_retry_after_seconds_date_garbage_and_cap():
    assert parse_retry_after("120") == 120
    assert 590 < parse_retry_after(_http_date(600)) <= 600
    assert parse_retry_after(_http_date(-600)) == 0  # a date in the past: no wait
    assert parse_retry_after(None) == RATE_LIMIT_DEFAULT_WAIT
    assert parse_retry_after("soon") == RATE_LIMIT_DEFAULT_WAIT
    assert parse_retry_after("999999") == RATE_LIMIT_MAX_WAIT
    assert parse_retry_after(_http_date(10 * 86400)) == RATE_LIMIT_MAX_WAIT


async def test_retry_after_as_http_date(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), status=429, headers={"Retry-After": _http_date(600)})
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    await api.async_fetch_group(["99900421"], auto=True)
    assert api.rate_limited and 500 < api.rate_limited_for <= 600


async def test_rate_limit_blocks_manual_requests_until_retry_after(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), status=429, headers={"Retry-After": "120"})
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    await api.async_fetch_group(["99900421"], auto=True)
    assert aioclient_mock.call_count == 1
    with pytest.raises(OvapiRateLimited):
        await api.async_fetch_group(["99900421"], auto=False)  # the button / action
    with pytest.raises(OvapiRateLimited):
        await api.async_fetch_tpcs(["99900421"])  # config flow and diagnostics go through the same check
    assert aioclient_mock.call_count == 1  # nothing was sent
    api.configure(spacing=0, max_errors=10)  # a reload does not lift OVapi's rate limit
    assert api.rate_limited
    api._rate_limited_until = 0.0  # Retry-After has passed
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL.format("99900421"), json={"99900421": {"Stop": {}, "Passes": {}}})
    result = await api.async_fetch_group(["99900421"], auto=False)
    assert not isinstance(result["99900421"], Exception)


async def test_rate_limit_from_a_manual_request_also_pauses_automatic_ones(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), status=429, headers={"Retry-After": "60"})
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    changes: list[bool] = []
    api.on_outage_change = changes.append
    await api.async_fetch_group(["99900421"], auto=False)
    assert api.outage and changes == [True]
    with pytest.raises(OvapiRateLimited):
        await api.async_fetch_group(["99900421"], auto=True)
    assert aioclient_mock.call_count == 1


def test_wheelchair_values():
    assert wheelchair_accessible("ACCESSIBLE") is True
    assert wheelchair_accessible("notaccessible") is False
    assert wheelchair_accessible("UNKNOWN") is None
    assert wheelchair_accessible(None) is None


def test_departure_has_transport_type_wheelchair_and_journey_id():
    payload = {"99900421": {"Passes": {
        "QBUZZ_20261021_74_1001_0": {
            "LinePublicNumber": "74", "DestinationName50": "Station Centraal", "TransportType": "TRAM",
            "WheelChairAccessible": "ACCESSIBLE", "TargetDepartureTime": "2026-10-21T14:05:00",
            "ExpectedDepartureTime": "2026-10-21T14:06:00", "TripStopStatus": "DRIVING"},
        "QBUZZ_20261021_34_1002_0": {
            "LinePublicNumber": "34", "DestinationName50": "Voorbeeldstad",
            "TargetDepartureTime": "2026-10-21T14:08:00", "ExpectedDepartureTime": "2026-10-21T14:08:00",
            "TripStopStatus": "PLANNED"},
    }}}
    first, second = build_view(parse_passes(payload, "99900421", TZ), NOW)
    assert first["transport_type"] == "tram" and first["wheelchair_accessible"] is True
    assert first["journey_id"] == "QBUZZ_20261021_74_1001_0"
    assert second["transport_type"] == "" and second["wheelchair_accessible"] is None  # field missing: unknown


# --- 1.1.2: summary attribute, whole-minute timestamps, set-down-only stops, icon per transport type ---

from custom_components.ovapi_bus_departures.parser import (  # noqa: E402
    departure_summary,
    first_transport_type,
    minute_floor,
    transport_icon,
)


def test_departure_summary():
    assert departure_summary({"line": "26", "destination": "IJburg", "delay_min": 3}) == "26 → IJburg (+3 min)"
    assert departure_summary({"line": "26", "destination": "IJburg", "delay_min": -1}) == "26 → IJburg (-1 min)"
    assert departure_summary({"line": "26", "destination": "IJburg", "delay_min": 0}) == "26 → IJburg"
    assert departure_summary({"line": "26", "destination": "", "delay_min": 0}) == "26"


def test_minute_floor():
    ts = datetime(2026, 10, 21, 14, 7, 42, tzinfo=TZ).timestamp()
    assert minute_floor(ts) == datetime(2026, 10, 21, 14, 7, tzinfo=TZ).timestamp()
    assert minute_floor(ts - 42) == ts - 42


def test_transport_icon_and_fallback():
    assert transport_icon("tram", "mdi:bus") == "mdi:tram"
    assert transport_icon("METRO", "mdi:bus") == "mdi:subway-variant"
    assert transport_icon("boat", "mdi:bus") == "mdi:ferry"
    assert transport_icon("bus", "mdi:bus-clock") == "mdi:bus-clock"
    assert transport_icon("", "mdi:bus-clock") == "mdi:bus-clock"
    assert first_transport_type([{"transport_type": ""}], [{"transport_type": "tram"}]) == "tram"
    assert first_transport_type([], []) == ""


def test_get_in_false_is_skipped_and_summary_in_view():
    payload = {"30000001": {"Passes": {
        "a": {"LinePublicNumber": "5", "DestinationName50": "Centrum", "TargetDepartureTime": "2026-10-21T14:05:00",
              "ExpectedDepartureTime": "2026-10-21T14:08:00", "TripStopStatus": "DRIVING", "JourneyStopType": "INTERMEDIATE"},
        "b": {"LinePublicNumber": "5", "DestinationName50": "Centrum", "TargetDepartureTime": "2026-10-21T14:10:00",
              "TripStopStatus": "PLANNED", "JourneyStopType": "INTERMEDIATE", "GetIn": False},
        "c": {"LinePublicNumber": "5", "DestinationName50": "Centrum", "TargetDepartureTime": "2026-10-21T14:15:00",
              "TripStopStatus": "PLANNED", "JourneyStopType": "INTERMEDIATE", "GetIn": True},
    }}}
    passes = parse_passes(payload, "30000001", TZ)
    assert sorted(p["journey_id"] for p in passes) == ["a", "c"]
    view = build_view(passes, NOW)
    assert [d["summary"] for d in view] == ["5 → Centrum (+3 min)", "5 → Centrum"]
