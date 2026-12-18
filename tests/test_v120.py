"""1.2.0: private diagnostics, startup refresh only for stops in use, settings applied without a reload."""
from __future__ import annotations

from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import mock_restore_cache

from custom_components.ovapi_bus_departures.const import DOMAIN
from custom_components.ovapi_bus_departures.diagnostics import (
    RAW_PASSES_PER_STOP,
    async_get_config_entry_diagnostics,
)

from .test_integration import URL, _tz, entry, passes, setup  # noqa: F401

CODE = "99900421"
LOC = {"lat": 52.08, "lon": 4.25}


def _coord(hass):
    return hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinators[CODE]


def _many_passes(count: int) -> dict:
    extra = {
        f"x{i}": {
            "LinePublicNumber": "74",
            "DestinationName50": "Z",
            "TargetDepartureTime": f"2026-10-21T15:{i:02d}:00",
            "ExpectedDepartureTime": f"2026-10-21T15:{i:02d}:00",
            "TripStopStatus": "PLANNED",
        }
        for i in range(count)
    }
    return passes(CODE, extra)


# ---------------------------------------------------------------- diagnostics
async def test_diagnostics_leave_out_distances_and_trim_raw_passes(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=_many_passes(20))
    stop = {"tpc_codes": [CODE], "name": "Voorbeeldlaan", "distance_m": 96, **LOC}
    e = entry([stop])
    e.add_to_hass(hass)
    hass.config_entries.async_update_entry(e, options={"stops": [stop]})
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    _coord(hass).nearest_m = 930000
    diag = await async_get_config_entry_diagnostics(hass, e)
    stop = diag["stops"][CODE]
    assert stop["config"]["distance_m"] == "**REDACTED**"
    assert diag["options"]["stops"][0]["distance_m"] == "**REDACTED**"
    assert stop["proximity"]["nearest_m"] == "**REDACTED**"
    raw = stop["raw_response"][CODE]
    assert len(raw["Passes"]) == RAW_PASSES_PER_STOP and raw["passes_total"] == 22
    first = sorted(raw["Passes"].values(), key=lambda p: p["ExpectedDepartureTime"])[0]
    assert first["ExpectedDepartureTime"] == "2026-10-21T14:07:00"  # the earliest ones are kept


# ---------------------------------------------------------------- startup refresh only for stops in use
def _saved(hass, e, **states: str) -> None:
    """Pretend a previous run saved these entity states (select/switch keys of the stop)."""
    reg = er.async_get(hass)
    restored = []
    for key, value in states.items():
        platform = "switch" if key == "refresh_when_empty" else "select"
        ent = reg.async_get_or_create(platform, DOMAIN, f"{CODE}_{key}", config_entry=e)
        restored.append(State(ent.entity_id, value))
    mock_restore_cache(hass, restored)


async def test_startup_skips_a_stop_on_never(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    e.add_to_hass(hass)
    _saved(hass, e, refresh_schedule="never", refresh_when_empty="off")
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 0 and not _coord(hass).triggers


async def test_startup_refreshes_a_stop_with_a_schedule_or_empty_switch(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    e.add_to_hass(hass)
    _saved(hass, e, refresh_schedule="never", refresh_when_empty="on")
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1 and _coord(hass).triggers[0]["trigger"] == "STRT"


async def test_startup_refreshes_a_new_stop_and_one_with_someone_near(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K", **LOC}]))
    assert aioclient_mock.call_count == 1  # added just now: shows that it works


async def test_startup_refreshes_a_never_stop_when_someone_is_near(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    hass.states.async_set("person.alice", "not_home", {"latitude": 52.0801, "longitude": 4.2501, "gps_accuracy": 10})
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    e.add_to_hass(hass)
    _saved(hass, e, refresh_schedule="never")
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1 and _coord(hass).nearby


class _NewRestoreData:
    """Home Assistant 2026.11+: no 'last_states' dict, only 'async_get_stored_state'."""

    def __init__(self, states: dict[str, State]) -> None:
        self._states = states

    def async_get_stored_state(self, entity_id: str):
        state = self._states.get(entity_id)
        return type("Stored", (), {"state": state})() if state else None


async def test_startup_reads_saved_settings_on_new_home_assistant(hass, aioclient_mock, monkeypatch):
    from custom_components.ovapi_bus_departures import restore_state

    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    e.add_to_hass(hass)
    ent = er.async_get(hass).async_get_or_create("select", DOMAIN, f"{CODE}_refresh_schedule", config_entry=e)
    data = _NewRestoreData({ent.entity_id: State(ent.entity_id, "never")})
    monkeypatch.setattr(restore_state, "async_get", lambda _hass: data)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 0  # read via async_get_stored_state: 'never' is respected


async def test_startup_still_loads_when_saved_settings_cannot_be_read(hass, aioclient_mock, monkeypatch):
    from custom_components.ovapi_bus_departures import restore_state

    def broken(_hass):
        raise AttributeError("'RestoreStateData' object has no attribute 'something'")

    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    e.add_to_hass(hass)
    monkeypatch.setattr(restore_state, "async_get", broken)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert e.state.value == "loaded" and aioclient_mock.call_count == 1  # falls back to one refresh


# ---------------------------------------------------------------- settings without a reload
async def test_settings_apply_without_reload_and_stops_reload(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    await setup(hass, e)
    c = _coord(hass)
    n = aioclient_mock.call_count
    hass.config_entries.async_update_entry(
        e, options={**e.options, "zone_cooldown": 30, "max_errors": 9, "persons": ["person.bob"], "live_only": True}
    )
    await hass.async_block_till_done()
    assert _coord(hass) is c  # not reloaded
    assert (c.zone_cooldown_min, c.max_errors) == (30, 9)
    assert e.runtime_data.tracker.persons == {"person.bob"}
    assert aioclient_mock.call_count == n  # and no refresh
    hass.config_entries.async_update_entry(
        e, options={**e.options, "stops": [{"tpc_codes": [CODE], "name": "K2", **LOC}]}
    )
    await hass.async_block_till_done()
    assert _coord(hass) is not c  # stops changed: reloaded


# ---------------------------------------------------------------- profiles and area per stop
def _setting(hass, platform, key):
    return hass.states.get(er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{CODE}_{key}")).state


async def test_new_stop_with_profile_and_area(hass, aioclient_mock):
    from homeassistant.data_entry_flow import FlowResultType  # noqa: PLC0415
    from homeassistant.helpers import area_registry as ar  # noqa: PLC0415

    from .helpers import find_device  # noqa: PLC0415

    hall = ar.async_get(hass).async_create("Hallway")
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"default_radius": 750})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"next_step_id": "manual"})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"tpc_codes": CODE})
    assert r["step_id"] == "stop_details" and "profile" in r["data_schema"].schema
    r = await hass.config_entries.flow.async_configure(
        r["flow_id"], {"name": "Board", "profile": "board", "area": hall.id}
    )
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"]["stops"][0]["profile"] == "board"
    await hass.async_block_till_done()
    assert _setting(hass, "select", "refresh_schedule") == "hourly"
    assert _setting(hass, "switch", "refresh_when_empty") == "on"
    assert _setting(hass, "number", "proximity_radius") == "750"  # the radius stays the general default
    assert find_device(hass, CODE).area_id == hall.id


async def test_edit_stop_applies_a_profile_and_keeps_the_radius(hass, aioclient_mock):
    from homeassistant.helpers import area_registry as ar  # noqa: PLC0415

    from .helpers import find_device  # noqa: PLC0415

    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    await setup(hass, e)
    radius = er.async_get(hass).async_get_entity_id("number", DOMAIN, f"{CODE}_proximity_radius")
    await hass.services.async_call("number", "set_value", {"entity_id": radius, "value": 300}, blocking=True)
    kitchen = ar.async_get(hass).async_create("Kitchen")
    r = await hass.config_entries.options.async_init(e.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "edit_stop"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"stop": CODE})
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"name": "K", "tpc_codes": CODE, "profile": "commute_morning", "area": kitchen.id}
    )
    await hass.async_block_till_done()
    assert _setting(hass, "select", "refresh_schedule") == "every_30_min_06_09"
    assert _setting(hass, "switch", "refresh_on_approach") == "on"
    assert _setting(hass, "number", "proximity_radius") == "300"
    assert find_device(hass, CODE).area_id == kitchen.id
    # 'keep' changes nothing
    r = await hass.config_entries.options.async_init(e.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "edit_stop"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"stop": CODE})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"name": "K", "tpc_codes": CODE})
    await hass.async_block_till_done()
    assert _setting(hass, "select", "refresh_schedule") == "every_30_min_06_09"


# ---------------------------------------------------------------- walking time from home and 'Leave home'
async def test_walking_time_from_home_and_leave_home(hass, aioclient_mock):
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    await hass.config.async_update(latitude=52.0850, longitude=4.2500)  # about 560 m from the stop
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K", **LOC}]))
    walk = er.async_get(hass).async_get_entity_id("number", DOMAIN, f"{CODE}_walking_time")
    assert hass.states.get(walk).state == "7"  # 560 m at 5 km/h, rounded up
    leave = hass.states.get(er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{CODE}_leave_home"))
    assert dt_util.as_local(dt_util.parse_datetime(leave.state)).strftime("%H:%M") == "14:00"  # bus of 14:07
    assert leave.attributes["departure"] == "14:07" and leave.attributes["walking_time_min"] == 7
    await hass.services.async_call("number", "set_value", {"entity_id": walk, "value": 10}, blocking=True)
    leave = hass.states.get(leave.entity_id)
    assert leave.attributes["departure"] == "14:20"  # 14:07 can no longer be caught with 10 minutes walking
    await hass.services.async_call("number", "set_value", {"entity_id": walk, "value": 0}, blocking=True)
    assert hass.states.get(leave.entity_id).state == "unknown"


async def test_walking_time_is_zero_for_a_stop_far_from_home(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K", **LOC}]))  # home is far away in the tests
    walk = er.async_get(hass).async_get_entity_id("number", DOMAIN, f"{CODE}_walking_time")
    assert hass.states.get(walk).state == "0"


# ---------------------------------------------------------------- refresh action response
async def test_refresh_action_responds_per_stop(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    await setup(hass, e)
    r = await hass.services.async_call(DOMAIN, "refresh", {"entity_id": "all"}, blocking=True, return_response=True)
    assert r["stops"][0]["stop"] == "K" and r["stops"][0]["result"] == "ok" and r["stops"][0]["fetched"]
    e.runtime_data.api._set_rate_limit(120)
    r = await hass.services.async_call(DOMAIN, "refresh", {"entity_id": "all"}, blocking=True, return_response=True)
    assert r["stops"][0]["result"] == "rate"
    # without a response variable it still works as before
    assert await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True) is None


# ---------------------------------------------------------------- workday sensor for the rush-hour schedules
async def test_rush_hour_schedule_skips_days_off(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K", **LOC}], workday_entity="binary_sensor.workday"))
    c = _coord(hass)
    c.set_schedule("every_30_min_06_09")
    hass.states.async_set("binary_sensor.workday", "off")
    n = aioclient_mock.call_count
    await c._async_scheduled_refresh(None)
    assert aioclient_mock.call_count == n and c.triggers[0]["result"] == "wday"
    hass.states.async_set("binary_sensor.workday", "on")
    await c._async_scheduled_refresh(None)
    assert aioclient_mock.call_count == n + 1 and c.triggers[0] == {**c.triggers[0], "trigger": "SCHD", "result": "ok"}
    c.set_schedule("hourly")  # not a commute schedule: also on days off
    hass.states.async_set("binary_sensor.workday", "off")
    c.last_fetch_monotonic = -1e9
    await c._async_scheduled_refresh(None)
    assert aioclient_mock.call_count == n + 2


async def test_settings_screen_has_the_workday_sensor(hass, aioclient_mock):
    from .test_integration import settings_input  # noqa: PLC0415

    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K", **LOC}])
    await setup(hass, e)
    r = await hass.config_entries.options.async_init(e.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "settings"})
    assert "workday_entity" in {str(k) for k in r["data_schema"].schema}
    await hass.config_entries.options.async_configure(
        r["flow_id"], {**settings_input(), "workday_entity": "binary_sensor.workday"}
    )
    await hass.async_block_till_done()
    assert e.options["workday_entity"] == "binary_sensor.workday"


# ---------------------------------------------------------------- cancelled departures and richer events
CANCELLED = {
    "j3": {
        "LinePublicNumber": "74", "DestinationName50": "Station Centraal", "TripStopStatus": "CANCEL",
        "TargetDepartureTime": "2026-10-21T14:35:00", "ExpectedDepartureTime": "2026-10-21T14:35:00",
        "ReasonContent": "Deze halte is vervallen voor lijn 74", "AdviceContent": "Gebruik halte Centrum",
        "TransportType": "BUS",
    }
}


async def test_cancelled_departures_with_reason(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE, CANCELLED))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K", **LOC}]))
    deps = hass.states.get(er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{CODE}_departures"))
    assert [d["line"] for d in deps.attributes["departures"]] == ["74", "34"]  # unchanged: no cancelled ones
    (cancelled,) = deps.attributes["cancelled"]
    assert cancelled["planned"] == "14:35" and cancelled["cancelled"] is True
    assert cancelled["reason"] == "Deze halte is vervallen voor lijn 74" and cancelled["advice"] == "Gebruik halte Centrum"
    r = await hass.services.async_call(
        DOMAIN, "get_departures", {"entity_id": "all"}, blocking=True, return_response=True
    )
    assert r["stops"][0]["cancelled"][0]["reason"].startswith("Deze halte")


async def test_events_carry_journey_reason_and_stop(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K", **LOC}]))
    gone = dict(passes(CODE)[CODE]["Passes"]["j1"], TripStopStatus="CANCEL", ReasonContent="Omleiding")
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL.format(CODE), json=passes(CODE, {"j1": gone}))
    await hass.services.async_call(DOMAIN, "refresh", {"entity_id": "all"}, blocking=True)
    await hass.async_block_till_done()
    ev = hass.states.get(er.async_get(hass).async_get_entity_id("event", DOMAIN, f"{CODE}_departure_events"))
    assert ev.attributes["event_type"] == "cancelled"
    assert ev.attributes["journey_id"] == "j1" and ev.attributes["reason"] == "Omleiding"
    assert ev.attributes["stop"] == "K" and ev.attributes["tpc"] == CODE and "transport_type" in ev.attributes


# ---------------------------------------------------------------- Assist
async def test_assist_intent_answers_with_the_next_bus(hass, aioclient_mock, freezer):
    from datetime import timedelta  # noqa: PLC0415

    from homeassistant.helpers import intent  # noqa: PLC0415

    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "Voorbeeldlaan", **LOC}]))
    r = await intent.async_handle(hass, "test", "OvapiNextDeparture", {}, language="nl")
    speech = r.speech["plain"]["speech"]
    assert speech == "Voorbeeldlaan: lijn 74 naar Station Centraal om 14:07, over 7 min, 2 min later dan gepland."
    n = aioclient_mock.call_count
    freezer.tick(timedelta(minutes=3))  # data older than 2 minutes: refreshed first
    r = await intent.async_handle(
        hass, "test", "OvapiNextDeparture", {"name": {"value": "voorbeeld"}}, language="en"
    )
    assert aioclient_mock.call_count == n + 1 and _coord(hass).triggers[0]["trigger"] == "ASST"
    assert r.speech["plain"]["speech"].startswith("Voorbeeldlaan: line 74 to Station Centraal at 14:07, in 4 min")
    r = await intent.async_handle(hass, "test", "OvapiNextDeparture", {"name": {"value": "nowhere"}}, language="en")
    assert r.speech["plain"]["speech"] == "I can't find a stop for nowhere."


async def test_assist_picks_the_stops_of_the_area(hass, aioclient_mock):
    from types import SimpleNamespace  # noqa: PLC0415

    from homeassistant.helpers import area_registry as ar  # noqa: PLC0415
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    from custom_components.ovapi_bus_departures import assist  # noqa: PLC0415

    from .helpers import find_device  # noqa: PLC0415

    other = "99900422"
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    aioclient_mock.get(URL.format(other), json=passes(other))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "A", **LOC}, {"tpc_codes": [other], "name": "B", **LOC}]))
    hall = ar.async_get(hass).async_create("Gang", aliases={"hal"})
    dr.async_get(hass).async_update_device(find_device(hass, other).id, area_id=hall.id)
    assert [c.stop["name"] for c in assist.select_stops(hass, area="hal")] == ["B"]
    assert [c.stop["name"] for c in assist.select_stops(hass)] == ["A", "B"]  # no area, no walking time: all
    answer = await assist.sentence_callback(hass)(SimpleNamespace(device_id=None, language="en"), None)
    assert answer.startswith("A: line 74") and "B: line 74" in answer


# ---------------------------------------------------------------- spread, explanation, migration
async def test_scheduled_refresh_is_spread_per_installation(hass, aioclient_mock, freezer, monkeypatch):
    from datetime import timedelta  # noqa: PLC0415

    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    from pytest_homeassistant_custom_component.common import async_fire_time_changed  # noqa: PLC0415

    from custom_components.ovapi_bus_departures import coordinator as coord_mod  # noqa: PLC0415

    monkeypatch.setattr(coord_mod, "SCHEDULE_SPREAD_S", 90)
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K", **LOC}]))
    c = _coord(hass)
    spread = c.schedule_spread_s
    assert 0 <= spread <= 90 and spread == c.schedule_spread_s  # fixed per installation
    c.set_schedule("hourly")
    n = aioclient_mock.call_count
    freezer.move_to("2026-10-21 15:00:00+02:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    if spread:
        assert aioclient_mock.call_count == n  # not at 15:00:00 sharp
        freezer.tick(timedelta(seconds=spread))
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done()
    assert aioclient_mock.call_count == n + 1 and c.triggers[0]["trigger"] == "SCHD"


async def test_schedule_explains_its_requests_per_day(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    await setup(hass, entry([{"tpc_codes": [CODE], "name": "K", **LOC}]))
    sel = er.async_get(hass).async_get_entity_id("select", DOMAIN, f"{CODE}_refresh_schedule")
    assert hass.states.get(sel).attributes["requests_per_day"] == 0
    await hass.services.async_call("select", "select_option", {"entity_id": sel, "option": "every_5_min"}, blocking=True)
    st = hass.states.get(sel)
    assert st.attributes["requests_per_day"] == 288 and "free service" in st.attributes["explanation"]


async def test_old_entries_keep_their_line_sensors_new_ones_do_not_get_them(hass, aioclient_mock):
    from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: PLC0415

    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    old = MockConfigEntry(domain=DOMAIN, data={"stops": [{"tpc_codes": [CODE], "name": "K"}]}, version=1, minor_version=1)
    await setup(hass, old)
    assert old.minor_version == 2 and old.options["line_sensors"] is True
    assert hass.states.get("sensor.ovapi_k_line_74") is not None
    await hass.config_entries.async_remove(old.entry_id)
    aioclient_mock.get(URL.format("99900422"), json=passes("99900422"))
    stops = [{"tpc_codes": ["99900422"], "name": "N"}]
    new = MockConfigEntry(domain=DOMAIN, data={"stops": stops}, version=1, minor_version=2)
    await setup(hass, new)
    assert hass.states.get("sensor.ovapi_n_line_74") is None and hass.states.get("sensor.ovapi_n_departures")


# ---------------------------------------------------------------- departure board card
def test_card_file_matches_the_integration_version():
    import json  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    from custom_components.ovapi_bus_departures.const import INTEGRATION_VERSION  # noqa: PLC0415

    root = Path(__file__).parent.parent / "custom_components" / "ovapi_bus_departures"
    js = (root / "static" / "ovapi-departure-board.js").read_text(encoding="utf-8")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == INTEGRATION_VERSION
    assert f'OVAPI_CARD_VERSION = "{INTEGRATION_VERSION}"' in js
    assert 'customElements.define("ovapi-departure-board"' in js and "window.customCards" in js
    assert "ovapiEscape(d.destination)" in js and "ovapiEscape(m)" in js  # OVapi texts never as raw HTML


async def test_card_is_added_to_the_frontend(hass, aioclient_mock):
    from unittest.mock import (  # noqa: PLC0415
        AsyncMock,
        MagicMock,
        patch,  # noqa: PLC0415
    )

    from custom_components.ovapi_bus_departures import CARD_URL, async_setup  # noqa: PLC0415

    hass.config.components.add("frontend")
    http = MagicMock(async_register_static_paths=AsyncMock())
    with patch.object(hass, "http", http, create=True), patch(
        "homeassistant.components.frontend.add_extra_js_url"
    ) as add:
        await async_setup(hass, {})
    http.async_register_static_paths.assert_awaited_once()
    add.assert_called_once_with(hass, CARD_URL)
    assert CARD_URL.endswith("/ovapi-departure-board.js?v=1.2.1")
