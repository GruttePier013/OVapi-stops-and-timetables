"""The config and options flow, screen by screen (OVapi, PDOK and NDOV Loket mocked)."""
import hashlib
import json
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.ovapi_bus_departures import chb, flow_view
from custom_components.ovapi_bus_departures.api import get_api
from custom_components.ovapi_bus_departures.const import DOMAIN
from custom_components.ovapi_bus_departures.schedules import fires_at

from .chb_data import chb_xml, gz, psa_xml
from .helpers import find_device
from .test_integration import (  # noqa: F401 - _tz is a fixture
    URL,
    _isolate_cache,
    _mock_live,
    _mock_ndov,
    _tz,
    entry,
    passes,
    settings_input,
    setup,
)

HOME = "Voorbeeldlaan 3, Voorbeeldstad"
MAIN, OTHER, NEXT = "99900411", "99900412", "82000101"  # both directions of one stop, and the stop around the corner
INTEGRATION = Path(__file__).parent.parent / "custom_components" / DOMAIN


@pytest.fixture
async def ready(hass, aioclient_mock, tmp_path, monkeypatch):
    """Home next to the example stops, a fresh stop file, and OVapi with live departures."""
    api = _isolate_cache(hass, tmp_path)
    (tmp_path / "c.gz").write_bytes(gz(chb_xml()))
    (tmp_path / "p.gz").write_bytes(gz(psa_xml()))
    chb.build_index(tmp_path / "c.gz", tmp_path / "p.gz", api.index_path, source_date="2026-10-01")
    _mock_live(aioclient_mock)
    await hass.config.async_update(latitude=52.08, longitude=4.25)

    async def address(lat, lon):
        return HOME

    monkeypatch.setattr(api, "async_address", address)
    return api


class Flow:
    """Drives a flow and waits for the progress screens."""

    stop_at_summary = stop_at_lines = False

    def __init__(self, hass, manager):
        self.hass, self.manager, self.phases, self.r = hass, manager, [], None

    async def _settle(self):
        for _ in range(12):
            if self.r["type"] is FlowResultType.SHOW_PROGRESS:
                self.phases.append(self.r["progress_action"])
                await self.hass.async_block_till_done()
            elif self.r["type"] is not FlowResultType.SHOW_PROGRESS_DONE:
                break
            self.r = await self.manager.async_configure(self.r["flow_id"])
        return self.r

    async def start(self, *args, **kwargs):
        self.r = await self.manager.async_init(*args, **kwargs)
        return await self._settle()

    async def send(self, **user_input):
        if self.r["step_id"] == "search":  # the browser always sends the section with the map
            user_input.setdefault("map", {})
            radius = user_input.get("more", {}).pop("radius", None)
            if radius and not user_input["map"]:  # another distance: the circle on the map was dragged
                user_input["map"] = {"location": {**self.default("location", "map"), "radius": radius}}
        self.r = await self.manager.async_configure(self.r["flow_id"], user_input)
        await self._settle()
        if self.r.get("step_id") == "lines" and not self.stop_at_lines:  # keep all lines
            self.r = await self.manager.async_configure(self.r["flow_id"], self.all_lines())
        if self.r.get("step_id") == "summary" and not self.stop_at_summary:  # press 'Add' and keep what it showed
            shown = self.r["description_placeholders"]
            self.r = await self.manager.async_configure(self.r["flow_id"], {})
            self.r = {**self.r, "description_placeholders": {**shown, **self.r["description_placeholders"]}}
        return self.r

    def all_lines(self):
        """What the browser sends when nothing was changed on the screen with the lines."""
        fields = [str(k) for k in self.fields()]
        return {k: {"lines": self.default("lines", k)} for k in fields} if fields != ["lines"] else {"lines": self.default("lines")}

    def fields(self, part=None):
        schema = self.r["data_schema"].schema
        return schema[part].schema.schema if part else schema

    def default(self, name, part=None):
        key = next(k for k in self.fields(part) if str(k) == name)
        return key.default()

    def suggested(self, name):
        return next(k for k in self.fields() if str(k) == name).description["suggested_value"]


async def install(hass, **general):
    f = Flow(hass, hass.config_entries.flow)
    await f.start(DOMAIN, context={"source": "user"})
    assert f.r["step_id"] == "general"
    await f.send(persons=general.pop("persons", []), more={"radius": 500, **general})
    assert f.r["step_id"] == "search"
    return f


async def configure(hass, e, step):
    f = Flow(hass, hass.config_entries.options)
    await f.start(e.entry_id)
    assert f.r["type"] is FlowResultType.MENU
    await f.send(next_step_id=step)
    return f


def more(**over):
    return {"radius": 250, **over}


def zone(latitude, longitude, radius):
    """What the map sends after moving the pin or the circle."""
    return {"location": {"latitude": latitude, "longitude": longitude, "radius": radius}}


def state(hass, platform, key, code=MAIN):
    return hass.states.get(er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{code}_{key}")).state


# ---------------------------------------------------------------- first installation
async def test_first_installation_from_start_to_summary(hass, ready):
    hass.config.language = "nl"
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    f = Flow(hass, hass.config_entries.flow)
    await f.start(DOMAIN, context={"source": "user"})
    assert f.r["step_id"] == "general" and [str(k) for k in f.fields()] == ["persons", "more"]
    assert [str(k) for k in f.fields("more")] == ["radius", "ignore_activities"]
    assert f.default("persons") == ["everyone"]  # a choice on the screen: no names are filled in
    assert f.default("ignore_activities", "more") == ["in_vehicle", "on_bicycle"]
    await f.send(persons=["person.anna"], more={"radius": 400})

    assert f.r["step_id"] == "search" and [str(k) for k in f.fields()] == ["query", "map", "more"]
    assert [str(k) for k in f.fields("more")] == ["modes", "refresh_ndov"]  # the circle on the map is the distance
    assert f.suggested("query") == HOME and f.default("modes", "more") == ["bus", "tram", "metro", "boat"]
    intro = f.r["description_placeholders"]["intro"]
    assert "500 m" in intro and "van je Home Assistant-adres" in intro

    await f.send(query=HOME, more=more())
    assert f.r["step_id"] == "select_stop"
    options = {o["value"]: o["label"] for o in f.fields()["stops"].config["options"]}
    # no timetable in this test: the lines are known after choosing, so OVapi is not asked about every stop
    assert options[MAIN] == "Voorbeeldlaan · ZW ↙ · lijnen volgen na je keuze" and f.default("stops") == []
    assert f.r["description_placeholders"]["notices"] == "" and "hidden" not in {str(k) for k in f.fields()}
    await f.send(stops=[])
    assert f.r["errors"] == {"base": "no_selection"}

    await f.send(stops=[OTHER])
    assert f.r["step_id"] == "refresh"
    assert [str(k) for k in f.fields()] == ["use", "more"]
    assert f.default("follow", "more") is True and f.default("use") == "routine"
    labels = [o["label"] for o in f.fields()["use"].config["options"]]
    assert labels[0] == "📅 Dagelijkse routine: Rondom huis, naar werk of school. In de spits wordt iedere 30 min OV-api aangeroepen." and len(labels) == 4
    assert f.default("persons", "more") == ["person.anna"] and "Specificeer" in f.r["description_placeholders"]["following"]
    r = await f.send(use="routine", more={"follow": True})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    summary, heading = (r["description_placeholders"][k] for k in ("summary", "heading"))
    assert "flow/marker.svg" in heading and "richting" not in heading
    assert "1 halte is toegevoegd" in r["description_placeholders"]["success"] and "1 halte in de provincie Zuid-Holland." in r["description_placeholders"]["success"]
    assert "🚌\u00a074" in summary and "✅ Zone-nadering" in summary and "✅ Elke 30 min (06–09 en 16–19 uur)" in summary and "Dagelijkse routine" in summary
    assert "Anna</code>" in summary and "Zoneradius</font></td><td>400 meter<" in summary and "Activiteit</font></td><td><code>🚶 Lopen</code>" in summary and "voertuig" not in summary and "\n" not in summary
    stop = r["data"]["stops"][0]
    assert stop["tpc_codes"] == [OTHER] and "persons" not in stop and "follow" not in stop
    assert r["options"]["persons"] == ["person.anna"] and r["options"]["default_radius"] == 400
    assert r["options"]["stale_hours"] == 1
    assert r["options"]["minute_updates"] is False
    await hass.async_block_till_done()
    assert state(hass, "select", "refresh_schedule", OTHER) == "every_30_min_rush"
    assert state(hass, "number", "proximity_radius", OTHER) == "400"
    assert state(hass, "switch", "refresh_on_approach", OTHER) == "on"


async def test_progress_line_moves_with_the_screens(hass, ready):
    hass.config.language = "nl"
    f = Flow(hass, hass.config_entries.flow)
    await f.start(DOMAIN, context={"source": "user"})
    seen = [f.r]
    seen.append(await f.send(persons=[], more={"radius": 500}))
    seen.append(await f.send(query="", map=zone(52.0802, 4.2501, 250), more=more()))
    seen.append(await f.send(stops=[MAIN]))
    seen.append(await f.send(use="routine", more={}))
    steps = [re.search(r"flow/nl_(\d)\.svg", r["description_placeholders"]["stepper"])[1] for r in seen]
    assert steps == ["0", "1", "3", "4", "6"]
    for lang in ("nl", "en"):
        for i in range(7):
            assert (INTEGRATION / "static" / "flow" / f"{lang}_{i}.svg").is_file()
    assert "en_2.svg" in flow_view.stepper("en", 2)


async def test_the_stop_file_is_fetched_first_with_one_progress_ring(hass, aioclient_mock, tmp_path):
    api = _isolate_cache(hass, tmp_path)
    _mock_ndov(aioclient_mock)
    f = Flow(hass, hass.config_entries.flow)
    await f.start(DOMAIN, context={"source": "user"})
    assert set(f.phases) <= {"download"} and f.r["step_id"] == "general"
    assert await api.async_chb_state() == "fresh" and not (tmp_path / "chb.xml.gz").exists()


async def test_failed_download_is_no_dead_end(hass, aioclient_mock, tmp_path):
    api = _isolate_cache(hass, tmp_path)
    aioclient_mock.get("https://data.ndovloket.nl/haltes/", status=503)
    _mock_live(aioclient_mock)
    f = await install(hass)
    assert f.suggested("query") == "Neude, Utrecht"  # no home address: an example
    await f.send(query="", more=more())
    assert f.r["step_id"] == "search" and f.r["errors"] == {"base": "chb_failed"}
    # an outdated stop file is still used
    (tmp_path / "c.gz").write_bytes(gz(chb_xml()))
    chb.build_index(tmp_path / "c.gz", None, api.index_path)
    old = time.time() - 30 * 24 * 3600
    os.utime(api.index_path, (old, old))
    await f.send(query="voorbeeldlaan", more=more())
    assert f.r["step_id"] == "select_stop"


async def test_pictures_are_there_before_the_integration_is_set_up(hass, ready):
    from unittest.mock import AsyncMock, MagicMock, patch

    from custom_components.ovapi_bus_departures.static_files import REGISTERED

    hass.data.pop(REGISTERED, None)
    http = MagicMock(async_register_static_paths=AsyncMock())
    with patch.object(hass, "http", http, create=True):
        f = Flow(hass, hass.config_entries.flow)
        await f.start(DOMAIN, context={"source": "user"})
        f = Flow(hass, hass.config_entries.flow)
        await f.start(DOMAIN, context={"source": "user"})
    http.async_register_static_paths.assert_awaited_once()  # a second time would be an error


async def test_progress_screen_only_for_work_that_takes_time(hass, ready, monkeypatch):
    import asyncio

    from custom_components.ovapi_bus_departures import config_flow

    f = await install(hass)
    await f.send(query="", more=more())
    assert f.phases == [] and f.r["step_id"] == "select_stop"  # quick: no progress screen that could hang
    real = ready.async_candidates

    answer = asyncio.Event()  # the clock stands still in these tests, so no real waiting

    async def slow(*args, **kwargs):
        await answer.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(ready, "async_candidates", slow)
    monkeypatch.setattr(config_flow, "PROGRESS_AFTER_S", -1)  # 0 would never pass on a clock that stands still
    monkeypatch.setattr(config_flow, "PROGRESS_SETTLE_S", 0)
    f = await install(hass)
    f.r = await f.manager.async_configure(f.r["flow_id"], {"query": "", "map": {}, "more": {}})
    assert f.r["type"] is FlowResultType.SHOW_PROGRESS and f.r["progress_action"] == "find"
    answer.set()
    await f._settle()
    assert f.r["step_id"] == "select_stop"


# ---------------------------------------------------------------- the search field
async def test_home_address_unknown_shows_the_example(hass, ready, monkeypatch):
    async def nothing(lat, lon):
        return None

    monkeypatch.setattr(ready, "async_address", nothing)
    f = await install(hass)
    # only PDOK does not answer: the home position itself is known
    assert f.suggested("query") == "Home" and "Home Assistant" in f.r["description_placeholders"]["intro"]
    assert f.default("location", "map")["latitude"] == 52.08

    await hass.config.async_update(latitude=51.22, longitude=4.4)  # Antwerp
    f = await install(hass)
    assert f.suggested("query") == "Neude, Utrecht" and "Home Assistant" not in f.r["description_placeholders"]["intro"]
    shown = f.default("location", "map")  # the map shows the example too, not the home abroad
    assert (round(shown["latitude"], 2), round(shown["longitude"], 2)) == (52.09, 5.12)


async def test_position_that_was_never_set_is_not_looked_up(hass, ready, monkeypatch):
    async def fail(lat, lon):
        raise AssertionError("must not be called")

    monkeypatch.setattr(ready, "async_address", fail)
    await hass.config.async_update(latitude=52.3731339, longitude=4.8903147)
    assert (await install(hass)).suggested("query") == "Neude, Utrecht"


async def test_stop_name_and_which_stop(hass, ready, monkeypatch):
    f = await install(hass)
    await f.send(query="voorbeeldweg", more=more())
    assert f.r["step_id"] == "select_stop"  # one stop with this name: straight to the results
    assert f.default("stops") == [] or len(f.fields()["stops"].config["options"]) == 1

    f = await install(hass)
    await f.send(query="voorbeeld", more=more())
    assert f.r["step_id"] == "which_stop" and f.r["description_placeholders"]["count"] == "2"
    labels = [o["label"] for o in f.fields()["stop"].config["options"]]
    assert labels == ["🚌 Voorbeeldlaan, Voorbeeldstad", "🚌 Voorbeeldweg, Voorbeeldstad"]
    await f.send(stop="1")
    assert f.r["step_id"] == "select_stop"


async def test_address_town_and_typo(hass, ready, monkeypatch):
    kinds = {"Dorpsplein 1": "adres", "Voorbeeldstad": "woonplaats"}

    async def locate(text):
        if text == "Dorpsplen 1":
            return 52.08, 4.25, "Dorpsplein 1", "adres"
        return 52.08, 4.25, text, kinds[text]

    monkeypatch.setattr(ready, "async_locate", locate)
    f = await install(hass)
    await f.send(query="Dorpsplein 1", more=more())
    assert f.r["step_id"] == "select_stop"
    f = await install(hass)
    await f.send(query="Dorpsplen 1", more=more())  # a typo: first show what it became
    assert f.r["step_id"] == "search" and f.suggested("query") == "Dorpsplein 1"
    assert "Dorpsplen 1" in f.r["description_placeholders"]["intro"]
    await f.send(query="Dorpsplein 1", more=more())
    assert f.r["step_id"] == "select_stop"
    f = await install(hass)
    await f.send(query="Voorbeeldstad", more=more())  # a town: point out where
    assert f.r["step_id"] == "search" and f.fields()["map"].options["collapsed"] is False
    assert f.default("location", "map")["radius"] == 500 and not f.r["errors"]
    intro = f.r["description_placeholders"]["intro"]
    assert "whole town" in intro and "Home Assistant address" not in intro
    await f.send(query="Voorbeeldstad", more=more(radius=500))  # around the centre is fine as well
    assert f.r["step_id"] == "select_stop"


async def test_nothing_found_still_offers_the_map(hass, ready, monkeypatch):
    from custom_components.ovapi_bus_departures.api import AddressNotFound

    async def locate(text):
        raise AddressNotFound(text)

    monkeypatch.setattr(ready, "async_locate", locate)
    f = await install(hass)
    await f.send(query="Nergens [x]", more=more())
    assert f.r["errors"] == {"base": "place_not_found"}
    assert [str(k) for k in f.fields()] == ["query", "map", "more"]
    assert "map" not in {str(k) for k in f.fields("more")}
    assert f.r["description_placeholders"]["query"] == r"Nergens \[x\]"
    await f.send(query="Nergens", map=zone(53.4, 6.2, 250), more=more())  # in the sea; the map wins from the text
    assert f.r["step_id"] == "search" and f.r["errors"] == {"base": "no_stops"}
    assert f.r["description_placeholders"]["radius"] == "250"


async def test_nothing_nearby_offers_to_search_twice_as_far(hass, ready, monkeypatch):
    hass.config.language = "nl"
    seen = []
    real = ready.async_candidates

    async def candidates(lat, lon, radius, *args):
        seen.append((lat, lon, radius))
        return await real(lat, lon, radius, *args) if radius >= 1500 else []

    monkeypatch.setattr(ready, "async_candidates", candidates)
    f = await install(hass)
    await f.send(query="", map=zone(52.0805, 4.2505, 500), more=more())
    assert f.r["errors"] == {"base": "no_stops"} and f.r["description_placeholders"]["radius"] == "500"
    assert [str(k) for k in f.fields()] == ["query", "radius", "map", "more"] and f.default("radius") == 1000
    assert "radius" not in {str(k) for k in f.fields("more")}
    assert "500" not in f.r["description_placeholders"]["intro"]
    await f.send(query=f.suggested("query"), radius=1000, more={})  # the place from the map stays
    assert seen[-1] == (52.0805, 4.2505, 1000) and f.default("radius") == 2000
    await f.send(query=f.suggested("query"), radius=1500, more={})  # another distance than the one offered
    assert seen[-1] == (52.0805, 4.2505, 1500) and f.r["step_id"] == "select_stop"


def asked(aioclient_mock):
    """The codes OVapi was asked about, per request."""
    return [url.path.rsplit("/", 1)[-1].split(",") for _method, url, *_rest in aioclient_mock.mock_calls if "ovapi" in url.host]


async def test_ovapi_is_only_asked_about_the_chosen_stops(hass, ready, aioclient_mock):
    e = entry([])
    await setup(hass, e)
    f = Flow(hass, hass.config_entries.options)
    await f.start(e.entry_id)
    await f.send(query="", more=more())
    assert len(f.fields()["stops"].config["options"]) > 3 and asked(aioclient_mock) == []
    await f.send(stops=[OTHER])
    assert f.r["step_id"] == "refresh" and asked(aioclient_mock) == [[OTHER]]
    assert f.manager._progress[f.r["flow_id"]].go_back(flow_view.SEARCH)  # back to searching: the answer is still there
    f.r = await f.manager.async_configure(f.r["flow_id"])
    await f.send(query="", more=more())
    options = {o["value"]: o["label"] for o in f.fields()["stops"].config["options"]}
    assert options[OTHER] == "Voorbeeldlaan, towards Noordstad · line 🚌\u00a074"
    await f.send(stops=[OTHER])
    assert f.r["step_id"] == "refresh" and asked(aioclient_mock) == [[OTHER]]


@pytest.mark.parametrize("first", [True, False])
async def test_choose_the_lines_while_adding(hass, ready, first):
    """In the first setup and later on: which lines of the chosen stops do you want to see?"""
    hass.config.language = "nl"
    if first:
        f = await install(hass)
    else:
        e = entry([])
        await setup(hass, e)
        f = Flow(hass, hass.config_entries.options)
        await f.start(e.entry_id)
    f.stop_at_lines = True
    await f.send(query="", more=more())
    await f.send(stops=[MAIN])
    assert f.r["step_id"] == "lines" and "nl_3.svg" in f.r["description_placeholders"]["stepper"]
    options = {o["value"]: o["label"] for o in f.fields()["lines"].config["options"]}
    way = "Voorbeeldlaan, richting Station Centraal, Voorbeeldstad, Voorbeeldstad Centrum: "
    assert {line: label.removeprefix(way) for line, label in options.items()} == {
        "34": "🚌\u00a034 → Voorbeeldstad", "73": "🚌\u00a073 → Voorbeeldstad Centrum", "74": "🚌\u00a074 → Station Centraal",
    }
    assert f.default("lines") == ["34", "73", "74"]  # all of them, as when editing a stop
    assert all(label.startswith(way) for label in options.values())  # the name is above the lines, only there
    assert "**" not in f.r["description_placeholders"]["intro"]
    await f.send(lines=[])
    assert f.r["step_id"] == "lines" and f.r["errors"] == {"base": "no_lines"}
    await f.send(lines=["73"])
    assert f.r["step_id"] == "refresh"
    assert f.manager._progress[f.r["flow_id"]].go_back(flow_view.SETTINGS)  # Back: the choice is still there
    f.r = await f.manager.async_configure(f.r["flow_id"])
    assert f.r["step_id"] == "lines" and f.default("lines") == ["73"]
    await f.send(lines=["73"])
    r = await f.send(use="routine", more={})
    assert "🚌\u00a073" in r["description_placeholders"]["summary"] and "🚌\u00a074" not in r["description_placeholders"]["summary"]
    await hass.async_block_till_done()
    e = hass.config_entries.async_entries(DOMAIN)[0]
    stop = (e.options.get("stops") or e.data["stops"])[0]
    assert stop["lines"] == ["73"]
    assert stop["name"] == "Voorbeeldstad, Voorbeeldlaan naar Voorbeeldstad Centrum"  # where the chosen line goes


async def test_lines_per_stop_and_all_of_them_is_no_filter(hass, ready):
    f = await install(hass)
    f.stop_at_lines = True
    await f.send(query="", more=more())
    await f.send(stops=[MAIN, OTHER])  # the other stop has one line: nothing to choose
    assert [str(k) for k in f.fields()] == ["lines"]

    f = await install(hass)
    f.stop_at_lines = True
    await f.send(query="", more=more())
    for c in f.manager._progress[f.r["flow_id"]]._candidates:
        if c["id"] == OTHER:
            c["towards"] = {"8": "Zuidstad"}  # only in the timetable
    await f.send(stops=[MAIN, OTHER])
    assert [str(k) for k in f.fields()] == ["stop_1", "stop_2"]
    names = {f.r["description_placeholders"][k] for k in ("stop_1", "stop_2")}
    assert names == {"Voorbeeldstad, Voorbeeldlaan to Station Centraal", "Voorbeeldstad, Voorbeeldlaan to Noordstad"}
    second = [o["label"] for o in f.fields("stop_2")["lines"].config["options"]]
    assert second == [
        f"Voorbeeldlaan, towards Noordstad, Zuidstad: {line}" for line in ("🚌\u00a08 → Zuidstad · timetable", "🚌\u00a074 → Noordstad")
    ]
    await f.send(stop_1={"lines": ["34", "73", "74"]}, stop_2={"lines": ["74"]})
    r = await f.send(use="routine", more={})
    assert {s["tpc_codes"][0]: s["lines"] for s in r["data"]["stops"]} == {MAIN: [], OTHER: ["74"]}


async def test_more_stops_than_the_screen_with_lines_can_show(hass, ready):
    f = await install(hass)
    f.stop_at_lines = True
    await f.send(query="", more=more())
    await f.send(stops=[MAIN])
    flow = f.manager._progress[f.r["flow_id"]]
    one = next(c for c in flow._candidates if c["id"] == MAIN)
    flow._candidates = [{**one, "id": str(n)} for n in range(14)]
    flow._picked = [str(n) for n in range(14)]
    f.r = await flow.async_step_lines()
    assert len(f.fields()) == 12 and "keep all their lines" in f.r["description_placeholders"]["intro"]


async def test_a_stop_that_ovapi_does_not_know_is_explained(hass, ready):
    hass.config.language = "nl"
    f = await install(hass)
    await f.send(query="", more=more())
    unknown = "99900777"
    await f.send(stops=[OTHER, unknown])
    assert f.r["step_id"] == "select_stop" and f.r["errors"] == {"base": "stop_unknown"}
    shown = f.r["description_placeholders"]
    assert shown["unknown"] == "Geen Data" and shown["hidden_count"] == "1" and f.default("stops") == [OTHER]
    assert unknown not in {o["value"] for o in f.fields()["stops"].config["options"]}
    rows = shown["hidden"].split("\n")
    assert rows[0].startswith("OVapi geeft voor deze haltes geen") and re.fullmatch(r"🚌 Geen Data · \d+ m", rows[1])
    await f.send(stops=[OTHER], hidden={})  # what the screen sends along
    assert f.r["step_id"] == "refresh"


async def test_hidden_stops_with_the_same_name_are_one_row(hass, ready):
    f = await install(hass)

    def stop(name, distance, **over):
        return {"name": name, "town": "Dorp", "bearing": 0, "distance_m": distance, "mode": "bus", **over}

    flow = f.manager._progress[f.r["flow_id"]]
    flow._skipped = [stop("Kade", 90.4), stop("Plein", 210), stop("Plein", 120), stop("Kade", 60, mode="boat")]
    assert flow._hidden().split("\n")[1:] == ["⛴️ Kade · N ↑ · 60 m", "🚌 Kade · N ↑ · 90 m", "🚌 Plein (2 stops) · 120 m"]


async def test_no_answer_after_choosing_keeps_the_choice(hass, ready, aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(re.compile(r"https://v0\.ovapi\.nl/tpc/.*"), status=503)
    f = await install(hass)
    await f.send(query="", more=more())
    await f.send(stops=[MAIN, OTHER])
    assert f.r["step_id"] == "select_stop" and f.r["errors"] == {"base": "cannot_connect"}
    assert f.default("stops") == [MAIN, OTHER]
    assert len(asked(aioclient_mock)) == 1  # not once more per code
    aioclient_mock.clear_requests()
    _mock_live(aioclient_mock)
    await f.send(stops=[MAIN, OTHER])
    assert f.r["step_id"] == "refresh"


async def test_the_map_counts_only_when_it_was_used(hass, ready, monkeypatch):
    seen = []

    async def candidates(lat, lon, radius, *args):
        seen.append((lat, lon, radius))
        return []

    monkeypatch.setattr(ready, "async_candidates", candidates)
    home = (hass.config.latitude, hass.config.longitude)
    f = await install(hass)
    shown = f.default("location", "map")
    assert (shown["latitude"], shown["longitude"], shown["radius"]) == (*home, 500)
    assert f.fields()["map"].options["collapsed"] is True
    await f.send(query=HOME, map={"location": shown}, more={})  # opened, not touched
    assert seen[-1] == (*home, 500)
    f = await install(hass)
    await f.send(query=HOME, map=zone(*home, 900), more={"radius": 500})  # only the circle: around the address
    assert seen[-1] == (*home, 900)
    f = await install(hass)
    await f.send(query="Nergens", map=zone(52.09, 4.26, 700), more={"radius": 500})  # the pin: the text does not count
    assert seen[-1] == (52.09, 4.26, 700)
    again = f.default("location", "map")
    assert (again["latitude"], again["longitude"], again["radius"]) == (52.09, 4.26, 1400)
    # also without our script the field no longer shows the address that was not used
    assert f.suggested("query") == HOME  # what PDOK says about the pin


async def test_another_address_after_nothing_nearby(hass, ready, monkeypatch):
    seen = []

    async def candidates(lat, lon, radius, *args):
        seen.append((lat, lon, radius))
        return []

    monkeypatch.setattr(ready, "async_candidates", candidates)
    f = await install(hass)

    async def elsewhere(lat, lon):
        return "Kade, Verderop"

    monkeypatch.setattr(ready, "async_address", elsewhere)
    await f.send(query="", map=zone(52.5, 4.9, 3000), more=more())
    assert f.default("radius") == 5000 and f.suggested("query") == "Kade, Verderop"
    await f.send(query=HOME, radius=5000, more={})
    assert seen[-1] == (hass.config.latitude, hass.config.longitude, 5000)
    assert f.r["errors"] == {"base": "no_stops_max"}  # no wider search to offer
    assert [str(k) for k in f.fields()] == ["query", "map", "more"]


async def test_tpc_code_in_the_search_field(hass, ready, aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(re.compile(r"https://v0\.ovapi\.nl/tpc/.*"), json=passes("99900421"))
    f = await install(hass)
    await f.send(query="12345", more=more())
    assert f.r["errors"] == {"base": "tpc_not_found"}
    await f.send(query="99900421", more=more())
    assert f.r["step_id"] == "refresh"
    r = await f.send(use="routine", more={})
    stop = r["data"]["stops"][0]
    assert stop["tpc_codes"] == ["99900421"] and stop["name"] == "Voorbeeldstad, Voorbeeldlaan"
    assert (stop["lat"], stop["lon"]) == (52.08, 4.25)


async def test_search_covers_500_m_and_can_be_wider(hass, ready):
    f = await install(hass)
    assert f.default("location", "map")["radius"] == 500 and "500 m" in f.r["description_placeholders"]["intro"]
    await f.send(query="", more=more(radius=50))
    assert [str(k) for k in f.fields()] == ["stops"]
    assert {o["value"] for o in f.fields()["stops"].config["options"]} == {MAIN, OTHER, "99900413", "99900777"}


@pytest.mark.parametrize(
    ("general", "present", "ticked", "text"),
    [
        ([], ["person.anna"], True, "Specificeer"),
        (["person.anna"], ["person.anna", "person.bob"], True, "Specificeer"),
        ([], [], False, "niemand gevolgd"),
        (["person.gone"], ["person.anna"], False, "niemand gevolgd"),
    ],
)
async def test_persons_tick_follows_the_general_settings(hass, ready, general, present, ticked, text):
    hass.config.language = "nl"
    for entity in present:
        hass.states.async_set(entity, "home", {"friendly_name": entity.split(".")[1].capitalize()})
    for entity in set(general) - set(present):
        hass.states.async_set(entity, "home")
    f = await install(hass, persons=general)
    for entity in set(general) - set(present):
        hass.states.async_remove(entity)
    await f.send(query="", more=more())
    await f.send(stops=[MAIN])
    assert text in f.r["description_placeholders"]["following"] and f.default("follow", "more") is ticked
    assert f.default("persons", "more") == (general or ["everyone"])
    r = await f.send(use="routine", more={})
    assert not {"follow", "persons"} & set(r["data"]["stops"][0])  # only what differs from the general settings is stored


async def test_get_the_stop_file_again(hass, ready, aioclient_mock):
    _mock_ndov(aioclient_mock)
    f = await install(hass)
    assert f.r["description_placeholders"]["ndov_days"] == "20"
    await f.send(query="", more=more(refresh_ndov=True))
    assert f.r["step_id"] == "select_stop" and ready._source_date == "2026-10-22"


# ---------------------------------------------------------------- refreshing and persons
async def test_a_stop_that_follows_nobody(hass, ready):
    hass.config.language = "nl"
    hass.states.async_set("person.bob", "home", {"friendly_name": "Bob <b>"})
    f = await install(hass)
    await f.send(query="", more=more())
    await f.send(stops=[MAIN, OTHER])
    r = await f.send(use="routine", more={"follow": False})
    for stop in r["data"]["stops"]:
        assert stop["follow"] is False and stop["settings"]["default_refresh_on_approach"] is False  # nobody to come near
    summary = r["description_placeholders"]["summary"]
    assert r["description_placeholders"]["heading"].count("<b>") == 2 and "Deze halte volgt niemand" in summary and "Zone-nadering" not in summary
    assert "✅ Elke 30 min (06–09 en 16–19 uur)" in summary
    await hass.async_block_till_done()
    assert state(hass, "switch", "refresh_on_approach") == "off"


async def test_names_are_never_html(hass, ready):
    hass.states.async_set("person.bob", "home", {"friendly_name": "Bob <b>"})
    f = await install(hass, persons=["person.bob"])
    await f.send(query="", more=more())
    await f.send(stops=[OTHER])
    r = await f.send(use="routine", more={})
    assert "Bob &lt;b&gt;</code>" in r["description_placeholders"]["summary"]


async def test_by_hand_only(hass, ready):
    f = await install(hass)
    await f.send(query="", more=more())
    await f.send(stops=[MAIN])
    r = await f.send(use="occasional", more={})
    assert "Manual" in r["description_placeholders"]["summary"]
    assert "Persons" not in r["description_placeholders"]["summary"]
    await hass.async_block_till_done()
    assert state(hass, "select", "refresh_schedule") == "never"
    assert state(hass, "switch", "refresh_on_approach") == "off"


async def test_stop_in_the_home_zone_starts_without_zone_approach(hass, ready):
    hass.states.async_set("zone.home", "0", {"latitude": 52.0801, "longitude": 4.2501, "radius": 40})
    f = await install(hass)
    await f.send(query="", more=more())
    await f.send(stops=[MAIN])
    assert "home zone" in f.r["description_placeholders"]["intro"]
    await f.send(use="routine", more={})
    await hass.async_block_till_done()
    assert state(hass, "switch", "refresh_on_approach") == "off"
    assert state(hass, "select", "refresh_schedule") == "every_30_min_rush"

    e = hass.config_entries.async_entries(DOMAIN)[0]
    f = await configure(hass, e, "search")
    await f.send(query="", more=more())
    assert MAIN not in {o["value"] for o in f.fields()["stops"].config["options"]}  # already there

    f = await configure(hass, e, "edit_stop")
    assert f.default("use") == "routine"  # also without looking at the zone
    await f.send(name="K", use="custom", more={})
    assert f.r["step_id"] == "custom" and f.default("zone", "zone") is False
    await f.send(schedule="daily", zone={"zone": True})  # ticked all the same: that is a choice
    await hass.async_block_till_done()
    assert state(hass, "switch", "refresh_on_approach") == "on" and state(hass, "select", "refresh_schedule") == "daily"


async def test_together_with_a_stop_in_the_home_zone(hass, ready):
    hass.states.async_set("zone.home", "0", {"latitude": 52.0801, "longitude": 4.2501, "radius": 40})
    f = await install(hass)
    await f.send(query="", more=more())
    await f.send(stops=[MAIN, OTHER])
    r = await f.send(use="routine", more={})
    zone = {s["tpc_codes"][0]: s["settings"]["default_refresh_on_approach"] for s in r["data"]["stops"]}
    assert zone == {MAIN: False, OTHER: True}


# ---------------------------------------------------------------- Configure
async def _installed(hass, aioclient_mock, *codes, **options):
    for code in codes:
        aioclient_mock.get(URL.format(code), json=passes(code))
    e = entry([{"tpc_codes": [c], "name": f"Stop {c}", "lat": 52.2, "lon": 5.4} for c in codes], **options)
    await setup(hass, e)
    return e


async def test_add_a_second_stop(hass, ready):
    hass.states.async_set("person.anna", "home")
    e = entry([{"tpc_codes": [MAIN], "name": "K", "lat": 52.0801, "lon": 4.2501}], persons=["person.anna"])
    await setup(hass, e)
    f = await configure(hass, e, "search")
    await f.send(query="", more=more())
    await f.send(stops=[OTHER])
    assert f.default("persons", "more") == ["person.anna"]  # the general answers are reused
    r = await f.send(use="routine", more={})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "stops_added"
    success, summary = (r["description_placeholders"][k] for k in ("success", "summary"))
    assert 'title="1 stop has been added"' in success and "timetables of 2 stops in the province of Zuid-Holland." in success
    heading = r["description_placeholders"]["heading"]
    assert "Voorbeeldstad, Voorbeeldlaan to Noordstad</b>" in heading
    assert "Zone approach" in summary
    await hass.async_block_till_done()
    assert [s["tpc_codes"] for s in e.options["stops"]] == [[MAIN], [OTHER]] and find_device(hass, OTHER)
    f = await configure(hass, e, "search")
    await f.send(query=OTHER, more=more())
    assert f.r["errors"] == {"base": "already_added"}


async def test_without_stops_configure_goes_straight_to_adding(hass, ready):
    e = entry([])
    await setup(hass, e)
    f = Flow(hass, hass.config_entries.options)
    await f.start(e.entry_id)
    assert f.r["type"] is FlowResultType.FORM and f.r["step_id"] == "search"


async def test_edit_a_stop(hass, aioclient_mock):
    e = await _installed(hass, aioclient_mock, "99900421", "99900422")
    f = await configure(hass, e, "edit_stop")
    assert f.r["step_id"] == "edit_stop"
    await f.send(stop="99900421")
    assert [str(k) for k in f.fields()] == ["name", "lines", "use", "more"]
    assert f.default("use") == "custom" and f.default("follow", "more") is False
    assert [o["value"] for o in f.fields()["lines"].config["options"]] == ["34", "74"]
    assert [str(k) for k in f.fields("more")] == ["follow", "persons"]
    r = await f.send(name="Nieuw", lines=["74", "350"], use="board", more={})
    assert r["reason"] == "stop_saved" and "Nieuw" in r["description_placeholders"]["heading"]
    await hass.async_block_till_done()
    stop = e.options["stops"][0]
    assert (stop["name"], stop["lines"], stop["destinations"]) == ("Nieuw", ["74", "350"], [])
    assert stop["tpc_codes"] == ["99900421"] and "persons" not in stop
    assert state(hass, "switch", "refresh_on_approach", "99900421") == "off"
    assert state(hass, "select", "refresh_schedule", "99900421") == "hourly"
    assert state(hass, "switch", "refresh_when_empty", "99900421") == "on"
    assert state(hass, "switch", "refresh_on_approach", "99900422") == "on"  # the other stop is left alone


async def test_the_lines_of_a_stop_are_filled_in(hass, aioclient_mock):
    e = await _installed(hass, aioclient_mock, "99900421")

    counts = []

    async def edit(*lines):
        f = await configure(hass, e, "edit_stop")
        shown = f.default("lines")
        counts.append(f.r["description_placeholders"]["lines_count"])
        await f.send(name="K", use="routine", lines=list(lines), more={})
        await hass.async_block_till_done()
        return shown, e.options["stops"][0]["lines"]

    assert await edit("34", "74") == (["34", "74"], [])  # all of them: no filter, a new line is shown as well
    assert await edit("34") == (["34", "74"], ["34"])  # one clicked away: a filter
    assert await edit() == (["34"], [])  # none left would show nothing: all lines again
    assert counts == ["2", "2", "2"]  # every line of the stop, also with a filter


async def test_a_stop_can_follow_its_own_persons(hass, aioclient_mock):
    e = await _installed(hass, aioclient_mock, "99900421", "99900422", persons=["person.anna"])
    for person in ("anna", "bob"):
        hass.states.async_set(f"person.{person}", "home", {"friendly_name": person.capitalize()})

    async def edit(**more):
        f = await configure(hass, e, "edit_stop")
        await f.send(stop="99900421")
        shown = f.default("persons", "more")
        r = await f.send(name="K", use="routine", more=more)
        await hass.async_block_till_done()
        return shown, e.options["stops"][0], r["description_placeholders"]["summary"]

    shown, stop, summary = await edit(follow=True, persons=["person.bob"])
    assert shown == ["person.anna"] and stop["persons"] == ["person.bob"]
    assert "Bob</code>" in summary and "Anna" not in summary and "Zone radius" in summary
    tracker = e.runtime_data.tracker
    followed = {c.stop["name"]: tracker.followed_by(c) for c in e.runtime_data.coordinators.values()}
    assert sorted(map(sorted, followed.values())) == [["person.anna"], ["person.bob"]]  # the other stop: the general choice

    shown, stop, summary = await edit(follow=True, persons=[])  # cleared: everyone, also with a general choice
    assert shown == ["person.bob"] and stop["persons"] == [] and "Everyone</code>" in summary
    shown, stop, _ = await edit(follow=True, persons=["person.anna"])  # the general choice again: nothing of its own
    assert shown == ["everyone"] and "persons" not in stop
    _, stop, summary = await edit(follow=False, persons=["person.bob"])
    assert stop["follow"] is False and "persons" not in stop and "Zone radius" not in summary


async def test_whom_to_follow_is_shown_by_name(hass, aioclient_mock):
    hass.states.async_set("person.bob", "home", {"friendly_name": "Bob"})
    hass.states.async_set("device_tracker.phone", "home", {"friendly_name": "A phone"})
    e = await _installed(hass, aioclient_mock, "99900421", persons=["person.gone"])
    f = await configure(hass, e, "edit_stop")
    field = next(v for k, v in f.fields("more").items() if str(k) == "persons")
    assert [(o["value"], o["label"]) for o in field.config["options"]] == [
        ("everyone", "Everyone"), ("person.bob", "Bob"), ("device_tracker.phone", "📱 A phone"), ("person.gone", "person.gone"),
    ]
    r = await f.send(name="K", use="routine", more={"follow": True, "persons": ["everyone", "person.bob"]})
    await hass.async_block_till_done()
    assert e.options["stops"][0]["persons"] == ["person.bob"]  # someone next to 'Everyone': that one is meant
    assert "Bob</code>" in r["description_placeholders"]["summary"]
    f = await configure(hass, e, "edit_stop")
    await f.send(name="K", use="routine", more={"follow": True, "persons": ["everyone"]})
    await hass.async_block_till_done()
    assert e.options["stops"][0]["persons"] == []


async def test_a_destination_filter_from_before_can_be_taken_away(hass, aioclient_mock):
    aioclient_mock.get(URL.format("99900421"), json=passes("99900421"))
    e = entry([{"tpc_codes": ["99900421"], "name": "K", "destinations": ["Noord", "Station"]}])
    await setup(hass, e)
    f = await configure(hass, e, "edit_stop")
    assert [str(k) for k in f.fields("more")] == ["follow", "persons", "destinations"]
    await f.send(name="K", use="routine", more={"destinations": "Station"})
    await hass.async_block_till_done()
    assert e.options["stops"][0]["destinations"] == ["Station"]
    f = await configure(hass, e, "edit_stop")
    await f.send(name="K", use="routine", more={})  # an emptied field is left out
    await hass.async_block_till_done()
    assert e.options["stops"][0]["destinations"] == []


async def test_everything_set_by_hand(hass, aioclient_mock):
    e = await _installed(hass, aioclient_mock, "99900421", default_schedule="daily")
    f = await configure(hass, e, "edit_stop")
    assert f.default("use") == "custom"
    await f.send(name="K", use="custom", more={})
    assert f.r["step_id"] == "custom" and f.default("schedule") == "daily"  # as it is on the device now
    assert f.default("interval", "zone") == "every_2_min" and f.default("approach", "zone") is True
    r = await f.send(empty=True, zone={"approach": False, "interval": "every_10_min", "stop_after": "60_min"})
    assert "Daily" in r["description_placeholders"]["summary"] and "Set it up myself" in r["description_placeholders"]["summary"]
    assert "no departures left" in r["description_placeholders"]["summary"]
    await hass.async_block_till_done()

    def now():
        keys = ("select", "refresh_schedule"), ("select", "zone_refresh"), ("select", "zone_stop_after")
        keys += ("switch", "refresh_on_approach"), ("switch", "approach_only"), ("switch", "refresh_when_empty")
        return [state(hass, *key, "99900421") for key in keys]

    assert now() == ["daily", "every_10_min", "60_min", "on", "off", "on"]
    f = await configure(hass, e, "edit_stop")
    await f.send(name="K", use="routine", more={})
    await hass.async_block_till_done()
    assert now() == ["every_30_min_rush", "every_2_min", "30_min", "on", "on", "off"]
    f = await configure(hass, e, "edit_stop")
    assert f.default("use") == "routine"
    await f.send(name="Other name", use="routine", more={})
    await hass.async_block_till_done()
    assert now() == ["every_30_min_rush", "every_2_min", "30_min", "on", "on", "off"]


async def test_a_new_stop_set_by_hand(hass, ready):
    hass.states.async_set("zone.home", "0", {"latitude": 52.0801, "longitude": 4.2501, "radius": 40})
    hass.states.async_set("person.bob", "home", {"friendly_name": "Bob"})
    f = await install(hass)
    await f.send(query="", more=more())
    await f.send(stops=[MAIN, OTHER])
    await f.send(use="custom", more={})
    assert f.r["step_id"] == "custom" and f.default("zone", "zone") is True
    r = await f.send(schedule="every_5_min", zone={"interval": "on_entry"})
    settings = {s["tpc_codes"][0]: s["settings"] for s in r["data"]["stops"]}
    assert {s["default_schedule"] for s in settings.values()} == {"every_5_min"}
    assert settings[OTHER]["default_zone_interval"] == "on_entry" and settings[OTHER]["default_refresh_on_approach"] is True
    assert settings[MAIN]["default_refresh_on_approach"] is False  # in the home zone


async def test_edit_follow_nobody_and_back_to_the_general_choice(hass, aioclient_mock):
    hass.states.async_set("person.bob", "home", {"friendly_name": "Bob"})
    e = await _installed(hass, aioclient_mock, "99900421")

    async def edit(use="routine", **given):
        f = await configure(hass, e, "edit_stop")
        shown = f.default("follow", "more"), f.default("persons", "more")
        await f.send(name="K", use=use, more=given)
        await hass.async_block_till_done()
        return shown

    # an own choice of persons stays until someone opts out
    stop = {**(e.options.get("stops") or e.data["stops"])[0], "persons": ["person.bob"]}
    hass.config_entries.async_update_entry(e, options={**e.options, "stops": [stop]})
    await hass.async_block_till_done()
    assert (await edit())[1] == ["person.bob"]
    assert e.options["stops"][0]["persons"] == ["person.bob"]

    assert (await edit(follow=False))[0] is True
    assert e.options["stops"][0]["follow"] is False and "persons" not in e.options["stops"][0]
    assert state(hass, "switch", "refresh_on_approach", "99900421") == "off"

    ticked, persons = await edit(follow=True)
    assert ticked is False and persons == ["everyone"] and "follow" not in e.options["stops"][0]
    assert state(hass, "switch", "refresh_on_approach", "99900421") == "on"


async def test_new_stops_can_follow_their_own_persons(hass, ready):
    for person in ("anna", "bob"):
        hass.states.async_set(f"person.{person}", "home", {"friendly_name": person.capitalize()})
    f = await install(hass, persons=["person.anna"])
    await f.send(query="", more=more())
    await f.send(stops=[OTHER])
    r = await f.send(use="routine", more={"follow": True, "persons": ["person.bob"]})
    assert r["data"]["stops"][0]["persons"] == ["person.bob"] and r["options"]["persons"] == ["person.anna"]
    assert "Bob</code>" in r["description_placeholders"]["summary"]


async def test_a_general_radius_also_counts_for_a_stop_with_its_own_persons(hass, aioclient_mock):
    e = await _installed(hass, aioclient_mock, "99900421", "99900422")
    first, second = e.options.get("stops") or e.data["stops"]
    hass.config_entries.async_update_entry(e, options={**e.options, "stops": [{**first, "persons": ["person.bob"]}, second]})
    await hass.async_block_till_done()
    f = await configure(hass, e, "settings")
    r = await f.send(**settings_input(presence={"radius": 700}))
    await hass.async_block_till_done()
    assert [state(hass, "number", "proximity_radius", code) for code in ("99900421", "99900422")] == ["700", "700"]
    summary = r["description_placeholders"]["summary"]
    assert "700 meters" in summary and "2 stops<" in summary and "Persons" not in summary  # only what has changed

    f = await configure(hass, e, "settings")
    r = await f.send(**settings_input(follow={"persons": ["everyone"]}, presence={"radius": 700}))
    placeholders = r["description_placeholders"]
    assert "Nothing was changed." in placeholders["success"] and not placeholders["summary"]


async def test_the_summary_of_the_settings_names_what_changed(hass, aioclient_mock):
    hass.states.async_set("person.bob", "home", {"friendly_name": "Bob"})
    hass.states.async_set("calendar.office", "off", {"friendly_name": "Office"})
    e = await _installed(hass, aioclient_mock, "99900421", "99900422")
    first, second = e.options.get("stops") or e.data["stops"]
    hass.config_entries.async_update_entry(e, options={**e.options, "stops": [{**first, "persons": ["person.bob"]}, second]})
    await hass.async_block_till_done()

    async def save(**parts):
        f = await configure(hass, e, "settings")
        r = await f.send(**settings_input(**parts))
        await hass.async_block_till_done()
        return re.findall(r'<font color="[^"]*">([^<]*)</font></td><td>(.*?)</td>', r["description_placeholders"]["summary"])

    await save()
    assert await save() == []
    travel = {"workdays": {"workday_entity": "calendar.office"}}
    assert await save(**travel) == [("Travel day sensor", "Office")]
    protection = {"max_errors": 3, "api_max_errors": 5, "api_spacing": 4.5}
    assert await save(**travel, protection=protection) == [
        ("Errors before a stop pauses", "3"), ("Time between automatic calls", "4.5 s"),
    ]
    shown = await save(protection=protection, display={"map_logo": False, "stale_hours": 2})
    assert shown == [("Travel day sensor", "None"), ("Data is out of date after", "2 h"), ("Logo on the map", "Off")]
    shown = await save(protection=protection, display={"map_logo": False, "stale_hours": 2}, follow={"persons": ["person.bob"]})
    assert [label for label, _value in shown] == ["Persons", "Applies to"] and shown[1][1] == "1 stop"  # the other has its own


async def test_remove_stops_and_settings_close_with_a_summary(hass, aioclient_mock):
    e = await _installed(hass, aioclient_mock, "99900421", "99900422")
    f = await configure(hass, e, "remove_stops")
    await f.send(remove=[])
    assert f.r["errors"] == {"base": "nothing_selected"}
    r = await f.send(remove=["99900422"])
    assert r["reason"] == "stops_removed" and "Stop 99900422" in r["description_placeholders"]["success"]
    assert "mdi:close" in r["description_placeholders"]["success"] and "Stop 99900421" in r["description_placeholders"]["summary"]
    await hass.async_block_till_done()
    assert find_device(hass, "99900422") is None

    hass.states.async_set("person.bob", "home")
    f = await configure(hass, e, "settings")
    assert [str(k) for k in f.fields()] == ["follow", "presence", "workdays", "display", "protection"]
    r = await f.send(**settings_input(follow={"persons": ["person.bob"]}))
    summary = r["description_placeholders"]["summary"]
    assert r["reason"] == "settings_saved" and "bob</code>" in summary and "1 stop<" in summary
    assert "Zone radius" not in summary and "Cycling" not in summary  # not changed
    assert e.options["ignore_activities"] == ["in_vehicle", "on_bicycle"]


# ---------------------------------------------------------------- pure logic
def test_hourly_with_rush_hours_is_the_sum_of_both():
    both = {(h, m) for h in range(24) for m in range(60) if fires_at("hourly_and_30_min_rush", h, m)}
    separate = {
        (h, m) for h in range(24) for m in range(60) if fires_at("hourly", h, m) or fires_at("every_30_min_rush", h, m)
    }
    assert both == separate  # exactly the sum of the two


def test_find_stops_by_name():
    def row(name, town, lat):
        return ["q", "p", name, town, "", lat, 5.0, None, "bus"]

    index = {"quays": [row("Neude", "Utrecht", 52.1), row("Neudeflat", "Utrecht", 52.0), row("Neude", "Elders", 53.0),
                       row("Café 't Hoekje", "Zwolle", 52.0), row("Utrechtselaan", "Zwolle", 52.0)]}

    def names(query):
        return [(s["name"], s["town"]) for s in chb.find_stops(index, query, 52.0, 5.0)]

    assert names("Neude, Utrecht") == [("Neude", "Utrecht")]
    assert names("neude") == [("Neude", "Utrecht"), ("Neude", "Elders"), ("Neudeflat", "Utrecht")]
    assert names("cafe hoekje") == [("Café 't Hoekje", "Zwolle")]
    assert names("Utrecht") == [] and names("Neude, Zwolle") == [] and names("") == []


def station():
    def row(name, side, lat, lon, town="Utrecht"):
        return [f"NL:Q:{round(lat * 1e4)}{round(lon * 1e4)}", f"{name} {town}", name, town, side, lat, lon, 0, "bus"]

    return {"psa": {}, "quays": [
        row("CS Jaarbeurszijde", "C1", 52.0882, 5.1092), row("CS Jaarbeurszijde", "C8", 52.0889, 5.1092),
        row("CS Centrumzijde", "D1", 52.0905, 5.1115), row("Centraal Museum", "", 52.0838, 5.1260),
        row("Centraal Station", "C", 51.5955, 4.7800, "Breda"), row("Perronstraat", "", 51.59, 4.78, "Breda"),
    ]}


@pytest.mark.parametrize(("query", "expected"), [
    ("Utrecht Centraal Perron C", {"CS Jaarbeurszijde"}),  # C is C1 to C8
    ("Utrecht, CS platform C8", {"CS Jaarbeurszijde"}),
    ("Utrecht Centraal Station", {"CS Jaarbeurszijde", "CS Centrumzijde"}),
    ("Utrecht Centraal", {"CS Jaarbeurszijde", "CS Centrumzijde", "Centraal Museum"}),
    ("Utrecht Centraal perron Z", {"CS Jaarbeurszijde", "CS Centrumzijde", "Centraal Museum"}),  # no such platform
    ("Breda CS", {"Centraal Station"}),
    ("Utrecht perron C", set()),  # just a town
    ("perronstraat", {"Perronstraat"}),
])
def test_a_station_and_its_platforms_by_name(query, expected):
    assert {s["name"] for s in chb.find_stops(station(), query, 52.0, 5.0)} == expected


def test_a_platform_points_out_the_quay():
    (found,) = chb.find_stops(station(), "utrecht cs perron c8", 52.0, 5.0)
    assert (found["lat"], found["lon"]) == (52.0889, 5.1092)
    assert chb.split_platform("Utrecht CS") == (["utrecht", "cs"], None)
    assert chb.split_platform("Utrecht CS perron") == (["utrecht", "cs"], "")


async def test_the_platform_is_shown_when_it_was_asked_for(hass, ready):
    ready.index_path.write_text(json.dumps({**station(), "version": chb.INDEX_VERSION}), encoding="utf-8")
    hass.config.language = "nl"
    for query, shown in (("Utrecht Centraal perron C", True), ("Utrecht, CS Jaarbeurszijde", False)):
        f = await install(hass)
        await f.send(query=query, more=more(radius=500))
        assert f.r["step_id"] == "select_stop"
        labels = [o["label"] for o in f.fields()["stops"].config["options"]]
        assert any("· perron C1" in label for label in labels)  # two of them look the same: then always
        assert any("· perron D1" in label for label in labels) is shown
        assert not any("Breda" in label for label in labels)


def test_every_dynamic_text_exists_in_both_languages():
    source = "".join((INTEGRATION / f).read_text(encoding="utf-8") for f in ("config_flow.py", "flow_view.py"))
    keys = set(re.findall(r'"(flow_[a-z_]+)"', source)) | {f"flow_activity_{a}" for a in ("in_vehicle", "still")}
    for lang in ("nl", "en"):
        texts = json.loads((INTEGRATION / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
        assert keys <= set(texts["exceptions"]), keys - set(texts["exceptions"])
        for part in ("config", "options"):  # Home Assistant refuses HTML in translations
            assert not re.search(r"<[a-z/]", json.dumps(texts[part]))


async def test_home_address_lookup(hass, aioclient_mock):
    api = get_api(hass)
    url = re.compile(r"https://api\.pdok\.nl/.*/reverse.*")
    postcode = "1234" + " AB"
    doc = {"weergavenaam": f"Voorbeeldlaan 3, {postcode} Voorbeeldstad", "afstand": 12}
    aioclient_mock.get(url, json={"response": {"docs": [doc]}})
    assert await api.async_address(52.08, 4.25) == "Voorbeeldlaan, Voorbeeldstad"  # no house number
    for answer in ({"json": {"response": {"docs": []}}}, {"json": {"response": {"docs": [{**doc, "afstand": 900}]}}}, {"status": 500}):
        aioclient_mock.clear_requests()
        aioclient_mock.get(url, **answer)
        assert await api.async_address(52.08, 4.25) is None


async def test_results_stay_within_the_limit(hass, ready, monkeypatch):
    seen = []

    async def candidates(lat, lon, radius, modes=("bus",)):
        seen.append((round(lat, 2), round(lon, 2), radius))
        return []

    monkeypatch.setattr(ready, "async_candidates", candidates)
    f = await install(hass)
    for given, expected in ((400, 400), (10, 50), (99999, 5000)):
        await f.send(query="", map=zone(52.09, 4.25, given), more={"radius": 250})
        assert seen[-1] == (52.09, 4.25, expected) and f.r["errors"]["base"].startswith("no_stops")
        f = await install(hass)
    assert dt_util.now()


def test_picture_address_changes_with_the_pictures():
    """After changing static/flow, put the new value in flow_view.PICTURES; browsers keep pictures for a month."""
    pictures = sorted((INTEGRATION / "static" / "flow").glob("*.svg"))
    assert hashlib.sha256(b"".join(p.read_bytes() for p in pictures)).hexdigest()[:8] == flow_view.PICTURES
    assert f"-{flow_view.PICTURES}&amp;flow=abc" in flow_view.stepper("nl", 2, "abc")


@pytest.mark.parametrize(("name", "shown"), [
    ("Voorbeeldlaan 114, 1234SS Voorbeeldstad", "Voorbeeldlaan, Voorbeeldstad"),
    ("Voorbeeldlaan 12A-3, 1234SS Voorbeeldstad", "Voorbeeldlaan, Voorbeeldstad"),
    ("Plein 1944 7-bis, 1234SS Voorbeeldstad", "Plein 1944, Voorbeeldstad"),
    ("2e Dwarsstraat 5, 1234SS 's-Voorbeeld", "2e Dwarsstraat, 's-Voorbeeld"),
])
async def test_the_house_number_is_left_out(hass, aioclient_mock, name, shown):
    aioclient_mock.get(re.compile(r"https://api\.pdok\.nl/.*/reverse.*"), json={"response": {"docs": [{"weergavenaam": name, "afstand": 4}]}})
    assert await get_api(hass).async_address(52.08, 4.25) == shown


async def test_the_notice_and_heading_of_added_stops(hass, ready):
    hass.config.language = "nl"
    e = entry([])
    await setup(hass, e)
    f = Flow(hass, hass.config_entries.options)
    await f.start(e.entry_id)
    flow = f.manager._progress[f.r["flow_id"]]

    def stop(town, name, destination, mode, own=None):
        origin = {"name": name, "town": town, "destination": destination, "lines": {"54": mode}}
        return {"tpc_codes": ["1"], "lines": [], "name": own or f"{town}, {name} naar {destination}", "origin": origin}

    metro, bus = stop("Dorp", "Markt", "Centrum", "metro"), stop("Dorp", "Plein", "Station", "bus", "Mijn halte")
    utrecht, zeeland = {"lat": 52.09, "lon": 5.12}, {"lat": 51.5, "lon": 3.6}
    assert "Je hebt de vertrektijden van 1 halte." in await flow._async_added([metro])  # no position known
    assert "2 haltes in de provincie Utrecht." in await flow._async_added([{**metro, **utrecht}, {**bus, **utrecht}])
    assert "Je hebt de vertrektijden van 2 haltes." in await flow._async_added([{**metro, **utrecht}, {**bus, **zeeland}])
    assert "Dorp, Markt naar Centrum" in flow._heading([metro]) and "Halte Markt, Dorp · richting Centrum" in flow._heading([metro])
    assert "Mijn halte" in flow._heading([bus]) and "Halte Plein, Dorp · richting Station" in flow._heading([bus])
    shown = flow._heading([metro, bus], adding=True)
    assert "<b>Dorp, Markt naar Centrum</b>" in shown and "<b>Mijn halte</b>" in shown and "richting" not in shown
    assert "2 haltes zijn toegevoegd" in await flow._async_added([metro, bus])
    many = {**bus, "origin": {**bus["origin"], "lines": dict.fromkeys(map(str, range(1, 8)), "bus")}}
    assert "🚇\u00a054" in flow._summary([metro]) and "<code>🚌\u00a01</code> <code>🚌\u00a02</code>" in flow._summary([many])
    both = flow._summary([metro, bus])  # the lines per stop, above how they are used
    assert re.search("<code>🚇\u00a054</code> <font[^>]*>[|]</font> <code>🚌\u00a054</code>", both) and both.index("Lijnen") < both.index("Gebruik")
    get_api(hass).usual = SimpleNamespace(known=lambda codes: [{"line": "54", "mode": "metro"}, {"line": "9", "mode": "tram"}])
    assert "<code>🚇\u00a054</code> <em><code>🚋\u00a09</code></em>" in flow._summary([metro])  # only in the timetable


async def test_the_first_setup_asks_to_refresh_the_page_once(hass, ready):
    """The page that is open during the installation does not have our script: refresh it, then go on."""
    from unittest.mock import patch  # noqa: PLC0415

    hass.config.language = "nl"
    hass.config.components.add("frontend")
    start = {"context": {"source": "user"}}
    with patch("custom_components.ovapi_bus_departures.static_files.async_register_static", return_value=True), patch(
        "homeassistant.components.frontend.add_extra_js_url"
    ) as add:
        first = await hass.config_entries.flow.async_init(DOMAIN, **start)
        second = await hass.config_entries.flow.async_init(DOMAIN, **start)
    add.assert_called_once()
    assert first["reason"] == "refresh_page"
    message = first["description_placeholders"]["message"]
    assert "Vernieuw de browserpagina nu" in message and 'target="_self"' in message and "flow/refresh_nl.svg" in message
    assert second["step_id"] == "general" and "NDOV-bestanden gedownload" in message


async def test_refresh_message_does_not_claim_a_failed_download(hass, ready, monkeypatch):
    from unittest.mock import AsyncMock  # noqa: PLC0415

    monkeypatch.setattr(ready, "async_chb_state", AsyncMock(return_value="missing"))
    monkeypatch.setattr(ready, "async_download_chb", AsyncMock(side_effect=OSError))
    monkeypatch.setattr("custom_components.ovapi_bus_departures.config_flow.async_load_script", AsyncMock(return_value=True))
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert r["reason"] == "refresh_page" and "NDOV" not in r["description_placeholders"]["message"]


async def test_summary_first_and_then_the_names(hass, ready):
    f = await install(hass)
    f.stop_at_summary = True
    await f.send(query="", map=zone(52.0802, 4.2501, 250), more=more())
    await f.send(stops=[MAIN])
    r = await f.send(use="occasional", more={})
    shown = r["description_placeholders"]
    assert r["step_id"] == "summary" and not f.fields() and "success" not in shown
    assert "flow/marker.svg" in shown["heading"] and "Manual" in shown["summary"]
    assert "en_5.svg" in shown["stepper"] and "back=1" in shown["stepper"]
    assert not hass.config_entries.async_entries(DOMAIN)  # nothing is saved yet
    r = await f.send()
    assert r["type"] is FlowResultType.CREATE_ENTRY and len(r["data"]["stops"]) == 1
    shown = r["description_placeholders"]
    assert "1 stop has been added" in shown["success"] and "en_6.svg" in shown["stepper"] and "summary" not in shown
