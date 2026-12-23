"""The stops per province, with a counter that stays right."""
import re

import pytest
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.ovapi_bus_departures import groups
from custom_components.ovapi_bus_departures.const import DOMAIN

from .helpers import find_device
from .test_integration import _tz, entry, passes, setup  # noqa: F401 - _tz is a fixture

UTRECHT, AMSTERDAM, LELYSTAD = (52.09, 5.12), (52.37, 4.9), (52.51, 5.47)


def stop(code, place, **more):
    return {"tpc_codes": [code], "name": f"Halte {code}", "lat": place[0], "lon": place[1], **more}


def titles(e):
    return sorted(s.title for s in e.subentries.values())


def snapshot(hass, e):
    return {x.id: x.entity_id for x in er.async_entries_for_config_entry(er.async_get(hass), e.entry_id)}


def group_of(hass, e, code):
    device = find_device(hass, code)
    inside = {x.config_subentry_id for x in er.async_entries_for_device(er.async_get(hass), device.id, True)}
    assert inside == {device.config_subentry_id}  # the entities are always in the group of their device
    return e.subentries[device.config_subentry_id].unique_id if device.config_subentry_id else None


@pytest.fixture
def live(aioclient_mock):
    aioclient_mock.get(re.compile(r"https://v0\.ovapi\.nl/tpc/.*"), json=passes("99900421"))


@pytest.mark.parametrize(("place", "name"), [
    (UTRECHT, "Utrecht"), (AMSTERDAM, "Noord-Holland"), (LELYSTAD, "Flevoland"), ((53.22, 6.57), "Groningen"),
    ((53.2, 5.8), "Fryslân"), ((52.99, 6.56), "Drenthe"), ((52.51, 6.09), "Overijssel"), ((51.98, 5.91), "Gelderland"),
    ((52.08, 4.31), "Zuid-Holland"), ((51.5, 3.61), "Zeeland"), ((51.69, 5.3), "Noord-Brabant"),
    ((50.85, 5.69), "Limburg"), ((53.08, 4.8), "Noord-Holland"), ((53.45, 5.77), "Fryslân"),
    ((52.107, 4.262), "Zuid-Holland"),  # on the coast
    ((51.22, 4.4), None), ((52.52, 13.4), None),  # Antwerp, Berlin
])
def test_province_of_a_position(place, name):
    assert groups.province_at(*place) == name


def test_the_borders_file_is_complete():
    borders = groups._borders()
    assert len(borders) == 12 and all(ring[0] == ring[-1] for rings in borders.values() for ring in rings)


async def test_existing_stops_move_without_losing_anything(hass, live, monkeypatch):
    async def nothing(*args):
        return {}

    e = entry([stop("99900421", UTRECHT), stop("99900422", AMSTERDAM)])
    with monkeypatch.context() as old:  # as set up by a version without groups
        old.setattr("custom_components.ovapi_bus_departures.async_group_stops", nothing)
        await setup(hass, e)
    registry, devices = er.async_get(hass), dr.async_get(hass)
    device = find_device(hass, "99900421")
    room = ar.async_get(hass).async_create("Hal")
    devices.async_update_device(device.id, area_id=room.id, name_by_user="Mijn halte")
    own = registry.async_get_entity_id("sensor", DOMAIN, "99900421_departures")
    registry.async_update_entity(own, new_entity_id="sensor.mijn_bus", name="Mijn bus")
    assert device.config_subentry_id is None and not e.subentries
    before = snapshot(hass, e)

    assert await hass.config_entries.async_reload(e.entry_id)
    await hass.async_block_till_done()
    assert titles(e) == ["Noord-Holland (1)", "Utrecht (1)"]
    assert (group_of(hass, e, "99900421"), group_of(hass, e, "99900422")) == ("Utrecht", "Noord-Holland")
    assert snapshot(hass, e) == before
    moved = find_device(hass, "99900421")
    assert (moved.id, moved.area_id, moved.name_by_user) == (device.id, room.id, "Mijn halte")
    assert registry.async_get("sensor.mijn_bus").name == "Mijn bus" and hass.states.get("sensor.mijn_bus")

    ids = set(e.subentries)
    assert await hass.config_entries.async_reload(e.entry_id)  # nothing changes the next time
    await hass.async_block_till_done()
    assert snapshot(hass, e) == before and set(e.subentries) == ids


async def test_the_counter_follows_adding_and_removing(hass, live):
    e = entry([stop("99900421", UTRECHT)])
    await setup(hass, e)
    assert titles(e) == ["Utrecht (1)"]

    async def change(*stops):
        hass.config_entries.async_update_entry(e, options={**e.options, "stops": list(stops)})
        await hass.async_block_till_done()

    a, b, c = stop("99900421", UTRECHT), stop("99900422", UTRECHT), stop("99900423", LELYSTAD)
    await change(a, b, c)
    assert titles(e) == ["Flevoland (1)", "Utrecht (2)"]
    await change(a, b)
    assert titles(e) == ["Utrecht (2)"] and find_device(hass, "99900423") is None  # no empty group stays
    assert find_device(hass, "99900421") and find_device(hass, "99900422")
    await change(b)
    assert titles(e) == ["Utrecht (1)"] and group_of(hass, e, "99900422") == "Utrecht"


async def test_a_group_with_a_name_of_your_own(hass, live):
    e = entry([stop("99900421", UTRECHT), stop("99900422", UTRECHT)])
    await setup(hass, e)
    group = next(iter(e.subentries.values()))
    hass.config_entries.async_update_subentry(e, group, title="Thuis")
    await hass.async_block_till_done()
    assert titles(e) == ["Thuis (2)"]
    assert await hass.config_entries.async_reload(e.entry_id)
    await hass.async_block_till_done()
    assert titles(e) == ["Thuis (2)"]


async def test_deleting_a_province_deletes_its_stops_only(hass, live):
    e = entry([stop("99900421", UTRECHT), stop("99900422", AMSTERDAM), stop("99900423", AMSTERDAM)])
    await setup(hass, e)
    gone = next(s.subentry_id for s in e.subentries.values() if s.unique_id == "Noord-Holland")
    hass.config_entries.async_remove_subentry(e, gone)
    await hass.async_block_till_done()
    assert [s["tpc_codes"] for s in e.options["stops"]] == [["99900421"]] and titles(e) == ["Utrecht (1)"]
    assert find_device(hass, "99900421") and not find_device(hass, "99900422") and not find_device(hass, "99900423")


async def test_without_a_known_position_a_stop_stays_where_it_is(hass, live):
    e = entry([stop("99900421", UTRECHT), {"tpc_codes": ["99900422"], "name": "X"}, stop("99900423", (51.22, 4.4))])
    await setup(hass, e)
    assert group_of(hass, e, "99900421") == "Utrecht" and group_of(hass, e, "99900423") is None  # abroad: no province
    before = snapshot(hass, e)
    places = {"99900421": None, "99900422": None, "99900423": None}
    found = await groups.async_group_stops(hass, e, places)
    assert set(found) >= {"99900421"} and snapshot(hass, e) == before
