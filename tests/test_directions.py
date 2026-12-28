"""A busy stop: its lines per direction, and what it is called."""
from __future__ import annotations

import pytest

from custom_components.ovapi_bus_departures import timetable, usual_lines
from custom_components.ovapi_bus_departures.directions import compact, directions
from custom_components.ovapi_bus_departures.parser import sort_lines, sorted_lines

from .test_flow import MAIN, OTHER, Flow, _tz, install, more, ready  # noqa: F401
from .test_timetable import BACK, QUAY, netex

# The shape of a real stop: all lines out of town pass Tussendorp, where none of them ends
VIA = {
    "2": [], "5": [], "73": ["Tussendorp", "Ooststad"], "74": ["Tussendorp", "Ooststad", "Bosrand"],
    "77": ["Tussendorp", "Noorddorp"], "350": ["Tussendorp", "Ooststad", "Bosrand", "Verweg"], "55": ["Heide", "Duinen"],
    "N8": ["Tussendorp", "Ooststad", "Verweg"], "N20": ["Westhaven"],
}
TOWARDS = {
    "2": "Museum", "5": "Oostwijk", "55": "Duinen", "73": "Ooststad", "74": "Bosrand Station", "77": "Noorddorp",
    "350": "Verweg", "N8": "Verweg", "N20": "Westhaven",
}


def shape(found):
    return [(d.kind, d.town, d.lines) for d in found]


def test_lines_that_go_the_same_way():
    assert shape(directions(VIA, TOWARDS)) == [
        ("towards", "Ooststad", ["73", "74", "350"]),  # 77 passes Tussendorp as well, but goes somewhere else
        ("towards", "Duinen", ["55"]),
        ("towards", "Noorddorp", ["77"]),
        ("within", "", ["2", "5"]),
        ("night", "", ["N8", "N20"]),
    ]
    # without line 73 none ends in Ooststad: the others go to Bosrand together
    assert shape(directions(VIA, ["74", "350"])) == [("towards", "Bosrand", ["74", "350"])]
    assert shape(directions(VIA, ["2", "9"])) == [("within", "", ["2"]), ("other", "", ["9"])]
    assert directions({}, TOWARDS) == [] and directions(VIA, []) == []


def test_directions_with_one_line_together():
    assert shape(compact(directions(VIA, TOWARDS)))[:3] == [
        ("towards", "Ooststad", ["73", "74", "350"]), ("several", "", ["55", "77"]), ("within", "", ["2", "5"]),
    ]
    one = directions(VIA, ["73", "74", "77", "2", "5"])
    assert compact(one) == one  # just one of them: that one keeps its own name


def test_night_lines_in_order():
    lines = ["N50", "N7", "350", "N20", "A", "5", "N8", "73"]
    assert sorted_lines(lines) == ["5", "73", "350", "A", "N7", "N8", "N20", "N50"]
    assert list(sort_lines(dict.fromkeys(lines, ""))) == sorted_lines(lines)


# ---------------------------------------------------------------- from the timetable
def test_the_towns_on_the_way(tmp_path):
    path = tmp_path / "t.gz"
    path.write_bytes(netex())
    towns = {QUAY: "Voorbeeldstad", BACK: "Voorbeeldstad", "99900777": "Noordstad"}
    lines = timetable.read_timetable(path, towns=towns)[0]
    assert lines == {
        QUAY: [["74", "bus", "Noordstad", ["Noordstad"]], ["8", "tram", "Via & West", ["Noordstad"]]],
        BACK: [["74", "bus", "Noordstad", ["Noordstad"]], ["9", "boat", "", ["Noordstad"]]],
    }
    numbered = usual_lines._number_towns(lines)
    assert numbered == ["Noordstad"] and lines[QUAY][0] == ["74", "bus", "Noordstad", [0]]
    assert usual_lines._with_towns({"towns": numbered}, lines[QUAY])[0][3] == ["Noordstad"]
    # the town of this stop is not known: no way, so no direction either
    assert timetable.read_timetable(path, towns={"99900777": "Noordstad"})[0][QUAY][0] == ["74", "bus", "Noordstad"]


def test_the_way_leaves_out_the_town_of_the_stop_and_double_ones():
    points = [("a", "Stad"), ("b", "Dorp"), ("c", "Stad"), ("d", ""), ("e", "Dorp"), ("f", "Eind")]
    assert dict(timetable._ways(points)) == {
        "a": ("Dorp", "Eind"), "b": ("Stad", "Eind"), "c": ("Dorp", "Eind"), "d": None, "e": ("Eind",), "f": (),
    }


# ---------------------------------------------------------------- the screens
def busy(c, towards=TOWARDS, via=VIA):
    c.update(
        towards=dict(towards), via=dict(via), line_modes=dict.fromkeys(towards, "bus"), usual=True, checked=True, in_use=True,
        lines={line: f"{line} → {to}" for line, to in towards.items()}, destination=next(iter(towards.values())),
    )


@pytest.fixture
async def choose(hass, ready, monkeypatch):  # noqa: F811
    """The list of found stops, with a busy stop and the one across the street."""
    hass.config.language = "nl"
    back = {"73": "Westhaven", "74": "Zuidstad", "77": "Zuidstad", "350": "Voorbeeldstad CS", "55": "Voorbeeldstad CS", "5": "Westwijk"}
    way = {"73": ["Westhaven"], "74": ["Zuidstad"], "77": ["Zuidstad"], "350": [], "55": [], "5": []}
    add = ready.async_add_usual_lines

    async def usual(candidates, progress=None):
        await add(candidates, progress)
        for c in candidates:
            if c["id"] == MAIN:
                busy(c)
            elif c["id"] == OTHER:
                busy(c, back, way)

    monkeypatch.setattr(ready, "async_add_usual_lines", usual)
    f = await install(hass)
    f.stop_at_lines = True
    await f.send(query="", more=more())
    assert f.r["step_id"] == "select_stop"
    return f


def labels(f, part=None):
    return {o["value"]: o["label"] for o in f.fields(part)["stops" if part is None and "stops" in map(str, f.fields()) else "lines"].config["options"]}


async def test_the_list_says_where_a_busy_stop_goes(choose):
    found = labels(choose)
    assert found[MAIN].startswith("Voorbeeldlaan, richting Ooststad, Duinen, Noorddorp e.a. · 🚌 toegewezen buslijnen 2, 5,")
    assert found[OTHER].startswith("Voorbeeldlaan, richting Zuidstad, Westhaven, Voorbeeldstad CS e.a. · ")


async def test_choosing_a_direction_gives_the_name(hass, choose):
    f = await _chosen(choose, MAIN)
    assert "**Voorbeeldstad, Voorbeeldlaan**" in f.r["description_placeholders"]["intro"]
    assert "Selecteer welke lijnen je wilt volgen." in f.r["description_placeholders"]["intro"]
    options = labels(f)
    assert list(options) == ["73", "74", "350", "55", "77", "2", "5", "N8", "N20"]
    assert options["74"] == "Richting Ooststad: 🚌\u00a074 → Bosrand Station · dienstregeling"
    assert options["2"].startswith("Binnen Voorbeeldstad: 🚌") and options["N8"].startswith("Nachtlijnen: 🚌")
    assert options["55"].startswith("Overige richtingen: 🚌")
    assert sorted(f.default("lines")) == sorted(TOWARDS)
    await f.send(lines=[])
    assert f.r["errors"] == {"base": "no_lines"} and f.default("lines") == []  # not all of them on again
    await f.send(lines=["73", "74", "350", "N8"])
    r = await f.send(use="routine", more={})
    stop = r["data"]["stops"][0]
    assert stop["name"] == "Voorbeeldstad, Voorbeeldlaan naar Ooststad"  # the night bus does not count for the name
    assert stop["lines"] == ["73", "74", "350", "N8"]


async def _chosen(f: Flow, *stops):
    await f.send(stops=list(stops))
    assert f.r["step_id"] == "lines"
    return f


@pytest.mark.parametrize(("lines", "name"), [
    (["74"], "Bosrand Station"),  # one line: where that one ends
    (["55", "73", "74"], "Ooststad e.a."),
    (["2", "5"], "Museum e.a."),
    (["N20"], "Westhaven"),
    (list(TOWARDS), "Ooststad e.a."),
])
async def test_the_name_follows_the_lines(choose, lines, name):
    f = await _chosen(choose, MAIN)
    await f.send(lines=lines)
    r = await f.send(use="routine", more={})
    assert r["data"]["stops"][0]["name"] == f"Voorbeeldstad, Voorbeeldlaan naar {name}"


async def test_both_sides_of_a_busy_stop(choose):
    f = await _chosen(choose, MAIN, OTHER)
    names = [f.r["description_placeholders"][f"stop_{n}"] for n in (1, 2)]
    assert len(set(names)) == 2 and all(name.startswith("Voorbeeldstad, Voorbeeldlaan (") for name in names)  # the compass
    assert labels(f, "stop_2")["74"].startswith(("Richting Ooststad: ", "Richting Zuidstad: "))


async def test_a_busy_stop_without_known_ways(choose):
    flow = choose.manager._progress[choose.r["flow_id"]]
    c = next(c for c in flow._candidates if c["id"] == MAIN)
    c["via"] = {}  # typed codes, or no stop file when the timetable was read
    f = await _chosen(choose, MAIN)
    assert labels(f)["2"].startswith("🚌") and list(labels(f)) == list(TOWARDS)
    await f.send(lines=["73", "74"])
    r = await f.send(use="routine", more={})
    assert r["data"]["stops"][0]["name"] == "Voorbeeldstad, Voorbeeldlaan naar Ooststad e.a."
