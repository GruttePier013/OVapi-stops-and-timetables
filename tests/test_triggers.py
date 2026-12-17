"""Refresh triggers (reason codes), the invisible approach zone, zone hysteresis and rough GPS fixes (1.1.4)."""

import pytest
from homeassistant.core import HomeAssistant

from custom_components.ovapi_bus_departures import coordinator as coord_mod
from custom_components.ovapi_bus_departures.diagnostics import async_get_config_entry_diagnostics

from .test_integration import _tz  # noqa: F401 - fixed clock: 14:00 Europe/Amsterdam
from .test_protection import CODE, _advance, _fresh_setup, _zone_setup, eid


def _fix(hass: HomeAssistant, lat: float, accuracy: float = 10, entity: str = "person.alice") -> None:
    """GPS fix due north of the stop (52.0800, 4.2500): every 0.001 degree of latitude is about 111 m."""
    hass.states.async_set(entity, "not_home", {"latitude": lat, "longitude": 4.2501, "gps_accuracy": accuracy})


async def test_triggers_are_recorded_with_reason_codes(hass, aioclient_mock, monkeypatch, freezer):
    monkeypatch.setattr(coord_mod, "MANUAL_MIN_GAP", 10)
    e, c = await _zone_setup(hass, aioclient_mock, monkeypatch)
    assert c.triggers[0]["trigger"] == "STRT" and c.triggers[0]["result"] == "ok"
    await _advance(hass, freezer, 1)
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "refresh")}, blocking=True)
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "refresh")}, blocking=True)
    assert [(t["trigger"], t["result"]) for t in list(c.triggers)[:2]] == [("BTN", "gap"), ("BTN", "ok")]
    await _advance(hass, freezer, 2)
    _fix(hass, 52.0830)  # about 330 m: enters the 500 m zone
    await hass.async_block_till_done()
    assert c.triggers[0]["trigger"] == "ZENT" and c.last_fetch_trigger == "ZENT"
    await _advance(hass, freezer, 5)
    assert c.triggers[0]["trigger"] == "ZINT"  # 'approach only' is off in this setup: interval refresh

    st = hass.states.get(eid(hass, "sensor", "last_update"))
    assert st.attributes["trigger"] == "ZINT"
    recent = st.attributes["recent_triggers"]
    assert recent[0].endswith("ZINT ok") and any(r.endswith("BTN gap") for r in recent)
    diag = await async_get_config_entry_diagnostics(hass, e)
    assert diag["stops"][CODE]["refresh"]["last_trigger"] == "ZINT"
    assert [t["trigger"] for t in diag["stops"][CODE]["refresh"]["triggers"]][-1] == "STRT"


async def test_skipped_automatic_refresh_is_recorded(hass, aioclient_mock, monkeypatch):
    monkeypatch.setattr(coord_mod, "AUTO_MIN_GAP", 60)
    _, c = await _fresh_setup(hass, aioclient_mock)
    await c.async_auto_refresh("SCHD")  # right after the startup refresh
    assert c.triggers[0] == {**c.triggers[0], "trigger": "SCHD", "result": "gap"}


async def test_rate_limit_skips_automatic_refresh_without_counting_an_error(hass, aioclient_mock):
    e, c = await _fresh_setup(hass, aioclient_mock)
    c.last_fetch_monotonic = -1e9
    e.runtime_data.api._set_rate_limit(120)
    n = aioclient_mock.call_count
    await c.async_auto_refresh("SCHD")
    assert aioclient_mock.call_count == n
    assert c.triggers[0]["result"] == "rate" and c.consecutive_failures == 0 and not c.paused


async def test_small_radius_gets_a_larger_invisible_approach_zone(hass, aioclient_mock, monkeypatch, freezer):
    _, c = await _zone_setup(hass, aioclient_mock, monkeypatch, approach_only=True)
    await hass.services.async_call(
        "number", "set_value", {"entity_id": eid(hass, "number", "proximity_radius"), "value": 100}, blocking=True
    )
    assert c.approach_zone_m == 300
    _fix(hass, 52.0827)  # about 300 m: inside the approach zone, outside the 100 m radius
    await hass.async_block_till_done()
    _fix(hass, 52.0820)  # about 220 m: 80 m closer
    await hass.async_block_till_done()
    assert c.approaching and not c.nearby
    n = aioclient_mock.call_count
    await _advance(hass, freezer, 6)
    assert aioclient_mock.call_count == n  # nobody inside the radius yet: no visit, no refresh
    st = hass.states.get(eid(hass, "sensor", "distance_to_person"))
    assert st.attributes["approach_zone_m"] == 300 and st.attributes["radius_m"] == 100
    _fix(hass, 52.0840)  # about 440 m: out of the approach zone, no longer approaching
    await hass.async_block_till_done()
    assert not c.approaching and not c.approach_pending


async def test_zone_edge_hysteresis(hass, aioclient_mock, monkeypatch):
    _, c = await _zone_setup(hass, aioclient_mock, monkeypatch)
    _fix(hass, 52.0843)  # about 480 m: inside the 500 m radius
    await hass.async_block_till_done()
    assert c.nearby
    _fix(hass, 52.0847)  # about 520 m: just outside, but within the 50 m margin
    await hass.async_block_till_done()
    assert c.nearby
    _fix(hass, 52.0855)  # about 610 m: really gone
    await hass.async_block_till_done()
    assert not c.nearby
    _fix(hass, 52.0847)  # about 520 m from outside: not inside yet (entering is at the radius itself)
    await hass.async_block_till_done()
    assert not c.nearby


async def test_rough_fix_does_not_start_a_visit(hass, aioclient_mock, monkeypatch):
    _, c = await _zone_setup(hass, aioclient_mock, monkeypatch)
    n = aioclient_mock.call_count
    _fix(hass, 52.0810, accuracy=2000)  # cell tower fix that lands 110 m from the stop
    await hass.async_block_till_done()
    assert not c.nearby and aioclient_mock.call_count == n
    _fix(hass, 52.0811, accuracy=15)  # a real GPS fix at about the same place
    await hass.async_block_till_done()
    assert c.nearby and aioclient_mock.call_count == n + 1


# ---------------------------------------------------------------- several persons: one leaves, one approaches
async def _persons_setup(hass, aioclient_mock, monkeypatch, persons: list[str], radius: int = 200):
    monkeypatch.setattr(coord_mod, "MIN_APPROACH_REFRESH_GAP", 0)
    _, c = await _fresh_setup(hass, aioclient_mock, persons=persons)
    assert c.approach_only  # default on
    await hass.services.async_call(
        "number", "set_value", {"entity_id": eid(hass, "number", "proximity_radius"), "value": radius}, blocking=True
    )
    return c


@pytest.mark.parametrize(
    "persons",
    [[], ["person.alice", "person.bob"]],
    ids=["all_persons_empty_list", "two_specific_persons"],
)
async def test_one_leaves_the_zone_while_another_approaches(hass, aioclient_mock, monkeypatch, freezer, persons):
    c = await _persons_setup(hass, aioclient_mock, monkeypatch, persons)
    assert c.approach_zone_m == 300  # radius 200: approaching is measured up to 300 m

    _fix(hass, 52.0810, entity="person.alice")  # Alice about 110 m: enters, a visit starts
    await hass.async_block_till_done()
    n = aioclient_mock.call_count
    assert c.triggers[0]["trigger"] == "ZENT" and set(c.nearby) == {"person.alice"}

    _fix(hass, 52.0826, entity="person.bob")  # Bob about 290 m: inside the approach zone, not in the radius
    await hass.async_block_till_done()
    _fix(hass, 52.0820, entity="person.bob")  # about 220 m: 70 m closer
    await hass.async_block_till_done()
    assert c.approach_pending == {"person.bob"} and "person.bob" not in c.nearby
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == n + 1 and c.triggers[0]["trigger"] == "ZAPR"  # refreshed for Bob

    _fix(hass, 52.0900, entity="person.alice")  # Alice leaves: about 1.1 km
    await hass.async_block_till_done()
    assert not c.nearby and "person.alice" not in c.approach_until
    _fix(hass, 52.0880, entity="person.alice")  # Alice gets 220 m closer, but far outside the approach zone
    await hass.async_block_till_done()
    assert c.approach_pending == set()
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == n + 1  # nobody in the zone and Alice is far away: nothing

    _fix(hass, 52.0815, entity="person.bob")  # Bob enters the radius within Alice's cool-down
    await hass.async_block_till_done()
    assert set(c.nearby) == {"person.bob"}
    assert aioclient_mock.call_count == n + 2 and c.triggers[0]["trigger"] == "ZNEW"  # Bob's own arrival
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == n + 2  # Bob stands still: no approach refresh

    _fix(hass, 52.0810, entity="person.alice")  # Alice back within her cool-down: same visit, no refresh
    await hass.async_block_till_done()
    assert set(c.nearby) == {"person.alice", "person.bob"} and aioclient_mock.call_count == n + 2


async def test_persons_that_are_not_followed_never_count(hass, aioclient_mock, monkeypatch, freezer):
    c = await _persons_setup(hass, aioclient_mock, monkeypatch, ["person.alice", "person.bob"])
    n = aioclient_mock.call_count
    for lat in (52.0826, 52.0820, 52.0810, 52.0805):  # Carol walks to the stop
        _fix(hass, lat, entity="person.carol")
        await hass.async_block_till_done()
        await _advance(hass, freezer, 5)
    assert not c.nearby and not c.approach_until and aioclient_mock.call_count == n


async def test_all_persons_means_person_entities_only(hass, aioclient_mock, monkeypatch, freezer):
    c = await _persons_setup(hass, aioclient_mock, monkeypatch, [])
    n = aioclient_mock.call_count
    for lat in (52.0826, 52.0820, 52.0810):  # a device tracker is only followed when it is chosen explicitly
        _fix(hass, lat, entity="device_tracker.phone")
        await hass.async_block_till_done()
        await _advance(hass, freezer, 5)
    assert not c.nearby and aioclient_mock.call_count == n
    _fix(hass, 52.0810, entity="person.carol")  # any person counts with the empty list
    await hass.async_block_till_done()
    assert set(c.nearby) == {"person.carol"} and aioclient_mock.call_count == n + 1


@pytest.mark.parametrize("persons", [[], ["person.alice", "person.bob"]], ids=["all_persons", "two_specific"])
async def test_switch_off_means_nobody_refreshes_the_stop(hass, aioclient_mock, monkeypatch, freezer, persons):
    """'Follow nobody' for a stop is the switch 'Refresh when in zone' (an empty list means all persons)."""
    await _persons_setup(hass, aioclient_mock, monkeypatch, persons)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": eid(hass, "switch", "refresh_on_approach")}, blocking=True
    )
    n = aioclient_mock.call_count
    for entity in ("person.alice", "person.bob"):
        for lat in (52.0826, 52.0815, 52.0805):
            _fix(hass, lat, entity=entity)
            await hass.async_block_till_done()
            await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == n


# ---------------------------------------------------------------- presence by zone only (no coordinates)
async def _home_near_stop(hass):
    """The home zone 110 m from the stop (inside the 200 m radius); presence by router: no coordinates."""
    hass.states.async_set("zone.home", "0", {"latitude": 52.0810, "longitude": 4.2501, "radius": 50})


async def test_zone_only_presence_enters_but_never_approaches(hass, aioclient_mock, monkeypatch, freezer):
    c = await _persons_setup(hass, aioclient_mock, monkeypatch, [])
    await _home_near_stop(hass)
    n = aioclient_mock.call_count
    hass.states.async_set("person.alice", "home", {})
    await hass.async_block_till_done()
    assert set(c.nearby) == {"person.alice"} and c.zone_positioned == {"person.alice"}
    assert aioclient_mock.call_count == n + 1 and c.triggers[0]["trigger"] == "ZENT"
    st = hass.states.get(eid(hass, "sensor", "distance_to_person"))
    assert st.attributes["position"] == "zone"
    await _advance(hass, freezer, 15)
    assert aioclient_mock.call_count == n + 1  # approach only: a zone position never counts as approaching
    hass.states.async_set("person.alice", "not_home", {})  # left home, no coordinates: gone
    await hass.async_block_till_done()
    assert not c.nearby


async def test_router_presence_flapping_does_not_refresh_again(hass, aioclient_mock, monkeypatch, freezer):
    """Wi-Fi presence that flaps home/not_home: one refresh on arrival, not one per flap."""
    c = await _persons_setup(hass, aioclient_mock, monkeypatch, ["device_tracker.router_phone"])
    await _home_near_stop(hass)
    n = aioclient_mock.call_count
    for _ in range(4):
        hass.states.async_set("device_tracker.router_phone", "home", {"source_type": "router"})
        await hass.async_block_till_done()
        await _advance(hass, freezer, 2)
        hass.states.async_set("device_tracker.router_phone", "not_home", {"source_type": "router"})
        await hass.async_block_till_done()
        await _advance(hass, freezer, 2)
    assert aioclient_mock.call_count == n + 1
    assert [t["trigger"] for t in c.triggers].count("ZENT") == 1


async def test_zone_only_and_gps_person_together(hass, aioclient_mock, monkeypatch, freezer):
    """Alice is home by router (zone only), Bob walks in with GPS: Bob's arrival and approach still count."""
    c = await _persons_setup(hass, aioclient_mock, monkeypatch, ["person.alice", "person.bob"])
    await _home_near_stop(hass)
    hass.states.async_set("person.alice", "home", {})
    await hass.async_block_till_done()
    n = aioclient_mock.call_count
    _fix(hass, 52.0826, entity="person.bob")  # about 290 m
    await hass.async_block_till_done()
    _fix(hass, 52.0821, entity="person.bob")  # about 230 m: closer, still outside the radius
    await hass.async_block_till_done()
    await _advance(hass, freezer, 5)
    assert aioclient_mock.call_count == n + 1 and c.triggers[0]["trigger"] == "ZAPR"
    _fix(hass, 52.0812, entity="person.bob")  # enters the radius
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == n + 2 and c.triggers[0]["trigger"] == "ZNEW"
    assert c.zone_positioned == {"person.alice"}


# ---------------------------------------------------------------- GPS jumps
async def test_gps_jump_is_ignored_until_a_second_fix_confirms_it(hass, aioclient_mock, monkeypatch, freezer):
    from datetime import timedelta  # noqa: PLC0415

    from custom_components.ovapi_bus_departures import proximity  # noqa: PLC0415

    monkeypatch.setattr(proximity, "JUMP_MIN_M", 1000)
    e, c = await _zone_setup(hass, aioclient_mock, monkeypatch)
    _fix(hass, 52.2000)  # about 13 km away
    await hass.async_block_till_done()
    n = aioclient_mock.call_count
    freezer.tick(timedelta(seconds=20))
    _fix(hass, 52.0810)  # 13 km in 20 s: a glitch
    await hass.async_block_till_done()
    assert not c.nearby and aioclient_mock.call_count == n and e.runtime_data.tracker.ignored_jumps == 1
    _fix(hass, 52.0811, entity="person.bob")  # another person's update re-evaluates: still ignored
    await hass.async_block_till_done()
    assert "person.alice" not in c.nearby
    freezer.tick(timedelta(seconds=20))
    _fix(hass, 52.0812)  # a newer fix close to the suspicious one: Alice really is there
    await hass.async_block_till_done()
    assert "person.alice" in c.nearby


async def test_far_move_over_a_long_time_is_not_a_jump(hass, aioclient_mock, monkeypatch, freezer):
    from datetime import timedelta  # noqa: PLC0415

    from custom_components.ovapi_bus_departures import proximity  # noqa: PLC0415

    monkeypatch.setattr(proximity, "JUMP_MIN_M", 1000)
    _, c = await _zone_setup(hass, aioclient_mock, monkeypatch)
    _fix(hass, 52.2000)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=20))  # 13 km in 20 min: a bus or a car
    _fix(hass, 52.0810)
    await hass.async_block_till_done()
    assert "person.alice" in c.nearby


# ---------------------------------------------------------------- triggers survive a restart
async def test_triggers_survive_a_reload(hass, aioclient_mock, monkeypatch, freezer, hass_storage):
    e, c = await _zone_setup(hass, aioclient_mock, monkeypatch)
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "refresh")}, blocking=True)
    before = list(c.triggers)
    assert before[0]["trigger"] == "BTN"
    await _advance(hass, freezer, 2)  # the delayed write
    assert hass_storage["ovapi_bus_departures.refresh_triggers"]["data"][CODE][0]["trigger"] == "BTN"
    hass.data["ovapi_bus_departures"].pop("trigger_log")  # as after a restart: only what is on disk
    assert await hass.config_entries.async_reload(e.entry_id)
    await hass.async_block_till_done()
    c2 = e.runtime_data.coordinators[CODE]
    # restored from disk; schedule 'never': the reload itself does not refresh the stop
    assert [t["trigger"] for t in c2.triggers][:3] == ["BTN", "STRT"]


# ---------------------------------------------------------------- departure-aware refresh (TDEP)
# The fixture's clock starts at 14:00 (Europe/Amsterdam); departures are expected at 14:07 and 14:20.
async def _departure_setup(hass, aioclient_mock, monkeypatch, radius: int = 500):
    monkeypatch.setattr(coord_mod, "DEPARTURE_REFRESH_LEAD_S", 120)
    monkeypatch.setattr(coord_mod, "AUTO_MIN_GAP", 60)  # as in production: not within a minute of now
    return await _persons_setup(hass, aioclient_mock, monkeypatch, [], radius=radius)


def _local(at) -> str:
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    return dt_util.as_local(at).strftime("%H:%M:%S")


async def test_departure_refresh_once_per_visit_before_walking_to_the_bus(hass, aioclient_mock, monkeypatch, freezer):
    c = await _departure_setup(hass, aioclient_mock, monkeypatch)
    _fix(hass, 52.0810)  # Alice about 110 m: about 80 s walking
    await hass.async_block_till_done()
    # 14:07 - 79 s walking (111 m) - 2 min lead
    assert _local(c.departure_refresh_at) == "14:03:40"
    assert hass.states.get(eid(hass, "sensor", "last_update")).attributes["departure_refresh_at"]
    n = aioclient_mock.call_count
    await _advance(hass, freezer, 3)  # 14:03: Alice stands still, nothing yet
    assert aioclient_mock.call_count == n
    await _advance(hass, freezer, 1)  # 14:04
    assert aioclient_mock.call_count == n + 1 and c.triggers[0]["trigger"] == "TDEP"
    for _ in range(10):  # 20 minutes more, including the 14:20 departure: still once per visit
        await _advance(hass, freezer, 2)
    assert aioclient_mock.call_count == n + 1 and c.departure_refresh_at is None


async def test_departure_refresh_follows_walking_time_and_skips_a_bus_you_cannot_catch(
    hass, aioclient_mock, monkeypatch
):
    c = await _departure_setup(hass, aioclient_mock, monkeypatch)
    _fix(hass, 52.0836)  # about 400 m: about 286 s walking, 14:07 is too close already
    await hass.async_block_till_done()
    assert _local(c.departure_refresh_at) == "14:13:14"  # for the 14:20 bus
    _fix(hass, 52.0810)  # walked to about 110 m: the 14:07 bus is reachable again
    await hass.async_block_till_done()
    assert _local(c.departure_refresh_at) == "14:03:40"


async def test_no_departure_refresh_on_entry_only_after_the_window_or_after_leaving(
    hass, aioclient_mock, monkeypatch
):
    c = await _departure_setup(hass, aioclient_mock, monkeypatch)
    sel = eid(hass, "select", "zone_refresh")
    await hass.services.async_call("select", "select_option", {"entity_id": sel, "option": "on_entry"}, blocking=True)
    _fix(hass, 52.0810)
    await hass.async_block_till_done()
    assert c.departure_refresh_at is None  # 'On entry (once)' means once
    await hass.services.async_call(
        "select", "select_option", {"entity_id": sel, "option": "every_2_min"}, blocking=True
    )
    assert c.departure_refresh_at is not None
    stop = eid(hass, "select", "zone_stop_after")
    await hass.services.async_call("select", "select_option", {"entity_id": stop, "option": "10_min"}, blocking=True)
    _fix(hass, 52.0836)  # 400 m: the next reachable bus needs 14:13, after the 10-minute window
    await hass.async_block_till_done()
    assert c.departure_refresh_at is None
    _fix(hass, 52.0811)  # back near: 14:03 again
    await hass.async_block_till_done()
    assert c.departure_refresh_at is not None
    _fix(hass, 52.0900)  # gone: the planned refresh is cancelled
    await hass.async_block_till_done()
    assert c.departure_refresh_at is None


# ---------------------------------------------------------------- switch 'Refresh when departures are empty'
async def _empty_board(hass, freezer, c):
    """Let every departure leave (the fixture's last one is at 14:20) and run the empty check."""
    from datetime import timedelta  # noqa: PLC0415

    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    c._refresh_when_empty(dt_util.utcnow())
    assert c._had_departures
    freezer.tick(timedelta(hours=1))  # 15:00, still daytime
    c._refresh_when_empty(dt_util.utcnow())
    await hass.async_block_till_done()


async def test_refresh_when_empty_is_off_by_default_and_respects_the_schedule(
    hass, aioclient_mock, freezer, monkeypatch
):
    monkeypatch.setattr(coord_mod, "DAY_START_HOUR", 6)  # the real daytime window (conftest turns it off)
    monkeypatch.setattr(coord_mod, "DAY_END_HOUR", 22)
    e, c = await _fresh_setup(hass, aioclient_mock)
    sw = eid(hass, "switch", "refresh_when_empty")
    st = hass.states.get(sw)
    assert st.state == "off" and "explanation" in st.attributes and not c.refresh_when_empty
    await hass.services.async_call(
        "select", "select_option", {"entity_id": eid(hass, "select", "refresh_schedule"), "option": "daily"},
        blocking=True,
    )
    n = aioclient_mock.call_count
    await _empty_board(hass, freezer, c)
    assert aioclient_mock.call_count == n  # 'Daily' stays once a day
    diag = await async_get_config_entry_diagnostics(hass, e)
    assert diag["stops"][CODE]["settings"]["refresh_when_empty"] is False


async def test_refresh_when_empty_switch_on_refreshes_once_outside_a_visit(
    hass, aioclient_mock, freezer, monkeypatch
):
    monkeypatch.setattr(coord_mod, "DAY_START_HOUR", 6)  # the real daytime window (conftest turns it off)
    monkeypatch.setattr(coord_mod, "DAY_END_HOUR", 22)
    _, c = await _fresh_setup(hass, aioclient_mock)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": eid(hass, "switch", "refresh_when_empty")}, blocking=True
    )
    assert c.refresh_when_empty and not c.nearby
    n = aioclient_mock.call_count
    await _empty_board(hass, freezer, c)
    assert aioclient_mock.call_count == n + 1 and c.triggers[0]["trigger"] == "EMPT"
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    c._refresh_when_empty(dt_util.utcnow())  # still empty after the refresh: no loop
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == n + 1


async def test_refresh_when_empty_default_and_apply_to_existing(hass, aioclient_mock):
    from homeassistant.data_entry_flow import FlowResultType  # noqa: PLC0415

    from .test_integration import settings_input  # noqa: PLC0415

    e, c = await _fresh_setup(hass, aioclient_mock, default_refresh_when_empty=True)
    sw = eid(hass, "switch", "refresh_when_empty")
    assert hass.states.get(sw).state == "on" and c.refresh_when_empty  # the general default for new stops
    r = await hass.config_entries.options.async_init(e.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "settings"})
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], settings_input(defaults={"default_refresh_when_empty": False, "apply_existing": True})
    )
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert e.options["default_refresh_when_empty"] is False
    assert hass.states.get(eid(hass, "switch", "refresh_when_empty")).state == "off" and not c.refresh_when_empty
