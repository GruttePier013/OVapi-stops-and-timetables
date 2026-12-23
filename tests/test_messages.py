"""Messages of the operators: reading the file, choosing what applies, and the event entity that shows them."""
import io
import json
import re
import zipfile
from datetime import timedelta

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.ovapi_bus_departures import alerts
from custom_components.ovapi_bus_departures.api import get_api
from custom_components.ovapi_bus_departures.const import DOMAIN
from custom_components.ovapi_bus_departures.diagnostics import async_get_config_entry_diagnostics

from .test_integration import _tz, entry, passes, setup  # noqa: F401 - _tz is a fixture

CODE = "99900421"
NOW = "2026-10-21 14:00:00+02:00"
ENTITY = "event.ovapi_k_notifications"
HOUR = 3600


def at(text):
    return int(dt_util.parse_datetime(text).timestamp())


# ---------------------------------------------------------------------- making the files
def number(value):
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    return bytes([*out, value])


def field(key, value):
    if isinstance(value, int):
        return number(key << 3) + number(value)
    value = value.encode() if isinstance(value, str) else value
    return number(key << 3 | 2) + number(len(value)) + value


def translated(texts):
    return b"".join(field(1, field(1, text) + (field(2, lang) if lang else b"")) for lang, text in texts.items())


def alert(key, stops, title, text=None, periods=(), route=None):
    body = b"".join(field(1, (field(1, a) if a else b"") + (field(2, b) if b else b"")) for a, b in periods)
    body += b"".join(field(5, field(5, stop)) for stop in stops)
    body += field(5, field(2, route)) if route else b""
    body += field(6, 10) + field(10, translated(title)) + (field(11, translated(text)) if text else b"")
    return field(2, field(1, key) + field(5, body))


def feed(*items):
    return field(1, field(1, "1.0") + field(3, 1798023875)) + b"".join(items)


STOPS = (
    "stop_id,stop_code,stop_name,stop_lat,stop_lon,zone_id,stop_ifopt\r\n"
    f'100,,"K, Markt",52.1,4.2,,NL:Q:{CODE}\r\n'
    f"101,,K,52.1,4.2,,NL:Q:{CODE}\r\n"
    "102,99900422,K,52.1,4.2,,NL:Q:99900777\r\n"
    "stoparea:1,K,K,52.1,4.2,,\r\n"
)


def national(stops=STOPS):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("shapes.txt"), bytes(range(256)) * 600)  # stored: makes it longer than the last part
        z.writestr("stops.txt", stops, zipfile.ZIP_DEFLATED)
        z.writestr("trips.txt", "x" * 1000, zipfile.ZIP_DEFLATED)
    return out.getvalue()


# ---------------------------------------------------------------------- reading
def test_the_messages_of_a_stop():
    long = "Bus 74: rijdt om door werk aan de weg bij de Markt."
    data = feed(
        alert("a", ["100", "7"], {"nl": "Bus 74: rijdt om door werk…"}, {"nl": long}, [(5, 9)]),
        alert("b", ["101"], {"nl": "Kerstvakantie", "en": "Christmas"}, {"nl": "Minder\nbussen.", "en": "Fewer buses."}),
        alert("c", ["8"], {"": "Een andere halte"}),
        alert("d", [], {"": "Alleen een lijn"}, route="12"),
    )
    found = alerts.parse_alerts(data, {CODE: ["100", "101"]})
    assert [(a["id"], a["quays"], a["periods"]) for a in found] == [("a", [CODE], [[5, 9]]), ("b", [CODE], [])]
    assert found[0]["texts"] == {"nl": long}  # the title was only the first part of it
    assert found[1]["texts"] == {"nl": "Kerstvakantie: Minder bussen.", "en": "Christmas: Fewer buses."}


@pytest.mark.parametrize("data", [b"\x12", b"\x12\x05ab", b"\xff" * 12, b"\x0b", b"\x09ab"])
def test_a_broken_file_is_an_error(data):
    with pytest.raises(ValueError, match="Unexpected data"):
        alerts.parse_alerts(data, {CODE: ["100"]})


def test_only_a_part_of_the_zip_file_is_needed():
    data = national()
    assert len(data) > alerts.TAIL
    start, packed = alerts.find_member(data[-alerts.TAIL :], len(data), "stops.txt")
    assert alerts.unpack_member(data[start : start + packed + 200], packed) == STOPS
    with pytest.raises(ValueError, match="not complete"):
        alerts.unpack_member(data[start : start + packed // 2], packed)
    with pytest.raises(ValueError, match="Unexpected"):
        alerts.unpack_member(data[start + 1 :], packed)


def test_the_ids_of_a_stop():
    found = alerts.parse_stops(STOPS, {CODE, "99900422", "99900999"})
    assert found == {CODE: ["100", "101"], "99900422": ["102"], "99900999": []}


# ---------------------------------------------------------------------- in Home Assistant
@pytest.fixture
def ovapi(hass, aioclient_mock, monkeypatch):
    """OVapi with a national timetable and messages; ``use(*messages)`` sets them, ``asked`` has the requests."""
    monkeypatch.setattr(alerts, "START_DELAY_S", 0)
    state = {"feed": feed(), "changed": "Wed, 21 Oct 2026 10:00:00 GMT", "status": 200, "ranges": True}
    asked = []
    zipped = national()

    async def answer(method, url, _data):
        headers = aioclient_mock.mock_calls[-1][3]
        asked.append((method.lower(), str(url).rsplit("/", 1)[-1], headers.get("Range"), headers.get("If-Modified-Since")))
        if state["status"] != 200:
            return AiohttpClientMockResponse(method, url, status=state["status"])
        if str(url) == alerts.ALERTS_URL:
            if headers.get("If-Modified-Since") == state["changed"]:
                return AiohttpClientMockResponse(method, url, status=304)
            return AiohttpClientMockResponse(method, url, response=state["feed"], headers={"Last-Modified": state["changed"]})
        if method.lower() == "head":
            return AiohttpClientMockResponse(method, url, headers={"Content-Length": str(len(zipped))})
        if not state["ranges"]:
            return AiohttpClientMockResponse(method, url, response=zipped)
        first, last = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        return AiohttpClientMockResponse(method, url, status=206, response=zipped[first : last + 1])

    aioclient_mock.get(re.compile(r"https://v0\.ovapi\.nl/tpc/.*"), json=passes(CODE))
    aioclient_mock.get(re.compile(r"http://gtfs\.ovapi\.nl/.*"), side_effect=answer)
    aioclient_mock.head(re.compile(r"http://gtfs\.ovapi\.nl/.*"), side_effect=answer)

    class Ovapi:
        requests = asked

        @staticmethod
        def use(*items, changed="Wed, 21 Oct 2026 11:00:00 GMT", **more):
            state.update(feed=feed(*items), changed=changed, **more)

    return Ovapi


async def ready(hass):
    await hass.async_block_till_done()
    if (task := get_api(hass).alerts._task) is not None:
        await task
    await hass.async_block_till_done()


async def start(hass):
    e = entry([{"tpc_codes": [CODE], "name": "K"}])
    await setup(hass, e)
    await ready(hass)
    return e


async def again(hass, freezer, seconds):
    """The minute timer, some time later."""
    freezer.tick(seconds)
    async_fire_time_changed(hass, dt_util.utcnow().replace(second=0) + timedelta(minutes=1))
    await ready(hass)


async def test_a_message_is_an_event_and_ends_by_itself(hass, ovapi, freezer):
    freezer.move_to(NOW)
    closed = "Halte vervallen. Vervangende halte: Station."
    ovapi.use(
        alert("a", ["100"], {"nl": closed}, periods=[(at("2026-10-01 08:00:00+02:00"), at("2026-10-21 14:30:00+02:00"))]),
        alert("b", ["101"], {"nl": "Vanaf morgen"}, periods=[(at("2026-10-22 00:00:00+02:00"), 0)]),
    )
    seen = []
    hass.bus.async_listen("state_changed", lambda ev: ev.data["entity_id"] == ENTITY and seen.append(ev.data["new_state"].attributes))
    await start(hass)
    state = hass.states.get(ENTITY)
    assert state.attributes["event_type"] == "new" and state.attributes["message"] == closed
    assert state.attributes["count"] == 1  # the other one starts tomorrow
    assert (state.attributes["from"], state.attributes["until"]) == ("2026-10-01T08:00:00+02:00", "2026-10-21T14:30:00+02:00")
    assert "other_messages" not in state.attributes  # nothing shown twice
    assert hass.states.get("sensor.ovapi_k_departures").attributes["messages"] == [closed]  # for the card
    await again(hass, freezer, 31 * 60)
    state = hass.states.get(ENTITY)
    assert state.attributes["event_type"] == "none" and "message" not in state.attributes
    assert ("ended", closed) in [(a["event_type"], a.get("message")) for a in seen]
    assert state.attributes["count"] == 0 and "other_messages" not in state.attributes
    assert hass.states.get("sensor.ovapi_k_departures").attributes["messages"] == []
    await again(hass, freezer, 10 * HOUR)
    assert hass.states.get(ENTITY).attributes["message"] == "Vanaf morgen"
    kinds = [a["event_type"] for a in seen if a.get("event_type")]
    assert [k for n, k in enumerate(kinds) if not n or k != kinds[n - 1]] == ["none", "new", "ended", "none", "new"]


async def test_the_old_name_is_cleaned_up(hass, ovapi):
    e = entry([{"tpc_codes": [CODE], "name": "K"}])
    e.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create("event", DOMAIN, f"{CODE}_messages", config_entry=e)
    await hass.config_entries.async_setup(e.entry_id)
    await ready(hass)
    assert registry.async_get(old.entity_id) is None and hass.states.get(ENTITY).attributes["event_type"] == "none"
    assert hass.states.get("event.ovapi_k_departure_events").attributes["event_type"] == "none"


async def test_only_what_is_new_is_asked_for(hass, ovapi, freezer):
    freezer.move_to(NOW)
    ovapi.use(alert("a", ["100"], {"nl": "Een"}))
    e = await start(hass)
    assert [r[:2] for r in ovapi.requests] == [("head", "gtfs-nl.zip"), ("get", "gtfs-nl.zip"), ("get", "gtfs-nl.zip"), ("get", "alerts.pb")]
    ovapi.requests.clear()
    await again(hass, freezer, 60)
    assert ovapi.requests == []
    c = get_api(hass).alerts
    c._tried -= alerts.REFRESHED_S  # a quarter of an hour ago: only a refresh of a stop asks again
    c.async_check()
    await ready(hass)
    assert ovapi.requests == []
    await next(iter(e.runtime_data.coordinators.values())).async_manual_refresh()
    await ready(hass)
    assert ovapi.requests == [("get", "alerts.pb", None, "Wed, 21 Oct 2026 11:00:00 GMT")]  # not changed: nothing sent
    assert hass.states.get(ENTITY).attributes["message"] == "Een"
    ovapi.use(alert("a", ["100"], {"nl": "Een"}), alert("b", ["100"], {"nl": "Twee"}), changed="Wed, 21 Oct 2026 12:00:00 GMT")
    c._tried -= alerts.CHECK_S
    await again(hass, freezer, 60)
    state = hass.states.get(ENTITY)
    assert state.attributes["message"] == "Twee" and state.attributes["count"] == 2
    assert state.attributes["other_messages"] == ["Een"]


async def test_after_a_restart_the_same_message_is_not_new(hass, ovapi, freezer, monkeypatch):
    freezer.move_to(NOW)
    ovapi.use(alert("a", ["100"], {"nl": "Een"}))
    e = await start(hass)
    before = hass.states.get(ENTITY).state
    api = get_api(hass)
    kept = json.loads(json.dumps(api.alerts._data))
    freezer.tick(HOUR)
    await hass.config_entries.async_unload(e.entry_id)
    api.alerts = alerts.Alerts(hass, api)

    async def load():
        return kept

    monkeypatch.setattr(api.alerts._store, "async_load", load)  # known only after the entity was added
    await hass.config_entries.async_setup(e.entry_id)
    await ready(hass)
    state = hass.states.get(ENTITY)
    assert state.state == before and state.attributes["count"] == 1
    assert hass.states.get("sensor.ovapi_k_departures").attributes["messages"] == ["Een"]


@pytest.mark.parametrize("broken", [{"status": 503}, {"ranges": False}])
async def test_without_messages_everything_works(hass, ovapi, freezer, caplog, broken):
    freezer.move_to(NOW)
    ovapi.use(alert("a", ["100"], {"nl": "Een"}), **broken)
    e = await start(hass)
    state = hass.states.get(ENTITY)
    assert state.attributes["event_type"] == "none" and state.attributes["count"] == 0
    assert hass.states.get("sensor.ovapi_k_next_departure").state != "unknown"
    assert "ERROR" not in caplog.text and "WARNING" not in [r.levelname for r in caplog.records if "ovapi" in r.name]
    ovapi.requests.clear()
    get_api(hass).alerts.async_check(refreshed=True)  # not again right away
    await ready(hass)
    assert ovapi.requests == []
    info = (await async_get_config_entry_diagnostics(hass, e))["messages"]
    assert info["last_error"] and info["messages"] == []


async def test_the_language_and_the_same_text_twice(hass, ovapi, freezer):
    freezer.move_to(NOW)
    later, sooner = at("2026-12-01 00:00:00+01:00"), at("2026-11-01 00:00:00+01:00")
    ovapi.use(
        alert("a", ["100"], {"nl": "Werk", "en": "Works"}, periods=[(1, later)]),
        alert("b", ["101"], {"nl": "Werk", "en": "Works"}, periods=[(1, sooner)]),
    )
    await start(hass)
    found = hass.states.get(ENTITY).attributes
    assert (found["message"], found["until"], found["count"]) == ("Works", "2026-12-01T00:00:00+01:00", 1)


async def test_a_message_is_shown_again_when_the_state_was_lost(hass, ovapi, freezer):
    freezer.move_to(NOW)
    ovapi.use(alert("a", ["100"], {"nl": "Een"}))
    e = await start(hass)
    key = next(iter(e.runtime_data.coordinators))
    told = get_api(hass).alerts._data["told"]
    e2 = entry([{"tpc_codes": [CODE], "name": "K"}])
    await hass.config_entries.async_remove(e.entry_id)  # the entity is new, the message is not
    get_api(hass).alerts._data["told"] = {key: told[key]}
    await setup(hass, e2)
    await ready(hass)
    assert hass.states.get(ENTITY).attributes["message"] == "Een"
