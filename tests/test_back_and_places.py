"""Going back by clicking the progress line, and choosing a stop per town."""
import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from custom_components.ovapi_bus_departures.api import AddressNotFound
from custom_components.ovapi_bus_departures.const import DOMAIN

from .test_flow import HOME, MAIN, OTHER, _tz, configure, entry, install, more, ready, setup, zone  # noqa: F401

SETUP, GENERAL, SEARCH, _WHICH, STOP, SETTINGS, _DONE = range(7)


async def back(f, position):
    """What the script does: point the flow back, then fetch the screen."""
    flow = f.manager._progress[f.r["flow_id"]]
    assert flow.go_back(position)
    f.r = await f.manager.async_configure(f.r["flow_id"])
    return f.r["step_id"]


async def test_back_through_the_first_installation_keeps_what_was_filled_in(hass, ready):  # noqa: F811
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    f = await install(hass, persons=["person.anna"], radius=700)
    await f.send(query=HOME, more=more(radius=300))
    await f.send(stops=[OTHER])
    assert f.r["step_id"] == "refresh"
    assert await back(f, STOP) == "select_stop" and f.default("stops") == [OTHER]
    assert await back(f, SETUP) == "search" and f.default("location", "map")["radius"] == 300
    assert await back(f, GENERAL) == "general"
    assert f.default("persons") == ["person.anna"] and f.default("radius", "more") == 700
    flow = f.manager._progress[f.r["flow_id"]]
    assert "back=1" not in f.r["description_placeholders"]["stepper"]  # nowhere to go, so no button
    assert not flow.go_back(SETUP) and not flow.go_back(SETTINGS)  # the first screen; and never forward

    await f.send(persons=[], more={"radius": 700})  # and on again to the end
    await f.send(query=HOME, more=more())
    await f.send(stops=[OTHER])
    await f.send(use="custom", more={"follow": False})
    assert f.r["step_id"] == "custom" and "back=1" in f.r["description_placeholders"]["stepper"]
    assert await back(f, SETTINGS) == "refresh" and f.default("use") == "custom" and f.default("follow", "more") is False
    r = await f.send(use="routine", more={})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"]["stops"][0]["name"] == "Voorbeeldstad, Voorbeeldlaan to Noordstad"  # no '(NE)': not seen as a twin


async def _towns(hass, ready, monkeypatch):  # noqa: F811
    places = {52.5: "Zwolle", 52.2: "Utrecht", 52.3: ""}

    async def towns(points):
        return [places[lat] for lat, _lon in points]

    monkeypatch.setattr(ready, "async_towns", towns)
    e = entry([
        {"tpc_codes": [MAIN], "name": "Zwolle, Markt", "lat": 52.5, "lon": 6.1},
        {"tpc_codes": [OTHER], "name": "Utrecht CS", "lat": 52.2, "lon": 5.1},
        {"tpc_codes": ["99900421"], "name": "Zwolle, Bos", "lat": 52.5, "lon": 6.1},
        {"tpc_codes": ["99900422"], "name": "Ergens", "lat": 52.3, "lon": 5.1},
    ])
    await setup(hass, e)
    return e


async def test_edit_and_remove_per_town(hass, ready, monkeypatch, aioclient_mock):  # noqa: F811
    e = await _towns(hass, ready, monkeypatch)
    f = await configure(hass, e, "edit_stop")
    names = f.r["description_placeholders"]
    assert [names[f"place_{n}"] for n in (1, 2, 3)] == ["Utrecht (1)", "Zwolle (2)", "Other (1)"]
    options = [o["label"] for o in f.fields("place_2")["stop"].config["options"]]
    assert options == ["Zwolle, Bos", "Zwolle, Markt"]
    await f.send(place_1={}, place_2={}, place_3={})
    assert f.r["errors"] == {"base": "choose_stop"}
    await f.send(place_1={"stop": OTHER}, place_2={"stop": MAIN}, place_3={})
    assert f.r["errors"] == {"base": "one_stop"}
    await f.send(place_1={}, place_2={"stop": MAIN}, place_3={})
    assert f.r["step_id"] == "edit_details" and f.default("name") == "Zwolle, Markt"

    assert await back(f, STOP) == "edit_stop"
    assert await back(f, SETUP) == "init" and f.r["type"] is FlowResultType.MENU
    await f.send(next_step_id="marker")
    assert f.r["step_id"] == "edit_stop"  # asks again which stop
    assert await back(f, SETUP) == "init"

    await f.send(next_step_id="remove_stops")
    r = await f.send(place_1={"remove": [OTHER]}, place_2={"remove": [MAIN]}, place_3={"remove": []})
    assert r["reason"] == "stops_removed" and "2 stops removed" in r["description_placeholders"]["success"]
    assert [s["name"] for s in e.options["stops"]] == ["Zwolle, Bos", "Ergens"]
    await hass.async_block_till_done()  # the entry reloads after a change


async def test_towns_from_the_stop_file(hass, ready):  # noqa: F811
    assert await ready.async_towns([(52.0801, 4.2501), (53.4, 6.2)]) == ["Voorbeeldstad", ""]
    ready.index_path.unlink()
    assert await ready.async_towns([(52.0801, 4.2501)]) == [""]


@pytest.mark.parametrize("admin", [True, False])
async def test_the_click_on_the_progress_line(hass, ready, hass_client, hass_admin_user, admin):  # noqa: F811
    assert await async_setup_component(hass, "http", {})
    f = await install(hass)
    await f.send(query=HOME, more=more())
    assert f"flow={f.r['flow_id']}" in f.r["description_placeholders"]["stepper"]
    client = await hass_client()
    url = f"/api/{DOMAIN}/flow/{f.r['flow_id']}/back"
    if not admin:
        hass_admin_user.groups = []
        assert (await client.post(url, json={"position": 0})).status == 401
        return
    assert (await client.post(url, json={})).status == 400
    assert (await client.post(url.replace(f.r["flow_id"], "x"), json={"position": 0})).status == 404
    answer = await client.post(url, json={"position": SEARCH})
    assert await answer.json() == {"path": f"config/config_entries/flow/{f.r['flow_id']}"}
    f.r = await f.manager.async_configure(f.r["flow_id"])
    assert f.r["step_id"] == "search"


@pytest.fixture
def lookups(ready, monkeypatch):  # noqa: F811
    """PDOK with one address, and the places that were searched around."""
    seen = []

    async def candidates(lat, lon, radius, *args):
        seen.append((lat, lon, radius))
        return [], []

    async def locate(text):
        if text == "Stil":
            raise TimeoutError
        if text != "Dorpsplein 1":
            raise AddressNotFound(text)
        return 52.3, 4.8, "Dorpsplein 1", "adres"

    async def address(lat, lon):
        return {52.09: "Zijstraat 4, Dorp", 52.08: HOME}.get(lat)

    monkeypatch.setattr(ready, "async_candidates", candidates)
    monkeypatch.setattr(ready, "async_locate", locate)
    monkeypatch.setattr(ready, "async_address", address)
    return seen


def flow_of(f):
    return f.manager._progress[f.r["flow_id"]]


async def test_a_typed_address_moves_the_pin(hass, ready, lookups):  # noqa: F811
    hass.config.language = "nl"
    f = await install(hass)
    answer = await flow_of(f).async_follow(" Dorpsplein 1 ")
    assert answer == {"latitude": 52.3, "longitude": 4.8, "message": "📍 Dorpsplein 1"}
    assert "Niet gevonden: ‘Nergens’" in (await flow_of(f).async_follow("Nergens"))["message"]
    assert "nu niet" in (await flow_of(f).async_follow("Stil"))["message"]
    assert "TPC" in (await flow_of(f).async_follow("50420400"))["message"]
    assert await flow_of(f).async_follow("") == {"message": ""}
    home = await flow_of(f).async_follow(HOME)
    assert (home["latitude"], home["longitude"]) == (hass.config.latitude, hass.config.longitude)
    stop = await flow_of(f).async_follow("Voorbeeldweg")  # a stop from the stop file, no address needed
    assert "latitude" in stop and stop["message"] == "📍 Voorbeeldweg, Voorbeeldstad"

    # the pin follows the text, so the text counts; also when the last text was not looked up yet
    await f.send(query="Dorpsplein 1", map=zone(52.3, 4.8, 500), more=more(radius=500))
    assert lookups[-1][:2] == (52.3, 4.8)


async def test_a_moved_pin_changes_the_address(hass, ready, lookups):  # noqa: F811
    hass.config.language = "nl"
    f = await install(hass)
    assert await flow_of(f).async_follow(HOME, (52.09, 4.26)) == {"query": "Zijstraat 4, Dorp"}
    await f.send(query="Zijstraat 4, Dorp", map=zone(52.09, 4.26, 500), more=more(radius=500))
    assert lookups[-1] == (52.09, 4.26, 500)  # exactly where the pin is, not where the address is
    assert f.r["step_id"] == "search" and f.r["errors"] == {"base": "no_stops"}
    # the same place once more, also after going back
    flow_of(f)._searched = None
    await f.send(query="Zijstraat 4, Dorp", map={"location": f.default("location", "map")}, radius=900, more={})
    assert lookups[-1][:2] == (52.09, 4.26)

    # no address nearby (a park, the sea): the field says so and the pin still counts
    f = await install(hass)
    assert await flow_of(f).async_follow(HOME, (52.5, 4.1)) == {"query": "Plek op de kaart"}
    await f.send(query="Plek op de kaart", map=zone(52.5, 4.1, 500), more=more(radius=500))
    assert lookups[-1][:2] == (52.5, 4.1)

    # typed something else after moving the pin, and searched before the map could follow: the text counts
    f = await install(hass)
    await flow_of(f).async_follow(HOME, (52.09, 4.26))
    await f.send(query="Dorpsplein 1", map=zone(52.09, 4.26, 500), more=more(radius=500))
    assert lookups[-1][:2] == (52.3, 4.8)
    assert await flow_of(f).async_follow("Dorpsplein 1") is not None


async def test_the_address_for_following(hass, ready, lookups, hass_client, hass_admin_user):  # noqa: F811
    assert await async_setup_component(hass, "http", {})
    f = await install(hass)
    client = await hass_client()
    url = f"/api/{DOMAIN}/flow/{f.r['flow_id']}/follow"
    answer = await client.post(url, json={"query": "Dorpsplein 1"})
    assert answer.status == 200 and (await answer.json())["latitude"] == 52.3
    answer = await client.post(url, json={"query": HOME, "latitude": 52.09, "longitude": 4.26})
    assert await answer.json() == {"query": "Zijstraat 4, Dorp"}
    for wrong in ({}, {"query": "x", "latitude": 100, "longitude": 4}, {"query": "x", "latitude": "a", "longitude": 4}, []):
        assert (await client.post(url, json=wrong)).status == 400
    assert (await client.post(url.replace(f.r["flow_id"], "x"), json={"query": "x"})).status == 404
    assert await back(f, GENERAL) == "general"
    assert (await client.post(url, json={"query": "Dorpsplein 1"})).status == 404  # another screen is open
    hass_admin_user.groups = []
    assert (await client.post(url, json={"query": "Dorpsplein 1"})).status == 401


async def test_the_progress_line_is_only_there_while_adding_a_stop(hass, ready):  # noqa: F811
    e = entry([{"tpc_codes": [OTHER], "name": "K", "lat": 52.0801, "lon": 4.2501}])
    await setup(hass, e)

    def line(result):
        return "blank.svg" not in result["description_placeholders"]["stepper"]

    f = await configure(hass, e, "settings")
    assert not line(f.r) and "&amp;step=en_5&amp;flow=" in f.r["description_placeholders"]["stepper"]
    assert f.r["description_placeholders"]["stepper"].startswith("<audio><img ")  # takes no room on the screen
    r = await f.send(follow={"persons": []}, presence={}, workdays={}, display={}, protection={})
    assert r["reason"] == "settings_saved" and not line(r)
    for step in ("edit_stop", "marker", "remove_stops"):
        assert not line((await configure(hass, e, step)).r)
    f = await configure(hass, e, "search")
    assert line(f.r)
    await f.send(query=HOME, more=more())
    await f.send(stops=[MAIN])
    assert line(f.r)
    r = await f.send(use="routine", more={})
    assert r["reason"] == "stops_added" and line(r)
