"""Error protection per stop, visits in the zone, defaults, migration, actions and diagnostics (0.9.0)."""
import ast
import asyncio
import inspect
import re
from datetime import timedelta

import pytest
from homeassistant.const import MATCH_ALL, EntityCategory
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.ovapi_bus_departures import async_remove_config_entry_device
from custom_components.ovapi_bus_departures import coordinator as coord_mod
from custom_components.ovapi_bus_departures.const import DOMAIN
from custom_components.ovapi_bus_departures.coordinator import StopCoordinator
from custom_components.ovapi_bus_departures.diagnostics import (
    async_get_config_entry_diagnostics,
    async_get_device_diagnostics,
)

from .helpers import find_device
from .test_integration import URL, _tz, entry, passes, settings_input, setup  # noqa: F401

CODE = "99900421"
STOP = [{"tpc_codes": [CODE], "name": "K"}]


def eid(hass, platform, key, code=CODE):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{code}_{key}")


async def _fresh_setup(hass, aioclient_mock, **options):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry(STOP, **options)
    await setup(hass, e)
    return e, e.runtime_data.coordinators[CODE]


async def _fail(aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL.format(CODE), status=500)


async def _ok(aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))


# ---------------------------------------------------------------- error protection per stop
async def test_stop_pauses_after_errors_and_resumes_manually(hass, aioclient_mock):
    e, c = await _fresh_setup(hass, aioclient_mock, max_errors=2)
    await _fail(aioclient_mock)
    await c.async_manual_refresh()
    assert not c.paused and c.consecutive_failures == 1
    await c.async_manual_refresh()
    assert c.paused
    assert ir.async_get(hass).async_get_issue(DOMAIN, coord_mod.issue_id(CODE)) is not None
    assert hass.states.get(eid(hass, "binary_sensor", "paused")).state == "on"
    calls = aioclient_mock.call_count
    await c.async_auto_refresh()  # automatic refreshes are skipped while paused
    assert aioclient_mock.call_count == calls
    await _ok(aioclient_mock)
    await c.async_manual_refresh()  # a manual refresh works and resumes the stop
    assert not c.paused and c.consecutive_failures == 0
    assert ir.async_get(hass).async_get_issue(DOMAIN, coord_mod.issue_id(CODE)) is None
    assert hass.states.get(eid(hass, "binary_sensor", "paused")).state == "off"


async def test_a_paused_stop_tries_again_at_fixed_times(hass, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-10-21 14:00:00+02:00")
    e, c = await _fresh_setup(hass, aioclient_mock, max_errors=1)
    c.set_schedule("never")

    async def at(moment):
        freezer.move_to(moment)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        freezer.tick(coord_mod.SCHEDULE_SPREAD_S + 1)  # every installation has its own second
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    await _fail(aioclient_mock)
    await c.async_manual_refresh()
    assert c.paused and c.retry_at.isoformat() == "2026-10-21T18:00:00+02:00"
    assert hass.states.get(eid(hass, "binary_sensor", "paused")).attributes["retry_at"] == "2026-10-21T18:00:00+02:00"
    calls = aioclient_mock.call_count
    await at("2026-10-21 17:00:00+02:00")
    assert aioclient_mock.call_count == calls
    await at("2026-10-21 18:00:00+02:00")  # still failing: the next time
    assert c.paused and c.triggers[0]["trigger"] == "RTRY" and c.triggers[0]["result"] == "fail"
    assert c.retry_at.isoformat() == "2026-10-22T06:00:00+02:00"

    await _ok(aioclient_mock)
    freezer.move_to("2026-10-22 05:59:00+02:00")
    c.api._record_failure(retry_after=600)  # OVapi asks to wait just then
    calls = aioclient_mock.call_count
    await at("2026-10-22 06:00:00+02:00")
    assert c.paused and aioclient_mock.call_count == calls
    freezer.tick(600)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not c.paused and c.retry_at is None and c.triggers[0]["result"] == "ok"
    assert ir.async_get(hass).async_get_issue(DOMAIN, coord_mod.issue_id(CODE)) is None

    calls = aioclient_mock.call_count
    await at("2026-10-22 12:00:00+02:00")  # not paused any more: nothing extra
    assert aioclient_mock.call_count == calls


async def test_stop_backs_off_after_an_error(hass, aioclient_mock):
    e, c = await _fresh_setup(hass, aioclient_mock)
    await _fail(aioclient_mock)
    await c.async_manual_refresh()
    calls = aioclient_mock.call_count
    await c.async_auto_refresh()  # still inside the backoff window
    assert aioclient_mock.call_count == calls


async def test_api_paused_skips_automatic_refresh_and_keeps_data(hass, aioclient_mock):
    e, c = await _fresh_setup(hass, aioclient_mock)
    e.runtime_data.api._record_failure(retry_after=300)
    calls = aioclient_mock.call_count
    await c.async_auto_refresh()
    assert aioclient_mock.call_count == calls
    assert hass.states.get(eid(hass, "sensor", "departures")).state == "14:07 (Line 74)"  # keeps the last data


async def test_api_outage_creates_and_clears_repair_issue(hass, aioclient_mock):
    e, _ = await _fresh_setup(hass, aioclient_mock)
    api = e.runtime_data.api
    api._record_failure(retry_after=120)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "api_paused") is not None
    api._record_success()
    assert ir.async_get(hass).async_get_issue(DOMAIN, "api_paused") is None


async def test_backoff_does_not_clash_with_coordinator_base_class(hass, aioclient_mock):
    """Regression: no attribute set before ``super().__init__`` may be one that the base class resets."""
    e, c = await _fresh_setup(hass, aioclient_mock)
    base = DataUpdateCoordinator(hass, coord_mod._LOGGER, name="x", config_entry=None)
    init = ast.parse(inspect.getsource(StopCoordinator.__init__).replace("\n    ", "\n").lstrip())
    ours: set[str] = set()
    for node in ast.walk(init):
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and getattr(node.value, "id", "") == "self":
            ours.add(node.attr)
    assert not (ours & (set(vars(base)) | {"_retry_after"})), ours & set(vars(base))
    assert isinstance(c._backoff_until, float)
    await _fail(aioclient_mock)
    await c.async_manual_refresh()
    assert c._backoff_until > 0
    assert c._retry_after is None  # the base class attribute is left alone
    await c.async_auto_refresh()  # must not raise while backing off


async def test_unload_removes_repair_issues(hass, aioclient_mock):
    e, c = await _fresh_setup(hass, aioclient_mock, max_errors=1)
    await _fail(aioclient_mock)
    await c.async_manual_refresh()
    e.runtime_data.api._record_failure(retry_after=60)
    reg = ir.async_get(hass)
    assert reg.async_get_issue(DOMAIN, coord_mod.issue_id(CODE)) and reg.async_get_issue(DOMAIN, "api_paused")
    assert await hass.config_entries.async_unload(e.entry_id)
    assert reg.async_get_issue(DOMAIN, coord_mod.issue_id(CODE)) is None and reg.async_get_issue(DOMAIN, "api_paused") is None


async def test_startup_refresh_is_limited_to_five_stops_at_a_time(hass, aioclient_mock):
    sizes: list[int] = []

    async def answer(method, url, data):
        codes = str(url).split("/tpc/")[1].split(",")
        sizes.append(len(codes))
        await asyncio.sleep(0)
        return AiohttpClientMockResponse(method, url, json={c: passes(c)[c] for c in codes})

    aioclient_mock.get(re.compile(r"https://v0\.ovapi\.nl/tpc/.*"), side_effect=answer)
    stops = [{"tpc_codes": [f"9010{i:04d}"], "name": f"Halte {i}"} for i in range(12)]
    await setup(hass, entry(stops))
    assert sum(sizes) == 12 and max(sizes) <= 5 and len(sizes) >= 3


# ---------------------------------------------------------------- visits in the zone
async def _zone_setup(hass, aioclient_mock, monkeypatch, approach_only=False):
    monkeypatch.setattr(coord_mod, "MIN_APPROACH_REFRESH_GAP", 0)
    e, c = await _fresh_setup(hass, aioclient_mock)
    if not approach_only:
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": eid(hass, "switch", "approach_only")}, blocking=True
        )
    return e, c


def _person(hass, near: bool, lat: float | None = None):
    pos = {"latitude": lat or 52.0801, "longitude": 4.2501} if near else {"latitude": 53.0, "longitude": 6.0}
    hass.states.async_set("person.alice", "home" if near else "not_home", pos)


async def _advance(hass, freezer, minutes: float):
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_zone_defaults(hass, aioclient_mock, monkeypatch):
    await _zone_setup(hass, aioclient_mock, monkeypatch, approach_only=True)
    assert hass.states.get(eid(hass, "select", "zone_refresh")).state == "every_2_min"
    assert hass.states.get(eid(hass, "select", "zone_stop_after")).state == "30_min"
    assert hass.states.get(eid(hass, "number", "proximity_radius")).state == "500"
    assert hass.states.get(eid(hass, "switch", "approach_only")).state == "on"


async def test_zone_visit_window(hass, aioclient_mock, monkeypatch, freezer):
    await _zone_setup(hass, aioclient_mock, monkeypatch)
    await _advance(hass, freezer, 6)
    assert aioclient_mock.call_count == 1  # nobody in the zone: nothing
    _person(hass, True)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2  # entry: one refresh
    for expected in (3, 4):
        await _advance(hass, freezer, 5)
        assert aioclient_mock.call_count == expected  # then every 5 minutes
    for _ in range(5):
        await _advance(hass, freezer, 5)
    count = aioclient_mock.call_count
    await _advance(hass, freezer, 5)
    await _advance(hass, freezer, 20)
    assert aioclient_mock.call_count == count  # refreshing stopped after 30 minutes, although still in the zone
    assert 5 <= count - 2 <= 6


async def test_zone_entry_refresh_respects_the_minimum_gap(hass, aioclient_mock, freezer):
    await _fresh_setup(hass, aioclient_mock)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": eid(hass, "switch", "approach_only")}, blocking=True
    )
    _person(hass, True)  # right after the startup refresh: less than 60 s ago
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1
    _person(hass, False)
    await _advance(hass, freezer, 20)  # a new visit after the cool-down, long after the previous refresh
    _person(hass, True)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2


async def test_zone_cooldown_prevents_new_visit(hass, aioclient_mock, monkeypatch, freezer):
    await _zone_setup(hass, aioclient_mock, monkeypatch)
    await hass.services.async_call(
        "select", "select_option", {"entity_id": eid(hass, "select", "zone_refresh"), "option": "on_entry"}, blocking=True
    )
    _person(hass, True)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2  # new visit
    _person(hass, False)
    await _advance(hass, freezer, 5)
    _person(hass, True)  # back within the cool-down (15 min): same visit, no refresh
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2
    _person(hass, False)
    await _advance(hass, freezer, 20)  # longer than the cool-down: the visit is over
    _person(hass, True)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 3  # new visit


async def test_zone_switch_off_stops_everything(hass, aioclient_mock, monkeypatch, freezer):
    await _zone_setup(hass, aioclient_mock, monkeypatch)
    switch_id = eid(hass, "switch", "refresh_on_approach")
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch_id}, blocking=True)
    _person(hass, True)
    await hass.async_block_till_done()
    await _advance(hass, freezer, 6)
    assert aioclient_mock.call_count == 1  # main switch off
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch_id}, blocking=True)
    await _advance(hass, freezer, 6)
    assert aioclient_mock.call_count == 2  # switched on while someone is in the zone: a visit starts


async def test_zone_refresh_only_while_approaching(hass, aioclient_mock, monkeypatch, freezer):
    await _zone_setup(hass, aioclient_mock, monkeypatch, approach_only=True)
    _person(hass, True, lat=52.0845)  # about 500 m north: inside the 500 m zone
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2  # entry refresh
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == 2  # standing still: no refresh
    _person(hass, True, lat=52.0820)  # closer by about 280 m
    await hass.async_block_till_done()
    await _advance(hass, freezer, 6)
    assert aioclient_mock.call_count == 3  # approaching since the last tick: the interval refresh happens
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == 3  # not getting closer any more: no refresh
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": eid(hass, "switch", "approach_only")}, blocking=True
    )
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == 4  # approach-only off: refreshes as long as someone is in the zone


async def test_distance_to_person_sensor(hass, aioclient_mock):
    await _fresh_setup(hass, aioclient_mock)
    sensor = eid(hass, "sensor", "distance_to_person")
    assert hass.states.get(sensor).state == "unknown"
    hass.states.async_set("person.alice", "not_home", {"latitude": 53.0, "longitude": 6.0, "friendly_name": "Alice"})
    await hass.async_block_till_done()
    st = hass.states.get(sensor)
    assert int(st.state) > 50 and st.attributes["unit_of_measurement"] == "km"  # far away: whole kilometers
    assert st.attributes["distance_m"] == int(st.state) * 1000

    def decimals():
        return er.async_get(hass).async_get(sensor).options["sensor"]["suggested_display_precision"]

    assert decimals() == 0
    for latitude, state, unit, count in ((52.10, "2.2", "km", 1), (52.0975, "1900", "m", 0), (52.12, "4.4", "km", 1)):
        hass.states.async_set("person.alice", "not_home", {"latitude": latitude, "longitude": 4.25, "friendly_name": "Alice"})
        await hass.async_block_till_done()
        st = hass.states.get(sensor)
        assert (st.state, st.attributes["unit_of_measurement"], decimals()) == (state, unit, count)
    assert st.attributes["person"] == "Alice" and st.attributes["in_zone"] is False
    hass.states.async_set("person.alice", "home", {"latitude": 52.0801, "longitude": 4.2501, "friendly_name": "Alice"})
    await hass.async_block_till_done()
    st = hass.states.get(sensor)
    assert st.state == "10" and st.attributes["unit_of_measurement"] == "m" and decimals() == 0 and st.attributes["in_zone"] is True  # 13 m, rounded to 10 m
    assert er.async_get(hass).async_get(sensor).entity_category is EntityCategory.DIAGNOSTIC


# ---------------------------------------------------------------- defaults and settings
async def test_new_entities_start_with_defaults(hass, aioclient_mock):
    await _fresh_setup(
        hass,
        aioclient_mock,
        default_schedule="hourly",
        default_radius=750,
        default_refresh_on_approach=False,
        default_approach_only=False,
        default_zone_interval="every_10_min",
        default_zone_stop_after="60_min",
    )
    assert hass.states.get(eid(hass, "select", "refresh_schedule")).state == "hourly"
    assert hass.states.get(eid(hass, "number", "proximity_radius")).state == "750"
    assert hass.states.get(eid(hass, "switch", "refresh_on_approach")).state == "off"
    assert hass.states.get(eid(hass, "switch", "approach_only")).state == "off"
    assert hass.states.get(eid(hass, "select", "zone_refresh")).state == "every_10_min"
    assert hass.states.get(eid(hass, "select", "zone_stop_after")).state == "60_min"


async def _open_settings(hass, e):
    r = await hass.config_entries.options.async_init(e.entry_id)
    return await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "settings"})


async def test_settings_save_and_the_radius_follows_only_stops_without_their_own(hass, aioclient_mock):
    e, _ = await _fresh_setup(hass, aioclient_mock)
    r = await _open_settings(hass, e)
    assert r["step_id"] == "settings"
    new = settings_input(
        presence={"zone_cooldown": 30, "radius": 750}, protection={"max_errors": 7, "api_spacing": 5}
    )
    r = await hass.config_entries.options.async_configure(r["flow_id"], new)
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "settings_saved"
    await hass.async_block_till_done()
    assert e.options["zone_cooldown"] == 30 and e.options["default_radius"] == 750
    assert (e.options["max_errors"], e.options["api_max_errors"], e.options["api_spacing"]) == (7, 5, 5)
    number = eid(hass, "number", "proximity_radius")
    assert hass.states.get(number).state == "750"  # it had the general radius, so it follows
    await hass.services.async_call("number", "set_value", {"entity_id": number, "value": 300}, blocking=True)
    r = await _open_settings(hass, e)
    r = await hass.config_entries.options.async_configure(r["flow_id"], settings_input(presence={"radius": 1000}))
    await hass.async_block_till_done()
    assert e.options["default_radius"] == 1000 and hass.states.get(number).state == "300"  # its own radius stays


# ---------------------------------------------------------------- actions, buttons, devices
async def test_refresh_action_with_target(hass, aioclient_mock):
    await _fresh_setup(hass, aioclient_mock)
    assert hass.services.has_service(DOMAIN, "refresh")
    before = aioclient_mock.call_count
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)  # no target: all stops
    assert aioclient_mock.call_count == before + 1
    device = find_device(hass, CODE)
    await hass.services.async_call(DOMAIN, "refresh", {"device_id": device.id}, blocking=True)
    assert aioclient_mock.call_count == before + 2
    await hass.services.async_call(DOMAIN, "refresh", {"entity_id": eid(hass, "sensor", "lines")}, blocking=True)
    assert aioclient_mock.call_count == before + 3
    await hass.services.async_call(DOMAIN, "refresh", {"device_id": "unknown"}, blocking=True)
    assert aioclient_mock.call_count == before + 3  # other target: nothing refreshed


async def test_manual_refresh_works_when_paused_and_refresh_all_button(hass, aioclient_mock):
    e, c = await _fresh_setup(hass, aioclient_mock, max_errors=1)
    await _fail(aioclient_mock)
    await c.async_manual_refresh()
    assert c.paused
    await _ok(aioclient_mock)
    reg = er.async_get(hass)
    button = reg.async_get_entity_id("button", DOMAIN, f"{e.entry_id}_refresh_all")
    assert button and reg.async_get(button).device_id is None  # no device of its own
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert not c.paused


async def test_removing_a_stop_device_removes_the_stop_from_the_configuration(hass, aioclient_mock):
    e, _ = await _fresh_setup(hass, aioclient_mock)
    device = find_device(hass, CODE)
    assert await async_remove_config_entry_device(hass, e, device) is True
    await hass.async_block_till_done()
    assert e.options["stops"] == []
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), e.entry_id)


# ---------------------------------------------------------------- recorder, diagnostics
async def test_all_entities_exclude_attributes_from_the_recorder():
    from custom_components.ovapi_bus_departures import sensor  # noqa: PLC0415
    for cls in (sensor.NextDeparture, sensor.Departures, sensor.LineDeparture, sensor.StopOnMap, sensor.NearbyPersons):
        assert MATCH_ALL in cls._unrecorded_attributes, cls


async def test_diagnostics_config_and_device(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{**STOP[0], "lat": 52.08, "lon": 4.25}], persons=["person.alice"])
    await setup(hass, e)
    diag = await async_get_config_entry_diagnostics(hass, e)
    assert diag["api"]["outage"] is False and diag["stops"]["stop 1"]["health"]["paused"] is False
    assert diag["stops"]["stop 1"]["config"]["has_location"] is True
    assert diag["stops"]["stop 1"]["raw_response"]["code 1"]["Passes"]
    device = find_device(hass, CODE)
    one = await async_get_device_diagnostics(hass, e, device)
    assert one["settings"]["zone_interval_min"] == 2 and one["raw_response"]["code 1"]["Passes"]
    try:
        other = dr.DeviceEntry(identifiers={(DOMAIN, "nope")}, config_entry_id=e.entry_id)
    except TypeError:  # before Home Assistant 2026.10 a device had no single config_entry_id
        other = dr.DeviceEntry(identifiers={(DOMAIN, "nope")})
    assert await async_get_device_diagnostics(hass, e, other) == {}


async def test_categories_and_disabled_defaults(hass, aioclient_mock):
    await _fresh_setup(hass, aioclient_mock)
    reg = er.async_get(hass)
    for key in ("distance_to_person", "error_count", "fetched_departures", "last_update"):
        assert reg.async_get(eid(hass, "sensor", key)).entity_category is EntityCategory.DIAGNOSTIC
    assert reg.async_get(eid(hass, "sensor", "error_count")).disabled_by is not None  # off by default
    assert reg.async_get(eid(hass, "binary_sensor", "paused")).entity_category is EntityCategory.DIAGNOSTIC


@pytest.mark.parametrize("platform", ["device_tracker"])
async def test_old_device_tracker_is_removed(hass, aioclient_mock, platform):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry(STOP)
    e.add_to_hass(hass)
    reg = er.async_get(hass)
    old = reg.async_get_or_create(platform, DOMAIN, f"{CODE}_location", config_entry=e)
    await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get(old.entity_id) is None


async def test_unrelated_config_entry_does_not_break_target_parsing(hass, aioclient_mock):
    MockConfigEntry(domain="other").add_to_hass(hass)
    await _fresh_setup(hass, aioclient_mock)
    await hass.services.async_call(DOMAIN, "refresh", {"area_id": "nowhere"}, blocking=True)


async def test_approach_far_away_does_not_refresh(hass, aioclient_mock, monkeypatch, freezer):
    """Someone kilometers away who gets closer must not cause refreshes for a person standing in the zone."""
    _, c = await _zone_setup(hass, aioclient_mock, monkeypatch, approach_only=True)
    _person(hass, True, lat=52.0830)  # Alice: about 320 m, inside the zone
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2  # entry refresh
    for lat in (52.40, 52.35, 52.30, 52.25, 52.20):  # Bob drives towards the stop from about 35 km away
        hass.states.async_set("person.bob", "not_home", {"latitude": lat, "longitude": 4.2501, "gps_accuracy": 10})
        await hass.async_block_till_done()
        await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == 2  # Alice stands still, Bob is outside the zone: no refresh
    assert not c.approaching and not c.approach_pending


async def test_approach_ignores_gps_jitter(hass, aioclient_mock, monkeypatch, freezer):
    """A phone lying still whose fixes jump around within their accuracy is not approaching."""
    await _zone_setup(hass, aioclient_mock, monkeypatch, approach_only=True)

    def fix(lat, accuracy):
        hass.states.async_set(
            "person.alice", "not_home", {"latitude": lat, "longitude": 4.2501, "gps_accuracy": accuracy}
        )

    fix(52.0830, 40)  # about 320 m
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2  # entry refresh
    for lat in (52.0834, 52.0830, 52.0834, 52.0830):  # jumps of about 45 m with 40 m accuracy
        fix(lat, 40)
        await hass.async_block_till_done()
        await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == 2
    fix(52.0815, 40)  # really walking towards the stop: about 170 m closer
    await hass.async_block_till_done()
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == 3


async def test_approach_not_from_rough_fix_or_zone_position(hass, aioclient_mock, monkeypatch, freezer):
    await _zone_setup(hass, aioclient_mock, monkeypatch, approach_only=True)
    hass.states.async_set("person.alice", "not_home", {"latitude": 52.0840, "longitude": 4.2501, "gps_accuracy": 10})
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2
    # a cell-tower fix that happens to be closer: too rough to count
    hass.states.async_set("person.alice", "not_home", {"latitude": 52.0810, "longitude": 4.2501, "gps_accuracy": 800})
    await hass.async_block_till_done()
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == 2
    # presence by router only: the zone position (closer than the last GPS fix) says nothing about moving
    hass.states.async_set("zone.home", "0", {"latitude": 52.0805, "longitude": 4.2501, "radius": 100})
    hass.states.async_set("person.alice", "home", {})
    await hass.async_block_till_done()
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == 2
