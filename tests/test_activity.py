"""Persons per stop and the activity of the companion app."""
import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ovapi_bus_departures.activity import activity_sensor

from .test_integration import URL, _tz, entry, passes, setup  # noqa: F401 - _tz is a fixture

CODE, CODE2 = "99900421", "99900422"
LOC = {"lat": 52.08, "lon": 4.25}
NEAR = {"latitude": 52.0805, "longitude": 4.2505, "gps_accuracy": 10}
FAR = {"latitude": 52.2, "longitude": 5.4, "gps_accuracy": 10}


def phone(hass, name="telefoon", sensor="detected_activity"):
    """A phone with the companion app: a tracker and an activity sensor (with an entity id of its own)."""
    app = MockConfigEntry(domain="mobile_app", title=name)
    app.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=app.entry_id, identifiers={("mobile_app", name)})
    registry = er.async_get(hass)
    tracker = registry.async_get_or_create("device_tracker", "mobile_app", name, device_id=device.id, config_entry=app)
    registry.async_get_or_create("sensor", "mobile_app", f"hook_{name}_battery_level", device_id=device.id, config_entry=app)
    activity = registry.async_get_or_create(
        "sensor", "mobile_app", f"hook_{name}_{sensor}", device_id=device.id, config_entry=app,
        suggested_object_id=f"{name}_wat_doe_ik",
    )
    return tracker.entity_id, activity.entity_id


async def start(hass, aioclient_mock, stops=None, **options):
    for code in (CODE, CODE2):
        aioclient_mock.get(URL.format(code), json=passes(code))
    e = entry(stops or [{"tpc_codes": [CODE], "name": "K", **LOC}], **options)
    await setup(hass, e)
    return e, e.runtime_data.coordinators


async def move(hass, person, where, **attrs):
    hass.states.async_set(person, "not_home", {**where, **attrs})
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("sensor", "riding", "walking"),
    [("detected_activity", "on_bicycle", "on_foot"), ("activity", "Automotive", "Walking")],
)
async def test_riding_past_does_not_refresh_but_arriving_does(hass, aioclient_mock, sensor, riding, walking):
    tracker, activity = phone(hass, sensor=sensor)
    await move(hass, "person.anna", FAR, source=tracker)
    hass.states.async_set(activity, riding)
    _e, coordinators = await start(hass, aioclient_mock)
    c = coordinators[CODE]
    c.last_fetch_monotonic = -1e9  # not refreshed just now
    n = aioclient_mock.call_count
    await move(hass, "person.anna", NEAR, source=tracker)
    assert not c.nearby and aioclient_mock.call_count == n  # riding past
    assert c.nearest_entity == "person.anna" and c.nearest_m < 100  # the distance sensor still knows
    hass.states.async_set(activity, riding, {"confidence": 80})  # only an attribute changed
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == n
    hass.states.async_set(activity, walking)  # got off: now someone arrives, without a new position
    await hass.async_block_till_done()
    assert set(c.nearby) == {"person.anna"} and aioclient_mock.call_count == n + 1
    assert c.triggers[0]["trigger"] == "ZENT"
    hass.states.async_set(activity, riding)  # and leaves again
    await hass.async_block_till_done()
    assert not c.nearby


async def test_activity_unknown_or_missing_counts_as_before(hass, aioclient_mock):
    tracker, activity = phone(hass)
    hass.states.async_set(activity, "in_vehicle")
    await move(hass, "person.anna", NEAR, source=tracker)
    e, coordinators = await start(hass, aioclient_mock)
    c = coordinators[CODE]
    assert not c.nearby  # used as soon as the phone reports it
    for state in ("unknown", "unavailable", "tilting", "still"):
        hass.states.async_set(activity, state)
        await hass.async_block_till_done()
        assert set(c.nearby) == {"person.anna"}, state
        hass.states.async_set(activity, "in_vehicle")
        await hass.async_block_till_done()
    hass.config_entries.async_update_entry(e, options={**e.options, "ignore_activities": ["still"]})
    await hass.async_block_till_done()
    assert set(c.nearby) == {"person.anna"}
    await move(hass, "person.bob", NEAR)  # no phone with the companion app
    assert "person.bob" in c.nearby


async def test_the_phone_of_a_person_and_a_followed_tracker(hass):
    tracker, activity = phone(hass)
    hass.states.async_set("person.anna", "home", {"source": "device_tracker.router", "device_trackers": [tracker]})
    assert activity_sensor(hass, "person.anna") == activity and activity_sensor(hass, tracker) == activity
    assert activity_sensor(hass, "person.nobody") is None and activity_sensor(hass, "device_tracker.router") is None


async def test_persons_per_stop(hass, aioclient_mock):
    stops = [
        {"tpc_codes": [CODE], "name": "A", **LOC, "persons": ["person.bob"]},
        {"tpc_codes": [CODE2], "name": "B", **LOC},
    ]
    e, coordinators = await start(hass, aioclient_mock, stops, persons=["person.anna"])
    for person in ("person.anna", "person.bob", "person.carl"):
        await move(hass, person, NEAR)
    assert set(coordinators[CODE].nearby) == {"person.bob"} and set(coordinators[CODE2].nearby) == {"person.anna"}
    # an empty list of its own is everyone, whatever the general choice is
    everyone = [{**stops[0], "persons": []}, stops[1]]
    hass.config_entries.async_update_entry(e, options={**e.options, "stops": everyone})
    await hass.async_block_till_done()
    own = e.runtime_data.coordinators[CODE]
    assert set(own.nearby) == {"person.anna", "person.bob", "person.carl"}
    await move(hass, "person.dora", NEAR)
    assert "person.dora" in own.nearby and set(e.runtime_data.coordinators[CODE2].nearby) == {"person.anna"}
    # opting out: nobody, whoever comes near
    hass.config_entries.async_update_entry(e, options={**e.options, "stops": [{**stops[1], "follow": False}, stops[0]]})
    await hass.async_block_till_done()
    await move(hass, "person.anna", FAR)
    await move(hass, "person.anna", NEAR)
    assert e.runtime_data.coordinators[CODE2].nearby == {} and set(e.runtime_data.coordinators[CODE].nearby) == {"person.bob"}


async def test_only_the_extra_rush_hour_refreshes_skip_days_off(hass, aioclient_mock):
    from homeassistant.util import dt as dt_util

    _e, coordinators = await start(hass, aioclient_mock, workday_entity="binary_sensor.workday")
    c = coordinators[CODE]
    c.set_schedule("hourly_and_30_min_rush")
    hass.states.async_set("binary_sensor.workday", "off")
    n = aioclient_mock.call_count
    await c._async_scheduled_refresh(dt_util.now().replace(hour=7, minute=30))
    assert aioclient_mock.call_count == n and c.triggers[0]["result"] == "wday"
    await c._async_scheduled_refresh(dt_util.now().replace(hour=8, minute=0))
    assert aioclient_mock.call_count == n + 1
